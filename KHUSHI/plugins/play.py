"""KHUSHI — Play Plugin: direct VC stream, same notification as AnnieMusic."""

import asyncio
import html
import logging
import random
import re

from pyrogram import enums, filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardMarkup, Message

from KHUSHI.utils.inline import ICONS, InlineKeyboardButton

from strings import get_string, helpers
from KHUSHI import YouTube, app
from KHUSHI.core.call import JARVIS, _notify_now_playing, _start_progress_timer
from KHUSHI.misc import SUDOERS, db
from KHUSHI.utils.database import (
    get_lang,
    get_playtype,
    is_active_chat,
    is_autoplay,
    is_maintenance,
)
from KHUSHI.utils.decorators import KhushiAdminCheck as AdminRightsCheck
from KHUSHI.utils.decorators_annie.admins import ActualAdminCB
from KHUSHI.utils.downloader import _trigger_bg_cache, extract_video_id
from KHUSHI.utils.inline import aq_markup, speed_markup, stream_markup, stream_markup_timer
from KHUSHI.utils.stream.queue import put_queue
from KHUSHI.utils.stream.message_replacer import replace_message
from KHUSHI.utils.thumbnails import get_thumb
from config import AYU, BANNED_USERS, BOT_USERNAME, DURATION_LIMIT, OWNER_ID, START_IMGS, SUPPORT_CHAT, adminlist

from KHUSHI.utils.exceptions import AssistantErr

_log = logging.getLogger(__name__)


def _format_user_html(user) -> str:
    if not user:
        return "ᴜꜱᴇʀ"
    display = html.escape(str(getattr(user, "first_name", None) or getattr(user, "username", None) or "ᴜꜱᴇʀ"))
    uid = getattr(user, "id", None)
    return f'<a href="tg://user?id={uid}">{display}</a>' if uid else display


def _safe_requester_html(raw_val) -> str:
    s = str(raw_val or "ᴜꜱᴇʀ")
    m = re.fullmatch(r'\s*<a\s+href=[\'"]?(tg://user\?id=\d+)[\'"]?\s*>(.*?)</a>\s*', s, flags=re.IGNORECASE | re.DOTALL)
    if m:
        return f'<a href="{m.group(1)}">{html.escape(m.group(2))}</a>'
    return html.escape(s)


_BRAND = helpers.BILLI_BRAND

_E_HTML = {
    "check":  '<emoji id="6041597085009056322">✅</emoji>',
    "cross":  '<emoji id="5040042498634810056">❌</emoji>',
    "warn":   '<emoji id="5420323339723881652">⚠️</emoji>',
    "shield": '<emoji id="5895483165182529286">🛡</emoji>',
    "zap":    '<emoji id="5042334757040423886">⚡️</emoji>',
    "dot":    '<emoji id="5972072533833289156">🔹</emoji>',
    "speed":  '<emoji id="5042334757040423886">🚀</emoji>',
    "seek_fwd": '<emoji id="6192553546102085729">⏩</emoji>',
    "seek_bk":  '<emoji id="4981358569468200584">⏪</emoji>',
}


def _msg(header: str, body: str, *, emoji_key: str = "dot", expandable: bool = False) -> str:
    em = _E_HTML.get(emoji_key, _E_HTML["dot"])
    inner = f"{em} <b>{header}</b>"
    if body:
        inner += f"\n{body}"
    tag = "blockquote expandable" if expandable else "blockquote"
    return _brand_text(f"<{tag}>{inner}</{tag}>")


def _err(text: str) -> str:
    body = f"{_E_HTML['cross']} <b>ᴇʀʀᴏʀ</b>\n{text}" if text else f"{_E_HTML['cross']} <b>ᴇʀʀᴏʀ</b>"
    return _brand_text(f"<blockquote>{body}</blockquote>")


def _brand_text(text: str) -> str:
    return f"<blockquote>{_BRAND}</blockquote>\n{text}"


def _panel(title: str, rows: list[str], *, expandable: bool = False) -> str:
    bar_open  = f"┌────── ˹ <b><u>{title}</u></b> ˼ ─── ⏤‌●"
    bar_close = "└──────────────────●"
    body = bar_open + "\n" + "\n".join(f"┆{r}" for r in rows) + "\n" + bar_close
    tag = "blockquote expandable" if expandable else "blockquote"
    return _brand_text(f"<{tag}>{body}</{tag}>")


