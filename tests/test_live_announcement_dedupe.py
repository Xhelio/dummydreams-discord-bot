"""Regression tests for live announcement de-duplication.

The bot must keep exactly one announcement message per TikTok account per
Discord channel. Duplicates used to survive when the announcement message could
not be deleted (transient Discord error) or when the stored message id was lost,
because the next trigger simply posted a second message.
"""

import asyncio
import time
from types import SimpleNamespace

import discord

import main


BOT_USER_ID = 999
CHANNEL_ID = 555
USER_KEY = "georgevilora"


class FakeEmbed:
    def __init__(self, url=""):
        self.url = url

    def to_dict(self):
        return {"url": self.url}


class FakeMessage:
    def __init__(self, message_id, content="", embeds=None, author_id=BOT_USER_ID):
        self.id = message_id
        self.content = content
        self.embeds = list(embeds or [])
        self.author = SimpleNamespace(id=author_id)
        self.edits = []
        self.deleted = False

    async def edit(self, content=None, embed=None):
        if content is not None:
            self.content = content
        if embed is not None:
            self.embeds = [embed]
        self.edits.append({"content": content, "embed": embed})
        return self

    async def delete(self):
        if self.deleted:
            raise RuntimeError("already deleted")
        self.deleted = True


class FakeChannel:
    def __init__(
        self, channel_id=CHANNEL_ID, messages=None, fetch_error=None, history_error=None
    ):
        self.id = channel_id
        self.messages = list(messages or [])
        self.sent = []
        self.history_scans = 0
        self.fetch_error = fetch_error
        self.history_error = history_error

    async def send(self, content, embed=None):
        message = FakeMessage(10_000 + len(self.sent), content, [embed] if embed else None)
        self.sent.append(message)
        self.messages.insert(0, message)
        return message

    async def fetch_message(self, message_id):
        if self.fetch_error is not None:
            raise self.fetch_error
        for message in self.messages:
            if str(message.id) == str(message_id):
                return message
        raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown Message")

    def history(self, limit=50):
        async def _iterate():
            self.history_scans += 1
            if self.history_error is not None:
                raise self.history_error
            for message in self.messages[:limit]:
                yield message

        return _iterate()


class FakeBot:
    user = SimpleNamespace(id=BOT_USER_ID)

    def __init__(self, channel):
        self.channel = channel

    def is_ready(self):
        return True

    async def wait_until_ready(self):
        return True

    def get_channel(self, channel_id):
        if int(channel_id) == int(self.channel.id):
            return self.channel
        return None

    async def fetch_channel(self, channel_id):
        return self.get_channel(channel_id)


def _announcement(message_id, *, content=None, account=USER_KEY):
    content = content or (
        "🔴 **Yuca just live!**\n"
        f"Currently streaming on **George Vilora** (@{account})\n\n"
        "Open the LIVE preview above to watch."
    )
    return FakeMessage(
        message_id,
        content,
        [FakeEmbed(f"https://www.tiktok.com/@{account}/live")],
    )


def _patch(monkeypatch, channel, sessions, *, per_channel=None):
    saved = []
    deleted_rows = []
    host_updates = []

    monkeypatch.setattr(main, "bot", FakeBot(channel))
    monkeypatch.setattr(main, "_announcement_duplicate_sweep_at", {})
    monkeypatch.setattr(main, "_announcement_duplicate_sweep_pending", set())
    monkeypatch.setattr(main, "get_announcement_channel_ids", lambda: [str(channel.id)])
    monkeypatch.setattr(
        main, "get_active_live_announcements_for_account", lambda username: list(sessions)
    )
    monkeypatch.setattr(
        main,
        "get_active_live_announcement",
        lambda username, channel_id: per_channel,
    )
    monkeypatch.setattr(
        main,
        "save_active_live_announcement",
        lambda username, channel_id, message_id, host=None: (
            saved.append((username, int(channel_id), int(message_id), host)) or True
        ),
    )
    monkeypatch.setattr(
        main,
        "delete_active_live_announcement",
        lambda username, channel_id=None: deleted_rows.append((username, channel_id)),
    )
    monkeypatch.setattr(
        main,
        "update_active_live_announcement_host",
        lambda username, host: host_updates.append((username, host)),
    )
    monkeypatch.setattr(main, "is_feature_enabled", lambda feature: True)

    async def _schedule_info(username, fresh_only=False):
        return ("Yuca", "George Vilora")

    monkeypatch.setattr(main, "get_schedule_info_async", _schedule_info)
    return saved, deleted_rows, host_updates


def _run(username=USER_KEY, is_live=True, host_name=None):
    async def _main():
        # Fresh lock per event loop; the module-level lock is bound on first use.
        main.NOTIFICATION_LOCK = asyncio.Lock()
        return await main.process_live_announcement(username, is_live, host_name)

    return asyncio.run(_main())


