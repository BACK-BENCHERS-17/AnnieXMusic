import asyncio
import html
from html.parser import HTMLParser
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
    send_bot_api_message,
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
    "chosen_results": 0,
    "inline_edits_ok": 0,
    "errors": 0,
    "last_error": "none",
    "last_tier": "none",
    "tier_errors": [],
}
_BEST_INLINE_TIER: Optional[str] = None
_CARD_META_CACHE: Dict[str, Dict] = {}
_CARD_META_MAX = 512


def _remember_card_meta(result_id: str, meta: Dict) -> None:
    if len(_CARD_META_CACHE) >= _CARD_META_MAX:
        _CARD_META_CACHE.clear()
    _CARD_META_CACHE[result_id] = meta


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


class _BotApiEntityParser(HTMLParser):
    """Convert Telegram HTML into plain text + UTF-16 Bot API entities."""

    _SIMPLE_TAGS = {
        "b": "bold",
        "strong": "bold",
        "i": "italic",
        "em": "italic",
        "u": "underline",
        "ins": "underline",
        "s": "strikethrough",
        "strike": "strikethrough",
        "del": "strikethrough",
        "code": "code",
        "pre": "pre",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: List[str] = []
        self._utf16_pos = 0
        self._stack: List[Tuple[str, int, dict]] = []
        self._entities: List[dict] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag_l in self._SIMPLE_TAGS:
            self._stack.append((tag_l, self._utf16_pos, {"type": self._SIMPLE_TAGS[tag_l]}))
        elif tag_l == "blockquote":
            etype = "expandable_blockquote" if "expandable" in attr_map else "blockquote"
            self._stack.append((tag_l, self._utf16_pos, {"type": etype}))
        elif tag_l == "a" and attr_map.get("href"):
            self._stack.append((tag_l, self._utf16_pos, {"type": "text_link", "url": attr_map["href"]}))
        elif tag_l in ("tg-emoji", "emoji"):
            eid = attr_map.get("emoji-id") or attr_map.get("id") or ""
            if eid:
                self._stack.append((tag_l, self._utf16_pos, {"type": "custom_emoji", "custom_emoji_id": str(eid)}))

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        for idx in range(len(self._stack) - 1, -1, -1):
            open_tag, start_off, meta = self._stack[idx]
            if open_tag == tag_l:
                self._stack.pop(idx)
                length = self._utf16_pos - start_off
                if length > 0:
                    ent = {"offset": start_off, "length": length}
                    ent.update(meta)
                    self._entities.append(ent)
                break

    def handle_data(self, data: str) -> None:
        if not data:
            return
        self._parts.append(data)
        self._utf16_pos += _utf16_len(data)


def _html_to_bot_api_entities(html_text: str) -> Tuple[str, List[dict]]:
    """Return `(plain_text, entities)` with exact UTF-16 offsets for Bot API JSON."""
    parser = _BotApiEntityParser()
    parser.feed(_to_bot_api_html(html_text))
    parser.close()
    entities = sorted(parser._entities, key=lambda e: (e["offset"], -e["length"]))
    return "".join(parser._parts), entities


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
        is_rich_preview = raw_id.startswith(("card_", "cardl_"))
        has_rich_emoji = raw_id.startswith(("card_", "cardl_", "cardp_", "carde_", "cardmtp_", "cardmtpp_", "guide_"))
        use_entities = raw_id.startswith("carde_")
        thumb = getattr(article, "thumb_url", None)
        bot_uname = (getattr(app, "username", None) or getattr(config, "BOT_USERNAME", None) or "BilliMusicRobot").lstrip("@")
        formatted_html = _to_bot_api_html(raw_text) if has_rich_emoji else raw_text
        if "tg://user?id=" in formatted_html:
            formatted_html = re.sub(r"tg://user\?id=\d+", f"https://t.me/{bot_uname}", formatted_html)
        link_preview_opts = (
            {
                "is_disabled": False,
                "url": str(thumb),
                "prefer_large_media": True,
                "show_above_text": True,
            }
            if (is_rich_preview and thumb)
            else {"is_disabled": True}
        )
        if use_entities:
            plain_txt, ents = _html_to_bot_api_entities(formatted_html)
            content_obj = {
                "message_text": plain_txt,
                "entities": ents,
                "link_preview_options": link_preview_opts,
            }
        else:
            content_obj = {
                "message_text": formatted_html,
                "parse_mode": "HTML",
                "link_preview_options": link_preview_opts,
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


def _build_default_results(bot_username: str = "") -> List[InlineQueryResultArticle]:
    """Build fresh quick-control inline items + card discovery tips using the bot's live PFP."""
    live_pfp = get_live_bot_pfp_url()
    uname = (bot_username or getattr(app, "username", None) or "BilliMusicRobot").lstrip("@")
    results: List[InlineQueryResultArticle] = [
        InlineQueryResultArticle(
            id="guide_card",
            title=f"🃏 Cᴀʀᴅ: @{uname} card [song]",
            description="Sᴇɴᴅ ᴀ ʀɪᴄʜ sᴏɴɢ ᴄᴀʀᴅ (ᴏʀ ᴜsᴇ /card [song] ɪɴ ᴄʜᴀᴛ)",
            thumb_url=live_pfp or None,
            input_message_content=InputTextMessageContent(
                f'<b><emoji id="5188621441926438751">🎵</emoji> <u>ʀɪᴄʜ ꜱᴏɴɢ ᴄᴀʀᴅ</u></b>\n\n'
                f'<blockquote><i><emoji id="5472164874886846699">✨</emoji> <b>ɪɴʟɪɴᴇ :</b> <code>@{html.escape(uname)} card kesariya</code>\n\n'
                f'<emoji id="5431449001532594346">⚡️</emoji> <b>ɪɴ ᴄʜᴀᴛ :</b> <code>/card kesariya</code>\n'
                f'{_CARD_SPACER}</i></blockquote>',
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=True,
            ),
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("🔍 ꜱᴇᴀʀᴄʜ ɪɴʟɪɴᴇ", switch_inline_query_current_chat="card ")]]
            ),
        ),
        InlineQueryResultArticle(
            id="guide_modes",
            title="✨ Mᴏᴅᴇs: card · play · vplay · song",
            description=f"@{uname} card [song] | play [song] | vplay [song] | song [song]",
            thumb_url=live_pfp or None,
            input_message_content=InputTextMessageContent(
                f'<b><emoji id="5431449001532594346">⚡️</emoji> <u>ɪɴʟɪɴᴇ ᴄᴏᴍᴍᴀɴᴅꜱ</u></b>\n\n'
                f'<blockquote><i><emoji id="5471952986970267163">💎</emoji> <code>@{html.escape(uname)} card [song]</code> — ʀɪᴄʜ ᴛʀᴀᴄᴋ ᴄᴀʀᴅ\n'
                f'<emoji id="5188621441926438751">🎵</emoji> <code>@{html.escape(uname)} play [song]</code> — ᴘʟᴀʏ ᴀᴜᴅɪᴏ ɪɴ ᴠᴄ\n'
                f'<emoji id="5375464961822695044">🎬</emoji> <code>@{html.escape(uname)} vplay [song]</code> — ᴘʟᴀʏ ᴠɪᴅᴇᴏ ɪɴ ᴠᴄ\n'
                f'<emoji id="5420315771991497307">🔥</emoji> <code>@{html.escape(uname)} song [song]</code> — ᴅᴏᴡɴʟᴏᴀᴅ ɪɴ ᴅᴍ\n'
                f'{_CARD_SPACER}</i></blockquote>',
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=True,
            ),
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("🔍 ꜱᴇᴀʀᴄʜ ɪɴʟɪɴᴇ", switch_inline_query_current_chat="")]]
            ),
        ),
    ]
    items = [
        ("ctrl_pause", "Pᴀᴜsᴇ", "ᴘᴀᴜsᴇ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/pause"),
        ("ctrl_resume", "Rᴇsᴜᴍᴇ", "ʀᴇsᴜᴍᴇ ᴛʜᴇ ᴘᴀᴜsᴇᴅ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/resume"),
        ("ctrl_skip", "Sᴋɪᴘ", "sᴋɪᴘ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴀɴᴅ ᴍᴏᴠᴇ ᴛᴏ ᴛʜᴇ ɴᴇxᴛ ᴛʀᴀᴄᴋ.", "/skip"),
        ("ctrl_end", "Eɴᴅ", "ᴇɴᴅ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/end"),
        ("ctrl_shuffle", "Sʜᴜғғʟᴇ", "sʜᴜғғʟᴇ ᴛʜᴇ ǫᴜᴇᴜᴇᴅ sᴏɴɢs ɪɴ ᴛʜᴇ ᴘʟᴀʏʟɪsᴛ.", "/shuffle"),
        ("ctrl_loop", "Lᴏᴏᴘ", "ʟᴏᴏᴘ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ ᴛʀᴀᴄᴋ 3 ᴛɪᴍᴇs ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/loop 3"),
        ("ctrl_autoplay", "Aᴜᴛᴏᴘʟᴀʏ", "ᴛᴏɢɢʟᴇ sᴍᴀʀᴛ ᴀᴜᴛᴏᴘʟᴀʏ ᴍᴏᴅᴇ ғᴏʀ ᴛʜɪs ɢʀᴏᴜᴘ.", "/autoplay"),
    ]
    results.extend(
        InlineQueryResultArticle(
            id=rid,
            title=title,
            description=desc,
            thumb_url=live_pfp or None,
            input_message_content=InputTextMessageContent(cmd),
        )
        for rid, title, desc, cmd in items
    )
    return results


