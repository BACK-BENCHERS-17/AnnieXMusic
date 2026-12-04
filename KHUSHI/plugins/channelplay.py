"""KHUSHI — Channel Play: /channelplay"""

from pyrogram import filters
from pyrogram.enums import ChatMembersFilter, ChatMemberStatus, ChatType
from pyrogram.types import Message

from KHUSHI import app
from KHUSHI.utils.database import set_cmode
from KHUSHI.utils.decorators import AdminActual
from KHUSHI.utils.inline import close_markup
from config import BANNED_USERS
from strings import helpers


def _rich_cplay(text: str) -> str:
    return f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n<blockquote>{text}</blockquote>"


@app.on_message(filters.command(["channelplay"]) & filters.group & ~BANNED_USERS)
@AdminActual
async def channelplay_cmd(client, message: Message, _):
    if len(message.command) < 2:
        return await message.reply_text(
            _rich_cplay(_["cplay_1"].format(message.chat.title)),
            reply_markup=close_markup(_),
        )
    query = message.text.split(None, 2)[1].lower().strip()

    if query == "disable":
        await set_cmode(message.chat.id, None)
        return await message.reply_text(_rich_cplay(_["cplay_7"]), reply_markup=close_markup(_))

    elif query == "linked":
        chat = await app.get_chat(message.chat.id)
        if chat.linked_chat:
            chat_id = chat.linked_chat.id
            await set_cmode(message.chat.id, chat_id)
            return await message.reply_text(
                _rich_cplay(_["cplay_3"].format(chat.linked_chat.title, chat.linked_chat.id)),
                reply_markup=close_markup(_),
            )
        else:
            return await message.reply_text(_rich_cplay(_["cplay_2"]), reply_markup=close_markup(_))

    else:
        try:
            chat = await app.get_chat(query)
        except Exception:
            return await message.reply_text(_rich_cplay(_["cplay_4"]), reply_markup=close_markup(_))
        if chat.type != ChatType.CHANNEL:
            return await message.reply_text(_rich_cplay(_["cplay_5"]), reply_markup=close_markup(_))
        crid = None
        cusn = None
        try:
            async for user in app.get_chat_members(
                chat.id, filter=ChatMembersFilter.ADMINISTRATORS
            ):
                if user.status == ChatMemberStatus.OWNER:
                    cusn = user.user.username
                    crid = user.user.id
        except Exception:
            return await message.reply_text(_rich_cplay(_["cplay_4"]), reply_markup=close_markup(_))
        if crid != message.from_user.id:
            return await message.reply_text(
                _rich_cplay(_["cplay_6"].format(chat.title, cusn)),
                reply_markup=close_markup(_),
            )
        await set_cmode(message.chat.id, chat.id)
        return await message.reply_text(
            _rich_cplay(_["cplay_3"].format(chat.title, chat.id)),
            reply_markup=close_markup(_),
        )
