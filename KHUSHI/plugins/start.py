"""KHUSHI — Start & Help Plugin."""

import html
import logging
import random
import re

_LOGGER = logging.getLogger(__name__)


def _safe_text(text: str) -> str:
    """Strip Telegram custom-emoji wrappers, keep fallback unicode char.

    Used for contexts (e.g. media captions, button labels) where Telegram
    does not parse custom emoji tags so the raw markup would otherwise leak through.
    Handles both `<emoji id="...">x</emoji>` and `<tg-emoji emoji-id="...">x</tg-emoji>` forms.
    """
    text = re.sub(
        r'<tg-emoji\s+emoji-id=["\'][^"\']*["\']>(.*?)</tg-emoji>',
        r'\1', text, flags=re.DOTALL,
    )
    text = re.sub(
        r'<emoji\s+id=["\'][^"\']*["\']>(.*?)</emoji>',
        r'\1', text, flags=re.DOTALL,
    )
    return text


from pyrogram import enums, filters
from pyrogram.enums import ChatMemberStatus
from pyrogram.parser import Parser
from pyrogram.raw import functions as raw_func, types as raw_types
from pyrogram.types import ChatMemberUpdated, InlineKeyboardMarkup, InputMediaPhoto, Message

from KHUSHI import app
from KHUSHI.utils import bot_sys_stats
from KHUSHI.utils.database import (
    add_served_chat,
    get_lang,
    get_served_chats,
    remove_served_chat,
    track_served_chat,
    track_served_user,
)
from KHUSHI.utils.inline import ICONS, InlineKeyboardButton
from KHUSHI.utils.draft_stream import (
    EFFECT_HEART,
    send_bot_api_message,
    send_bot_api_rich_message,
    stream_draft_words,
)
from KHUSHI.utils.owner_brand import apply_powered_by
from KHUSHI.utils.raw_send import send_msg_invert_preview
from KHUSHI.utils.reactions import react_to_command
from KHUSHI.utils.inline.help import first_page, second_page, help_back_markup, private_help_panel
from config import BANNED_USERS, HELP_IMG_URL, HELP_VID_URL, LOGGER_ID, START_IMGS, START_VID_URL, SUPPORT_CHAT, SUPPORT_CHANNEL, next_start_video
from strings import get_string, helpers

_DOT = '<emoji id="5972072533833289156">🔹</emoji>'
_ZAP = '<emoji id="6095843123252957701">⚡️</emoji>'
_FIRE = '<emoji id="5039644681583985437">🔥</emoji>'
_SPARKLE = '<emoji id="5039827436737397847">✨</emoji>'
_STAR = _DOT
_MUSIC = '<emoji id="5463107823946717464">🎵</emoji>'
_VIDEO = '<emoji id="5375464961822695044">🎬</emoji>'
_TIME = '<emoji id="5123230779593196220">⏰</emoji>'
_CPU = '<emoji id="5215186239853964761">🖥</emoji>'
_RAM = '<emoji id="5834767463081840315">🔵</emoji>'
_DISK = '<emoji id="5040036030414062506">💬</emoji>'
_GIFT = '<emoji id="5409029744693897259">🎁</emoji>'
_CROSS = '<emoji id="5040042498634810056">❌</emoji>'
_BRAND = helpers.BILLI_BRAND
_BILLI_LOGO = helpers.BILLI_LOGO
_HEART = '<emoji id="4956222745814762495">❤️‍🔥</emoji>'
_CROWN = '<emoji id="5039727497143387500">👑</emoji>'
_PING = '<emoji id="5269563867305879894">🏓</emoji>'
_VC = '<emoji id="6093587384954262033">📞</emoji>'

START_TEXT = (
    "<blockquote>┌────── ˹ ɪɴғᴏʀᴍᴀᴛɪᴏɴ ˼──────●\n"
    f"┆{_HEART} ʜᴇʏ :- {{mention}}\n"
    f"┆{_MUSIC} ɪ ᴀᴍ :- {_BILLI_LOGO}\n"
    "└──────────────────────•</blockquote>\n\n"
    f"{_DOT} ᴍᴜsɪᴄ ʙᴏᴛ ғᴏʀ ᴛᴇʟᴇɢʀᴀᴍ ɢʀᴏᴜᴘs.\n"
    f"{_DOT} ɴᴏ ʟᴀɢ · ɴᴏ ᴀᴅs · ɴᴏ ᴘʀᴏᴍᴏ.\n"
    f"{_DOT} 24x7 ᴘʟᴀʏʙᴀᴄᴋ ᴡɪᴛʜ ʜɪ-ꜰɪ sᴏᴜɴᴅ ǫᴜᴀʟɪᴛʏ.\n"
    f"{_DOT} ᴘʟᴀʏ ᴡɪᴛʜ <code>/play</code>, <code>,play</code> ᴏʀ <code>play</code>.\n"
    f"{_ZAP} ᴛᴀᴘ <b>ʜᴇʟᴘ</b> ᴛᴏ ᴄʜᴇᴄᴋ ᴍʏ ᴄᴏᴍᴍᴀɴᴅs.\n\n"
    "<blockquote>┌────────────────────────•\n"
    f'┆{_CROWN} ᴘᴏᴡᴇʀᴇᴅ ʙʏ :- ˹ <a href="tg://user?id=8867554878">𝚱 𝚮 𝐔 𝛅 𝚮 𝚰</a> ˼\n'
    "└────────────────────────•</blockquote>"
)

