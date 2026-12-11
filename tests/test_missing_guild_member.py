"""Tests for slash-command handling in servers where the bot is not a member.

Discord keeps global commands visible in a guild when the app is installed with
the ``applications.commands`` scope only. The bot never joins, so every command
failed silently and Discord showed "The application did not respond". The tree
must now answer with an actionable notice instead.
"""
import asyncio
from types import SimpleNamespace

import discord

import main


class _FakeResponse:
    def __init__(self, done: bool = False):
        self._done = done
        self.sent = []
        self.followups = []

    def is_done(self) -> bool:
        return self._done

    async def send_message(self, content, ephemeral=False):
        self.sent.append((content, ephemeral))


class _FakeFollowup:
    def __init__(self):
        self.sent = []

    async def send(self, content, ephemeral=False):
        self.sent.append((content, ephemeral))


class _FakeGuild:
    def __init__(self, guild_id: int, unavailable: bool = False):
        self.id = guild_id
        self.name = f"Guild-{guild_id}"
        self.unavailable = unavailable


def _make_interaction(guild_id=123, guild=None, application_id=999, done=False):
    return SimpleNamespace(
        guild=guild if guild is not None else _FakeGuild(guild_id),
        guild_id=guild_id,
        application_id=application_id,
        channel_id=456,
        type=discord.InteractionType.application_command,
        data={"name": "rules"},
        user=SimpleNamespace(id=1, name="tester", display_name="tester"),
        channel=None,
        response=_FakeResponse(done=done),
        followup=_FakeFollowup(),
    )


def _new_tree():
    # interaction_check only uses static helpers, so __init__ (which needs a
    # real client) is unnecessary.
    return object.__new__(main._LoggingCommandTree)


def _run(coro):
    return asyncio.run(coro)


def test_unavailable_guild_gets_invite_notice(monkeypatch):
    monkeypatch.setattr(main, "guild_commands_allowed", lambda _gid: True)
    interaction = _make_interaction(guild=_FakeGuild(123, unavailable=True))

    allowed = _run(_new_tree().interaction_check(interaction))

    assert allowed is False
    assert len(interaction.response.sent) == 1
    content, ephemeral = interaction.response.sent[0]
    assert ephemeral is True
    assert "not a member of this server" in content
    assert "client_id=999" in content
    assert "guild_id=123" in content
    assert "scope=bot%20applications.commands" in content


def test_whitelist_denial_still_blocks(monkeypatch):
    monkeypatch.setattr(main, "guild_commands_allowed", lambda _gid: False)
    interaction = _make_interaction(guild=_FakeGuild(123))

    allowed = _run(_new_tree().interaction_check(interaction))

    assert allowed is False
    content, ephemeral = interaction.response.sent[0]
    assert "not active in this server" in content
    assert ephemeral is True


def test_allowed_guild_passes_without_notice(monkeypatch):
    monkeypatch.setattr(main, "guild_commands_allowed", lambda _gid: True)
    interaction = _make_interaction(guild=_FakeGuild(123))

    allowed = _run(_new_tree().interaction_check(interaction))

    assert allowed is True
    assert interaction.response.sent == []


def test_notice_uses_followup_when_already_acknowledged(monkeypatch):
    monkeypatch.setattr(main, "guild_commands_allowed", lambda _gid: False)
    interaction = _make_interaction(guild=_FakeGuild(123), done=True)

    allowed = _run(_new_tree().interaction_check(interaction))

    assert allowed is False
    assert interaction.response.sent == []
    assert interaction.followup.sent


def test_notice_failure_is_logged_not_raised(monkeypatch):
    monkeypatch.setattr(main, "guild_commands_allowed", lambda _gid: False)
    interaction = _make_interaction(guild=_FakeGuild(123))

    async def _boom(*_args, **_kwargs):
        raise discord.HTTPException(SimpleNamespace(status=500, reason="boom"), "boom")

    interaction.response.send_message = _boom

    # Must not raise: a failed notice should only be logged.
    allowed = _run(_new_tree().interaction_check(interaction))
    assert allowed is False
