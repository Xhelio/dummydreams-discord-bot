import asyncio
import json
from types import SimpleNamespace

import pytest

import verification


class FakeResponse:
    def __init__(self, status_code=200, text=""):
        self.status_code = status_code
        self.text = text


class FakeAsyncClient:
    def __init__(self, response=None, error=None, **kwargs):
        self.response = response
        self.error = error
        self.kwargs = kwargs
        self.request = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def get(self, url, headers):
        self.request = (url, headers)
        if self.error:
            raise self.error
        return self.response


def _mock_http(monkeypatch, response=None, error=None):
    client = FakeAsyncClient(response=response, error=error)
    monkeypatch.setattr(
        verification.httpx,
        "AsyncClient",
        lambda **kwargs: client,
    )
    return client


def _mock_tiktoklive_fallback(monkeypatch, data=None, error=None):
    client = SimpleNamespace(web=object())

    async def fake_to_thread(func, **kwargs):
        assert func is verification.TikTokLiveClient
        assert kwargs == {"unique_id": "creator"}
        return client

    async def fake_fetch_user_room_data(web, username):
        assert web is client.web
        assert username == "creator"
        if error:
            raise error
        return data if data is not None else {}

    monkeypatch.setattr(verification.asyncio, "to_thread", fake_to_thread)
    monkeypatch.setattr(
        verification.FetchRoomIdAPIRoute,
        "fetch_user_room_data",
        staticmethod(fake_fetch_user_room_data),
    )


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("", None),
        ("<html>no profile metadata</html>", None),
        ('{"signature":"hello world"}', "hello world"),
        ('{"bioDescription":"second field"}', "second field"),
        (r'{"signature":"bad\\q"}', r"bad\q"),
        ('{"signature":"first","bioDescription":"second"}', "first"),
    ],
)
def test_extract_bio_from_html(html, expected):
    assert verification._extract_bio_from_html(html) == expected


def test_extract_bio_skips_empty_signature_before_real_bio():
    """An empty ``"signature":""`` must not shadow the real bio.

    Regression: the first regex match won, so any page whose payload contained
    an empty signature (or a URL with ``x-signature=``) made every bio
    verification fail with "text not found".
    """
    assert (
        verification._extract_bio_from_html(
            '{"signature":"","bioDescription":"real bio"}'
        )
        == "real bio"
    )


def test_extract_bio_prefers_structured_profile_payload():
    payload = {
        "__DEFAULT_SCOPE__": {
            "webapp.user-detail": {
                "userInfo": {"user": {"uniqueId": "creator", "signature": "structured bio"}}
            }
        }
    }
    html = (
        '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'
        + json.dumps(payload)
        + "</script>"
        '<div data-url="https://cdn.example/x.jpg?x-signature=wrong"></div>'
    )

    assert verification._extract_bio_from_html(html) == "structured bio"


def test_extract_bio_uses_empty_structured_bio():
    payload = {
        "__DEFAULT_SCOPE__": {
            "webapp.user-detail": {
                "userInfo": {"user": {"uniqueId": "creator", "signature": ""}}
            }
        }
    }
    html = (
        '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">'
        + json.dumps(payload)
        + "</script>"
    )

    assert verification._extract_bio_from_html(html) == ""


def test_extract_bio_ignores_unrelated_signature_in_urls():
    html = 'https://cdn.example/a.jpg?x-signature=abc&t=1 "signature":"the real bio"'
    assert verification._extract_bio_from_html(html) == "the real bio"


def test_async_fetch_tiktok_bio_returns_scraped_bio(monkeypatch):
    client = _mock_http(
        monkeypatch,
        response=FakeResponse(text='{"signature":"  hello  "}'),
    )

    result = asyncio.run(verification.async_fetch_tiktok_bio("@Creator"))

    assert result == "  hello  "
    assert client.request[0].startswith("https://www.tiktok.com/@creator?")
    assert client.request[1] == verification.MOBILE_HEADERS


def test_async_fetch_tiktok_bio_uses_tiktoklive_after_non_200(monkeypatch):
    _mock_http(monkeypatch, response=FakeResponse(status_code=503))
    _mock_tiktoklive_fallback(
        monkeypatch,
        {"data": {"user": {"signature": "fallback bio"}}},
    )

    assert asyncio.run(verification.async_fetch_tiktok_bio("@Creator")) == "fallback bio"