GROUP_START_TEXT = (
    "<blockquote>"
    f"┌── ˹ {_BRAND} ˼ ──●\n"
    f"┆{_HEART} ʜᴇʏ :- {{mention}}\n"
    "└───────────────●"
    "</blockquote>\n"
    "<blockquote>"
    f"┌── ˹ {_ZAP} <b><u>ꜱʏꜱᴛᴇᴍ · ꜱᴛᴀᴛᴜꜱ</u></b> ˼ ──●\n"
    f"┆{_DOT} ᴍᴜsɪᴄ ʙᴏᴛ ғᴏʀ ᴛᴇʟᴇɢʀᴀᴍ ɢʀᴏᴜᴘs.\n"
    f"┆{_TIME} ᴜᴘᴛɪᴍᴇ : <code>{{uptime}}</code>\n"
    f"┆{_DISK} ꜱᴛᴏʀᴀɢᴇ : <code>{{disk}}</code>\n"
    f"┆{_CPU} ᴄᴘᴜ ʟᴏᴀᴅ : <code>{{cpu}}</code>\n"
    f"┆{_RAM} ʀᴀᴍ ᴜꜱᴀɢᴇ : <code>{{ram}}</code>\n"
    "┆\n"
    f"┆{_MUSIC} <code>/play</code> · <code>,play</code> · <code>play [ꜱᴏɴɢ]</code>\n"
    f"┆{_VIDEO} <code>/vplay</code> · <code>/skip</code> · <code>/queue</code> · <code>/reco</code>\n"
    "└───────────────●"
    "</blockquote>\n"
    "<blockquote>"
    f'{_CROWN} ᴘᴏᴡᴇʀᴇᴅ ʙʏ :- ˹ <a href="tg://user?id=8867554878">𝚱 𝚮 𝐔 𝛅 𝚮 𝚰</a> ˼'
    "</blockquote>"
)


async def _try_send_help_media(client, chat_id, caption, markup) -> bool:
    """Send help card with HELP_VID_URL invisible preview displayed ABOVE caption."""
    caption = apply_powered_by(caption)
    if HELP_VID_URL:
        sent = await send_bot_api_message(
            chat_id, caption, markup=markup, preview_url=HELP_VID_URL, show_above_text=True
        )
        if sent:
            return True
        try:
            invert_text = f'<a href="{HELP_VID_URL}">\u200c</a>{caption}'
            res = await send_msg_invert_preview(client, chat_id, invert_text, markup)
            if res:
                return True
        except Exception as e:
            _LOGGER.warning("[HELP_MEDIA] preview failed for chat=%s: %s", chat_id, e)
    return await _try_send_photo(client, chat_id, HELP_IMG_URL, caption, markup)


async def _try_send_start_media(client, chat_id, caption, markup, vid_url: str = None, effect_id: str = None) -> bool:
    """Send start card with a large invisible video preview above rich caption."""
    caption = apply_powered_by(caption)
    vid_url = vid_url or next_start_video() or START_VID_URL
    if vid_url:
        sent = await send_bot_api_message(
            chat_id,
            caption,
            markup=markup,
            preview_url=vid_url,
            show_above_text=True,
            effect_id=effect_id,
        )
        if sent:
            return True
        try:
            invert_text = f'<a href="{vid_url}">\u200c</a>{caption}'
            res = await send_msg_invert_preview(client, chat_id, invert_text, markup)
            if res:
                return True
        except Exception as e:
            _LOGGER.warning("[START_MEDIA] preview failed for chat=%s: %s", chat_id, e)
    img = random.choice(START_IMGS)
    return await _try_send_photo(client, chat_id, img, caption, markup)


def _group_start_kb():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴩ", url=f"https://t.me/{app.username}?startgroup=true", style="primary", icon_custom_emoji_id=ICONS["zap"]),
        ],
        [
            InlineKeyboardButton("ᴄᴏᴍᴍᴀɴᴅs", url=f"https://t.me/{app.username}?start=help", style="default", icon_custom_emoji_id=ICONS["settings"]),
            InlineKeyboardButton("ꜱᴜᴘᴘᴏʀᴛ", url=f"https://t.me/{SUPPORT_CHAT.rstrip('/').split('/')[-1]}", style="default", icon_custom_emoji_id=ICONS["user"]),
        ],
        [
            InlineKeyboardButton("ᴄʜᴀɴɴᴇʟ", url=SUPPORT_CHANNEL, style="default", icon_custom_emoji_id=ICONS["globe"]),
            InlineKeyboardButton("ᴄʟᴏꜱᴇ", callback_data="close", style="danger", icon_custom_emoji_id=ICONS["close"]),
        ],
    ])


