"""KHUSHI — Stats Plugin."""

import asyncio
import html

from pyrogram import filters
from pyrogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from KHUSHI.utils.inline import InlineKeyboardButton

from KHUSHI import app
from KHUSHI.misc import SUDOERS, db
from KHUSHI.utils import bot_sys_stats
from KHUSHI.utils.database import (
    get_active_chats,
    get_active_video_chats,
    get_banned_users,
    get_gbanned,
    get_served_chats,
    get_served_users,
    get_sudoers,
)
from config import BANNED_USERS, OWNER_FILTER, OWNER_ID, OWNER_IDS, STATS_VID_URL


_E = {
    "globe":  '<emoji id="5316832074047441823">🌐</emoji>',
    "user":   '<emoji id="5884366771913233289">👤</emoji>',
    "music":  '<emoji id="5994566609002303309">🎵</emoji>',
    "video":  '<emoji id="5375464961822695044">🎬</emoji>',
    "time":   '<emoji id="5123230779593196220">⏰</emoji>',
    "cpu":    '<emoji id="5215186239853964761">🖥</emoji>',
    "ram":    '<emoji id="5834767463081840315">🔵</emoji>',
    "disk":   '<emoji id="5040036030414062506">💬</emoji>',
    "crown":  '<emoji id="5039727497143387500">👑</emoji>',
    "fire":   '<emoji id="5039644681583985437">🔥</emoji>',
    "banned": '<emoji id="5039671744172917707">🚫</emoji>',
    "block":  '<emoji id="5895483165182529286">🛡</emoji>',
}


def _stats_keyboard(is_sudo: bool) -> InlineKeyboardMarkup:
    rows = []
    if is_sudo:
        rows.append([
            InlineKeyboardButton("˹ᴏᴠᴇʀᴀʟʟ˼",  callback_data="kstats:overview", style="primary"),
            InlineKeyboardButton("˹sʏsᴛᴇᴍ˼",    callback_data="kstats:system",   style="primary"),
        ])
    else:
        rows.append([
            InlineKeyboardButton("˹ᴏᴠᴇʀᴀʟʟ sᴛᴀᴛs˼", callback_data="kstats:overview", style="primary"),
        ])
    rows.append([InlineKeyboardButton("˹ᴄʟᴏsᴇ˼", callback_data="kstats:close", style="danger")])
    return InlineKeyboardMarkup(rows)


def _back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("˹ʙᴀᴄᴋ˼",  callback_data="kstats:back",  style="success"),
        InlineKeyboardButton("˹ᴄʟᴏsᴇ˼", callback_data="kstats:close", style="danger"),
    ]])


async def _main_text() -> str:
    try:
        served_chats = len(await get_served_chats())
    except Exception:
        served_chats = 0
    try:
        served_users = len(await get_served_users())
    except Exception:
        served_users = 0
    try:
        active_audio = len(await get_active_chats())
    except Exception:
        active_audio = 0
    try:
        active_video = len(await get_active_video_chats())
    except Exception:
        active_video = 0
    UP, CPU, RAM, DISK = await bot_sys_stats()
    return (
        "<blockquote>"
        "┌── ˹ <b><u>ʙɪʟʟɪ sᴛᴀᴛs</u></b> ˼ ──●\n"
        f"┆{_E['globe']} <b>sᴇʀᴠᴇᴅ ɢʀᴏᴜᴘs :</b> <code>{served_chats}</code>\n"
        f"┆{_E['user']} <b>sᴇʀᴠᴇᴅ ᴜsᴇʀs :</b> <code>{served_users}</code>\n"
        f"┆{_E['music']} <b>ᴀᴄᴛɪᴠᴇ ᴀᴜᴅɪᴏ :</b> <code>{active_audio}</code>\n"
        f"┆{_E['video']} <b>ᴀᴄᴛɪᴠᴇ ᴠɪᴅᴇᴏ :</b> <code>{active_video}</code>\n"
        "├──────────────────────\n"
        f"┆{_E['time']} <b>ᴜᴘᴛɪᴍᴇ :</b> <code>{UP}</code>\n"
        f"┆{_E['cpu']} <b>ᴄᴘᴜ :</b> <code>{CPU}</code>\n"
        f"┆{_E['ram']} <b>ʀᴀᴍ :</b> <code>{RAM}</code>\n"
        f"┆{_E['disk']} <b>ᴅɪsᴋ :</b> <code>{DISK}</code>\n"
        "└──────────────────────●"
        "</blockquote>"
    )


