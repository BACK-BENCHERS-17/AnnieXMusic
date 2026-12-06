import asyncio
import html
import re
import time
from typing import Dict, List, Optional, Tuple

from pyrogram import enums
from pyrogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
)
from youtubesearchpython.__future__ import VideosSearch

import config
from KHUSHI import LOGGER, YouTube, app
from KHUSHI.misc import BANNED_USERS
from KHUSHI.platforms.Youtube import (
    _normalize_api_results,
    cf_client,
    is_api_available,
    yt_api_search,
)
from KHUSHI.utils.inlinequery import INLINE_THUMB_URL

_LOGGER = LOGGER(__name__)

_YT_ID_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?.*?v=|shorts/|live/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})"
)
_PREFIX_MODE_RE = re.compile(
    r"^(play|p|vplay|v|dl|song|info|card)\s+(.+)$",
    flags=re.IGNORECASE | re.DOTALL,
)
_VALID_VID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

_INLINE_CACHE: Dict[str, Tuple[float, List[Dict]]] = {}
_INLINE_CACHE_TTL = 180.0
_INLINE_CACHE_MAX = 256


def _extract_yt_id(text: str) -> Optional[str]:
    match = _YT_ID_RE.search(text or "")
    return match.group(1) if match else None


def _parse_inline_mode(raw_query: str) -> Tuple[Optional[str], str]:
    cleaned = (raw_query or "").strip()
    match = _PREFIX_MODE_RE.match(cleaned)
    if not match:
        return None, cleaned

    prefix = match.group(1).lower()
    target = match.group(2).strip()
    if prefix in ("play", "p"):
        return "play", target
    if prefix in ("vplay", "v"):
        return "vplay", target
    if prefix in ("dl", "song"):
        return "song", target
    if prefix in ("info", "card"):
        return "card", target
    return None, cleaned


def _resolve_thumb(item: Dict, vid: str) -> str:
    if vid and _VALID_VID_RE.match(vid):
        return f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
    candidates: List[str] = []
    if item.get("thumbnail"):
        candidates.append(str(item["thumbnail"]))
    thumbs = item.get("thumbnails")
    if isinstance(thumbs, list) and thumbs and isinstance(thumbs[0], dict):
        if thumbs[0].get("url"):
            candidates.append(str(thumbs[0]["url"]))
    for url in candidates:
        clean = url.strip().split("?", 1)[0]
        if clean.startswith(("https://", "http://")) and not clean.lower().endswith(".webp"):
            return clean
    return getattr(config, "YOUTUBE_IMG_URL", None) or INLINE_THUMB_URL


def _safe_channel(item: Dict) -> str:
    channel = item.get("channel")
    if isinstance(channel, dict):
        name = channel.get("name")
    else:
        name = channel
    text = str(name or "").strip()
    return text or "YouTube"


def _safe_duration(item: Dict) -> str:
    dur = str(item.get("duration") or "").strip()
    return dur or "Live / Unknown"