def _start_kb():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴩ", url=f"https://t.me/{app.username}?startgroup=true", style="primary", icon_custom_emoji_id=ICONS["zap"]),
        ],
        [
            InlineKeyboardButton("ᴄᴏᴍᴍᴀɴᴅs", callback_data="khushi_help", style="default", icon_custom_emoji_id=ICONS["sparkle"]),
            InlineKeyboardButton("ɪɴʟɪɴᴇ", switch_inline_query_current_chat="", style="default", icon_custom_emoji_id=ICONS["music"]),
        ],
        [
            InlineKeyboardButton("ꜱᴜᴘᴘᴏʀᴛ", url=f"https://t.me/{SUPPORT_CHAT.rstrip('/').split('/')[-1]}", style="default", icon_custom_emoji_id=ICONS["user"]),
            InlineKeyboardButton("ᴄʜᴀɴɴᴇʟ", url=SUPPORT_CHANNEL, style="default", icon_custom_emoji_id=ICONS["globe"]),
        ],
    ])


async def _start_caption(mention: str, *, group: bool = False) -> str:
    from KHUSHI.utils.owner_brand import apply_powered_by

    if not group:
        return apply_powered_by(START_TEXT.format(mention=mention))

    uptime, cpu, ram, disk = await bot_sys_stats()
    return apply_powered_by(GROUP_START_TEXT.format(
        mention=mention,
        uptime=uptime,
        disk=disk,
        cpu=cpu,
        ram=ram,
    ))


async def _get_lang(user_id):
    try:
        return await get_lang(user_id)
    except Exception:
        return "en"


async def _raw_edit(client, chat_id, msg_id, caption, markup, media_url: str = None) -> bool:
    """Edit a message caption via raw MTProto (supports custom emoji and optional invert_media preview)."""
    caption = apply_powered_by(caption)
    try:
        peer = await client.resolve_peer(chat_id)
        parser = Parser(client)
        payload = f'<a href="{media_url}">\u200c</a>{caption}' if media_url else caption
        parsed = await parser.parse(payload, mode=enums.ParseMode.HTML)
        text = parsed.get("message", "")
        entities = parsed.get("entities") or []
        raw_markup = await markup.write(client) if markup else None
        await client.invoke(
            raw_func.messages.EditMessage(
                peer=peer,
                id=msg_id,
                message=text,
                entities=entities,
                reply_markup=raw_markup,
                no_webpage=not bool(media_url),
                invert_media=bool(media_url),
            )
        )
        return True
    except Exception as e:
        err_str = str(e)
        if "MESSAGE_NOT_MODIFIED" not in err_str and "MESSAGE_ID_INVALID" not in err_str:
            _LOGGER.warning("[RAW_EDIT] failed: %s", e)
        return False


async def _try_send_photo(client, chat_id, photo_url, caption, markup) -> bool:
    """Try to send a photo via raw API, then fallback to send_photo / plain message.

    Logs every layer's failure so we can diagnose why a message never appeared.
    """
    # Layer 1: raw MTProto SendMedia — supports custom emoji entities
    try:
        peer = await client.resolve_peer(chat_id)
        parser = Parser(client)
        parsed = await parser.parse(caption, mode=enums.ParseMode.HTML)
        text = parsed.get("message", "")
        entities = parsed.get("entities") or []
        raw_markup = await markup.write(client) if markup else None
        media = raw_types.InputMediaPhotoExternal(url=photo_url)
        await client.invoke(
            raw_func.messages.SendMedia(
                peer=peer,
                media=media,
                message=text,
                random_id=random.randint(-(2**63), 2**63 - 1),
                reply_markup=raw_markup,
                entities=entities,
            )
        )
        return True
    except Exception as e:
        _LOGGER.warning("[SEND_PHOTO] Layer 1 (raw SendMedia) failed for chat=%s: %s", chat_id, e)
    # Layer 2: high-level send_photo
    try:
        await client.send_photo(
            chat_id=chat_id,
            photo=photo_url,
            caption=caption,
            reply_markup=markup,
            parse_mode=enums.ParseMode.HTML,
        )
        return True
    except Exception as e:
        _LOGGER.warning("[SEND_PHOTO] Layer 2 (send_photo) failed for chat=%s: %s", chat_id, e)
    # Layer 3: plain text message (no photo)
    try:
        await client.send_message(
            chat_id=chat_id,
            text=caption,
            reply_markup=markup,
            parse_mode=enums.ParseMode.HTML,
            disable_web_page_preview=True,
        )
        return True
    except Exception as e:
        _LOGGER.error("[SEND_PHOTO] Layer 3 (send_message) also failed for chat=%s: %s", chat_id, e)
    return False


# ── /start ────────────────────────────────────────────────────────────────────

