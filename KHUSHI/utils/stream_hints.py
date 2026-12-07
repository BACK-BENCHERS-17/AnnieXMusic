"""Bounded in-memory probe metadata hints for resolved stream URLs.

Allows PyTgCalls `check_stream` to avoid spawning an `ffprobe` OS subprocess
and extra HTTP probes on known Worker/CDN streams when stream dimensions and
audio/video capabilities were already returned by the resolver API.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

_MAX_HINTS = 1000
_DEFAULT_TTL_SEC = 3600.0
_HINTS: Dict[str, tuple[float, Dict[str, Any]]] = {}


def _evict_if_needed(now: float) -> None:
    if len(_HINTS) < _MAX_HINTS:
        return
    expired = [k for k, (exp, _) in _HINTS.items() if exp <= now]
    for k in expired:
        _HINTS.pop(k, None)
    while len(_HINTS) >= _MAX_HINTS:
        _HINTS.pop(next(iter(_HINTS)), None)


def record_stream_hint(
    url: Optional[str],
    *,
    has_audio: bool = True,
    has_video: bool = False,
    width: int = 0,
    height: int = 0,
    is_live: bool = False,
    duration_sec: int = 0,
    ttl_sec: float = _DEFAULT_TTL_SEC,
) -> None:
    if not url or not str(url).startswith(("http://", "https://")):
        return
    now = time.time()
    _evict_if_needed(now)
    _HINTS[str(url)] = (
        now + max(60.0, float(ttl_sec)),
        {
            "has_audio": bool(has_audio),
            "has_video": bool(has_video),
            "width": int(width or 0),
            "height": int(height or 0),
            "is_live": bool(is_live),
            "duration_sec": int(duration_sec or 0),
        },
    )


def get_stream_hint(url: Optional[str]) -> Optional[Dict[str, Any]]:
    if not url:
        return None
    entry = _HINTS.get(str(url))
    if not entry:
        return None
    exp, data = entry
    if time.time() >= exp:
        _HINTS.pop(str(url), None)
        return None
    return data


def record_stream_payload(payload: Optional[Dict[str, Any]]) -> None:
    """Record hints from a `/api/stream?mode=url` or `top_stream` response."""
    if not isinstance(payload, dict):
        return
    is_live = bool(payload.get("is_live"))
    duration_sec = int(payload.get("duration_sec") or 0)
    has_audio = bool(payload.get("has_audio", True))
    has_video = bool(payload.get("has_video", payload.get("type") == "video"))
    width = int(payload.get("width") or 0)
    height = int(payload.get("height") or 0)
    for key in ("proxy_stream_url", "stream_url", "hls_manifest_url"):
        u = payload.get(key)
        if isinstance(u, str) and u:
            record_stream_hint(
                u,
                has_audio=has_audio,
                has_video=has_video,
                width=width,
                height=height,
                is_live=is_live,
                duration_sec=duration_sec,
            )


def record_info_payload(info: Optional[Dict[str, Any]]) -> None:
    """Record hints from a `/api/info` response."""
    if not isinstance(info, dict):
        return
    is_live = bool(info.get("is_live"))
    duration_sec = int(info.get("duration_sec") or 0)
    best_a = info.get("best_audio") if isinstance(info.get("best_audio"), dict) else {}
    best_v = info.get("best_video") if isinstance(info.get("best_video"), dict) else {}

    a_url = info.get("audio_stream_url")
    if isinstance(a_url, str) and a_url:
        record_stream_hint(
            a_url,
            has_audio=bool(best_a.get("has_audio", True)),
            has_video=False,
            is_live=is_live,
            duration_sec=duration_sec,
        )

    v_url = info.get("video_stream_url")
    if isinstance(v_url, str) and v_url:
        record_stream_hint(
            v_url,
            has_audio=bool(best_v.get("has_audio", True)),
            has_video=bool(best_v.get("has_video", True)),
            width=int(best_v.get("width") or 0),
            height=int(best_v.get("height") or 0),
            is_live=is_live,
            duration_sec=duration_sec,
        )