async def _send_stream_msg(
    chat_id: int,
    caption: str,
    reply_markup,
    thumbnail: str = None,
    queue_notice: bool = False,
) -> object:
    """Send a rich queue notice or update the chat's single Now Playing card."""
    if not queue_notice:
        return await _notify_now_playing(
            chat_id, caption, reply_markup, photo=thumbnail
        )

    queue_caption = (
        caption
        if "<blockquote" in caption
        else f"<blockquote>{caption}</blockquote>"
    )
    branded_caption = f"{queue_caption}\n<blockquote>{_BRAND}</blockquote>" if _BRAND else queue_caption
    from KHUSHI.utils.draft_stream import send_bot_api_message
    from KHUSHI.utils.raw_send import send_msg_invert_preview
    from config import next_play_video

    async def _send_queue_with_preview():
        _pv = next_play_video()
        try:
            sent = await send_bot_api_message(
                chat_id,
                branded_caption,
                markup=reply_markup,
                preview_url=_pv or None,
                show_above_text=True,
            )
            if sent and sent.get("message_id"):
                try:
                    msg_obj = await asyncio.wait_for(
                        app.get_messages(chat_id, sent["message_id"]),
                        timeout=2.0,
                    )
                    if msg_obj:
                        return msg_obj
                except Exception:
                    pass
                class _QueueStub:
                    def __init__(self, cid: int, mid: int) -> None:
                        self.id = mid
                        self._cid = cid

                    async def delete(self) -> None:
                        try:
                            await app.delete_messages(self._cid, self.id)
                        except Exception:
                            pass

                return _QueueStub(chat_id, sent["message_id"])
        except Exception:
            pass
        if _pv:
            res = await send_msg_invert_preview(
                app, chat_id, f'<a href="{_pv}">\u200c</a>{branded_caption}', reply_markup
            )
            if res:
                return res
        return await app.send_message(
            chat_id,
            text=branded_caption,
            reply_markup=reply_markup,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )

    try:
        return await replace_message(
            chat_id,
            "queue_notice",
            _send_queue_with_preview,
            branded_caption,
            auto_delete_sec=25,
            reply_markup=reply_markup,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except Exception as e:
        _log.error(f"[notify] queue notice failed for chat={chat_id}: {e}")
        return None


async def _check_maintenance(message: Message) -> bool:
    try:
        if await is_maintenance():
            if message.from_user.id not in SUDOERS:
                _sc = SUPPORT_CHAT if SUPPORT_CHAT.startswith("http") else f"https://t.me/{SUPPORT_CHAT.lstrip('@')}"
                await message.reply_text(
                    _brand_text(f"<blockquote>" '<emoji id="5042334757040423886">⚡️</emoji>' f" <b>ᴍᴀɪɴᴛᴇɴᴀɴᴄᴇ ᴍᴏᴅᴇ</b>\n"
                    f"" '<emoji id="5972072533833289156">🔹</emoji>' f" ᴠɪꜱɪᴛ "
                    f"<a href='{_sc}'>ꜱᴜᴘᴘᴏʀᴛ</a>.</blockquote>"),
                    disable_web_page_preview=True,
                )
                return True
    except Exception:
        pass
    return False


async def _check_playtype(message: Message, chat_id: int) -> bool:
    try:
        playty = await get_playtype(chat_id)
        if playty != "Everyone":
            if message.from_user.id not in SUDOERS:
                admins = adminlist.get(chat_id)
                if not admins or message.from_user.id not in admins:
                    await message.reply_text(
                        _brand_text(f"<blockquote>" '<emoji id="5040042498634810056">❌</emoji>' f" ꜱᴇᴛ ᴛᴏ <b>Aᴅᴍɪɴꜱ Oɴʟʏ</b> — ᴏɴʟʏ ᴀᴅᴍɪɴꜱ ᴄᴀɴ ᴜꜱᴇ /ᴘʟᴀʏ.</blockquote>")
                    )
                    return True
    except Exception:
        pass
    return False


_deliver_locks: dict[int, asyncio.Lock] = {}


async def _deliver_or_queue_track(
    *,
    vc_chat_id: int,
    msg_chat_id: int,
    stream_target: str,
    stored_file: str,
    title: str,
    duration_min: str,
    user_name: str,
    vidid: str,
    user_id: int,
    streamtype: str,
    video: bool,
    thumbnail,
    _,
    caption: str,
    reply_markup: InlineKeyboardMarkup,
    fail_reply=None,
) -> None:
    """Queue a track if a real song is playing, preempt Autoplay/empty-VC smoothly, or join VC fresh."""
    from KHUSHI.core.call import _bump_stream_gen, _cancel_progress_timer, record_recent_play

    _fail = fail_reply or (lambda txt: app.send_message(chat_id=msg_chat_id, text=txt))
    async with _deliver_locks.setdefault(vc_chat_id, asyncio.Lock()):
        await _deliver_or_queue_track_locked(
            vc_chat_id=vc_chat_id,
            msg_chat_id=msg_chat_id,
            stream_target=stream_target,
            stored_file=stored_file,
            title=title,
            duration_min=duration_min,
            user_name=user_name,
            vidid=vidid,
            user_id=user_id,
            streamtype=streamtype,
            video=video,
            thumbnail=thumbnail,
            _=_,
            caption=caption,
            reply_markup=reply_markup,
            _fail=_fail,
        )


async def _deliver_or_queue_track_locked(
    *,
    vc_chat_id: int,
    msg_chat_id: int,
    stream_target: str,
    stored_file: str,
    title: str,
    duration_min: str,
    user_name: str,
    vidid: str,
    user_id: int,
    streamtype: str,
    video: bool,
    thumbnail,
    _,
    caption: str,
    reply_markup: InlineKeyboardMarkup,
    _fail,
) -> None:
    from KHUSHI.core.call import _bump_stream_gen, _cancel_progress_timer, record_recent_play

    _in_call = await is_active_chat(vc_chat_id) and vc_chat_id in JARVIS.active_calls
    _real_queue = [x for x in (db.get(vc_chat_id) or []) if not x.get("_ap_seed")]

    if _in_call and _real_queue:
        db[vc_chat_id] = _real_queue
        await put_queue(
            vc_chat_id, msg_chat_id, stored_file, title, duration_min,
            user_name, vidid, user_id, streamtype,
        )
        position = max(1, len(db.get(vc_chat_id) or []) - 1)
        btn = aq_markup(_, vc_chat_id)
        await _send_stream_msg(
            msg_chat_id,
            _["queue_4"].format(position, title[:27], duration_min, user_name),
            InlineKeyboardMarkup(btn),
            queue_notice=True,
        )
        return

    old_mystic = None
    for _old in (db.get(vc_chat_id) or []):
        if isinstance(_old, dict) and _old.get("mystic"):
            old_mystic = _old.get("mystic")
            break

    if _in_call:
        # VC is still open (e.g. Autoplay lookup or stream end transition) with no user tracks queued.
        _cancel_progress_timer(vc_chat_id)
        _bump_stream_gen(vc_chat_id)
        db[vc_chat_id] = []
        await put_queue(
            vc_chat_id, msg_chat_id, stored_file, title, duration_min,
            user_name, vidid, user_id, streamtype,
        )
        try:
            await JARVIS.skip_stream(vc_chat_id, stream_target, video=video, image=thumbnail)
            record_recent_play(vc_chat_id, vidid, title)
            run = await _notify_now_playing(
                msg_chat_id, caption, reply_markup, photo=thumbnail, previous_message=old_mystic
            )
            if db.get(vc_chat_id):
                db[vc_chat_id][0]["mystic"] = run
                db[vc_chat_id][0]["markup"] = "stream"
            _start_progress_timer(vc_chat_id)
            return
        except Exception:
            # If the VC silently closed in the background, fall through to fresh join_call
            db[vc_chat_id] = []
            JARVIS.active_calls.discard(vc_chat_id)

    db[vc_chat_id] = []
    try:
        await JARVIS.join_call(
            vc_chat_id, msg_chat_id, stream_target, video=video, image=thumbnail
        )
    except AssistantErr as ae:
        db.pop(vc_chat_id, None)
        return await _fail(str(ae))
    except Exception as je:
        from KHUSHI.utils.exceptions import sanitize_error_text
        db.pop(vc_chat_id, None)
        safe_je = html.escape(sanitize_error_text(str(je)))
        return await _fail(
            f"<blockquote>" '<emoji id="5040042498634810056">❌</emoji>' f" ᴠᴄ ᴊᴏɪɴ ꜰᴀɪʟᴇᴅ.\n" '<emoji id="5972072533833289156">🔹</emoji>' f" {type(je).__name__}: {safe_je}</blockquote>"
        )
    await put_queue(
        vc_chat_id, msg_chat_id, stored_file, title, duration_min,
        user_name, vidid, user_id, streamtype,
    )
    record_recent_play(vc_chat_id, vidid, title)
    run = await _send_stream_msg(msg_chat_id, caption, reply_markup, thumbnail=thumbnail)
    if db.get(vc_chat_id):
        db[vc_chat_id][0]["mystic"] = run
        db[vc_chat_id][0]["markup"] = "stream"
    _start_progress_timer(vc_chat_id)


async def _handle_play(message: Message, video: bool = False):
    try:
        await message.delete()
    except Exception:
        pass

    msg_chat_id = message.chat.id  # group — always used for sending messages
    user = message.from_user
    user_name = _format_user_html(user)
    user_id = user.id if user else msg_chat_id

    if await _check_maintenance(message):
        return
    if await _check_playtype(message, msg_chat_id):
        return

    lang = await get_lang(msg_chat_id)
    _ = get_string(lang)

    # ── Channel play detection ──────────────────────────────────────────────────
    # /play, ,play, , play, play and v/c variants
    raw_text = (message.text or message.caption or "").strip()
    clean_raw = re.sub(r"^,\s+", "", raw_text)
    raw_first = clean_raw.split(None, 1)[0].lower() if clean_raw else ""
    cmd = (message.command[0].lower().lstrip("/!.,") if getattr(message, "command", None) else raw_first.lstrip("/!.,"))
    cmd_base = cmd.split("@", 1)[0]
    is_channel_cmd = cmd_base.startswith("c")  # cplay / cvplay
    vc_chat_id = msg_chat_id              # default: same as group
    channel_name = None
    if is_channel_cmd:
        from KHUSHI.utils.database import get_cmode
        _linked = await get_cmode(msg_chat_id)
        if _linked is None:
            return await message.reply_text(_["setting_7"])
        try:
            _ch_obj = await app.get_chat(_linked)
            channel_name = _ch_obj.title
        except Exception:
            return await message.reply_text(_["cplay_4"])
        vc_chat_id = _linked

    # Detect file reply
    tg_audio = None
    tg_video = None
    if message.reply_to_message:
        r = message.reply_to_message
        # Audio mode: also accept video replies (audio will be extracted by downloader)
        tg_audio = r.audio or r.voice or (r.video if not video else None)
        tg_video = r.video or r.document if video else None

    url = await YouTube.url(message)

    if tg_audio is None and tg_video is None and url is None:
        parts = raw_text.split(None, 1)
        if len(parts) < 2 or not parts[1].strip():
            _sc = SUPPORT_CHAT if SUPPORT_CHAT.startswith("http") else f"https://t.me/{SUPPORT_CHAT.lstrip('@')}"
            _play_kb = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("ꜱᴜᴘᴘᴏʀᴛ", url=_sc, style="default", icon_custom_emoji_id=ICONS["user"]),
                    InlineKeyboardButton("ᴄʟᴏꜱᴇ", callback_data="close", style="danger", icon_custom_emoji_id=ICONS["close"]),
                ]
            ])
            await app.send_message(
                msg_chat_id,
                _panel("ʜᴏᴡ ᴛᴏ ᴘʟᴀʏ", [
                    f"" '<emoji id="5994566609002303309">🎵</emoji>' f" <code>/play</code> [ꜱᴏɴɢ ɴᴀᴍᴇ / ʏᴛ ᴜʀʟ]",
                    f"" '<emoji id="5375464961822695044">🎬</emoji>' f" <code>/vplay</code> [ᴠɪᴅᴇᴏ ɴᴀᴍᴇ / ʏᴛ ᴜʀʟ]",
                    f"" '<emoji id="5972072533833289156">🔹</emoji>' f" <code>/play</code> [ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴛᴇʟᴇɢʀᴀᴍ ꜰɪʟᴇ]",
                    f"" '<emoji id="5042334757040423886">⚡️</emoji>' f" <code>/song</code> [ꜱᴏɴɢ] — ᴅᴏᴡɴʟᴏᴀᴅ ᴛᴏ ᴅᴍ",
                ]),
                reply_markup=_play_kb,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=True,
            )
            return

    # ── Loading indicator ──────────────────────────────────────────────────────
    try:
        await app.send_chat_action(msg_chat_id, enums.ChatAction.RECORD_AUDIO)
    except Exception:
        pass
    try:
        mystic = await app.send_message(
            msg_chat_id,
            random.choice(AYU),
        )
    except Exception:
        return

    # ── Telegram file ──────────────────────────────────────────────────────────
    if tg_audio or tg_video:
        file_obj = tg_audio or tg_video
        fname = getattr(file_obj, "file_name", None) or "Telegram File"
        title = fname.rsplit(".", 1)[0][:50]
        duration = "00:00"
        if hasattr(file_obj, "duration") and file_obj.duration:
            m, s = divmod(int(file_obj.duration), 60)
            h, m = divmod(m, 60)
            duration = f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

        try:
            file_path = await app.download_media(
                file_obj.file_id,
                file_name=f"downloads/tg_{file_obj.file_id}.file",
            )
        except Exception as e:
            return await mystic.edit_text(
                _err(f"ᴅᴏᴡɴʟᴏᴀᴅ ꜰᴀɪʟᴇᴅ: <code>{type(e).__name__}</code>")
            )

        is_video_type = video or bool(tg_video)
        streamtype = "video" if is_video_type else "audio"

        try:
            await mystic.delete()
        except Exception:
            pass

        button = stream_markup_timer(_, vc_chat_id, "0:00", duration, autoplay_on=await is_autoplay(vc_chat_id))
        _tg_title_short = html.escape(title[:35] + "..." if len(title) > 35 else title)
        _tg_user = _safe_requester_html(user_name)
        _tg_type = "ᴠɪᴅᴇᴏ" if is_video_type else "ᴀᴜᴅɪᴏ"
        _tg_type_icon = '<emoji id="5375464961822695044">🎬</emoji>' if is_video_type else '<emoji id="5994566609002303309">🎵</emoji>'
        caption = (
            f"<blockquote>"
            f'┌── ˹ {_tg_type_icon} <b><u>ɴᴏᴡ ᴘʟᴀʏɪɴɢ</u></b> ˼ ──●\n'
            f'┆<emoji id="5039827436737397847">✨</emoji> <b>{_tg_title_short}</b>\n'
            f'┆\n'
            f'┆{_tg_type_icon} <b>ᴛʏᴘᴇ :</b>  <code>{_tg_type}</code>\n'
            f'┆<emoji id="5123230779593196220">⏰</emoji> <b>ᴅᴜʀᴀᴛɪᴏɴ :</b>  <code>{duration}</code>\n'
            f'┆<emoji id="6030722571412967168">🎤</emoji> <b>ʀᴇǫᴜᴇsᴛᴇᴅ :</b>  {_tg_user}\n'
            f"└───────────────●"
            f"</blockquote>"
        )
        await _deliver_or_queue_track(
            vc_chat_id=vc_chat_id,
            msg_chat_id=msg_chat_id,
            stream_target=file_path,
            stored_file=file_path,
            title=title,
            duration_min=duration,
            user_name=user_name,
            vidid="telegram",
            user_id=user_id,
            streamtype=streamtype,
            video=is_video_type,
            thumbnail=None,
            _=_,
            caption=caption,
            reply_markup=InlineKeyboardMarkup(button),
            fail_reply=message.reply_text,
        )
        return

    # ── YouTube URL or search query ────────────────────────────────────────────
    parts = clean_raw.split(None, 1)
    query = url if url else (parts[1].strip() if len(parts) > 1 else None)

    if not query:
        return await mystic.edit_text(_err("ɴᴏ ǫᴜᴇʀʏ ᴘʀᴏᴠɪᴅᴇᴅ."))

    # ── Early URL extraction for YouTube links (head start) ────────────────────
    # For URL-type queries we can extract the video ID immediately without waiting
    # for details(). Fire fast_get_stream() in background right now — it warms
    # both the in-process URL cache and the webserver cache. By the time
    # YouTube.download() is called below, the URL (or file) is already ready
    # → shaves 2–5 seconds off first-play latency.
    _early_vid = None
    if ("youtube.com" in query or "youtu.be" in query) and "/live/" not in query:
        try:
            _early_vid = extract_video_id(YouTube._prepare_link(query))
            if _early_vid:
                from KHUSHI.utils.downloader import fast_get_stream as _fgs
                asyncio.create_task(_fgs(_early_vid))
        except Exception:
            pass

    # ── Live stream check ──────────────────────────────────────────────────────
    if "youtube.com" in query or "youtu.be" in query:
        try:
            if await YouTube.check_live(query):
                vidid = extract_video_id(YouTube._prepare_link(query))
                try:
                    title, duration_min, _, thumbnail, vidid2 = await YouTube.details(vidid, videoid=True)
                    if vidid2:
                        vidid = vidid2
                except Exception:
                    title = vidid
                    thumbnail = ""

                try:
                    await mystic.delete()
                except Exception:
                    pass

                n, link = await YouTube.video(query)
                if n == 0 or not link:
                    return await message.reply_text(
                        f"<blockquote>" '<emoji id="5040042498634810056">❌</emoji>' f" ᴄᴀɴɴᴏᴛ ꜰᴇᴛᴄʜ ʟɪᴠᴇ ꜱᴛʀᴇᴀᴍ.</blockquote>"
                    )
                button = stream_markup(_, vc_chat_id)
                _live_title_short = html.escape(title[:35] + "..." if len(title) > 35 else title)
                _live_user = _safe_requester_html(user_name)
                caption = (
                    f"<blockquote>"
                    f'┌── ˹ <emoji id="5039937555403899813">▶️</emoji> <b><u>ʟɪᴠᴇ ꜱᴛʀᴇᴀᴍ</u></b> ˼ ──●\n'
                    f'┆<emoji id="5972072533833289156">🔹</emoji> <b><a href=\'https://t.me/{app.username}?start=info_{vidid}\'>{_live_title_short}</a></b>\n'
                    f'┆\n'
                    f'┆<emoji id="5463107823946717464">📻</emoji> <b>ᴛʏᴘᴇ :</b>  <code>ʟɪᴠᴇ</code>\n'
                    f'┆<emoji id="6030722571412967168">🎤</emoji> <b>ʀᴇǫᴜᴇsᴛᴇᴅ :</b>  {_live_user}\n'
                    f"└───────────────●"
                    f"</blockquote>"
                )
                await _deliver_or_queue_track(
                    vc_chat_id=vc_chat_id,
                    msg_chat_id=msg_chat_id,
                    stream_target=link,
                    stored_file=f"live_{vidid}",
                    title=title,
                    duration_min="Live",
                    user_name=user_name,
                    vidid=vidid,
                    user_id=user_id,
                    streamtype="video" if video else "audio",
                    video=video,
                    thumbnail=thumbnail,
                    _=_,
                    caption=caption,
                    reply_markup=InlineKeyboardMarkup(button),
                    fail_reply=message.reply_text,
                )
                return
        except Exception:
            pass

    # ── Normal YouTube search/URL ──────────────────────────────────────────────
    try:
        title, duration_min, duration_sec, thumbnail, vidid = await YouTube.details(
            query, videoid=False
        )
    except Exception as e:
        return await mystic.edit_text(
            f"<blockquote>" '<emoji id="5040042498634810056">❌</emoji>' f" ɴᴏᴛʜɪɴɢ ꜰᴏᴜɴᴅ.\n" '<emoji id="5972072533833289156">🔹</emoji>' f" {type(e).__name__}</blockquote>"
        )

    if str(duration_min) == "None" or not vidid:
        return await mystic.edit_text(
            f"<blockquote>" '<emoji id="5040042498634810056">❌</emoji>' f" ᴄᴏᴜʟᴅ ɴᴏᴛ ꜰᴇᴛᴄʜ ᴛʀᴀᴄᴋ ᴅᴇᴛᴀɪʟꜱ.</blockquote>"
        )

    if duration_sec and duration_sec > DURATION_LIMIT:
        return await mystic.edit_text(
            f"<blockquote>" '<emoji id="5040042498634810056">❌</emoji>' f" ᴛʀᴀᴄᴋ ɪꜱ ᴛᴏᴏ ʟᴏɴɢ.\n"
            f"" '<emoji id="5972072533833289156">🔹</emoji>' f" ᴍᴀx: <code>{DURATION_LIMIT // 60} ᴍɪɴᴜᴛᴇꜱ</code></blockquote>"
        )

    # Pre-warm CDN URL cache as soon as we have the vidid.
    # For audio: fast_get_stream warms the in-process URL cache so that the
    # YouTube.download() call below gets an instant cache hit instead of waiting
    # 5-8s for yt-dlp extraction. For video: trigger_bg_cache for file caching.
    # asyncio.sleep(0) yields the event loop so the prefetch task actually starts
    # running its cache checks BEFORE YouTube.download() is called — this gives
    # Piped/yt-dlp extraction a head start while we do queue setup.
    if not video:
        from KHUSHI.utils.downloader import fast_get_stream as _fgs_warm
        asyncio.create_task(_fgs_warm(vidid))
    await asyncio.sleep(0)

    # ── Download ───────────────────────────────────────────────────────────────
    try:
        file_path, direct = await YouTube.download(
            vidid, None, videoid=True, video=video
        )
    except Exception as e:
        return await mystic.edit_text(
            '<emoji id="5040042498634810056">❌</emoji>' f" ᴅᴏᴡɴʟᴏᴀᴅ ꜰᴀɪʟᴇᴅ.\n" '<emoji id="5972072533833289156">🔹</emoji>' f" {html.escape(type(e).__name__)}"
        )

    if not file_path:
        if video:
            return await mystic.edit_text(
                _err("ʏᴏᴜᴛᴜʙᴇ ᴄᴏᴜʟᴅ ɴᴏᴛ ᴘʀᴏᴠɪᴅᴇ ᴀ ᴘʟᴀʏᴀʙʟᴇ ᴠɪᴅᴇᴏ. ᴛʀʏ ᴀɴᴏᴛʜᴇʀ ᴠɪᴅᴇᴏ ᴏʀ ᴄʜᴇᴄᴋ ᴛʜᴇ ʏᴏᴜᴛᴜʙᴇ ᴄᴏᴏᴋɪᴇs.")
            )
        return await mystic.edit_text(
            '<emoji id="5040042498634810056">❌</emoji>' " ᴅᴏᴡɴʟᴏᴀᴅ ꜰᴀɪʟᴇᴅ — ᴛʀʏ ᴀɢᴀɪɴ."
        )

    try:
        await mystic.delete()
    except Exception:
        pass

    streamtype = "video" if video else "audio"
    stored_file = file_path if direct else f"vid_{vidid}"
    title_t = title.title()

    # ── Queue or Play ──────────────────────────────────────────────────────────
    button = stream_markup_timer(_, vc_chat_id, "0:00", duration_min, autoplay_on=await is_autoplay(vc_chat_id))
    _title_short = html.escape(title_t[:35] + "..." if len(title_t) > 35 else title_t)
    _req_user = _safe_requester_html(user_name)
    _yt_kind = "ᴠɪᴅᴇᴏ" if video else "ᴀᴜᴅɪᴏ"
    _yt_icon = '<emoji id="5375464961822695044">🎬</emoji>' if video else '<emoji id="5463107823946717464">🎵</emoji>'
    caption = (
        f"<blockquote>"
        f'┌── ˹ {_yt_icon} <b><u>ɴᴏᴡ ᴘʟᴀʏɪɴɢ</u></b> ˼ ──●\n'
        f'┆<emoji id="4956222745814762495">❤️‍🔥</emoji> <b><a href=\'https://t.me/{app.username}?start=info_{vidid}\'>{_title_short}</a></b>\n'
        f"└───────────────●"
        f"</blockquote>\n"
        f"<blockquote>"
        f'<emoji id="6095843123252957701">⚡️</emoji> <b>ᴍᴏᴅᴇ :</b>  <code>{_yt_kind}</code>\n'
        f'<emoji id="5454415424319931791">⏳</emoji> <b>ᴅᴜʀᴀᴛɪᴏɴ :</b>  <code>{duration_min}</code>\n'
        f'<emoji id="5884366771913233289">👤</emoji> <b>ʀᴇǫᴜᴇsᴛᴇᴅ :</b>  {_req_user}'
        f"</blockquote>"
    )
    await _deliver_or_queue_track(
        vc_chat_id=vc_chat_id,
        msg_chat_id=msg_chat_id,
        stream_target=file_path,
        stored_file=stored_file,
        title=title_t,
        duration_min=duration_min,
        user_name=user_name,
        vidid=vidid,
        user_id=user_id,
        streamtype=streamtype,
        video=video,
        thumbnail=thumbnail,
        _=_,
        caption=caption,
        reply_markup=InlineKeyboardMarkup(button),
    )