def _build_default_results() -> List[InlineQueryResultArticle]:
    """Build fresh quick-control inline items so per-request client state is never shared."""
    return [
        InlineQueryResultArticle(
            title="Pᴀᴜsᴇ",
            description="ᴘᴀᴜsᴇ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.",
            thumb_url=INLINE_THUMB_URL,
            input_message_content=InputTextMessageContent("/pause"),
        ),
        InlineQueryResultArticle(
            title="Rᴇsᴜᴍᴇ",
            description="ʀᴇsᴜᴍᴇ ᴛʜᴇ ᴘᴀᴜsᴇᴅ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.",
            thumb_url=INLINE_THUMB_URL,
            input_message_content=InputTextMessageContent("/resume"),
        ),
        InlineQueryResultArticle(
            title="Sᴋɪᴘ",
            description="sᴋɪᴘ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴀɴᴅ ᴍᴏᴠᴇ ᴛᴏ ᴛʜᴇ ɴᴇxᴛ ᴛʀᴀᴄᴋ.",
            thumb_url=INLINE_THUMB_URL,
            input_message_content=InputTextMessageContent("/skip"),
        ),
        InlineQueryResultArticle(
            title="Eɴᴅ",
            description="ᴇɴᴅ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.",
            thumb_url=INLINE_THUMB_URL,
            input_message_content=InputTextMessageContent("/end"),
        ),
        InlineQueryResultArticle(
            title="Sʜᴜғғʟᴇ",
            description="sʜᴜғғʟᴇ ᴛʜᴇ ǫᴜᴇᴜᴇᴅ sᴏɴɢs ɪɴ ᴛʜᴇ ᴘʟᴀʏʟɪsᴛ.",
            thumb_url=INLINE_THUMB_URL,
            input_message_content=InputTextMessageContent("/shuffle"),
        ),
        InlineQueryResultArticle(
            title="Lᴏᴏᴘ",
            description="ʟᴏᴏᴘ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ ᴛʀᴀᴄᴋ 3 ᴛɪᴍᴇs ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.",
            thumb_url=INLINE_THUMB_URL,
            input_message_content=InputTextMessageContent("/loop 3"),
        ),
        InlineQueryResultArticle(
            title="Aᴜᴛᴏᴘʟᴀʏ",
            description="ᴛᴏɢɢʟᴇ sᴍᴀʀᴛ ᴀᴜᴛᴏᴘʟᴀʏ ᴍᴏᴅᴇ ғᴏʀ ᴛʜɪs ɢʀᴏᴜᴘ.",
            thumb_url=INLINE_THUMB_URL,
            input_message_content=InputTextMessageContent("/autoplay"),
        ),
    ]


def _build_track_card(
    item: Dict,
    bot_username: str,
    *,
    minimal: bool = False,
) -> InlineQueryResultArticle:
    vid = str(item.get("id") or "").strip()
    title = str(item.get("title") or "Unknown Track").strip()
    channel = _safe_channel(item)
    duration = _safe_duration(item)
    thumb = INLINE_THUMB_URL if minimal else _resolve_thumb(item, vid)
    link = f"https://www.youtube.com/watch?v={vid}" if _VALID_VID_RE.match(vid) else str(item.get("link") or "").strip()

    safe_title = html.escape(title[:120])
    safe_channel = html.escape(channel[:64])
    safe_duration = html.escape(duration)
    safe_link = html.escape(link, quote=True)

    card_text = (
        f"<blockquote>🔹 <b><u>ᴛʀᴀᴄᴋ · ɪɴꜰᴏ</u></b>\n"
        f"🎵 <a href=\"{safe_link}\"><b>{safe_title}</b></a>\n"
        f"📺 <b>ᴄʜᴀɴɴᴇʟ :</b> {safe_channel}\n"
        f"⏳ <b>ᴅᴜʀᴀᴛɪᴏɴ :</b> <code>{safe_duration}</code></blockquote>"
    )

    if minimal:
        return InlineQueryResultArticle(
            title=title[:80],
            description=f"⏳ {duration} • {channel}",
            thumb_url=INLINE_THUMB_URL,
            input_message_content=InputTextMessageContent(
                card_text,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=True,
            ),
        )

    buttons = [
        [
            InlineKeyboardButton("🎵 ʏᴏᴜᴛᴜʙᴇ", url=link),
            InlineKeyboardButton(
                "⬇ ɪɴꜰᴏ & ᴅᴏᴡɴʟᴏᴀᴅ",
                url=f"https://t.me/{bot_username}?start=info_{vid}",
            ),
        ],
        [
            InlineKeyboardButton("🔍 ꜱᴇᴀʀᴄʜ ᴀɢᴀɪɴ", switch_inline_query_current_chat=""),
            InlineKeyboardButton(
                "➕ ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴘ",
                url=f"https://t.me/{bot_username}?startgroup=true",
            ),
        ],
    ]

    return InlineQueryResultArticle(
        title=title[:80],
        description=f"⏳ {duration} • {channel}",
        thumb_url=thumb,
        input_message_content=InputTextMessageContent(
            card_text,
            parse_mode=enums.ParseMode.HTML,
            disable_web_page_preview=True,
        ),
        reply_markup=InlineKeyboardMarkup(buttons),
    )


