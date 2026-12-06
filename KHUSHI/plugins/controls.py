"""KHUSHI — Music Controls: pause, resume, skip, stop, loop, seek, shuffle, volume, 247, speed."""

import asyncio
import html
import random
import re

from pyrogram import filters
from pyrogram.errors import MessageNotModified
from pyrogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from KHUSHI.utils.inline import ICONS, InlineKeyboardButton

from KHUSHI import app
from KHUSHI.core.call import JARVIS, _notify_now_playing
from KHUSHI.misc import db
from KHUSHI.utils import seconds_to_min
from KHUSHI.utils.database import (
    autoplay_off,
    autoplay_on,
    disable_247,
    enable_247,
    get_lang,
    get_loop,
    get_volume,
    is_24_7,
    is_active_chat,
    is_autoplay,
    is_music_playing,
    music_off,
    music_on,
    set_loop,
    set_volume,
)
from KHUSHI.utils.decorators import KhushiAdminCheck as AdminRightsCheck
from KHUSHI.utils.decorators_annie.admins import ActualAdminCB
from KHUSHI.utils.stream.autoclear import auto_clean
from strings import get_string, helpers
from config import BANNED_USERS, next_play_video


_EM = {
    "fire":   '<emoji id="4956222745814762495">❤️‍🔥</emoji>',
    "dot":    '<emoji id="4958719848390591540">🦋</emoji>',
    "zap":    '<emoji id="6095843123252957701">⚡️</emoji>',
    "star":   '<emoji id="6021792097454002931">🪄</emoji>',
    "warn":   '<emoji id="5420323339723881652">⚠️</emoji>',
    "cross":  '<emoji id="5040042498634810056">❌</emoji>',
    "shuffle": '<emoji id="5129905231785624480">🔀</emoji>',
    "queue":  '<emoji id="5938473438468378529">🎶</emoji>',
    "pause":  '<emoji id="5039937555403899813">⏸</emoji>',
    "play":   '<emoji id="5463107823946717464">🎵</emoji>',
    "stop":   '<emoji id="5040042498634810056">⏹</emoji>',
}

def _safe_requester_html(raw_val) -> str:
    s = str(raw_val or "User")
    m = re.fullmatch(r'\s*<a\s+href=[\'"]?(tg://user\?id=\d+)[\'"]?\s*>(.*?)</a>\s*', s, flags=re.IGNORECASE | re.DOTALL)
    if m:
        return f'<a href="{m.group(1)}">{html.escape(m.group(2))}</a>'
    return html.escape(s)


def _close():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("ᴄʟᴏꜱᴇ", callback_data="close", style="danger", icon_custom_emoji_id=ICONS["close"])
    ]])

def _reply(text):
    return f"<blockquote>{helpers.BILLI_BRAND}</blockquote>\n<blockquote>{text}</blockquote>"


async def _send_clean_status(
    message: Message,
    text: str,
    *,
    reply_markup=None,
    auto_delete_sec: int = 18,
    delete_command: bool = True,
):
    """Delete the invoking user command and replace any prior status notice in this group."""
    from KHUSHI.utils.stream.message_replacer import replace_message

    if delete_command:
        try:
            await message.delete()
        except Exception:
            pass
    chat_id = message.chat.id
    return await replace_message(
        chat_id,
        "status",
        lambda: app.send_message(
            chat_id,
            text=text,
            reply_markup=reply_markup,
            disable_web_page_preview=True,
        ),
        text,
        auto_delete_sec=auto_delete_sec,
        reply_markup=reply_markup,
        disable_web_page_preview=True,
    )


# ── PAUSE ─────────────────────────────────────────────────────────────────────
@app.on_message(
    filters.command(["pause", "cpause"], prefixes=["/", ".", "!", ","]) & filters.group & ~BANNED_USERS
)
@AdminRightsCheck
async def kpause(_, message: Message, lang, chat_id):
    if not await is_music_playing(chat_id):
        return await _send_clean_status(message, _reply(f"{_EM['play']} ɴᴏᴛʜɪɴɢ ɪꜱ ᴘʟᴀʏɪɴɢ ʀɪɢʜᴛ ɴᴏᴡ."))
    await music_off(chat_id)
    await JARVIS.pause_stream(chat_id)
    await _send_clean_status(
        message,
        _reply(f"{_EM['zap']} <b>ᴘᴀᴜꜱᴇᴅ</b>\n{_EM['dot']} ʙʏ : {message.from_user.mention}"),
        reply_markup=_close(),
    )


# ── RESUME ────────────────────────────────────────────────────────────────────
@app.on_message(
    filters.command(["resume", "cresume"], prefixes=["/", ".", "!", ","]) & filters.group & ~BANNED_USERS
)
@AdminRightsCheck
async def kresume(_, message: Message, lang, chat_id):
    if await is_music_playing(chat_id):
        return await _send_clean_status(message, _reply(f"{_EM['play']} ᴀʟʀᴇᴀᴅʏ ᴘʟᴀʏɪɴɢ."))
    await music_on(chat_id)
    await JARVIS.resume_stream(chat_id)
    await _send_clean_status(
        message,
        _reply(f"{_EM['fire']} <b>ʀᴇꜱᴜᴍᴇᴅ</b>\n{_EM['dot']} ʙʏ : {message.from_user.mention}"),
        reply_markup=_close(),
    )


