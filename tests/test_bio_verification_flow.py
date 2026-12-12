"""Strict tests for the TikTok-bio verification click flow.

Covers the failure modes that are invisible in production logs:

* an expired session must show the *new* code instead of silently checking a
  code the member has never seen;
* a stale message must not overwrite a newer verification session;
* a claim/bind race must never report success.
"""
import asyncio
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import discord
import pytest

import main

CODE = "DM-1111"
NEW_CODE = "DM-7777"


class FakeResponse:
    def __init__(self):
        self._done = False

    def is_done(self):
        return self._done

    async def defer(self, ephemeral=False, thinking=False):
        self._done = True


class FakeFollowup:
    def __init__(self):
        self.sent = []

    async def send(self, content=None, embed=None, ephemeral=False, **kwargs):
        self.sent.append({"content": content, "embed": embed, "ephemeral": ephemeral})


class FakeInteraction:
    def __init__(self, user_id=111):
        self.user = SimpleNamespace(
            id=user_id, mention=f"<@{user_id}>", name="tester", display_name="tester"
        )
        self.response = FakeResponse()
        self.followup = FakeFollowup()
        self.edits = []
        self.channel = None
        self.guild = None
        self.guild_id = None
        self.channel_id = None
        self.data = {"custom_id": "bio_verify_persistent"}
        self.type = discord.InteractionType.application_command
        self.created_at = datetime.now(timezone.utc)

    async def edit_original_response(self, **kwargs):
        self.edits.append(kwargs)

    async def followup_send(self, **kwargs):  # pragma: no cover - not expected
        raise AssertionError("unexpected followup")


def _active_pending(user="creator", code=CODE, method="bio"):
    return {
        "discord_id": "111",
        "tiktok_user": user,
        "code": code,
        "method": method,
        "created_at": "2026-01-01 00:00:00",
        "expires_at": "2026-01-01 00:15:00",
    }


def _patch_flow(
    monkeypatch,
    *,
    pending,
    bio_result,
    bind_ok=True,
    claimed=(False, ""),
    existing=None,
):
    calls = SimpleNamespace(
        create=[], verify=[], bind=[], grant=[], cancel=[], record=[], activity=[]
    )

    monkeypatch.setattr(main, "is_feature_enabled", lambda _name: True)
    monkeypatch.setattr(main, "get_verification_click_timeout", lambda: 2.0)
    monkeypatch.setattr(main, "get_pending_verification", lambda _uid: pending)

    def fake_create(uid, tiktok_user, method="bio"):
        calls.create.append((uid, tiktok_user, method))
        return NEW_CODE

    monkeypatch.setattr(main, "create_pending_verification", fake_create)

    async def fake_verify(tiktok_user, code):
        calls.verify.append((tiktok_user, code))
        return bio_result

    monkeypatch.setattr(main, "async_verify_tiktok_bio", fake_verify)
    monkeypatch.setattr(main, "is_user_already_claimed", lambda _u: claimed)
    monkeypatch.setattr(main, "get_user_mapping", lambda _uid: existing)

    def fake_bind(uid, tiktok_user):
        calls.bind.append((uid, tiktok_user))
        return bind_ok

    monkeypatch.setattr(main, "bind_user_mapping", fake_bind)
    monkeypatch.setattr(
        main, "cancel_pending_verification", lambda uid: calls.cancel.append(uid)
    )
    monkeypatch.setattr(
        main, "record_verification_method", lambda *a, **k: calls.record.append(a)
    )
    monkeypatch.setattr(
        main, "log_activity_event", lambda *a, **k: calls.activity.append(a)
    )
    monkeypatch.setattr(main, "_drop_live_pending", lambda _u: None)
    monkeypatch.setattr(
        main, "is_tiktok_user_in_db", lambda _u: (True, 5, "Creator")
    )

    async def fake_grant(uid, tiktok_user, coins):
        calls.grant.append((uid, tiktok_user, coins))
        return True, "✅ The verification role has been granted."

    monkeypatch.setattr(main, "grant_verified_access_for_discord_id", fake_grant)
    monkeypatch.setattr(main, "submit_soon", lambda coro: asyncio.create_task(coro))
    return calls


