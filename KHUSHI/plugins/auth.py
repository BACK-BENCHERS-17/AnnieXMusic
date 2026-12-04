"""KHUSHI — Auth Users: /auth, /unauth, /authusers"""

from pyrogram import filters
from pyrogram.types import Message

from KHUSHI import app
from KHUSHI.utils.database import (
    delete_authuser,
    get_authuser,
    get_authuser_names,
    save_authuser,
)
from KHUSHI.utils.decorators import AdminActual
from KHUSHI.utils.decorators_annie.language import language
from KHUSHI.utils.extraction import extract_user
from KHUSHI.utils.formatters import int_to_alpha
from KHUSHI.utils.inline import close_markup
from config import BANNED_USERS, adminlist
from strings import helpers


def _rich_auth(text: str) -> str:
    return f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n<blockquote>{text}</blockquote>"


@app.on_message(filters.command("auth") & filters.group & ~BANNED_USERS)
@AdminActual
async def auth_user(client, message: Message, _):
    if not message.reply_to_message:
        if len(message.command) != 2:
            return await message.reply_text(_rich_auth(_["general_1"]), reply_markup=close_markup(_))
    user = await extract_user(message)
    token = await int_to_alpha(user.id)
    _check = await get_authuser_names(message.chat.id)
    count = len(_check)
    if int(count) == 25:
        return await message.reply_text(_rich_auth(_["auth_1"]), reply_markup=close_markup(_))
    if token not in _check:
        assis = {
            "auth_user_id": user.id,
            "auth_name": user.first_name,
            "admin_id": message.from_user.id,
            "admin_name": message.from_user.first_name,
        }
        get = adminlist.get(message.chat.id)
        if get:
            if user.id not in get:
                get.append(user.id)
        await save_authuser(message.chat.id, token, assis)
        return await message.reply_text(
            _rich_auth(_["auth_2"].format(user.mention)),
            reply_markup=close_markup(_),
        )
    else:
        return await message.reply_text(
            _rich_auth(_["auth_3"].format(user.mention)),
            reply_markup=close_markup(_),
        )


@app.on_message(filters.command("unauth") & filters.group & ~BANNED_USERS)
@AdminActual
async def unauth_user(client, message: Message, _):
    if not message.reply_to_message:
        if len(message.command) != 2:
            return await message.reply_text(_rich_auth(_["general_1"]), reply_markup=close_markup(_))
    user = await extract_user(message)
    token = await int_to_alpha(user.id)
    deleted = await delete_authuser(message.chat.id, token)
    get = adminlist.get(message.chat.id)
    if get:
        if user.id in get:
            get.remove(user.id)
    if deleted:
        return await message.reply_text(
            _rich_auth(_["auth_4"].format(user.mention)),
            reply_markup=close_markup(_),
        )
    else:
        return await message.reply_text(
            _rich_auth(_["auth_5"].format(user.mention)),
            reply_markup=close_markup(_),
        )


@app.on_message(
    filters.command(["authlist", "authusers"]) & filters.group & ~BANNED_USERS
)
@language
async def auth_users_list(client, message: Message, _):
    _wtf = await get_authuser_names(message.chat.id)
    if not _wtf:
        return await message.reply_text(_rich_auth(_["setting_4"]), reply_markup=close_markup(_))
    j = 0
    mystic = await message.reply_text(_rich_auth(_["auth_6"]))
    rows = []
    for umm in _wtf:
        _umm = await get_authuser(message.chat.id, umm)
        user_id = _umm["auth_user_id"]
        admin_id = _umm["admin_id"]
        admin_name = _umm["admin_name"]
        try:
            user = (await app.get_users(user_id)).first_name
            j += 1
        except Exception:
            continue
        rows.append(
            f'┆<emoji id="5884366771913233289">👤</emoji> <b>{j}.</b> {user} [<code>{user_id}</code>]\n'
            f'┆   <emoji id="5039727497143387500">👑</emoji> {_["auth_8"]} {admin_name} [<code>{admin_id}</code>]'
        )
    text = (
        f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n"
        f"<blockquote>"
        f'┌── ˹ <emoji id="5895483165182529286">🛡</emoji> <b><u>ᴀᴜᴛʜ · ᴜꜱᴇʀꜱ ({j})</u></b> ˼ ──●\n'
        + ("\n".join(rows) if rows else f'┆<emoji id="6095843123252957701">⚡️</emoji> ɴᴏ ᴜꜱᴇʀꜱ.')
        + "\n└───────────────●</blockquote>"
    )
    await mystic.edit_text(text, reply_markup=close_markup(_))