# ── RELOAD (Refresh Admin Cache) ──────────────────────────────────────────────
@app.on_message(
    filters.command(["reload", "refresh"], prefixes=["/", "!", "."]) & filters.group & ~BANNED_USERS
)
async def kreload(client, message: Message):
    """Refresh the admin list cache for this group."""
    from KHUSHI.utils.database import get_lang
    from strings import get_string
    try:
        language = await get_lang(message.chat.id)
        _ = get_string(language)
    except Exception:
        _ = get_string("en")

    if message.sender_chat:
        return await message.reply_text(_reply(f"{_EM['cross']} ᴀɴᴏɴʏᴍᴏᴜs ᴀᴅᴍɪɴs ᴄᴀɴɴᴏᴛ ᴜꜱᴇ ᴛʜɪs."))

    from KHUSHI.misc import SUDOERS
    from config import adminlist

    chat_id = message.chat.id

    try:
        from pyrogram.enums import ChatMembersFilter
        admin_ids = []
        async for m in client.get_chat_members(chat_id, filter=ChatMembersFilter.ADMINISTRATORS):
            if not m.user.is_bot:
                admin_ids.append(m.user.id)
        adminlist[chat_id] = admin_ids
        count = len(adminlist[chat_id])
        await message.reply_text(
            _reply(
                f"{_EM['zap']} <b>ᴀᴅᴍɪɴ ʟɪsᴛ ʀᴇꜰʀᴇsʜᴇᴅ</b>\n"
                f"{_EM['dot']} <b>{count}</b> ᴀᴅᴍɪɴs ᴄᴀᴄʜᴇᴅ ꜱᴜᴄᴄᴇꜱꜱꜰᴜʟʟʏ.\n"
                f"{_EM['dot']} ʙʏ : {message.from_user.mention}"
            ),
            reply_markup=_close(),
        )
    except Exception as e:
        await message.reply_text(
            _reply(f"{_EM['cross']} ʀᴇʟᴏᴀᴅ ꜰᴀɪʟᴇᴅ: <code>{type(e).__name__}</code>"),
            reply_markup=_close(),
        )


# ── STOP ──────────────────────────────────────────────────────────────────────
@app.on_message(
    filters.command(["stop", "end", "cstop", "cend"], prefixes=["/", "!", ".", ","]) & filters.group & ~BANNED_USERS
)
@AdminRightsCheck
async def kstop(_, message: Message, lang, chat_id):
    await JARVIS.stop_stream(chat_id)
    await set_loop(chat_id, 0)
    await _send_clean_status(
        message,
        _reply(f"{_EM['zap']} <b>ꜱᴛᴏᴘᴘᴇᴅ & ǫᴜᴇᴜᴇ ᴄʟᴇᴀʀᴇᴅ</b>\n{_EM['dot']} ʙʏ : {message.from_user.mention}"),
        reply_markup=_close(),
    )