@app.on_message(filters.command(["start"]) & filters.private & ~BANNED_USERS)
async def khushi_start_private(client, message: Message):
    await react_to_command(message, emoji="🍓")
    param = message.command[1] if len(message.command) > 1 else None

    # ── /start dl_<videoid> — launch song quality downloader in DM ─────────
    if param and param.startswith("dl_"):
        vidid = param[3:].strip()
        if vidid:
            from KHUSHI.plugins.song import song_cmd
            message.command = ["song", f"https://youtu.be/{vidid}"]
            return await song_cmd(client, message)

    # ── /start info_<videoid> — show song details in DM ──────────────────────
    if param and param.startswith("info_"):
        vidid = param[5:]
        try:
            from KHUSHI import YouTube
            title, duration_min, duration_sec, thumbnail, _ = await YouTube.details(
                vidid, videoid=True
            )
        except Exception:
            title, duration_min, thumbnail = None, None, None

        if title:
            info_caption = (
                f"<blockquote>{_BRAND}</blockquote>\n"
                f"<blockquote>"
                f'┌── ˹ <emoji id="5463107823946717464">🎵</emoji> <b><u>ᴛʀᴀᴄᴋ · ɪɴꜰᴏ</u></b> ˼ ──●\n'
                f'┆<emoji id="4956222745814762495">❤️‍🔥</emoji> <b>{html.escape(str(title))}</b>\n'
                f"┆\n"
                f'┆<emoji id="5454415424319931791">⏳</emoji> <b>ᴅᴜʀᴀᴛɪᴏɴ :</b>  <code>{duration_min}</code>\n'
                f'┆<emoji id="6095843123252957701">⚡️</emoji> <b>ʏᴏᴜᴛᴜʙᴇ ɪᴅ :</b>  <code>{vidid}</code>\n'
                f"└───────────────●"
                f"</blockquote>"
            )
            info_markup = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "ᴅᴏᴡɴʟᴏᴀᴅ",
                        url=f"https://t.me/{app.username}?start=dl_{vidid}",
                        style="primary",
                        icon_custom_emoji_id=ICONS["music"],
                    ),
                    InlineKeyboardButton(
                        "ʏᴏᴜᴛᴜʙᴇ",
                        url=f"https://youtu.be/{vidid}",
                        style="danger",
                        icon_custom_emoji_id=ICONS["video"],
                    ),
                ],
                [
                    InlineKeyboardButton(
                        "ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴩ",
                        url=f"https://t.me/{app.username}?startgroup=true",
                        style="primary",
                        icon_custom_emoji_id=ICONS["zap"],
                    ),
                    InlineKeyboardButton(
                        "ᴄʟᴏꜱᴇ",
                        callback_data="close",
                        style="danger",
                        icon_custom_emoji_id=ICONS["close"],
                    ),
                ],
            ])
            sent = await _try_send_photo(client, message.chat.id, thumbnail or random.choice(START_IMGS), info_caption, info_markup)
            if not sent:
                await message.reply_text(info_caption, reply_markup=info_markup, disable_web_page_preview=True)
        else:
            await message.reply_text(
                f"<blockquote>{_CROSS} ꜱᴏɴɢ ɪɴꜰᴏ ɴᴏᴛ ꜰᴏᴜɴᴅ.</blockquote>",
                disable_web_page_preview=True,
            )
        return

    # ── /start help — open help menu in DM ───────────────────────────────────
    if param == "help" or param == "start":
        lang = await _get_lang(message.from_user.id)
        _ = get_string(lang)
        keyboard = first_page(_)
        caption = _["help_1"].format(SUPPORT_CHAT)
        sent = await _try_send_help_media(client, message.chat.id, caption, keyboard)
        if not sent:
            await message.reply_text(
                caption,
                reply_markup=keyboard,
                disable_web_page_preview=True,
            )
        return

    # ── Normal /start ─────────────────────────────────────────────────────────
    await stream_draft_words(
        message.chat.id,
        [
            "Started...",
            "Hey, Welcome!",
            "Listen to free music in Telegram VCs & download songs right here!",
        ],
        word_delay=0.14,
        line_pause=0.45,
        hold_end=0.7,
        fallback_client=client,
    )
    caption = await _start_caption(message.from_user.mention)
    markup = _start_kb()
    vid_url = next_start_video() or START_VID_URL
    sent = await _try_send_start_media(
        client, message.chat.id, caption, markup, vid_url=vid_url, effect_id=EFFECT_HEART
    )
    if not sent:
        await message.reply_text(caption, reply_markup=markup, disable_web_page_preview=True)
    try:
        await send_bot_api_message(
            message.chat.id,
            (
                f"<blockquote>{_MUSIC} <b>ꜱᴇɴᴅ ᴛʜᴇ ꜱᴏɴɢ ɴᴀᴍᴇ ᴅɪʀᴇᴄᴛʟʏ ɪɴ ᴛʜɪꜱ ᴄʜᴀᴛ</b>, "
                "ɪ'ʟʟ ᴅᴏᴡɴʟᴏᴀᴅ ɪᴛ ꜰᴏʀ ʏᴏᴜ, ᴏʀ ᴜꜱᴇ <code>/play [ꜱᴏɴɢ ɴᴀᴍᴇ]</code> ɪɴ ᴀ ɢʀᴏᴜᴘ.</blockquote>"
            ),
        )
    except Exception:
        pass


@app.on_message(filters.command(["start"], prefixes=["/", "!", ".", ","]) & filters.group & ~BANNED_USERS)
async def khushi_start_group(client, message: Message):
    await react_to_command(message, emoji="🍓")
    mention = message.from_user.mention if message.from_user else "ʏᴏᴜ"
    caption = await _start_caption(mention, group=True)
    markup = _group_start_kb()
    sent = await _try_send_start_media(client, message.chat.id, caption, markup)
    if not sent:
        await message.reply_text(caption, reply_markup=markup, disable_web_page_preview=True)


# ── Helper: send join/leave log to LOGGER_ID ─────────────────────────────────