async def _overview_text() -> str:
    try:
        served_chats = len(await get_served_chats())
    except Exception:
        served_chats = 0
    try:
        served_users = len(await get_served_users())
    except Exception:
        served_users = 0
    try:
        active_audio = len(await get_active_chats())
    except Exception:
        active_audio = 0
    try:
        active_video = len(await get_active_video_chats())
    except Exception:
        active_video = 0
    try:
        sudoers = len(await get_sudoers())
    except Exception:
        sudoers = 0
    try:
        gbanned = len(await get_gbanned())
    except Exception:
        gbanned = 0
    try:
        banned = len(await get_banned_users())
    except Exception:
        banned = 0
    return (
        "<blockquote>"
        "┌────── ˹ <b><u>ᴏᴠᴇʀᴀʟʟ sᴛᴀᴛs</u></b> ˼─── ⏤‌‌●\n"
        f"┆{_E['globe']} <b>sᴇʀᴠᴇᴅ ɢʀᴏᴜᴘs :</b> <code>{served_chats}</code>\n"
        f"┆{_E['user']} <b>sᴇʀᴠᴇᴅ ᴜsᴇʀs :</b> <code>{served_users}</code>\n"
        f"┆{_E['music']} <b>ᴀᴄᴛɪᴠᴇ ᴀᴜᴅɪᴏ ᴄᴀʟʟs :</b> <code>{active_audio}</code>\n"
        f"┆{_E['video']} <b>ᴀᴄᴛɪᴠᴇ ᴠɪᴅᴇᴏ ᴄᴀʟʟs :</b> <code>{active_video}</code>\n"
        f"┆{_E['crown']} <b>sᴜᴅᴏᴇʀs :</b> <code>{sudoers}</code>\n"
        f"┆{_E['banned']} <b>ɢʟᴏʙᴀʟ ʙᴀɴɴᴇᴅ :</b> <code>{gbanned}</code>\n"
        f"┆{_E['block']} <b>ʙʟᴏᴄᴋᴇᴅ ᴜsᴇʀs :</b> <code>{banned}</code>\n"
        "└──────────────────────●"
        "</blockquote>"
    )


async def _system_text() -> str:
    UP, CPU, RAM, DISK = await bot_sys_stats()
    return (
        "<blockquote>"
        "┌────── ˹ <b><u>sʏsᴛᴇᴍ sᴛᴀᴛs</u></b> ˼─── ⏤‌‌●\n"
        f"┆{_E['time']} <b>ᴜᴘᴛɪᴍᴇ :</b> <code>{UP}</code>\n"
        f"┆{_E['cpu']} <b>ᴄᴘᴜ :</b> <code>{CPU}</code>\n"
        f"┆{_E['ram']} <b>ʀᴀᴍ :</b> <code>{RAM}</code>\n"
        f"┆{_E['disk']} <b>ᴅɪsᴋ :</b> <code>{DISK}</code>\n"
        "└──────────────────────●"
        "</blockquote>"
    )