def test_async_fetch_tiktok_bio_uses_tiktoklive_after_http_exception(monkeypatch):
    _mock_http(monkeypatch, error=RuntimeError("network unavailable"))
    _mock_tiktoklive_fallback(
        monkeypatch,
        {"data": {"user": {"bioDescription": "fallback description"}}},
    )

    assert asyncio.run(verification.async_fetch_tiktok_bio("Creator")) == "fallback description"


def test_async_fetch_tiktok_bio_returns_empty_when_all_sources_fail(monkeypatch):
    _mock_http(monkeypatch, response=FakeResponse(status_code=403))
    _mock_tiktoklive_fallback(monkeypatch, error=RuntimeError("fallback unavailable"))

    assert asyncio.run(verification.async_fetch_tiktok_bio("@Creator")) == ""


@pytest.mark.parametrize(
    ("bio", "expected_code", "expected"),
    [
        ("Please verify with ABC-123", " abc-123 ", (True, "Please verify with ABC-123")),
        ("different code", "ABC-123", (False, "different code")),
        ("", "ABC-123", (False, "(Bio not found or profile is private)")),
    ],
)
def test_async_verify_tiktok_bio(monkeypatch, bio, expected_code, expected):
    async def fake_fetch(username):
        assert username == "@Creator"
        return bio

    monkeypatch.setattr(verification, "async_fetch_tiktok_bio", fake_fetch)

    assert asyncio.run(verification.async_verify_tiktok_bio("@Creator", expected_code)) == expected


def test_async_fetch_display_name_prefers_nickname(monkeypatch):
    client = _mock_http(
        monkeypatch,
        response=FakeResponse(text='{"nickname":"  Creator Name  ","uniqueId":"creator"}'),
    )

    assert asyncio.run(verification.async_fetch_tiktok_display_name("@Creator")) == "Creator Name"
    assert client.request[0].startswith("https://www.tiktok.com/@creator?")


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("<title>Creator Name (@creator) | TikTok</title>", "Creator Name"),
        ("<TITLE>Creator Name | tiktok</TITLE>", "Creator Name"),
    ],
)
def test_async_fetch_display_name_uses_title_fallback(monkeypatch, html, expected):
    _mock_http(monkeypatch, response=FakeResponse(text=html))

    assert asyncio.run(verification.async_fetch_tiktok_display_name("Creator")) == expected


def test_async_fetch_display_name_uses_tiktoklive_fallback(monkeypatch):
    _mock_http(monkeypatch, response=FakeResponse(text="<html>profile blocked</html>"))
    _mock_tiktoklive_fallback(
        monkeypatch,
        {"data": {"user": {"nickname": "Fallback Name"}}},
    )

    assert asyncio.run(verification.async_fetch_tiktok_display_name("@Creator")) == "Fallback Name"


def test_async_fetch_display_name_returns_normalized_username_when_unavailable(monkeypatch):
    _mock_http(monkeypatch, response=FakeResponse(status_code=404))
    _mock_tiktoklive_fallback(monkeypatch, data={"data": {"user": {}}})

    assert asyncio.run(verification.async_fetch_tiktok_display_name("@Creator")) == "creator"


def test_async_fetch_display_name_uses_unique_id_from_tiktoklive(monkeypatch):
    _mock_http(monkeypatch, response=FakeResponse(text="<html>blocked</html>"))
    _mock_tiktoklive_fallback(
        monkeypatch,
        {"data": {"user": {"uniqueId": "fallback-id"}}},
    )

    assert asyncio.run(verification.async_fetch_tiktok_display_name("Creator")) == "fallback-id"


def test_fetch_display_name_sync_wrapper(monkeypatch):
    async def fake_fetch(username):
        assert username == "@Creator"
        return "Creator Name"

    monkeypatch.setattr(verification, "async_fetch_tiktok_display_name", fake_fetch)

    assert verification.fetch_tiktok_display_name("@Creator") == "Creator Name"


def test_fetch_display_name_sync_wrapper_falls_back_on_unexpected_error(monkeypatch):
    def fail_run(coro):
        coro.close()
        raise ValueError("event loop unavailable")

    monkeypatch.setattr(verification.asyncio, "run", fail_run)

    assert verification.fetch_tiktok_display_name("@Creator") == "creator"