async def _send_join_log(chat, adder):
    """Send an advanced styled group-join log to the logger channel."""
    if not LOGGER_ID:
        return
    try:
        total = len(await get_served_chats())
        uname = f"@{chat.username}" if getattr(chat, "username", None) else "ɴᴏɴᴇ"
        adder_text = adder.mention if adder else "ᴜɴᴋɴᴏᴡɴ"
        adder_id   = adder.id if adder else "—"
        adder_uname = (
            f"@{adder.username}" if adder and getattr(adder, "username", None) else "ɴᴏɴᴇ"
        )

        # Try to fetch member count
        member_count = "—"
        try:
            member_count = (await app.get_chat(chat.id)).members_count or "—"
        except Exception:
            pass

        # Try to get invite link
        invite_link = "—"
        try:
            invite_link = (await app.get_chat(chat.id)).invite_link or "—"
        except Exception:
            pass

        log_text = (
            "<blockquote>"
            f"{_SPARKLE} "
            "<b>ɴᴇᴡ ɢʀᴏᴜᴩ ᴊᴏɪɴᴇᴅ</b>\n\n"
            f"{_DOT} "
            f"<b>ɢʀᴏᴜᴩ :</b> {chat.title}\n"
            f"{_DOT} "
            f"<b>ɪᴅ :</b> <code>{chat.id}</code>\n"
            f"{_DOT} "
            f"<b>ᴜsᴇʀɴᴀᴍᴇ :</b> {uname}\n"
            f"{_DOT} "
            f"<b>ᴍᴇᴍʙᴇʀs :</b> <code>{member_count}</code>\n"
            f"{_DOT} "
            f"<b>ɪɴᴠɪᴛᴇ :</b> {invite_link}\n\n"
            f"{_ZAP} "
            f"<b>ᴀᴅᴅᴇᴅ ʙʏ :</b> {adder_text}\n"
            f"{_ZAP} "
            f"<b>ᴜsᴇʀ ɪᴅ :</b> <code>{adder_id}</code>\n"
            f"{_ZAP} "
            f"<b>ᴜsᴇʀɴᴀᴍᴇ :</b> {adder_uname}\n\n"
            f"{_GIFT} "
            f"<b>ᴛᴏᴛᴀʟ ɢʀᴏᴜᴩs :</b> <code>{total}</code>"
            "</blockquote>"
        )
        await app.send_message(
            LOGGER_ID, log_text,
            parse_mode=enums.ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except Exception as _e:
        _LOGGER.warning(f"[JoinLog] Failed to send join log: {_e}")


async def _send_leave_log(chat_id: int, chat_title: str, chat_username: str, remover):
    """Send an advanced styled group-leave log to the logger channel."""
    if not LOGGER_ID:
        return
    try:
        total = len(await get_served_chats())
        uname = f"@{chat_username}" if chat_username else "ɴᴏɴᴇ"
        remover_text = remover.mention if remover else "ᴜɴᴋɴᴏᴡɴ"
        remover_id   = remover.id if remover else "—"
        remover_uname = (
            f"@{remover.username}" if remover and getattr(remover, "username", None) else "ɴᴏɴᴇ"
        )
        log_text = (
            "<blockquote>"
            f"{_FIRE} "
            "<b>ʟᴇꜰᴛ / ʀᴇᴍᴏᴠᴇᴅ ꜰʀᴏᴍ ɢʀᴏᴜᴩ</b>\n\n"
            f"{_DOT} "
            f"<b>ɢʀᴏᴜᴩ :</b> {chat_title}\n"
            f"{_DOT} "
            f"<b>ɪᴅ :</b> <code>{chat_id}</code>\n"
            f"{_DOT} "
            f"<b>ᴜsᴇʀɴᴀᴍᴇ :</b> {uname}\n\n"
            f"{_ZAP} "
            f"<b>ʀᴇᴍᴏᴠᴇᴅ ʙʏ :</b> {remover_text}\n"
            f"{_ZAP} "
            f"<b>ᴜsᴇʀ ɪᴅ :</b> <code>{remover_id}</code>\n"
            f"{_ZAP} "
            f"<b>ᴜsᴇʀɴᴀᴍᴇ :</b> {remover_uname}\n\n"
            f"{_GIFT} "
            f"<b>ʀᴇᴍᴀɪɴɪɴɢ ɢʀᴏᴜᴩs :</b> <code>{total}</code>"
            "</blockquote>"
        )
        await app.send_message(
            LOGGER_ID, log_text,
            parse_mode=enums.ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except Exception as _e:
        _LOGGER.warning(f"[LeaveLog] Failed to send leave log: {_e}")


# ── Bot added to group — welcome + log ───────────────────────────────────────

@app.on_message(filters.new_chat_members)
async def bot_added_to_group(client, message: Message):
    """Send a rich welcome card when this bot itself is added to a group."""
    if not message.new_chat_members:
        return
    bot_id = (await client.get_me()).id
    is_bot_added = any(m.id == bot_id for m in message.new_chat_members)
    if not is_bot_added:
        return

    grp = html.escape(message.chat.title or "ᴀᴀᴘᴋᴀ ɢʀᴏᴜᴩ")
    adder = message.from_user

    # ── Register this chat in DB ──────────────────────────────────────────────
    try:
        await add_served_chat(message.chat.id)
    except Exception:
        pass

    # ── Advanced log to LOGGER_ID ─────────────────────────────────────────────
    await _send_join_log(message.chat, adder)

    # ── Welcome message in the group ──────────────────────────────────────────
    adder_mention = adder.mention if adder else "ᴀᴅᴍɪɴ"
    caption = (
        "<blockquote>"
        f"┌── ˹ {_FIRE} <b><u>ʙɪʟʟɪ ᴍᴜꜱɪᴄ</u></b> ˼ ──●\n"
        f"┆ʜᴇʟʟᴏ <b>{grp}</b>! ᴛʜᴀɴᴋs {adder_mention}\n"
        f"┆\n"
        f"┆{_MUSIC} ʜɪɴᴅɪ · ᴩᴜɴᴊᴀʙɪ · ɪɴᴛᴇʀɴᴀᴛɪᴏɴᴀʟ\n"
        f"┆{_ZAP} ʏᴏᴜᴛᴜʙᴇ · sᴘᴏᴛɪꜰʏ · sᴏᴜɴᴅᴄʟᴏᴜᴅ\n"
        f"┆{_SPARKLE} <code>/play [sᴏɴɢ]</code> ᴛᴏ sᴛᴀʀᴛ ᴘʟᴀʏɪɴɢ\n"
        f"┆{_DOT} ᴘʀᴏᴍᴏᴛᴇ ᴍᴇ ᴀs ᴀᴅᴍɪɴ ꜰᴏʀ ᴠᴄ ᴄᴏɴᴛʀᴏʟs\n"
        "└───────────────●"
        "</blockquote>"
    )
    markup = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴩ", url=f"https://t.me/{app.username}?startgroup=true", style="primary", icon_custom_emoji_id=ICONS["zap"]),
        ],
        [
            InlineKeyboardButton("ʜᴇʟᴘ", url=f"https://t.me/{app.username}?start=start", style="default", icon_custom_emoji_id=ICONS["sparkle"]),
            InlineKeyboardButton("sᴜᴩᴘᴏʀᴛ", url=SUPPORT_CHAT, style="default", icon_custom_emoji_id=ICONS["user"]),
            InlineKeyboardButton("ᴄʜᴀɴɴᴇʟ", url=SUPPORT_CHANNEL, style="default", icon_custom_emoji_id=ICONS["globe"]),
        ],
    ])
    sent = await _try_send_start_media(client, message.chat.id, caption, markup)
    if not sent:
        await message.reply_text(caption, reply_markup=markup, disable_web_page_preview=True)


