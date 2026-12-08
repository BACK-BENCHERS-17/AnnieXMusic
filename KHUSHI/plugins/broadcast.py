"""KHUSHI — Broadcast Plugin (forward-tag removal + premium emoji)."""

import asyncio

from pyrogram import filters
from pyrogram.errors import FloodWait
from pyrogram.types import InlineKeyboardMarkup, Message

from KHUSHI.utils.inline import ICONS, InlineKeyboardButton

from KHUSHI import app
from KHUSHI.utils.database import get_served_chats, get_served_users, remove_served_chat
from config import OWNER_FILTER, OWNER_ID, OWNER_IDS, adminlist
from pyrogram.enums import ChatMembersFilter
from KHUSHI.utils.database import get_active_chats, get_authuser_names
from KHUSHI.utils.formatters import alpha_to_int

_BRAND = ""
_USAGE = (
    "<blockquote>"
    "⚡️ <b>ʙʀᴏᴀᴅᴄᴀꜱᴛ ᴜꜱᴀɢᴇ</b>\n\n"
    "Reply to a message <b>OR</b> write text:\n"
    "  <code>/bc [text]</code>\n"
    "  <code>/broadcast [text]</code>\n\n"
    "<b>Flags:</b>\n"
    "  <code>-pin</code>      — ꜱɪʟᴇɴᴛ ᴘɪɴ\n"
    "  <code>-pinloud</code>  — ᴘɪɴ ᴡɪᴛʜ ɴᴏᴛɪꜰɪᴄᴀᴛɪᴏɴ\n"
    "  <code>-user</code>     — ꜱᴇɴᴅ ᴛᴏ ᴜꜱᴇʀꜱ ᴛᴏᴏ\n"
    "  <code>-nf</code>       — ʀᴇᴍᴏᴠᴇ ꜰᴏʀᴡᴀʀᴅ ᴛᴀɢ\n"
    "  (ᴘʀᴇᴍɪᴜᴍ ᴇᴍᴏᴊɪ ᴀʟᴡᴀʏꜱ ᴘʀᴇꜱᴇʀᴠᴇᴅ)"
    "</blockquote>"
)

_FLAGS = ["-pin", "-pinloud", "-user", "-nf", "-noforward"]


async def _deliver(chat_id, from_chat, msg_id, no_fwd, text=None):
    if text is not None:
        return await app.send_message(chat_id, text=text)
    if no_fwd:
        return await app.copy_message(
            chat_id=chat_id, from_chat_id=from_chat, message_id=msg_id
        )
    return await app.forward_messages(
        chat_id=chat_id, from_chat_id=from_chat, message_ids=msg_id
    )


