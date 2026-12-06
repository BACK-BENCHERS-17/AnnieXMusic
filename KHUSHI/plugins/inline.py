import asyncio
import html
import re
import time
from typing import Dict, List, Optional, Tuple

from pyrogram import enums, filters
from pyrogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
    Message,
)

import config
from config import BANNED_USERS
from strings import helpers
from KHUSHI import LOGGER, YouTube, app
from KHUSHI.platforms.Youtube import (
    _normalize_api_results,
    cf_client,
    is_api_available,
    yt_api_search,
)
from KHUSHI.utils.draft_stream import (
    _to_bot_api_html,
    answer_inline_query_bot_api,
    get_bot_full_info,
    inline_kb_to_bot_api,
)
from KHUSHI.utils.errors import capture_internal_err
from KHUSHI.utils.inline import ICONS, InlineKeyboardButton as StyledBtn
from KHUSHI.utils.inlinequery import get_live_bot_pfp_url

_LOGGER = LOGGER(__name__)

# Patch InputBotInlineMessageText serialization when entities == [] (sets flag bit 1 = 0
# in some Pyrogram/Kurigram builds while still serializing an empty Vector).
try:
    from pyrogram.raw.types import InputBotInlineMessageText as _RawInlineText

    _orig_inline_text_write = _RawInlineText.write

    def _safe_inline_text_write(self, *args):
        if getattr(self, "entities", None) == []:
            self.entities = None
        return _orig_inline_text_write(self, *args)

    _RawInlineText.write = _safe_inline_text_write
except Exception:
    pass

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

_INLINE_METRICS = {
    "queries": 0,
    "bot_api_ok": 0,
    "mtproto_ok": 0,
    "errors": 0,
    "last_error": "none",
}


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


def _resolve_thumb(item: Dict, vid: str) -> Optional[str]:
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
    return get_live_bot_pfp_url()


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


def _to_bot_api_article(
    article: InlineQueryResultArticle,
    idx: int,
    *,
    include_thumb: bool = True,
) -> dict:
    """Serialize an InlineQueryResultArticle into a Telegram Bot API JSON dict."""
    imc = article.input_message_content
    raw_text = str(imc.message_text)
    parse_mode = getattr(imc, "parse_mode", None)
    raw_id = str(getattr(article, "id", None) or f"res_{idx}")[:64]

    if parse_mode == enums.ParseMode.HTML or str(parse_mode).upper().endswith("HTML"):
        is_rich_preview = raw_id.startswith("card_")
        has_rich_emoji = raw_id.startswith(("card_", "cardp_"))
        thumb = getattr(article, "thumb_url", None)
        content_obj: dict = {
            "message_text": _to_bot_api_html(raw_text) if has_rich_emoji else raw_text,
            "parse_mode": "HTML",
            "link_preview_options": (
                {
                    "is_disabled": False,
                    "url": str(thumb),
                    "prefer_large_media": True,
                    "show_above_text": True,
                }
                if (is_rich_preview and thumb)
                else {"is_disabled": True}
            ),
        }
    else:
        content_obj = {"message_text": raw_text}

    payload: dict = {
        "type": "article",
        "id": raw_id,
        "title": str(article.title or "Track")[:256],
        "input_message_content": content_obj,
    }
    if getattr(article, "description", None):
        payload["description"] = str(article.description)[:256]
    if include_thumb and getattr(article, "thumb_url", None):
        payload["thumbnail_url"] = str(article.thumb_url)
    kb = inline_kb_to_bot_api(getattr(article, "reply_markup", None))
    if kb:
        payload["reply_markup"] = kb
    return payload