# ── Bot removed from group — leave log ───────────────────────────────────────

@app.on_chat_member_updated(filters.group)
async def bot_member_updated(client, update: ChatMemberUpdated):
    """Detect when the bot is removed/banned from a group and log it."""
    try:
        me = await client.get_me()
        bot_id = me.id

        new = update.new_chat_member
        old = update.old_chat_member

        # Only care about the bot itself
        if not new or new.user.id != bot_id:
            return

        new_status = new.status
        old_status = old.status if old else None

        # Bot was removed / banned / left
        left_statuses = {ChatMemberStatus.BANNED, ChatMemberStatus.LEFT, ChatMemberStatus.RESTRICTED}
        was_active = old_status in {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.MEMBER, ChatMemberStatus.OWNER}
        is_gone    = new_status in left_statuses

        if was_active and is_gone:
            chat = update.chat
            chat_id    = chat.id
            chat_title = getattr(chat, "title", str(chat_id))
            chat_uname = getattr(chat, "username", None)
            remover    = update.from_user

            # Remove from served chats DB
            try:
                await remove_served_chat(chat_id)
            except Exception:
                pass

            await _send_leave_log(chat_id, chat_title, chat_uname, remover)

    except Exception as _e:
        _LOGGER.debug(f"[MemberUpdate] Error: {_e}")


# ── /help ─────────────────────────────────────────────────────────────────────

@app.on_message(filters.command(["help"]) & filters.private & ~BANNED_USERS)
async def khushi_help_pm(client, message: Message):
    await react_to_command(message, emoji="🍓")
    lang = await _get_lang(message.from_user.id)
    _ = get_string(lang)
    keyboard = first_page(_)
    caption = apply_powered_by(_["help_1"].format(SUPPORT_CHAT))
    try:
        await message.delete()
    except Exception:
        pass
    await _try_send_help_media(client, message.chat.id, caption, keyboard)


@app.on_message(filters.command(["help"]) & filters.group & ~BANNED_USERS)
async def khushi_help_group(client, message: Message):
    await react_to_command(message, emoji="🍓")
    lang = await _get_lang(message.from_user.id)
    _ = get_string(lang)
    markup = InlineKeyboardMarkup(private_help_panel(_))
    await message.reply_text(
        _["help_2"],
        reply_markup=markup,
        disable_web_page_preview=True,
    )


# ── Help button callback — open category list ─────────────────────────────────