# ── PLAY COMMAND (with or without / or , prefix) ─────────────────────────────
@app.on_message(
    filters.command(["play", "cplay"], prefixes=["/", ".", "!", ","])
    & filters.group
    & ~BANNED_USERS
)
async def play_cmd(_, message: Message):
    await _handle_play(message, video=False)


@app.on_message(
    filters.regex(r"^(?:,\s*)?(?:c?play)\s+\S+", flags=re.IGNORECASE)
    & filters.text
    & filters.group
    & ~filters.via_bot
    & ~BANNED_USERS
)
async def play_prefixless_cmd(_, message: Message):
    await _handle_play(message, video=False)


# ── VPLAY COMMAND (with or without / or , prefix) ────────────────────────────
@app.on_message(
    filters.command(["vplay", "cvplay"], prefixes=["/", ".", "!", ","])
    & filters.group
    & ~BANNED_USERS
)
async def vplay_cmd(_, message: Message):
    await _handle_play(message, video=True)


@app.on_message(
    filters.regex(r"^(?:,\s*)?(?:c?vplay)\s+\S+", flags=re.IGNORECASE)
    & filters.text
    & filters.group
    & ~filters.via_bot
    & ~BANNED_USERS
)
async def vplay_prefixless_cmd(_, message: Message):
    await _handle_play(message, video=True)