def _build_default_results() -> List[InlineQueryResultArticle]:
    """Build fresh quick-control inline items using the bot's live PFP."""
    live_pfp = get_live_bot_pfp_url()
    items = [
        ("ctrl_pause", "Pᴀᴜsᴇ", "ᴘᴀᴜsᴇ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/pause"),
        ("ctrl_resume", "Rᴇsᴜᴍᴇ", "ʀᴇsᴜᴍᴇ ᴛʜᴇ ᴘᴀᴜsᴇᴅ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/resume"),
        ("ctrl_skip", "Sᴋɪᴘ", "sᴋɪᴘ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴀɴᴅ ᴍᴏᴠᴇ ᴛᴏ ᴛʜᴇ ɴᴇxᴛ ᴛʀᴀᴄᴋ.", "/skip"),
        ("ctrl_end", "Eɴᴅ", "ᴇɴᴅ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/end"),
        ("ctrl_shuffle", "Sʜᴜғғʟᴇ", "sʜᴜғғʟᴇ ᴛʜᴇ ǫᴜᴇᴜᴇᴅ sᴏɴɢs ɪɴ ᴛʜᴇ ᴘʟᴀʏʟɪsᴛ.", "/shuffle"),
        ("ctrl_loop", "Lᴏᴏᴘ", "ʟᴏᴏᴘ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ ᴛʀᴀᴄᴋ 3 ᴛɪᴍᴇs ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/loop 3"),
        ("ctrl_autoplay", "Aᴜᴛᴏᴘʟᴀʏ", "ᴛᴏɢɢʟᴇ sᴍᴀʀᴛ ᴀᴜᴛᴏᴘʟᴀʏ ᴍᴏᴅᴇ ғᴏʀ ᴛʜɪs ɢʀᴏᴜᴘ.", "/autoplay"),
    ]
    return [
        InlineQueryResultArticle(
            id=rid,
            title=title,
            description=desc,
            thumb_url=live_pfp or None,
            input_message_content=InputTextMessageContent(cmd),
        )
        for rid, title, desc, cmd in items
    ]


def _build_track_card(
    item: Dict,
    bot_username: str,
    idx: int,
    *,
    tier: str = "rich",
) -> InlineQueryResultArticle:
    vid = str(item.get("id") or "").strip()
    title = str(item.get("title") or "Unknown Track").strip()
    channel = _safe_channel(item)
    duration = _safe_duration(item)
    thumb = _resolve_thumb(item, vid)
    link = f"https://www.youtube.com/watch?v={vid}" if _VALID_VID_RE.match(vid) else str(item.get("link") or "").strip()

    safe_title = html.escape(title[:120])
    safe_channel = html.escape(channel[:64])
    safe_duration = html.escape(duration)
    safe_link = html.escape(link, quote=True)

    if tier == "minimal":
        plain_card = (
            f"<blockquote>🔹 <b><u>ᴛʀᴀᴄᴋ · ɪɴꜰᴏ</u></b>\n"
            f"🎵 <a href=\"{safe_link}\"><b>{safe_title}</b></a>\n"
            f"📺 <b>ᴄʜᴀɴɴᴇʟ :</b> {safe_channel}\n"
            f"⏳ <b>ᴅᴜʀᴀᴛɪᴏɴ :</b> <code>{safe_duration}</code></blockquote>"
        )
        return InlineQueryResultArticle(
            id=f"cardm_{idx}_{vid[:20]}",
            title=title[:80],
            description=f"⏳ {duration} • {channel}",
            thumb_url=thumb or None,
            input_message_content=InputTextMessageContent(
                plain_card,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=True,
            ),
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton("🎵 ʏᴏᴜᴛᴜʙᴇ", url=link),
                        InlineKeyboardButton("⬇ ᴅᴏᴡɴʟᴏᴀᴅ", url=f"https://t.me/{bot_username}?start=dl_{vid}"),
                    ]
                ]
            ),
        )

    rich_card_text = (
        f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n"
        f"<blockquote>"
        f'┌── ˹ <emoji id="5463107823946717464">🎵</emoji> <b><u>ᴛʀᴀᴄᴋ · ɪɴꜰᴏ</u></b> ˼ ──●\n'
        f'┆<emoji id="4956222745814762495">❤️‍🔥</emoji> <a href="{safe_link}"><b>{safe_title}</b></a>\n'
        f"┆\n"
        f'┆<emoji id="5972072533833289156">🔹</emoji> <b>ᴄʜᴀɴɴᴇʟ :</b> {safe_channel}\n'
        f'┆<emoji id="5454415424319931791">⏳</emoji> <b>ᴅᴜʀᴀᴛɪᴏɴ :</b> <code>{safe_duration}</code>\n'
        f'┆<emoji id="6095843123252957701">⚡️</emoji> <b>ʏᴏᴜᴛᴜʙᴇ ɪᴅ :</b> <code>{html.escape(vid)}</code>\n'
        f"└───────────────●"
        f"</blockquote>\n"
        f'<blockquote><emoji id="5039727497143387500">👑</emoji> ᴘᴏᴡᴇʀᴇᴅ ʙʏ :- ˹ <a href="tg://user?id=8867554878">𝚱 𝚮 𝐔 𝛅 𝚮 𝚰</a> ˼</blockquote>'
    )

    if tier == "rich_plain_kb":
        return InlineQueryResultArticle(
            id=f"cardp_{idx}_{vid[:20]}",
            title=title[:80],
            description=f"⏳ {duration} • {channel}",
            thumb_url=thumb or None,
            input_message_content=InputTextMessageContent(
                rich_card_text,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=True,
            ),
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton("⬇ ᴅᴏᴡɴʟᴏᴀᴅ", url=f"https://t.me/{bot_username}?start=dl_{vid}"),
                        InlineKeyboardButton("🎵 ʏᴏᴜᴛᴜʙᴇ", url=link),
                    ],
                    [
                        InlineKeyboardButton("🔍 ꜱᴇᴀʀᴄʜ ᴀɢᴀɪɴ", switch_inline_query_current_chat=""),
                        InlineKeyboardButton("➕ ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴘ", url=f"https://t.me/{bot_username}?startgroup=true"),
                    ],
                ]
            ),
        )

    buttons = [
        [
            StyledBtn(
                "ᴅᴏᴡɴʟᴏᴀᴅ",
                url=f"https://t.me/{bot_username}?start=dl_{vid}",
                style="primary",
                icon_custom_emoji_id=ICONS["music"],
            ),
            StyledBtn(
                "ʏᴏᴜᴛᴜʙᴇ",
                url=link,
                style="danger",
                icon_custom_emoji_id=ICONS["video"],
            ),
        ],
        [
            StyledBtn(
                "ꜱᴇᴀʀᴄʜ ᴀɢᴀɪɴ",
                switch_inline_query_current_chat="",
                style="default",
                icon_custom_emoji_id=ICONS["sparkle"],
            ),
            StyledBtn(
                "ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴘ",
                url=f"https://t.me/{bot_username}?startgroup=true",
                style="success",
                icon_custom_emoji_id=ICONS["zap"],
            ),
        ],
    ]

    return InlineQueryResultArticle(
        id=f"card_{idx}_{vid[:20]}",
        title=title[:80],
        description=f"⏳ {duration} • {channel}",
        thumb_url=thumb or None,
        input_message_content=InputTextMessageContent(
            rich_card_text,
            parse_mode=enums.ParseMode.HTML,
            disable_web_page_preview=False,
        ),
        reply_markup=InlineKeyboardMarkup(buttons),
    )


