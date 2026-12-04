"""Built-in Render/cloud keep-alive uptimer (direct + Cloudflare Worker external relay)."""

import asyncio
import logging
import os
from urllib.parse import quote

import aiohttp

from KHUSHI.utils.weburl import get_web_url

_log = logging.getLogger(__name__)

_DEFAULT_INTERVAL_SEC = 240  # 4 minutes (Render sleeps after 15 min inactivity)


def resolve_keepalive_url() -> str:
    """Resolve the public health URL to keep the Render instance awake."""
    for raw in (
        os.getenv("KEEPALIVE_URL", ""),
        os.getenv("RENDER_EXTERNAL_URL", ""),
        os.getenv("RENDER_EXTERNAL_HOSTNAME", ""),
        os.getenv("WEB_APP_URL", ""),
        get_web_url(),
    ):
        candidate = (raw or "").strip()
        if not candidate:
            continue
        if not candidate.startswith(("http://", "https://")):
            candidate = f"https://{candidate}"
        base = candidate.rstrip("/")
        if base.endswith("/health"):
            return base
        return f"{base}/health"
    return ""


async def _ping_once(
    session: aiohttp.ClientSession,
    target_url: str,
    cf_base: str,
    cf_key: str,
) -> tuple[bool, bool]:
    """Send direct + Cloudflare external edge keep-alive pings."""
    direct_ok = False
    relay_ok = False

    if target_url:
        try:
            async with session.get(
                target_url,
                headers={"User-Agent": "KhushiUptimer/1.0"},
                timeout=aiohttp.ClientTimeout(total=12),
            ) as resp:
                direct_ok = 200 <= resp.status < 400
        except Exception as err:
            _log.debug("[Uptimer] direct ping failed for %s: %s", target_url, err)

    if cf_base and target_url.startswith("https://"):
        relay_endpoint = f"{cf_base}/api/uptime-ping?url={quote(target_url, safe='')}"
        headers = {"User-Agent": "KhushiUptimer/1.0"}
        if cf_key:
            headers["x-api-key"] = cf_key
        try:
            async with session.get(
                relay_endpoint,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    relay_ok = bool(data.get("ok"))
        except Exception as err:
            _log.debug("[Uptimer] CF relay ping failed for %s: %s", target_url, err)

    return direct_ok, relay_ok


async def run_uptimer() -> None:
    """Background keep-alive loop preventing Render free-tier spin-down."""
    enabled = os.getenv("KEEPALIVE_ENABLED", "true").strip().lower()
    if enabled in ("0", "false", "no", "off"):
        _log.info("[Uptimer] disabled via KEEPALIVE_ENABLED=%s", enabled)
        return

    try:
        interval = max(60, int(os.getenv("KEEPALIVE_INTERVAL_SEC", str(_DEFAULT_INTERVAL_SEC))))
    except ValueError:
        interval = _DEFAULT_INTERVAL_SEC

    target_url = resolve_keepalive_url()
    if not target_url:
        _log.info("[Uptimer] no public URL detected (set RENDER_EXTERNAL_URL or KEEPALIVE_URL)")
        return

    try:
        from config import CF_YT_API_KEY, CF_YT_API_URL
    except Exception:
        CF_YT_API_URL = os.getenv("CF_YT_API_URL", "").strip()
        CF_YT_API_KEY = os.getenv("CF_YT_API_KEY", "").strip()

    cf_base = (CF_YT_API_URL or "").strip().rstrip("/")
    cf_key = (CF_YT_API_KEY or "").strip()

    _log.info(
        "[Uptimer] active for %s (every %ss | external_relay=%s)",
        target_url,
        interval,
        bool(cf_base),
    )

    # Allow webserver & Telegram startup to settle before first external ping
    await asyncio.sleep(10)

    failures = 0
    logged_first = False
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                direct_ok, relay_ok = await _ping_once(session, target_url, cf_base, cf_key)
                if direct_ok or relay_ok:
                    failures = 0
                    if not logged_first:
                        _log.info(
                            "[Uptimer] keep-alive healthy (direct=%s, cf_relay=%s)",
                            direct_ok,
                            relay_ok,
                        )
                        logged_first = True
                else:
                    failures += 1
                    if failures >= 3:
                        _log.warning(
                            "[Uptimer] %s consecutive keep-alive misses for %s",
                            failures,
                            target_url,
                        )
            except asyncio.CancelledError:
                raise
            except Exception as err:
                _log.debug("[Uptimer] loop error: %s", err)

            await asyncio.sleep(interval)
