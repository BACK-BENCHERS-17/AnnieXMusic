import asyncio
import html
import re
from typing import Dict, List, Optional, Tuple

from pyrogram import enums
from pyrogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
)

import config
from KHUSHI import LOGGER, YouTube, app
from KHUSHI.misc import BANNED_USERS
from KHUSHI.platforms.Youtube import (
    _normalize_api_results,
    cached_youtube_search,
    cf_client,
    is_api_available,
    yt_api_search,
)
from KHUSHI.utils.inlinequery import INLINE_THUMB_URL, answer

_LOGGER = LOGGER(__name__)

_YT_ID_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?.*?v=|shorts/|live/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})"
)
_PREFIX_MODE_RE = re.compile(
    r"^(play|p|vplay|v|dl|song|info|card)\s+(.+)$",
    flags=re.IGNORECASE | re.DOTALL,
)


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
    candidates: List[str] = []
    if item.get("thumbnail"):
        candidates.append(str(item["thumbnail"]))
    thumbs = item.get("thumbnails")
    if isinstance(thumbs, list) and thumbs and isinstance(thumbs[0], dict):
        if thumbs[0].get("url"):
            candidates.append(str(thumbs[0]["url"]))
    for url in candidates:
        clean = url.strip()
        if clean.startswith(("https://", "http://")):
            return clean
    if vid and len(vid) == 11:
        return f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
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


def _build_track_card(item: Dict, bot_username: str) -> InlineQueryResultArticle:
    vid = str(item.get("id") or "").strip()
    title = str(item.get("title") or "Unknown Track").strip()
    channel = _safe_channel(item)
    duration = _safe_duration(item)
    thumb = _resolve_thumb(item, vid)
    link = str(item.get("link") or f"https://www.youtube.com/watch?v={vid}").strip()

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
) -> InlineQueryResultArticle:
    vid = str(item.get("id") or "").strip()
    title = str(item.get("title") or "Unknown Track").strip()
    channel = _safe_channel(item)
    duration = _safe_duration(item)
    thumb = _resolve_thumb(item, vid)
    link = str(item.get("link") or f"https://www.youtube.com/watch?v={vid}").strip()

    return InlineQueryResultArticle(
        title=f"{title_prefix} {title[:70]}",
        description=f"{desc_prefix} • ⏳ {duration} • {channel}",
        thumb_url=thumb,
        input_message_content=InputTextMessageContent(f"{command_prefix} {link}"),
    )


async def _search_inline_tracks(query: str, limit: int = 10) -> List[Dict]:
    vid = _extract_yt_id(query)
    raw_results: List[Dict] = []

    if cf_client.is_configured:
        try:
            raw_results = await asyncio.wait_for(
                cf_client.search(query, limit=limit),
                timeout=8,
            )
        except Exception as err:
            _LOGGER.debug("[INLINE] CF search skipped: %s", err)

    if not raw_results and is_api_available():
        try:
            api_results = await asyncio.wait_for(
                yt_api_search(query, max_results=limit),
                timeout=8,
            )
            if api_results:
                raw_results = _normalize_api_results(api_results)
        except Exception as err:
            _LOGGER.debug("[INLINE] YT API search skipped: %s", err)

    if not raw_results:
        try:
            raw_results = await asyncio.wait_for(cached_youtube_search(query), timeout=8)
        except Exception as err:
            _LOGGER.debug("[INLINE] cached_youtube_search failed: %s", err)

    if not raw_results and vid:
        try:
            title, duration_min, _, thumb, fetched_vid = await asyncio.wait_for(
                YouTube.details(vid, videoid=True),
                timeout=8,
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
            _LOGGER.debug("[INLINE] YouTube.details fallback failed: %s", err)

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
    return deduped


@app.on_inline_query(~BANNED_USERS)
async def inline_query_handler(client, inline_query: InlineQuery):
    raw_text = (inline_query.query or "").strip()
    if not raw_text:
        try:
            await client.answer_inline_query(
                inline_query.id,
                results=answer,
                cache_time=0,
            )
        except Exception as err:
            _LOGGER.debug("[INLINE] empty answer_inline_query error: %s", err)
        return

    mode, search_query = _parse_inline_mode(raw_text)
    if not search_query:
        return

    tracks = await _search_inline_tracks(search_query, limit=10)
    bot_username = getattr(app, "username", None) or "KhushiMusicBot"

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
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("🔍 ᴛʀʏ ᴀɢᴀɪɴ", switch_inline_query_current_chat="")]]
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
            _LOGGER.debug("[INLINE] empty search error: %s", err)
        return

    chat_type = getattr(inline_query, "chat_type", None)
    results: List[InlineQueryResultArticle] = []

    if mode == "play":
        for item in tracks[:10]:
            results.append(_build_command_result(item, "/play", "▶ Pʟᴀʏ:", "🎵 Play Audio in VC"))
    elif mode == "vplay":
        for item in tracks[:10]:
            results.append(_build_command_result(item, "/vplay", "🎬 Vɪᴅᴇᴏ:", "🎬 Play Video in VC"))
    elif mode == "song":
        for item in tracks[:10]:
            results.append(_build_command_result(item, "/song", "⬇ Dᴏᴡɴʟᴏᴀᴅ:", "⬇ Download Audio / Video"))
    elif mode == "card":
        for item in tracks[:10]:
            results.append(_build_track_card(item, bot_username))
    elif chat_type in (enums.ChatType.GROUP, enums.ChatType.SUPERGROUP):
        top = tracks[0]
        results.append(_build_command_result(top, "/play", "▶ Pʟᴀʏ:", "🎵 Play Audio in VC"))
        results.append(_build_command_result(top, "/vplay", "🎬 Vɪᴅᴇᴏ:", "🎬 Play Video in VC"))
        for item in tracks[1:8]:
            results.append(_build_command_result(item, "/play", "▶ Pʟᴀʏ:", "🎵 Play Audio in VC"))
        results.append(_build_track_card(top, bot_username))
    elif chat_type == enums.ChatType.BOT:
        top = tracks[0]
        results.append(_build_command_result(top, "/song", "⬇ Dᴏᴡɴʟᴏᴀᴅ:", "⬇ Download Song in DM"))
        for item in tracks[1:8]:
            results.append(_build_command_result(item, "/song", "⬇ Dᴏᴡɴʟᴏᴀᴅ:", "⬇ Download Song in DM"))
        results.append(_build_track_card(top, bot_username))
    else:
        for item in tracks[:10]:
            results.append(_build_track_card(item, bot_username))

    try:
        await client.answer_inline_query(
            inline_query.id,
            results=results[:12],
            cache_time=30,
        )
    except Exception as err:
        _LOGGER.warning("[INLINE] answer_inline_query failed: %s", err)