def _build_command_result(
    item: Dict,
    command_prefix: str,
    title_prefix: str,
    desc_prefix: str,
    idx: int,
    *,
    tier: str = "rich",
) -> InlineQueryResultArticle:
    vid = str(item.get("id") or "").strip()
    title = str(item.get("title") or "Unknown Track").strip()
    channel = _safe_channel(item)
    duration = _safe_duration(item)
    thumb = get_live_bot_pfp_url() if tier == "minimal" else _resolve_thumb(item, vid)
    link = f"https://www.youtube.com/watch?v={vid}" if _VALID_VID_RE.match(vid) else str(item.get("link") or "").strip()
    tag = command_prefix.lstrip("/")

    return InlineQueryResultArticle(
        id=f"{tag}_{idx}_{vid[:20]}",
        title=f"{title_prefix} {title[:70]}",
        description=f"{desc_prefix} • ⏳ {duration} • {channel}",
        thumb_url=thumb or None,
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
            from youtubesearchpython.__future__ import VideosSearch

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
    tier: str = "rich",
) -> List[InlineQueryResultArticle]:
    results: List[InlineQueryResultArticle] = []
    if mode == "play":
        for i, item in enumerate(tracks[:10]):
            results.append(_build_command_result(item, "/play", "▶ Pʟᴀʏ:", "🎵 Play Audio in VC", i, tier=tier))
    elif mode == "vplay":
        for i, item in enumerate(tracks[:10]):
            results.append(_build_command_result(item, "/vplay", "🎬 Vɪᴅᴇᴏ:", "🎬 Play Video in VC", i, tier=tier))
    elif mode == "song":
        for i, item in enumerate(tracks[:10]):
            results.append(_build_command_result(item, "/song", "⬇ Dᴏᴡɴʟᴏᴀᴅ:", "⬇ Download Audio / Video", i, tier=tier))
    elif mode == "card":
        for i, item in enumerate(tracks[:10]):
            results.append(_build_track_card(item, bot_username, i, tier=tier))
    elif chat_type in (enums.ChatType.GROUP, enums.ChatType.SUPERGROUP):
        top = tracks[0]
        results.append(_build_command_result(top, "/play", "▶ Pʟᴀʏ:", "🎵 Play Audio in VC", 0, tier=tier))
        results.append(_build_command_result(top, "/vplay", "🎬 Vɪᴅᴇᴏ:", "🎬 Play Video in VC", 1, tier=tier))
        for i, item in enumerate(tracks[1:8], start=2):
            results.append(_build_command_result(item, "/play", "▶ Pʟᴀʏ:", "🎵 Play Audio in VC", i, tier=tier))
        results.append(_build_track_card(top, bot_username, 9, tier=tier))
    elif chat_type == enums.ChatType.BOT:
        top = tracks[0]
        results.append(_build_command_result(top, "/song", "⬇ Dᴏᴡɴʟᴏᴀᴅ:", "⬇ Download Song in DM", 0, tier=tier))
        for i, item in enumerate(tracks[1:8], start=1):
            results.append(_build_command_result(item, "/song", "⬇ Dᴏᴡɴʟᴏᴀᴅ:", "⬇ Download Song in DM", i, tier=tier))
        results.append(_build_track_card(top, bot_username, 9, tier=tier))
    else:
        for i, item in enumerate(tracks[:10]):
            results.append(_build_track_card(item, bot_username, i, tier=tier))
    return results