@app.on_message(filters.command(["stats", "stat"], prefixes=["/", ".", "!"]) & OWNER_FILTER & ~BANNED_USERS)
async def stats_command(_, message: Message):
    if not message.from_user or message.from_user.id not in OWNER_IDS:
        return
    is_sudo = True
    text = await _main_text()
    markup = _stats_keyboard(is_sudo)
    if STATS_VID_URL:
        from KHUSHI.utils.draft_stream import send_bot_api_message
        sent = await send_bot_api_message(
            message.chat.id, text, markup=markup, preview_url=STATS_VID_URL, show_above_text=True
        )
        if sent:
            return
        from KHUSHI.utils.raw_send import send_msg_invert_preview
        res = await send_msg_invert_preview(
            app, message.chat.id, f'<a href="{STATS_VID_URL}">\u200c</a>{text}', markup
        )
        if res:
            return
    await message.reply_text(text, reply_markup=markup, disable_web_page_preview=True)


@app.on_callback_query(filters.regex(r"^kstats:overview$") & ~BANNED_USERS)
async def kstats_overview_cb(_, cb: CallbackQuery):
    if not cb.from_user or cb.from_user.id not in OWNER_IDS:
        return await cb.answer("🚫 ᴏɴʟʏ ᴏᴡɴᴇʀ ᴄᴀɴ ᴀᴄᴄᴇss sᴛᴀᴛs.", show_alert=True)
    text = await _overview_text()
    markup = _back_keyboard()
    try:
        from KHUSHI.plugins.start import _raw_edit
        if await _raw_edit(app, cb.message.chat.id, cb.message.id, text, markup, media_url=STATS_VID_URL or None):
            return
    except Exception:
        pass
    try:
        await cb.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except Exception:
        await cb.answer()


@app.on_callback_query(filters.regex(r"^kstats:system$") & ~BANNED_USERS)
async def kstats_system_cb(_, cb: CallbackQuery):
    if not cb.from_user or cb.from_user.id not in OWNER_IDS:
        return await cb.answer("🚫 ᴏɴʟʏ ᴏᴡɴᴇʀ ᴄᴀɴ ᴀᴄᴄᴇss sᴛᴀᴛs.", show_alert=True)
    text = await _system_text()
    markup = _back_keyboard()
    try:
        from KHUSHI.plugins.start import _raw_edit
        if await _raw_edit(app, cb.message.chat.id, cb.message.id, text, markup, media_url=STATS_VID_URL or None):
            return
    except Exception:
        pass
    try:
        await cb.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except Exception:
        await cb.answer()


@app.on_callback_query(filters.regex(r"^kstats:back$") & ~BANNED_USERS)
async def kstats_back_cb(_, cb: CallbackQuery):
    if not cb.from_user or cb.from_user.id not in OWNER_IDS:
        return await cb.answer("🚫 ᴏɴʟʏ ᴏᴡɴᴇʀ ᴄᴀɴ ᴀᴄᴄᴇss sᴛᴀᴛs.", show_alert=True)
    text = await _main_text()
    markup = _stats_keyboard(True)
    try:
        from KHUSHI.plugins.start import _raw_edit
        if await _raw_edit(app, cb.message.chat.id, cb.message.id, text, markup, media_url=STATS_VID_URL or None):
            return
    except Exception:
        pass
    try:
        await cb.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except Exception:
        await cb.answer()


@app.on_callback_query(filters.regex(r"^kstats:close$") & ~BANNED_USERS)
async def kstats_close_cb(_, cb: CallbackQuery):
    if not cb.from_user or cb.from_user.id not in OWNER_IDS:
        return await cb.answer("🚫 ᴏɴʟʏ ᴏᴡɴᴇʀ ᴄᴀɴ ᴄʟᴏsᴇ ᴛʜɪs.", show_alert=True)
    try:
        await cb.message.delete()
    except Exception:
        await cb.answer()