@app.on_callback_query(filters.regex("^(khushi_help|annie_help|open_help)$") & ~BANNED_USERS)
async def khushi_help_cb(client, query):
    await query.answer()
    lang = await _get_lang(query.from_user.id)
    _ = get_string(lang)
    keyboard = first_page(_)
    caption = apply_powered_by(_["help_1"].format(SUPPORT_CHAT))

    msg = query.message
    _preview = None if (msg.photo or msg.video) else HELP_VID_URL
    edited = await _raw_edit(client, msg.chat.id, msg.id, caption, keyboard, media_url=_preview)

    if not edited:
        try:
            await msg.edit_caption(
                caption, reply_markup=keyboard, parse_mode=enums.ParseMode.HTML
            )
            edited = True
        except Exception as e:
            _LOGGER.warning("[HELP_CB] edit_caption failed: %s", e)

    if not edited and not msg.photo and not msg.video:
        try:
            await msg.edit_text(
                f'<a href="{HELP_VID_URL}">\u200c</a>{caption}',
                reply_markup=keyboard,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=False,
            )
            edited = True
        except Exception as e:
            _LOGGER.warning("[HELP_CB] edit_text failed: %s", e)

    if not edited:
        _LOGGER.warning("[HELP_CB] All edits failed — deleting and sending fresh")
        try:
            await msg.delete()
        except Exception:
            pass
        await _try_send_help_media(client, msg.chat.id, caption, keyboard)


# ── Category button callbacks — show specific help section ────────────────────

@app.on_callback_query(filters.regex(r"^help_callback hb(\d+)_p(\d+)$") & ~BANNED_USERS)
async def help_section_cb(client, query):
    match = re.match(r"help_callback hb(\d+)_p(\d+)", query.data)
    if not match:
        return await query.answer("Invalid callback.", show_alert=True)

    number = int(match.group(1))
    current_page = int(match.group(2))
    await query.answer()

    lang = await _get_lang(query.from_user.id)
    _ = get_string(lang)

    help_text = apply_powered_by(getattr(helpers, f"HELP_{number}", None) or "")
    if not help_text:
        return await query.answer("ɪɴᴠᴀʟɪᴅ ʜᴇʟᴘ ᴛᴏᴘɪᴄ.", show_alert=True)

    back_kb = help_back_markup(_, number)

    msg = query.message
    _preview = None if (msg.photo or msg.video) else HELP_VID_URL
    edited = await _raw_edit(client, msg.chat.id, msg.id, help_text, back_kb, media_url=_preview)

    if not edited:
        try:
            await msg.edit_caption(
                help_text, reply_markup=back_kb, parse_mode=enums.ParseMode.HTML
            )
            edited = True
        except Exception as e:
            _LOGGER.warning("[HELP_SEC] edit_caption hb%d failed: %s", number, e)

    if not edited and not msg.photo and not msg.video:
        try:
            await msg.edit_text(
                f'<a href="{HELP_VID_URL}">\u200c</a>{help_text}',
                reply_markup=back_kb,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=False,
            )
            edited = True
        except Exception as e2:
            _LOGGER.warning("[HELP_SEC] edit_text hb%d failed: %s", number, e2)

    if not edited:
        _LOGGER.warning("[HELP_SEC] hb%d — all edits failed, deleting and sending fresh", number)
        try:
            await msg.delete()
        except Exception:
            pass
        await _try_send_help_media(client, msg.chat.id, help_text, back_kb)


# ── Next / Prev section navigation (loop) ────────────────────────────────────

@app.on_callback_query(filters.regex(r"^help_nav_(\d+)$") & ~BANNED_USERS)
async def help_nav_cb(client, query):
    match = re.match(r"help_nav_(\d+)", query.data)
    if not match:
        return await query.answer()

    section = int(match.group(1))
    await query.answer()

    lang = await _get_lang(query.from_user.id)
    _ = get_string(lang)

    help_text = apply_powered_by(getattr(helpers, f"HELP_{section}", None) or "")
    if not help_text:
        return await query.answer("ɪɴᴠᴀʟɪᴅ sᴇᴄᴛɪᴏɴ.", show_alert=True)

    nav_kb = help_back_markup(_, section)
    nav_msg = query.message
    _preview = None if (nav_msg.photo or nav_msg.video) else HELP_VID_URL
    edited = await _raw_edit(client, nav_msg.chat.id, nav_msg.id, help_text, nav_kb, media_url=_preview)

    if not edited:
        try:
            await nav_msg.edit_caption(
                help_text, reply_markup=nav_kb, parse_mode=enums.ParseMode.HTML
            )
            edited = True
        except Exception as e:
            _LOGGER.warning("[HELP_NAV] edit_caption section=%d failed: %s", section, e)

    if not edited and not nav_msg.photo and not nav_msg.video:
        try:
            await nav_msg.edit_text(
                f'<a href="{HELP_VID_URL}">\u200c</a>{help_text}',
                reply_markup=nav_kb,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=False,
            )
            edited = True
        except Exception as e:
            _LOGGER.warning("[HELP_NAV] edit_text section=%d failed: %s", section, e)

    if not edited:
        _LOGGER.warning("[HELP_NAV] section=%d — all in-place edits failed, deleting and sending fresh", section)
        try:
            await nav_msg.delete()
        except Exception:
            pass
        await _try_send_help_media(client, nav_msg.chat.id, help_text, nav_kb)


