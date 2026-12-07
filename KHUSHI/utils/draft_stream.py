"""Telegram Bot API 9.3+ `sendMessageDraft` & native Bot API streaming/effect helpers."""

import asyncio
import logging
import random
import re
import time
from typing import Iterable, Optional

import httpx

from config import BOT_TOKEN

_log = logging.getLogger(__name__)
_BOT_API_ROOT = f"https://api.telegram.org/bot{BOT_TOKEN}"

# Official Telegram Bot API free animated message_effect_id values (private chats).
EFFECT_FIRE = "5104841245755180586"
EFFECT_HEART = "5159385139981059251"
EFFECT_PARTY = "5046509860389126442"

_client: Optional[httpx.AsyncClient] = None
_markup_cooldown_until: float = 0.0


def _get_client() -> httpx.AsyncClient:
    """Return a shared HTTP/2 client for low-latency Bot API calls."""
    global _client
    if _client is None or _client.is_closed:
        limits = httpx.Limits(max_connections=80, max_keepalive_connections=30)
        timeout = httpx.Timeout(6.0, connect=3.0)
        try:
            _client = httpx.AsyncClient(timeout=timeout, limits=limits, http2=True)
        except Exception:
            _client = httpx.AsyncClient(timeout=timeout, limits=limits)
    return _client


def new_draft_id() -> int:
    """Return a valid non-zero positive 32-bit draft_id."""
    return random.randint(1, 2_147_483_647)


def _to_bot_api_html(text: str) -> str:
    """Convert Pyrogram emoji HTML tags to Bot API tg-emoji format and resolve owner links."""
    try:
        from KHUSHI.utils.owner_brand import apply_powered_by
        text = apply_powered_by(text)
    except Exception:
        pass
    return re.sub(
        r'<emoji\s+id=["\'](\d+)["\']>(.*?)</emoji>',
        r'<tg-emoji emoji-id="\1">\2</tg-emoji>',
        text,
        flags=re.DOTALL,
    )


def inline_kb_to_bot_api(markup) -> Optional[dict]:
    """Serialize Pyrogram/Kurigram InlineKeyboardMarkup (including style & icon_custom_emoji_id)."""
    if not markup or not getattr(markup, "inline_keyboard", None):
        return None
    rows = []
    for row in markup.inline_keyboard:
        btn_row = []
        for btn in row:
            item = {"text": btn.text}
            if getattr(btn, "url", None):
                item["url"] = btn.url
            elif getattr(btn, "callback_data", None) is not None:
                item["callback_data"] = btn.callback_data
            elif getattr(btn, "switch_inline_query_current_chat", None) is not None:
                item["switch_inline_query_current_chat"] = btn.switch_inline_query_current_chat
            elif getattr(btn, "switch_inline_query", None) is not None:
                item["switch_inline_query"] = btn.switch_inline_query
            style = getattr(btn, "style", None)
            if style is not None:
                style_val = getattr(style, "value", None) or str(style).split(".")[-1].lower()
                if style_val in ("primary", "success", "danger"):
                    item["style"] = style_val
            icon_id = getattr(btn, "icon_custom_emoji_id", None)
            if icon_id:
                item["icon_custom_emoji_id"] = str(icon_id)
            btn_row.append(item)
        if btn_row:
            rows.append(btn_row)
    return {"inline_keyboard": rows}


async def _bot_api_post(method: str, payload: dict) -> Optional[dict]:
    if not BOT_TOKEN:
        _log.warning("[BotAPI] %s skipped: BOT_TOKEN is missing", method)
        return None
    try:
        res = await _get_client().post(f"{_BOT_API_ROOT}/{method}", json=payload)
        data = res.json()
        if res.status_code == 200 and data.get("ok"):
            return data
        _log.warning("[BotAPI] %s failed (%s): %s", method, res.status_code, data.get("description") or res.text[:200])
    except asyncio.CancelledError:
        raise
    except Exception as e:
        _log.warning("[BotAPI] %s error: %s", method, e)
    return None


async def send_message_draft(
    chat_id: int,
    draft_id: int,
    text: str,
    parse_mode: Optional[str] = "HTML",
    message_thread_id: Optional[int] = None,
) -> bool:
    """Send or update an ephemeral Bot API 9.3+ `sendMessageDraft` in private chat."""
    if not chat_id or not draft_id or text is None:
        return False
    payload = {
        "chat_id": int(chat_id),
        "draft_id": int(draft_id),
        "text": _to_bot_api_html(text) if parse_mode == "HTML" else text,
    }
    if message_thread_id:
        payload["message_thread_id"] = int(message_thread_id)
    if parse_mode:
        payload["parse_mode"] = parse_mode
    data = await _bot_api_post("sendMessageDraft", payload)
    if data is not None:
        return True
    # Retry without parse_mode in case HTML formatting was rejected
    if parse_mode:
        payload.pop("parse_mode", None)
        payload["text"] = re.sub(r"<[^>]+>", "", text)
        return (await _bot_api_post("sendMessageDraft", payload)) is not None
    return False