async def _perform_skip(
    chat_id: int,
    *,
    count: int = 1,
    actor_mention: str,
    lang: str,
    reply_target: Message | None = None,
    cb_query: CallbackQuery | None = None,
) -> None:
    """Unified, race-free skip handler for /skip commands and Skip inline buttons."""
    from KHUSHI.core.call import _cancel_progress_timer, _cleanup_chat_ui, record_recent_play
    from KHUSHI.utils.inline import stream_markup, stream_markup_timer
    from KHUSHI.utils.thumbnails import get_thumb

    if reply_target:
        try:
            await reply_target.delete()
        except Exception:
            pass

    _cancel_progress_timer(chat_id)
    raw_q = list(db.get(chat_id) or [])
    ap_seeds = [x for x in raw_q if isinstance(x, dict) and x.get("_ap_seed")]
    check = [x for x in raw_q if not (isinstance(x, dict) and x.get("_ap_seed"))]
    db[chat_id] = check
    if not check:
        if ap_seeds or chat_id in JARVIS.active_calls:
            seed_last = ap_seeds[-1] if ap_seeds else None
            if cb_query:
                await cb_query.answer("⏭ ᴄʟᴇᴀʀɪɴɢ ᴀɴᴅ ʟᴇᴀᴠɪɴɢ ᴠᴄ…", show_alert=False)
            await _cleanup_chat_ui(chat_id, include_now_playing=True)
            await JARVIS.stop_stream(chat_id)
            if seed_last:
                from KHUSHI.core.call import _send_end_suggestions
                await _send_end_suggestions(
                    chat_id,
                    seed_last.get("chat_id", chat_id),
                    seed_last.get("title", ""),
                    seed_last.get("vidid", ""),
                    autoplay_delay_sec=0,
                    previous_message=seed_last.get("mystic"),
                )
            return
        if cb_query:
            return await cb_query.answer("ɴᴏᴛʜɪɴɢ ɪɴ ǫᴜᴇᴜᴇ", show_alert=True)
        return await _send_clean_status(
            reply_target,
            _reply(f"{_EM['warn']} ɴᴏᴛʜɪɴɢ ɪɴ ǫᴜᴇᴜᴇ."),
            delete_command=False,
        )

    await set_loop(chat_id, 0)
    skip_count = max(1, min(count, len(check)))
    old_mystic = check[0].get("mystic") if isinstance(check[0], dict) else None
    popped = None
    for _i in range(skip_count):
        if not check:
            break
        item = check.pop(0)
        popped = item
        if isinstance(item, dict):
            record_recent_play(chat_id, item.get("vidid", ""), item.get("title", ""))
            if item.get("mystic") and not old_mystic:
                old_mystic = item.get("mystic")
        await auto_clean(item)

    if not check:
        if isinstance(popped, dict) and old_mystic:
            popped["mystic"] = old_mystic
        ap_on = await is_autoplay(chat_id)
        if ap_on:
            if cb_query:
                await cb_query.answer("⏭ ꜱᴋɪᴘᴘᴇᴅ · ʟᴏᴀᴅɪɴɢ ɴᴇxᴛ ᴛʀᴀᴄᴋ…", show_alert=False)
            return await JARVIS.stop_or_autoplay(chat_id, popped, from_skip=True)

        if cb_query:
            await cb_query.answer("ǫᴜᴇᴜᴇ ᴇᴍᴘᴛʏ — ʟᴏᴀᴅɪɴɢ ꜱᴜɢɢᴇꜱᴛɪᴏɴꜱ…", show_alert=False)
        await _cleanup_chat_ui(chat_id, old_mystic, include_now_playing=True)
        return await JARVIS.stop_or_autoplay(chat_id, popped, from_skip=True)

    # Try starting next_item cleanly; if a queued track fails to resolve, fall forward up to 3 tracks
    switched = False
    last_err = None
    for _attempt in range(3):
        if not check:
            break
        next_item = check[0]
        is_video = str(next_item.get("streamtype", "audio")).lower() == "video"
        try:
            await JARVIS.skip_stream(chat_id, next_item["file"], video=is_video)
            next_item["played"] = 0
            switched = True
            break
        except Exception as e:
            last_err = e
            broken = check.pop(0)
            await auto_clean(broken)

    if not switched:
        msg_err = f"ᴄᴀɴɴᴏᴛ ꜱᴋɪᴘ: {type(last_err).__name__}" if last_err else "ǫᴜᴇᴜᴇ ᴇᴍᴘᴛʏ"
        if cb_query:
            return await cb_query.answer(msg_err, show_alert=True)
        return await reply_target.reply_text(_reply(f"{_EM['cross']} <code>{html.escape(msg_err)}</code>"))

    if cb_query:
        await cb_query.answer("ꜱᴋɪᴘᴘᴇᴅ", show_alert=False)

    next_item = check[0]
    _ = lang if isinstance(lang, dict) else get_string(lang)
    is_video = str(next_item.get("streamtype", "audio")).lower() == "video"
    title_raw = str(next_item.get("title", "Unknown")).title()
    target_chat_id = (
        reply_target.chat.id
        if reply_target
        else (cb_query.message.chat.id if cb_query and cb_query.message else chat_id)
    )
    try:
        next_title = html.escape(title_raw[:35] + ("..." if len(title_raw) > 35 else ""))
        next_dur = str(next_item.get("dur", "0:00") or "0:00")
        next_vid = next_item.get("vidid", "")
        next_by = _safe_requester_html(next_item.get("by", "User"))
        next_kind = "ᴠɪᴅᴇᴏ" if is_video else "ᴀᴜᴅɪᴏ"
        next_icon = '<emoji id="5375464961822695044">🎬</emoji>' if is_video else '<emoji id="5463107823946717464">🎵</emoji>'
        ap_on = await is_autoplay(chat_id)
        btn = (
            stream_markup_timer(_, chat_id, "0:00", next_dur, autoplay_on=ap_on)
            if ":" in next_dur
            else stream_markup(_, chat_id, autoplay_on=ap_on)
        )
        _title_html = (
            f'<a href="https://t.me/{app.username}?start=info_{next_vid}">{next_title}</a>'
            if next_vid and next_vid not in ("telegram", "soundcloud")
            else next_title
        )
        cap = (
            f"<blockquote>"
            f'┌── ˹ {next_icon} <b><u>ꜱᴋɪᴘᴘᴇᴅ · ɴᴏᴡ ᴘʟᴀʏɪɴɢ</u></b> ˼ ──●\n'
            f'┆<emoji id="4956222745814762495">❤️‍🔥</emoji> <b>{_title_html}</b>\n'
            f"└───────────────●"
            f"</blockquote>\n"
            f"<blockquote>"
            f'<emoji id="6095843123252957701">⚡️</emoji> <b>ᴍᴏᴅᴇ :</b>  <code>{next_kind}</code>\n'
            f'<emoji id="5454415424319931791">⏳</emoji> <b>ᴅᴜʀᴀᴛɪᴏɴ :</b>  <code>{html.escape(next_dur)}</code>\n'
            f'<emoji id="5884366771913233289">👤</emoji> <b>ʀᴇǫᴜᴇsᴛᴇᴅ :</b>  {next_by}\n'
            f'<emoji id="6021792097454002931">🪄</emoji> <b>ꜱᴋɪᴘᴘᴇᴅ ʙʏ :</b>  {actor_mention}'
            f"</blockquote>"
        )
        thumb = None
        if next_vid and next_vid not in ("telegram", "soundcloud"):
            try:
                thumb = await get_thumb(next_vid)
            except Exception:
                thumb = None
        run = await _notify_now_playing(
            target_chat_id,
            cap,
            InlineKeyboardMarkup(btn),
            photo=thumb,
            previous_message=old_mystic,
        )
        if run:
            next_item["mystic"] = run
            next_item["markup"] = "stream"
        if (
            cb_query
            and cb_query.message
            and (not old_mystic or getattr(cb_query.message, "id", None) != getattr(old_mystic, "id", None))
        ):
            try:
                await cb_query.message.delete()
            except Exception:
                pass
    except Exception:
        if reply_target:
            await reply_target.reply_text(
                _reply(
                    f"{_EM['fire']} <b><u>ꜱᴋɪᴘᴘᴇᴅ</u></b>\n"
                    f"{_EM['dot']} <b>ɴᴏᴡ ᴘʟᴀʏɪɴɢ :</b> {html.escape(title_raw)}\n"
                    f"{_EM['dot']} <b>ʙʏ :</b> {actor_mention}"
                ),
                reply_markup=_close(),
            )