# ── Back to category list (page 1 or 2) ──────────────────────────────────────

@app.on_callback_query(filters.regex(r"^(help_back|help_page)_(\d+)$") & ~BANNED_USERS)
async def help_back_cb(client, query):
    await query.answer()
    match = re.match(r"^(?:help_back|help_page)_(\d+)$", query.data)
    page = int(match.group(1)) if match else 1
    lang = await _get_lang(query.from_user.id)
    _ = get_string(lang)
    keyboard = second_page(_) if page == 2 else first_page(_)
    caption = apply_powered_by(_["help_1"].format(SUPPORT_CHAT))

    bk_msg = query.message
    _preview = None if (bk_msg.photo or bk_msg.video) else HELP_VID_URL
    edited = await _raw_edit(client, bk_msg.chat.id, bk_msg.id, caption, keyboard, media_url=_preview)

    if not edited:
        try:
            await bk_msg.edit_caption(
                caption, reply_markup=keyboard, parse_mode=enums.ParseMode.HTML
            )
            edited = True
        except Exception:
            pass

    if not edited and not bk_msg.photo and not bk_msg.video:
        try:
            await bk_msg.edit_text(
                f'<a href="{HELP_VID_URL}">\u200c</a>{caption}',
                reply_markup=keyboard,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=False,
            )
            edited = True
        except Exception:
            pass

    if not edited:
        try:
            await bk_msg.delete()
        except Exception:
            pass
        await _try_send_help_media(client, bk_msg.chat.id, caption, keyboard)


# ── Back to main start panel ──────────────────────────────────────────────────

@app.on_callback_query(filters.regex("^back_to_main$") & ~BANNED_USERS)
async def back_to_main_cb(client, query):
    await query.answer()
    is_group = query.message.chat.type in ("group", "supergroup")
    caption = await _start_caption(query.from_user.mention, group=is_group)
    markup = _start_kb()
    msg = query.message
    edited = False
    if not msg.photo and not msg.video:
        edited = await _raw_edit(
            client, msg.chat.id, msg.id, caption, markup, media_url=next_start_video() or None
        )
    if not edited:
        try:
            await msg.delete()
        except Exception:
            pass
        sent = await _try_send_start_media(client, msg.chat.id, caption, markup)
        if not sent:
            try:
                await client.send_message(
                    msg.chat.id,
                    caption,
                    reply_markup=markup,
                    parse_mode=enums.ParseMode.HTML,
                    disable_web_page_preview=True,
                )
            except Exception:
                pass


@app.on_message(filters.all & ~filters.bot, group=-1)
async def _track_served_message(_, message: Message):
    if message.chat and message.chat.id < 0:
        track_served_chat(message.chat.id)
    if message.from_user and not message.from_user.is_bot and message.from_user.id > 0:
        track_served_user(message.from_user.id)


@app.on_callback_query(group=-1)
async def _track_served_callback(_, query):
    if query.from_user and not query.from_user.is_bot and query.from_user.id > 0:
        track_served_user(query.from_user.id)
    if query.message and query.message.chat and query.message.chat.id < 0:
        track_served_chat(query.message.chat.id)


@app.on_inline_query(group=-1)
async def _track_served_inline(_, inline_query):
    if inline_query.from_user and not inline_query.from_user.is_bot and inline_query.from_user.id > 0:
        track_served_user(inline_query.from_user.id)


# ── Start back button ─────────────────────────────────────────────────────────

@app.on_callback_query(filters.regex("^(khushi_back|annie_back)$") & ~BANNED_USERS)
async def khushi_back_cb(client, query):
    await query.answer()
    is_group = query.message.chat.type in ("group", "supergroup")
    caption = await _start_caption(query.from_user.mention, group=is_group)
    markup = _start_kb()
    msg = query.message
    edited = False
    if not msg.photo and not msg.video:
        edited = await _raw_edit(
            client, msg.chat.id, msg.id, caption, markup, media_url=next_start_video() or None
        )
    if not edited:
        try:
            await msg.delete()
        except Exception:
            pass
        sent = await _try_send_start_media(client, msg.chat.id, caption, markup)
        if not sent:
            try:
                await client.send_message(
                    msg.chat.id,
                    caption,
                    reply_markup=markup,
                    parse_mode=enums.ParseMode.HTML,
                    disable_web_page_preview=True,
                )
            except Exception:
                pass


@app.on_message(filters.all & ~filters.bot, group=-1)
async def _track_served_message(_, message: Message):
    if message.chat and message.chat.id < 0:
        track_served_chat(message.chat.id)
    if message.from_user and not message.from_user.is_bot and message.from_user.id > 0:
        track_served_user(message.from_user.id)


@app.on_callback_query(group=-1)
async def _track_served_callback(_, query):
    if query.from_user and not query.from_user.is_bot and query.from_user.id > 0:
        track_served_user(query.from_user.id)
    if query.message and query.message.chat and query.message.chat.id < 0:
        track_served_chat(query.message.chat.id)


@app.on_inline_query(group=-1)
async def _track_served_inline(_, inline_query):
    if inline_query.from_user and not inline_query.from_user.is_bot and inline_query.from_user.id > 0:
        track_served_user(inline_query.from_user.id)

