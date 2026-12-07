import asyncio
import gc
import html
import json
import os
import re
import shlex
import subprocess
from datetime import datetime, timedelta
from typing import Union

import pyrogram.utils as pyrogram_utils


# Pyrogram 2.0.106 rejects newer Telegram -100... peer IDs above its old
# 32-bit channel limit. Treat every Telegram channel-form ID as a channel.
_original_get_peer_type = pyrogram_utils.get_peer_type


def _get_peer_type_compat(peer_id: int) -> str:
    if str(peer_id).startswith("-100"):
        return "channel"
    return _original_get_peer_type(peer_id)


pyrogram_utils.get_peer_type = _get_peer_type_compat

from ntgcalls import TelegramServerError, ConnectionError as NTgConnectionError
from pyrogram.enums import ParseMode
from pyrogram.errors import FloodWait, ChatAdminRequired, ChannelInvalid, ChannelPrivate
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton

# py-tgcalls 2.2.11 imports this legacy Pyrogram error name.
import pyrogram.errors as pyrogram_errors

if not hasattr(pyrogram_errors, "GroupcallForbidden"):
    pyrogram_errors.GroupcallForbidden = pyrogram_errors.GroupCallInvalid

from pytgcalls import PyTgCalls
from pytgcalls.exceptions import NoActiveGroupCall, MTProtoClientNotConnected
from pytgcalls.types import AudioQuality, ChatUpdate, MediaStream, StreamEnded, Update, VideoQuality


_FFMPEG_SUPPORTED_CACHE: dict[str, set[str]] = {}
_FFMPEG_SUPPORTED_LOCKS: dict[str, asyncio.Lock] = {}
_FFMPEG_SAFEGUARDS_INSTALLED = False


def _install_pytgcalls_ffmpeg_safeguards() -> None:
    """Eliminate py-tgcalls 2.2.11 ffmpeg -h spam and zombie ffprobe Timeouts on Python 3.12."""
    global _FFMPEG_SAFEGUARDS_INSTALLED
    if _FFMPEG_SAFEGUARDS_INSTALLED:
        return
    try:
        from pytgcalls import ffmpeg as _ptg_ffmpeg
        from pytgcalls.types.stream import media_stream as _ptg_media_stream
        from pytgcalls.exceptions import (
            ImageSourceFound,
            InvalidVideoProportion,
            LiveStreamFound,
            NoAudioSourceFound,
            NoVideoSourceFound,
        )
        from pytgcalls.types.raw import AudioParameters, VideoParameters
        from ntgcalls import FFmpegError
    except Exception:
        return

    async def _safe_cleanup_commands(
        commands: list[str],
        process_name: str | None = None,
        blacklist: list[str] | None = None,
    ) -> list[str]:
        if not commands:
            return []
        binary = commands[0] if not process_name else process_name
        supported = _FFMPEG_SUPPORTED_CACHE.get(binary)
        if supported is None:
            lock = _FFMPEG_SUPPORTED_LOCKS.setdefault(binary, asyncio.Lock())
            async with lock:
                supported = _FFMPEG_SUPPORTED_CACHE.get(binary)
                if supported is None:
                    proc_res = None
                    try:
                        proc_res = await asyncio.create_subprocess_exec(
                            binary,
                            "-h",
                            "full",
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.PIPE,
                        )
                        stdout, _ = await asyncio.wait_for(proc_res.communicate(), timeout=35)
                        result = stdout.decode("utf-8", errors="replace")
                        parsed = set(re.findall(r"(?m)^ *(-\w+).*?\s+", result))
                        parsed.add("-i")
                        _FFMPEG_SUPPORTED_CACHE[binary] = parsed
                        supported = parsed
                    except FileNotFoundError:
                        raise FFmpegError(f"{commands[0]} not installed")
                    except (asyncio.TimeoutError, TimeoutError, subprocess.TimeoutExpired, json.JSONDecodeError) as err:
                        if proc_res is not None:
                            try:
                                proc_res.kill()
                                await proc_res.wait()
                            except Exception:
                                pass
                        raise TimeoutError(f"{binary} -h full timed out") from err
                    except BaseException:
                        if proc_res is not None:
                            try:
                                proc_res.kill()
                            except Exception:
                                pass
                        raise

        new_commands: list[str] = []
        ignore_next = False
        for v in commands:
            if len(v) > 0:
                if v[0] == "-":
                    ignore_next = v not in supported or (blacklist is not None and v in blacklist)
                if not ignore_next:
                    new_commands.append(v)
                elif v[0] != "-":
                    ignore_next = False
        return new_commands

    async def _safe_check_stream(
        ffmpeg_parameters: str | None,
        path: str,
        stream_parameters: Union[AudioParameters, VideoParameters],
        before_commands: list[str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        try:
            from KHUSHI.utils.stream_hints import get_stream_hint
            hint = get_stream_hint(path)
        except Exception:
            hint = None

        if hint and not hint.get("is_live"):
            if isinstance(stream_parameters, AudioParameters):
                if not hint.get("has_audio", True):
                    raise NoAudioSourceFound(path)
                return
            if isinstance(stream_parameters, VideoParameters):
                w = int(hint.get("width") or 0)
                h = int(hint.get("height") or 0)
                if hint.get("has_video") and w > 0 and h > 0:
                    ratio = float(w) / h
                    new_w = min(w, stream_parameters.width)
                    new_h = int(new_w / ratio)
                    if new_h > stream_parameters.height and stream_parameters.adjust_by_height:
                        new_h = stream_parameters.height
                        new_w = int(new_h * ratio)
                    new_w = new_w - 1 if new_w % 2 else new_w
                    new_h = new_h - 1 if new_h % 2 else new_h
                    stream_parameters.height = max(2, new_h)
                    stream_parameters.width = max(2, new_w)
                    return

        probe_timeout = 12
        cmd = await _safe_cleanup_commands(
            _ptg_ffmpeg.build_command(
                "ffprobe",
                ffmpeg_parameters,
                path,
                stream_parameters,
                before_commands,
                headers,
                False,
            )
        )
        ffprobe = None
        try:
            ffprobe = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError:
            raise FFmpegError("ffprobe not installed")

        try:
            stdout, stderr = await asyncio.wait_for(ffprobe.communicate(), timeout=probe_timeout)
            result = json.loads(stdout.decode("utf-8", errors="replace")) or {}
            stream_list = result.get("streams", [])
            format_content = result.get("format", [])
            if "No such file" in stderr.decode("utf-8", errors="replace"):
                raise FileNotFoundError()
        except (asyncio.TimeoutError, TimeoutError, subprocess.TimeoutExpired) as err:
            if ffprobe is not None:
                try:
                    ffprobe.kill()
                    await ffprobe.wait()
                except Exception:
                    pass
            raise TimeoutError(f"ffprobe timed out after {probe_timeout}s") from err
        except json.JSONDecodeError:
            if ffprobe is not None:
                try:
                    ffprobe.kill()
                    await ffprobe.wait()
                except Exception:
                    pass
            raise
        except BaseException:
            if ffprobe is not None:
                try:
                    ffprobe.kill()
                except Exception:
                    pass
            raise

        have_video = False
        is_image = True
        have_audio = False
        have_valid_video = False
        original_width, original_height = 0, 0

        for stream in stream_list:
            codec_type = stream.get("codec_type", "")
            codec_name = stream.get("codec_name", "")
            if codec_type == "video":
                is_image &= codec_name in ("png", "jpeg", "jpg", "mjpeg")
                have_video = True
                original_width = int(stream.get("width", 0))
                original_height = int(stream.get("height", 0))
                if original_height and original_width:
                    have_valid_video = True
            elif codec_type == "audio":
                have_audio = True

        if isinstance(stream_parameters, VideoParameters):
            if not have_video:
                raise NoVideoSourceFound(path)
            if not have_valid_video:
                raise InvalidVideoProportion("Video proportion not found")

            ratio = float(original_width) / original_height
            new_w = min(original_width, stream_parameters.width)
            new_h = int(new_w / ratio)
            if new_h > stream_parameters.height and stream_parameters.adjust_by_height:
                new_h = stream_parameters.height
                new_w = int(new_h * ratio)
            new_w = new_w - 1 if new_w % 2 else new_w
            new_h = new_h - 1 if new_h % 2 else new_h
            stream_parameters.height = new_h
            stream_parameters.width = new_w
            if is_image:
                stream_parameters.frame_rate = 10
                raise ImageSourceFound(path)

        if isinstance(stream_parameters, AudioParameters) and not have_audio:
            raise NoAudioSourceFound(path)

        if "duration" not in format_content:
            raise LiveStreamFound(path)

    _ptg_ffmpeg.cleanup_commands = _safe_cleanup_commands
    _ptg_ffmpeg.check_stream = _safe_check_stream
    _ptg_media_stream.cleanup_commands = _safe_cleanup_commands
    _ptg_media_stream.check_stream = _safe_check_stream
    _FFMPEG_SAFEGUARDS_INSTALLED = True


async def prewarm_ffmpeg_flags() -> None:
    """Populate ffmpeg/ffprobe -h full cache at startup so the first /play never waits."""
    try:
        from pytgcalls import ffmpeg as _ptg_ffmpeg
        cleanup_fn = getattr(_ptg_ffmpeg, "cleanup_commands", None)
        if cleanup_fn:
            await asyncio.gather(
                cleanup_fn(["ffmpeg", "-i", "in.mp3"]),
                cleanup_fn(["ffprobe", "-i", "in.mp3"]),
                return_exceptions=True,
            )
    except Exception:
        pass


_install_pytgcalls_ffmpeg_safeguards()

import config
from strings import get_string, helpers
from KHUSHI import LOGGER, YouTube, app
from KHUSHI.misc import db
from KHUSHI.utils.cookie_handler import COOKIE_PATH
from KHUSHI.utils.database import (
    add_active_chat,
    add_active_video_chat,
    get_lang,
    get_loop,
    group_assistant,
    is_autoend,
    is_autoplay,
    is_music_playing,
    is_thumb_enabled,
    music_on,
    music_off,
    remove_active_chat,
    remove_active_video_chat,
    set_loop,
)
from KHUSHI.utils.exceptions import AssistantErr, sanitize_error_text
from KHUSHI.utils.formatters import check_duration, seconds_to_min, speed_converter


_BRAND = helpers.BILLI_BRAND
_now_playing_messages: dict[int, object] = {}
_pending_sugg_msgs: dict[int, object] = {}
_now_playing_locks: dict[int, asyncio.Lock] = {}
_AUTOPLAY_SUGGEST_DELAY_SEC = max(5, int(os.getenv("AUTOPLAY_DELAY_SEC", "10")))


def _ui_panel(title: str, rows: list, *, expandable: bool = False) -> str:
    bar_open  = f"┌────── ˹ <b><u>{title}</u></b> ˼ ─── ⏤‌●"
    bar_close = "└──────────────────●"
    body = bar_open + "\n" + "\n".join(f"┆{r}" for r in rows) + "\n" + bar_close
    tag = "blockquote expandable" if expandable else "blockquote"
    return f"<{tag}>{body}</{tag}>"


from KHUSHI.utils.prefetch import trigger_prefetch, cancel_prefetch
from KHUSHI.utils.inline import ICONS, stream_markup, stream_markup_timer, add_to_channel_markup, InlineKeyboardButton as StyledBtn
from KHUSHI.utils.stream.autoclear import auto_clean
from KHUSHI.utils.thumbnails import get_thumb
from KHUSHI.utils.errors import capture_internal_err, send_large_error
from KHUSHI.utils.raw_send import send_msg_invert_preview

# Default static video (first entry of PLAY_VID_URLS) + round-robin rotation.
THUMB_OFF_VIDEO_URL = config.PLAY_VID_URLS[0]


def _branded_status(text: str) -> str:
    return f"<blockquote>{_BRAND}</blockquote>\n<blockquote>{html.escape(str(text))}</blockquote>"


async def _cleanup_chat_ui(chat_id: int, *extra_msgs, include_now_playing: bool = True) -> None:
    """Delete previous bot UI messages (Now Playing, Suggestions, Queue notices, Status) in `chat_id`."""
    from KHUSHI.utils.stream.message_replacer import clear_scope

    targets = list(extra_msgs)
    pending_sugg = _pending_sugg_msgs.pop(chat_id, None)
    if pending_sugg:
        targets.append(pending_sugg)
    if include_now_playing:
        cached_np = _now_playing_messages.pop(chat_id, None)
        if cached_np:
            targets.append(cached_np)

    seen_ids = set()
    for msg in targets:
        if not msg:
            continue
        mid = getattr(msg, "id", None) or id(msg)
        if mid in seen_ids:
            continue
        seen_ids.add(mid)
        try:
            await msg.delete()
        except Exception:
            pass

    await clear_scope(chat_id, "queue_notice", "queue", "status", "sugg")


async def _notify_now_playing(
    chat_id: int,
    caption: str,
    markup,
    photo=None,
    previous_message=None,
) -> object:
    """Delete previous track/suggestion/queue cards and send a fresh Now Playing post via Bot API."""
    from KHUSHI.utils.stream.message_replacer import clear_scope

    branded_caption = (
        f"{caption}\n<blockquote>{_BRAND}</blockquote>"
        if _BRAND and _BRAND not in caption
        else caption
    )
    lock = _now_playing_locks.setdefault(chat_id, asyncio.Lock())
    async with lock:
        await _cleanup_chat_ui(chat_id, previous_message, include_now_playing=True)
        await clear_scope(chat_id, "queue_notice", "queue", "status", "sugg")

        vid_url = config.next_play_video()
        result = None
        try:
            from KHUSHI.utils.draft_stream import edit_bot_api_markup, send_bot_api_message

            sent = await send_bot_api_message(
                chat_id,
                branded_caption,
                markup=markup,
                preview_url=vid_url or None,
                show_above_text=True,
            )
            if sent and sent.get("message_id"):
                class _SentMsgStub:
                    class _ChatRef:
                        def __init__(self, cid: int) -> None:
                            self.id = cid

                    def __init__(self, cid: int, mid: int) -> None:
                        self.id = mid
                        self._cid = cid
                        self.chat = self._ChatRef(cid)

                    async def edit_reply_markup(self, new_markup=None) -> bool:
                        return await edit_bot_api_markup(self._cid, self.id, new_markup)

                    async def delete(self) -> None:
                        try:
                            await app.delete_messages(self._cid, self.id)
                        except Exception:
                            pass

                result = _SentMsgStub(chat_id, sent["message_id"])
        except Exception as _bot_err:
            LOGGER(__name__).debug("[notify] Bot API send failed for chat=%s: %s", chat_id, _bot_err)

        if not result:
            payload = (
                f'<a href="{vid_url}">\u200c</a>{branded_caption}'
                if vid_url
                else branded_caption
            )
            try:
                result = await send_msg_invert_preview(app, chat_id, payload, markup)
                if not result:
                    result = await app.send_message(
                        chat_id,
                        text=branded_caption,
                        reply_markup=markup,
                        parse_mode=ParseMode.HTML,
                        disable_web_page_preview=True,
                    )
            except Exception as e:
                LOGGER(__name__).warning(
                    f"[notify] now-playing message failed for chat={chat_id}: {e}"
                )
                return None

        if result:
            _now_playing_messages[chat_id] = result
        return result

autoend = {}
counter = {}
autoplay_history: dict[int, list] = {}  # per-chat played video IDs history
_empty_vc_since: dict[int, float] = {}
_idle_last_probe: dict[int, float] = {}
_EMPTY_VC_TIMEOUT_SEC = 300  # 5 minutes without listeners -> auto-leave VC

def _get_cdn_headers() -> dict:
    """Return CDN headers that match the current best SmartYTDL client (dynamic)."""
    try:
        from KHUSHI.utils.ytdl_smart import get_cdn_headers as _smart_headers
        return _smart_headers()
    except Exception:
        return {
            "User-Agent": (
                "Mozilla/5.0 (Linux; Android 14; Oculus Quest 3) "
                "AppleWebKit/537.36 (KHTML, like Gecko) OculusBrowser/35.0.0 "
                "VR SamsungBrowser/4.0 Chrome/124.0.6367.118 Mobile Safari/537.36"
            ),
            "Referer": "https://www.youtube.com/",
            "Origin": "https://www.youtube.com",
        }


def _needs_ytdlp(path: str) -> bool:
    """Check if the path needs yt-dlp processing (YouTube URLs only)."""
    if not path:
        return False
    if os.path.exists(path):
        return False  # local file → FFmpeg handles directly
    return "youtube.com" in path or "youtu.be" in path


def _is_cdn_url(path: str) -> bool:
    """Check if the path is a direct CDN/remote URL (not local, not YouTube)."""
    if not path or os.path.exists(path):
        return False
    return path.startswith("http") and not _needs_ytdlp(path)


_CDN_AUDIO_FFMPEG_FLAGS = (
    "-reconnect 1 "
    "-reconnect_streamed 1 "
    "-reconnect_delay_max 5 "
    "-rw_timeout 15000000 "
    "-thread_queue_size 32 "
    "-threads 1 "
    "-filter_threads 1 "
    "-fflags +nobuffer+genpts "
    "-analyzeduration 100000 "
    "-probesize 32768"
)

_CDN_VIDEO_FFMPEG_FLAGS = (
    "-reconnect 1 "
    "-reconnect_streamed 1 "
    "-reconnect_delay_max 5 "
    "-rw_timeout 15000000 "
    "-thread_queue_size 256 "
    "-threads 2 "
    "-fflags +genpts "
    "-analyzeduration 800000 "
    "-probesize 1000000"
)

_CDN_VIDEO_FFMPEG_FLAGS_LOW = (
    "-reconnect 1 "
    "-reconnect_streamed 1 "
    "-reconnect_delay_max 2 "
    "-rw_timeout 6000000 "
    "-thread_queue_size 48 "
    "-threads 1 "
    "-filter_threads 1 "
    "-fflags +nobuffer+genpts "
    "-analyzeduration 400000 "
    "-probesize 262144"
)


def _extract_id_from_url(url: str) -> str | None:
    try:
        from urllib.parse import parse_qs, urlparse
        qs = parse_qs(urlparse(url).query)
        cand = (qs.get("id") or qs.get("v") or [None])[0]
        if cand and re.fullmatch(r"[A-Za-z0-9_-]{11}", cand):
            return cand
    except Exception:
        pass
    return None


async def _materialize_remote_audio(link: str, *, vid_hint: str | None = None, timeout_sec: float = 9.0) -> str:
    """Download non-live remote audio URL completely to local disk with Content-Length & Range-resume guard."""
    if not link or not link.startswith(("http://", "https://")):
        return link
    low = link.lower()
    if ".m3u8" in low or "playlist.m3u8" in low:
        return link

    try:
        from KHUSHI.core.dir import DOWNLOAD_DIR
        from KHUSHI.utils.downloader import file_exists
        import aiohttp

        vid = vid_hint if (vid_hint and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(vid_hint))) else _extract_id_from_url(link)
        if vid:
            existing = file_exists(vid)
            if existing and os.path.isfile(existing) and os.path.getsize(existing) > 8192:
                return existing

        stem = vid or f"cdn_{abs(hash(link))}"
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        headers = _get_cdn_headers() if "googlevideo.com" in link else {"User-Agent": "Mozilla/5.0"}
        max_bytes = 35 * 1024 * 1024

        timeout = aiohttp.ClientTimeout(total=timeout_sec, sock_connect=4.0)
        dest_path = None
        tmp_path = None
        total = 0
        expected_total = 0

        try:
            from KHUSHI.utils.cf_yt_client import get_shared_http_session
            sess = await get_shared_http_session()
            for attempt in range(3):
                req_headers = dict(headers)
                if total > 0:
                    req_headers["Range"] = f"bytes={total}-"
                async with sess.get(link, headers=req_headers, timeout=timeout, allow_redirects=True) as resp:
                    if resp.status not in (200, 206):
                        if attempt == 0:
                            return link
                        break
                    if attempt == 0:
                        ctype = (resp.headers.get("Content-Type") or "").lower()
                        if "mpegurl" in ctype or "text/html" in ctype or "application/json" in ctype:
                            return link
                        ext = "m4a"
                        if "webm" in ctype:
                            ext = "webm"
                        elif "mpeg" in ctype or "mp3" in ctype:
                            ext = "mp3"
                        elif "ogg" in ctype or "opus" in ctype:
                            ext = "ogg"
                        elif "mp4" in ctype or "aac" in ctype:
                            ext = "m4a"
                        dest_path = os.path.join(DOWNLOAD_DIR, f"{stem}.{ext}")
                        tmp_path = f"{dest_path}.part"
                        try:
                            expected_total = int(resp.headers.get("Content-Length") or 0)
                        except (TypeError, ValueError):
                            expected_total = 0
                        if expected_total > max_bytes:
                            return link
                    elif resp.status == 200 and total > 0:
                        total = 0
                        try:
                            expected_total = int(resp.headers.get("Content-Length") or 0)
                        except (TypeError, ValueError):
                            expected_total = 0

                    mode = "ab" if (total > 0 and resp.status == 206) else "wb"
                    with open(tmp_path, mode) as fp:
                        async for chunk in resp.content.iter_chunked(131072):
                            if not chunk:
                                continue
                            total += len(chunk)
                            if total > max_bytes:
                                return link
                            fp.write(chunk)

                if expected_total <= 0 or total >= expected_total:
                    break

            # Never cache an incomplete half-downloaded song
            if expected_total > 0 and total < expected_total:
                LOGGER(__name__).debug(
                    "[PLAY] Remote audio incomplete (%s/%sB), keeping streaming URL",
                    total,
                    expected_total,
                )
                return link

            if tmp_path and dest_path and total > 8192 and os.path.isfile(tmp_path):
                os.replace(tmp_path, dest_path)
                if vid:
                    try:
                        from KHUSHI.utils.url_cache import put_file_path as _pfp
                        asyncio.create_task(_pfp(vid, os.path.abspath(dest_path)))
                    except Exception:
                        pass
                return dest_path
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
    except Exception as _mat_err:
        LOGGER(__name__).debug("[PLAY] Remote audio local cache skipped: %s", _mat_err)
    return link


async def _materialize_remote_video(link: str, *, vid_hint: str | None = None, timeout_sec: float = 18.0) -> str:
    """Download non-live progressive video URL to local disk when small/fast to avoid HTTP pipe stalls."""
    if not link or not link.startswith(("http://", "https://")):
        return link
    low = link.lower()
    if ".m3u8" in low or "playlist.m3u8" in low or "/manifest/" in low:
        return link

    try:
        from KHUSHI.core.dir import DOWNLOAD_DIR
        from KHUSHI.utils.downloader import find_valid_video_file, is_valid_video_file
        import aiohttp

        vid = vid_hint if (vid_hint and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(vid_hint))) else _extract_id_from_url(link)
        if vid:
            existing = find_valid_video_file(vid)
            if existing:
                return existing

        stem = vid or f"cdnv_{abs(hash(link))}"
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        headers = _get_cdn_headers() if "googlevideo.com" in link else {"User-Agent": "Mozilla/5.0"}
        max_bytes = 45 * 1024 * 1024

        from KHUSHI.utils.cf_yt_client import get_shared_http_session
        timeout = aiohttp.ClientTimeout(total=timeout_sec, sock_connect=5.0)
        sess = await get_shared_http_session()
        if True:
            async with sess.get(link, headers=headers, timeout=timeout, allow_redirects=True) as resp:
                if resp.status not in (200, 206):
                    return link
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "mpegurl" in ctype or "text/html" in ctype or "application/json" in ctype or ctype.startswith("audio/"):
                    return link
                try:
                    clen = int(resp.headers.get("Content-Length") or 0)
                    if clen > max_bytes:
                        return link
                except (TypeError, ValueError):
                    pass

                ext = "mp4"
                if "webm" in ctype:
                    ext = "webm"
                elif "matroska" in ctype or "x-mkv" in ctype:
                    ext = "mkv"

                dest_path = os.path.join(DOWNLOAD_DIR, f"{stem}.{ext}")
                tmp_path = f"{dest_path}.part"
                total = 0
                try:
                    with open(tmp_path, "wb") as fp:
                        async for chunk in resp.content.iter_chunked(65536):
                            if not chunk:
                                continue
                            total += len(chunk)
                            if total > max_bytes:
                                return link
                            fp.write(chunk)
                    if total > 8192 and is_valid_video_file(tmp_path):
                        os.replace(tmp_path, dest_path)
                        return dest_path
                finally:
                    if os.path.exists(tmp_path):
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass
    except Exception as _mat_err:
        LOGGER(__name__).debug("[VPLAY] Remote video local cache skipped: %s", _mat_err)
    return link