_CARD_SPACER = "⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀"


def _card_rich_text(
    title: str,
    channel: str,
    duration: str,
    vid: str,
    link: str,
    *,
    bot_username: str = "BilliMusicRobot",
) -> str:
    """Build track info card using verified official RestrictedEmoji IDs & full-width spacer."""
    safe_title = html.escape(title[:120])
    safe_channel = html.escape(channel[:64])
    safe_duration = html.escape(duration)
    safe_link = html.escape(link, quote=True)
    uname = (bot_username or getattr(app, "username", None) or getattr(config, "BOT_USERNAME", None) or "BilliMusicRobot").lstrip("@")
    raw_card = (
        f'<b><emoji id="5188621441926438751">🎵</emoji> <u>ᴛʀᴀᴄᴋ · ɪɴꜰᴏ</u></b>\n\n'
        f"<blockquote>"
        f'<emoji id="5420315771991497307">🔥</emoji> <a href="{safe_link}"><b>{safe_title}</b></a>\n\n'
        f'<emoji id="5373330964372004748">📺</emoji> <b>ᴄʜᴀɴɴᴇʟ :</b> <i>{safe_channel}</i>\n'
        f'<emoji id="5451732530048802485">⏳</emoji> <b>ᴅᴜʀᴀᴛɪᴏɴ :</b> <code>{safe_duration}</code>\n'
        f'<emoji id="5431449001532594346">⚡️</emoji> <b>ʏᴏᴜᴛᴜʙᴇ ɪᴅ :</b> <code>{html.escape(vid)}</code>\n'
        f"{_CARD_SPACER}"
        f"</blockquote>\n\n"
        f'<blockquote expandable><i><emoji id="5467406098367521267">👑</emoji> ᴘᴏᴡᴇʀᴇᴅ ʙʏ :- '
        f'<a href="tg://user?id=8867554878">𝚱 𝚮 𝐔 𝛅 𝚮 𝚰</a></i></blockquote>'
    )
    try:
        from KHUSHI.utils.owner_brand import apply_powered_by
        raw_card = apply_powered_by(raw_card)
    except Exception:
        pass
    if "tg://user?id=" in raw_card:
        raw_card = re.sub(r"tg://user\?id=\d+", f"https://t.me/{uname}", raw_card)
    return raw_card


