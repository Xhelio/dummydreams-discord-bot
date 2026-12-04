import os
import sqlite3
import tempfile
from datetime import datetime

import pytz

import db


def _seeded_conn_factory():
    """Return a factory that yields a fresh connection to one shared temp DB.

    ``get_coin_period_totals`` opens and closes a connection per call, so the
    factory must hand out a new connection each time while all of them point
    at the same seeded data.
    """
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE daily_tiktok_gifts "
        "(tiktok_user TEXT, display_name TEXT, coins INTEGER, date TEXT)"
    )
    wib = pytz.timezone("Asia/Jakarta")
    today = datetime.now(wib).strftime("%Y-%m-%d")
    month = datetime.now(wib).strftime("%Y-%m")
    conn.executemany(
        "INSERT INTO daily_tiktok_gifts VALUES (?, ?, ?, ?)",
        [
            ("alice", "Alice", 100, today),
            ("alice", "Alice", 50, f"{month}-01"),
            ("bob", "Bob", 999, "2000-01-01"),
            ("MIXEDCASE", "Mixed", 42, today),
        ],
    )
    conn.commit()
    conn.close()

    def factory():
        return sqlite3.connect(path)

    def cleanup():
        try:
            os.remove(path)
        except OSError:
            pass

    return factory, cleanup


def test_coin_period_totals_daily_and_monthly(monkeypatch):
    factory, cleanup = _seeded_conn_factory()
    try:
        monkeypatch.setattr(db, "get_db_connection", factory)
        assert db.get_coin_period_totals("Alice") == (100, 150)
        # bob has no coins in the current month
        assert db.get_coin_period_totals("bob") == (0, 0)
    finally:
        cleanup()


def test_coin_period_totals_case_insensitive_match(monkeypatch):
    factory, cleanup = _seeded_conn_factory()
    try:
        monkeypatch.setattr(db, "get_db_connection", factory)
        assert db.get_coin_period_totals("mixedcase") == (42, 42)
    finally:
        cleanup()


def test_coin_period_totals_blank_and_unknown_user(monkeypatch):
    factory, cleanup = _seeded_conn_factory()
    try:
        monkeypatch.setattr(db, "get_db_connection", factory)
        assert db.get_coin_period_totals("") == (0, 0)
        assert db.get_coin_period_totals(None) == (0, 0)
        assert db.get_coin_period_totals("@nobody") == (0, 0)
    finally:
        cleanup()