def _build_command_result(
    item: Dict,
    command_prefix: str,
    title_prefix: str,
    desc_prefix: str,
    *,
    minimal: bool = False,
) -> InlineQueryResultArticle:
    vid = str(item.get("id") or "").strip()
    title = str(item.get("title") or "Unknown Track").strip()
    channel = _safe_channel(item)
    duration = _safe_duration(item)
    thumb = INLINE_THUMB_URL if minimal else _resolve_thumb(item, vid)
    link = f"https://www.youtube.com/watch?v={vid}" if _VALID_VID_RE.match(vid) else str(item.get("link") or "").strip()

    return InlineQueryResultArticle(
        title=f"{title_prefix} {title[:70]}",
        description=f"{desc_prefix} • ⏳ {duration} • {channel}",
        thumb_url=thumb,
        input_message_content=InputTextMessageContent(f"{command_prefix} {link}"),
    )


async def _search_inline_tracks(query: str, limit: int = 8) -> List[Dict]:
    cache_key = query.lower()
    now = time.monotonic()
    cached = _INLINE_CACHE.get(cache_key)
    if cached and (now - cached[0]) < _INLINE_CACHE_TTL:
        return cached[1][:limit]

    vid = _extract_yt_id(query)
    raw_results: List[Dict] = []

    if cf_client.is_configured:
        try:
            raw_results = await asyncio.wait_for(
                cf_client.search(query, limit=limit),
                timeout=4.5,
            )
        except Exception as err:
            _LOGGER.warning("[INLINE] CF search skipped: %s", err)

    if not raw_results:
        try:
            data = await asyncio.wait_for(VideosSearch(query, limit=limit).next(), timeout=3.5)
            raw_results = (data or {}).get("result") or []
        except Exception as err:
            _LOGGER.warning("[INLINE] VideosSearch fallback skipped: %s", err)

    if not raw_results and is_api_available():
        try:
            api_results = await asyncio.wait_for(
                yt_api_search(query, max_results=limit),
                timeout=3.5,
            )
            if api_results:
                raw_results = _normalize_api_results(api_results)
        except Exception as err:
            _LOGGER.warning("[INLINE] YT API search skipped: %s", err)

    if not raw_results and vid:
        try:
            title, duration_min, _, thumb, fetched_vid = await asyncio.wait_for(
                YouTube.details(vid, videoid=True),
                timeout=3.5,
            )
            if title:
                raw_results = [
                    {
                        "id": fetched_vid or vid,
                        "title": title,
                        "duration": duration_min or "0:00",
                        "thumbnail": thumb or "",
                        "channel": {"name": "YouTube"},
                        "link": f"https://www.youtube.com/watch?v={fetched_vid or vid}",
                    }
                ]
        except Exception as err:
            _LOGGER.warning("[INLINE] YouTube.details fallback failed: %s", err)

    deduped: List[Dict] = []
    seen_ids = set()
    for item in raw_results or []:
        if not isinstance(item, dict):
            continue
        item_vid = str(item.get("id") or "").strip()
        if not item_vid or item_vid in seen_ids:
            continue
        seen_ids.add(item_vid)
        deduped.append(item)
        if len(deduped) >= limit:
            break

    if deduped:
        if len(_INLINE_CACHE) >= _INLINE_CACHE_MAX:
            _INLINE_CACHE.clear()
        _INLINE_CACHE[cache_key] = (now, deduped)
    return deduped