# ── SEEK COMMAND ──────────────────────────────────────────────────────────────
@app.on_message(
    filters.command(["seek", "cseek", "seekback", "cseekback"], prefixes=["/", ".", "!"])
    & filters.group
    & ~BANNED_USERS
)
@AdminRightsCheck
async def kseek(_, message: Message, lang, chat_id):
    cmd = message.command[0].lower().lstrip("/!.")
    is_back = "back" in cmd
    if len(message.command) < 2:
        usage = "<code>/seekback [sec]</code>" if is_back else "<code>/seek [sec]</code>"
        return await message.reply_text(
            _panel("ꜱᴇᴇᴋ", [
                f"" '<emoji id="6192553546102085729">⏩</emoji>' f" {usage} — ᴊᴜᴍᴘ ꜰᴏʀᴡᴀʀᴅ ᴏʀ ʙᴀᴄᴋ ɪɴ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴛʀᴀᴄᴋ",
            ])
        )
    check = db.get(chat_id)
    if not check:
        return await message.reply_text(
            _msg("ɴᴏᴛʜɪɴɢ ᴘʟᴀʏɪɴɢ", "ꜱᴛᴀʀᴛ ᴀ ꜱᴏɴɢ ꜰɪʀꜱᴛ ᴡɪᴛʜ <code>/play</code>.", emoji_key="warn")
        )
    # Block seeking on live streams
    _dur_val = str(check[0].get("dur", "")).strip().lower()
    _file_val = str(check[0].get("file", ""))
    if _dur_val == "live" or _file_val.startswith("live_"):
        return await message.reply_text(
            _err("ꜱᴇᴇᴋɪɴɢ ɪꜱ ɴᴏᴛ ꜱᴜᴘᴘᴏʀᴛᴇᴅ ꜰᴏʀ ʟɪᴠᴇ ꜱᴛʀᴇᴀᴍꜱ.")
        )
    try:
        secs_arg = int(message.command[1])
    except ValueError:
        return await message.reply_text(_err("ᴘʀᴏᴠɪᴅᴇ ᴀ ᴠᴀʟɪᴅ ɴᴜᴍʙᴇʀ ᴏꜰ ꜱᴇᴄᴏɴᴅꜱ."))
    from KHUSHI.utils.formatters import seconds_to_min
    file_path = check[0].get("file", "")
    total = check[0].get("seconds", 0)
    current = int(check[0].get("played", 0))
    if is_back:
        secs = max(0, current - abs(secs_arg))
    else:
        secs = current + abs(secs_arg)
    if secs < 0 or secs >= int(total):
        return await message.reply_text(
            _err(f"ᴘᴏꜱɪᴛɪᴏɴ ᴏᴜᴛ ᴏꜰ ʀᴀɴɢᴇ. ᴛᴏᴛᴀʟ: <code>{seconds_to_min(total)}</code>")
        )
    dur = seconds_to_min(total)
    played = seconds_to_min(secs)
    mode = check[0].get("streamtype", "audio")
    em_key = "seek_bk" if is_back else "seek_fwd"
    label  = "ꜱᴇᴇᴋᴇᴅ ʙᴀᴄᴋ" if is_back else "ꜱᴇᴇᴋᴇᴅ ꜰᴏʀᴡᴀʀᴅ"
    try:
        await JARVIS.seek_stream(chat_id, file_path, played, dur, mode)
        check[0]["played"] = secs
        _start_progress_timer(chat_id)
        await message.reply_text(
            _msg(label, f"ᴊᴜᴍᴘᴇᴅ ᴛᴏ <code>{played}</code> / <code>{dur}</code>", emoji_key=em_key)
        )
    except Exception as e:
        ename = type(e).__name__
        if ename == "DocumentInvalid":
            errmsg = "ᴠᴏɪᴄᴇ ᴄᴀʟʟ ꜱᴇꜱꜱɪᴏɴ ɪꜱ ɴᴏ ʟᴏɴɢᴇʀ ᴠᴀʟɪᴅ — ᴘʟᴇᴀꜱᴇ ꜱᴛᴏᴘ ᴀɴᴅ ʀᴇꜱᴛᴀʀᴛ ᴘʟᴀʏʙᴀᴄᴋ."
        elif ename in ("NotInCallError", "ConnectionNotFound"):
            errmsg = "ʙᴏᴛ ɪꜱ ɴᴏᴛ ɪɴ ᴀɴ ᴀᴄᴛɪᴠᴇ ᴠᴏɪᴄᴇ ᴄᴀʟʟ."
        elif ename in ("FileError", "AssistantErr"):
            errmsg = "ꜱᴛʀᴇᴀᴍ ꜰɪʟᴇ ɴᴏ ʟᴏɴɢᴇʀ ᴀᴠᴀɪʟᴀʙʟᴇ — ᴘʟᴇᴀꜱᴇ ᴘʟᴀʏ ᴛʜᴇ ꜱᴏɴɢ ᴀɢᴀɪɴ."
        else:
            errmsg = f"ꜱᴇᴇᴋ ꜰᴀɪʟᴇᴅ: <code>{ename}</code>"
        await message.reply_text(_err(errmsg))