def _card_styled_kb(vid: str, link: str, bot_username: str) -> InlineKeyboardMarkup:
    uname = (bot_username or "BilliMusicRobot").lstrip("@")
    return InlineKeyboardMarkup([
        [
            StyledBtn(
                "ᴅᴏᴡɴʟᴏᴀᴅ",
                url=f"https://t.me/{uname}?start=dl_{vid}",
                style="primary",
                icon_custom_emoji_id="5258336354642697821",
            ),
            StyledBtn(
                "ʏᴏᴜᴛᴜʙᴇ",
                url=link,
                style="danger",
                icon_custom_emoji_id="5375464961822695044",
            ),
        ],
        [
            StyledBtn(
                "ꜱᴇᴀʀᴄʜ ɪɴʟɪɴᴇ",
                switch_inline_query_current_chat="",
                style="default",
                icon_custom_emoji_id="5260341314095947411",
            ),
            StyledBtn(
                "ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴘ",
                url=f"https://t.me/{uname}?startgroup=true",
                style="success",
                icon_custom_emoji_id="5877219383691972108",
            ),
        ],
    ])


def _card_plain_kb(vid: str, link: str, bot_username: str) -> InlineKeyboardMarkup:
    uname = (bot_username or "BilliMusicRobot").lstrip("@")
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⬇ ᴅᴏᴡɴʟᴏᴀᴅ", url=f"https://t.me/{uname}?start=dl_{vid}"),
            InlineKeyboardButton("🎵 ʏᴏᴜᴛᴜʙᴇ", url=link),
        ],
        [
            InlineKeyboardButton("🔍 ꜱᴇᴀʀᴄʜ ɪɴʟɪɴᴇ", switch_inline_query_current_chat=""),
            InlineKeyboardButton("➕ ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴘ", url=f"https://t.me/{uname}?startgroup=true"),
        ],
    ])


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
            title=f"🃏 {title[:76]}",
            description=f"🃏 Card • ⏳ {duration} • {channel}",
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

    rich_card_text = _card_rich_text(title, channel, duration, vid, link, bot_username=bot_username)
    plain_kb = _card_plain_kb(vid, link, bot_username)
    styled_kb = _card_styled_kb(vid, link, bot_username)

    meta_payload = {
        "title": title,
        "channel": channel,
        "duration": duration,
        "vid": vid,
        "link": link,
        "thumb": thumb,
        "bot_username": bot_username,
    }

    if tier == "rich_preview_plain_kb":
        rid = f"cardl_{idx}_{vid[:20]}"
        _remember_card_meta(rid, meta_payload)
        return InlineQueryResultArticle(
            id=rid,
            title=f"🃏 {title[:76]}",
            description=f"🃏 Card • ⏳ {duration} • {channel}",
            thumb_url=thumb or None,
            input_message_content=InputTextMessageContent(
                rich_card_text,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=False,
            ),
            reply_markup=plain_kb,
        )

    if tier == "rich_plain_kb":
        rid = f"cardp_{idx}_{vid[:20]}"
        _remember_card_meta(rid, meta_payload)
        return InlineQueryResultArticle(
            id=rid,
            title=f"🃏 {title[:76]}",
            description=f"🃏 Card • ⏳ {duration} • {channel}",
            thumb_url=thumb or None,
            input_message_content=InputTextMessageContent(
                rich_card_text,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=True,
            ),
            reply_markup=plain_kb,
        )

    if tier == "rich_entities":
        rid = f"carde_{idx}_{vid[:20]}"
        _remember_card_meta(rid, meta_payload)
        return InlineQueryResultArticle(
            id=rid,
            title=f"🃏 {title[:76]}",
            description=f"🃏 Card • ⏳ {duration} • {channel}",
            thumb_url=thumb or None,
            input_message_content=InputTextMessageContent(
                rich_card_text,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=True,
            ),
            reply_markup=styled_kb,
        )

    if tier == "rich_mtproto":
        rid = f"cardmtp_{idx}_{vid[:20]}"
        _remember_card_meta(rid, meta_payload)
        return InlineQueryResultArticle(
            id=rid,
            title=f"🃏 {title[:76]}",
            description=f"🃏 Card • ⏳ {duration} • {channel}",
            thumb_url=thumb or None,
            input_message_content=InputTextMessageContent(
                rich_card_text,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=False,
            ),
            reply_markup=styled_kb,
        )

    if tier == "rich_mtproto_plain_kb":
        rid = f"cardmtpp_{idx}_{vid[:20]}"
        _remember_card_meta(rid, meta_payload)
        return InlineQueryResultArticle(
            id=rid,
            title=f"🃏 {title[:76]}",
            description=f"🃏 Card • ⏳ {duration} • {channel}",
            thumb_url=thumb or None,
            input_message_content=InputTextMessageContent(
                rich_card_text,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=True,
            ),
            reply_markup=plain_kb,
        )

    rid = f"card_{idx}_{vid[:20]}"
    _remember_card_meta(rid, meta_payload)
    return InlineQueryResultArticle(
        id=rid,
        title=f"🃏 {title[:76]}",
        description=f"🃏 Card • ⏳ {duration} • {channel}",
        thumb_url=thumb or None,
        input_message_content=InputTextMessageContent(
            rich_card_text,
            parse_mode=enums.ParseMode.HTML,
            disable_web_page_preview=False,
        ),
        reply_markup=styled_kb,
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
        results.append(_build_track_card(top, bot_username, 2, tier=tier))
        for i, item in enumerate(tracks[1:8], start=3):
            results.append(_build_command_result(item, "/play", "▶ Pʟᴀʏ:", "🎵 Play Audio in VC", i, tier=tier))
    elif chat_type == enums.ChatType.BOT:
        top = tracks[0]
        results.append(_build_command_result(top, "/song", "⬇ Dᴏᴡɴʟᴏᴀᴅ:", "⬇ Download Song in DM", 0, tier=tier))
        results.append(_build_track_card(top, bot_username, 1, tier=tier))
        for i, item in enumerate(tracks[1:8], start=2):
            results.append(_build_command_result(item, "/song", "⬇ Dᴏᴡɴʟᴏᴀᴅ:", "⬇ Download Song in DM", i, tier=tier))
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
    tier: str = "rich",
    use_bot_api: bool = True,
    allow_no_thumb_retry: bool = True,
    allow_mtproto: bool = False,
) -> bool:
    """Answer inline query via Bot API HTTP JSON or MTProto fallback, tracking per-tier diagnostics."""
    if use_bot_api:
        api_payload = [_to_bot_api_article(r, idx, include_thumb=True) for idx, r in enumerate(results[:10])]
        ok, err_desc = await answer_inline_query_bot_api(
            query_id,
            api_payload,
            cache_time=cache_time,
        )
        if ok:
            _INLINE_METRICS["bot_api_ok"] += 1
            _INLINE_METRICS["last_tier"] = tier
            return True

        _INLINE_METRICS["errors"] += 1
        _INLINE_METRICS["last_error"] = err_desc or "unknown"
        _INLINE_METRICS["tier_errors"] = (_INLINE_METRICS["tier_errors"] + [f"{tier}: {err_desc}"])[-6:]
        if "QUERY_ID_INVALID" in err_desc.upper() or "query is too old" in err_desc.lower():
            return True

        if allow_no_thumb_retry:
            no_thumb_payload = [_to_bot_api_article(r, idx, include_thumb=False) for idx, r in enumerate(results[:10])]
            ok2, err2 = await answer_inline_query_bot_api(
                query_id,
                no_thumb_payload,
                cache_time=cache_time,
            )
            if ok2:
                _INLINE_METRICS["bot_api_ok"] += 1
                _INLINE_METRICS["last_tier"] = f"{tier}_nothumb"
                return True
            if err2:
                _INLINE_METRICS["last_error"] = err2
                _INLINE_METRICS["tier_errors"] = (_INLINE_METRICS["tier_errors"] + [f"{tier}_nothumb: {err2}"])[-6:]

    if allow_mtproto:
        try:
            await client.answer_inline_query(
                query_id,
                results=results[:10],
                cache_time=cache_time,
            )
            _INLINE_METRICS["mtproto_ok"] += 1
            _INLINE_METRICS["last_tier"] = tier if "mtproto" in tier else f"{tier}_mtproto"
            return True
        except Exception as err:
            _INLINE_METRICS["last_error"] = f"mtproto({tier}): {err}"
            _INLINE_METRICS["tier_errors"] = (_INLINE_METRICS["tier_errors"] + [f"{tier}_mtproto: {err}"])[-6:]
            _LOGGER.warning("[INLINE] MTProto answer_inline_query failed (%s): %s", tier, err)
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
    bot_username = getattr(app, "username", None) or getattr(config, "BOT_USERNAME", None) or "BilliMusicRobot"
    _LOGGER.info(
        "[INLINE] Received query=%r chat_type=%s user=%s",
        raw_text[:60],
        chat_type,
        getattr(from_user, "id", None),
    )

    if not raw_text:
        defaults = _build_default_results(bot_username)
        if await _send_inline_answer(
            client, inline_query.id, defaults, cache_time=0, tier="default", use_bot_api=False, allow_mtproto=True
        ):
            return
        await _send_inline_answer(
            client, inline_query.id, defaults, cache_time=0, tier="default", use_bot_api=True, allow_mtproto=False
        )
        return

    mode, search_query = _parse_inline_mode(raw_text)
    if not search_query:
        return

    tracks = await _search_inline_tracks(search_query, limit=8)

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
        await _send_inline_answer(
            client, inline_query.id, empty_result, cache_time=10, tier="empty", use_bot_api=True, allow_mtproto=True
        )
        return

    global _BEST_INLINE_TIER
    _base_plan = [
        ("rich_mtproto", False, False, True),
        ("rich_mtproto_plain_kb", False, False, True),
        ("rich_entities", True, False, False),
        ("rich", True, False, False),
        ("rich_preview_plain_kb", True, False, False),
        ("rich_plain_kb", True, True, False),
        ("minimal", True, True, True),
    ]
    if _BEST_INLINE_TIER:
        _base_plan.sort(key=lambda entry: 0 if entry[0] == _BEST_INLINE_TIER else 1)

    for tier, use_bot_api, allow_no_thumb, allow_mtproto in _base_plan:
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
            tier=tier,
            use_bot_api=use_bot_api,
            allow_no_thumb_retry=allow_no_thumb,
            allow_mtproto=allow_mtproto,
        ):
            _BEST_INLINE_TIER = tier
            break