async def send_rich_message_draft(
    chat_id: int,
    draft_id: int,
    html_text: str,
    *,
    message_thread_id: Optional[int] = None,
) -> bool:
    """Bot API 10.3+: stream an ephemeral `sendRichMessageDraft` in private chat."""
    if not chat_id or not draft_id or not html_text:
        return False
    payload: dict = {
        "chat_id": int(chat_id),
        "draft_id": int(draft_id),
        "rich_message": {"html": _to_bot_api_html(html_text)},
    }
    if message_thread_id:
        payload["message_thread_id"] = int(message_thread_id)
    data = await _bot_api_post("sendRichMessageDraft", payload)
    return bool(data and data.get("result"))


async def send_bot_api_rich_message(
    chat_id: int,
    html_text: str,
    *,
    markup=None,
    video_url: Optional[str] = None,
    photo_url: Optional[str] = None,
    effect_id: Optional[str] = None,
    message_thread_id: Optional[int] = None,
) -> Optional[dict]:
    """Bot API 10.2–10.5: send a rich formatted message via `sendRichMessage`."""
    media_block = ""
    if video_url:
        media_block = f'<video src="{video_url}"></video>\n'
    elif photo_url:
        media_block = f'<img src="{photo_url}"/>\n'

    payload: dict = {
        "chat_id": int(chat_id),
        "rich_message": {"html": f"{media_block}{_to_bot_api_html(html_text)}"},
    }
    if message_thread_id:
        payload["message_thread_id"] = int(message_thread_id)
    kb = inline_kb_to_bot_api(markup)
    if kb:
        payload["reply_markup"] = kb
    if effect_id:
        payload["message_effect_id"] = str(effect_id)

    res = await _bot_api_post("sendRichMessage", payload)
    if res:
        return res.get("result")
    if effect_id:
        payload.pop("message_effect_id", None)
        res = await _bot_api_post("sendRichMessage", payload)
        if res:
            return res.get("result")
    return None


async def stream_draft_words(
    chat_id: int,
    lines: Iterable[str],
    *,
    word_delay: float = 0.14,
    line_pause: float = 0.45,
    hold_end: float = 0.75,
    draft_id: Optional[int] = None,
    fallback_client=None,
    message_thread_id: Optional[int] = None,
) -> tuple[int, bool]:
    """Stream text progressively word-by-word via Bot API `sendRichMessageDraft` / `sendMessageDraft`.

    Returns `(draft_id, used_draft_api)`. If both draft endpoints are rejected,
    falls back once to an animated edit_text bubble via `fallback_client`.
    """
    did = draft_id or new_draft_id()
    items = [s for s in lines if s]
    if not items:
        return did, False

    frames: list[tuple[str, float]] = []
    for li, line in enumerate(items):
        words = line.split(" ")
        if len(words) <= 2:
            frames.append((line, line_pause))
        else:
            acc = ""
            step = 1 if len(words) <= 6 else 2
            for wi in range(0, len(words), step):
                chunk = " ".join(words[wi : wi + step])
                acc = f"{acc} {chunk}".strip()
                is_last_word = (wi + step) >= len(words)
                frames.append((acc, line_pause if is_last_word else word_delay))
    if frames and hold_end > 0:
        last_txt, _ = frames[-1]
        frames[-1] = (last_txt, hold_end)

    draft_mode = "rich"
    fallback_msg = None
    for idx, (frame_text, wait_s) in enumerate(frames):
        if draft_mode == "rich":
            ok = await send_rich_message_draft(
                chat_id, did, frame_text, message_thread_id=message_thread_id
            )
            if not ok:
                draft_mode = "plain"
        if draft_mode == "plain":
            ok = await send_message_draft(
                chat_id, did, frame_text, parse_mode="HTML", message_thread_id=message_thread_id
            )
            if not ok:
                draft_mode = "edit"
                if fallback_client is not None:
                    try:
                        fallback_msg = await fallback_client.send_message(
                            chat_id, frame_text, disable_web_page_preview=True
                        )
                    except Exception:
                        fallback_msg = None
                else:
                    break
        elif draft_mode == "edit" and fallback_msg is not None and (idx % 2 == 0 or idx == len(frames) - 1):
            try:
                await fallback_msg.edit_text(frame_text, disable_web_page_preview=True)
            except Exception:
                pass
        if wait_s > 0:
            await asyncio.sleep(wait_s)

    if fallback_msg is not None:
        try:
            await fallback_msg.delete()
        except Exception:
            pass
    return did, draft_mode in ("rich", "plain")


