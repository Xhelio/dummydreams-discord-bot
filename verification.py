import asyncio
import json
import random
import re
import ssl
import time

import httpx
from TikTokLive import TikTokLiveClient
from TikTokLive.client.web.web_client import FetchRoomIdAPIRoute

MOBILE_HEADERS = {
    "User-Agent": "com.zhiliaoapp.musically/2022600030 (Linux; U; Android 13; en_US; Pixel 7; Build/TQ3A.230805.001; Cronet/58.0.2991.0)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,id;q=0.8",
    "Cache-Control": "no-cache, no-store, max-age=0",
    "Pragma": "no-cache",
}


_USER_DETAIL_SCRIPT_RE = re.compile(
    r'<script[^>]*id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>',
    re.S,
)

_SSL_CONTEXT: ssl.SSLContext | None = None


def _get_ssl_context() -> ssl.SSLContext:
    """Return the process-wide TLS context, built exactly once."""
    global _SSL_CONTEXT
    if _SSL_CONTEXT is None:
        try:
            _SSL_CONTEXT = ssl.create_default_context()
        except Exception:  # pragma: no cover
            _SSL_CONTEXT = ssl.create_default_context()
    return _SSL_CONTEXT


# Prime at import time: module imports happen on the main thread before any
# event loop exists, so the one-time cost can never block the loop.
_get_ssl_context()


def _new_http_client() -> httpx.AsyncClient:
    """An ``AsyncClient`` that reuses the shared TLS context."""
    return httpx.AsyncClient(
        timeout=12, follow_redirects=True, verify=_get_ssl_context()
    )


def _signature_from_rehydration(html: str) -> str | None:
    """Read the profile signature from TikTok's structured page payload.

    The page embeds the profile as JSON; matching ``"signature"`` with a regex
    can pick an unrelated key (URL query strings contain ``x-signature=``), so
    the structured payload is tried first.
    """
    m = _USER_DETAIL_SCRIPT_RE.search(html or "")
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
    except Exception:
        return None
    user = (
        ((data.get("__DEFAULT_SCOPE__") or {}).get("webapp.user-detail") or {})
        .get("userInfo", {})
        .get("user", {})
    )
    if not isinstance(user, dict):
        return None
    # Only trust the profile object that actually belongs to this page.
    if "uniqueId" not in user and "nickname" not in user:
        return None
    value = user.get("signature")
    if not isinstance(value, str):
        value = user.get("bioDescription")
    return value if isinstance(value, str) else None


def _extract_bio_from_html(html: str) -> str | None:
    """Extract the profile bio/signature from TikTok page markup."""
    if not html:
        return None

    structured = _signature_from_rehydration(html)
    if structured is not None:
        return structured

    # Fallback for pages without the structured payload. Scan every match and
    # skip empty strings: an empty ``"signature":""`` before the real bio used
    # to win and make every bio verification fail.
    for key in ("signature", "bioDescription"):
        for m in re.finditer(rf'"{key}"\s*:\s*"((?:\\.|[^"\\])*)"', html):
            try:
                value = json.loads('"' + m.group(1) + '"')
            except Exception:
                value = m.group(1)
            if value:
                return str(value)
    return None


