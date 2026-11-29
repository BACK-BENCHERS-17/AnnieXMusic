"""KHUSHI — Queue display with interactive controls."""

import html
from typing import Tuple

from pyrogram import filters
from pyrogram.types import Message

from KHUSHI import app
from KHUSHI.misc import db
from KHUSHI.utils import seconds_to_min
from KHUSHI.utils.database import get_cmode, get_lang, is_active_chat
from KHUSHI.utils.inline.play import _progress_bar
from KHUSHI.utils.inline.queue import queue_panel_markup
from config import BANNED_USERS
from strings import get_string

_E = {
    "fire": '<emoji id="5042225965518816316">❤️\u200d🔥</emoji>',
    "dot": '<emoji id="5972072533833289156">🔹</emoji>',
    "music": '<emoji id="5994566609002303309">🎵</emoji>',
    "zap": '<emoji id="5042334757040423886">⚡️</emoji>',
    "mic": '<emoji id="6030722571412967168">🎤</emoji>',
    "clock": '<emoji id="5123230779593196220">⏰</emoji>',
    "star": '<emoji id="5039827436737397847">✨</emoji>',
    "warn": '<emoji id="5420323339723881652">⚠️</emoji>',
    "list": '<emoji id="6039454987250044861">🔊</emoji>',
    "type": '<emoji id="5375464961822695044">🎬</emoji>',
    "next": '<emoji id="6192553546102085729">⏩</emoji>',
}


def build_queue_text(chat_id: int) -> Tuple[str, bool]:
    """Build formatted HTML text for the active queue and whether queued tracks follow."""
    q = db.get(chat_id)
    if not q:
        return f"<blockquote>{_E['zap']} ǫᴜᴇᴜᴇ ɪꜱ ᴇᴍᴘᴛʏ.</blockquote>", False

    now = q[0]
    title = html.escape(str(now.get("title", "Unknown")).title())
    user = now.get("by", "Unknown")
    dur = html.escape(str(now.get("dur", "Unknown")))
    stype = str(now.get("streamtype", "audio")).upper()
    played = int(now.get("played", 0) or 0)
    seconds = int(now.get("seconds", 0) or 0)

    if seconds > 0:
        bar = _progress_bar(played, seconds)
        time_str = f"{seconds_to_min(played)} / {dur}"
    else:
        bar = "━━ ʟɪᴠᴇ ━━"
        time_str = "ʟɪᴠᴇ"

    stype_icon = _E["type"] if stype == "VIDEO" else _E["music"]

    text = (
        f"<blockquote>"
        f"┌────── ˹ {_E['music']} <b><u>ɴᴏᴡ ᴩʟᴀʏɪɴɢ</u></b> ˼ ─── ⏤‌●\n"
        f"┆\n"
        f"┆{_E['fire']} <b>{title}</b>\n"
        f"┆\n"
        f"┆{stype_icon} <b>ᴛʏᴘᴇ :</b>  <code>{stype}</code>\n"
        f"┆{_E['clock']} <b>ᴘʀᴏɢʀᴇꜱꜱ :</b>  <code>{time_str}</code>\n"
        f"┆{_E['mic']} <b>ʀᴇǫᴜᴇꜱᴛᴇᴅ ʙʏ :</b>  {user}\n"
        f"┆\n"
        f"┆<code>{bar}</code>\n"
        f"└──────────────────●"
        f"</blockquote>"
    )

    has_next = len(q) > 1
    if has_next:
        remaining = len(q) - 1
        text += f"\n\n<blockquote>┌────── ˹ {_E['list']} <b><u>ᴜᴩ ɴᴇxᴛ ({remaining})</u></b> ˼ ─── ⏤‌●\n"
        for i, item in enumerate(q[1:8], 1):
            t = html.escape(str(item.get("title", "Unknown")).title()[:38])
            d = html.escape(str(item.get("dur", "?")))
            by = item.get("by", "?")
            text += f"┆{_E['next']} <b>{i}.</b> {t}  <code>{d}</code>  — {by}\n"
        if len(q) > 9:
            text += f"┆{_E['dot']} <i>... ᴀɴᴅ {len(q) - 9} ᴍᴏʀᴇ</i>\n"
        text += "└──────────────────●</blockquote>"

    return text, has_next


@app.on_message(
    filters.command(
        ["q", "queue", "cqueue", "player", "cplayer", "playing", "cplaying"],
        prefixes=["/", ".", "!"],
    )
    & filters.group
    & ~BANNED_USERS
)
async def kqueue(_, message: Message):
    is_channel = message.command[0].startswith("c")
    if is_channel:
        chat_id = await get_cmode(message.chat.id)
        if not chat_id:
            return await message.reply_text(
                f"<blockquote>{_E['warn']} ᴄʜᴀɴɴᴇʟ ᴘʟᴀʏ ɴᴏᴛ ꜱᴇᴛ.</blockquote>"
            )
    else:
        chat_id = message.chat.id

    if not await is_active_chat(chat_id):
        return await message.reply_text(
            f"<blockquote>{_E['warn']} ʙᴏᴛ ɪꜱ ɴᴏᴛ ᴀᴄᴛɪᴠᴇ ɪɴ ᴠᴏɪᴄᴇ ᴄʜᴀᴛ.</blockquote>"
        )

    q = db.get(chat_id)
    if not q:
        return await message.reply_text(
            f"<blockquote>{_E['zap']} ǫᴜᴇᴜᴇ ɪꜱ ᴇᴍᴘᴛʏ.</blockquote>"
        )

    text, has_next = build_queue_text(chat_id)
    lang = await get_lang(message.chat.id)
    _ = get_string(lang)
    await message.reply_text(text, reply_markup=queue_panel_markup(_, chat_id, has_next=has_next))
