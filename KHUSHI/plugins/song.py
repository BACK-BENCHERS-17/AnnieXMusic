"""KHUSHI — DM Song Downloader: /song, /dl"""

import asyncio
import html
import os
import re
import time
from typing import Optional

import yt_dlp
from pyrogram import filters
from pyrogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from youtubesearchpython.__future__ import VideosSearch

from KHUSHI import app
from KHUSHI.core.dir import DOWNLOAD_DIR
from KHUSHI.utils.cf_yt_client import CloudflareYouTubeClient
from KHUSHI.utils.draft_stream import new_draft_id, send_message_draft, stream_draft_words
from KHUSHI.utils.formatters import time_to_seconds
from KHUSHI.utils.inline import ICONS, InlineKeyboardButton
from KHUSHI.utils.ytdl_smart import get_base_ytdlp_opts, smart_download
from config import BANNED_USERS

_SONG_DL_DIR = os.path.join(DOWNLOAD_DIR, "song_dl")
os.makedirs(_SONG_DL_DIR, exist_ok=True)

_pending: dict = {}
_dm_pending: dict = {}
_cf_client = CloudflareYouTubeClient()

_EM = {
    "audio": '<emoji id="5463107823946717464">🎵</emoji>',
    "video": '<emoji id="5375464961822695044">🎬</emoji>',
    "wait": '<emoji id="5454415424319931791">⏳</emoji>',
    "ok": '<emoji id="5852871561983299073">✅</emoji>',
    "err": '<emoji id="5040042498634810056">❌</emoji>',
    "dot": '<emoji id="5972072533833289156">🔹</emoji>',
}

_QUALITY_LABELS = {
    "a128": f"{_EM['audio']} ᴀᴜᴅɪᴏ  128ᴋ",
    "a_best": f"{_EM['audio']} ᴀᴜᴅɪᴏ ʙᴇsᴛ",
    "v360": f"{_EM['video']} ᴠɪᴅᴇᴏ 360ᴘ",
    "v720": f"{_EM['video']} ᴠɪᴅᴇᴏ 720ᴘ",
}

_QUALITY_FMT = {
    "a128": "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best",
    "a_best": "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best",
    "v360": "bestvideo[height<=360]+bestaudio/best[height<=360]/bestvideo+bestaudio/best",
    "v720": "bestvideo[height<=720]+bestaudio/best[height<=720]/bestvideo+bestaudio/best",
}

_IS_AUDIO = {"a128", "a_best"}
_IS_VIDEO = {"v360", "v720"}


def _extract_vid_id(text: str) -> Optional[str]:
    m = re.search(r"(?:v=|youtu\.be/|/embed/|/shorts/|/live/)([\w-]{11})", text)
    return m.group(1) if m else None


def _quality_markup(key: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("ᴀᴜᴅɪᴏ 128ᴋ", callback_data=f"sdl_{key}_a128", style="default", icon_custom_emoji_id=ICONS["music"]),
            InlineKeyboardButton("ᴀᴜᴅɪᴏ ʙᴇsᴛ", callback_data=f"sdl_{key}_a_best", style="primary", icon_custom_emoji_id=ICONS["music"]),
        ],
        [
            InlineKeyboardButton("ᴠɪᴅᴇᴏ 360ᴘ", callback_data=f"sdl_{key}_v360", style="default", icon_custom_emoji_id=ICONS["video"]),
            InlineKeyboardButton("ᴠɪᴅᴇᴏ 720ᴘ", callback_data=f"sdl_{key}_v720", style="default", icon_custom_emoji_id=ICONS["video"]),
        ],
        [InlineKeyboardButton("ᴄᴀɴᴄᴇʟ", callback_data=f"sdl_{key}_cancel", style="danger", icon_custom_emoji_id=ICONS["close"])],
    ])