async def _do_broadcast(message: Message):
    no_fwd = any(f in message.text for f in ["-nf", "-noforward"])
    do_pin = "-pin" in message.text and "-pinloud" not in message.text
    do_pinloud = "-pinloud" in message.text
    do_user = "-user" in message.text

    text_msg = from_chat = msg_id = None

    if message.reply_to_message:
        from_chat = message.chat.id
        msg_id = message.reply_to_message.id
    else:
        if len(message.command) < 2:
            return await message.reply_text(_USAGE)
        q = message.text.split(None, 1)[1]
        for f in _FLAGS:
            q = q.replace(f, "")
        q = q.strip()
        if not q:
            return await message.reply_text(_USAGE)
        text_msg = q

    nf_badge = " <code>[ɴᴏ-ꜰᴡᴅ]</code>" if no_fwd else ""
    await message.reply_text(
        f"<blockquote>🎁 "
        f"<b>ʙʀᴏᴀᴅᴄᴀꜱᴛɪɴɢ...{nf_badge}</b></blockquote>"
    )

    sent = pin = failed_chats = 0
    chats = list(dict.fromkeys(
        int(c["chat_id"]) for c in await get_served_chats() if c.get("chat_id")
    ))

    for cid in chats:
        try:
            m = await _deliver(cid, from_chat, msg_id, no_fwd, text_msg)
            if do_pin:
                try:
                    await m.pin(disable_notification=True)
                    pin += 1
                except Exception:
                    pass
            elif do_pinloud:
                try:
                    await m.pin(disable_notification=False)
                    pin += 1
                except Exception:
                    pass
            sent += 1
            await asyncio.sleep(0.2)
        except FloodWait as fw:
            if fw.value > 200:
                continue
            await asyncio.sleep(fw.value)
            try:
                m = await _deliver(cid, from_chat, msg_id, no_fwd, text_msg)
                sent += 1
            except Exception:
                failed_chats += 1
        except Exception as err:
            failed_chats += 1
            ename = type(err).__name__
            if ename in ("ChatWriteForbidden", "ChannelPrivate", "ChatInvalid", "PeerIdInvalid", "UserNotParticipant"):
                try:
                    await remove_served_chat(cid)
                except Exception:
                    pass
            continue

    _close_btn = InlineKeyboardMarkup([[
        InlineKeyboardButton("ᴄʟᴏꜱᴇ", callback_data="close", style="danger", icon_custom_emoji_id=ICONS["close"]),
    ]])

    await message.reply_text(
        f"<blockquote>"
        f"🎁 <b>ᴅᴏɴᴇ</b>\n\n"
        f"🔹 "
        f"ꜱᴇɴᴛ ᴛᴏ <code>{sent}/{len(chats)}</code> ɢʀᴏᴜᴘꜱ · <code>{pin}</code> ᴘɪɴꜱ"
        + (f" · <code>{failed_chats}</code> ꜰᴀɪʟᴇᴅ" if failed_chats else "")
        + "</blockquote>",
        reply_markup=_close_btn,
    )

    if do_user:
        susr = failed_users = 0
        users = list(dict.fromkeys(
            int(u["user_id"]) for u in await get_served_users() if u.get("user_id")
        ))
        for uid in users:
            try:
                await _deliver(uid, from_chat, msg_id, no_fwd, text_msg)
                susr += 1
                await asyncio.sleep(0.2)
            except FloodWait as fw:
                if fw.value > 200:
                    continue
                await asyncio.sleep(fw.value)
                try:
                    await _deliver(uid, from_chat, msg_id, no_fwd, text_msg)
                    susr += 1
                except Exception:
                    failed_users += 1
            except Exception:
                failed_users += 1
                continue

        await message.reply_text(
            f"<blockquote>"
            f"🎁 <b>ᴜꜱᴇʀ ʙʀᴏᴀᴅᴄᴀꜱᴛ ᴅᴏɴᴇ</b>\n\n"
            f"🔹 "
            f"ꜱᴇɴᴛ ᴛᴏ <code>{susr}/{len(users)}</code> ᴜꜱᴇʀꜱ"
            + (f" · <code>{failed_users}</code> ꜰᴀɪʟᴇᴅ" if failed_users else "")
            + "</blockquote>",
            reply_markup=_close_btn,
        )


@app.on_message(
    filters.command(["broadcast", "bc"], prefixes=["/", "!", "."]) & OWNER_FILTER
)
async def broadcast_cmd(_, message: Message):
    if not message.from_user or message.from_user.id not in OWNER_IDS:
        return
    await _do_broadcast(message)


async def _refresh_adminlist():
    await asyncio.sleep(30)
    while True:
        try:
            for chat_id in await get_active_chats():
                if chat_id not in adminlist:
                    adminlist[chat_id] = []
                    async for m in app.get_chat_members(
                        chat_id, filter=ChatMembersFilter.ADMINISTRATORS
                    ):
                        if getattr(m.privileges, "can_manage_video_chats", False):
                            adminlist[chat_id].append(m.user.id)
                    for u in await get_authuser_names(chat_id):
                        adminlist[chat_id].append(await alpha_to_int(u))
        except Exception:
            pass
        await asyncio.sleep(10)