@app.on_chosen_inline_result()
@capture_internal_err
async def chosen_inline_handler(client, chosen_inline_result):
    """Refresh sent inline card via inline_message_id so Telegram renders custom emojis in chat/PM."""
    _INLINE_METRICS["chosen_results"] += 1
    imid = getattr(chosen_inline_result, "inline_message_id", None)
    rid = str(getattr(chosen_inline_result, "result_id", "") or "")
    if not imid or rid not in _CARD_META_CACHE:
        return

    meta = _CARD_META_CACHE[rid]
    rich_card_text = (
        _card_rich_text(
            meta["title"],
            meta["channel"],
            meta["duration"],
            meta["vid"],
            meta["link"],
            bot_username=meta["bot_username"],
        )
        + "\u2060"
    )
    styled_kb = _card_styled_kb(meta["vid"], meta["link"], meta["bot_username"])
    plain_kb = _card_plain_kb(meta["vid"], meta["link"], meta["bot_username"])

    for markup_try, preview_disabled in ((styled_kb, False), (plain_kb, True)):
        try:
            await client.edit_inline_text(
                imid,
                rich_card_text,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=preview_disabled,
                reply_markup=markup_try,
            )
            _INLINE_METRICS["inline_edits_ok"] += 1
            return
        except Exception as err:
            if "MESSAGE_NOT_MODIFIED" in str(err).upper():
                return

    try:
        from KHUSHI.utils.draft_stream import edit_inline_bot_api_message

        for markup_try, preview_url in ((styled_kb, meta["thumb"]), (plain_kb, None)):
            ok, _ = await edit_inline_bot_api_message(
                imid,
                rich_card_text,
                markup=markup_try,
                bot_username=meta["bot_username"],
                preview_url=preview_url,
                show_above_text=True,
            )
            if ok:
                _INLINE_METRICS["inline_edits_ok"] += 1
                return
    except Exception:
        pass