# ── SPEED COMMAND ─────────────────────────────────────────────────────────────
@app.on_message(
    filters.command(["speed", "cspeed"], prefixes=["/", ".", "!"])
    & filters.group
    & ~BANNED_USERS
)
@AdminRightsCheck
async def kspeed(_, message: Message, lang, chat_id):
    check = db.get(chat_id)
    if not check:
        return await message.reply_text(
            _msg("ɴᴏᴛʜɪɴɢ ᴘʟᴀʏɪɴɢ", "ꜱᴛᴀʀᴛ ᴀ ꜱᴏɴɢ ꜰɪʀꜱᴛ ᴡɪᴛʜ <code>/play</code>.", emoji_key="warn")
        )
    if len(message.command) < 2:
        current_speed = float(check[0].get("speed", 1.0) or 1.0)
        return await message.reply_text(
            _panel("ᴘʟᴀʏʙᴀᴄᴋ ꜱᴘᴇᴇᴅ", [
                f"" '<emoji id="5042334757040423886">🚀</emoji>' f" ᴄᴜʀʀᴇɴᴛ: <b>{current_speed:g}×</b>",
                f"" '<emoji id="5972072533833289156">🔹</emoji>' f" ᴛᴀᴘ ᴀ ᴘʀᴇꜱᴇᴛ ᴏʀ ᴜꜱᴇ <code>/speed [0.5–4.0]</code>",
            ]),
            reply_markup=speed_markup(lang, chat_id, current_speed=current_speed),
        )
    try:
        speed = float(message.command[1])
    except ValueError:
        return await message.reply_text(_err("ᴘʀᴏᴠɪᴅᴇ ᴀ ᴠᴀʟɪᴅ ꜱᴘᴇᴇᴅ (0.5 – 4.0)."))
    if not 0.5 <= speed <= 4.0:
        return await message.reply_text(_err("ꜱᴘᴇᴇᴅ ᴍᴜꜱᴛ ʙᴇ ʙᴇᴛᴡᴇᴇɴ <code>0.5</code> ᴀɴᴅ <code>4.0</code>."))
    try:
        file_path = check[0].get("file", "")
        await JARVIS.speedup_stream(chat_id, file_path, speed, check)
        await message.reply_text(
            _msg("ꜱᴘᴇᴇᴅ ᴄʜᴀɴɢᴇᴅ", f"ᴘʟᴀʏɪɴɢ ᴀᴛ <b>{speed}×</b> ꜱᴘᴇᴇᴅ.", emoji_key="speed"),
            reply_markup=speed_markup(lang, chat_id, current_speed=speed),
        )
    except Exception as e:
        await message.reply_text(_err(f"ꜱᴘᴇᴇᴅ ᴄʜᴀɴɢᴇ ꜰᴀɪʟᴇᴅ: <code>{type(e).__name__}</code>"))