# ── SKIP ──────────────────────────────────────────────────────────────────────
@app.on_message(
    filters.command(["skip", "next", "cskip", "cnext"], prefixes=["/", "!", ".", ","]) & filters.group & ~BANNED_USERS
)
@AdminRightsCheck
async def kskip(_, message: Message, lang, chat_id):
    skip_count = 1
    if len(message.command) >= 2:
        arg = message.command[1].strip()
        if not arg.isdigit() or int(arg) < 1:
            return await message.reply_text(
                _reply(f"{_EM['warn']} ᴜsᴀɢᴇ: <code>/skip</code> ᴏʀ <code>/skip [1-N]</code>"),
                reply_markup=_close(),
            )
        skip_count = int(arg)
    actor = message.from_user.mention if message.from_user else "Admin"
    await _perform_skip(
        chat_id,
        count=skip_count,
        actor_mention=actor,
        lang=lang,
        reply_target=message,
    )


# ── LOOP ──────────────────────────────────────────────────────────────────────
@app.on_message(
    filters.command(["loop", "cloop"], prefixes=["/", ".", "!", ","]) & filters.group & ~BANNED_USERS
)
@AdminRightsCheck
async def kloop(_, message: Message, lang, chat_id):
    if len(message.command) != 2:
        return await _send_clean_status(message, _reply(f"{_EM['dot']} ᴜꜱᴀɢᴇ: /loop [1-10 | enable | disable]"))
    state = message.text.split(None, 1)[1].strip()
    if state.lower() == "disable":
        await set_loop(chat_id, 0)
        return await _send_clean_status(
            message,
            _reply(f"{_EM['zap']} <b>ʟᴏᴏᴘ ᴅɪꜱᴀʙʟᴇᴅ</b>\n{_EM['dot']} ʙʏ : {message.from_user.mention}"),
            reply_markup=_close(),
        )
    if state.lower() == "enable":
        state = "10"
    if state.isnumeric():
        n = int(state)
        if 1 <= n <= 10:
            await set_loop(chat_id, n)
            return await _send_clean_status(
                message,
                _reply(f"{_EM['fire']} <b>ʟᴏᴏᴘ ꜱᴇᴛ ᴛᴏ {n}×</b>\n{_EM['dot']} ʙʏ : {message.from_user.mention}"),
                reply_markup=_close(),
            )
    await _send_clean_status(message, _reply(f"{_EM['dot']} ᴜꜱᴀɢᴇ: /loop [1-10 | enable | disable]"))


# ── SHUFFLE ───────────────────────────────────────────────────────────────────
@app.on_message(
    filters.command(["shuffle", "cshuffle"], prefixes=["/", ".", "!", ","]) & filters.group & ~BANNED_USERS
)
@AdminRightsCheck
async def kshuffle(_, message: Message, lang, chat_id):
    check = db.get(chat_id)
    if not check:
        return await _send_clean_status(message, _reply(f"{_EM['warn']} ǫᴜᴇᴜᴇ ɪꜱ ᴇᴍᴘᴛʏ."))
    try:
        first = check.pop(0)
        random.shuffle(check)
        check.insert(0, first)
    except Exception:
        return await _send_clean_status(message, _reply(f"{_EM['cross']} ᴄᴀɴɴᴏᴛ ꜱʜᴜꜰꜰʟᴇ."))
    await _send_clean_status(
        message,
        _reply(f"{_EM['fire']} <b>ǫᴜᴇᴜᴇ ꜱʜᴜꜰꜰʟᴇᴅ</b> {_EM['shuffle']}\n{_EM['dot']} ʙʏ : {message.from_user.mention}"),
        reply_markup=_close(),
    )