def _run_click(monkeypatch, **kwargs):
    calls = _patch_flow(monkeypatch, **kwargs)

    async def scenario():
        view = main.BioVerificationView("creator", CODE)
        interaction = FakeInteraction()
        button = view.check_bio
        await button.callback(interaction)
        # Yield multiple times to let background tasks scheduled via submit_soon run.
        for _ in range(5):
            await asyncio.sleep(0.01)
        return view, interaction

    view, interaction = asyncio.run(scenario())
    return view, interaction, calls


def test_resolve_pending_reuses_active_code(monkeypatch):
    monkeypatch.setattr(main, "get_pending_verification", lambda _uid: _active_pending())
    monkeypatch.setattr(
        main,
        "create_pending_verification",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not rotate")),
    )

    async def scenario():
        view = main.BioVerificationView("creator", CODE)
        return view._resolve_pending(111)

    assert asyncio.run(scenario()) == ("creator", CODE, False)


def test_resolve_pending_new_code_when_session_absent(monkeypatch):
    monkeypatch.setattr(main, "get_pending_verification", lambda _uid: None)
    monkeypatch.setattr(main, "get_user_mapping", lambda _uid: None)
    monkeypatch.setattr(
        main, "create_pending_verification", lambda _uid, _user, method="bio": NEW_CODE
    )

    async def scenario():
        view = main.BioVerificationView("creator", CODE)
        return view._resolve_pending(111)

    assert asyncio.run(scenario()) == ("creator", NEW_CODE, True)


def test_resolve_pending_does_not_clobber_newer_session(monkeypatch):
    monkeypatch.setattr(
        main,
        "get_pending_verification",
        lambda _uid: _active_pending(user="other", code="DM-2222", method="choice"),
    )
    monkeypatch.setattr(
        main,
        "create_pending_verification",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not overwrite")),
    )

    async def scenario():
        view = main.BioVerificationView("creator", CODE)
        return view._resolve_pending(111)

    assert asyncio.run(scenario()) == ("other", None, False)


def test_expired_code_is_shown_instead_of_silently_checked(monkeypatch):
    view, interaction, calls = _run_click(
        monkeypatch, pending=None, bio_result=(True, NEW_CODE)
    )

    assert calls.verify == [], "expired session must not check an unseen code"
    assert calls.create == [(111, "creator", "bio")]
    embed = interaction.edits[-1]["embed"]
    assert NEW_CODE in embed.description
    assert "expired" in embed.description.lower()
    assert interaction.edits[-1]["view"] is view


def test_stale_message_does_not_touch_newer_session(monkeypatch):
    view, interaction, calls = _run_click(
        monkeypatch,
        pending=_active_pending(user="other", code="DM-2222", method="bio"),
        bio_result=(True, "DM-2222"),
    )

    assert calls.verify == []
    assert calls.create == []
    assert calls.bind == []
    content = interaction.edits[-1]["content"]
    assert "out of date" in content.lower()


def test_stale_message_with_different_code_is_not_checked(monkeypatch):
    """Same account, but the message shows an old code: never check the hidden one."""
    view, interaction, calls = _run_click(
        monkeypatch,
        pending=_active_pending(code="DM-9999"),
        bio_result=(True, "DM-9999"),
    )

    assert calls.verify == []
    assert calls.create == []
    assert calls.bind == []
    assert calls.grant == []
    content = interaction.edits[-1]["content"]
    assert "out of date" in content.lower()


def test_successful_bio_binds_and_grants_roles(monkeypatch):
    _, interaction, calls = _run_click(
        monkeypatch,
        pending=_active_pending(),
        bio_result=(True, f"bio with {CODE}"),
    )

    assert calls.verify == [("creator", CODE)]
    assert calls.bind == [(111, "creator")]
    assert calls.cancel == [111]
    assert calls.grant == [(111, "creator", 5)]
    embed = interaction.edits[-1]["embed"]
    assert "Verification Successful" in embed.title
    assert "being granted" in embed.description
    assert interaction.edits[-1]["view"] is None