async def _send_inline_answer(
    client,
    query_id: str,
    results: List[InlineQueryResultArticle],
    *,
    cache_time: int,
    allow_mtproto: bool = False,
) -> bool:
    """Answer inline query via Bot API HTTP JSON first, with optional MTProto fallback."""
    api_payload = [_to_bot_api_article(r, idx, include_thumb=True) for idx, r in enumerate(results[:10])]
    ok, err_desc = await answer_inline_query_bot_api(
        query_id,
        api_payload,
        cache_time=cache_time,
    )
    if ok:
        _INLINE_METRICS["bot_api_ok"] += 1
        return True

    _INLINE_METRICS["errors"] += 1
    _INLINE_METRICS["last_error"] = err_desc or "unknown"
    if "QUERY_ID_INVALID" in err_desc.upper() or "query is too old" in err_desc.lower():
        return True

    if allow_mtproto:
        no_thumb_payload = [_to_bot_api_article(r, idx, include_thumb=False) for idx, r in enumerate(results[:10])]
        ok2, err2 = await answer_inline_query_bot_api(
            query_id,
            no_thumb_payload,
            cache_time=cache_time,
        )
        if ok2:
            _INLINE_METRICS["bot_api_ok"] += 1
            return True
        try:
            await client.answer_inline_query(
                query_id,
                results=results[:10],
                cache_time=cache_time,
            )
            _INLINE_METRICS["mtproto_ok"] += 1
            return True
        except Exception as err:
            _INLINE_METRICS["last_error"] = f"{err2} | mtproto: {err}"
            _LOGGER.warning("[INLINE] MTProto answer_inline_query failed: %s", err)
    return False