async def send_bot_api_message(
    chat_id: int,
    text: str,
    *,
    markup=None,
    preview_url: Optional[str] = None,
    show_above_text: bool = True,
    effect_id: Optional[str] = None,
    message_thread_id: Optional[int] = None,
) -> Optional[dict]:
    """Send a permanent message using official Bot API `sendMessage` (preview + effect + styles)."""
    payload: dict = {
        "chat_id": int(chat_id),
        "text": _to_bot_api_html(text),
        "parse_mode": "HTML",
    }
    if message_thread_id:
        payload["message_thread_id"] = int(message_thread_id)
    if preview_url:
        payload["link_preview_options"] = {
            "is_disabled": False,
            "url": preview_url,
            "prefer_large_media": True,
            "show_above_text": show_above_text,
        }
    else:
        payload["link_preview_options"] = {"is_disabled": True}

    kb = inline_kb_to_bot_api(markup)
    if kb:
        payload["reply_markup"] = kb
    if effect_id:
        payload["message_effect_id"] = str(effect_id)

    res = await _bot_api_post("sendMessage", payload)
    if res:
        return res.get("result")
    if effect_id:
        payload.pop("message_effect_id", None)
        res = await _bot_api_post("sendMessage", payload)
        if res:
            return res.get("result")
    return None


_VIDEO_FILE_ID_CACHE: dict[str, str] = {}
_CAPTION_PLAIN_LIMIT = 1000


def _plain_len(html_text: str) -> int:
    return len(re.sub(r"<[^>]+>", "", html_text or ""))


async def send_bot_api_video(
    chat_id: int,
    text: str,
    video_url: Optional[str],
    *,
    markup=None,
    effect_id: Optional[str] = None,
    message_thread_id: Optional[int] = None,
) -> Optional[dict]:
    """Send a full-width large video message via Bot API `sendVideo` with rich HTML caption & styled buttons.

    Falls back to `send_bot_api_message` (large link preview) if `video_url` is empty,
    caption exceeds Telegram's 1024-char limit, or `sendVideo` fails.
    """
    if not video_url or _plain_len(text) > _CAPTION_PLAIN_LIMIT:
        return await send_bot_api_message(
            chat_id,
            text,
            markup=markup,
            preview_url=video_url or None,
            show_above_text=True,
            effect_id=effect_id,
            message_thread_id=message_thread_id,
        )

    media_ref = _VIDEO_FILE_ID_CACHE.get(video_url, video_url)
    payload: dict = {
        "chat_id": int(chat_id),
        "video": media_ref,
        "caption": _to_bot_api_html(text),
        "parse_mode": "HTML",
        "supports_streaming": True,
    }
    if message_thread_id:
        payload["message_thread_id"] = int(message_thread_id)
    kb = inline_kb_to_bot_api(markup)
    if kb:
        payload["reply_markup"] = kb
    if effect_id:
        payload["message_effect_id"] = str(effect_id)

    res = await _bot_api_post("sendVideo", payload)
    if not res and effect_id:
        payload.pop("message_effect_id", None)
        res = await _bot_api_post("sendVideo", payload)
    if not res and media_ref != video_url:
        _VIDEO_FILE_ID_CACHE.pop(video_url, None)
        payload["video"] = video_url
        res = await _bot_api_post("sendVideo", payload)
    if res and isinstance(res.get("result"), dict):
        result = res["result"]
        fid = (result.get("video") or {}).get("file_id")
        if fid and video_url:
            _VIDEO_FILE_ID_CACHE[video_url] = fid
        return result

    return await send_bot_api_message(
        chat_id,
        text,
        markup=markup,
        preview_url=video_url,
        show_above_text=True,
        effect_id=effect_id,
        message_thread_id=message_thread_id,
    )


async def edit_bot_api_markup(
    chat_id: int,
    message_id: int,
    markup=None,
) -> bool:
    """Update inline keyboard (preserving `style`, `icon_custom_emoji_id`, and timeline bar) via Bot API."""
    global _markup_cooldown_until
    if not chat_id or not message_id or not BOT_TOKEN:
        return False
    if time.monotonic() < _markup_cooldown_until:
        return False
    payload: dict = {
        "chat_id": int(chat_id),
        "message_id": int(message_id),
    }
    kb = inline_kb_to_bot_api(markup)
    if kb:
        payload["reply_markup"] = kb
    try:
        res = await _get_client().post(f"{_BOT_API_ROOT}/editMessageReplyMarkup", json=payload)
        data = res.json()
        if res.status_code == 200 and data.get("ok"):
            return True
        if res.status_code == 429:
            retry_after = int((data.get("parameters") or {}).get("retry_after") or 5)
            _markup_cooldown_until = time.monotonic() + min(retry_after, 30)
            return False
        desc = str(data.get("description") or "").lower()
        if "message is not modified" in desc:
            return True
        _log.debug("[BotAPI] editMessageReplyMarkup failed (%s): %s", res.status_code, desc[:160])
    except asyncio.CancelledError:
        raise
    except Exception as e:
        _log.debug("[BotAPI] editMessageReplyMarkup error: %s", e)
    return False


