"""KHUSHI — AutoEnd: /autoend (sudo only)"""

from pyrogram import filters
from pyrogram.types import Message

from KHUSHI import app
from config import OWNER_ID
from KHUSHI.utils.database import autoend_off, autoend_on
from KHUSHI.utils.inline import ICONS, InlineKeyboardButton
from pyrogram.types import InlineKeyboardMarkup
from strings import helpers


def _close_btn():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("ᴄʟᴏsᴇ", callback_data="close", style="danger", icon_custom_emoji_id=ICONS["close"]),
    ]])


@app.on_message(filters.command("autoend") & filters.user(OWNER_ID))
async def autoend_cmd(_, message: Message):
    usage = (
        f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n"
        f"<blockquote>"
        f'┌── ˹ <emoji id="6095843123252957701">⚡️</emoji> <b><u>ᴀᴜᴛᴏ · ᴇɴᴅ</u></b> ˼ ──●\n'
        f'┆<emoji id="4958719848390591540">🦋</emoji> <b>ᴜꜱᴀɢᴇ :</b>  <code>/autoend [enable | disable]</code>\n'
        f"└───────────────●"
        f"</blockquote>"
    )
    if len(message.command) != 2:
        return await message.reply_text(usage, reply_markup=_close_btn())
    state = message.text.split(None, 1)[1].strip().lower()
    if state == "enable":
        await autoend_on()
        await message.reply_text(
            f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n"
            f"<blockquote>"
            f'<emoji id="5852871561983299073">✅</emoji> <b><u>ᴀᴜᴛᴏ ᴇɴᴅ · ᴇɴᴀʙʟᴇᴅ</u></b>\n\n'
            f'<emoji id="6095843123252957701">⚡️</emoji> ᴀꜱꜱɪꜱᴛᴀɴᴛ ᴡɪʟʟ ᴀᴜᴛᴏᴍᴀᴛɪᴄᴀʟʟʏ ʟᴇᴀᴠᴇ ᴠᴄ ᴡʜᴇɴ ɴᴏ ᴏɴᴇ ɪꜱ ʟɪꜱᴛᴇɴɪɴɢ.'
            f"</blockquote>",
            reply_markup=_close_btn(),
        )
    elif state == "disable":
        await autoend_off()
        await message.reply_text(
            f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n"
            f"<blockquote>"
            f'<emoji id="5040042498634810056">❌</emoji> <b><u>ᴀᴜᴛᴏ ᴇɴᴅ · ᴅɪsᴀʙʟᴇᴅ</u></b>'
            f"</blockquote>",
            reply_markup=_close_btn(),
        )
    else:
        await message.reply_text(usage, reply_markup=_close_btn())
