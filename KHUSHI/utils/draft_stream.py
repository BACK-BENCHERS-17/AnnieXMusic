"""Telegram Bot API 9.3+ `sendMessageDraft` streaming animation helper."""

import asyncio
import logging
import random
from typing import Iterable, Optional

import httpx

from config import BOT_TOKEN

_log = logging.getLogger(__name__)
_API_BASE = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessageDraft"

_client: Optional[httpx.AsyncClient] = None


def _get_client() -> httpx.AsyncClient:
    """Return a shared HTTP/2 client for low-latency Bot API draft calls."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(4.0, connect=2.5),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
    return _client


def new_draft_id() -> int:
    """Return a valid non-zero positive 32-bit draft_id."""
    return random.randint(1, 2_147_483_647)


async def send_message_draft(
    chat_id: int,
    draft_id: int,
    text: str,
    parse_mode: str = "HTML",
) -> bool:
    """Send or smoothly update an ephemeral Bot API message draft in private chat."""
    if not BOT_TOKEN or not chat_id or not draft_id or not text:
        return False
    payload = {
        "chat_id": int(chat_id),
        "draft_id": int(draft_id),
        "text": text,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    try:
        res = await _get_client().post(_API_BASE, json=payload)
        if res.status_code == 200:
            data = res.json()
            return bool(data.get("ok"))
        _log.debug("[Draft] HTTP %s: %s", res.status_code, res.text[:200])
    except asyncio.CancelledError:
        raise
    except Exception as e:
        _log.debug("[Draft] sendMessageDraft failed: %s", e)
    return False


async def stream_draft_sequence(
    chat_id: int,
    stages: Iterable[str],
    *,
    delay: float = 0.42,
    draft_id: Optional[int] = None,
    parse_mode: str = "HTML",
) -> int:
    """Stream multiple progressive draft stages with the same draft_id."""
    did = draft_id or new_draft_id()
    items = [s for s in stages if s]
    for idx, text in enumerate(items):
        ok = await send_message_draft(chat_id, did, text, parse_mode=parse_mode)
        if not ok and idx == 0:
            # Skip remaining sleeps if Bot API / chat does not accept drafts.
            break
        if idx < len(items) - 1:
            await asyncio.sleep(delay)
    return did