async def _search_yt(query: str) -> Optional[dict]:
    if _cf_client.is_configured:
        try:
            info = await _cf_client.info(query)
            if info and info.get("id"):
                return {
                    "vid_id": info["id"],
                    "title": info.get("title") or "Unknown",
                    "duration": info.get("duration") or "?",
                    "channel": info.get("channel") or "YouTube",
                    "url": info.get("webpage_url") or f"https://youtu.be/{info['id']}",
                    "thumbnail": info.get("thumb") or "",
                }
        except Exception:
            pass

    try:
        res = VideosSearch(query, limit=1)
        data = await res.next()
        items = (data or {}).get("result") or []
        if not items:
            return None
        item = items[0]
        return {
            "vid_id": _extract_vid_id(item.get("link") or ""),
            "title": item.get("title") or "Unknown",
            "duration": item.get("duration") or "?",
            "channel": (item.get("channel") or {}).get("name") or "Unknown",
            "url": item.get("link") or "",
            "thumbnail": ((item.get("thumbnails") or [{}])[0].get("url") or "").split("?")[0],
        }
    except Exception:
        return None


def _dl_yt(vid_id: str, quality: str) -> Optional[str]:
    if quality in _IS_AUDIO:
        return smart_download(vid_id, _SONG_DL_DIR, fmt=_QUALITY_FMT[quality])

    fmt = _QUALITY_FMT[quality]
    ts = int(time.time())
    out_tmpl = os.path.join(_SONG_DL_DIR, f"{vid_id}_{quality}_{ts}.%(ext)s")
    opts = get_base_ytdlp_opts(_SONG_DL_DIR)
    opts.update({
        "format": fmt,
        "outtmpl": out_tmpl,
        "quiet": True,
        "no_warnings": True,
        "retries": 5,
        "prefer_ffmpeg": True,
        "merge_output_format": "mp4",
    })
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid_id}", download=True)
            if info is None:
                return None
            prepared = ydl.prepare_filename(info)
            base = os.path.splitext(prepared)[0]
            for ext in ("mp4", "webm", "mkv", "m4a", "opus", "mp3"):
                path = f"{base}.{ext}"
                if os.path.exists(path) and os.path.getsize(path) > 0:
                    return path
            if os.path.exists(prepared) and os.path.getsize(prepared) > 0:
                return prepared
    except Exception:
        pass
    return None