def _compose_results(
    tracks: List[Dict],
    *,
    mode: Optional[str],
    chat_type,
    bot_username: str,
    minimal: bool = False,
) -> List[InlineQueryResultArticle]:
    results: List[InlineQueryResultArticle] = []
    if mode == "play":
        for item in tracks[:10]:
            results.append(_build_command_result(item, "/play", "▶ Pʟᴀʏ:", "🎵 Play Audio in VC", minimal=minimal))
    elif mode == "vplay":
        for item in tracks[:10]:
            results.append(_build_command_result(item, "/vplay", "🎬 Vɪᴅᴇᴏ:", "🎬 Play Video in VC", minimal=minimal))
    elif mode == "song":
        for item in tracks[:10]:
            results.append(_build_command_result(item, "/song", "⬇ Dᴏᴡɴʟᴏᴀᴅ:", "⬇ Download Audio / Video", minimal=minimal))
    elif mode == "card":
        for item in tracks[:10]:
            results.append(_build_track_card(item, bot_username, minimal=minimal))
    elif chat_type in (enums.ChatType.GROUP, enums.ChatType.SUPERGROUP):
        top = tracks[0]
        results.append(_build_command_result(top, "/play", "▶ Pʟᴀʏ:", "🎵 Play Audio in VC", minimal=minimal))
        results.append(_build_command_result(top, "/vplay", "🎬 Vɪᴅᴇᴏ:", "🎬 Play Video in VC", minimal=minimal))
        for item in tracks[1:8]:
            results.append(_build_command_result(item, "/play", "▶ Pʟᴀʏ:", "🎵 Play Audio in VC", minimal=minimal))
        results.append(_build_track_card(top, bot_username, minimal=minimal))
    elif chat_type == enums.ChatType.BOT:
        top = tracks[0]
        results.append(_build_command_result(top, "/song", "⬇ Dᴏᴡɴʟᴏᴀᴅ:", "⬇ Download Song in DM", minimal=minimal))
        for item in tracks[1:8]:
            results.append(_build_command_result(item, "/song", "⬇ Dᴏᴡɴʟᴏᴀᴅ:", "⬇ Download Song in DM", minimal=minimal))
        results.append(_build_track_card(top, bot_username, minimal=minimal))
    else:
        for item in tracks[:10]:
            results.append(_build_track_card(item, bot_username, minimal=minimal))
    return results


@app.on_inline_query()
async def inline_query_handler(client, inline_query: InlineQuery):
    from_user = getattr(inline_query, "from_user", None)
    if from_user and from_user.id in BANNED_USERS:
        return

    raw_text = (inline_query.query or "").strip()
    chat_type = getattr(inline_query, "chat_type", None)
    _LOGGER.info(
        "[INLINE] Received query=%r chat_type=%s user=%s",
        raw_text[:60],
        chat_type,
        getattr(from_user, "id", None),
    )

    if not raw_text:
        try:
            await client.answer_inline_query(
                inline_query.id,
                results=_build_default_results(),
                cache_time=0,
            )
        except Exception as err:
            _LOGGER.warning("[INLINE] empty answer_inline_query error: %s", err)
        return

    mode, search_query = _parse_inline_mode(raw_text)
    if not search_query:
        return

    tracks = await _search_inline_tracks(search_query, limit=8)
    bot_username = getattr(app, "username", None) or getattr(config, "BOT_USERNAME", None) or "KhushiMusicBot"

    if not tracks:
        empty_result = [
            InlineQueryResultArticle(
                title="ɴᴏ ʀᴇꜱᴜʟᴛꜱ ꜰᴏᴜɴᴅ",
                description=f"ᴛʀʏ ᴀ ᴅɪꜰꜰᴇʀᴇɴᴛ ᴋᴇʏᴡᴏʀᴅ ꜰᴏʀ '{search_query[:40]}'",
                thumb_url=INLINE_THUMB_URL,
                input_message_content=InputTextMessageContent(
                    f"<blockquote>❌ ɴᴏ ʀᴇꜱᴜʟᴛꜱ ꜰᴏᴜɴᴅ ꜰᴏʀ <code>{html.escape(search_query[:80])}</code></blockquote>",
                    parse_mode=enums.ParseMode.HTML,
                    disable_web_page_preview=True,
                ),
            )
        ]
        try:
            await client.answer_inline_query(
                inline_query.id,
                results=empty_result,
                cache_time=10,
            )
        except Exception as err:
            _LOGGER.warning("[INLINE] empty search answer error: %s", err)
        return

    results = _compose_results(
        tracks,
        mode=mode,
        chat_type=chat_type,
        bot_username=bot_username,
        minimal=False,
    )

    try:
        await client.answer_inline_query(
            inline_query.id,
            results=results[:10],
            cache_time=15,
        )
    except Exception as err:
        err_str = str(err)
        _LOGGER.warning("[INLINE] Rich answer_inline_query failed (%s) — retrying minimal fallback", err_str)
        if "QUERY_ID_INVALID" in err_str.upper():
            return
        try:
            fallback_results = _compose_results(
                tracks,
                mode=mode,
                chat_type=chat_type,
                bot_username=bot_username,
                minimal=True,
            )
            await client.answer_inline_query(
                inline_query.id,
                results=fallback_results[:10],
                cache_time=15,
            )
        except Exception as err2:
            _LOGGER.error("[INLINE] Minimal fallback answer_inline_query also failed: %s", err2)