@app.on_callback_query(filters.regex(r"^SpeedUP\s") & ~BANNED_USERS)
@ActualAdminCB
async def speed_preset_cb(client, query, _):
    try:
        payload = query.data.split(None, 1)[1]
        chat_str, val_str = payload.split("|", 1)
        chat_id = int(chat_str)
        speed = float(val_str)
    except Exception:
        return await query.answer("ɪɴᴠᴀʟɪᴅ ꜱᴘᴇᴇᴅ ʀᴇǫᴜᴇꜱᴛ.", show_alert=True)

    check = db.get(chat_id)
    if not check:
        return await query.answer("ɴᴏᴛʜɪɴɢ ɪꜱ ᴘʟᴀʏɪɴɢ ʀɪɢʜᴛ ɴᴏᴡ.", show_alert=True)

    current_speed = float(check[0].get("speed", 1.0) or 1.0)
    if abs(current_speed - speed) < 0.05:
        return await query.answer(f"ᴀʟʀᴇᴀᴅʏ ᴘʟᴀʏɪɴɢ ᴀᴛ {speed:g}×")

    await query.answer(f"ꜱᴇᴛᴛɪɴɢ ꜱᴘᴇᴇᴅ ᴛᴏ {speed:g}×…")
    try:
        file_path = check[0].get("file", "")
        await JARVIS.speedup_stream(chat_id, file_path, speed, check)
        await query.message.edit_text(
            _panel("ᴘʟᴀʏʙᴀᴄᴋ ꜱᴘᴇᴇᴅ", [
                f"" '<emoji id="5042334757040423886">🚀</emoji>' f" ᴄᴜʀʀᴇɴᴛ: <b>{speed:g}×</b>",
                f"" '<emoji id="5972072533833289156">🔹</emoji>' f" ᴛᴀᴘ ᴀ ᴘʀᴇꜱᴇᴛ ᴏʀ ᴜꜱᴇ <code>/speed [0.5–4.0]</code>",
            ]),
            reply_markup=speed_markup(_, chat_id, current_speed=speed),
        )
    except Exception as e:
        await query.message.reply_text(_err(f"ꜱᴘᴇᴇᴅ ᴄʜᴀɴɢᴇ ꜰᴀɪʟᴇᴅ: <code>{type(e).__name__}</code>"))