def dynamic_media_stream(path: str, video: bool = False, ffmpeg_params: str = None) -> MediaStream:
    from KHUSHI.utils.tuning import IS_LOW_RESOURCE

    ytdlp_args = None
    headers = None
    cdn_input_flags = None

    if _needs_ytdlp(path):
        ytdlp_args = "--js-runtimes node"
        if COOKIE_PATH.exists():
            ytdlp_args += f" --cookies {COOKIE_PATH}"
    elif _is_cdn_url(path):
        if "googlevideo.com" in path:
            headers = _get_cdn_headers()
        if video:
            cdn_input_flags = _CDN_VIDEO_FFMPEG_FLAGS_LOW if IS_LOW_RESOURCE else _CDN_VIDEO_FFMPEG_FLAGS
        else:
            cdn_input_flags = _CDN_AUDIO_FFMPEG_FLAGS
    elif IS_LOW_RESOURCE:
        # Cap FFmpeg decoder/encoder threads on Render Free Plan's single shared core (audio AND video)
        low_flags = "-threads 1 -filter_threads 1 -thread_queue_size 32"
        if not ffmpeg_params:
            ffmpeg_params = low_flags
        elif "-threads" not in ffmpeg_params:
            ffmpeg_params = f"{low_flags} {ffmpeg_params}"

    # Merge CDN input flags with any user-supplied seek/speed ffmpeg_params
    if cdn_input_flags:
        merged_ffmpeg = f"{cdn_input_flags} {ffmpeg_params}" if ffmpeg_params else cdn_input_flags
    else:
        merged_ffmpeg = ffmpeg_params or None

    _audio_q = (
        AudioQuality.MEDIUM
        if IS_LOW_RESOURCE
        else AudioQuality.STUDIO
    )
    if IS_LOW_RESOURCE:
        try:
            from pytgcalls.types.raw import VideoParameters
            # 480x270 @ 18fps keeps 16:9 clarity while cutting rawvideo CPU/pipe load >60% on 0.1 vCPU
            _video_q = VideoParameters(480, 270, 18, adjust_by_height=False)
        except Exception:
            _video_q = getattr(VideoQuality, "SD_360p", getattr(VideoQuality, "SD_480p", VideoQuality.HD_720p))
    else:
        _video_q = getattr(VideoQuality, "SD_480p", VideoQuality.HD_720p)

    if video:
        return MediaStream(
            media_path=path,
            audio_parameters=AudioQuality.MEDIUM,
            video_parameters=_video_q,
            audio_flags=MediaStream.Flags.AUTO_DETECT,
            video_flags=MediaStream.Flags.REQUIRED,
            headers=headers,
            ffmpeg_parameters=merged_ffmpeg,
            ytdlp_parameters=ytdlp_args,
        )
    else:
        return MediaStream(
            media_path=path,
            audio_parameters=_audio_q,
            audio_flags=MediaStream.Flags.AUTO_DETECT,
            video_flags=MediaStream.Flags.IGNORE,
            headers=headers,
            ffmpeg_parameters=merged_ffmpeg,
            ytdlp_parameters=ytdlp_args,
        )

# ── Per-chat progress-bar timer tasks ────────────────────────────────────────
_timer_tasks: dict[int, "asyncio.Task"] = {}
_play_locks: dict[int, "asyncio.Lock"] = {}
_joining_locks: dict[int, "asyncio.Lock"] = {}
_chat_stream_gen: dict[int, int] = {}
_joining_calls: set[int] = set()
_stopping_calls: set[int] = set()


def _get_play_lock(chat_id: int) -> "asyncio.Lock":
    lock = _play_locks.get(chat_id)
    if lock is None:
        lock = asyncio.Lock()
        _play_locks[chat_id] = lock
    return lock


def _bump_stream_gen(chat_id: int) -> int:
    gen = _chat_stream_gen.get(chat_id, 0) + 1
    _chat_stream_gen[chat_id] = gen
    return gen

# ── StreamEnded debounce — prevent duplicate and stale stream events ──────────
import time as _time
_stream_ended_ts: dict[int, float] = {}  # chat_id → last stream start/reset time
_last_stream_end_event_ts: dict[int, tuple[int, float]] = {}
_STREAM_START_GUARD = 2.0
_STREAM_END_DEBOUNCE = 2.0


def _is_duplicate_stream_end(chat_id: int, stream_gen: int, now: float) -> bool:
    previous = _last_stream_end_event_ts.get(chat_id)
    if (
        previous
        and previous[0] == stream_gen
        and now - previous[1] < _STREAM_END_DEBOUNCE
    ):
        return True
    _last_stream_end_event_ts[chat_id] = (stream_gen, now)
    return False


def _cancel_progress_timer(chat_id: int) -> None:
    task = _timer_tasks.pop(chat_id, None)
    if task and not task.done():
        task.cancel()


async def _has_decodable_audio(path: str) -> bool:
    if not path:
        return False
    try:
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            return False
    except OSError:
        return False
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            path,
            "-map",
            "0:a:0",
            "-t",
            "0.25",
            "-f",
            "null",
            "-",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        return os.path.splitext(path)[1].lower() in {
            ".m4a",
            ".mp3",
            ".opus",
            ".ogg",
            ".flac",
            ".webm",
        }

    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=10)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return False
    except asyncio.CancelledError:
        proc.kill()
        await proc.communicate()
        raise
    if proc.returncode != 0:
        LOGGER(__name__).warning(
            "[AUTOPLAY] Audio probe rejected %s: %s",
            path,
            stderr.decode(errors="replace")[:200],
        )
        return False
    return True


async def _apply_markup(chat_id: int, mystic, btn) -> bool:
    """Update inline keyboard via Bot API first (preserves styles/icons), fallback to Pyrogram."""
    if not mystic:
        return False
    kb = InlineKeyboardMarkup(btn)
    msg_id = getattr(mystic, "id", None)
    if msg_id:
        try:
            from KHUSHI.utils.draft_stream import edit_bot_api_markup
            if await edit_bot_api_markup(chat_id, msg_id, kb):
                return True
        except Exception:
            pass
    try:
        await mystic.edit_reply_markup(kb)
        return True
    except Exception:
        return False


async def _finalize_mystic(chat_id: int, mystic, dur_str: str = "", completed: bool = False, played: int = 0) -> None:
    """Update an outgoing Now Playing card while keeping its timeline button visible."""
    if not mystic:
        return
    try:
        lang = await get_lang(chat_id)
        _ = get_string(lang)
        ap_on = await is_autoplay(chat_id)
        if dur_str and ":" in str(dur_str):
            pos_str = dur_str if completed else seconds_to_min(max(0, int(played or 0)))
            btn = stream_markup_timer(_, chat_id, pos_str, dur_str, autoplay_on=ap_on)
        else:
            btn = stream_markup(_, chat_id, autoplay_on=ap_on)
        await _apply_markup(chat_id, mystic, btn)
    except Exception:
        pass


async def _run_progress_timer(chat_id: int, expected_gen: int) -> None:
    from KHUSHI.utils.formatters import time_to_seconds as _tts

    TICK = 8
    await asyncio.sleep(5)
    last_tick = _time.monotonic()
    last_ui_update = last_tick
    while True:
        await asyncio.sleep(TICK)
        try:
            if _chat_stream_gen.get(chat_id, 0) != expected_gen:
                break
            check = db.get(chat_id)
            if not check:
                break
            now = _time.monotonic()
            if not await is_music_playing(chat_id):
                last_tick = now
                continue

            mystic = check[0].get("mystic")
            dur_str = str(check[0].get("dur", "0:00") or "0:00")
            full_dur = max(0, _tts(dur_str))
            dur_sec = int(check[0].get("seconds", 0) or 0)
            if dur_sec <= 0 and full_dur > 0:
                dur_sec = max(1, full_dur - 3)
                check[0]["seconds"] = dur_sec
            if dur_sec <= 0:
                # Live stream or unknown duration — do not tick a timeline endlessly.
                break

            speed = float(check[0].get("speed", 1.0) or 1.0)
            dt = max(1.0, now - last_tick)
            last_tick = now
            played = int(round(float(check[0].get("played", 0) or 0) + dt * speed))
            if full_dur > 0:
                played = min(played, full_dur)
            check[0]["played"] = played

            active_n = len(JARVIS.active_calls)
            if active_n <= 10:
                ui_interval = 12
            elif active_n <= 30:
                ui_interval = 24
            elif active_n <= 60:
                ui_interval = 40
            else:
                ui_interval = 60

            if played >= dur_sec:
                if mystic and active_n <= 85:
                    try:
                        lang = await get_lang(chat_id)
                        _ = get_string(lang)
                        ap_on = await is_autoplay(chat_id)
                        done_str = dur_str if full_dur > 0 else seconds_to_min(played)
                        btn = stream_markup_timer(_, chat_id, done_str, done_str, autoplay_on=ap_on)
                        await _apply_markup(chat_id, mystic, btn)
                    except Exception:
                        pass

                # Wait one short tick so normal StreamEnded can transition first;
                # only force play() if this generation is still active and playing.
                await asyncio.sleep(TICK)
                if _chat_stream_gen.get(chat_id, 0) != expected_gen:
                    break
                cur_check = db.get(chat_id)
                if (
                    cur_check
                    and int(cur_check[0].get("played", 0)) >= dur_sec
                    and chat_id in JARVIS.active_calls
                    and await is_music_playing(chat_id)
                ):
                    LOGGER(__name__).warning(
                        f"[Timer] Safety fallback: StreamEnded missed for chat={chat_id}. "
                        f"Forcing play() transition."
                    )
                    try:
                        _asst = await group_assistant(JARVIS, chat_id)
                        await JARVIS.play(_asst, chat_id)
                    except Exception as _sf_err:
                        LOGGER(__name__).error(f"[Timer] Safety fallback failed: {_sf_err}")
                        _bump_stream_gen(chat_id)
                        JARVIS.active_calls.discard(chat_id)
                        try:
                            _asst2 = await group_assistant(JARVIS, chat_id)
                            await _asst2.leave_call(chat_id)
                        except Exception:
                            pass
                        try:
                            await _clear_(chat_id)
                        except Exception:
                            pass
                break

            if not mystic or active_n > 85:
                continue
            if now - last_ui_update < ui_interval:
                continue

            lang = await get_lang(chat_id)
            _ = get_string(lang)
            ap_on = await is_autoplay(chat_id)
            played_min = seconds_to_min(played)
            btn = stream_markup_timer(_, chat_id, played_min, dur_str, autoplay_on=ap_on)
            try:
                if await _apply_markup(chat_id, mystic, btn):
                    last_ui_update = now
            except Exception:
                pass
        except asyncio.CancelledError:
            break
        except Exception:
            pass


def _start_progress_timer(chat_id: int) -> None:
    _cancel_progress_timer(chat_id)
    gen = _bump_stream_gen(chat_id)
    task = asyncio.create_task(_run_progress_timer(chat_id, gen))
    _timer_tasks[chat_id] = task


async def _clear_(chat_id: int) -> None:
    _cancel_progress_timer(chat_id)
    cancel_prefetch(chat_id)
    _empty_vc_since.pop(chat_id, None)
    _idle_last_probe.pop(chat_id, None)
    _stream_ended_ts.pop(chat_id, None)
    _last_stream_end_event_ts.pop(chat_id, None)
    _now_playing_messages.pop(chat_id, None)
    _pending_sugg_msgs.pop(chat_id, None)
    popped = db.pop(chat_id, None)
    db[chat_id] = []
    await music_off(chat_id)
    if popped:
        await auto_clean(popped)
    await remove_active_video_chat(chat_id)
    await remove_active_chat(chat_id)
    await set_loop(chat_id, 0)
    for _lock_map in (_play_locks, _joining_locks, _now_playing_locks):
        _lk = _lock_map.get(chat_id)
        if _lk is not None and not _lk.locked():
            _lock_map.pop(chat_id, None)
    try:
        from KHUSHI.plugins.play import _deliver_locks
        _dlk = _deliver_locks.get(chat_id)
        if _dlk is not None and not _dlk.locked():
            _deliver_locks.pop(chat_id, None)
    except Exception:
        pass
    gc.collect(0)


def _check_connected(assistant) -> bool:
    """Return True if the PyTgCalls assistant's underlying Pyrogram client is connected."""
    try:
        pyrogram_client = getattr(assistant, '_app', None) or getattr(assistant, 'mtproto_client', None)
        if pyrogram_client is not None:
            return getattr(pyrogram_client, 'is_connected', False)
        # No way to check — assume connected
        return True
    except Exception:
        return True


# ── Related song picker (used when queue ends) ────────────────────────────────
_RECO_POOL = {
    "bollywood": [
        "Tum Hi Ho", "Channa Mereya", "Ae Dil Hai Mushkil", "Kesariya Brahmastra",
        "Phir Bhi Tumko Chaahunga", "Bekhayali", "Hawayein", "Pachtaoge",
        "Zaalima", "Tera Ban Jaunga", "Ik Vaari Aa Rockstar", "Kabira",
        "Tujhe Kitna Chahne Lage", "Ve Maahi", "Dil Diyan Gallan",
        "Agar Tum Saath Ho", "Khairiyat", "Hasi Ban Gaye", "Galliyan",
    ],
    "punjabi": [
        "Lahore Guru Randhawa", "Morni Banke", "Kala Chashma", "Proper Patola",
        "Illegal Weapon", "Jatt Da Muqabla", "Backbone", "Coka Sukh E",
        "Ban Ja Rani", "Naah Harrdy Sandhu", "Nach Punjaban", "Lover Diljit",
        "Yeah Baby Garry Sandhu", "Paani Paani Badshah", "Burjkhalifa",
        "Devil Karan Aujla", "Slowly Slowly Guru Randhawa", "Suit Suit",
    ],
    "phonk": [
        "METAMORPHOSIS INTERWORLD", "Murder In My Mind Kordhell", "Close Eyes DVRST",
        "RAVE Dxrk", "SAHARA Hensonn", "GigaChad Theme Phonk", "SCOPIN Kordhell",
        "NEON BLADE MoonDeity", "LOVELY BASTARDS ZWE1HVNDER", "MONTAGEM PR FUNK",
        "SLAY Eternxlkz", "LAND OF FIRE Kordhell", "Override KSLV Noh",
        "WARNING MC ORSEN", "PSYCHO CRUISE ONIMXRU", "VENDETTA MUPP",
    ],
    "english": [
        "Blinding Lights The Weeknd", "Starboy The Weeknd", "Shape of You Ed Sheeran",
        "Stay The Kid LAROI Justin Bieber", "Levitating Dua Lipa",
        "Heat Waves Glass Animals", "Believer Imagine Dragons", "Bones Imagine Dragons",
        "As It Was Harry Styles", "Mockingbird Eminem", "Die With A Smile",
        "Night Changes One Direction", "Lovely Billie Eilish",
    ],
    "edm": [
        "Faded Alan Walker", "Alone Alan Walker", "Wake Me Up Avicii",
        "Levels Avicii", "Titanium David Guetta", "Animals Martin Garrix",
        "Closer The Chainsmokers", "Don't Let Me Down Chainsmokers",
        "Lean On Major Lazer", "Summer Calvin Harris", "Silence Marshmello",
    ],
    "lofi": [
        "Tum Hi Ho Lofi", "Bekhayali Lofi", "Channa Mereya Lofi",
        "Agar Tum Saath Ho Lofi", "Raabta Lofi", "Kesariya Lofi",
        "Night Changes Lofi", "Death Bed Powfu", "Snowfall Oneheart",
    ],
    "hiphop": [
        "DIVINE Mirchi", "Emiway Machayenge", "MC Stan Insaan",
        "Gully Boy Asli Hip Hop", "Sher Aaya Sher", "Azadi Gully Boy",
        "With You AP Dhillon", "Excuses AP Dhillon", "Arjan Vailly Animal",
        "Softly Karan Aujla", "Not Ur Friend Karan Aujla",
    ],
    "sad": [
        "Judaai Atif Aslam", "Jo Bhi Main Rockstar", "Dil Ko Karar Aaya",
        "Woh Lamhe", "Teri Yaad Atif Aslam", "Kya Hua Tera Wada",
        "Phir Mohabbat", "Tera Hone Laga Hoon", "Ae Zindagi Gale Laga Le",
    ],
    "party": [
        "Balam Pichkari", "Sheila Ki Jawani", "Abhi Toh Party Shuru Hui Hai",
        "Kar Gayi Chull", "Nachde Ne Saare", "Gallan Goodiyaan",
        "Genda Phool Badshah", "Alcoholia", "Kamariya Mitron",
    ],
    "romantic": [
        "Pehla Nasha", "Dil Ko Maine Di Kasam", "Tera Zikr", "Hasi Ban Gaye",
        "Kuch Is Tarah Atif Aslam", "Aankhon Mein Teri", "Zindagi Do Pal Ki",
    ],
}

_PHONK_KEYWORDS = {
    "phonk", "funk", "montagem", "krushfunk", "drift", "memphis", "brazilian",
    "automotivo", "kordhell", "interworld", "dvrst", "dxrk", "hensonn", "moondeity",
    "eternxlkz", "kslv", "pharmacist", "hardstyle", "nightcore",
}
_LOFI_KEYWORDS = {"lofi", "lo-fi", "chill", "aesthetic", "reverb", "slowed", "nightfall"}
_EDM_KEYWORDS = {"edm", "house", "techno", "dubstep", "trance", "electro", "electronic", "synthwave"}
_ENGLISH_KEYWORDS = {
    "weeknd", "drake", "eminem", "sheeran", "bieber", "billie", "eilish", "taylor",
    "swift", "ariana", "imagine", "dragons", "coldplay", "dua", "lipa", "bruno", "mars",
    "post", "malone", "travis", "scott", "kendrick", "english", "pop",
}
_HINDI_KEYWORDS = {"tum", "dil", "pyaar", "tera", "mera", "hai", "nahi", "aur", "main",
                   "hum", "kya", "ye", "yeh", "jaan", "zindagi", "aaja", "mere", "tu",
                   "tere", "sun", "aa", "kaho", "mujhe", "meri", "kuch"}
_PUNJABI_KEYWORDS = {"jatt", "punjabi", "ni", "vi", "das", "ik", "oye", "yaar", "pagg",
                     "nachi", "gabru", "bandhe", "kudi", "munda", "wala", "wali", "chandigarh",
                     "aujla", "dhillon", "moosewala", "sidhu", "dosanjh"}
_HIPHOP_KEYWORDS = {"rap", "hip", "hop", "flow", "beat", "bars", "divine", "emiway",
                    "mc", "gully", "drip", "swag", "diss", "seedhe", "maut", "raftaar"}
