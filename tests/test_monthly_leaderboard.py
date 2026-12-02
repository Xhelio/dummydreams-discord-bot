import sqlite3
from datetime import datetime

import pytz

import db


def _current_month_prefix():
    return datetime.now(pytz.timezone("Asia/Jakarta")).strftime("%Y-%m")


def test_get_monthly_top_supporters_sums_current_month_only(monkeypatch):
    month = _current_month_prefix()
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE daily_tiktok_gifts "
        "(tiktok_user TEXT, display_name TEXT, coins INTEGER, date TEXT)"
    )
    conn.executemany(
        "INSERT INTO daily_tiktok_gifts VALUES (?, ?, ?, ?)",
        [
            ("alice", "Alice", 100, f"{month}-01"),
            ("alice", "Alice", 50, f"{month}-02"),
            ("bob", "Bob", 200, f"{month}-01"),
            ("carol", "Carol", 999, "2000-01-01"),
        ],
    )
    conn.commit()
    monkeypatch.setattr(db, "get_db_connection", lambda: conn)

    rows = db.get_monthly_top_supporters()

    assert [(row[0], row[2]) for row in rows] == [("bob", 200), ("alice", 150)]


def test_get_monthly_top_supporters_returns_empty_when_no_rows(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE daily_tiktok_gifts "
        "(tiktok_user TEXT, display_name TEXT, coins INTEGER, date TEXT)"
    )
    monkeypatch.setattr(db, "get_db_connection", lambda: conn)

    assert db.get_monthly_top_supporters() == []