# ── RELATED SONG PLAY CALLBACK (rp:{song_name}) ───────────────────────────────
@app.on_callback_query(filters.regex(r"^rp:") & ~BANNED_USERS)
async def related_play_cb(client, query):
    """Play a related-song suggestion from the queue-end buttons.
    In private chat (DM): downloads and sends the audio file.
    In groups: plays in voice chat.
    """
    raw = query.data[3:]  # Everything after "rp:"
    chat_id = query.message.chat.id
    user = query.from_user
    is_private = chat_id > 0  # positive IDs = private/DM chats

    user_name = _format_user_html(user)
    user_id = user.id

    # New format: "{11-char-vidid}:{title}"  vs old: "{song_name}"
    known_vidid = None
    if len(raw) >= 12 and raw[11] == ":":
        known_vidid = raw[:11]
        song_name = raw[12:]
    else:
        song_name = raw

    if is_private:
        await query.answer("ᴅᴏᴡɴʟᴏᴀᴅɪɴɢ…", show_alert=False)
    else:
        await query.answer("ᴘʟᴀʏɪɴɢ… 🎵", show_alert=False)

    # Delete the suggestion card
    try:
        await query.message.delete()
    except Exception:
        pass

    lang = await get_lang(chat_id if not is_private else user_id)
    _ = get_string(lang)

    mystic = await client.send_message(
        chat_id,
        "⬇️ ᴅᴏᴡɴʟᴏᴀᴅɪɴɢ ꜱᴏɴɢ…" if is_private else random.choice(AYU)
    )

    # ── Resolve track details ─────────────────────────────────────────────────
    if known_vidid:
        # We already know the video ID — fetch details directly (faster, no search)
        try:
            title, duration_min, duration_sec, thumbnail, vidid = await YouTube.details(
                known_vidid, videoid=True
            )
        except Exception as e:
            return await mystic.edit_text(
                _err(f"ꜰᴇᴛᴄʜ ꜰᴀɪʟᴇᴅ: <code>{type(e).__name__}</code>")
            )
    else:
        # Old format — search by song name
        try:
            title, duration_min, duration_sec, thumbnail, vidid = await YouTube.details(
                song_name, videoid=False
            )
        except Exception as e:
            return await mystic.edit_text(
                _err(f"ɴᴏᴛʜɪɴɢ ꜰᴏᴜɴᴅ ꜰᴏʀ ᴛʜɪs sᴏɴɢ. (<code>{type(e).__name__}</code>)")
            )

    if not vidid:
        return await mystic.edit_text(_err("ᴄᴏᴜʟᴅ ɴᴏᴛ ꜰᴇᴛᴄʜ ᴛʀᴀᴄᴋ ᴅᴇᴛᴀɪʟꜱ."))

    if duration_sec and duration_sec > DURATION_LIMIT:
        return await mystic.edit_text(_err("ᴛʀᴀᴄᴋ ɪs ᴛᴏᴏ ʟᴏɴɢ ᴛᴏ ᴘʟᴀʏ."))

    asyncio.create_task(_trigger_bg_cache(vidid))

    # ── DM: Download and send audio file directly ──────────────────────────────
    if is_private:
        try:
            file_path, direct = await YouTube.download(
                vidid, None, videoid=True, songaudio=True, title=title
            )
        except Exception as e:
            return await mystic.edit_text(
                _err(f"ᴅᴏᴡɴʟᴏᴀᴅ ꜰᴀɪʟᴇᴅ: <code>{type(e).__name__}</code>")
            )
        if not file_path:
            return await mystic.edit_text(_err("ᴅᴏᴡɴʟᴏᴀᴅ ꜰᴀɪʟᴇᴅ — ᴘʟᴇᴀꜱᴇ ᴛʀʏ ᴀɢᴀɪɴ."))
        try:
            await mystic.delete()
        except Exception:
            pass
        title_t = title.title()
        safe_dm_title = html.escape(title_t)
        try:
            await client.send_audio(
                chat_id=chat_id,
                audio=file_path,
                title=title_t,
                duration=duration_sec or 0,
                caption=(
                    f"<b>{safe_dm_title}</b>\n"
                    f"" '<emoji id="5972072533833289156">🔹</emoji>' f" ᴅᴜʀᴀᴛɪᴏɴ: <code>{duration_min}</code>\n"
                    f"" '<emoji id="5042334757040423886">⚡️</emoji>' f" ᴘᴏᴡᴇʀᴇᴅ ʙʏ ʙɪʟʟɪ"
                ),
            )
        except Exception:
            await client.send_document(chat_id=chat_id, document=file_path, caption=safe_dm_title)
        return

    # ── Download ──────────────────────────────────────────────────────────────
    try:
        file_path, direct = await YouTube.download(vidid, None, videoid=True, video=False)
    except Exception as e:
        return await mystic.edit_text(
            _err(f"ᴅᴏᴡɴʟᴏᴀᴅ ꜰᴀɪʟᴇᴅ: <code>{type(e).__name__}</code>")
        )

    if not file_path:
        return await mystic.edit_text(_err("ᴅᴏᴡɴʟᴏᴀᴅ ꜰᴀɪʟᴇᴅ — ᴘʟᴇᴀꜱᴇ ᴛʀʏ ᴀɢᴀɪɴ."))

    try:
        await mystic.delete()
    except Exception:
        pass

    stored_file = file_path if direct else f"vid_{vidid}"
    title_t = title.title()

    # ── Queue or Play ─────────────────────────────────────────────────────────
    button = stream_markup_timer(_, chat_id, "0:00", duration_min, autoplay_on=await is_autoplay(chat_id))
    _cb_title_short = html.escape(title_t[:35] + "..." if len(title_t) > 35 else title_t)
    _cb_user = _safe_requester_html(user_name)
    caption = (
        f"<blockquote>"
        f'┌── ˹ <emoji id="5463107823946717464">🎵</emoji> <b><u>ɴᴏᴡ ᴘʟᴀʏɪɴɢ</u></b> ˼ ──●\n'
        f'┆<emoji id="5972072533833289156">🔹</emoji> <b><a href=\'https://www.youtube.com/watch?v={vidid}\'>{_cb_title_short}</a></b>\n'
        f'┆\n'
        f'┆<emoji id="5454415424319931791">⏳</emoji> <b>ᴅᴜʀᴀᴛɪᴏɴ :</b>  <code>{duration_min}</code>\n'
        f'┆<emoji id="5884366771913233289">👤</emoji> <b>ʀᴇǫᴜᴇsᴛᴇᴅ :</b>  {_cb_user}\n'
        f"└───────────────●"
        f"</blockquote>"
    )
    await _deliver_or_queue_track(
        vc_chat_id=chat_id,
        msg_chat_id=chat_id,
        stream_target=file_path,
        stored_file=stored_file,
        title=title_t,
        duration_min=duration_min,
        user_name=user_name,
        vidid=vidid,
        user_id=user_id,
        streamtype="audio",
        video=False,
        thumbnail=thumbnail,
        _=_,
        caption=caption,
        reply_markup=InlineKeyboardMarkup(button),
    )


# ── CLOSE CALLBACK ────────────────────────────────────────────────────────────
@app.on_callback_query(filters.regex("^close$") & ~BANNED_USERS)
async def close_cb(_, query):
    try:
        await query.message.delete()
        await query.answer()
    except Exception:
        await query.answer("ᴄʟᴏsᴇᴅ", show_alert=False)
