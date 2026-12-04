"""KHUSHI — Ping."""

import random
from datetime import datetime

from pyrogram import enums, filters
from pyrogram.parser import Parser
from pyrogram.raw import functions as raw_func, types as raw_types
from pyrogram.types import InlineKeyboardMarkup, Message

from KHUSHI.utils.inline import ICONS, InlineKeyboardButton

from KHUSHI import app
from KHUSHI.core.call import JARVIS
from KHUSHI.utils import bot_sys_stats
from KHUSHI.utils.draft_stream import EFFECT_FIRE, send_bot_api_message, stream_draft_words
from KHUSHI.utils.raw_send import send_msg_invert_preview
from config import BANNED_USERS, PING_VID_URL, SUPPORT_CHAT
from strings import helpers

_BRAND = helpers.BILLI_BRAND
_E = {
    "ping":   '<emoji id="5269563867305879894">🏓</emoji>',
    "vc":     '<emoji id="6093587384954262033">📞</emoji>',
    "up":     '<emoji id="6337029193603225180">🕔</emoji>',
    "cpu":    '<emoji id="5215186239853964761">🖥</emoji>',
    "ram":    '<emoji id="5834767463081840315">🔵</emoji>',
    "disk":   '<emoji id="5040036030414062506">💬</emoji>',
    "zap":    '<emoji id="6095843123252957701">⚡️</emoji>',
}


@app.on_message(filters.command(["ping"], prefixes=["/", "."]) & ~BANNED_USERS)
async def khushi_ping(client, message: Message):
    start = datetime.now()
    await stream_draft_words(
        message.chat.id,
        [
            "Pinging server...",
            "Checking VC latency & live system stats...",
        ],
        word_delay=0.12,
        line_pause=0.35,
        hold_end=0.35,
        fallback_client=client,
        message_thread_id=getattr(message, "message_thread_id", None),
    )
    try:
        tgping = await JARVIS.ping()
    except Exception:
        tgping = "N/A"

    UP, CPU, RAM, DISK = await bot_sys_stats()
    ms = round((datetime.now() - start).microseconds / 1000, 2)

    caption = (
        f"<blockquote>{_BRAND}</blockquote>\n"
        f"<blockquote>"
        f"┌── ˹ {_E['zap']} <b><u>ʙɪʟʟɪ ᴘɪɴɢ</u></b> ˼ ──●\n"
        f"┆{_E['ping']} <b>ᴘɪɴɢ :</b> <code>{ms} ᴍs</code>\n"
        f"┆{_E['vc']} <b>ᴠᴄ ᴘɪɴɢ :</b> <code>{tgping}</code>\n"
        f"├──────────────────────\n"
        f"┆{_E['up']} <b>ᴜᴘᴛɪᴍᴇ :</b> <code>{UP}</code>\n"
        f"┆{_E['cpu']} <b>ᴄᴘᴜ :</b> <code>{CPU}</code>\n"
        f"┆{_E['ram']} <b>ʀᴀᴍ :</b> <code>{RAM}</code>\n"
        f"┆{_E['disk']} <b>ᴅɪsᴋ :</b> <code>{DISK}</code>\n"
        f"└──────────────────────●"
        f"</blockquote>"
    )

    _sc = SUPPORT_CHAT if SUPPORT_CHAT.startswith("http") else f"https://t.me/{SUPPORT_CHAT.lstrip('@')}"
    markup = InlineKeyboardMarkup([[
        InlineKeyboardButton("ꜱᴜᴘᴘᴏʀᴛ", url=_sc, style="default", icon_custom_emoji_id=ICONS["globe"]),
    ]])

    if message.chat.id > 0:
        sent = await send_bot_api_message(
            message.chat.id,
            caption,
            markup=markup,
            preview_url=PING_VID_URL or None,
            show_above_text=True,
            effect_id=EFFECT_FIRE,
            message_thread_id=getattr(message, "message_thread_id", None),
        )
        if sent:
            try:
                await message.delete()
            except Exception:
                pass
            return

    if PING_VID_URL:
        try:
            invert_text = f'<a href="{PING_VID_URL}">\u200c</a>{caption}'
            res = await send_msg_invert_preview(client, message.chat.id, invert_text, markup)
            if res:
                try:
                    await message.delete()
                except Exception:
                    pass
                return
        except Exception:
            pass
        try:
            await client.send_video(
                chat_id=message.chat.id,
                video=PING_VID_URL,
                caption=caption,
                supports_streaming=True,
                reply_markup=markup,
            )
            try:
                await message.delete()
            except Exception:
                pass
            return
        except Exception:
            pass
    await message.reply_text(caption, reply_markup=markup, disable_web_page_preview=True)
    try:
        await message.delete()
    except Exception:
        pass