def test_adopts_existing_announcement_instead_of_posting_duplicate(monkeypatch):
    existing = _announcement(111)
    channel = FakeChannel(messages=[existing])
    saved, _, _ = _patch(monkeypatch, channel, sessions=[], per_channel=None)

    _run()

    assert channel.sent == [], "a second announcement must not be posted"
    assert saved == [(USER_KEY, CHANNEL_ID, 111, "Yuca")]
    assert existing.edits, "the adopted announcement should be edited in place"


def test_adoption_removes_older_duplicates(monkeypatch):
    newest = _announcement(222)
    older = _announcement(111)
    channel = FakeChannel(messages=[newest, older])
    saved, _, _ = _patch(monkeypatch, channel, sessions=[], per_channel=None)

    _run()

    assert channel.sent == []
    assert saved == [(USER_KEY, CHANNEL_ID, 222, "Yuca")]
    assert older.deleted is True
    assert newest.deleted is False


def test_adoption_ignores_messages_for_other_accounts(monkeypatch):
    other = _announcement(333, account="clarissadreams")
    channel = FakeChannel(messages=[other])
    saved, _, _ = _patch(monkeypatch, channel, sessions=[], per_channel=None)

    _run()

    assert other.deleted is False
    assert len(channel.sent) == 1, "unrelated announcements must not be adopted"
    assert saved == [(USER_KEY, CHANNEL_ID, channel.sent[0].id, "Yuca")]


def test_sweep_removes_orphan_duplicate_next_to_tracked_message(monkeypatch):
    tracked = _announcement(222)
    orphan = _announcement(111)
    channel = FakeChannel(messages=[tracked, orphan])
    session = {"channel_id": str(CHANNEL_ID), "message_id": "222", "host_name": "Yuca"}
    saved, deleted_rows, _ = _patch(
        monkeypatch, channel, sessions=[session], per_channel=session
    )

    _run()

    assert channel.sent == []
    assert saved == []
    assert orphan.deleted is True
    assert tracked.deleted is False
    assert deleted_rows == []


def test_offline_keeps_session_when_message_fetch_is_transient(monkeypatch):
    channel = FakeChannel(fetch_error=RuntimeError("temporarily unavailable"))
    session = {"channel_id": str(CHANNEL_ID), "message_id": "222", "host_name": "Yuca"}
    _, deleted_rows, _ = _patch(
        monkeypatch, channel, sessions=[session], per_channel=session
    )

    _run(is_live=False)

    assert deleted_rows == [], (
        "dropping the row while the message still exists would orphan it and "
        "make the next live post a duplicate"
    )


def test_offline_deletes_message_and_session(monkeypatch):
    existing = _announcement(222)
    channel = FakeChannel(messages=[existing])
    session = {"channel_id": str(CHANNEL_ID), "message_id": "222", "host_name": "Yuca"}
    _, deleted_rows, _ = _patch(
        monkeypatch, channel, sessions=[session], per_channel=session
    )

    _run(is_live=False)

    assert existing.deleted is True
    assert deleted_rows == [(USER_KEY, str(CHANNEL_ID))]


def test_offline_clears_session_when_message_is_already_missing(monkeypatch):
    channel = FakeChannel()
    session = {"channel_id": str(CHANNEL_ID), "message_id": "222", "host_name": "Yuca"}
    _, deleted_rows, _ = _patch(
        monkeypatch, channel, sessions=[session], per_channel=session
    )

    _run(is_live=False)

    assert deleted_rows == [(USER_KEY, str(CHANNEL_ID))]


def test_skips_send_when_history_scan_fails(monkeypatch):
    """A transient history error must not be treated as "no existing message".

    Blindly sending in that case is what allows a second announcement next to an
    orphan that the failed scan could not see.
    """
    channel = FakeChannel(history_error=RuntimeError("history temporarily unavailable"))
    saved, _, _ = _patch(monkeypatch, channel, sessions=[], per_channel=None)

    _run()

    assert channel.sent == [], "must not send without verifying channel history"
    assert saved == []
    assert (USER_KEY, str(CHANNEL_ID)) in main._announcement_duplicate_sweep_pending


def test_pending_sweep_bypasses_cooldown_after_send(monkeypatch):
    """Right after a send the duplicate sweep runs on the next trigger, not 10m later."""
    tracked = _announcement(222)
    orphan = _announcement(111)
    channel = FakeChannel(messages=[tracked, orphan])
    session = {"channel_id": str(CHANNEL_ID), "message_id": "222", "host_name": "Yuca"}
    _patch(monkeypatch, channel, sessions=[session], per_channel=session)
    key = (USER_KEY, str(CHANNEL_ID))
    # Pretend a sweep just completed within the cooldown window, with a send pending.
    main._announcement_duplicate_sweep_at[key] = time.monotonic()
    main._announcement_duplicate_sweep_pending.add(key)

    _run()

    assert orphan.deleted is True, "pending sweep must ignore the cooldown"
    assert tracked.deleted is False
    assert key not in main._announcement_duplicate_sweep_pending
