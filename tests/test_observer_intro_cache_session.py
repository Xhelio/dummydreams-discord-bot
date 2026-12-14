import observer


def _reset_intro_cache(username):
    observer._LAST_INTRO_TEXT.pop(username, None)
    observer._LAST_INTRO_ANALYZED.pop(username, None)


def test_clear_cached_live_intro_accepts_session_id(monkeypatch):
    queued = {}
    monkeypatch.setattr(observer, "queue_setting", lambda key, value: queued.update({key: value}))
    monkeypatch.setattr(observer, "_LAST_INTRO_TEXT", {"creator": "Yuca's here!"})

    # Regression: call sites pass a session id; the helper must accept it.
    observer.clear_cached_live_intro("Creator", "312")

    assert "creator" not in observer._LAST_INTRO_TEXT
    assert queued["last_live_intro_creator"] == ""
    assert queued["last_live_intro_at_creator"] == "0"
    assert queued["last_live_intro_session_creator"] == ""


def test_cached_intro_from_another_session_is_ignored(monkeypatch):
    stored = {
        "last_live_intro_session_creator": "309",
        "last_live_intro_creator": "Biu's here!",
        "last_live_intro_at_creator": "0",
    }
    monkeypatch.setattr(observer, "_LAST_INTRO_TEXT", {"creator": "Biu's here!"})
    monkeypatch.setattr(
        observer, "get_setting", lambda key, default=None: stored.get(key, default)
    )

    assert observer._get_cached_live_intro_text("creator", "312") == ""
    assert observer._get_cached_live_intro_text("creator", "309") == "Biu's here!"
