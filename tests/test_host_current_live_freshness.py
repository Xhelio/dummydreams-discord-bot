import sqlite3
from datetime import datetime, timedelta

import pytz

import db

WIB = pytz.timezone("Asia/Jakarta")


def _prepare(path, start_offset_seconds=300, detected_offset_from_start=-3):
    now = datetime.now(WIB)
    started = now - timedelta(seconds=start_offset_seconds)
    detected = started + timedelta(seconds=detected_offset_from_start)
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE live_sessions ("
            "session_id INTEGER PRIMARY KEY, tiktok_username TEXT, start_time TEXT, "
            "end_time TEXT, last_seen_at TEXT)"
        )
        conn.execute(
            "INSERT INTO live_sessions (session_id, tiktok_username, start_time, end_time, last_seen_at) "
            "VALUES (1, 'creator', ?, NULL, ?)",
            (
                started.strftime("%Y-%m-%d %H:%M:%S"),
                now.strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return detected


def test_host_detected_seconds_before_session_start_counts_as_current(tmp_path, monkeypatch):
    path = tmp_path / "host-fresh.sqlite3"
    detected = _prepare(path)
    monkeypatch.setattr(db, "get_db_connection", lambda: sqlite3.connect(path))
    monkeypatch.setattr(
        db,
        "get_setting",
        lambda key, default=None: (
            detected.strftime("%Y-%m-%d %H:%M:%S") if key.startswith("current_host_at_") else default
        ),
    )

    assert db.host_belongs_to_current_live("creator") is True


def test_host_from_previous_live_is_stale(tmp_path, monkeypatch):
    path = tmp_path / "host-stale.sqlite3"
    detected = _prepare(path, start_offset_seconds=6000, detected_offset_from_start=-3600)
    monkeypatch.setattr(db, "get_db_connection", lambda: sqlite3.connect(path))
    monkeypatch.setattr(
        db,
        "get_setting",
        lambda key, default=None: (
            detected.strftime("%Y-%m-%d %H:%M:%S") if key.startswith("current_host_at_") else default
        ),
    )

    assert db.host_belongs_to_current_live("creator") is False


def test_no_open_session_means_host_is_not_current(tmp_path, monkeypatch):
    path = tmp_path / "host-closed.sqlite3"
    detected = _prepare(path)
    conn = sqlite3.connect(path)
    conn.execute("UPDATE live_sessions SET end_time = ?", (detected.strftime("%Y-%m-%d %H:%M:%S"),))
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "get_db_connection", lambda: sqlite3.connect(path))
    monkeypatch.setattr(
        db,
        "get_setting",
        lambda key, default=None: (
            detected.strftime("%Y-%m-%d %H:%M:%S") if key.startswith("current_host_at_") else default
        ),
    )

    assert db.host_belongs_to_current_live("creator") is False