def test_success_message_is_sent_before_slow_role_grant(monkeypatch):
    """A slow role grant must not leave the member stuck after the bio matched."""
    _patch_flow(
        monkeypatch,
        pending=_active_pending(),
        bio_result=(True, f"bio with {CODE}"),
    )
    monkeypatch.setattr(main, "get_verification_click_timeout", lambda: 0.3)
    grant_started = {"value": False}

    async def slow_grant(uid, tiktok_user, coins):
        grant_started["value"] = True
        await asyncio.sleep(10)
        return True, "ok"

    monkeypatch.setattr(main, "grant_verified_access_for_discord_id", slow_grant)

    submitted = []

    def fake_submit_soon(coro):
        submitted.append(coro)
        import asyncio as _aio
        return _aio.get_running_loop().create_task(coro)

    monkeypatch.setattr(main, "submit_soon", fake_submit_soon)
    started = time.monotonic()

    async def scenario():
        view = main.BioVerificationView("creator", CODE)
        interaction = FakeInteraction()
        await view.check_bio.callback(interaction)
        return interaction

    interaction = asyncio.run(scenario())
    elapsed = time.monotonic() - started

    # The handler must return promptly: the slow grant now runs in the
    # background instead of blocking the click handler.
    assert elapsed < 5.0, f"handler blocked for {elapsed:.1f}s on the grant"
    assert submitted, "the role grant must be scheduled in the background"
    assert interaction.edits, "success message must be sent despite the slow grant"
    embed = interaction.edits[-1]["embed"]
    assert "Verification Successful" in embed.title
    assert getattr(interaction, "_verify_finalized", False) is True, (
        "the interaction must be marked finalized so the guard cannot "
        "replace the success message with a timeout notice."
    )


def test_bind_failure_is_reported_and_never_grants(monkeypatch):
    _, interaction, calls = _run_click(
        monkeypatch,
        pending=_active_pending(),
        bio_result=(True, f"bio with {CODE}"),
        bind_ok=False,
    )

    assert calls.bind == [(111, "creator")]
    assert calls.grant == []
    assert calls.cancel == []
    embed = interaction.edits[-1]["embed"]
    assert "Could not link" in embed.title
    assert interaction.edits[-1]["view"] is not None


def test_claim_race_is_reported_before_binding(monkeypatch):
    _, interaction, calls = _run_click(
        monkeypatch,
        pending=_active_pending(),
        bio_result=(True, f"bio with {CODE}"),
        claimed=(True, "222"),
    )

    assert calls.bind == []
    assert calls.grant == []
    content = interaction.edits[-1]["content"]
    assert "already linked to another Discord account" in content


def test_user_already_linked_to_other_account_is_blocked(monkeypatch):
    _, interaction, calls = _run_click(
        monkeypatch,
        pending=_active_pending(),
        bio_result=(True, f"bio with {CODE}"),
        existing="someoneelse",
    )

    assert calls.bind == []
    assert calls.grant == []
    content = interaction.edits[-1]["content"]
    assert "already verified with TikTok" in content


def test_code_not_in_bio_shows_bio_and_code(monkeypatch):
    view, interaction, calls = _run_click(
        monkeypatch,
        pending=_active_pending(),
        bio_result=(False, "my bio has no code"),
    )

    assert calls.bind == []
    assert calls.grant == []
    embed = interaction.edits[-1]["embed"]
    assert CODE in embed.description
    assert "my bio has no code" in embed.description
    assert interaction.edits[-1]["view"] is view


def test_click_after_success_does_not_mint_new_code(monkeypatch):
    """An old message clicked after success must not restart the code cycle."""
    view, interaction, calls = _run_click(
        monkeypatch,
        pending=None,
        bio_result=(True, CODE),
        existing="creator",
    )

    assert calls.create == []
    assert calls.verify == []
    assert calls.bind == []
    content = interaction.edits[-1]["content"]
    assert "already verified" in content.lower()


@pytest.mark.parametrize(
    "pending_row",
    [
        _active_pending(user="other", code="DM-2222", method="bio"),
        _active_pending(code="DM-9999"),
    ],
)
def test_copy_code_refuses_stale_message(monkeypatch, pending_row):
    """Copy Code must not reveal a code from another session."""
    monkeypatch.setattr(main, "get_verification_click_timeout", lambda: 2.0)
    monkeypatch.setattr(main, "get_pending_verification", lambda _uid: pending_row)

    async def scenario():
        view = main.BioVerificationView("creator", CODE)
        interaction = FakeInteraction()
        await view.copy_code.callback(interaction)
        return interaction

    interaction = asyncio.run(scenario())

    assert interaction.followup.sent, "must answer the click"
    assert "out of date" in interaction.followup.sent[0]["content"].lower()
    assert all(
        pending_row["code"] not in (m["content"] or "")
        for m in interaction.followup.sent
    )