async def async_fetch_tiktok_bio(username: str) -> str:
    """
    Fetch a TikTok profile bio asynchronously.

    Uses cache-busting on every call so repeated "Verify Bio" clicks recheck the
    current profile instead of showing stale cached content.
    """
    u_clean = username.lower().lstrip("@")
    cache_bust = f"_cb={int(time.time() * 1000)}_{random.randint(1000, 9999)}"

    # Method 1: scrape the public profile page with no-cache headers.
    try:
        async with _new_http_client() as client:
            resp = await client.get(
                f"https://www.tiktok.com/@{u_clean}?{cache_bust}",
                headers=MOBILE_HEADERS,
            )
            if resp.status_code == 200:
                bio = _extract_bio_from_html(resp.text)
                if bio is not None:
                    return bio
            else:
                print(f"[Bio Scraper] HTTP {resp.status_code} for @{u_clean}")
    except Exception as e:
        print(f"[Bio Scraper] HTTP request error for @{u_clean}: {e}")

    # Method 2: fallback to TikTokLive internal client API.
    try:
        # httpx builds its TLS context synchronously; keep that off the loop.
        c = await asyncio.to_thread(TikTokLiveClient, unique_id=u_clean)
        data = await FetchRoomIdAPIRoute.fetch_user_room_data(c.web, u_clean)
        user_info = data.get("data", {}).get("user", {})
        bio = user_info.get("signature") or user_info.get("bioDescription")
        if bio is not None:
            return str(bio)
    except Exception as e:
        print(f"[Bio Scraper] TikTokLive fallback error for @{u_clean}: {e}")

    return ""


async def async_verify_tiktok_bio(username: str, expected_code: str) -> tuple[bool, str]:
    """
    Check whether expected_code exists in the TikTok bio for username.
    Returns (is_valid, current_bio).
    """
    bio = await async_fetch_tiktok_bio(username)
    if bio == "":
        return False, "(Bio not found or profile is private)"

    code_clean = expected_code.strip().lower()
    if code_clean in bio.lower():
        return True, bio

    return False, bio


async def async_fetch_tiktok_display_name(username: str) -> str:
    """Fetch a TikTok account display/nickname for use as the channel name."""
    u_clean = username.lower().lstrip("@")
    cache_bust = f"_cb={int(time.time() * 1000)}_{random.randint(1000, 9999)}"

    try:
        async with _new_http_client() as client:
            resp = await client.get(
                f"https://www.tiktok.com/@{u_clean}?{cache_bust}",
                headers=MOBILE_HEADERS,
            )
            if resp.status_code == 200:
                html = resp.text
                for key in ("nickname", "uniqueId"):
                    m = re.search(rf'"{key}"\s*:\s*"((?:\\.|[^"\\])*)"', html)
                    if m:
                        try:
                            value = json.loads('"' + m.group(1) + '"')
                        except Exception:
                            value = m.group(1)
                        if value and key == "nickname":
                            return str(value).strip()
                # Fallback: title tag often contains "Name (@user) | TikTok"
                m = re.search(r"<title>([^<]+)</title>", html, re.IGNORECASE)
                if m:
                    title = m.group(1)
                    title = re.sub(r"\s*\|\s*TikTok\s*$", "", title, flags=re.IGNORECASE).strip()
                    title = re.sub(r"\s*\(@[^)]+\)\s*$", "", title).strip()
                    if title and title.lower() not in ("tiktok", u_clean):
                        return title
    except Exception as e:
        print(f"[Profile Scraper] HTTP error for @{u_clean}: {e}")

    try:
        # httpx builds its TLS context synchronously; keep that off the loop.
        c = await asyncio.to_thread(TikTokLiveClient, unique_id=u_clean)
        data = await FetchRoomIdAPIRoute.fetch_user_room_data(c.web, u_clean)
        user_info = data.get("data", {}).get("user", {})
        name = user_info.get("nickname") or user_info.get("uniqueId")
        if name:
            return str(name).strip()
    except Exception as e:
        print(f"[Profile Scraper] TikTokLive fallback error for @{u_clean}: {e}")

    return u_clean


def fetch_tiktok_display_name(username: str) -> str:
    """Sync wrapper for Flask/admin routes."""
    try:
        return asyncio.run(async_fetch_tiktok_display_name(username))
    except RuntimeError:
        # Fallback if somehow called in a running loop context.
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(async_fetch_tiktok_display_name(username))
        finally:
            loop.close()
    except Exception as e:
        print(f"[Profile Scraper] Failed for @{username}: {e}")
        return (username or "").lower().lstrip("@")