# ── VOLUME ────────────────────────────────────────────────────────────────────
@app.on_message(
    filters.command(["volume", "vol", "cvol", "cvolume"], prefixes=["/", ".", "!"]) & filters.group & ~BANNED_USERS
)
@AdminRightsCheck
async def kvolume(_, message: Message, lang, chat_id):
    if not await is_active_chat(chat_id):
        return await message.reply_text(_reply(f"{_EM['warn']} ʙᴏᴛ ɪꜱ ɴᴏᴛ ᴀᴄᴛɪᴠᴇ ɪɴ ᴠᴏɪᴄᴇ ᴄʜᴀᴛ."))

    if len(message.command) < 2:
        cur = await get_volume(chat_id)
        bar = "█" * (cur // 20) + "░" * (10 - cur // 20)
        return await message.reply_text(
            _reply(
                f"{_EM['queue']} <b>ᴄᴜʀʀᴇɴᴛ ᴠᴏʟᴜᴍᴇ</b>\n"
                f"[{bar}] <code>{cur}%</code>\n\n"
                f"{_EM['dot']} ᴜꜱᴀɢᴇ: /volume [0-200]"
            ),
            reply_markup=_close(),
        )

    try:
        vol = int(message.command[1])
    except ValueError:
        return await message.reply_text(_reply(f"{_EM['cross']} ᴘʀᴏᴠɪᴅᴇ ᴀ ɴᴜᴍʙᴇʀ 0-200."))

    if not 0 <= vol <= 200:
        return await message.reply_text(_reply(f"{_EM['cross']} ᴠᴏʟᴜᴍᴇ ᴍᴜꜱᴛ ʙᴇ 0-200."))

    try:
        assistant = await JARVIS.group_assistant(chat_id)
        client = JARVIS.pytgcalls[assistant]
        await client.change_volume_call(chat_id, vol)
    except Exception:
        return await message.reply_text(_reply(f"{_EM['cross']} ᴄᴀɴɴᴏᴛ ᴄʜᴀɴɢᴇ ᴠᴏʟᴜᴍᴇ. ꜱᴛʀᴇᴀᴍ ᴀᴄᴛɪᴠᴇ?"))

    await set_volume(chat_id, vol)
    bar = "█" * (vol // 20) + "░" * (10 - vol // 20)
    await message.reply_text(
        _reply(
            f"{_EM['queue']} <b>ᴠᴏʟᴜᴍᴇ ꜱᴇᴛ</b>\n"
            f"[{bar}] <code>{vol}%</code>\n\n"
            f"{_EM['dot']} ʙʏ : {message.from_user.mention}"
        ),
        reply_markup=_close(),
    )


# ── 24/7 MODE ────────────────────────────────────────────────────────────────
@app.on_message(
    filters.command(["247", "nonstop"], prefixes=["/", ".", "!"]) & filters.group & ~BANNED_USERS
)
@AdminRightsCheck
async def k247(_, message: Message, lang, chat_id):
    on = await is_24_7(chat_id)
    if on:
        await disable_247(chat_id)
        await message.reply_text(
            _reply(
                f"{_EM['zap']} <b>24/7 ᴅɪꜱᴀʙʟᴇᴅ</b>\n"
                f"{_EM['dot']} ʙᴏᴛ ᴡɪʟʟ ʟᴇᴀᴠᴇ ᴡʜᴇɴ ǫᴜᴇᴜᴇ ɪꜱ ᴇᴍᴘᴛʏ.\n"
                f"{_EM['dot']} ʙʏ : {message.from_user.mention}"
            ),
            reply_markup=_close(),
        )
    else:
        await enable_247(chat_id)
        await message.reply_text(
            _reply(
                f"{_EM['fire']} <b>24/7 ᴍᴏᴅᴇ ᴇɴᴀʙʟᴇᴅ</b>\n"
                f"{_EM['dot']} ʙᴏᴛ ꜱᴛᴀʏꜱ ᴇᴠᴇɴ ᴡʜᴇɴ ǫᴜᴇᴜᴇ ɪꜱ ᴇᴍᴘᴛʏ.\n"
                f"{_EM['dot']} ʙʏ : {message.from_user.mention}"
            ),
            reply_markup=_close(),
        )


# ── Read-Only Inline Callbacks (Progress, Queue, QueueRefresh) ────────────────
@app.on_callback_query(
    filters.regex(r"^ADMIN (Progress|Queue|QueueRefresh)\|")
    & ~BANNED_USERS
)
async def viewer_control_cb(client, query: CallbackQuery):
    from KHUSHI.utils.draft_stream import send_bot_api_message
    from KHUSHI.utils.raw_send import send_msg_invert_preview

    data = query.data
    parts = data.split("|", 1)
    action = parts[0].replace("ADMIN ", "").strip()
    try:
        chat_id = int(parts[1])
    except (IndexError, ValueError):
        return await query.answer("ɪɴᴠᴀʟɪᴅ ᴅᴀᴛᴀ", show_alert=True)

    try:
        language = await get_lang(query.message.chat.id)
        _ = get_string(language)
    except Exception:
        _ = get_string("en")

    if action == "Progress":
        check = db.get(chat_id)
        if not check:
            return await query.answer("ɴᴏᴛʜɪɴɢ ᴘʟᴀʏɪɴɢ", show_alert=True)
        now = check[0]
        title = str(now.get("title", "Unknown"))[:36]
        played = int(now.get("played", 0) or 0)
        dur = now.get("dur", "0:00")
        ap_on = await is_autoplay(chat_id)
        up_next = max(0, len(check) - 1)
        await query.answer(
            f"{title}\n{seconds_to_min(played)} / {dur}  •  Up Next: {up_next}  •  Autoplay: {'ON' if ap_on else 'OFF'}",
            show_alert=False,
        )
        return

    from KHUSHI.plugins.queue import build_queue_text
    from KHUSHI.utils.inline.queue import queue_panel_markup
    from KHUSHI.utils.stream.message_replacer import replace_message

    check = db.get(chat_id)
    if not check:
        return await query.answer("ǫᴜᴇᴜᴇ ɪꜱ ᴇᴍᴘᴛʏ", show_alert=True)

    text, has_next = build_queue_text(chat_id)
    markup = queue_panel_markup(_, chat_id, has_next=has_next)
    pv_url = next_play_video()

    async def send_queue_panel():
        try:
            sent = await send_bot_api_message(
                query.message.chat.id,
                text,
                markup=markup,
                preview_url=pv_url or None,
                show_above_text=True,
            )
            if sent and sent.get("message_id"):
                try:
                    msg_obj = await asyncio.wait_for(
                        app.get_messages(query.message.chat.id, sent["message_id"]),
                        timeout=2.0,
                    )
                    if msg_obj:
                        return msg_obj
                except Exception:
                    pass

                class _QueueBtnStub:
                    def __init__(self, cid: int, mid: int) -> None:
                        self.id = mid
                        self._cid = cid

                    async def delete(self) -> None:
                        try:
                            await app.delete_messages(self._cid, self.id)
                        except Exception:
                            pass

                return _QueueBtnStub(query.message.chat.id, sent["message_id"])
        except Exception:
            pass

        if pv_url:
            res = await send_msg_invert_preview(
                app,
                query.message.chat.id,
                f'<a href="{pv_url}">\u200c</a>{text}',
                markup,
            )
            if res:
                return res
        return await query.message.reply_text(
            text, reply_markup=markup, disable_web_page_preview=True
        )

    if action == "QueueRefresh":
        await query.answer("ǫᴜᴇᴜᴇ ʀᴇꜰʀᴇꜱʜᴇᴅ", show_alert=False)
        edited = False
        try:
            from KHUSHI.plugins.start import _raw_edit
            edited = await _raw_edit(
                app,
                query.message.chat.id,
                query.message.id,
                text,
                markup,
                media_url=pv_url,
            )
        except Exception:
            edited = False
        if not edited:
            try:
                await query.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
            except MessageNotModified:
                pass
            except Exception:
                await replace_message(
                    query.message.chat.id,
                    "queue",
                    send_queue_panel,
                    text,
                    reply_markup=markup,
                    disable_web_page_preview=True,
                )
    else:
        await query.answer("📋 ᴏᴘᴇɴɪɴɢ ǫᴜᴇᴜᴇ…", show_alert=False)
        await replace_message(
            query.message.chat.id,
            "queue",
            send_queue_panel,
            text,
            reply_markup=markup,
            disable_web_page_preview=True,
        )


# ── ADMIN Inline Button Callbacks ─────────────────────────────────────────────
@app.on_callback_query(
    filters.regex(r"^ADMIN (Resume|Pause|Replay|Skip|Stop|Autoplay|Mute|Unmute|Shuffle)\|")
    & ~BANNED_USERS
)
@ActualAdminCB
async def admin_control_cb(client, query: CallbackQuery, _):
    data = query.data
    parts = data.split("|", 1)
    action = parts[0].replace("ADMIN ", "").strip()
    try:
        chat_id = int(parts[1])
    except (IndexError, ValueError):
        return await query.answer("ɪɴᴠᴀʟɪᴅ ᴅᴀᴛᴀ", show_alert=True)

    if action == "Resume":
        try:
            await music_on(chat_id)
            await JARVIS.resume_stream(chat_id)
            await query.answer("ʀᴇꜱᴜᴍᴇᴅ", show_alert=False)
        except Exception as e:
            await query.answer(f"Resume failed: {type(e).__name__}", show_alert=True)

    elif action == "Pause":
        try:
            await music_off(chat_id)
            await JARVIS.pause_stream(chat_id)
            await query.answer("ᴘᴀᴜꜱᴇᴅ", show_alert=False)
        except Exception as e:
            await query.answer(f"Pause failed: {type(e).__name__}", show_alert=True)

    elif action == "Shuffle":
        check = db.get(chat_id)
        if not check or len(check) < 3:
            return await query.answer("ɴᴇᴇᴅ ᴀᴛ ʟᴇᴀꜱᴛ 2 ǫᴜᴇᴜᴇᴅ ᴛʀᴀᴄᴋꜱ ᴛᴏ ꜱʜᴜꜰꜰʟᴇ", show_alert=True)
        first = check.pop(0)
        random.shuffle(check)
        check.insert(0, first)
        await query.answer(f"ꜱʜᴜꜰꜰʟᴇᴅ {len(check) - 1} ᴛʀᴀᴄᴋꜱ", show_alert=False)
        from KHUSHI.plugins.queue import build_queue_text
        from KHUSHI.utils.inline.queue import queue_panel_markup
        from config import next_play_video

        text, has_next = build_queue_text(chat_id)
        markup = queue_panel_markup(_, chat_id, has_next=has_next)
        edited = False
        try:
            from KHUSHI.plugins.start import _raw_edit
            edited = await _raw_edit(
                app, query.message.chat.id, query.message.id, text, markup, media_url=next_play_video()
            )
        except Exception:
            edited = False
        if not edited:
            try:
                await query.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
            except MessageNotModified:
                pass
            except Exception:
                pass

    elif action == "Skip":
        skip_by = query.from_user.mention if query.from_user else "Admin"
        await _perform_skip(
            chat_id,
            count=1,
            actor_mention=skip_by,
            lang=_,
            cb_query=query,
        )

    elif action == "Stop":
        await JARVIS.stop_stream(chat_id)
        await query.answer("ꜱᴛᴏᴘᴘᴇᴅ", show_alert=False)
        try:
            await query.message.delete()
        except Exception:
            pass

    elif action == "Replay":
        check = db.get(chat_id)
        if not check:
            return await query.answer("ɴᴏᴛʜɪɴɢ ᴘʟᴀʏɪɴɢ", show_alert=True)
        try:
            file_path = check[0].get("file", "")
            dur = check[0].get("dur", "0:00")
            mode = check[0].get("streamtype", "audio")
            await JARVIS.seek_stream(chat_id, file_path, "0:00", dur, mode)
            check[0]["played"] = 0
            await query.answer("↻ ʀᴇᴘʟᴀʏɪɴɢ ꜰʀᴏᴍ ꜱᴛᴀʀᴛ", show_alert=False)
            from KHUSHI.core.call import _start_progress_timer
            _start_progress_timer(chat_id)
        except Exception:
            await query.answer("ʀᴇᴘʟᴀʏ ꜰᴀɪʟᴇᴅ", show_alert=True)

    elif action == "Autoplay":
        ap_on = await is_autoplay(chat_id)
        if ap_on:
            await autoplay_off(chat_id)
            new_state = False
            await query.answer("❌ ᴀᴜᴛᴏᴘʟᴀʏ ᴏꜰꜰ", show_alert=False)
        else:
            await autoplay_on(chat_id)
            new_state = True
            await query.answer("✅ ᴀᴜᴛᴏᴘʟᴀʏ ᴏɴ", show_alert=False)
        try:
            check = db.get(chat_id)
            if check:
                mystic = check[0].get("mystic") or query.message
                if mystic:
                    from KHUSHI.utils.inline import stream_markup, stream_markup_timer
                    from KHUSHI.utils.formatters import seconds_to_min as _s2m
                    lang = await get_lang(chat_id)
                    _lng = get_string(lang)
                    played = int(check[0].get("played", 0) or 0)
                    dur_str = str(check[0].get("dur", "0:00") or "0:00")
                    if ":" in dur_str:
                        played_min = _s2m(played)
                        btn = stream_markup_timer(_lng, chat_id, played_min, dur_str, autoplay_on=new_state)
                    else:
                        btn = stream_markup(_lng, chat_id, autoplay_on=new_state)
                    kb = InlineKeyboardMarkup(btn)
                    from KHUSHI.utils.draft_stream import edit_bot_api_markup
                    msg_id = getattr(mystic, "id", None)
                    edited = False
                    if msg_id:
                        try:
                            edited = await edit_bot_api_markup(chat_id, msg_id, kb)
                        except Exception:
                            edited = False
                    if not edited:
                        await mystic.edit_reply_markup(kb)
        except Exception:
            pass

    elif action == "Mute":
        try:
            await JARVIS.mute_stream(chat_id)
            await query.answer("🔇 ᴍᴜᴛᴇᴅ", show_alert=False)
        except Exception as e:
            await query.answer(f"Mute failed: {type(e).__name__}", show_alert=True)

    elif action == "Unmute":
        try:
            await JARVIS.unmute_stream(chat_id)
            await query.answer("🔊 ᴜɴᴍᴜᴛᴇᴅ", show_alert=False)
        except Exception as e:
            await query.answer(f"Unmute failed: {type(e).__name__}", show_alert=True)

    else:
        await query.answer("ᴜɴᴋɴᴏᴡɴ ᴀᴄᴛɪᴏɴ", show_alert=True)


# ── /player — Interactive Player Panel ───────────────────────────────────────
@app.on_message(
    filters.command(["player", "cplayer"], prefixes=["/", ".", "!"]) & filters.group & ~BANNED_USERS
)
@AdminRightsCheck
async def kplayer(_, message: Message, lang, chat_id):
    check = db.get(chat_id)
    if not check:
        return await message.reply_text(_reply(f"{_EM['warn']} ɴᴏᴛʜɪɴɢ ɪꜱ ᴘʟᴀʏɪɴɢ ʀɪɢʜᴛ ɴᴏᴡ."))

    now = check[0]
    title = html.escape(str(now.get("title", "Unknown")).title()[:35])
    dur_str = str(now.get("dur", "0:00"))
    played = int(now.get("played", 0) or 0)
    vid = now.get("vidid", "")
    by = _safe_requester_html(now.get("by", "User"))
    is_vid = str(now.get("streamtype", "audio")).lower() == "video"
    kind = "ᴠɪᴅᴇᴏ" if is_vid else "ᴀᴜᴅɪᴏ"
    icon = '<emoji id="5375464961822695044">🎬</emoji>' if is_vid else '<emoji id="5463107823946717464">🎵</emoji>'
    ap_on = await is_autoplay(chat_id)

    from KHUSHI.utils.inline import stream_markup, stream_markup_timer
    from KHUSHI.utils.raw_send import send_msg_invert_preview
    from config import next_play_video

    if ":" in dur_str or int(now.get("seconds", 0) or 0) > 0:
        btn = stream_markup_timer(lang, chat_id, seconds_to_min(played), dur_str, autoplay_on=ap_on)
    else:
        btn = stream_markup(lang, chat_id, autoplay_on=ap_on)

    title_html = (
        f"<a href='https://t.me/{app.username}?start=info_{vid}'>{title}</a>"
        if vid and vid not in ("telegram", "soundcloud")
        else title
    )
    cap = (
        f"<blockquote>"
        f'┌── ˹ {icon} <b><u>ɴᴏᴡ ᴘʟᴀʏɪɴɢ</u></b> ˼ ──●\n'
        f'┆<emoji id="4956222745814762495">❤️‍🔥</emoji> <b>{title_html}</b>\n'
        f"└───────────────●"
        f"</blockquote>\n"
        f"<blockquote>"
        f'<emoji id="6095843123252957701">⚡️</emoji> <b>ᴍᴏᴅᴇ :</b>  <code>{kind}</code>\n'
        f'<emoji id="5454415424319931791">⏳</emoji> <b>ᴅᴜʀᴀᴛɪᴏɴ :</b>  <code>{html.escape(dur_str)}</code>\n'
        f'<emoji id="5884366771913233289">👤</emoji> <b>ʀᴇǫᴜᴇsᴛᴇᴅ :</b>  {by}'
        f"</blockquote>\n"
        f"<blockquote>{helpers.BILLI_BRAND}</blockquote>"
    )
    res = None
    try:
        from KHUSHI.utils.draft_stream import send_bot_api_message
        sent = await send_bot_api_message(
            message.chat.id,
            cap,
            markup=InlineKeyboardMarkup(btn),
            preview_url=next_play_video() or None,
            show_above_text=True,
        )
        if sent and sent.get("message_id"):
            res = True
    except Exception:
        res = None
    if not res:
        res = await send_msg_invert_preview(
            app,
            message.chat.id,
            f'<a href="{next_play_video()}">\u200c</a>{cap}',
            InlineKeyboardMarkup(btn),
        )
    if not res:
        await message.reply_text(cap, reply_markup=InlineKeyboardMarkup(btn), disable_web_page_preview=True)


@app.on_callback_query(filters.regex("^AnonymousAdmin$") & ~BANNED_USERS)
async def anon_admin_cb(_, query: CallbackQuery):
    await query.answer(
        "ʏᴏᴜ ᴀʀᴇ ᴀɴᴏɴʏᴍᴏᴜꜱ ᴀᴅᴍɪɴ.\n"
        "ɢʀᴏᴜᴘ ꜱᴇᴛᴛɪɴɢꜱ → ᴀᴅᴍɪɴꜱ → ᴛᴜʀɴ ᴏꜰꜰ 'ʀᴇᴍᴀɪɴ ᴀɴᴏɴʏᴍᴏᴜꜱ' ᴛᴏ ᴜꜱᴇ ʙᴜᴛᴛᴏɴꜱ.",
        show_alert=True,
    )


@app.on_callback_query(filters.regex("^stop_downloading$") & ~BANNED_USERS)
async def stop_dl_cb(_, query: CallbackQuery):
    await query.answer("ᴅᴏᴡɴʟᴏᴀᴅ ᴄᴀɴᴄᴇʟʟᴇᴅ", show_alert=False)
    try:
        await query.message.delete()
    except Exception:
        pass
