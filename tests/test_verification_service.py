"""Tests for the verification helpers extracted into ``services.verification``."""

import time

import services.verification as verification


def test_click_timeout_clamps_to_supported_range(monkeypatch):
    monkeypatch.setattr(verification, "get_setting", lambda *a, **k: "1")
    assert verification.get_verification_click_timeout() == 5.0

    monkeypatch.setattr(verification, "get_setting", lambda *a, **k: "9999")
    assert verification.get_verification_click_timeout() == 120.0


def test_click_timeout_falls_back_on_bad_value(monkeypatch):
    monkeypatch.setattr(verification, "get_setting", lambda *a, **k: "not-a-number")
    assert verification.get_verification_click_timeout() == 45.0


def test_coin_only_config_normalises_values(monkeypatch):
    monkeypatch.setattr(verification, "get_bool_setting", lambda *a, **k: True)
    monkeypatch.setattr(verification, "get_setting", lambda *a, **k: "-5")

    config = verification.get_coin_only_verification_config()

    assert config == {"enabled": True, "min_coins": 0}


def test_coin_only_config_defaults(monkeypatch):
    def missing(*args, **kwargs):
        raise ValueError("settings unavailable")

    monkeypatch.setattr(verification, "get_bool_setting", missing)
    monkeypatch.setattr(verification, "get_setting", missing)

    assert verification.get_coin_only_verification_config() == {
        "enabled": False,
        "min_coins": 100,
    }


def test_live_pending_cache_roundtrip():
    verification._drop_live_pending("@Sample_User")

    assert verification._has_live_pending("sample_user") is False

    verification._cache_live_pending("@Sample_User")

    assert verification._has_live_pending("sample_user") is True

    verification._drop_live_pending("SAMPLE_USER")

    assert verification._has_live_pending("sample_user") is False


def test_live_pending_cache_expires(monkeypatch):
    verification._cache_live_pending("expired_user")
    verification._LIVE_PENDING_CACHE["expired_user"] = time.time() - 1

    assert verification._has_live_pending("expired_user") is False
    assert "expired_user" not in verification._LIVE_PENDING_CACHE


def test_is_welcome_message_matches_greetings():
    assert verification.is_welcome_message("Hello everyone!") is True
    assert verification.is_welcome_message("good morning chat") is True
    assert verification.is_welcome_message("what is this gift") is False
    assert verification.is_welcome_message("") is False