@app.on_message(filters.command(["card"], prefixes=["/", ".", ",", "!"]) & ~BANNED_USERS)
@capture_internal_err
async def card_command(client, message: Message):
    """Send a rich track info card directly in group or PM (supports full premium emojis)."""
    bot_username = (getattr(app, "username", None) or getattr(config, "BOT_USERNAME", None) or "BilliMusicRobot").lstrip("@")
    query = ""
    if len(message.command) > 1:
        query = message.text.split(None, 1)[1].strip()
    elif message.reply_to_message and (message.reply_to_message.text or message.reply_to_message.caption):
        query = (message.reply_to_message.text or message.reply_to_message.caption).strip()

    if not query:
        usage_text = (
            f'<b><emoji id="5188621441926438751">🎵</emoji> <u>ᴛʀᴀᴄᴋ · ᴄᴀʀᴅ</u></b>\n\n'
            f"<blockquote>"
            f'<emoji id="5472164874886846699">✨</emoji> <b>ɪɴ ᴄʜᴀᴛ :</b> <code>/card kesariya</code>\n'
            f'<emoji id="5431449001532594346">⚡️</emoji> <b>ɪɴʟɪɴᴇ :</b> <code>@{html.escape(bot_username)} card kesariya</code>\n'
            f"{_CARD_SPACER}"
            f"</blockquote>"
        )
        usage_kb = InlineKeyboardMarkup([
            [
                StyledBtn(
                    "ɪɴʟɪɴᴇ",
                    switch_inline_query_current_chat="",
                    style="primary",
                    icon_custom_emoji_id="5260341314095947411",
                ),
            ]
        ])
        sent = await send_bot_api_message(message.chat.id, usage_text, markup=usage_kb, preview_url=None)
        if sent:
            return
        return await message.reply_text(usage_text, reply_markup=usage_kb, disable_web_page_preview=True)

    status = await message.reply_text("🔍 <i>ꜰᴇᴛᴄʜɪɴɢ ᴄᴀʀᴅ...</i>", disable_web_page_preview=True)
    tracks = await _search_inline_tracks(query, limit=1)
    if not tracks:
        return await status.edit_text(
            f"<blockquote>❌ ɴᴏ ʀᴇꜱᴜʟᴛꜱ ꜰᴏᴜɴᴅ ꜰᴏʀ <code>{html.escape(query[:80])}</code></blockquote>",
            disable_web_page_preview=True,
        )

    item = tracks[0]
    vid = str(item.get("id") or "").strip()
    title = str(item.get("title") or "Unknown Track").strip()
    channel = _safe_channel(item)
    duration = _safe_duration(item)
    thumb = _resolve_thumb(item, vid)
    link = f"https://www.youtube.com/watch?v={vid}" if _VALID_VID_RE.match(vid) else str(item.get("link") or "").strip()

    card_text = _card_rich_text(title, channel, duration, vid, link, bot_username=bot_username)
    card_kb = _card_styled_kb(vid, link, bot_username)

    try:
        await status.delete()
    except Exception:
        pass

    sent = await send_bot_api_message(
        message.chat.id,
        card_text,
        markup=card_kb,
        preview_url=thumb,
        show_above_text=True,
    )
    if sent:
        return
    try:
        await message.reply_text(card_text, reply_markup=card_kb, disable_web_page_preview=False)
    except Exception:
        plain_kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("⬇ ᴅᴏᴡɴʟᴏᴀᴅ", url=f"https://t.me/{bot_username}?start=dl_{vid}"),
                InlineKeyboardButton("🎵 ʏᴏᴜᴛᴜʙᴇ", url=link),
            ]
        ])
        await message.reply_text(card_text, reply_markup=plain_kb, disable_web_page_preview=True)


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

    tier_errs = " | ".join(_INLINE_METRICS["tier_errors"][-3:]) or "none"
    await message.reply_text(
        f"<blockquote>"
        f"<b><u>ɪɴʟɪɴᴇ · ᴅɪᴀɢɴᴏꜱᴛɪᴄ</u></b>\n\n"
        f"• <b>ʙᴏᴛ :</b> @{html.escape(str(bot_uname))}\n"
        f"• <b>@BotFather Inline :</b> <code>{supports_inline}</code>\n"
        f"• <b>Live PFP URL :</b> <code>{html.escape(str(live_pfp_url))}</code>\n"
        f"• <b>Handlers Registered :</b> <code>{iq_handlers}</code>\n"
        f"• <b>Search Check :</b> <code>{html.escape(search_status)}</code>\n"
        f"• <b>Queries Received :</b> <code>{_INLINE_METRICS['queries']}</code>\n"
        f"• <b>Last Winning Tier :</b> <code>{html.escape(str(_INLINE_METRICS['last_tier']))}</code>\n"
        f"• <b>BotAPI OK / MTProto OK :</b> <code>{_INLINE_METRICS['bot_api_ok']} / {_INLINE_METRICS['mtproto_ok']}</code>\n"
        f"• <b>Chosen / Edits OK :</b> <code>{_INLINE_METRICS['chosen_results']} / {_INLINE_METRICS['inline_edits_ok']}</code>\n"
        f"• <b>Errors :</b> <code>{_INLINE_METRICS['errors']}</code>\n"
        f"• <b>Tier Errors :</b> <code>{html.escape(tier_errs[:220])}</code>"
        f"</blockquote>",
        disable_web_page_preview=True,
    )
