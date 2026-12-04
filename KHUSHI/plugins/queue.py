"""KHUSHI — Queue display with interactive controls."""

import html
from typing import Tuple

from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import Message

from KHUSHI import app
from KHUSHI.misc import db
from KHUSHI.utils import seconds_to_min
from KHUSHI.utils.database import get_cmode, get_lang
from KHUSHI.utils.inline.play import _progress_bar
from KHUSHI.utils.inline.queue import queue_panel_markup
from KHUSHI.utils.stream.message_replacer import replace_message
from config import BANNED_USERS
from strings import get_string, helpers

_E = {
    "fire": '<emoji id="4956222745814762495">❤️‍🔥</emoji>',
    "dot": '<emoji id="4958719848390591540">🦋</emoji>',
    "music": '<emoji id="5463107823946717464">🎵</emoji>',
    "zap": '<emoji id="6095843123252957701">⚡️</emoji>',
    "mic": '<emoji id="5884366771913233289">👤</emoji>',
    "clock": '<emoji id="5454415424319931791">⏳</emoji>',
    "star": '<emoji id="6021792097454002931">🪄</emoji>',
    "warn": '<emoji id="5420323339723881652">⚠️</emoji>',
    "list": '<emoji id="5938473438468378529">🎶</emoji>',
    "type": '<emoji id="5375464961822695044">🎬</emoji>',
    "next": '<emoji id="6192553546102085729">⏩</emoji>',
}


def build_queue_text(chat_id: int) -> Tuple[str, bool]:
    """Build formatted HTML text for the active queue and whether queued tracks follow."""
    q = db.get(chat_id)
    if not q:
        return (
            f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n"
            f"<blockquote>{_E['zap']} ǫᴜᴇᴜᴇ ɪꜱ ᴇᴍᴘᴛʏ.</blockquote>",
            False,
        )

    now = q[0]
    raw_title = str(now.get("title", "Unknown")).title()
    title = html.escape(raw_title[:36] + ("..." if len(raw_title) > 36 else ""))
    user = now.get("by", "Unknown")
    dur = html.escape(str(now.get("dur", "Unknown")))
    stype_raw = str(now.get("streamtype", "audio")).lower()
    stype = "ᴠɪᴅᴇᴏ" if stype_raw == "video" else "ᴀᴜᴅɪᴏ"
    played = int(now.get("played", 0) or 0)
    seconds = int(now.get("seconds", 0) or 0)

    if seconds > 0:
        bar = _progress_bar(played, seconds)
        time_str = f"{seconds_to_min(played)} / {dur}"
    else:
        bar = "▰▰▰▰▰▰▰▰▰▰ · ʟɪᴠᴇ"
        time_str = "ʟɪᴠᴇ"

    stype_icon = _E["type"] if stype_raw == "video" else _E["music"]

    text = (
        f"<blockquote>"
        f"┌── ˹ {stype_icon} <b><u>ɴᴏᴡ ᴘʟᴀʏɪɴɢ</u></b> ˼ ──●\n"
        f"┆{_E['fire']} <b>{title}</b>\n"
        f"┆\n"
        f"┆{stype_icon} <b>ᴍᴏᴅᴇ :</b>  <code>{stype}</code>\n"
        f"┆{_E['clock']} <b>ᴛɪᴍᴇ :</b>  <code>{time_str}</code>\n"
        f"┆{_E['mic']} <b>ʀᴇǫᴜᴇꜱᴛᴇᴅ :</b>  {user}\n"
        f"┆<code>{bar}</code>\n"
        f"└───────────────●"
        f"</blockquote>"
    )

    has_next = len(q) > 1
    if has_next:
        remaining = len(q) - 1
        text += f"\n\n<blockquote>┌── ˹ {_E['list']} <b><u>ᴜᴩ ɴᴇxᴛ ({remaining})</u></b> ˼ ──●\n"
        for i, item in enumerate(q[1:8], 1):
            t = html.escape(str(item.get("title", "Unknown")).title()[:32])
            d = html.escape(str(item.get("dur", "?")))
            by = item.get("by", "?")
            text += f"┆<b>{i}.</b> {t}  ·  <code>{d}</code>\n"
            text += f"┆   {_E['dot']} {by}\n"
        if len(q) > 8:
            text += f"┆{_E['star']} <i>+ {len(q) - 8} ᴍᴏʀᴇ ɪɴ ǫᴜᴇᴜᴇ</i>\n"
        text += "└───────────────●</blockquote>"

    return f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n{text}", has_next


@app.on_message(
    filters.command(
        ["q", "queue", "cqueue", "player", "cplayer", "playing", "cplaying"],
        prefixes=["/", ".", "!"],
    )
    & filters.group
    & ~BANNED_USERS
)
async def kqueue(_, message: Message):
    from KHUSHI.utils.raw_send import send_msg_invert_preview
    from config import next_play_video

    async def reply(text, markup=None, *, with_preview: bool = False):
        async def _send():
            if with_preview:
                from KHUSHI.utils.draft_stream import send_bot_api_message
                _pv = next_play_video()
                try:
                    sent = await send_bot_api_message(
                        message.chat.id,
                        text,
                        markup=markup,
                        preview_url=_pv or None,
                        show_above_text=True,
                    )
                    if sent and sent.get("message_id"):
                        try:
                            msg_obj = await asyncio.wait_for(
                                app.get_messages(message.chat.id, sent["message_id"]),
                                timeout=2.0,
                            )
                            if msg_obj:
                                return msg_obj
                        except Exception:
                            pass
                        class _QStub:
                            def __init__(self, cid: int, mid: int) -> None:
                                self.id = mid
                                self._cid = cid

                            async def delete(self) -> None:
                                try:
                                    await app.delete_messages(self._cid, self.id)
                                except Exception:
                                    pass

                        return _QStub(message.chat.id, sent["message_id"])
                except Exception:
                    pass
                if _pv:
                    res = await send_msg_invert_preview(
                        app, message.chat.id, f'<a href="{_pv}">\u200c</a>{text}', markup
                    )
                    if res:
                        return res
            return await message.reply_text(
                text,
                reply_markup=markup,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
            )

        return await replace_message(
            message.chat.id,
            "queue",
            _send,
            text,
            reply_markup=markup,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )

    is_channel = message.command[0].startswith("c")
    if is_channel:
        chat_id = await get_cmode(message.chat.id)
        if not chat_id:
            return await reply(
                f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n"
                f"<blockquote>{_E['warn']} ᴄʜᴀɴɴᴇʟ ᴘʟᴀʏ ɴᴏᴛ ꜱᴇᴛ.</blockquote>"
            )
    else:
        chat_id = message.chat.id

    q = db.get(chat_id)
    if not q:
        return await reply(
            f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n"
            f"<blockquote>{_E['zap']} ǫᴜᴇᴜᴇ ɪꜱ ᴇᴍᴘᴛʏ.</blockquote>"
        )

    text, has_next = build_queue_text(chat_id)
    lang = await get_lang(message.chat.id)
    _ = get_string(lang)
    markup = queue_panel_markup(_, chat_id, has_next=has_next)
    await reply(
        text,
        markup,
        with_preview=True,
    )