@app.on_message(filters.command(["active", "activevc", "activevoice"], prefixes=["/", ".", "!"]) & OWNER_FILTER)
async def active_vc_cmd(_, message: Message):
    audio_ids = list(await get_active_chats() or [])
    video_ids = list(await get_active_video_chats() or [])
    all_ids = list(dict.fromkeys(audio_ids + video_ids))
    if not all_ids:
        return await message.reply_text(
            f"<blockquote>{_E['music']} <b><u>ᴀᴄᴛɪᴠᴇ ᴠᴄꜱ</u></b>\n\nɴᴏ ᴀᴄᴛɪᴠᴇ ᴠᴏɪᴄᴇ ᴄʜᴀᴛꜱ ʀɪɢʜᴛ ɴᴏᴡ.</blockquote>"
        )

    lines = []
    for i, cid in enumerate(all_ids[:20], 1):
        cur = db.get(cid) or []
        title = html.escape(str(cur[0].get("title", "Streaming"))[:32]) if cur else "Streaming"
        dur = html.escape(str(cur[0].get("dur", "?"))) if cur else "?"
        mode = "ᴠɪᴅᴇᴏ" if cid in video_ids else "ᴀᴜᴅɪᴏ"
        lines.append(f"┆<b>{i}.</b> <code>{cid}</code> [{mode}] — {title} (<code>{dur}</code>)")

    text = (
        "<blockquote>"
        f"┌── ˹ {_E['music']} <b><u>ᴀᴄᴛɪᴠᴇ ᴠᴄꜱ ({len(all_ids)})</u></b> ˼ ──●\n"
        + "\n".join(lines)
        + "\n└───────────────●"
        "</blockquote>"
    )
    await message.reply_text(text, disable_web_page_preview=True)


def _run_speedtest_sync() -> dict:
    import speedtest
    st = speedtest.Speedtest(secure=True)
    st.get_best_server()
    dl = st.download() / 1_000_000
    ul = st.upload() / 1_000_000
    res = st.results.dict()
    srv = res.get("server") or {}
    return {
        "dl": f"{dl:.2f} Mbps",
        "ul": f"{ul:.2f} Mbps",
        "ping": f"{res.get('ping', 0):.1f} ms",
        "srv": f"{srv.get('name', '?')} ({srv.get('country', '?')})",
    }


@app.on_message(filters.command(["speedtest", "spt"], prefixes=["/", ".", "!"]) & OWNER_FILTER)
async def speedtest_cmd(_, message: Message):
    wait_msg = await message.reply_text(
        f"<blockquote>{_E['fire']} <b><u>ꜱᴘᴇᴇᴅᴛᴇꜱᴛ</u></b>\nʀᴜɴɴɪɴɢ ꜱᴇʀᴠᴇʀ ꜱᴘᴇᴇᴅ ᴛᴇꜱᴛ...</blockquote>"
    )
    try:
        data = await asyncio.wait_for(asyncio.to_thread(_run_speedtest_sync), timeout=60)
    except Exception as e:
        return await wait_msg.edit_text(
            f"{_E['banned']} <b>ꜱᴘᴇᴇᴅᴛᴇꜱᴛ ꜰᴀɪʟᴇᴅ:</b> <code>{html.escape(type(e).__name__)}</code>"
        )
    await wait_msg.edit_text(
        "<blockquote>"
        f"┌── ˹ {_E['fire']} <b><u>ꜱᴘᴇᴇᴅᴛᴇꜱᴛ</u></b> ˼ ──●\n"
        f"┆{_E['globe']} <b>ᴅᴏᴡɴʟᴏᴀᴅ :</b> <code>{html.escape(data['dl'])}</code>\n"
        f"┆{_E['time']} <b>ᴜᴘʟᴏᴀᴅ :</b> <code>{html.escape(data['ul'])}</code>\n"
        f"┆{_E['cpu']} <b>ᴘɪɴɢ :</b> <code>{html.escape(data['ping'])}</code>\n"
        f"┆{_E['disk']} <b>ꜱᴇʀᴠᴇʀ :</b> <code>{html.escape(data['srv'])}</code>\n"
        "└───────────────●"
        "</blockquote>"
    )