_PARTY_KEYWORDS = {"party", "dance", "beat", "dj", "remix", "club", "nonstop", "mashup"}
_SAD_KEYWORDS = {"sad", "bekhayali", "judaai", "woh", "rona", "dard", "door", "alvida",
                 "tanha", "tanhai", "bewafa", "bichad"}


import random as _rnd

_RECO_SKIP_BASE_KW = {
    "compilation", "jukebox", "playlist", "nonstop", "non stop",
    "top 10", "top 20", "top 50", "best of", "hits of", "all songs",
    "back to back", "full album", "mashup", "medley", "collection",
    "audio jukebox", "video jukebox", "evergreen", "ringtone",
    "reaction", "explained", "status", "shorts", "1 hour",
    "karaoke", "cover by", "unplugged", "teaser", "trailer", "podcast",
}
_RECO_SKIP_VIBE_KW = {
    "slowed", "reverb", "lofi", "lo-fi", "remix", "instrumental",
    "bgm", "edit", "bass boosted",
}
_RECO_SKIP_KW = _RECO_SKIP_BASE_KW | _RECO_SKIP_VIBE_KW


def _detect_song_genre(title: str) -> str:
    """Infer a broad music genre from a track or query title using NFKC-normalized tokens."""
    import re as _re
    import unicodedata as _ud
    tl = _ud.normalize("NFKC", str(title or "")).lower()
    words = set(_re.findall(r"[a-z0-9]+", tl))
    if (words & _PHONK_KEYWORDS) or "montagem" in tl or "phonk" in tl or "funk" in tl:
        return "phonk"
    if (words & _LOFI_KEYWORDS) or "lo-fi" in tl or "lofi" in tl:
        return "lofi"
    if words & _EDM_KEYWORDS:
        return "edm"
    if words & _PUNJABI_KEYWORDS:
        return "punjabi"
    if words & _HIPHOP_KEYWORDS:
        return "hiphop"
    if words & _PARTY_KEYWORDS:
        return "party"
    if words & _SAD_KEYWORDS:
        return "sad"
    if words & _ENGLISH_KEYWORDS:
        return "english"
    if words & _HINDI_KEYWORDS:
        return "bollywood"
    return "bollywood"


def _pick_related_songs(last_title: str, n: int = 4) -> list:
    """Static fallback pool — used only when YouTube search fails."""
    primary = _detect_song_genre(last_title)
    secondary_map = {
        "phonk": "edm",
        "edm": "phonk",
        "lofi": "romantic",
        "english": "edm",
        "hiphop": "punjabi",
        "punjabi": "bollywood",
    }
    secondary = secondary_map.get(primary, "punjabi" if primary != "punjabi" else "bollywood")
    primary_pool = _RECO_POOL.get(primary, _RECO_POOL["bollywood"])
    secondary_pool = _RECO_POOL.get(secondary, _RECO_POOL["bollywood"])
    pool = primary_pool[:] + _rnd.sample(secondary_pool, min(4, len(secondary_pool)))
    last_low = str(last_title or "").lower()
    pool = [s for s in pool if not last_low or last_low not in s.lower()]
    _rnd.shuffle(pool)
    return pool[:n]


def _clean_song_title(title: str) -> str:
    """Strip noisy bracket/channel suffixes while normalizing Unicode and keeping core track name."""
    import re as _re
    import unicodedata as _ud
    norm = _ud.normalize("NFKC", str(title or ""))
    t = _re.sub(r"[\(\[][^\)\]]{1,60}[\)\]]", " ", norm)
    t = _re.sub(
        r"\b(official\s+(music\s+|lyrical\s+)?video|official\s+audio|lyrical\s+video|full\s+(song|video)|"
        r"4k\s+video|hd\s+video|t-?series|zee\s+music|sony\s+music|yrf|saregama|tips\s+official|"
        r"latest\s+songs?\s*\d{0,4}|new\s+hindi\s+songs?\s*\d{0,4})\b",
        " ",
        t,
        flags=_re.IGNORECASE,
    )
    t = _re.sub(r"\s*[|│•]\s*.*$", "", t)
    t = _re.sub(r"\s{2,}", " ", t).strip(" -–—|:")
    return t or norm.strip()


def _extract_artist(title: str) -> tuple:
    """Extract (clean_title, artist) from common song title patterns."""
    import re as _re
    raw = _clean_song_title(title)
    for sep in [" - ", " – ", " — ", " | ", " I "]:
        if sep in raw:
            parts = raw.split(sep, 1)
            clean = _clean_song_title(parts[0])
            artist_raw = _re.sub(r"[\(\[].+?[\)\]]", " ", parts[1]).strip()
            artist_raw = _re.sub(r"\s*[|│•].*$", "", artist_raw).strip()
            artist_words = [w for w in artist_raw.split() if len(w) > 1]
            artist = " ".join(artist_words[:2]) if len(artist_words) > 2 else " ".join(artist_words)
            return clean, artist
    return _clean_song_title(raw), ""


recent_played_history: dict[int, list[dict]] = {}


def record_recent_play(chat_id: int, vidid: str = "", title: str = "") -> None:
    """Record a played track into the per-chat last-10 song history and 35-song dedupe lists."""
    vid = (vidid or "").strip()
    t = (title or "").strip()
    if not vid and not t:
        return
    if vid in ("telegram", "soundcloud"):
        vid = ""
    stem = _song_norm_key(t)
    hist = recent_played_history.setdefault(chat_id, [])
    hist[:] = [
        item for item in hist
        if not ((vid and item.get("vidid") == vid) or (stem and item.get("stem") == stem))
    ]
    hist.append({"vidid": vid, "title": t, "stem": stem})
    if len(hist) > 10:
        del hist[:-10]

    if vid:
        h = autoplay_history.setdefault(chat_id, [])
        if vid not in h:
            h.append(vid)
            if len(h) > 35:
                h.pop(0)
    if stem:
        th = autoplay_title_history.setdefault(chat_id, [])
        if stem not in th:
            th.append(stem)
            if len(th) > 35:
                th.pop(0)