async def set_my_settings(
    *,
    can_join_groups: Optional[bool] = None,
    supports_inline_queries: Optional[bool] = None,
    inline_query_placeholder: Optional[str] = None,
    can_read_all_group_messages: Optional[bool] = None,
    has_topics_enabled: Optional[bool] = None,
    allows_users_to_create_topics: Optional[bool] = None,
    has_topic_sidebar: Optional[bool] = None,
    callback_query_mode: Optional[str] = None,
) -> bool:
    """Bot API 10.5 (Nov 22, 2026): update bot settings via `setMySettings`."""
    payload: dict = {}
    params = {
        "can_join_groups": can_join_groups,
        "supports_inline_queries": supports_inline_queries,
        "inline_query_placeholder": inline_query_placeholder,
        "can_read_all_group_messages": can_read_all_group_messages,
        "has_topics_enabled": has_topics_enabled,
        "allows_users_to_create_topics": allows_users_to_create_topics,
        "has_topic_sidebar": has_topic_sidebar,
        "callback_query_mode": callback_query_mode,
    }
    for k, v in params.items():
        if v is not None:
            payload[k] = v
    if not payload:
        return False
    res = await _bot_api_post("setMySettings", payload)
    return bool(res and res.get("result"))


async def answer_inline_query_bot_api(
    inline_query_id: str,
    results: list[dict],
    *,
    cache_time: int = 15,
    is_personal: bool = False,
) -> tuple[bool, str]:
    """Answer an inline query directly via Telegram Bot API HTTP JSON (bypasses MTProto TL quirks)."""
    if not BOT_TOKEN or not inline_query_id:
        return False, "missing BOT_TOKEN or inline_query_id"
    payload = {
        "inline_query_id": str(inline_query_id),
        "results": results,
        "cache_time": int(cache_time),
        "is_personal": bool(is_personal),
    }
    try:
        res = await _get_client().post(f"{_BOT_API_ROOT}/answerInlineQuery", json=payload)
        data = res.json()
        if res.status_code == 200 and data.get("ok"):
            return True, ""
        desc = str(data.get("description") or res.text[:200])
        _log.warning("[BotAPI] answerInlineQuery failed (%s): %s", res.status_code, desc)
        return False, desc
    except asyncio.CancelledError:
        raise
    except Exception as e:
        _log.warning("[BotAPI] answerInlineQuery error: %s", e)
        return False, str(e)


async def edit_inline_bot_api_message(
    inline_message_id: str,
    html_text: str,
    *,
    markup=None,
    bot_username: str = "BilliMusicRobot",
    preview_url: Optional[str] = None,
    show_above_text: bool = True,
) -> tuple[bool, str]:
    """Edit a sent inline message via Bot API `editMessageText(inline_message_id=...)`."""
    if not BOT_TOKEN or not inline_message_id:
        return False, "missing BOT_TOKEN or inline_message_id"
    formatted = _to_bot_api_html(html_text)
    uname = (bot_username or "BilliMusicRobot").lstrip("@")
    if "tg://user?id=" in formatted:
        formatted = re.sub(r"tg://user\?id=\d+", f"https://t.me/{uname}", formatted)
    link_preview_opts = (
        {
            "is_disabled": False,
            "url": str(preview_url),
            "prefer_large_media": True,
            "show_above_text": bool(show_above_text),
        }
        if preview_url
        else {"is_disabled": True}
    )
    payload: dict = {
        "inline_message_id": str(inline_message_id),
        "text": formatted,
        "parse_mode": "HTML",
        "link_preview_options": link_preview_opts,
    }
    kb = inline_kb_to_bot_api(markup)
    if kb:
        payload["reply_markup"] = kb
    try:
        res = await _get_client().post(f"{_BOT_API_ROOT}/editMessageText", json=payload)
        data = res.json()
        if res.status_code == 200 and data.get("ok"):
            return True, ""
        desc = str(data.get("description") or res.text[:200])
        if "message is not modified" in desc.lower():
            return True, ""
        _log.debug("[BotAPI] editMessageText(inline) failed (%s): %s", res.status_code, desc[:160])
        return False, desc
    except asyncio.CancelledError:
        raise
    except Exception as e:
        _log.debug("[BotAPI] editMessageText(inline) error: %s", e)
        return False, str(e)


async def get_bot_full_info() -> Optional[dict]:
    """Bot API 10.5 (Nov 22, 2026): fetch `BotFullInfo` from `getMe`."""
    res = await _bot_api_post("getMe", {})
    if res:
        return res.get("result")
    return None