@app.on_inline_query()
@capture_internal_err
async def inline_query_handler(client, inline_query: InlineQuery):
    from_user = getattr(inline_query, "from_user", None)
    if from_user and from_user.id in BANNED_USERS:
        return

    _INLINE_METRICS["queries"] += 1
    raw_text = (inline_query.query or "").strip()
    chat_type = getattr(inline_query, "chat_type", None)
    _LOGGER.info(
        "[INLINE] Received query=%r chat_type=%s user=%s",
        raw_text[:60],
        chat_type,
        getattr(from_user, "id", None),
    )

    if not raw_text:
        defaults = _build_default_results()
        if not await _send_inline_answer(client, inline_query.id, defaults, cache_time=0, allow_mtproto=False):
            await _send_inline_answer(client, inline_query.id, defaults, cache_time=0, allow_mtproto=True)
        return

    mode, search_query = _parse_inline_mode(raw_text)
    if not search_query:
        return

    tracks = await _search_inline_tracks(search_query, limit=8)
    bot_username = getattr(app, "username", None) or getattr(config, "BOT_USERNAME", None) or "KhushiMusicBot"

    if not tracks:
        live_pfp = get_live_bot_pfp_url()
        empty_result = [
            InlineQueryResultArticle(
                id="empty_0",
                title="ɴᴏ ʀᴇꜱᴜʟᴛꜱ ꜰᴏᴜɴᴅ",
                description=f"ᴛʀʏ ᴀ ᴅɪꜰꜰᴇʀᴇɴᴛ ᴋᴇʏᴡᴏʀᴅ ꜰᴏʀ '{search_query[:40]}'",
                thumb_url=live_pfp or None,
                input_message_content=InputTextMessageContent(
                    f"<blockquote>❌ ɴᴏ ʀᴇꜱᴜʟᴛꜱ ꜰᴏᴜɴᴅ ꜰᴏʀ <code>{html.escape(search_query[:80])}</code></blockquote>",
                    parse_mode=enums.ParseMode.HTML,
                    disable_web_page_preview=True,
                ),
            )
        ]
        await _send_inline_answer(client, inline_query.id, empty_result, cache_time=10, allow_mtproto=True)
        return

    for tier, allow_mtproto in (("rich", False), ("rich_plain_kb", False), ("minimal", True)):
        results = _compose_results(
            tracks,
            mode=mode,
            chat_type=chat_type,
            bot_username=bot_username,
            tier=tier,
        )
        if await _send_inline_answer(
            client,
            inline_query.id,
            results,
            cache_time=15,
            allow_mtproto=allow_mtproto,
        ):
            break


@app.on_message(filters.command(["inlinecheck"], prefixes=["/", "."]) & config.OWNER_FILTER)
async def inline_diag_cmd(client, message: Message):
    """Owner-only live diagnostic for Telegram Inline Mode."""
    t0 = time.monotonic()
    info = await get_bot_full_info()
    supports_inline = info.get("supports_inline_queries") if info else "unknown"
    bot_uname = (info or {}).get("username") or getattr(app, "username", None) or "?"
    live_pfp_url = get_live_bot_pfp_url() or "none (thumbnail omitted)"
    try:
        search_res = await _search_inline_tracks("kesariya", limit=3)
        search_status = f"{len(search_res)} tracks ({int((time.monotonic() - t0) * 1000)}ms)"
    except Exception as e:
        search_status = f"ERR: {e}"

    iq_handlers = 0
    try:
        from pyrogram.handlers import InlineQueryHandler

        for grp in app.dispatcher.groups.values():
            iq_handlers += sum(1 for h in grp if isinstance(h, InlineQueryHandler))
    except Exception:
        iq_handlers = -1

    await message.reply_text(
        f"<blockquote>"
        f"<b><u>ɪɴʟɪɴᴇ · ᴅɪᴀɢɴᴏꜱᴛɪᴄ</u></b>\n\n"
        f"• <b>ʙᴏᴛ :</b> @{html.escape(str(bot_uname))}\n"
        f"• <b>@BotFather Inline :</b> <code>{supports_inline}</code>\n"
        f"• <b>Live PFP URL :</b> <code>{html.escape(str(live_pfp_url))}</code>\n"
        f"• <b>Handlers Registered :</b> <code>{iq_handlers}</code>\n"
        f"• <b>Search Check :</b> <code>{html.escape(search_status)}</code>\n"
        f"• <b>Queries Received :</b> <code>{_INLINE_METRICS['queries']}</code>\n"
        f"• <b>BotAPI OK / MTProto OK :</b> <code>{_INLINE_METRICS['bot_api_ok']} / {_INLINE_METRICS['mtproto_ok']}</code>\n"
        f"• <b>Errors :</b> <code>{_INLINE_METRICS['errors']}</code>\n"
        f"• <b>Last Error :</b> <code>{html.escape(str(_INLINE_METRICS['last_error'])[:180])}</code>"
        f"</blockquote>",
        disable_web_page_preview=True,
    )