async def _fetch_reco_songs_from_history(
    chat_id: int,
    fallback_title: str = "",
    fallback_vidid: str = "",
    n: int = 4,
) -> list:
    """Generate diverse suggestions across up to the last 10 previously played songs."""
    hist = list(recent_played_history.get(chat_id) or [])
    seeds: list[tuple[str, str]] = []
    seen_seed_ids: set[str] = set()
    if hist:
        # Pick up to 3 spaced seeds from recent_played_history (latest, mid, earliest of last 10)
        indices = [len(hist) - 1]
        if len(hist) >= 3:
            indices.append(len(hist) // 2)
        if len(hist) >= 2:
            indices.append(0)
        for idx in indices:
            entry = hist[idx]
            sv = (entry.get("vidid") or "").strip()
            st = (entry.get("title") or "").strip()
            key = sv or st.lower()
            if key and key not in seen_seed_ids:
                seen_seed_ids.add(key)
                seeds.append((sv, st))
    if not seeds and (fallback_title or fallback_vidid):
        seeds.append((fallback_vidid, fallback_title))

    if len(seeds) <= 1:
        v0, t0 = seeds[0] if seeds else (fallback_vidid, fallback_title)
        return await _fetch_reco_songs(t0 or fallback_title, v0 or fallback_vidid, n)

    batches = await asyncio.gather(
        *(_fetch_reco_songs(st, sv, max(4, n)) for sv, st in seeds[:3]),
        return_exceptions=True,
    )
    excluded_ids = {fallback_vidid} if fallback_vidid else set()
    excluded_ids.update(h.get("vidid") for h in hist if h.get("vidid"))
    excluded_ids.update(autoplay_history.get(chat_id, []))
    excluded_stems = list(autoplay_title_history.get(chat_id, []))
    for h in hist:
        if h.get("stem") and h["stem"] not in excluded_stems:
            excluded_stems.append(h["stem"])

    merged: list[tuple[str, str]] = []
    max_len = max((len(b) for b in batches if isinstance(b, list)), default=0)
    for idx in range(max_len):
        for batch in batches:
            if not isinstance(batch, list) or idx >= len(batch):
                continue
            vid, disp = batch[idx]
            if vid and vid in excluded_ids:
                continue
            if _is_same_song(disp, excluded_stems):
                continue
            if vid:
                excluded_ids.add(vid)
            st_key = _song_norm_key(disp)
            if st_key:
                excluded_stems.append(st_key)
            merged.append((vid, disp))
            if len(merged) >= n:
                return merged
    return merged or await _fetch_reco_songs(fallback_title, fallback_vidid, n)


def _safe_rp_cb(vid: str, name: str) -> str:
    """Build an `rp:` callback_data string strictly <= 60 UTF-8 bytes (Telegram limit is 64)."""
    prefix = f"rp:{vid}:" if vid else "rp:"
    max_name_bytes = 60 - len(prefix.encode("utf-8"))
    raw = str(name or "").strip()
    out_chars: list[str] = []
    used = 0
    for ch in raw:
        cb_len = len(ch.encode("utf-8"))
        if used + cb_len > max_name_bytes:
            break
        out_chars.append(ch)
        used += cb_len
    return prefix + "".join(out_chars)


async def _send_end_suggestions(
    chat_id: int,
    notify_chat_id: int,
    last_title: str,
    last_vidid: str,
    *,
    autoplay_delay_sec: int = 0,
    previous_message=None,
    precomputed_sugg: list | None = None,
):
    """Delete old player/queue cards, then send suggestions based on the last 10 played songs."""
    try:
        from KHUSHI.utils.draft_stream import send_bot_api_message
        from KHUSHI.utils.stream.message_replacer import register_message

        await _cleanup_chat_ui(chat_id, previous_message, include_now_playing=True)
        if notify_chat_id != chat_id:
            await _cleanup_chat_ui(notify_chat_id, include_now_playing=True)

        try:
            language = await get_lang(chat_id)
            _ = get_string(language)
        except Exception:
            _ = get_string("en")

        try:
            _sugg = list(precomputed_sugg) if precomputed_sugg else await asyncio.wait_for(
                _fetch_reco_songs_from_history(chat_id, last_title, last_vidid, 4),
                timeout=8.0,
            )
        except Exception:
            _sugg = []
        if len(_sugg) < 4:
            seen_d = {str(n).lower() for _, n in _sugg}
            for _fb in _pick_related_songs(last_title or "hindi songs", 4 - len(_sugg)):
                if _fb.lower() not in seen_d:
                    _sugg.append(("", _fb))
                    seen_d.add(_fb.lower())
        if not _sugg:
            return None

        _bot_uname = getattr(app, "username", None) or config.BOT_USERNAME
        _rows = []
        for _vid, _name in _sugg[:4]:
            _lbl = (_name[:35] + "…") if len(_name) > 35 else _name
            _cb = _safe_rp_cb(_vid, _name)
            _rows.append([StyledBtn(
                text=_lbl,
                callback_data=_cb,
                style="default",
                icon_custom_emoji_id=ICONS["music"],
            )])
        _rows.append([
            StyledBtn(
                text="ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴘ",
                url=f"https://t.me/{_bot_uname}?startgroup=true",
                style="primary",
                icon_custom_emoji_id=ICONS["zap"],
            ),
        ])
        _rows.append([
            StyledBtn(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
        ])

        _E_DOT  = '<emoji id="5972072533833289156">🔹</emoji>'
        _E_ZAP  = '<emoji id="6095843123252957701">⚡️</emoji>'
        _E_TIME = '<emoji id="5454415424319931791">⏳</emoji>'
        _hist_count = max(1, len(recent_played_history.get(chat_id) or []))
        _last_short = (last_title[:32] + "…") if len(last_title) > 32 else last_title
        _last_line = f"{_E_DOT} ʟᴀsᴛ ᴘʟᴀʏᴇᴅ : <b>{html.escape(_last_short)}</b>\n" if _last_short else ""
        if autoplay_delay_sec > 0:
            _title_hdr = "ᴜᴘ ɴᴇxᴛ · ᴀᴜᴛᴏᴘʟᴀʏ"
            _sub_line = (
                f"{_E_TIME} ᴀᴜᴛᴏᴘʟᴀʏ ɪɴ <code>{autoplay_delay_sec}s</code> · "
                f"ᴛᴀᴘ ᴀɴʏ sᴏɴɢ ᴛᴏ ᴘʟᴀʏ ɴᴏᴡ\n"
            )
        else:
            _title_hdr = "ǫᴜᴇᴜᴇ ᴇɴᴅᴇᴅ"
            _sub_line = f"{_E_ZAP} <b>ʏᴏᴜ ᴍɪɢʜᴛ ᴀʟsᴏ ʟɪᴋᴇ:</b>\n"

        _end_text = (
            f"<blockquote>"
            f"┌── ˹ {_E_DOT} <b><u>{_title_hdr}</u></b> ˼ ──●\n"
            + (f"┆{_last_line}" if _last_line else "")
            + f"┆{_E_DOT} ʙᴀsᴇᴅ ᴏɴ ʟᴀsᴛ <code>{_hist_count}</code> ᴘʟᴀʏᴇᴅ sᴏɴɢs\n"
            + f"┆{_sub_line}"
            f"└───────────────●"
            f"</blockquote>"
        )

        _sent_sugg = None
        LOGGER(__name__).info(
            "[Suggestion] Sending to chat=%s count=%d delay=%ss",
            notify_chat_id, len(_sugg[:4]), autoplay_delay_sec,
        )
        # Primary: Bot API `sendMessage` (cleanly supports styled buttons & <tg-emoji>)
        try:
            bot_res = await send_bot_api_message(
                notify_chat_id,
                _end_text,
                markup=InlineKeyboardMarkup(_rows),
                preview_url=None,
            )
            if bot_res and bot_res.get("message_id"):
                class _SuggStub:
                    def __init__(self, cid: int, mid: int) -> None:
                        self.id = mid
                        self._cid = cid

                    async def delete(self) -> None:
                        try:
                            await app.delete_messages(self._cid, self.id)
                        except Exception:
                            pass

                _sent_sugg = _SuggStub(notify_chat_id, bot_res["message_id"])
        except Exception as _bot_err:
            LOGGER(__name__).warning(f"[Suggestion] Bot API send failed ({_bot_err!r}), trying Pyrogram fallback")

        if _sent_sugg is None:
            _plain_rows = []
            for _vid2, _name2 in _sugg[:4]:
                _lbl2 = (_name2[:35] + "…") if len(_name2) > 35 else _name2
                _cb2 = _safe_rp_cb(_vid2, _name2)
                _plain_rows.append([InlineKeyboardButton(text=_lbl2, callback_data=_cb2)])
            _plain_rows.append([InlineKeyboardButton(text="ᴀᴅᴅ ᴍᴇ ᴛᴏ ʏᴏᴜʀ ɢʀᴏᴜᴘ", url=f"https://t.me/{app.username}?startgroup=true")])
            _plain_rows.append([InlineKeyboardButton(text=_["CLOSE_BUTTON"], callback_data="close")])
            _plain_text = (
                '<emoji id="5463107823946717464">🎵</emoji> '
                + (f"Autoplay in {autoplay_delay_sec}s!\n" if autoplay_delay_sec > 0 else "Queue Ended!\n")
                + (f"Last: {html.escape(_last_short)}\n\n" if _last_short else "\n")
                + '<emoji id="6095843123252957701">⚡️</emoji> You might also like:'
            )
            try:
                _sent_sugg = await app.send_message(
                    notify_chat_id,
                    text=_plain_text,
                    reply_markup=InlineKeyboardMarkup(_plain_rows),
                    parse_mode=ParseMode.HTML,
                )
            except Exception as _plain_err:
                LOGGER(__name__).warning(f"[Suggestion] plain also failed: {_plain_err!r}")
        if _sent_sugg:
            _pending_sugg_msgs[notify_chat_id] = _sent_sugg
            await register_message(
                notify_chat_id,
                "sugg",
                _sent_sugg,
                auto_delete_sec=120 if autoplay_delay_sec == 0 else 0,
            )
        return _sent_sugg
    except Exception as _sugg_err:
        LOGGER(__name__).warning(f"[Suggestion] Failed completely: {_sugg_err}")
        return None


async def _fetch_reco_songs(last_title: str, last_vidid: str = "", n: int = 4) -> list:
    """Fetch n real related music tracks based on the last played song (Spotify-radio style)."""
    from KHUSHI.utils.formatters import time_to_seconds as _tts

    try:
        seen = {last_vidid} if last_vidid else set()
        seen_stems: list[str] = []
        seed_stem = _song_norm_key(last_title)
        if seed_stem:
            seen_stems.append(seed_stem)
        results = []

        try:
            from KHUSHI.utils.cf_yt_client import CloudflareYouTubeClient
            _cf = CloudflareYouTubeClient()
        except Exception:
            _cf = None

        try:
            from youtubesearchpython.__future__ import VideosSearch
        except Exception:
            VideosSearch = None

        seed_genre = _detect_song_genre(last_title)
        seed_norm = _clean_song_title(last_title).lower()
        allow_vibe_tags = seed_genre in ("phonk", "lofi", "edm", "party") or any(
            v in seed_norm for v in ("slowed", "reverb", "lofi", "lo-fi", "remix", "bass boosted")
        )
        min_dur = 30 if seed_genre in ("phonk", "edm") else 50
        skip_kw = _RECO_SKIP_BASE_KW if allow_vibe_tags else _RECO_SKIP_KW

        def _collect_items(found_items: list):
            import unicodedata as _ud
            for item in found_items:
                vid = item.get("id", "") or item.get("vid_id", "")
                raw_title = item.get("title", "")
                dur_str = item.get("duration") or ""
                dur_sec_val = item.get("duration_sec")
                if not vid or vid in seen or not raw_title or (not dur_str and not dur_sec_val):
                    continue
                tl = _ud.normalize("NFKC", str(raw_title)).lower()
                if any(kw in tl for kw in skip_kw):
                    continue
                if _is_same_song(raw_title, seen_stems):
                    continue
                try:
                    dur_s = int(dur_sec_val) if dur_sec_val else int(_tts(str(dur_str)) or 0)
                except Exception:
                    dur_s = 0
                if dur_s and not (min_dur <= dur_s <= 600):
                    continue
                seen.add(vid)
                item_stem = _song_norm_key(raw_title)
                if item_stem:
                    seen_stems.append(item_stem)
                display = _clean_song_title(raw_title)
                results.append((vid, display[:45]))

        # Primary: true YouTube Music Radio / Mix via Cloudflare Worker /api/related
        if _cf and _cf.is_configured:
            try:
                rel_items = await asyncio.wait_for(
                    _cf.related(last_vidid or last_title, seed_query=last_title, limit=max(16, n * 4)),
                    timeout=7,
                )
                if rel_items:
                    _collect_items(rel_items)
            except Exception:
                pass

        if len(results) < n:
            clean_title, artist = _extract_artist(last_title)
            queries = []
            if artist:
                if seed_genre == "phonk":
                    queries.append(f"{artist} phonk")
                else:
                    queries.append(f"{artist} hit song audio")
                queries.append(f"{artist} best songs")
            if not queries:
                _genre_fallback_q = {
                    "phonk": ["brazilian phonk montagem", "drift phonk hits"],
                    "lofi": ["lofi chill songs", "slowed reverb lofi"],
                    "edm": ["edm electronic dance hits"],
                    "english": ["english pop hits audio"],
                    "hiphop": ["hip hop rap hits audio"],
                    "punjabi": ["punjabi latest hit songs"],
                    "sad": ["sad songs audio"],
                    "party": ["party dance hit songs"],
                    "bollywood": ["bollywood hit songs audio"],
                }
                queries.extend(_genre_fallback_q.get(seed_genre, ["popular music hits audio"]))

            for q in queries:
                if len(results) >= n * 2:
                    break
                found_items = []
                if _cf and _cf.is_configured:
                    try:
                        found_items = await asyncio.wait_for(_cf.search(q, limit=10), timeout=6)
                    except Exception:
                        found_items = []
                if not found_items and VideosSearch is not None:
                    try:
                        res = await asyncio.wait_for(VideosSearch(q, limit=10).next(), timeout=6)
                        found_items = res.get("result") or []
                    except Exception:
                        found_items = []
                _collect_items(found_items)

        if results:
            if len(results) > n:
                top_pool = list(results[:max(n * 2, 10)])
                random.shuffle(top_pool)
                return top_pool[:n]
            return results[:n]
    except Exception as e:
        LOGGER(__name__).warning(f"[Reco] YouTube fetch failed: {e}")

    return [("", s) for s in _pick_related_songs(last_title, n)]


autoplay_title_history: dict[int, list] = {}

_SONG_STOPWORDS = {
    "the", "a", "an", "and", "of", "in", "on", "to", "for", "with", "by", "from",
    "ft", "feat", "featuring", "official", "audio", "video", "lyrical", "lyrics",
    "song", "full", "music", "hd", "4k", "new", "latest", "slowed", "reverb",
    "lofi", "lo", "fi", "remix", "cover", "unplugged", "version", "status", "8d",
}


def _song_norm_key(title: str) -> str:
    """Normalize a song title to a deduplication stem for Autoplay history."""
    import re as _re
    cleaned = _clean_song_title(title or "")
    cleaned = _re.sub(r"\b(ft|feat|featuring)\b.*$", "", cleaned, flags=_re.IGNORECASE)
    words = [
        w for w in _re.findall(r"[a-z0-9]+", cleaned.lower())
        if w not in _SONG_STOPWORDS and len(w) > 1
    ]
    return " ".join(words[:6])


def _is_same_song(candidate_title: str, seen_keys: list) -> bool:
    """Return True if candidate_title refers to a track already in seen_keys."""
    cand_key = _song_norm_key(candidate_title)
    if not cand_key:
        return False
    cand_words = set(cand_key.split())
    for past in seen_keys:
        if not past:
            continue
        if cand_key == past:
            return True
        if len(past) >= 5 and len(cand_key) >= 5 and (past in cand_key or cand_key in past):
            return True
        past_words = set(past.split())
        if cand_words and past_words:
            overlap = len(cand_words & past_words) / min(len(cand_words), len(past_words))
            if overlap >= 0.65:
                return True
    return False


class Call:
    def __init__(self):
        self.one = None
        self.two = None
        self.three = None
        self.four = None
        self.five = None
        self.active_calls: set[int] = set()
        # Store references to underlying Pyrogram clients for client recreation
        self._pyrogram_clients: dict[int, object] = {}
        self._update_handler = None
        self._reconnect_lock = asyncio.Lock()
        self._warmed_peers: set[tuple[int, int]] = set()

    def _assistant_index(self, assistant) -> int | None:
        for idx, attr in ((1, "one"), (2, "two"), (3, "three"), (4, "four"), (5, "five")):
            if getattr(self, attr, None) is assistant:
                return idx
        return None

    async def _ensure_connected(self, assistant, *, force_recreate: bool = False):
        """Ensure both the underlying Pyrogram client and PyTgCalls instance are connected."""
        if assistant is None:
            return None
        async with self._reconnect_lock:
            idx = self._assistant_index(assistant)
            pyro = (
                self._pyrogram_clients.get(idx) if idx else None
            ) or getattr(assistant, "_app", None) or getattr(assistant, "mtproto_client", None)

            if pyro is not None and not getattr(pyro, "is_connected", False):
                LOGGER(__name__).warning(f"[MTProto] Assistant idx={idx or '?'} disconnected — reconnecting Pyrogram client")
                try:
                    if not getattr(pyro, "is_initialized", True):
                        await pyro.start()
                    else:
                        await pyro.connect()
                except ConnectionError:
                    try:
                        await pyro.connect()
                    except Exception as conn_err:
                        LOGGER(__name__).warning(f"[MTProto] pyro.connect failed idx={idx}: {conn_err}")
                except Exception as st_err:
                    if "already" in str(st_err).lower():
                        try:
                            await pyro.connect()
                        except Exception:
                            pass
                    else:
                        LOGGER(__name__).warning(f"[MTProto] pyro reconnect failed idx={idx}: {st_err}")

            need_start = force_recreate or not getattr(assistant, "is_connected", True) or not _check_connected(assistant)
            if not need_start:
                return assistant

            if not force_recreate:
                try:
                    await assistant.start()
                    return assistant
                except Exception as e:
                    if "already" in str(e).lower():
                        return assistant
                    LOGGER(__name__).warning(f"[MTProto] assistant.start() failed idx={idx}: {e}")

            if idx is not None and self._pyrogram_clients.get(idx) is not None:
                fresh = self._recreate_pytgcalls(idx)
                if fresh is not None:
                    if self._update_handler is not None:
                        try:
                            fresh.on_update()(self._update_handler)
                        except Exception:
                            pass
                    try:
                        await fresh.start()
                        LOGGER(__name__).info(f"[MTProto] Recreated and started PyTgCalls idx={idx}")
                        return fresh
                    except Exception as e:
                        if "already" in str(e).lower():
                            return fresh
                        LOGGER(__name__).warning(f"[MTProto] Recreated PyTgCalls start failed idx={idx}: {e}")
            return assistant

    async def _call_with_reconnect(self, assistant, chat_id: int, fn_name: str, *args):
        """Invoke a PyTgCalls control method, reconnecting transparently on MTProtoClientNotConnected."""
        assistant = await self._ensure_connected(assistant)
        try:
            return await getattr(assistant, fn_name)(*args)
        except MTProtoClientNotConnected:
            LOGGER(__name__).warning(f"[MTProto] {fn_name} hit MTProtoClientNotConnected for chat={chat_id} — reconnecting")
            assistant = await self._ensure_connected(assistant, force_recreate=True)
            await asyncio.sleep(0.5)
            try:
                return await getattr(assistant, fn_name)(*args)
            except MTProtoClientNotConnected:
                raise AssistantErr(
                    "ᴀssɪsᴛᴀɴᴛ ᴄᴏɴɴᴇᴄᴛɪᴏɴ ʀᴇsᴇᴛ ꜰᴀɪʟᴇᴅ.\n\n"
                    "ᴘʟᴇᴀsᴇ ᴛʀʏ <code>/play</code> ᴀɢᴀɪɴ ɪɴ ᴀ ꜰᴇᴡ sᴇᴄᴏɴᴅs."
                )

    def setup_clients(self, userbot) -> None:
        """Initialize PyTgCalls using the shared Userbot Pyrogram clients.
        This avoids AUTH_KEY_DUPLICATED by reusing a single connection per session."""
        if userbot.one:
            self._pyrogram_clients[1] = userbot.one
            self.one = PyTgCalls(userbot.one)
        if userbot.two:
            self._pyrogram_clients[2] = userbot.two
            self.two = PyTgCalls(userbot.two)
        if userbot.three:
            self._pyrogram_clients[3] = userbot.three
            self.three = PyTgCalls(userbot.three)
        if userbot.four:
            self._pyrogram_clients[4] = userbot.four
            self.four = PyTgCalls(userbot.four)
        if userbot.five:
            self._pyrogram_clients[5] = userbot.five
            self.five = PyTgCalls(userbot.five)

    def _recreate_pytgcalls(self, index: int) -> object:
        """Recreate a fresh PyTgCalls instance for a given assistant index.
        Used to recover from AUTH_KEY_DUPLICATED which leaves PyTgCalls in bad state."""
        pyrogram_client = self._pyrogram_clients.get(index)
        if pyrogram_client is None:
            return None
        new_client = PyTgCalls(pyrogram_client)
        if index == 1:
            self.one = new_client
        elif index == 2:
            self.two = new_client
        elif index == 3:
            self.three = new_client
        elif index == 4:
            self.four = new_client
        elif index == 5:
            self.five = new_client
        return new_client


    @capture_internal_err
    async def pause_stream(self, chat_id: int) -> None:
        assistant = await group_assistant(self, chat_id)
        await self._call_with_reconnect(assistant, chat_id, "pause", chat_id)

    @capture_internal_err
    async def resume_stream(self, chat_id: int) -> None:
        assistant = await group_assistant(self, chat_id)
        await self._call_with_reconnect(assistant, chat_id, "resume", chat_id)

    @capture_internal_err
    async def mute_stream(self, chat_id: int) -> None:
        assistant = await group_assistant(self, chat_id)
        await self._call_with_reconnect(assistant, chat_id, "mute", chat_id)

    @capture_internal_err
    async def unmute_stream(self, chat_id: int) -> None:
        assistant = await group_assistant(self, chat_id)
        await self._call_with_reconnect(assistant, chat_id, "unmute", chat_id)

    async def _force_leave_vc(self, assistant, chat_id: int) -> None:
        """Reliably leave VC (falling back to close=True) so the assistant never remains ghosted."""
        self.active_calls.discard(chat_id)
        if not assistant:
            return
        try:
            await asyncio.wait_for(assistant.leave_call(chat_id), timeout=8)
            return
        except NoActiveGroupCall:
            return
        except Exception as leave_err:
            LOGGER(__name__).debug("[VC] leave_call(%s) retry close=True: %s", chat_id, leave_err)
        try:
            await asyncio.wait_for(assistant.leave_call(chat_id, close=True), timeout=5)
        except Exception:
            pass

    @capture_internal_err
    async def stop_stream(self, chat_id: int) -> None:
        if chat_id in _stopping_calls:
            return
        _stopping_calls.add(chat_id)
        try:
            cur = db.get(chat_id) or []
            old_mystic = cur[0].get("mystic") if cur and isinstance(cur[0], dict) else None
            notify_cid = cur[0].get("chat_id", chat_id) if cur and isinstance(cur[0], dict) else chat_id
            _bump_stream_gen(chat_id)
            self.active_calls.discard(chat_id)
            await _clear_(chat_id)
            async with _get_play_lock(chat_id):
                try:
                    assistant = await group_assistant(self, chat_id)
                    await self._force_leave_vc(assistant, chat_id)
                except AssistantErr:
                    LOGGER(__name__).debug(
                        "[STOP] No assistant available to leave chat=%s", chat_id
                    )
                except Exception as e:
                    LOGGER(__name__).warning(
                        "[STOP] Assistant leave failed for chat=%s: %s", chat_id, e
                    )
            await _cleanup_chat_ui(chat_id, old_mystic, include_now_playing=True)
            if notify_cid != chat_id:
                await _cleanup_chat_ui(notify_cid, include_now_playing=True)
        finally:
            _stopping_calls.discard(chat_id)

    @capture_internal_err
    async def stop_or_autoplay(self, chat_id: int, last_song: dict, *, from_skip: bool = False) -> None:
        """Called after skip when queue is empty.
        If autoplay is ON → trigger autoplay immediately using last played song as context.
        If autoplay is OFF (or no playable candidate) → leave VC and post suggestions.
        """
        from KHUSHI.utils.database import is_autoplay
        if await is_autoplay(chat_id):
            if db.get(chat_id):
                assistant = await group_assistant(self, chat_id)
                return await self.play(assistant, chat_id, from_skip=from_skip, allow_cold=True)
            if last_song:
                await set_loop(chat_id, 0)
                seed_item = dict(last_song)
                seed_item["_ap_seed"] = True
                seed_item["_ap_from_skip"] = bool(from_skip)
                db[chat_id] = [seed_item]
                assistant = await group_assistant(self, chat_id)
                return await self.play(assistant, chat_id, from_skip=from_skip, allow_cold=True)
        await self.stop_stream(chat_id)
        try:
            last_title = (last_song or {}).get("title") if isinstance(last_song, dict) else ""
            last_vidid = (last_song or {}).get("vidid") if isinstance(last_song, dict) else ""
            notify_cid = (last_song or {}).get("chat_id", chat_id) if isinstance(last_song, dict) else chat_id
            prev_msg = (last_song or {}).get("mystic") if isinstance(last_song, dict) else None
            await _send_end_suggestions(
                chat_id,
                notify_cid,
                last_title,
                last_vidid,
                autoplay_delay_sec=0,
                previous_message=prev_msg,
            )
        except Exception as _ar_err:
            LOGGER(__name__).debug(f"[QueueEnd] suggestions skipped: {_ar_err}")

    @capture_internal_err
    async def force_stop_stream(self, chat_id: int) -> None:
        _cancel_progress_timer(chat_id)
        _bump_stream_gen(chat_id)
        _stream_ended_ts[chat_id] = _time.monotonic()
        async with _get_play_lock(chat_id):
            try:
                assistant = await group_assistant(self, chat_id)
            except AssistantErr:
                assistant = None

            old_mystic = None
            check = db.get(chat_id)
            if check:
                old_mystic = check[0].get("mystic")
            cancel_prefetch(chat_id)
            db[chat_id] = []
            await remove_active_video_chat(chat_id)
            await remove_active_chat(chat_id)
            # Keep the assistant in the call so force-play can replace the stream.
            if assistant and chat_id in self.active_calls:
                try:
                    await assistant.pause(chat_id)
                except Exception:
                    pass
            await _finalize_mystic(chat_id, old_mystic, completed=False)


    @capture_internal_err
    async def skip_stream(self, chat_id: int, link: str, video: Union[bool, str] = None, image: Union[bool, str] = None) -> None:
        if chat_id not in self.active_calls:
            raise AssistantErr("There is no active voice-chat stream to skip.")
        skip_gen = _chat_stream_gen.get(chat_id, 0)
        _cancel_progress_timer(chat_id)
        assistant = await group_assistant(self, chat_id)
        if link and link.startswith("live_"):
            vidid = link[5:]
            n, live_url = await YouTube.video(vidid, True)
            if n == 0 or not live_url:
                raise AssistantErr(f"Could not resolve live stream for vid={vidid}. Try /play again.")
            link = live_url
        if link and str(link).startswith("http"):
            # Stream remote HTTP URL directly (<1s startup); check only fast local disk hit
            _skip_vid = (
                str(db[chat_id][0].get("vidid"))
                if (db.get(chat_id) and db[chat_id][0].get("vidid"))
                else _extract_id_from_url(link)
            )
            if _skip_vid:
                if video:
                    from KHUSHI.utils.downloader import find_valid_video_file
                    _local_v = find_valid_video_file(_skip_vid)
                    if _local_v:
                        link = _local_v
                else:
                    from KHUSHI.utils.downloader import file_exists
                    _local_a = file_exists(_skip_vid)
                    if _local_a:
                        link = _local_a
        # "vid_VIDEOID" is a queue placeholder — resolve to a real path/URL before streaming
        elif link and link.startswith("vid_"):
            vidid = link[4:]
            from KHUSHI.utils.downloader import fast_get_stream
            resolved = await fast_get_stream(vidid, video=bool(video))
            if resolved:
                link = resolved
                if db.get(chat_id) and db[chat_id][0].get("vidid") == vidid:
                    db[chat_id][0]["file"] = resolved
            else:
                raise AssistantErr(f"Could not resolve stream for vid={vidid}. Try /play again.")
        elif link and not link.startswith(("http://", "https://")) and not os.path.exists(link):
            raise AssistantErr("Stream file not found. Try /play again.")
        if video and link and not str(link).startswith(("http://", "https://")):
            from KHUSHI.utils.downloader import is_valid_video_file
            if not is_valid_video_file(link):
                raise AssistantErr("Invalid video file (missing video stream). Try /vplay again.")
        stream = dynamic_media_stream(path=link, video=bool(video))
        assistant = await self._ensure_connected(assistant)
        if (
            chat_id not in self.active_calls
            or _chat_stream_gen.get(chat_id, 0) != skip_gen
        ):
            return
        async with _get_play_lock(chat_id):
            if (
                chat_id not in self.active_calls
                or _chat_stream_gen.get(chat_id, 0) != skip_gen
            ):
                return
            skip_gen = _bump_stream_gen(chat_id)
            _cancel_progress_timer(chat_id)
            _stream_ended_ts[chat_id] = _time.monotonic()
            try:
                await assistant.play(chat_id, stream)
            except MTProtoClientNotConnected:
                assistant = await self._ensure_connected(assistant, force_recreate=True)
                await asyncio.sleep(0.5)
                if (
                    chat_id not in self.active_calls
                    or _chat_stream_gen.get(chat_id, 0) != skip_gen
                ):
                    return
                _stream_ended_ts[chat_id] = _time.monotonic()
                await assistant.play(chat_id, stream)
            except Exception:
                if (
                    chat_id not in self.active_calls
                    or _chat_stream_gen.get(chat_id, 0) != skip_gen
                ):
                    return
                # If a cached/prefetched HTTP URL expired, resolve a fresh URL once.
                if link and link.startswith("http") and db.get(chat_id):
                    _cur_vid = db[chat_id][0].get("vidid")
                    if _cur_vid and _cur_vid not in ("telegram", "soundcloud"):
                        from KHUSHI.utils.downloader import fast_get_stream, invalidate_cached_stream
                        await invalidate_cached_stream(_cur_vid)
                        if (
                            chat_id not in self.active_calls
                            or _chat_stream_gen.get(chat_id, 0) != skip_gen
                        ):
                            return
                        fresh = await fast_get_stream(_cur_vid, video=bool(video))
                        if not fresh:
                            raise
                        link = fresh
                        stream = dynamic_media_stream(path=link, video=bool(video))
                        db[chat_id][0]["file"] = link
                        _stream_ended_ts[chat_id] = _time.monotonic()
                        await assistant.play(chat_id, stream)
                    else:
                        raise
                else:
                    raise
            if (
                chat_id not in self.active_calls
                or _chat_stream_gen.get(chat_id, 0) != skip_gen
            ):
                return
            if db.get(chat_id):
                db[chat_id][0]["played"] = 0
            _start_progress_timer(chat_id)

    @capture_internal_err
    async def vc_users(self, chat_id: int) -> list:
        assistant = await group_assistant(self, chat_id)
        participants = await assistant.get_participants(chat_id)
        return [p.user_id for p in participants if not p.is_muted]

    @capture_internal_err
    async def seek_stream(
        self,
        chat_id: int,
        file_path: str,
        to_seek: str,
        duration: str,
        mode: str,
        expected_generation: int | None = None,
    ) -> None:
        seek_gen = (
            _chat_stream_gen.get(chat_id, 0)
            if expected_generation is None
            else expected_generation
        )
        assistant = await group_assistant(self, chat_id)
        if (
            chat_id not in self.active_calls
            or _chat_stream_gen.get(chat_id, 0) != seek_gen
        ):
            return
        # Resolve "vid_VIDEOID" placeholder to a real path/URL before seeking
        if file_path and file_path.startswith("vid_"):
            vidid = file_path[4:]
            from KHUSHI.utils.downloader import fast_get_stream
            resolved = await fast_get_stream(vidid)
            if resolved:
                file_path = resolved
            else:
                raise AssistantErr(f"Could not resolve stream for seek vid={vidid}.")
        elif file_path and not file_path.startswith(("http://", "https://")) and not os.path.exists(file_path):
            raise AssistantErr("Stream file no longer exists. Cannot seek.")
        if (
            chat_id not in self.active_calls
            or _chat_stream_gen.get(chat_id, 0) != seek_gen
        ):
            return
        ffmpeg_params = f"-ss {to_seek} -to {duration}"
        is_video = mode == "video"
        stream = dynamic_media_stream(path=file_path, video=is_video, ffmpeg_params=ffmpeg_params)
        # Reset debounce timestamp so the StreamEnded fired by seek doesn't
        # trigger play() and incorrectly pop the current song from queue.
        async with _get_play_lock(chat_id):
            if (
                chat_id not in self.active_calls
                or _chat_stream_gen.get(chat_id, 0) != seek_gen
            ):
                return
            _stream_ended_ts[chat_id] = _time.monotonic()
            await self._call_with_reconnect(assistant, chat_id, "play", chat_id, stream)

    @capture_internal_err
    async def speedup_stream(self, chat_id: int, file_path: str, speed: float, playing: list) -> None:
        if not isinstance(playing, list) or not playing or not isinstance(playing[0], dict):
            raise AssistantErr("Invalid stream info for speedup.")
        speed_gen = _chat_stream_gen.get(chat_id, 0)

        assistant = await group_assistant(self, chat_id)
        is_video = playing[0].get("streamtype") == "video"

        if file_path and file_path.startswith("vid_"):
            vidid = file_path[4:]
            from KHUSHI.utils.downloader import fast_get_stream
            resolved = await fast_get_stream(vidid, video=is_video)
            if not resolved:
                raise AssistantErr(f"Could not resolve stream for speedup vid={vidid}.")
            file_path = resolved
        elif file_path and not file_path.startswith(("http://", "https://")) and not os.path.exists(file_path):
            raise AssistantErr("Stream file no longer exists. Cannot change speed.")

        spd = float(speed)
        if abs(spd - 1.0) < 0.05:
            out = file_path
            dur = int(playing[0].get("old_second") or playing[0].get("seconds") or 0)
            if not dur and not file_path.startswith(("http://", "https://")):
                dur = int(await asyncio.get_running_loop().run_in_executor(None, check_duration, file_path) or 0)
        else:
            safe_name = os.path.basename(file_path.split("?", 1)[0]) or f"{chat_id}.m4a"
            if not safe_name.endswith((".mp4", ".mkv", ".webm", ".m4a", ".mp3", ".ogg", ".opus", ".aac", ".wav")):
                safe_name = f"{chat_id}_{abs(hash(file_path))}.{'mp4' if is_video else 'm4a'}"
            chatdir = os.path.join("playback", str(spd))
            os.makedirs(chatdir, exist_ok=True)
            out = os.path.join(chatdir, safe_name)

            if not os.path.exists(out):
                rem = spd
                atempo_parts = []
                while rem > 2.0:
                    atempo_parts.append("atempo=2.0")
                    rem /= 2.0
                atempo_parts.append(f"atempo={rem:.4g}")
                atempo_filter = ",".join(atempo_parts)

                if is_video:
                    vs = f"{1.0 / spd:.6f}"
                    cmd = [
                        "ffmpeg", "-y", "-i", file_path,
                        "-filter:v", f"setpts={vs}*PTS",
                        "-filter:a", atempo_filter,
                        out,
                    ]
                else:
                    cmd = [
                        "ffmpeg", "-y", "-i", file_path,
                        "-vn", "-filter:a", atempo_filter,
                        out,
                    ]
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await proc.communicate()
                if proc.returncode != 0 or not os.path.exists(out):
                    raise AssistantErr(f"Speed conversion failed ({proc.returncode}).")

            dur = int(await asyncio.get_running_loop().run_in_executor(None, check_duration, out) or 0)

        if (
            chat_id not in self.active_calls
            or _chat_stream_gen.get(chat_id, 0) != speed_gen
        ):
            return
        played, con_seconds = speed_converter(playing[0].get("played", 0), spd)
        duration_min = seconds_to_min(dur) if dur else str(playing[0].get("dur", "0:00"))
        ffmpeg_params = f"-ss {played} -to {duration_min}" if dur else f"-ss {played}"
        stream = dynamic_media_stream(path=out, video=is_video, ffmpeg_params=ffmpeg_params)

        async with _get_play_lock(chat_id):
            if (
                chat_id not in self.active_calls
                or _chat_stream_gen.get(chat_id, 0) != speed_gen
            ):
                return
            if chat_id not in db or not db[chat_id] or (
                db[chat_id][0].get("file") != playing[0].get("file")
                and db[chat_id][0].get("file") != file_path
            ):
                raise AssistantErr("Stream mismatch during speedup.")

            _stream_ended_ts[chat_id] = _time.monotonic()
            await self._call_with_reconnect(assistant, chat_id, "play", chat_id, stream)
            if (
                chat_id not in self.active_calls
                or _chat_stream_gen.get(chat_id, 0) != speed_gen
            ):
                return
            db[chat_id][0].update({
                "played": con_seconds,
                "dur": duration_min,
                "seconds": dur,
                "speed_path": out,
                "speed": spd,
                "old_dur": db[chat_id][0].get("old_dur") or db[chat_id][0].get("dur"),
                "old_second": db[chat_id][0].get("old_second") or db[chat_id][0].get("seconds"),
            })


    async def _create_vc_via_bot(self, chat_id: int) -> None:
        """Start a Voice Chat using the bot account when the assistant cannot."""
        import random as _random
        from pyrogram.raw import functions as _rf

        peer = await app.resolve_peer(chat_id)
        await app.invoke(
            _rf.phone.CreateGroupCall(
                peer=peer,
                random_id=_random.randint(10000, 9999999),
            )
        )

    async def _resolve_raw_assistant(self, assistant, chat_id: int):
        """Return (assistant_index, raw_pyrogram_client, assistant_user_id, username_or_none)."""
        idx = self._assistant_index(assistant)
        raw_client = self._pyrogram_clients.get(idx) if idx else None
        if raw_client is None:
            try:
                from KHUSHI.utils.database import get_assistant_number, get_client as _get_client_rec
                num = await get_assistant_number(chat_id)
                if num:
                    idx = idx or int(num)
                    raw_client = await _get_client_rec(num)
            except Exception:
                pass
        if raw_client is None:
            raw_client = getattr(assistant, "_app", None) or getattr(assistant, "mtproto_client", None)
        asst_id = getattr(raw_client, "id", None) if raw_client else None
        asst_uname = getattr(raw_client, "username", None) if raw_client else None
        if raw_client and (not asst_id or asst_uname is None):
            try:
                me = await raw_client.get_me()
                asst_id = getattr(me, "id", asst_id)
                asst_uname = getattr(me, "username", asst_uname)
            except Exception:
                pass
        return idx, raw_client, asst_id, asst_uname

    async def _populate_peer_from_invite(self, raw_client, chat_id: int, invite_link: str) -> bool:
        """Populate assistant's own per-account access_hash via CheckChatInvite."""
        if not raw_client or not invite_link:
            return False
        inv_hash = invite_link.rstrip("/").rsplit("/", 1)[-1].lstrip("+")
        try:
            from pyrogram.raw import functions as _rf_inv
            from pyrogram.raw.types import ChatInviteAlready as _CIA

            chk = await raw_client.invoke(_rf_inv.messages.CheckChatInvite(hash=inv_hash))
            if isinstance(chk, _CIA) and getattr(chk, "chat", None):
                ch = chk.chat
                ah = int(getattr(ch, "access_hash", 0) or 0)
                pt = "supergroup" if getattr(ch, "megagroup", False) else "channel"
                for peer_tuple in (
                    (int(chat_id), ah, pt, getattr(ch, "username", None), None),
                    (int(chat_id), ah, pt, None),
                ):
                    try:
                        await raw_client.storage.update_peers([peer_tuple])
                        return True
                    except (TypeError, ValueError):
                        continue
        except Exception as err:
            LOGGER(__name__).debug(f"[PLAY] CheckChatInvite skipped for chat={chat_id}: {err}")
        return False

    async def _recover_assistant_and_play(
        self,
        assistant,
        chat_id: int,
        stream,
        join_gen: int,
        play_timeout: float,
        err_kind: str,
    ) -> bool:
        """Recover assistant membership/peer cache (unban, add/join, peer warm, bot VC create) and play."""
        for k in [k for k in self._warmed_peers if k[1] == int(chat_id)]:
            self._warmed_peers.discard(k)
        try:
            if hasattr(assistant, "_cache_user_peer"):
                assistant._cache_user_peer.pop(chat_id, None)
            if hasattr(assistant, "_wait_connect"):
                assistant._wait_connect.pop(chat_id, None)
        except Exception:
            pass

        idx, raw_client, asst_id, asst_uname = await self._resolve_raw_assistant(assistant, chat_id)
        asst_tag = f"@{asst_uname}" if asst_uname else (f"<code>{asst_id}</code>" if asst_id else "Assistant")

        chat_obj = None
        try:
            chat_obj = await app.get_chat(chat_id)
        except Exception as bot_err:
            LOGGER(__name__).debug(f"[PLAY] Bot get_chat failed during {err_kind} recovery: {bot_err}")

        # 1. Inspect real membership status using bot
        from pyrogram.enums import ChatMemberStatus as _CMS
        member_status = None
        restricted_member = False
        if asst_id:
            try:
                mbr = await app.get_chat_member(chat_id, asst_id)
                member_status = mbr.status
                restricted_member = bool(getattr(mbr, "is_member", True))
            except Exception:
                member_status = None

        # 2. Auto-unban if assistant was banned
        unban_blocked = False
        if member_status == _CMS.BANNED:
            try:
                await app.unban_chat_member(chat_id, asst_id)
                member_status = _CMS.LEFT
                LOGGER(__name__).info(f"[PLAY] Auto-unbanned assistant {asst_tag} in chat={chat_id}")
            except Exception as unban_err:
                LOGGER(__name__).warning(f"[PLAY] Auto-unban failed in chat={chat_id}: {unban_err}")
                unban_blocked = True

        if unban_blocked:
            raise AssistantErr(
                _ui_panel("ᴀssɪsᴛᴀɴᴛ ʙᴀɴɴᴇᴅ", [
                    f"" '<emoji id="5040042498634810056">❌</emoji>' f" <b>ᴀssɪsᴛᴀɴᴛ ({asst_tag}) ɪs ʙᴀɴɴᴇᴅ ɪɴ ᴛʜɪs ɢʀᴏᴜᴘ.</b>",
                    f"" '<emoji id="5972072533833289156">🔹</emoji>' f" ᴘʟᴇᴀsᴇ <b>ᴜɴʙᴀɴ</b> {asst_tag} ᴀɴᴅ ᴛʀʏ <code>/play</code> ᴀɢᴀɪɴ.",
                ])
            )

        already_member = (
            member_status in (_CMS.MEMBER, _CMS.ADMINISTRATOR, _CMS.OWNER)
            or (member_status == _CMS.RESTRICTED and restricted_member)
        )
        uname = getattr(chat_obj, "username", None) if chat_obj else None

        # 3. Ensure assistant is actually in the group if not already a member
        joined_now = False
        if not already_member and raw_client and asst_id:
            # 3a. Try direct add_chat_members via bot
            try:
                await app.add_chat_members(chat_id, asst_id)
                already_member = True
                joined_now = True
                LOGGER(__name__).info(f"[PLAY] Added assistant {asst_tag} via add_chat_members in chat={chat_id}")
            except Exception as add_err:
                err_up = str(add_err).upper()
                if "ALREADY" in err_up or type(add_err).__name__ == "UserAlreadyParticipant":
                    already_member = True
                else:
                    LOGGER(__name__).debug(f"[PLAY] add_chat_members skipped for chat={chat_id}: {add_err}")

            # 3b. Public group username join
            if not already_member and uname:
                try:
                    await raw_client.join_chat(uname)
                    already_member = True
                    joined_now = True
                    LOGGER(__name__).info(f"[PLAY] Assistant joined @{uname} directly")
                except Exception as ujoin_err:
                    err_up = str(ujoin_err).upper()
                    if "ALREADY" in err_up or type(ujoin_err).__name__ == "UserAlreadyParticipant":
                        already_member = True
                    elif "REQUEST" in err_up or type(ujoin_err).__name__ == "InviteRequestSent":
                        try:
                            await app.approve_chat_join_request(chat_id, asst_id)
                            already_member = True
                            joined_now = True
                        except Exception:
                            pass
                    else:
                        LOGGER(__name__).debug(f"[PLAY] join_chat(@{uname}) failed: {ujoin_err}")

            # 3c. Private group invite-link join (+ auto-approve if join requests are enabled)
            if not already_member:
                inv_link = None
                try:
                    inv_obj = await app.create_chat_invite_link(chat_id, creates_join_request=False)
                    inv_link = getattr(inv_obj, "invite_link", None)
                except Exception:
                    inv_link = getattr(chat_obj, "invite_link", None) if chat_obj else None
                    if not inv_link:
                        try:
                            inv_link = await app.export_chat_invite_link(chat_id)
                        except Exception:
                            inv_link = None

                if inv_link:
                    try:
                        await raw_client.join_chat(inv_link)
                        already_member = True
                        joined_now = True
                        LOGGER(__name__).info(f"[PLAY] Assistant joined chat={chat_id} via invite link")
                    except Exception as jc_err:
                        err_up = str(jc_err).upper()
                        if "ALREADY" in err_up or type(jc_err).__name__ == "UserAlreadyParticipant":
                            already_member = True
                        elif "REQUEST" in err_up or type(jc_err).__name__ == "InviteRequestSent":
                            try:
                                await app.approve_chat_join_request(chat_id, asst_id)
                                already_member = True
                                joined_now = True
                            except Exception as app_err:
                                LOGGER(__name__).warning(f"[PLAY] approve_chat_join_request failed: {app_err}")
                        else:
                            # Fallback to raw messages.ImportChatInvite if join_chat rejected the URL format
                            inv_hash = inv_link.rstrip("/").rsplit("/", 1)[-1].lstrip("+")
                            try:
                                from pyrogram.raw import functions as _rf_imp
                                await raw_client.invoke(_rf_imp.messages.ImportChatInvite(hash=inv_hash))
                                already_member = True
                                joined_now = True
                                LOGGER(__name__).info(f"[PLAY] Assistant joined chat={chat_id} via ImportChatInvite")
                            except Exception as imp_err:
                                imp_up = str(imp_err).upper()
                                if "ALREADY" in imp_up or type(imp_err).__name__ == "UserAlreadyParticipant":
                                    already_member = True
                                elif "REQUEST" in imp_up or type(imp_err).__name__ == "InviteRequestSent":
                                    try:
                                        await app.approve_chat_join_request(chat_id, asst_id)
                                        already_member = True
                                        joined_now = True
                                    except Exception:
                                        pass
                                else:
                                    LOGGER(__name__).warning(f"[PLAY] Invite join failed for chat={chat_id}: {imp_err}")

        if joined_now:
            await asyncio.sleep(0.8)

        # 4. Warm assistant's own per-account peer cache (required before assistant.play)
        if raw_client:
            peer_ok = False
            if uname:
                try:
                    await raw_client.get_chat(uname)
                    peer_ok = True
                except Exception:
                    pass
            if not peer_ok:
                inv_hint = getattr(chat_obj, "invite_link", None) if chat_obj else None
                if not inv_hint:
                    try:
                        inv_obj2 = await app.create_chat_invite_link(chat_id, creates_join_request=False)
                        inv_hint = getattr(inv_obj2, "invite_link", None)
                    except Exception:
                        inv_hint = None
                if inv_hint:
                    peer_ok = await self._populate_peer_from_invite(raw_client, chat_id, inv_hint)
            if not peer_ok:
                try:
                    await raw_client.get_chat(chat_id)
                    peer_ok = True
                except Exception:
                    pass
            if not peer_ok:
                try:
                    from pyrogram.raw import functions as _rfu
                    try:
                        await raw_client.invoke(_rfu.updates.GetState())
                    except Exception:
                        pass
                    async for dlg in raw_client.get_dialogs(limit=250):
                        if dlg.chat and dlg.chat.id == chat_id:
                            peer_ok = True
                            break
                except Exception:
                    pass

        if _chat_stream_gen.get(chat_id, 0) != join_gen:
            return False

        # 5. Retry assistant.play — if VC isn't open yet and assistant isn't admin, create VC via bot!
        try:
            _stream_ended_ts[chat_id] = _time.monotonic()
            await asyncio.wait_for(assistant.play(chat_id, stream), timeout=play_timeout)
            if idx:
                self._warmed_peers.add((int(idx), int(chat_id)))
            return True
        except (NoActiveGroupCall, ChatAdminRequired):
            if _chat_stream_gen.get(chat_id, 0) != join_gen:
                return False
            try:
                await self._create_vc_via_bot(chat_id)
                await asyncio.sleep(1.2)
                if _chat_stream_gen.get(chat_id, 0) != join_gen:
                    return False
                _stream_ended_ts[chat_id] = _time.monotonic()
                await asyncio.wait_for(assistant.play(chat_id, stream), timeout=play_timeout)
                if idx:
                    self._warmed_peers.add((int(idx), int(chat_id)))
                return True
            except Exception as vc_err:
                LOGGER(__name__).error(f"[PLAY] Bot-create VC failed after {err_kind} in chat={chat_id}: {vc_err}")
                raise AssistantErr(
                    "<b>ᴠᴏɪᴄᴇ ᴄʜᴀᴛ ɴᴏᴛ ᴀᴠᴀɪʟᴀʙʟᴇ</b>\n\n"
                    "<blockquote>ᴘʟᴇᴀsᴇ sᴛᴀʀᴛ ᴀ ᴠᴏɪᴄᴇ ᴄʜᴀᴛ ɪɴ ᴛʜᴇ ɢʀᴏᴜᴘ ꜰɪʀsᴛ, ᴏʀ ɢɪᴠᴇ ᴛʜᴇ ʙᴏᴛ/ᴀssɪsᴛᴀɴᴛ <b>Mᴀɴᴀɢᴇ Vᴏɪᴄᴇ Cʜᴀᴛs</b> ᴀᴅᴍɪɴ ᴘᴇʀᴍɪssɪᴏɴ.</blockquote>"
                )
        except (ChannelPrivate, ChannelInvalid) as cp_err:
            LOGGER(__name__).warning(
                f"[PLAY] {type(cp_err).__name__} persisted for chat={chat_id} "
                f"(already_member={already_member}, asst={asst_tag}): {cp_err}"
            )
            if already_member:
                raise AssistantErr(
                    _ui_panel("ᴀssɪsᴛᴀɴᴛ ᴇʀʀᴏʀ", [
                        f"" '<emoji id="5040042498634810056">❌</emoji>' f" <b>ᴀssɪsᴛᴀɴᴛ ({asst_tag}) ᴄᴏᴜʟᴅ ɴᴏᴛ ᴀᴄᴄᴇss ᴛʜᴇ ᴠᴏɪᴄᴇ ᴄʜᴀᴛ.</b>",
                        f"" '<emoji id="5972072533833289156">🔹</emoji>' f" sᴛᴀʀᴛ ᴀ ᴠᴄ ɪɴ ᴛʜᴇ ɢʀᴏᴜᴘ ᴏʀ ɢɪᴠᴇ {asst_tag} <b>ᴍᴀɴᴀɢᴇ ᴠᴏɪᴄᴇ ᴄʜᴀᴛs</b> ʀɪɢʜᴛs.",
                    ])
                )
            raise AssistantErr(
                "<b>ᴀssɪsᴛᴀɴᴛ ɪs ɴᴏᴛ ᴀ ᴍᴇᴍʙᴇʀ ᴏꜰ ᴛʜɪs ɢʀᴏᴜᴘ.</b>\n\n"
                "<blockquote>"
                f"ᴘʟᴇᴀsᴇ <b>ᴀᴅᴅ</b> {asst_tag} ᴛᴏ ʏᴏᴜʀ ɢʀᴏᴜᴘ (ᴏʀ ɢɪᴠᴇ ᴛʜᴇ ʙᴏᴛ <b>ɪɴᴠɪᴛᴇ ᴜsᴇʀs</b> ᴀᴅᴍɪɴ ʀɪɢʜᴛ) ᴀɴᴅ ᴛʀʏ ᴀɢᴀɪɴ."
                "</blockquote>"
            )

    @capture_internal_err
    async def stream_call(self, link: str) -> None:
        assistant = await group_assistant(self, config.LOGGER_ID)
        try:
            await assistant.play(config.LOGGER_ID, MediaStream(link))
            await asyncio.sleep(8)
        except TelegramServerError:
            pass
        except Exception:
            pass
        finally:
            try:
                await assistant.leave_call(config.LOGGER_ID)
            except:
                pass

    @capture_internal_err
    async def join_call(
        self,
        chat_id: int,
        original_chat_id: int,
        link: str,
        video: Union[bool, str] = None,
        image: Union[bool, str] = None,
    ) -> None:
        join_lock = _joining_locks.setdefault(chat_id, asyncio.Lock())
        waited = join_lock.locked()
        try:
            await asyncio.wait_for(join_lock.acquire(), timeout=18.0)
        except asyncio.TimeoutError:
            raise AssistantErr("The assistant is already joining this voice chat.")

        try:
            if waited and chat_id in self.active_calls and await is_active_chat(chat_id):
                await self.skip_stream(chat_id, link, video=video, image=image)
                return
            _joining_calls.add(chat_id)
            try:
                await asyncio.wait_for(
                    self._join_call(
                        chat_id, original_chat_id, link, video=video, image=image
                    ),
                    timeout=45.0,
                )
            except asyncio.TimeoutError as te:
                try:
                    _asst_to = await group_assistant(self, chat_id)
                    await asyncio.wait_for(_asst_to.leave_call(chat_id, close=True), timeout=4.0)
                except Exception:
                    pass
                raise AssistantErr(
                    "ᴜɴᴀʙʟᴇ ᴛᴏ ᴊᴏɪɴ ᴛʜᴇ ɢʀᴏᴜᴘ ᴄᴀʟʟ.\nRᴇᴀsᴏɴ: Voice chat join timed out. Please try again."
                ) from te
            finally:
                _joining_calls.discard(chat_id)
        finally:
            join_lock.release()

    async def _join_call(
        self,
        chat_id: int,
        original_chat_id: int,
        link: str,
        video: Union[bool, str] = None,
        image: Union[bool, str] = None,
    ) -> None:
        join_gen = _chat_stream_gen.get(chat_id, 0)
        assistant = await group_assistant(self, chat_id)
        lang = await get_lang(chat_id)
        _ = get_string(lang)

        _cur_vid = None
        try:
            _cur_q = db.get(chat_id)
            if _cur_q:
                _cur_vid = _cur_q[0].get("vidid")
        except Exception:
            _cur_vid = None
        is_url = link.startswith("http")
        if is_url:
            # Check fast local disk cache only (0ms); never block startup downloading remote HTTP stream
            _hit_vid = (
                str(_cur_vid)
                if (_cur_vid and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(_cur_vid)))
                else _extract_id_from_url(link)
            )
            if _hit_vid:
                if video:
                    from KHUSHI.utils.downloader import find_valid_video_file
                    _local_v = find_valid_video_file(_hit_vid)
                    if _local_v:
                        link = _local_v
                        is_url = False
                else:
                    from KHUSHI.utils.downloader import file_exists
                    _local_a = file_exists(_hit_vid)
                    if _local_a:
                        link = _local_a
                        is_url = False

        if is_url:
            LOGGER(__name__).info(
                f"[PLAY] chat={chat_id} | CDN URL stream | video={bool(video)}"
            )
        else:
            size = os.path.getsize(link) if os.path.exists(link) else -1
            LOGGER(__name__).info(
                f"[PLAY] chat={chat_id} | file={link} | size={size}B | video={bool(video)}"
            )

        # Validate local video file actually has a video stream (never silently play audio-only or corrupted file)
        if video and not is_url:
            from KHUSHI.utils.downloader import is_valid_video_file, yt_dlp_download
            if not is_valid_video_file(link):
                LOGGER(__name__).warning(
                    f"[VPLAY] Local file lacks a valid video stream ({link}) — attempting clean video re-download"
                )
                _fix_vid = (
                    str(_cur_vid)
                    if (_cur_vid and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(_cur_vid)))
                    else None
                )
                _recovered_v = None
                if _fix_vid:
                    _recovered_v = await yt_dlp_download(
                        f"https://www.youtube.com/watch?v={_fix_vid}", type="video"
                    )
                if _recovered_v and is_valid_video_file(_recovered_v):
                    link = _recovered_v
                else:
                    raise AssistantErr(
                        "ᴜɴᴀʙʟᴇ ᴛᴏ ᴘʟᴀʏ ᴠɪᴅᴇᴏ.\nRᴇᴀsᴏɴ: ɴᴏ ᴠᴀʟɪᴅ ᴠɪᴅᴇᴏ sᴛʀᴇᴀᴍ ꜰᴏᴜɴᴅ ɪɴ ꜱᴏᴜʀᴄᴇ."
                    )

        # Auto-convert cached audio-only webm to m4a before playing (never strip video on vplay!)
        if not video and os.path.exists(link) and link.endswith(".webm"):
            from KHUSHI.utils.downloader import _convert_webm_to_m4a, extract_video_id
            vid = extract_video_id(link)
            LOGGER(__name__).info(f"[PLAY] Converting cached webm→m4a for better VC compat | {vid}")
            converted = await _convert_webm_to_m4a(link, vid)
            if converted:
                link = converted
                LOGGER(__name__).info(f"[PLAY] Using converted file: {link}")
            stream = dynamic_media_stream(path=link, video=bool(video))
        else:
            stream = dynamic_media_stream(path=link, video=bool(video))

        # ── Pre-warm: resolve peer on BOTH bot AND assistant clients ──────
        # Never copy the bot's access_hash into the assistant's storage —
        # Telegram access_hashes are per-account, so a bot access_hash causes
        # CHANNEL_INVALID on the assistant. Instead, resolve the peer using the
        # assistant's own account (get_chat -> @username -> CheckChatInvite -> dialogs).
        try:
            from KHUSHI.utils.database import get_assistant_number, get_client as _get_client_pw
            _pw_num = await get_assistant_number(chat_id)
            _warm_key = (int(_pw_num or 0), int(chat_id))
            _pw_raw = None if _warm_key in self._warmed_peers else (await _get_client_pw(_pw_num) if _pw_num else None)

            if _pw_raw:
                _asst_warmed = False
                # Step 1: Fast path — assistant already knows this peer (avoid extra app.get_chat RPC)
                try:
                    await _pw_raw.get_chat(chat_id)
                    _asst_warmed = True
                    self._warmed_peers.add(_warm_key)
                    LOGGER(__name__).info(f"[PLAY] Assistant peer ready via get_chat for chat={chat_id}")
                except Exception as _asst_pw_err:
                    LOGGER(__name__).debug(f"[PLAY] Assistant get_chat missed for chat={chat_id}: {_asst_pw_err}")

                _bot_chat_obj = None
                if not _asst_warmed:
                    try:
                        _bot_chat_obj = await app.get_chat(chat_id)
                    except Exception as _bot_pw_err:
                        LOGGER(__name__).debug(f"[PLAY] Bot get_chat failed: {_bot_pw_err}")

                # Step 2: Public chat — resolve via @username on assistant's own account
                if not _asst_warmed and _bot_chat_obj is not None:
                    _uname = getattr(_bot_chat_obj, "username", None)
                    if _uname:
                        try:
                            await _pw_raw.get_chat(_uname)
                            _asst_warmed = True
                            LOGGER(__name__).info(f"[PLAY] Assistant peer resolved via @{_uname}")
                        except Exception as _u_err:
                            LOGGER(__name__).debug(f"[PLAY] Assistant @username resolve failed: {_u_err}")

                # Step 3: Private chat — populate assistant's OWN access_hash via CheckChatInvite or join
                if not _asst_warmed and _bot_chat_obj is not None:
                    try:
                        _inv_link = getattr(_bot_chat_obj, "invite_link", None)
                        if not _inv_link:
                            try:
                                _new_inv = await app.create_chat_invite_link(chat_id, creates_join_request=False)
                                _inv_link = getattr(_new_inv, "invite_link", None)
                            except Exception as _inv_err:
                                LOGGER(__name__).debug(f"[PLAY] create_chat_invite_link failed: {_inv_err}")

                        if _inv_link:
                            if await self._populate_peer_from_invite(_pw_raw, chat_id, _inv_link):
                                _asst_warmed = True
                                self._warmed_peers.add(_warm_key)
                                LOGGER(__name__).info(
                                    f"[PLAY] Assistant own access_hash populated via CheckChatInvite for chat={chat_id}"
                                )
                            else:
                                try:
                                    await _pw_raw.join_chat(_inv_link)
                                    _asst_warmed = True
                                    self._warmed_peers.add(_warm_key)
                                    LOGGER(__name__).info(f"[PLAY] Assistant joined via invite link for chat={chat_id}")
                                    await asyncio.sleep(0.5)
                                except Exception as _join_err:
                                    _join_msg = str(_join_err).upper()
                                    if "ALREADY" in _join_msg or type(_join_err).__name__ == "UserAlreadyParticipant":
                                        _asst_warmed = True
                                    else:
                                        LOGGER(__name__).debug(f"[PLAY] join_chat failed: {_join_err}")
                    except Exception as _step3_err:
                        LOGGER(__name__).debug(f"[PLAY] Invite peer-warm skipped: {_step3_err}")
        except Exception as _pw_err:
            LOGGER(__name__).debug(f"[PLAY] Peer pre-warm skipped: {_pw_err}")

        assistant = await self._ensure_connected(assistant)
        if _chat_stream_gen.get(chat_id, 0) != join_gen:
            return
        for attempt in range(3):
            if _chat_stream_gen.get(chat_id, 0) != join_gen:
                return
            _play_timeout = (12.0 if video else 10.0) if attempt == 0 else (20.0 if video else 16.0)
            try:
                _stream_ended_ts[chat_id] = _time.monotonic()
                await asyncio.wait_for(
                    assistant.play(chat_id, stream),
                    timeout=_play_timeout,
                )
                break
            except MTProtoClientNotConnected:
                LOGGER(__name__).warning(
                    f"[PLAY] MTProtoClientNotConnected attempt {attempt+1}/3 | chat={chat_id} — reconnecting"
                )
                assistant = await self._ensure_connected(assistant, force_recreate=True)
                await asyncio.sleep(1.5)
                if attempt < 2:
                    continue
                if _chat_stream_gen.get(chat_id, 0) != join_gen:
                    return
                try:
                    _stream_ended_ts[chat_id] = _time.monotonic()
                    await asyncio.wait_for(
                        assistant.play(chat_id, stream),
                        timeout=22.0 if video else 18.0,
                    )
                    break
                except Exception as mt_err:
                    raise AssistantErr(
                        f"ᴜɴᴀʙʟᴇ ᴛᴏ ᴊᴏɪɴ ᴛʜᴇ ɢʀᴏᴜᴘ ᴄᴀʟʟ.\nRᴇᴀsᴏɴ: {sanitize_error_text(mt_err)}"
                    )
            except (NoActiveGroupCall, ChatAdminRequired) as vc_req_err:
                if _chat_stream_gen.get(chat_id, 0) != join_gen:
                    return
                if chat_id in self.active_calls:
                    break
                is_admin_err = isinstance(vc_req_err, ChatAdminRequired)
                LOGGER(__name__).warning(
                    f"[PLAY] {type(vc_req_err).__name__} — trying to create VC via bot for chat={chat_id}"
                )
                try:
                    await self._create_vc_via_bot(chat_id)
                except Exception as create_err:
                    LOGGER(__name__).error(f"[PLAY] Bot-create VC failed for chat={chat_id}: {create_err}")
                    if is_admin_err:
                        raise AssistantErr(
                            "<b>ᴠᴏɪᴄᴇ ᴄʜᴀᴛ ɴᴏᴛ ᴀᴠᴀɪʟᴀʙʟᴇ</b>\n\n"
                            "<blockquote>ᴘʟᴇᴀsᴇ sᴛᴀʀᴛ ᴀ ᴠᴏɪᴄᴇ ᴄʜᴀᴛ ɪɴ ᴛʜᴇ ɢʀᴏᴜᴘ ꜰɪʀsᴛ, ᴏʀ ɢɪᴠᴇ ᴛʜᴇ ʙᴏᴛ/ᴀssɪsᴛᴀɴᴛ <b>Mᴀɴᴀɢᴇ Vᴏɪᴄᴇ Cʜᴀᴛs</b> ᴀᴅᴍɪɴ ᴘᴇʀᴍɪssɪᴏɴ.</blockquote>"
                        )
                    raise AssistantErr(_["call_8"])
                await asyncio.sleep(1.2)
                if _chat_stream_gen.get(chat_id, 0) != join_gen:
                    return
                LOGGER(__name__).info(f"[PLAY] VC created via bot. Retrying assistant.play for chat={chat_id}")
                try:
                    _stream_ended_ts[chat_id] = _time.monotonic()
                    await asyncio.wait_for(assistant.play(chat_id, stream), timeout=_play_timeout)
                    break
                except (ChannelInvalid, ChannelPrivate) as after_vc_err:
                    if await self._recover_assistant_and_play(
                        assistant, chat_id, stream, join_gen, _play_timeout, type(after_vc_err).__name__
                    ):
                        break
                    return
                except Exception as retry_err:
                    LOGGER(__name__).error(f"[PLAY] Play after bot-create VC failed for chat={chat_id}: {retry_err}")
                    raise AssistantErr(
                        "<b>ᴠᴏɪᴄᴇ ᴄʜᴀᴛ ɴᴏᴛ ᴀᴠᴀɪʟᴀʙʟᴇ</b>\n\n"
                        "<blockquote>ᴘʟᴇᴀsᴇ sᴛᴀʀᴛ ᴀ ᴠᴏɪᴄᴇ ᴄʜᴀᴛ ɪɴ ᴛʜᴇ ɢʀᴏᴜᴘ ꜰɪʀsᴛ, ᴏʀ ɢɪᴠᴇ ᴛʜᴇ ʙᴏᴛ/ᴀssɪsᴛᴀɴᴛ <b>Mᴀɴᴀɢᴇ Vᴏɪᴄᴇ Cʜᴀᴛs</b> ᴀᴅᴍɪɴ ᴘᴇʀᴍɪssɪᴏɴ.</blockquote>"
                    )
            except TelegramServerError as tse:
                LOGGER(__name__).warning(
                    f"[PLAY] TelegramServerError attempt {attempt+1}/3 | "
                    f"chat={chat_id} | link={link[:80]} | err={tse}"
                )
                if attempt < 2:
                    # On first retry: if cached webm file exists, delete it so next play re-downloads in m4a
                    if attempt == 0 and os.path.exists(link) and link.endswith(".webm"):
                        LOGGER(__name__).warning(f"[PLAY] Deleting bad webm cache: {link}")
                        try:
                            os.remove(link)
                        except Exception:
                            pass
                    # Leave call cleanly + clear stale peer/connection cache
                    try:
                        await assistant.leave_call(chat_id)
                    except Exception:
                        pass
                    # Clear stale peer cache so next attempt gets a fresh peer lookup
                    try:
                        assistant._cache_user_peer.pop(chat_id, None)
                        assistant._wait_connect.pop(chat_id, None)
                    except Exception:
                        pass
                    wait_sec = 1 if attempt == 0 else 2
                    LOGGER(__name__).info(f"[PLAY] Waiting {wait_sec}s before retry {attempt+2}/3")
                    await asyncio.sleep(wait_sec)
                    continue
                # All retries failed — try VC reset as last resort
                LOGGER(__name__).warning(f"[PLAY] All retries failed. Attempting VC reset for chat={chat_id}")
                try:
                    await assistant.leave_call(chat_id, close=True)
                    await asyncio.sleep(1)
                    # Recreate voice chat via raw API
                    import random as _random
                    from pyrogram.raw import functions as _rf, types as _rt
                    _peer = await app.resolve_peer(chat_id)
                    await app.invoke(
                        _rf.phone.CreateGroupCall(
                            peer=_peer,
                            random_id=_random.randint(10000, 9999999),
                        )
                    )
                    await asyncio.sleep(1)
                    LOGGER(__name__).info(f"[PLAY] VC reset done. Final play attempt for chat={chat_id}")
                    if _chat_stream_gen.get(chat_id, 0) != join_gen:
                        return
                    _stream_ended_ts[chat_id] = _time.monotonic()
                    await assistant.play(chat_id, stream)
                    if _chat_stream_gen.get(chat_id, 0) != join_gen:
                        return
                    self.active_calls.add(chat_id)
                    await add_active_chat(chat_id)
                    await music_on(chat_id)
                    if video:
                        await add_active_video_chat(chat_id)
                    return
                except Exception as reset_err:
                    LOGGER(__name__).error(f"[PLAY] VC reset failed for chat={chat_id}: {reset_err}")
                raise AssistantErr(_["call_10"])
            except NTgConnectionError:
                if _chat_stream_gen.get(chat_id, 0) != join_gen:
                    return
                LOGGER(__name__).warning(
                    f"[PLAY] NTgConnectionError | chat={chat_id} — leaving and retrying"
                )
                try:
                    await assistant.leave_call(chat_id)
                    await asyncio.sleep(2)
                    if _chat_stream_gen.get(chat_id, 0) != join_gen:
                        return
                    _stream_ended_ts[chat_id] = _time.monotonic()
                    await assistant.play(chat_id, stream)
                    break
                except Exception as e:
                    LOGGER(__name__).error(f"[PLAY] NTgConnectionError retry failed: {e}")
                    pass
            except FloodWait as fw:
                wait_sec = fw.value + 3
                if attempt < 2:
                    await asyncio.sleep(wait_sec)
                    continue
                raise AssistantErr(
                    _ui_panel("ꜰʟᴏᴏᴅ ᴡᴀɪᴛ", [
                        f"" '<emoji id="5123230779593196220">⏰</emoji>' f" ᴘʟᴇᴀsᴇ ᴡᴀɪᴛ <b>{wait_sec}s</b> ᴀɴᴅ ᴛʀʏ ᴀɢᴀɪɴ.",
                        f"" '<emoji id="5420323339723881652">⚠️</emoji>' f" ᴛᴇʟᴇɢʀᴀᴍ ʀᴀᴛᴇ-ʟɪᴍɪᴛ ᴇxᴄᴇᴇᴅᴇᴅ.",
                    ])
                )
            except (ChannelInvalid, ChannelPrivate) as ch_err:
                if await self._recover_assistant_and_play(
                    assistant,
                    chat_id,
                    stream,
                    join_gen,
                    _play_timeout,
                    type(ch_err).__name__,
                ):
                    break
                return
            except (asyncio.TimeoutError, TimeoutError) as te:
                LOGGER(__name__).warning(
                    f"[PLAY] TimeoutError attempt {attempt+1}/3 | chat={chat_id} | err={sanitize_error_text(te) or 'ffprobe/play timed out'}"
                )
                try:
                    if hasattr(assistant, "_wait_connect"):
                        assistant._wait_connect.pop(chat_id, None)
                    if hasattr(assistant, "_cache_user_peer"):
                        assistant._cache_user_peer.pop(chat_id, None)
                except Exception:
                    pass
                try:
                    await asyncio.wait_for(assistant.leave_call(chat_id, close=True), timeout=4.0)
                except Exception:
                    pass
                if attempt < 2:
                    try:
                        assistant = await self._ensure_connected(assistant, force_recreate=True)
                    except Exception:
                        pass
                    if link and str(link).startswith("http"):
                        if not video:
                            _vid_t = _extract_id_from_url(link) or (
                                str(_cur_vid) if (_cur_vid and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(_cur_vid))) else None
                            )
                            if _vid_t:
                                from KHUSHI.utils.downloader import download_audio_concurrent, invalidate_cached_stream
                                await invalidate_cached_stream(_vid_t)
                                try:
                                    _local_dl = await asyncio.wait_for(download_audio_concurrent(_vid_t), timeout=20.0)
                                    if _local_dl and os.path.isfile(_local_dl) and os.path.getsize(_local_dl) > 8192:
                                        link = _local_dl
                                except Exception:
                                    pass
                            else:
                                link = await _materialize_remote_audio(link, timeout_sec=18.0)
                            if os.path.exists(link) and link.endswith(".webm"):
                                from KHUSHI.utils.downloader import _convert_webm_to_m4a, extract_video_id
                                converted = await _convert_webm_to_m4a(link, extract_video_id(link))
                                if converted:
                                    link = converted
                        else:
                            _vid_v = _extract_id_from_url(link) or (
                                str(_cur_vid) if (_cur_vid and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(_cur_vid))) else None
                            )
                            _mat_retry = await _materialize_remote_video(link, vid_hint=_vid_v, timeout_sec=22.0)
                            if _mat_retry != link:
                                link = _mat_retry
                            elif _vid_v:
                                from KHUSHI.utils.downloader import is_valid_video_file, yt_dlp_download
                                _local_vdl = await yt_dlp_download(
                                    f"https://www.youtube.com/watch?v={_vid_v}", type="video"
                                )
                                if _local_vdl and is_valid_video_file(_local_vdl):
                                    link = _local_vdl
                        stream = dynamic_media_stream(path=link, video=bool(video))
                    await asyncio.sleep(1.5)
                    continue
                raise AssistantErr(
                    f"ᴜɴᴀʙʟᴇ ᴛᴏ ᴊᴏɪɴ ᴛʜᴇ ɢʀᴏᴜᴘ ᴄᴀʟʟ.\nRᴇᴀsᴏɴ: {sanitize_error_text(te) or 'Voice chat join timed out. Please try again.'}"
                )
            except Exception as e:
                _ename = type(e).__name__
                _is_missing_src = _ename in ("NoVideoSourceFound", "NoAudioSourceFound")
                _err_msg = sanitize_error_text(str(e).strip() or _ename)
                LOGGER(__name__).warning(
                    f"[PLAY] Unexpected error attempt {attempt+1}/3 | chat={chat_id} | {_ename}: {_err_msg}"
                )
                try:
                    await asyncio.wait_for(assistant.leave_call(chat_id), timeout=4.0)
                except Exception:
                    pass
                if attempt < 2:
                    if _is_missing_src:
                        _fix_vid = (
                            _extract_id_from_url(link)
                            or (str(_cur_vid) if (_cur_vid and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(_cur_vid))) else None)
                        )
                        if link and not str(link).startswith("http") and os.path.isfile(link):
                            try:
                                os.remove(link)
                            except OSError:
                                pass
                        if _fix_vid:
                            try:
                                from KHUSHI.platforms.Youtube import cf_client as _cf_rec, invalidate_video_cache
                                from KHUSHI.utils.downloader import (
                                    download_audio_concurrent,
                                    invalidate_cached_stream,
                                    is_valid_video_file,
                                    yt_dlp_download,
                                )
                                invalidate_video_cache(_fix_vid)
                                await invalidate_cached_stream(_fix_vid)
                                _recovered_src = None
                                if _cf_rec.is_configured:
                                    try:
                                        _fresh_url = await _cf_rec.get_stream_url(
                                            _fix_vid,
                                            media_type="video" if video else "audio",
                                            prefer_proxy=True,
                                            refresh=True,
                                        )
                                        if _fresh_url and _fresh_url != link:
                                            _recovered_src = (
                                                await _materialize_remote_video(_fresh_url, vid_hint=_fix_vid, timeout_sec=18.0)
                                                if video
                                                else await _materialize_remote_audio(_fresh_url, vid_hint=_fix_vid, timeout_sec=16.0)
                                            )
                                    except Exception:
                                        _recovered_src = None
                                if not _recovered_src or (str(_recovered_src).startswith("http") and attempt >= 1):
                                    if video:
                                        _dl_v = await yt_dlp_download(
                                            f"https://www.youtube.com/watch?v={_fix_vid}", type="video"
                                        )
                                        if _dl_v and is_valid_video_file(_dl_v):
                                            _recovered_src = _dl_v
                                    else:
                                        _dl_a = await asyncio.wait_for(download_audio_concurrent(_fix_vid), timeout=22.0)
                                        if _dl_a and os.path.isfile(_dl_a) and os.path.getsize(_dl_a) > 8192:
                                            _recovered_src = _dl_a
                                if _recovered_src:
                                    link = _recovered_src
                                    stream = dynamic_media_stream(path=link, video=bool(video))
                            except Exception as _rec_src_err:
                                LOGGER(__name__).warning(
                                    f"[PLAY] Stream recovery failed for chat={chat_id}: {sanitize_error_text(_rec_src_err)}"
                                )
                    wait_sec = 1.5 if attempt == 0 else 3.0
                    LOGGER(__name__).info(f"[PLAY] Retrying in {wait_sec}s for chat={chat_id}")
                    await asyncio.sleep(wait_sec)
                    continue
                _public_reason = (
                    "Stream source temporarily unavailable. Please try again."
                    if _is_missing_src
                    else (_err_msg or "Voice chat join failed. Please try again.")
                )
                raise AssistantErr(
                    f"ᴜɴᴀʙʟᴇ ᴛᴏ ᴊᴏɪɴ ᴛʜᴇ ɢʀᴏᴜᴘ ᴄᴀʟʟ.\nRᴇᴀsᴏɴ: {_public_reason}"
                )
        if _chat_stream_gen.get(chat_id, 0) != join_gen:
            return
        self.active_calls.add(chat_id)
        await add_active_chat(chat_id)
        await music_on(chat_id)
        if video:
            await add_active_video_chat(chat_id)
        trigger_prefetch(chat_id)

        if await is_autoend():
            counter[chat_id] = {}
            async def _init_idle_probe():
                try:
                    participants = await assistant.get_participants(chat_id)
                    if len(participants) <= 1:
                        _empty_vc_since[chat_id] = _time.monotonic()
                    else:
                        _empty_vc_since.pop(chat_id, None)
                    _idle_last_probe[chat_id] = _time.monotonic()
                except Exception:
                    pass
            asyncio.create_task(_init_idle_probe())


    @capture_internal_err
    async def play(self, client, chat_id: int, *, from_skip: bool = False, allow_cold: bool = False) -> None:
        async with _get_play_lock(chat_id):
            await self._play_locked(client, chat_id, from_skip=from_skip, allow_cold=allow_cold)

    async def _play_locked(self, client, chat_id: int, *, from_skip: bool = False, allow_cold: bool = False) -> None:
        play_gen = _chat_stream_gen.get(chat_id, 0)
        if chat_id not in self.active_calls:
            if not allow_cold:
                return
            self.active_calls.add(chat_id)

        def transition_is_current() -> bool:
            return (
                chat_id in self.active_calls
                and _chat_stream_gen.get(chat_id, 0) == play_gen
            )

        check = db.get(chat_id)
        if not check:
            _bump_stream_gen(chat_id)
            await _clear_(chat_id)
            await self._force_leave_vc(client, chat_id)
            return
        popped = None
        loop = await get_loop(chat_id)
        if not transition_is_current():
            return
        try:
            if loop == 0:
                popped = check.pop(0)
                if popped and isinstance(popped, dict):
                    _p_vid = popped.get("vidid", "")
                    _p_title = popped.get("title", "")
                    record_recent_play(chat_id, _p_vid, _p_title)
            else:
                loop = loop - 1
                await set_loop(chat_id, loop)
                if check and isinstance(check[0], dict):
                    check[0].pop("_resume_attempts", None)
            await auto_clean(popped)
            if not check:
                # ── Autoplay: find & play a fresh related song (never repeat same song) ──
                if popped and await is_autoplay(chat_id):
                    try:
                        last_title = popped.get("title", "")
                        last_vidid = popped.get("vidid", "")
                        original_chat_id = popped.get("chat_id", chat_id)
                        from youtubesearchpython.__future__ import VideosSearch
                        import config as _cfg
                        from KHUSHI.utils.formatters import time_to_seconds as _tts

                        # Build / update per-chat ID + normalized title history (keep last 35 songs)
                        _hist = autoplay_history.setdefault(chat_id, [])
                        if last_vidid and last_vidid not in _hist:
                            _hist.append(last_vidid)
                        if len(_hist) > 35:
                            _hist.pop(0)

                        _title_hist = autoplay_title_history.setdefault(chat_id, [])
                        _last_key = _song_norm_key(last_title)
                        if _last_key and _last_key not in _title_hist:
                            _title_hist.append(_last_key)
                        if len(_title_hist) > 35:
                            _title_hist.pop(0)

                        _ap_skip_kw = _RECO_SKIP_KW | {
                            "part 1", "part 2", "part-1", "part-2",
                            "vol.", "vol ", "jhankar", "female version",
                            "male version", "reprise", "acoustic",
                        }

                        def _is_single_song(title: str, dur_secs: int) -> bool:
                            tl = title.lower()
                            return (
                                60 <= dur_secs <= min(600, _cfg.DURATION_LIMIT)
                                and not any(kw in tl for kw in _ap_skip_kw)
                            )

                        clean_seed, artist_seed = _extract_artist(last_title)

                        try:
                            from KHUSHI.utils.cf_yt_client import CloudflareYouTubeClient as _CFYT
                            _cf_ap = _CFYT()
                        except Exception:
                            _cf_ap = None

                        all_candidates: list = []
                        # Primary: YouTube Music / Watch Radio Mix (true Spotify-style next tracks)
                        if _cf_ap and _cf_ap.is_configured:
                            try:
                                _rel_res = await asyncio.wait_for(
                                    _cf_ap.related(last_vidid or last_title, seed_query=last_title, limit=20),
                                    timeout=7,
                                )
                                if _rel_res:
                                    all_candidates.extend(_rel_res)
                            except Exception:
                                pass

                        # Fallback only if Mix returned fewer than 5 diverse tracks (avoid "songs like <title>" cover traps)
                        if len(all_candidates) < 5:
                            query_pool: list[str] = []
                            if artist_seed:
                                query_pool.append(f"{artist_seed} popular songs audio")
                                query_pool.append(f"{artist_seed} best hits")
                            else:
                                is_hindi = any(w in (clean_seed or "").lower() for w in _HINDI_KEYWORDS)
                                query_pool.append("trending hindi songs audio" if is_hindi else "trending global music hits audio")
                            for _query in query_pool[:2]:
                                try:
                                    if _cf_ap and _cf_ap.is_configured:
                                        _cf_res = await asyncio.wait_for(_cf_ap.search(_query, limit=12), timeout=6)
                                        if _cf_res:
                                            all_candidates.extend(_cf_res)
                                            continue
                                except Exception:
                                    pass
                                try:
                                    _res = await asyncio.wait_for(VideosSearch(_query, limit=12).next(), timeout=7)
                                    all_candidates.extend(_res.get("result") or [])
                                except Exception:
                                    pass

                        # Deduplicate candidates by both video ID AND normalized song stem
                        seen_ids: set = set()
                        unique_candidates = []
                        for _item in all_candidates:
                            _vid = _item.get("id", "")
                            _ititle = _item.get("title", "")
                            if not _vid or _vid in seen_ids or _vid in _hist:
                                continue
                            if _is_same_song(_ititle, _title_hist):
                                continue
                            seen_ids.add(_vid)
                            unique_candidates.append(_item)

                        valid_candidates: list = []
                        for item in unique_candidates:
                            dur_raw = item.get("duration") or ""
                            dur_sec_val = item.get("duration_sec")
                            ititle = item.get("title", "")
                            if not dur_raw and not dur_sec_val:
                                continue
                            try:
                                dur_s = int(dur_sec_val) if dur_sec_val else _tts(str(dur_raw))
                            except Exception:
                                dur_s = 0
                            if _is_single_song(ititle, dur_s):
                                valid_candidates.append(item)

                        # Shuffle top diverse picks slightly so consecutive sessions don't repeat identical order
                        if len(valid_candidates) > 1:
                            _head = valid_candidates[:8]
                            random.shuffle(_head)
                            valid_candidates = _head + valid_candidates[8:]

                        def autoplay_yielded_to_user() -> bool:
                            return any(not x.get("_ap_seed") for x in (db.get(chat_id) or []))

                        if not transition_is_current() or autoplay_yielded_to_user():
                            return

                        # Also pull 1 extra recent-10 seed (if history >= 3) alongside suggestion send
                        _recent_list = list(recent_played_history.get(chat_id) or [])
                        if len(_recent_list) >= 3 and _cf_ap and _cf_ap.is_configured:
                            _alt = _recent_list[len(_recent_list) // 2]
                            _alt_vid = _alt.get("vidid") or ""
                            _alt_title = _alt.get("title") or ""
                            if (_alt_vid and _alt_vid != last_vidid) or (_alt_title and _alt_title != last_title):
                                try:
                                    _alt_res = await asyncio.wait_for(
                                        _cf_ap.related(_alt_vid or _alt_title, seed_query=_alt_title, limit=10),
                                        timeout=5,
                                    )
                                    for _it in (_alt_res or []):
                                        _iv = _it.get("id", "")
                                        _itit = _it.get("title", "")
                                        if _iv and _iv not in seen_ids and _iv not in _hist and not _is_same_song(_itit, _title_hist):
                                            seen_ids.add(_iv)
                                            _dur_s2 = int(_it.get("duration_sec") or 0) or (_tts(str(_it.get("duration") or "")) if _it.get("duration") else 0)
                                            if _is_single_song(_itit, _dur_s2):
                                                valid_candidates.append(_it)
                                except Exception:
                                    pass

                        if not transition_is_current() or autoplay_yielded_to_user():
                            return

                        _from_skip = bool(from_skip or (isinstance(popped, dict) and popped.get("_ap_from_skip")))
                        _ap_delay = 0 if _from_skip else _AUTOPLAY_SUGGEST_DELAY_SEC

                        # Build 4 suggestion buttons immediately from valid_candidates[1:] (leaving index 0 for Autoplay)
                        _pre_sugg: list[tuple[str, str]] = []
                        _sugg_pool = valid_candidates[1:] if len(valid_candidates) > 4 else valid_candidates[:]
                        for _sc in _sugg_pool:
                            _sv = _sc.get("id", "")
                            _sn = _clean_song_title(_sc.get("title", ""))[:45]
                            if _sv and _sn and all(_sv != exv for exv, _ in _pre_sugg):
                                _pre_sugg.append((_sv, _sn))
                            if len(_pre_sugg) >= 4:
                                break

                        if _ap_delay > 0:
                            # Show Up Next suggestions card only during natural end countdown (avoid blocking /skip!)
                            await _send_end_suggestions(
                                chat_id,
                                original_chat_id,
                                last_title,
                                last_vidid,
                                autoplay_delay_sec=_ap_delay,
                                previous_message=popped.get("mystic") if isinstance(popped, dict) else None,
                                precomputed_sugg=_pre_sugg or None,
                            )
                        _shown_at = _time.monotonic()

                        from KHUSHI.utils.downloader import (
                            _convert_webm_to_m4a,
                            download_audio_concurrent,
                            fast_get_stream,
                            file_exists,
                        )

                        async def _try_play_ap_candidates():
                            for chosen in valid_candidates[:6]:
                                if not transition_is_current() or autoplay_yielded_to_user():
                                    return None
                                c_vid = chosen.get("id")
                                c_title = chosen.get("title", "Unknown")
                                c_dur = chosen.get("duration") or seconds_to_min(int(chosen.get("duration_sec") or 0))
                                c_file = None
                                try:
                                    c_file = file_exists(c_vid)
                                    if not c_file:
                                        c_file = await asyncio.wait_for(
                                            fast_get_stream(c_vid, video=False),
                                            timeout=15,
                                        )
                                    if c_file and str(c_file).startswith(("http://", "https://")):
                                        c_file = await _materialize_remote_audio(
                                            str(c_file), vid_hint=c_vid, timeout_sec=9.0
                                        )
                                    if not c_file:
                                        c_file = await asyncio.wait_for(
                                            download_audio_concurrent(c_vid),
                                            timeout=35,
                                        )
                                except Exception as _derr:
                                    LOGGER(__name__).warning("[AUTOPLAY] Audio resolution failed for %s: %s", c_vid, _derr)
                                    c_file = None
                                if not c_file:
                                    continue
                                if not str(c_file).startswith(("http://", "https://")):
                                    if str(c_file).lower().endswith(".webm"):
                                        converted = await _convert_webm_to_m4a(c_file, c_vid)
                                        if converted:
                                            c_file = converted
                                    if not await _has_decodable_audio(c_file):
                                        try:
                                            os.remove(c_file)
                                        except OSError:
                                            pass
                                        continue

                                # Ensure natural countdown completes before starting VC play when _ap_delay > 0
                                if _ap_delay > 0:
                                    remaining = _ap_delay - (_time.monotonic() - _shown_at)
                                    while remaining > 0:
                                        if not transition_is_current() or autoplay_yielded_to_user():
                                            return None
                                        await asyncio.sleep(min(0.4, remaining))
                                        remaining = _ap_delay - (_time.monotonic() - _shown_at)

                                if not transition_is_current() or autoplay_yielded_to_user():
                                    return None

                                ap_stream = dynamic_media_stream(path=c_file, video=False)
                                try:
                                    _stream_ended_ts[chat_id] = _time.monotonic()
                                    await self._call_with_reconnect(client, chat_id, "play", chat_id, ap_stream)
                                    if transition_is_current() and not autoplay_yielded_to_user():
                                        return (c_vid, c_title, c_dur, c_file)
                                except Exception as _play_err:
                                    LOGGER(__name__).warning(
                                        "[AUTOPLAY] Candidate play failed for %s (%s) — trying next",
                                        c_vid,
                                        _play_err,
                                    )
                            return None

                        _played_res = await _try_play_ap_candidates()
                        if _played_res and transition_is_current() and not autoplay_yielded_to_user():
                            ap_vidid, ap_title, ap_dur, ap_file = _played_res
                            ap_title_short = ap_title[:35] + "..." if len(ap_title) > 35 else ap_title
                            try:
                                ap_sec = max(1, _tts(str(ap_dur)) - 3)
                            except Exception:
                                ap_sec = 0

                            ap_entry = {
                                "title":      ap_title,
                                "dur":        ap_dur,
                                "streamtype": "audio",
                                "by":         "ᴀᴜᴛᴏᴘʟᴀʏ",
                                "user_id":    0,
                                "chat_id":    original_chat_id,
                                "file":       ap_file,
                                "vidid":      ap_vidid,
                                "seconds":    ap_sec,
                                "played":     0,
                            }
                            self.active_calls.add(chat_id)
                            await add_active_chat(chat_id)
                            await music_on(chat_id)
                            user_tail = [x for x in (db.get(chat_id) or []) if not x.get("_ap_seed")]
                            db[chat_id] = [ap_entry] + user_tail
                            record_recent_play(chat_id, ap_vidid, ap_title)

                            language = await get_lang(chat_id)
                            _lang = get_string(language)
                            try:
                                import html as _html
                                btn = stream_markup_timer(
                                    _lang, chat_id,
                                    "0:00", ap_dur,
                                    autoplay_on=True,
                                )
                                _ap_link = f"https://t.me/{app.username}?start=info_{ap_vidid}"
                                _ap_caption = (
                                    f"<blockquote>"
                                    f'┌── ˹ <emoji id="6030657343744644592">🔁</emoji> <b><u>ᴀᴜᴛᴏᴘʟᴀʏ</u></b> ˼ ──●\n'
                                    f'┆<emoji id="4956222745814762495">❤️‍🔥</emoji> <b><a href="{_ap_link}">{_html.escape(ap_title_short)}</a></b>\n'
                                    f"└───────────────●"
                                    f"</blockquote>\n"
                                    f"<blockquote>"
                                    f'<emoji id="5454415424319931791">⏳</emoji> <b>ᴅᴜʀᴀᴛɪᴏɴ :</b>  <code>{_html.escape(str(ap_dur))}</code>\n'
                                    f'<emoji id="5463107823946717464">🎵</emoji> <b>ʀᴇǫᴜᴇsᴛᴇᴅ :</b>  ᴀᴜᴛᴏᴘʟᴀʏ'
                                    f"</blockquote>"
                                )
                                _ap_markup = InlineKeyboardMarkup(btn)
                                LOGGER(__name__).info(f"[AUTOPLAY] Sending notification to chat={original_chat_id} song={ap_title_short}")
                                try:
                                    _ap_photo = await get_thumb(ap_vidid)
                                except Exception:
                                    _ap_photo = None
                                ap_msg = await _notify_now_playing(
                                    original_chat_id,
                                    _ap_caption,
                                    _ap_markup,
                                    photo=_ap_photo,
                                    previous_message=(popped.get("mystic") if _from_skip and isinstance(popped, dict) else None),
                                )
                                if not transition_is_current():
                                    if ap_msg:
                                        try:
                                            await ap_msg.delete()
                                        except Exception:
                                            pass
                                    return
                                db[chat_id][0]["mystic"] = ap_msg
                                LOGGER(__name__).info(f"[AUTOPLAY] Notification sent OK for chat={original_chat_id}")
                            except Exception as _ap_notif_err:
                                LOGGER(__name__).warning(f"[AUTOPLAY] Notification failed for chat={original_chat_id}: {_ap_notif_err}")
                            _start_progress_timer(chat_id)
                            return

                        if autoplay_yielded_to_user():
                            return

                        LOGGER(__name__).warning("Autoplay: no playable candidate succeeded for chat=%s", chat_id)
                    except Exception as ap_err:
                        LOGGER(__name__).warning(f"Autoplay error: {ap_err}")
                # ── Normal end (or Autoplay exhausted): clear, leave VC, and post Queue Ended suggestions ──
                _bump_stream_gen(chat_id)
                await _clear_(chat_id)
                await self._force_leave_vc(client, chat_id)

                last_title = popped.get("title", "") if popped else ""
                last_vidid = popped.get("vidid", "") if popped else ""
                _sugg_chat_id = popped.get("chat_id", chat_id) if popped else chat_id
                try:
                    await _send_end_suggestions(
                        chat_id,
                        _sugg_chat_id,
                        last_title,
                        last_vidid,
                        autoplay_delay_sec=0,
                        previous_message=popped.get("mystic") if isinstance(popped, dict) else None,
                    )
                except Exception as _sugg_err:
                    LOGGER(__name__).warning("[QueueEnd] _send_end_suggestions failed for chat=%s: %s", chat_id, _sugg_err)
                return
        except Exception as _pe:
            LOGGER(__name__).error(f"[PLAY_LOOP] Error in chat={chat_id}: {_pe}")
            _bump_stream_gen(chat_id)
            try:
                await _clear_(chat_id)
            except Exception:
                pass
            await self._force_leave_vc(client, chat_id)
            return
        else:
            queued = check[0]["file"]
            language = await get_lang(chat_id)
            _ = get_string(language)
            title = (check[0]["title"]).title()
            user = check[0]["by"]
            original_chat_id = check[0]["chat_id"]
            streamtype = check[0]["streamtype"]
            videoid = check[0]["vidid"]
            db[chat_id][0]["played"] = 0

            exis = (check[0]).get("old_dur")
            if exis:
                db[chat_id][0]["dur"] = exis
                db[chat_id][0]["seconds"] = check[0]["old_second"]
                db[chat_id][0]["speed_path"] = None
                db[chat_id][0]["speed"] = 1.0

            video = True if str(streamtype) == "video" else False

            _thumb_on = await is_thumb_enabled()
            if not transition_is_current():
                return

            if "live_" in queued:
                n, link = await YouTube.video(videoid, True)
                if not transition_is_current():
                    return
                if n == 0:
                    self.active_calls.discard(chat_id)
                    await _clear_(chat_id)
                    try:
                        await client.leave_call(chat_id)
                    except Exception:
                        pass
                    return await app.send_message(
                        original_chat_id,
                        text=_branded_status(_["call_6"]),
                        parse_mode=ParseMode.HTML,
                        disable_web_page_preview=True,
                    )

                stream = dynamic_media_stream(path=link, video=video)
                try:
                    _stream_ended_ts[chat_id] = _time.monotonic()
                    await client.play(chat_id, stream)
                    if not transition_is_current():
                        return
                except Exception:
                    if not transition_is_current():
                        return
                    self.active_calls.discard(chat_id)
                    await _clear_(chat_id)
                    try:
                        await client.leave_call(chat_id)
                    except Exception:
                        pass
                    return await app.send_message(
                        original_chat_id,
                        text=_branded_status(_["call_6"]),
                        parse_mode=ParseMode.HTML,
                        disable_web_page_preview=True,
                    )

                button = stream_markup(_, chat_id, autoplay_on=await is_autoplay(chat_id))
                _cap = _["stream_1"].format(
                    f"https://t.me/{app.username}?start=info_{videoid}",
                    title[:23],
                    check[0]["dur"],
                    user,
                )
                try:
                    _live_photo = await get_thumb(videoid) if _thumb_on else None
                except Exception:
                    _live_photo = None
                if not transition_is_current():
                    return
                run = await _notify_now_playing(
                    original_chat_id,
                    _cap,
                    InlineKeyboardMarkup(button),
                    photo=_live_photo,
                )
                if not transition_is_current():
                    if run:
                        try:
                            await run.delete()
                        except Exception:
                            pass
                    return
                db[chat_id][0]["mystic"] = run
                db[chat_id][0]["markup"] = "stream"
                _start_progress_timer(chat_id)

            elif "vid_" in queued:
                mystic = await app.send_message(
                    original_chat_id,
                    _branded_status(_["call_7"]),
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                )
                if not transition_is_current():
                    try:
                        await mystic.delete()
                    except Exception:
                        pass
                    return
                file_path = None
                try:
                    from KHUSHI.utils.downloader import fast_get_stream
                    file_path = await asyncio.wait_for(
                        fast_get_stream(videoid, video=video), timeout=20
                    )
                except Exception:
                    file_path = None

                if not transition_is_current():
                    try:
                        await mystic.delete()
                    except Exception:
                        pass
                    return

                if not file_path:
                    try:
                        file_path, direct = await asyncio.wait_for(
                            YouTube.download(
                                videoid,
                                mystic,
                                videoid=True,
                                video=True if str(streamtype) == "video" else False,
                            ),
                            timeout=45,
                        )
                    except Exception:
                        file_path = None

                if not transition_is_current():
                    try:
                        await mystic.delete()
                    except Exception:
                        pass
                    return

                if not file_path:
                    self.active_calls.discard(chat_id)
                    await _clear_(chat_id)
                    _bump_stream_gen(chat_id)
                    try:
                        await client.leave_call(chat_id)
                    except Exception:
                        pass
                    try:
                        return await mystic.edit_text(
                            _branded_status(_["call_6"]),
                            parse_mode=ParseMode.HTML,
                            disable_web_page_preview=True,
                        )
                    except Exception:
                        return await app.send_message(
                            original_chat_id,
                            text=_branded_status(_["call_6"]),
                            parse_mode=ParseMode.HTML,
                            disable_web_page_preview=True,
                        )

                stream = dynamic_media_stream(path=file_path, video=video)
                try:
                    _stream_ended_ts[chat_id] = _time.monotonic()
                    await self._call_with_reconnect(client, chat_id, "play", chat_id, stream)
                    if not transition_is_current():
                        return
                except Exception:
                    if not transition_is_current():
                        return
                    self.active_calls.discard(chat_id)
                    await _clear_(chat_id)
                    _bump_stream_gen(chat_id)
                    try:
                        await client.leave_call(chat_id)
                    except Exception:
                        pass
                    try:
                        await mystic.delete()
                    except Exception:
                        pass
                    return await app.send_message(
                        original_chat_id,
                        text=_branded_status(_["call_6"]),
                        parse_mode=ParseMode.HTML,
                        disable_web_page_preview=True,
                    )
                trigger_prefetch(chat_id)

                button = stream_markup_timer(_, chat_id, "0:00", check[0]["dur"], autoplay_on=await is_autoplay(chat_id))
                try:
                    await mystic.delete()
                except Exception:
                    pass
                _cap = _["stream_1"].format(
                    f"https://t.me/{app.username}?start=info_{videoid}",
                    title[:23],
                    check[0]["dur"],
                    user,
                )
                try:
                    _vid_photo = await get_thumb(videoid) if _thumb_on else None
                except Exception:
                    _vid_photo = None
                if not transition_is_current():
                    return
                run = await _notify_now_playing(
                    original_chat_id,
                    _cap,
                    InlineKeyboardMarkup(button),
                    photo=_vid_photo,
                )
                if not transition_is_current():
                    if run:
                        try:
                            await run.delete()
                        except Exception:
                            pass
                    return
                db[chat_id][0]["mystic"] = run
                db[chat_id][0]["markup"] = "stream"
                _start_progress_timer(chat_id)

            elif "index_" in queued:
                stream = dynamic_media_stream(path=videoid, video=video)
                try:
                    _stream_ended_ts[chat_id] = _time.monotonic()
                    await client.play(chat_id, stream)
                    if not transition_is_current():
                        return
                except Exception:
                    if not transition_is_current():
                        return
                    self.active_calls.discard(chat_id)
                    await _clear_(chat_id)
                    _bump_stream_gen(chat_id)
                    try:
                        await client.leave_call(chat_id)
                    except Exception:
                        pass
                    return await app.send_message(
                        original_chat_id,
                        text=_branded_status(_["call_6"]),
                        parse_mode=ParseMode.HTML,
                        disable_web_page_preview=True,
                    )
                button = stream_markup(_, chat_id, autoplay_on=await is_autoplay(chat_id))
                if not transition_is_current():
                    return
                run = await _notify_now_playing(
                    original_chat_id,
                    _["stream_2"].format(user),
                    InlineKeyboardMarkup(button),
                    photo=config.STREAM_IMG_URL if _thumb_on else None,
                )
                if not transition_is_current():
                    if run:
                        try:
                            await run.delete()
                        except Exception:
                            pass
                    return
                db[chat_id][0]["mystic"] = run
                db[chat_id][0]["markup"] = "tg"
                _cancel_progress_timer(chat_id)
                _bump_stream_gen(chat_id)

            else:
                if queued and str(queued).startswith("http") and videoid:
                    if video:
                        from KHUSHI.utils.downloader import find_valid_video_file
                        _local_next_v = find_valid_video_file(videoid)
                        if _local_next_v:
                            queued = _local_next_v
                            db[chat_id][0]["file"] = _local_next_v
                    else:
                        from KHUSHI.utils.downloader import file_exists
                        _local_next_a = file_exists(videoid)
                        if _local_next_a:
                            queued = _local_next_a
                            db[chat_id][0]["file"] = _local_next_a
                stream = dynamic_media_stream(path=queued, video=video)
                _played_ok = False
                try:
                    _stream_ended_ts[chat_id] = _time.monotonic()
                    await self._call_with_reconnect(client, chat_id, "play", chat_id, stream)
                    _played_ok = transition_is_current()
                except Exception:
                    if (
                        transition_is_current()
                        and queued
                        and queued.startswith("http")
                        and videoid not in ("telegram", "soundcloud")
                    ):
                        try:
                            from KHUSHI.utils.downloader import fast_get_stream, invalidate_cached_stream
                            await invalidate_cached_stream(videoid)
                            if not transition_is_current():
                                return
                            _fresh_url = await fast_get_stream(videoid, video=video)
                            if _fresh_url:
                                if not transition_is_current():
                                    return
                                db[chat_id][0]["file"] = _fresh_url
                                stream = dynamic_media_stream(path=_fresh_url, video=video)
                                _stream_ended_ts[chat_id] = _time.monotonic()
                                await self._call_with_reconnect(client, chat_id, "play", chat_id, stream)
                                _played_ok = transition_is_current()
                        except Exception:
                            _played_ok = False
                if not _played_ok:
                    if not transition_is_current():
                        return
                    self.active_calls.discard(chat_id)
                    await _clear_(chat_id)
                    _bump_stream_gen(chat_id)
                    try:
                        await client.leave_call(chat_id)
                    except Exception:
                        pass
                    return await app.send_message(
                        original_chat_id,
                        text=_branded_status(_["call_6"]),
                        parse_mode=ParseMode.HTML,
                        disable_web_page_preview=True,
                    )
                # Pre-warm the next song in queue while this one plays
                trigger_prefetch(chat_id)

                if videoid == "telegram":
                    button = stream_markup_timer(_, chat_id, "0:00", check[0]["dur"], autoplay_on=await is_autoplay(chat_id))
                    _cap = _["stream_1"].format(
                        config.SUPPORT_CHAT, title[:23], check[0]["dur"], user
                    )
                    _tg_photo = (
                        (config.TELEGRAM_AUDIO_URL if str(streamtype) == "audio" else config.TELEGRAM_VIDEO_URL)
                        if _thumb_on else None
                    )
                    run = await _notify_now_playing(
                        original_chat_id, _cap, InlineKeyboardMarkup(button), photo=_tg_photo
                    )
                    if not transition_is_current():
                        if run:
                            try:
                                await run.delete()
                            except Exception:
                                pass
                        return
                    db[chat_id][0]["mystic"] = run
                    db[chat_id][0]["markup"] = "tg"
                    _start_progress_timer(chat_id)

                elif videoid == "soundcloud":
                    button = stream_markup_timer(_, chat_id, "0:00", check[0]["dur"], autoplay_on=await is_autoplay(chat_id))
                    _cap = _["stream_1"].format(
                        config.SUPPORT_CHAT, title[:23], check[0]["dur"], user
                    )
                    run = await _notify_now_playing(
                        original_chat_id, _cap, InlineKeyboardMarkup(button),
                        photo=config.SOUNCLOUD_IMG_URL if _thumb_on else None,
                    )
                    if not transition_is_current():
                        if run:
                            try:
                                await run.delete()
                            except Exception:
                                pass
                        return
                    db[chat_id][0]["mystic"] = run
                    db[chat_id][0]["markup"] = "tg"
                    _start_progress_timer(chat_id)

                else:
                    button = stream_markup_timer(_, chat_id, "0:00", check[0]["dur"], autoplay_on=await is_autoplay(chat_id))
                    _cap = _["stream_1"].format(
                        f"https://t.me/{app.username}?start=info_{videoid}",
                        title[:23],
                        check[0]["dur"],
                        user,
                    )
                    try:
                        _yt_photo = await get_thumb(videoid) if _thumb_on else None
                    except Exception:
                        _yt_photo = None
                    if not transition_is_current():
                        return
                    run = await _notify_now_playing(
                        original_chat_id, _cap, InlineKeyboardMarkup(button), photo=_yt_photo
                    )
                    if not transition_is_current():
                        if run:
                            try:
                                await run.delete()
                            except Exception:
                                pass
                        return
                    db[chat_id][0]["mystic"] = run
                    db[chat_id][0]["markup"] = "stream"
                    _start_progress_timer(chat_id)


    async def start(self) -> None:
        LOGGER(__name__).info("Starting PyTgCalls Clients...")
        from pyrogram.errors import AuthKeyDuplicated, AuthKeyUnregistered

        async def _try_start_once(client, index) -> bool:
            """Try to start a single client. Returns True on success, False on failure."""
            if client is None:
                return False
            try:
                await client.start()
                LOGGER(__name__).info(f"Client {index} started successfully.")
                return True
            except FloodWait as e:
                LOGGER(__name__).warning(f"FloodWait in Call {index}. Waiting {e.value}s...")
                await asyncio.sleep(e.value)
                return False
            except AuthKeyDuplicated:
                LOGGER(__name__).warning(
                    f"Client {index}: AUTH_KEY_DUPLICATED — old session still alive."
                )
                try:
                    await client.stop()
                except Exception:
                    pass
                return False
            except AuthKeyUnregistered:
                LOGGER(__name__).error(
                    f"Client {index}: AuthKeyUnregistered — session is invalid/expired. "
                    f"Generate a new session string for STRING{index}."
                )
                return None  # None = permanent failure, don't retry
            except Exception as e:
                err_str = str(e)
                if "already running" in err_str:
                    try:
                        await client.stop()
                    except Exception:
                        pass
                    return False
                LOGGER(__name__).warning(f"Client {index} start failed: {e}")
                return False

        async def start_client_with_bg_retry(client, index):
            """Try to start client immediately; if AUTH_KEY_DUPLICATED, keep retrying in background."""
            if client is None:
                return

            result = await _try_start_once(client, index)

            if result is True:
                return  # Started OK
            if result is None:
                return  # Permanent failure (invalid session)

            # Transient failure (AUTH_KEY_DUPLICATED or "already running") — retry in background
            LOGGER(__name__).info(
                f"Client {index}: Starting background retry task (old session needs time to expire)..."
            )

            async def _bg_retry():
                from KHUSHI.core.userbot import assistants
                for attempt in range(20):  # retry up to 20 times, every 15s = max 5 min
                    await asyncio.sleep(15)
                    fresh = self._recreate_pytgcalls(index)
                    if fresh is None:
                        return
                    ok = await _try_start_once(fresh, index)
                    if ok is True:
                        LOGGER(__name__).info(
                            f"Client {index}: Background retry succeeded on attempt {attempt + 1}."
                        )
                        # Run post-start setup for this assistant
                        try:
                            from KHUSHI import userbot as _ub
                            asst_map = {1: _ub.one, 2: _ub.two, 3: _ub.three, 4: _ub.four, 5: _ub.five}
                            pyrogram_asst = asst_map.get(index)
                            if pyrogram_asst:
                                await _ub._setup_assistant(pyrogram_asst, index)
                        except Exception as se:
                            LOGGER(__name__).warning(f"Client {index}: post-start setup error: {se}")
                        # Re-register decorators so the new client gets stream update callbacks
                        try:
                            await self.decorators()
                        except Exception:
                            pass
                        return
                    if ok is None:
                        return  # Permanent failure — stop retrying
                    # ok is False — continue retrying
                LOGGER(__name__).error(
                    f"Client {index}: Background retry exhausted after 20 attempts. "
                    f"Generate a new session string for STRING{index}."
                )

            asyncio.create_task(_bg_retry())

        await start_client_with_bg_retry(self.one, 1)
        await start_client_with_bg_retry(self.two, 2)
        await start_client_with_bg_retry(self.three, 3)
        await start_client_with_bg_retry(self.four, 4)
        await start_client_with_bg_retry(self.five, 5)
        if not getattr(self, "_idle_task", None) or self._idle_task.done():
            self._idle_task = asyncio.create_task(self._vc_idle_monitor())

    async def _vc_idle_monitor(self) -> None:
        """Auto-leave voice chat after 5 minutes when no human listener is in the call."""
        from KHUSHI.utils.database import is_24_7
        from KHUSHI.core.userbot import assistantids

        while True:
            await asyncio.sleep(30)
            try:
                if not await is_autoend():
                    _empty_vc_since.clear()
                    _idle_last_probe.clear()
                    continue
                now_m = _time.monotonic()
                probed = 0
                # Prioritize chats already marked empty so 5-minute timeout triggers accurately
                ordered_cids = sorted(
                    list(self.active_calls),
                    key=lambda c: (0 if c in _empty_vc_since else 1, _idle_last_probe.get(c, 0.0)),
                )
                for cid in ordered_cids:
                    try:
                        if await is_24_7(cid):
                            _empty_vc_since.pop(cid, None)
                            _idle_last_probe.pop(cid, None)
                            continue
                        min_interval = 30.0 if cid in _empty_vc_since else 60.0
                        last_p = _idle_last_probe.get(cid, 0.0)
                        if now_m - last_p < min_interval:
                            continue
                        if probed >= 25:
                            break
                        probed += 1
                        _idle_last_probe[cid] = now_m
                        assistant = await group_assistant(self, cid)
                        try:
                            participants = await assistant.get_participants(cid)
                        except NoActiveGroupCall:
                            LOGGER(__name__).info("[AutoEnd] VC already closed for chat=%s — cleaning up", cid)
                            await self.stop_stream(cid)
                            continue
                        await asyncio.sleep(0.1)
                        self_pyro = getattr(assistant, "_app", None) or getattr(assistant, "mtproto_client", None)
                        self_id = (
                            getattr(getattr(self_pyro, "me", None), "id", None)
                            or getattr(self_pyro, "id", None)
                        )
                        asst_set = set(assistantids or [])
                        if self_id is not None:
                            asst_set.add(self_id)
                        if asst_set:
                            others = [p for p in participants if getattr(p, "user_id", None) not in asst_set]
                        else:
                            others = participants[1:] if len(participants) > 1 else []
                        if len(others) == 0:
                            since = _empty_vc_since.setdefault(cid, now_m)
                            if now_m - since >= _EMPTY_VC_TIMEOUT_SEC:
                                _empty_vc_since.pop(cid, None)
                                _idle_last_probe.pop(cid, None)
                                cur = db.get(cid) or []
                                notify_cid = (
                                    cur[0].get("chat_id", cid)
                                    if cur and isinstance(cur[0], dict)
                                    else cid
                                )
                                LOGGER(__name__).info(
                                    "[AutoEnd] Leaving VC chat=%s after 5m with no listeners",
                                    cid,
                                )
                                await self.stop_stream(cid)
                                try:
                                    from KHUSHI.utils.stream.message_replacer import register_message

                                    _idle_msg = await app.send_message(
                                        notify_cid,
                                        text=_branded_status(
                                            "<blockquote>"
                                            '<emoji id="5454415424319931791">⏳</emoji> '
                                            "<b>ʟᴇꜰᴛ ᴠᴏɪᴄᴇ ᴄʜᴀᴛ</b>\n\n"
                                            '<emoji id="6095843123252957701">⚡️</emoji> '
                                            "ɴᴏ ᴏɴᴇ ᴡᴀꜱ ɪɴ ᴠᴄ ꜰᴏʀ <code>5 ᴍɪɴᴜᴛᴇꜱ</code>."
                                            "</blockquote>"
                                        ),
                                        parse_mode=ParseMode.HTML,
                                        disable_web_page_preview=True,
                                    )
                                    await register_message(notify_cid, "status", _idle_msg, auto_delete_sec=25)
                                except Exception:
                                    pass
                        else:
                            _empty_vc_since.pop(cid, None)
                    except Exception:
                        continue
            except asyncio.CancelledError:
                break
            except Exception as err:
                LOGGER(__name__).debug("[AutoEnd] monitor error: %s", err)

    async def ping(self) -> str:
        pings = []
        pairs = [
            (config.STRING1, self.one),
            (config.STRING2, self.two),
            (config.STRING3, self.three),
            (config.STRING4, self.four),
            (config.STRING5, self.five),
        ]
        for string, client in pairs:
            if string and client is not None:
                try:
                    val = client.ping
                    if val is not None and val > 0:
                        pings.append(val)
                except Exception:
                    pass
        return str(round(sum(pings) / len(pings), 3)) if pings else "N/A"

    @capture_internal_err
    async def decorators(self) -> None:
        assistants = list(filter(None, [self.one, self.two, self.three, self.four, self.five]))

        CRITICAL = (
            ChatUpdate.Status.KICKED
            | ChatUpdate.Status.LEFT_GROUP
            | ChatUpdate.Status.CLOSED_VOICE_CHAT
            | ChatUpdate.Status.DISCARDED_CALL
            | ChatUpdate.Status.BUSY_CALL
        )

        async def unified_update_handler(client, update: Update) -> None:
            try:
                if isinstance(update, ChatUpdate):
                    status = update.status
                    if (status & ChatUpdate.Status.LEFT_CALL) or (status & CRITICAL):
                        if update.chat_id in _stopping_calls:
                            return
                        if (
                            update.chat_id not in self.active_calls
                            and not db.get(update.chat_id)
                            and update.chat_id not in _joining_calls
                        ):
                            return
                        await self.stop_stream(update.chat_id)
                        return

                elif isinstance(update, StreamEnded):
                    chat_id = update.chat_id
                    # Handle both AUDIO and VIDEO stream endings
                    if update.stream_type in (StreamEnded.Type.AUDIO, StreamEnded.Type.VIDEO):
                        if chat_id not in self.active_calls:
                            LOGGER(__name__).debug(
                                "[StreamEnded] ignored for inactive chat=%s", chat_id
                            )
                            return
                        if not db.get(chat_id):
                            LOGGER(__name__).debug(
                                "[StreamEnded] ignored without queued track for chat=%s",
                                chat_id,
                            )
                            return
                        event_gen = _chat_stream_gen.get(chat_id, 0)
                        # Video streams can fire StreamEnded for audio and video.
                        _now = _time.monotonic()
                        _started = _stream_ended_ts.get(chat_id, 0.0)
                        if _now - _started < _STREAM_START_GUARD:
                            LOGGER(__name__).debug(
                                f"[StreamEnded] ignored stale event after stream reset for chat={chat_id}"
                            )
                            return
                        if _is_duplicate_stream_end(chat_id, event_gen, _now):
                            LOGGER(__name__).debug(
                                f"[StreamEnded] debounce skipped duplicate for chat={chat_id}"
                            )
                            return

                        try:
                            assistant = await group_assistant(self, chat_id)
                        except AssistantErr:
                            # No connected assistant — force-clean the stuck state so
                            # the next /play doesn't get queued behind a ghost stream
                            LOGGER(__name__).warning(
                                f"[StreamEnded] No connected assistant for chat={chat_id}. "
                                f"Force-clearing stuck VC state."
                            )
                            _bump_stream_gen(chat_id)
                            self.active_calls.discard(chat_id)
                            await _clear_(chat_id)
                            return
                        except Exception as _ga_err:
                            LOGGER(__name__).error(
                                f"[StreamEnded] group_assistant failed for chat={chat_id}: {_ga_err}"
                            )
                            _bump_stream_gen(chat_id)
                            self.active_calls.discard(chat_id)
                            await _clear_(chat_id)
                            return

                        if (
                            chat_id not in self.active_calls
                            or _chat_stream_gen.get(chat_id, 0) != event_gen
                        ):
                            return

                        try:
                            # Refresh and resume a stream (HTTP or truncated local cache) after an unexpected mid-track drop.
                            cur_q = db.get(chat_id)
                            _cur_sec = int(cur_q[0].get("seconds", 0) or 0) if (cur_q and isinstance(cur_q[0], dict)) else 0
                            _wall_elapsed = int(max(0.0, _now - _started)) if _started > 0 else 0
                            _played_tracked = int(cur_q[0].get("played", 0) or 0) if (cur_q and isinstance(cur_q[0], dict)) else 0
                            _effective_pos = max(_played_tracked, _wall_elapsed)
                            if (
                                cur_q
                                and isinstance(cur_q[0], dict)
                                and int(cur_q[0].get("_resume_attempts", 0) or 0) < 2
                                and cur_q[0].get("vidid") not in ("telegram", "soundcloud", None, "")
                                and _cur_sec >= 30
                                and _effective_pos < max(15, int(_cur_sec * 0.7))
                                and await is_music_playing(chat_id)
                            ):
                                _cur = cur_q[0]
                                _drop_pos = _effective_pos
                                _drop_vid = _cur.get("vidid")
                                _drop_is_vid = str(_cur.get("streamtype", "audio")) == "video"
                                LOGGER(__name__).warning(
                                    f"[StreamEnded] Premature drop at {_drop_pos}s/{_cur_sec}s "
                                    f"for chat={chat_id} vid={_drop_vid} — attempting auto-resume"
                                )
                                _old_path = str(_cur.get("file", "") or "")
                                if _old_path and not _old_path.startswith("http") and os.path.isfile(_old_path):
                                    try:
                                        os.remove(_old_path)
                                    except OSError:
                                        pass
                                from KHUSHI.utils.downloader import fast_get_stream, invalidate_cached_stream
                                for _attempt in range(
                                    int(_cur.get("_resume_attempts", 0) or 0), 2
                                ):
                                    _cur["_resume_attempts"] = _attempt + 1
                                    try:
                                        if _attempt:
                                            await asyncio.sleep(0.5)
                                        await invalidate_cached_stream(_drop_vid)
                                        _fresh = await fast_get_stream(
                                            _drop_vid, video=_drop_is_vid
                                        )
                                        if (
                                            chat_id not in self.active_calls
                                            or _chat_stream_gen.get(chat_id, 0) != event_gen
                                        ):
                                            return
                                        if not _fresh:
                                            LOGGER(__name__).warning(
                                                "[StreamEnded] No fresh stream URL for vid=%s",
                                                _drop_vid,
                                            )
                                            continue
                                        if _attempt >= 1 and str(_fresh).startswith("http") and not _drop_is_vid:
                                            _fresh = await _materialize_remote_audio(str(_fresh), vid_hint=_drop_vid, timeout_sec=12.0)
                                        _cur["file"] = _fresh
                                        _dur_s = str(
                                            _cur.get("dur")
                                            or seconds_to_min(_cur_sec)
                                        )
                                        if _drop_pos < 5:
                                            await self.skip_stream(
                                                chat_id,
                                                _fresh,
                                                video=_drop_is_vid,
                                            )
                                            return
                                        _cur["played"] = _drop_pos
                                        await self.seek_stream(
                                            chat_id,
                                            _fresh,
                                            seconds_to_min(_drop_pos),
                                            _dur_s,
                                            "video" if _drop_is_vid else "audio",
                                            expected_generation=event_gen,
                                        )
                                        if (
                                            chat_id not in self.active_calls
                                            or _chat_stream_gen.get(chat_id, 0) != event_gen
                                        ):
                                            return
                                        _start_progress_timer(chat_id)
                                        return
                                    except Exception as _rec_err:
                                        LOGGER(__name__).warning(
                                            "[StreamEnded] Auto-resume attempt %s failed: %s",
                                            _attempt + 1,
                                            _rec_err,
                                        )

                            if (
                                chat_id not in self.active_calls
                                or _chat_stream_gen.get(chat_id, 0) != event_gen
                            ):
                                return
                            await self.play(assistant, chat_id)
                        except Exception as _play_err:
                            if (
                                chat_id not in self.active_calls
                                or _chat_stream_gen.get(chat_id, 0) != event_gen
                            ):
                                return
                            # play() failed — ensure VC state is cleaned up completely
                            LOGGER(__name__).error(
                                f"[StreamEnded] play() failed for chat={chat_id}: {_play_err}. "
                                f"Force-clearing to prevent stuck state."
                            )
                            _bump_stream_gen(chat_id)
                            self.active_calls.discard(chat_id)
                            await _clear_(chat_id)
                            try:
                                await client.leave_call(chat_id)
                            except Exception:
                                pass

            except Exception:
                import sys, traceback
                exc_type, exc_obj, exc_tb = sys.exc_info()
                full_trace = "".join(traceback.format_exception(exc_type, exc_obj, exc_tb))
                caption = (
                    f"🚨 <b>Stream Update Error</b>\n"
                    f"📍 <b>Update Type:</b> <code>{type(update).__name__}</code>\n"
                    f"📍 <b>Error Type:</b> <code>{exc_type.__name__}</code>"
                )
                filename = f"update_error_{getattr(update, 'chat_id', 'unknown')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                await send_large_error(full_trace, caption, filename)

        self._update_handler = unified_update_handler
        for assistant in assistants:
            if not getattr(assistant, "_khushi_decorated", False):
                assistant.on_update()(unified_update_handler)
                assistant._khushi_decorated = True


JARVIS = Call()