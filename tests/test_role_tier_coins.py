import asyncio
import sqlite3

import db


def _connection_factory(path):
    return lambda: sqlite3.connect(path, timeout=5)


def _create_schema(path):
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE role_tiers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_key TEXT NOT NULL DEFAULT 'reset',
                tier_name TEXT NOT NULL,
                role_id TEXT NOT NULL,
                min_coins INTEGER NOT NULL DEFAULT 0,
                sort_order INTEGER DEFAULT 0
            );
            CREATE TABLE user_mappings (
                discord_id TEXT PRIMARY KEY,
                tiktok_user TEXT UNIQUE
            );
            CREATE TABLE tiktok_gifts (
                tiktok_user TEXT PRIMARY KEY,
                display_name TEXT,
                total_coins INTEGER DEFAULT 0
            );
            CREATE TABLE bot_settings (
                key TEXT PRIMARY KEY,
                value TEXT
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_update_role_tier_changes_min_coins_in_place(tmp_path, monkeypatch):
    path = tmp_path / "tiers.sqlite3"
    _create_schema(path)
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO role_tiers (group_key, tier_name, role_id, min_coins) "
        "VALUES ('reset', 'Tier 1', '123', 100)"
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "get_db_connection", _connection_factory(path))

    assert db.update_role_tier(1, min_coins=2500) is True

    conn = sqlite3.connect(path)
    try:
        row = conn.execute(
            "SELECT group_key, tier_name, role_id, min_coins FROM role_tiers WHERE id = 1"
        ).fetchone()
    finally:
        conn.close()
    assert row == ("reset", "Tier 1", "123", 2500)


def test_update_role_tier_clamps_negative_and_can_change_role(tmp_path, monkeypatch):
    path = tmp_path / "tiers-2.sqlite3"
    _create_schema(path)
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO role_tiers (group_key, tier_name, role_id, min_coins) "
        "VALUES ('permanent', 'Tier 1', '123', 100)"
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "get_db_connection", _connection_factory(path))

    assert db.update_role_tier(1, min_coins=-50, role_id="999") is True

    conn = sqlite3.connect(path)
    try:
        row = conn.execute(
            "SELECT role_id, min_coins FROM role_tiers WHERE id = 1"
        ).fetchone()
    finally:
        conn.close()
    assert row == ("999", 0)


def test_update_role_tier_reports_missing_tier(tmp_path, monkeypatch):
    path = tmp_path / "tiers-missing.sqlite3"
    _create_schema(path)
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO role_tiers (group_key, tier_name, role_id, min_coins) "
        "VALUES ('reset', 'Tier 1', '123', 100)"
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "get_db_connection", _connection_factory(path))

    assert db.update_role_tier(999, min_coins=2500, role_id="999") is False
    assert db.update_role_tier(1) is False
    assert db.get_role_tier(1)["role_id"] == "123"
    assert db.get_role_tier(999) is None


def test_get_all_user_coin_totals_includes_zero_coin_members(tmp_path, monkeypatch):
    path = tmp_path / "coins.sqlite3"
    _create_schema(path)
    conn = sqlite3.connect(path)
    conn.executemany(
        "INSERT INTO user_mappings (discord_id, tiktok_user) VALUES (?, ?)",
        [("111", "alice"), ("222", "bob")],
    )
    conn.execute(
        "INSERT INTO tiktok_gifts (tiktok_user, display_name, total_coins) "
        "VALUES ('Alice', 'Alice', 500)"
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "get_db_connection", _connection_factory(path))

    rows = db.get_all_user_coin_totals()

    assert rows == [("111", "alice", 500), ("222", "bob", 0)]


def test_reconcile_tier_roles_syncs_every_mapping_without_announcements(monkeypatch):
    calls = []
    monkeypatch.setattr(
        db,
        "get_all_user_coin_totals",
        lambda: [("111", "alice", 500), ("222", "bob", 0)],
    )
    monkeypatch.setattr(db, "is_feature_enabled", lambda key: True)
    monkeypatch.setattr(db, "get_bool_setting", lambda key, default=True: True)
    def _fake_tier_settings():
        return {"announce": False, "announce_channel_id": ""}
    def _fake_role_tiers(group_key=None):
        return [
            {"id": 1, "group_key": "reset", "tier_name": "Tier 1", "role_id": "123", "min_coins": 100, "sort_order": 0}
        ]
    async def _fake_discord_id(tiktok_user):
        return {"alice": "111", "bob": "222"}.get(tiktok_user)
    async def _fake_user_mapping(discord_id):
        return {"group_key": "reset"} if discord_id in ("111", "222") else None
    monkeypatch.setattr(db, "get_tier_settings", _fake_tier_settings)
    monkeypatch.setattr(db, "get_role_tiers", _fake_role_tiers)
    monkeypatch.setattr(db, "get_discord_id_from_tiktok", _fake_discord_id)
    monkeypatch.setattr(db, "get_user_mapping", _fake_user_mapping)
    monkeypatch.setattr(db, "log_activity_event", lambda *args, **kwargs: None)

    # Import service after monkeypatches so it uses the patched functions
    # Clear any cached module to ensure fresh import with patched db functions
    import sys
    for mod in list(sys.modules):
        if mod.startswith("services.role_tiers"):
            del sys.modules[mod]
    import services.role_tiers as role_tiers

    async def fake_assign(tiktok_user, total_coins, discord_id=None, announce=True):
        calls.append((tiktok_user, total_coins, discord_id, announce))

    monkeypatch.setattr(role_tiers, "auto_assign_role", fake_assign)

    class FakeBot:
        def is_ready(self):
            return True

    monkeypatch.setattr(role_tiers, "get_bot", lambda: FakeBot())

    async def run():
        # Recreate the lock so this test can use its own event loop.
        role_tiers._TIER_RECONCILE_LOCK = asyncio.Lock()
        return await role_tiers.reconcile_tier_roles("unit test")

    synced = asyncio.run(run())

    assert synced == 2
    assert calls == [
        ("alice", 500, "111", False),
        ("bob", 0, "222", False),
    ]