@app.on_message(
    filters.command(["song", "dl", "download"], prefixes=["/", "."]) & filters.private & ~BANNED_USERS
)
async def song_cmd(client, message: Message):
    try:
        await message.delete()
    except Exception:
        pass

    query = " ".join(message.command[1:]).strip() if len(message.command) > 1 else ""
    if not query:
        return await message.reply_text(
            f"{_EM['dot']} ᴜsᴀɢᴇ: <code>/song &lt;song name or YouTube URL&gt;</code>\n"
            f"{_EM['dot']} ᴇxᴀᴍᴘʟᴇ: <code>/song arijit singh tum hi ho</code>",
            disable_web_page_preview=True,
        )

    searching = await message.reply_text(
        f"{_EM['wait']} sᴇᴀʀᴄʜɪɴɢ..."
    )

    vid_id = _extract_vid_id(query)
    info: Optional[dict] = None

    if vid_id:
        info = await _search_yt(vid_id)
        if not info:
            info = {
                "vid_id": vid_id,
                "title": query,
                "duration": "?",
                "channel": "YouTube",
                "url": f"https://youtu.be/{vid_id}",
                "thumbnail": "",
            }
            try:
                loop = asyncio.get_running_loop()
                opts = get_base_ytdlp_opts(_SONG_DL_DIR)
                opts.update({"skip_download": True, "quiet": True})

                def _fetch_info():
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        return ydl.extract_info(info["url"], download=False)

                meta = await asyncio.wait_for(loop.run_in_executor(None, _fetch_info), timeout=12)
                if meta:
                    info["title"] = meta.get("title") or info["title"]
                    info["duration"] = (
                        str(int((meta.get("duration") or 0) // 60))
                        + ":"
                        + str(int((meta.get("duration") or 0) % 60)).zfill(2)
                    )
                    info["channel"] = meta.get("uploader") or info["channel"]
                    info["thumbnail"] = meta.get("thumbnail") or info["thumbnail"]
            except Exception:
                pass
    else:
        info = await _search_yt(query)

    if not info or not info.get("vid_id"):
        return await searching.edit_text(
            f"{_EM['err']} ɴᴏ ʀᴇsᴜʟᴛs ꜰᴏᴜɴᴅ ꜰᴏʀ: <b>{html.escape(query)}</b>"
        )

    key = searching.id
    _pending[key] = info

    safe_title = html.escape(str(info["title"]))
    safe_channel = html.escape(str(info["channel"]))
    safe_dur = html.escape(str(info["duration"]))

    caption = (
        f"{_EM['audio']} <b>{safe_title}</b>\n"
        f"{_EM['dot']} ᴄʜᴀɴɴᴇʟ: {safe_channel}\n"
        f"{_EM['dot']} ᴅᴜʀᴀᴛɪᴏɴ: <code>{safe_dur}</code>\n\n"
        f"ᴄʜᴏᴏsᴇ ǫᴜᴀʟɪᴛʏ ↓"
    )

    try:
        if info.get("thumbnail"):
            await searching.delete()
            picker = await message.reply_photo(
                photo=info["thumbnail"],
                caption=caption,
                reply_markup=_quality_markup(key),
            )
            _pending[key]["picker_id"] = picker.id
        else:
            await searching.edit_text(caption, reply_markup=_quality_markup(key))
    except Exception:
        await searching.edit_text(caption, reply_markup=_quality_markup(key))


@app.on_callback_query(
    filters.regex(r"^sdl_(-?\d+)_(a128|a_best|v360|v720|cancel)$") & ~BANNED_USERS
)
async def song_dl_cb(client, cb: CallbackQuery):
    m = re.match(r"^sdl_(-?\d+)_(a128|a_best|v360|v720|cancel)$", cb.data)
    if not m:
        return await cb.answer()

    key = int(m.group(1))
    quality = m.group(2)
    info = _pending.get(key)

    if quality == "cancel":
        _pending.pop(key, None)
        try:
            await cb.message.delete()
        except Exception:
            await cb.answer("ᴄᴀɴᴄᴇʟʟᴇᴅ ✓")
        return

    if not info:
        return await cb.answer("⚠️ Session expired. Send /song again.", show_alert=True)

    await cb.answer(f"⬇️ Downloading {quality} …")

    vid_id = info["vid_id"]
    title = info["title"]
    safe_title = html.escape(str(title))

    try:
        await cb.message.edit_caption(
            f"<blockquote>{_EM['wait']} ᴅᴏᴡɴʟᴏᴀᴅɪɴɢ {_QUALITY_LABELS.get(quality, '')}\n"
            f"{_EM['dot']} <b>{safe_title}</b>\nᴘʟᴇᴀsᴇ ᴡᴀɪᴛ...</blockquote>"
        )
    except Exception:
        try:
            await cb.message.edit_text(
                f"<blockquote>{_EM['wait']} ᴅᴏᴡɴʟᴏᴀᴅɪɴɢ...</blockquote>"
            )
        except Exception:
            pass

    exp_dur = 0
    try:
        exp_dur = max(0, time_to_seconds(str(info.get("duration") or "")))
    except Exception:
        exp_dur = 0

    file_path = await _download_dm_media(vid_id, quality, title=title, expected_dur=exp_dur)

    if not file_path or not os.path.exists(file_path):
        try:
            await cb.message.edit_text(
                f"{_EM['err']} ᴅᴏᴡɴʟᴏᴀᴅ ꜰᴀɪʟᴇᴅ — ᴘʟᴇᴀsᴇ ᴛʀʏ ᴀɢᴀɪɴ."
            )
        except Exception:
            pass
        return

    file_size_mb = os.path.getsize(file_path) / (1024 * 1024)
    if file_size_mb > 48:
        try:
            await cb.message.edit_text(
                f"{_EM['err']} ꜰɪʟᴇ ᴛᴏᴏ ʟᴀʀɢᴇ ({file_size_mb:.1f} ᴍʙ). ᴛʀʏ ᴀ ʟᴏᴡᴇʀ ǫᴜᴀʟɪᴛʏ."
            )
        except Exception:
            pass
        _cleanup_dm_file(file_path)
        return

    caption_send = (
        f"{_EM['ok']} <b>{safe_title}</b>\n"
        f"{_EM['dot']} ǫᴜᴀʟɪᴛʏ: {_QUALITY_LABELS.get(quality, '')}\n"
        f"{_EM['dot']} sɪᴢᴇ: {file_size_mb:.1f} ᴍʙ"
    )

    try:
        if quality in _IS_VIDEO:
            await cb.message.reply_video(
                video=file_path,
                caption=caption_send,
                supports_streaming=True,
            )
        else:
            from KHUSHI.utils.downloader import get_media_duration_sec
            actual_dur = await get_media_duration_sec(file_path)
            send_dur = int(round(actual_dur)) if actual_dur > 0 else exp_dur
            await cb.message.reply_audio(
                audio=file_path,
                caption=caption_send,
                title=title,
                performer="Billi Music",
                duration=send_dur if send_dur > 0 else None,
            )
        try:
            await cb.message.delete()
        except Exception:
            pass
        _pending.pop(key, None)
    except Exception as e:
        try:
            await cb.message.edit_text(
                f"{_EM['err']} sᴇɴᴅ ꜰᴀɪʟᴇᴅ: {type(e).__name__}"
            )
        except Exception:
            pass
    finally:
        _cleanup_dm_file(file_path)


# ── Direct DM Song Search & Download (Bot API sendMessageDraft animated) ─────

def _cleanup_dm_file(path: Optional[str]) -> None:
    """Only delete temporary files we created inside _SONG_DL_DIR."""
    if not path:
        return
    try:
        if os.path.abspath(path).startswith(os.path.abspath(_SONG_DL_DIR)):
            os.remove(path)
    except Exception:
        pass


async def _download_dm_media(
    vid_id: str,
    quality: str = "a_best",
    title: str = "",
    expected_dur: int = 0,
) -> Optional[str]:
    """Download complete audio/video reliably using Worker, HLS conversion, CDN race, then yt-dlp."""
    from KHUSHI.utils.downloader import is_media_complete

    media_type = "video" if quality in _IS_VIDEO else "audio"
    is_audio = quality in _IS_AUDIO

    async def _accept(path: Optional[str]) -> Optional[str]:
        if not path or not os.path.exists(path) or os.path.getsize(path) <= 4096:
            return None
        if is_audio and not await is_media_complete(path, expected_dur):
            try:
                os.remove(path)
            except OSError:
                pass
            return None
        return path

    if _cf_client.is_configured:
        try:
            cf_path = await _cf_client.download_file(
                vid_id,
                download_dir=_SONG_DL_DIR,
                media_type=media_type,
                title=title or vid_id,
                filename_stem=f"{vid_id}_{quality}",
                expected_dur_sec=int(expected_dur or 0),
            )
            ok_cf = await _accept(cf_path)
            if ok_cf:
                return ok_cf
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

        # If Worker returned an HLS (.m3u8) fallback (e.g. SoundCloud), convert cleanly via ffmpeg/yt-dlp
        if is_audio:
            try:
                hls_url = await _cf_client.get_stream_url(
                    vid_id,
                    media_type="audio",
                    prefer_proxy=False,
                    expected_dur_sec=int(expected_dur or 0) or None,
                )
                if hls_url and ("m3u8" in hls_url.lower() or hls_url.startswith("http")):
                    out_m4a = os.path.join(_SONG_DL_DIR, f"{vid_id}_{quality}.m4a")
                    proc = await asyncio.create_subprocess_exec(
                        "ffmpeg", "-y", "-i", hls_url,
                        "-vn", "-c:a", "aac", "-b:a", "160k",
                        "-movflags", "+faststart", out_m4a,
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                    await asyncio.wait_for(proc.wait(), timeout=75)
                    if proc.returncode == 0:
                        ok_hls = await _accept(out_m4a)
                        if ok_hls:
                            return ok_hls
            except asyncio.CancelledError:
                raise
            except Exception:
                pass

    if is_audio:
        try:
            from KHUSHI.utils.downloader import download_audio_concurrent
            dl_path = await asyncio.wait_for(download_audio_concurrent(vid_id), timeout=90)
            ok_cc = await _accept(dl_path)
            if ok_cc:
                return ok_cc
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    loop = asyncio.get_running_loop()
    try:
        dl_path = await asyncio.wait_for(
            loop.run_in_executor(None, _dl_yt, vid_id, quality),
            timeout=150,
        )
        ok_yt = await _accept(dl_path)
        if ok_yt:
            return ok_yt
    except asyncio.CancelledError:
        raise
    except Exception:
        pass
    return None


async def _search_yt_list(query: str, limit: int = 5) -> list[dict]:
    """Return up to `limit` YouTube results for DM quick-pick."""
    results: list[dict] = []
    if _cf_client.is_configured:
        try:
            cf_items = await _cf_client.search(query, limit=limit)
            for item in cf_items or []:
                vid_id = item.get("id") or _extract_vid_id(item.get("link") or "")
                if not vid_id:
                    continue
                results.append({
                    "vid_id": vid_id,
                    "title": item.get("title") or "Unknown",
                    "duration": item.get("duration") or "0:00",
                    "channel": (item.get("channel") or {}).get("name") or "Billi Music",
                    "url": item.get("link") or f"https://youtu.be/{vid_id}",
                    "thumbnail": item.get("thumbnail") or "",
                })
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    if not results:
        try:
            res = VideosSearch(query, limit=limit)
            data = await res.next()
            for item in (data or {}).get("result") or []:
                vid_id = _extract_vid_id(item.get("link") or "") or item.get("id")
                if not vid_id:
                    continue
                results.append({
                    "vid_id": vid_id,
                    "title": item.get("title") or "Unknown",
                    "duration": item.get("duration") or "0:00",
                    "channel": (item.get("channel") or {}).get("name") or "Billi Music",
                    "url": item.get("link") or f"https://youtu.be/{vid_id}",
                    "thumbnail": ((item.get("thumbnails") or [{}])[0].get("url") or "").split("?")[0],
                })
        except Exception:
            pass
    if not results:
        single = await _search_yt(query)
        if single and single.get("vid_id"):
            results.append(single)
    return results[:limit]


def _dm_picker_markup(key: int, items: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for idx, item in enumerate(items):
        raw_title = str(item.get("title") or "Unknown").strip()
        short_title = raw_title[:38] + ("…" if len(raw_title) > 38 else "")
        rows.append([
            InlineKeyboardButton(
                text=short_title,
                callback_data=f"dms_{key}_{idx}",
                style="default",
                icon_custom_emoji_id=ICONS["music"],
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text="ᴄʟᴏsᴇ",
            callback_data=f"dms_{key}_close",
            style="danger",
            icon_custom_emoji_id=ICONS["close"],
        )
    ])
    return InlineKeyboardMarkup(rows)


async def _expire_dm_picker(picker_msg: Message, key: int) -> None:
    try:
        await asyncio.sleep(600)
        _dm_pending.pop(key, None)
        try:
            await picker_msg.delete()
        except Exception:
            pass
    except asyncio.CancelledError:
        raise


async def _pulse_draft(chat_id: int, draft_id: int, prefix_html: str) -> None:
    dots = ["...", "....", "..", "..."]
    idx = 0
    try:
        while True:
            ok = await send_message_draft(chat_id, draft_id, f"{prefix_html}{dots[idx % len(dots)]}")
            if not ok and idx == 0:
                break
            idx += 1
            await asyncio.sleep(0.75)
    except asyncio.CancelledError:
        raise


async def _download_thumb(thumb_url: str, key: int) -> Optional[str]:
    if not thumb_url:
        return None
    out_path = os.path.join(_SONG_DL_DIR, f"thumb_{key}.jpg")
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as cli:
            r = await cli.get(thumb_url)
            if r.status_code == 200 and r.content:
                with open(out_path, "wb") as f:
                    f.write(r.content)
                return out_path
    except asyncio.CancelledError:
        raise
    except Exception:
        pass
    return None


@app.on_message(
    filters.private & filters.text & ~BANNED_USERS & ~filters.regex(r"^[/\.\!]"),
    group=5,
)
async def dm_direct_song_msg(client, message: Message):
    """Handle direct song-name messages in bot DM with sendMessageDraft streaming."""
    if not message.from_user or message.from_user.is_bot or message.via_bot:
        return
    query = (message.text or "").strip()
    if len(query) < 2 or len(query) > 120:
        return

    chat_id = message.chat.id
    draft_id = new_draft_id()
    plain_query = query[:50]
    safe_query = html.escape(plain_query)

    # Run YouTube search in parallel with progressive Bot API word-by-word draft streaming.
    search_task = asyncio.create_task(_search_yt_list(query, limit=5))
    _, draft_ok = await stream_draft_words(
        chat_id,
        [
            "Analysing...",
            f"Oh, You want to download {plain_query}...",
        ],
        word_delay=0.14,
        line_pause=0.35,
        hold_end=0.25,
        draft_id=draft_id,
        fallback_client=client,
    )

    items = await search_task
    if not items:
        await message.reply_text(
            f"{_EM['err']} ɴᴏ ʀᴇsᴜʟᴛs ꜰᴏᴜɴᴅ ꜰᴏʀ: <b>{safe_query}</b>",
            disable_web_page_preview=True,
        )
        return

    if draft_ok:
        await send_message_draft(chat_id, draft_id, "Found! Sending options...")
        await asyncio.sleep(0.45)

    key = message.id
    _dm_pending[key] = {
        "owner_id": message.from_user.id,
        "chat_id": chat_id,
        "items": items,
    }
    picker_text = (
        f"┌── ˹ {_EM['audio']} <b><u>ꜰᴏᴜɴᴅ! ᴘɪᴄᴋ ᴀ sᴏɴɢ</u></b> ˼ ──●\n"
        f"┆{_EM['dot']} <b>ǫᴜᴇʀʏ :</b> {safe_query}\n"
        f"┆{_EM['wait']} <i>ᴛʜɪs ᴍᴇssᴀɢᴇ ᴡɪʟʟ ʙᴇ ᴅᴇʟᴇᴛᴇᴅ ɪɴ 10 ᴍɪɴᴜᴛᴇs</i>\n"
        f"└───────────────●"
    )
    picker = await message.reply_text(
        picker_text,
        reply_markup=_dm_picker_markup(key, items),
        disable_web_page_preview=True,
    )
    asyncio.create_task(_expire_dm_picker(picker, key))


@app.on_callback_query(filters.regex(r"^dms_(-?\d+)_(\d+|close)$") & ~BANNED_USERS)
async def dm_song_pick_cb(client, cb: CallbackQuery):
    m = re.match(r"^dms_(-?\d+)_(\d+|close)$", cb.data)
    if not m:
        return await cb.answer()

    key = int(m.group(1))
    action = m.group(2)
    entry = _dm_pending.get(key)

    if action == "close":
        _dm_pending.pop(key, None)
        await cb.answer()
        try:
            await cb.message.delete()
        except Exception:
            pass
        return

    if not entry:
        return await cb.answer("ᴛʜɪs ʟɪsᴛ ᴇxᴘɪʀᴇᴅ — sᴇɴᴅ ᴛʜᴇ sᴏɴɢ ɴᴀᴍᴇ ᴀɢᴀɪɴ.", show_alert=True)

    if cb.from_user.id != entry["owner_id"]:
        return await cb.answer("ᴛʜɪs ɪs ɴᴏᴛ ꜰᴏʀ ʏᴏᴜ.", show_alert=True)

    idx = int(action)
    items = entry.get("items") or []
    if idx < 0 or idx >= len(items):
        return await cb.answer("ɪɴᴠᴀʟɪᴅ sᴇʟᴇᴄᴛɪᴏɴ.", show_alert=True)

    _dm_pending.pop(key, None)
    await cb.answer()
    try:
        await cb.message.delete()
    except Exception:
        pass

    item = items[idx]
    chat_id = entry["chat_id"]
    vid_id = item["vid_id"]
    title = str(item.get("title") or "Unknown")
    performer = str(item.get("channel") or "Billi Music")
    dur_str = str(item.get("duration") or "0:00")
    safe_title = html.escape(title)
    safe_dur = html.escape(dur_str)

    draft_id = new_draft_id()
    pulse_task = asyncio.create_task(
        _pulse_draft(chat_id, draft_id, f"Sending {title[:45]}")
    )

    exp_dur = max(0, time_to_seconds(dur_str))
    file_path = None
    thumb_path = None
    try:
        file_path, thumb_path = await asyncio.gather(
            _download_dm_media(vid_id, "a_best", title=title, expected_dur=exp_dur),
            _download_thumb(item.get("thumbnail") or "", key),
        )
    except asyncio.CancelledError:
        pulse_task.cancel()
        raise
    except Exception:
        file_path = None

    pulse_task.cancel()
    try:
        await pulse_task
    except asyncio.CancelledError:
        pass
    except Exception:
        pass

    if not file_path or not os.path.exists(file_path):
        await client.send_message(
            chat_id,
            f"{_EM['err']} ᴅᴏᴡɴʟᴏᴀᴅ ꜰᴀɪʟᴇᴅ — ᴘʟᴇᴀsᴇ ᴛʀʏ ᴀɢᴀɪɴ.",
            disable_web_page_preview=True,
        )
        return

    file_size_mb = os.path.getsize(file_path) / (1024 * 1024)
    if file_size_mb > 48:
        _cleanup_dm_file(file_path)
        await client.send_message(
            chat_id,
            f"{_EM['err']} ꜰɪʟᴇ ᴛᴏᴏ ʟᴀʀɢᴇ ({file_size_mb:.1f} ᴍʙ &gt; 48 ᴍʙ).",
            disable_web_page_preview=True,
        )
        return

    caption_send = (
        f"{_EM['audio']} <b>{safe_title}</b>\n"
        f"{_EM['dot']} ᴅᴜʀᴀᴛɪᴏɴ: <code>{safe_dur}</code>\n"
        f"{_EM['dot']} ʙʏ: {cb.from_user.mention}"
    )
    try:
        from KHUSHI.utils.downloader import get_media_duration_sec
        actual_dur = await get_media_duration_sec(file_path)
        send_dur = int(round(actual_dur)) if actual_dur > 0 else exp_dur
        await client.send_audio(
            chat_id=chat_id,
            audio=file_path,
            caption=caption_send,
            title=title,
            performer=performer,
            duration=send_dur,
            thumb=thumb_path if thumb_path and os.path.exists(thumb_path) else None,
        )
    except Exception as e:
        await client.send_message(
            chat_id,
            f"{_EM['err']} sᴇɴᴅ ꜰᴀɪʟᴇᴅ: <code>{html.escape(type(e).__name__)}</code>",
            disable_web_page_preview=True,
        )
    finally:
        _cleanup_dm_file(file_path)
        if thumb_path:
            try:
                os.remove(thumb_path)
            except Exception:
                pass
