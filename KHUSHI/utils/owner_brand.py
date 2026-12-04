"""Shared helper so the Powered By owner mention is clickable for every Telegram user."""

import os
import re

from config import OWNER_ID, OWNER_USERNAME

_LEGACY_MENTION_URL = "tg://user?id=8867554878"
_BRAND_DISPLAY = "𝚱 𝚮 𝐔 𝛅 𝚮 𝚰"

_resolved_url: str = ""


def _fallback_url() -> str:
    env_url = os.getenv("POWERED_BY_URL", "").strip()
    if env_url:
        return env_url
    if OWNER_USERNAME:
        return f"https://t.me/{OWNER_USERNAME.strip().lstrip('@')}"
    return _LEGACY_MENTION_URL


def get_powered_by_url() -> str:
    return _resolved_url or _fallback_url()


def get_powered_by_link() -> str:
    return f'<a href="{get_powered_by_url()}">{_BRAND_DISPLAY}</a>'


def apply_powered_by(text: str) -> str:
    """Replace any user-ID-only tg://user mention of the owner with the public link."""
    if not text or _LEGACY_MENTION_URL not in text:
        return text
    return text.replace(_LEGACY_MENTION_URL, get_powered_by_url())


async def init_powered_by(client) -> str:
    """Resolve the owner's public @username via Telegram so everyone can click the mention."""
    global _resolved_url
    env_url = os.getenv("POWERED_BY_URL", "").strip()
    if env_url:
        _resolved_url = env_url
        return _resolved_url

    for uid in (8867554878, OWNER_ID):
        try:
            user = await client.get_users(uid)
            uname = getattr(user, "username", None)
            if uname:
                _resolved_url = f"https://t.me/{uname.lstrip('@')}"
                return _resolved_url
        except Exception:
            continue

    _resolved_url = _fallback_url()
    return _resolved_url
