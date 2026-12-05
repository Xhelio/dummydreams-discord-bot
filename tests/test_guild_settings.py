import json

import db


def _fake_store(monkeypatch):
    """Replace db.get_setting / db.set_setting / db.queue_setting with an in-memory
    dict so the namespaced guild helpers can be tested without a database."""
    store = {}

    def fake_get(key, default=None):
        return store.get(key, default)

    def fake_set(key, value):
        store[key] = str(value)

    def fake_queue(key, value):
        store[key] = str(value)
        return True

    monkeypatch.setattr(db, "get_setting", fake_get)
    monkeypatch.setattr(db, "set_setting", fake_set)
    monkeypatch.setattr(db, "queue_setting", fake_queue)
    return store


def test_guild_setting_falls_back_to_global(monkeypatch):
    store = _fake_store(monkeypatch)
    store["admin_role_ids"] = json.dumps([111, 222])

    # Guild 1 has no override -> inherits the global value.
    assert db.get_guild_setting(1, "admin_role_ids") == "[111, 222]"
    # Guild 2 gets a per-server override.
    db.set_guild_setting(2, "admin_role_ids", json.dumps([333]))
    assert db.get_guild_setting(2, "admin_role_ids") == "[333]"
    # Global is unaffected by the override.
    assert db.get_guild_setting(None, "admin_role_ids") == "[111, 222]"
    # The override is stored under a namespaced key, never the global key.
    assert store.get("guild:2:admin_role_ids") == "[333]"
    assert store.get("admin_role_ids") == "[111, 222]"


def test_guild_setting_default_when_nothing_configured(monkeypatch):
    _fake_store(monkeypatch)
    assert db.get_guild_setting(9, "nonexistent") is None
    assert db.get_guild_setting(9, "nonexistent", "DEF") == "DEF"


def test_guild_int_list_parses_override_and_fallback(monkeypatch):
    store = _fake_store(monkeypatch)
    store["verified_role_ids"] = json.dumps([5, 6])
    db.set_guild_setting(2, "verified_role_ids", json.dumps([9]))

    assert db.get_guild_int_list(1, "verified_role_ids") == [5, 6]
    assert db.get_guild_int_list(2, "verified_role_ids") == [9]
    assert db.get_guild_int_list(None, "verified_role_ids") == [5, 6]


def test_guild_setting_exact_detects_real_override(monkeypatch):
    _fake_store(monkeypatch)
    store = {}
    # Exact read only sees a guild's own namespaced key (no global fallback).
    assert db.get_guild_setting_exact(1, "leaderboard_channel_id") is None
    db.set_guild_setting(1, "leaderboard_channel_id", "123")
    assert db.get_guild_setting_exact(1, "leaderboard_channel_id") == "123"
    assert db.get_guild_setting_exact(2, "leaderboard_channel_id") is None
