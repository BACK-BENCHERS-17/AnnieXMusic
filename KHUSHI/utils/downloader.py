import asyncio
import glob as _glob_mod
import os
import re
import shutil
import subprocess
import time
from typing import Dict, List, Optional, Tuple, Union
from urllib.parse import urlparse, parse_qs

import aiofiles
import aiohttp
from aiohttp import TCPConnector
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from KHUSHI.core.dir import DOWNLOAD_DIR as _DOWNLOAD_DIR, CACHE_DIR
from KHUSHI.utils.tuning import CHUNK_SIZE, IS_LOW_RESOURCE, SEM, URL_CACHE_MAX
from KHUSHI.utils.ytdl_smart import (
    _find_cookie_file,
    get_base_ytdlp_opts,
    get_cdn_headers,
    smart_download,
    smart_extract_url,
)
from KHUSHI.logger_setup import LOGGER
from KHUSHI.utils.internal_secret import get_secret
from config import API_KEY, API_URL

USE_API: bool = bool(API_URL and API_KEY)

_AUDIO_ONLY_EXTS = frozenset({".m4a", ".mp3", ".ogg", ".opus", ".aac", ".wav", ".flac"})


def is_valid_video_file(path: str, require_audio: bool = False) -> bool:
    """Return True iff *path* is a non-trivial media file containing a video stream."""
    if not path or not os.path.isfile(path):
        return False
    try:
        if os.path.getsize(path) <= 4096:
            return False
    except OSError:
        return False
    ext = os.path.splitext(path)[1].lower()
    if ext in _AUDIO_ONLY_EXTS:
        return False
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return ext in (".mp4", ".mkv", ".mov")
    try:
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type",
                "-of",
                "csv=p=0",
                path,
            ],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if proc.returncode != 0:
            return False
        streams = {line.strip().lower() for line in (proc.stdout or "").splitlines() if line.strip()}
        if "video" not in streams:
            return False
        if require_audio and "audio" not in streams:
            return False
        return True
    except Exception:
        return ext in (".mp4", ".mkv", ".mov")


def find_valid_video_file(video_id: str, require_audio: bool = False) -> Optional[str]:
    """Locate a cached local video file for *video_id* that genuinely has a video stream."""
    if not video_id:
        return None
    for ext in ("mp4", "mkv", "mov", "webm"):
        p = os.path.join(_DOWNLOAD_DIR, f"{video_id}.{ext}")
        if is_valid_video_file(p, require_audio=require_audio):
            return p
    return None

# ── In-process CDN URL cache ──────────────────────────────────────────────────
# Stores (url, ext, expires_at) per video ID.
# Avoids re-extraction when prefetch already resolved the URL.
_url_cache: Dict[str, Tuple[str, str, float]] = {}


def _cache_cdn_url(vid: str, url: str, ext: str = "m4a") -> None:
    """Store a CDN URL in the bounded in-process cache with smart TTL."""
    try:
        qs = parse_qs(urlparse(url).query)
        exp_param = qs.get("expire", [None])[0] or qs.get("exp", [None])[0]
        expires_at = int(exp_param) - 300 if exp_param else time.time() + 3600
    except Exception:
        expires_at = time.time() + 3600
    if len(_url_cache) >= URL_CACHE_MAX:
        now_t = time.time()
        expired = [k for k, (_, _, exp) in _url_cache.items() if exp <= now_t]
        for k in expired:
            _url_cache.pop(k, None)
        while len(_url_cache) >= URL_CACHE_MAX:
            _url_cache.pop(next(iter(_url_cache)), None)
    _url_cache[vid] = (url, ext, expires_at)


def _get_cached_cdn_url(vid: str) -> Optional[Tuple[str, str]]:
    """Return (url, ext) from in-process cache if still valid, else None."""
    cached = _url_cache.get(vid)
    if not cached:
        return None
    url, ext, expires_at = cached
    if time.time() < expires_at:
        return url, ext
    _url_cache.pop(vid, None)
    return None


def _cache_age_seconds(vid: str) -> Optional[int]:
    """Return how long ago this vid was cached in-process (None if not cached)."""
    cached = _url_cache.get(vid)
    if not cached:
        return None
    _, _, expires_at = cached
    # YouTube CDN URLs typically have ~6h validity; derive cached_at from expiry
    cached_at = expires_at - (6 * 3600 - 300)  # subtract our 5-min safety margin
    return max(0, int(time.time() - cached_at))


async def _head_validate_cdn(url: str) -> bool:
    """
    Quick liveness check on a CDN URL — uses Range:bytes=0-0 GET (1.5s cap).
    Returns True if server responds with 200/206 (URL still works), False otherwise.
    Used to detect YouTube revoking a token before its `expire` timestamp.
    """
    try:
        sess = await _get_session()
        timeout = aiohttp.ClientTimeout(total=1.5, connect=1.0)
        headers = get_cdn_headers()
        headers["Range"] = "bytes=0-0"
        async with sess.get(url, headers=headers, timeout=timeout, allow_redirects=True) as resp:
            ok = resp.status in (200, 206)
            if not ok:
                LOGGER(__name__).info(f"[VALIDATE] CDN URL returned {resp.status} — invalidating")
            return ok
    except asyncio.TimeoutError:
        # Treat timeout as alive (server slow but reachable) — avoid false invalidation
        return True
    except Exception as e:
        LOGGER(__name__).debug(f"[VALIDATE] HEAD check exception: {e}")
        return True

async def invalidate_cached_stream(vid: str) -> None:
    """Evict a dead or expired stream URL from in-process and MongoDB caches."""
    if not vid:
        return
    _url_cache.pop(vid, None)
    try:
        from KHUSHI.utils.url_cache import invalidate_url as _mongo_invalidate
        await _mongo_invalidate(vid)
    except Exception:
        pass


# ── Internal webserver API ─────────────────────────────────────────────────
# The built-in aiohttp server uses Render's injected PORT. Keep local and
# hosted callers pointed at the same listener instead of assuming port 5000.
_WEB_PORT = int(
    os.environ.get("PORT")
    or os.environ.get("WEB_PORT")
    or "8080"
)
_YTURL_ENDPOINT = f"http://localhost:{_WEB_PORT}/api/yturl"
_YTDL_ENDPOINT  = f"http://localhost:{_WEB_PORT}/api/ytdl"
_PREPARE_ENDPOINT = f"http://localhost:{_WEB_PORT}/api/prepare"

_inflight: Dict[str, asyncio.Future] = {}
_inflight_lock = asyncio.Lock()

_session: Optional[aiohttp.ClientSession] = None
_session_lock = asyncio.Lock()


def extract_video_id(link: str) -> str:
    if "v=" in link:
        return link.split("v=")[-1].split("&")[0]
    return link.split("/")[-1].split("?")[0]


def file_exists(video_id: str) -> Optional[str]:
    import glob as _glob
    for ext in ("m4a", "mp3", "opus", "ogg", "flac", "webm"):
        # Standard clean filename (current format)
        path = f"{_DOWNLOAD_DIR}/{video_id}.{ext}"
        if os.path.exists(path) and os.path.getsize(path) > 0:
            return path
        # Legacy timestamped filename (vid_ts.ext) — kept for backward compat
        matches = [
            p for p in _glob.glob(f"{_DOWNLOAD_DIR}/{video_id}_*.{ext}")
            if os.path.getsize(p) > 0
        ]
        if matches:
            return max(matches, key=os.path.getmtime)
    return None


def _safe_filename(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]+', "_", (name or "").strip())[:200]


def _ytdlp_base_opts() -> Dict:
    """
    Returns yt-dlp base options using the current best-known working client.
    Powered by SmartYTDL — automatically adapts when YouTube changes its detection.
    """
    opts = get_base_ytdlp_opts(_DOWNLOAD_DIR)
    opts["cachedir"] = str(CACHE_DIR)
    return opts


async def _get_session() -> aiohttp.ClientSession:
    global _session
    if _session and not _session.closed:
        return _session
    async with _session_lock:
        if _session and not _session.closed:
            return _session
        timeout = aiohttp.ClientTimeout(total=600, sock_connect=20, sock_read=60)
        connector = TCPConnector(limit=0, ttl_dns_cache=300, enable_cleanup_closed=True)
        _session = aiohttp.ClientSession(timeout=timeout, connector=connector)
        return _session


async def _convert_webm_to_m4a(src: str, vid: str) -> Optional[str]:
    """Convert a webm/opus file to m4a for reliable NTgCalls VC playback."""
    out = f"{_DOWNLOAD_DIR}/{vid}.m4a"
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", src,
            "-vn", "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            out,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=60)
        if proc.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 0:
            try:
                os.remove(src)
            except Exception:
                pass
            LOGGER(__name__).info(f"[CONV] webm→m4a ok: {out}")
            return out
        LOGGER(__name__).warning(f"[CONV] webm→m4a failed for {vid}: {stderr.decode()[:200]}")
    except Exception as e:
        LOGGER(__name__).warning(f"[CONV] webm→m4a exception for {vid}: {e}")
    return None


async def download_from_cdn_url(vid: str, stream_url: str, ext: str, headers: dict = None) -> Optional[str]:
    """Download complete audio from a CDN URL to local disk with Content-Length & Range-resume guard."""
    out_path = f"{_DOWNLOAD_DIR}/{vid}.{ext}"
    if os.path.exists(out_path) and os.path.getsize(out_path) > 8192:
        return out_path
    tmp_path = out_path + ".tmp"
    try:
        if headers is None:
            headers = get_cdn_headers()
        timeout = aiohttp.ClientTimeout(total=90, connect=10)
        total = 0
        expected_total = 0
        async with aiohttp.ClientSession(timeout=timeout) as sess:
            for attempt in range(3):
                req_headers = dict(headers)
                if total > 0:
                    req_headers["Range"] = f"bytes={total}-"
                async with sess.get(stream_url, headers=req_headers) as resp:
                    if resp.status not in (200, 206):
                        if attempt == 0:
                            LOGGER(__name__).warning(f"[CDN] Bad status {resp.status} for {vid}")
                            return None
                        break
                    if attempt == 0:
                        try:
                            expected_total = int(resp.headers.get("Content-Length") or 0)
                        except (TypeError, ValueError):
                            expected_total = 0
                    elif resp.status == 200 and total > 0:
                        # Server ignored Range and restarted from byte 0
                        total = 0
                        try:
                            expected_total = int(resp.headers.get("Content-Length") or 0)
                        except (TypeError, ValueError):
                            expected_total = 0
                    mode = "ab" if (total > 0 and resp.status == 206) else "wb"
                    async with aiofiles.open(tmp_path, mode) as f:
                        async for chunk in resp.content.iter_chunked(CHUNK_SIZE):
                            if chunk:
                                await f.write(chunk)
                                total += len(chunk)
                if expected_total <= 0 or total >= expected_total:
                    break
                LOGGER(__name__).warning(
                    f"[CDN] Truncated transfer for {vid} ({total}/{expected_total}B), resuming ({attempt + 1}/2)"
                )

        if expected_total > 0 and total < expected_total:
            LOGGER(__name__).warning(
                f"[CDN] Incomplete audio discarded for {vid} ({total}/{expected_total}B)"
            )
            return None

        if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 4096:
            os.replace(tmp_path, out_path)
            if ext == "webm":
                converted = await _convert_webm_to_m4a(out_path, vid)
                if converted:
                    return converted
            return out_path
    except Exception as e:
        LOGGER(__name__).warning(f"[CDN] Download failed for {vid}: {e}")
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
    return None


async def api_get_stream_url(vid: str) -> Optional[Tuple[str, str]]:
    """
    Call the internal webserver API to get a stream URL.
    Returns (url, ext) on success, None on failure.
    """
    try:
        params = {"v": vid, "key": get_secret()}
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as sess:
            async with sess.get(_YTURL_ENDPOINT, params=params) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
                url = data.get("url", "")
                ext = data.get("ext", "m4a")
                if url:
                    return url, ext
    except Exception as e:
        LOGGER(__name__).debug(f"api_get_stream_url failed for {vid}: {e}")
    return None


async def api_download_song(link: str) -> Optional[str]:
    if not USE_API:
        return None
    vid = extract_video_id(link)
    poll_url = f"{API_URL}/song/{vid}?api={API_KEY}"
    try:
        session = await _get_session()
        while True:
            async with session.get(poll_url) as r:
                if r.status != 200:
                    return None
                data = await r.json()
                s = str(data.get("status", "")).lower()
                if s == "downloading":
                    await asyncio.sleep(1.5)
                    continue
                if s != "done":
                    return None
                dl = data.get("link")
                fmt = str(data.get("format", "mp3")).lower()
                out_path = f"{_DOWNLOAD_DIR}/{vid}.{fmt}"
                async with session.get(dl) as fr:
                    if fr.status != 200:
                        return None
                    async with aiofiles.open(out_path, "wb") as f:
                        async for chunk in fr.content.iter_chunked(CHUNK_SIZE):
                            if not chunk:
                                break
                            await f.write(chunk)
                return out_path
    except Exception:
        return None


async def _with_sem(coro):
    async with SEM:
        return await coro


async def _dedup(key: str, runner):
    async with _inflight_lock:
        fut = _inflight.get(key)
        if fut:
            return await fut
        fut = asyncio.get_running_loop().create_future()
        _inflight[key] = fut
    try:
        res = await runner()
        fut.set_result(res)
        return res
    except Exception as e:
        fut.set_exception(e)
        raise e
    finally:
        async with _inflight_lock:
            _inflight.pop(key, None)


async def yt_dlp_download(
    link: str, type: str, format_id: str = None, title: str = None
) -> Optional[str]:
    loop = asyncio.get_running_loop()
    vid = extract_video_id(link)

    def _do_smart_download(link, fmt, out_path_prefix=None):
        """
        Use SmartYTDL for robust multi-client download.
        Tries cached best client first, then probes all others if needed.
        """
        result = smart_download(vid, _DOWNLOAD_DIR, fmt)
        if result:
            return result
        # Last resort: try the yt-dlp base opts as well (includes top 3 clients)
        opts = _ytdlp_base_opts()
        opts["format"] = fmt
        if out_path_prefix:
            opts["outtmpl"] = f"{_DOWNLOAD_DIR}/{out_path_prefix}.%(ext)s"
        try:
            with YoutubeDL(opts) as ydl:
                ydl.download([link])
        except Exception as e:
            LOGGER(__name__).error(f"[DL] Final fallback failed for {vid}: {e}")
        return file_exists(vid)

    if type == "audio":
        key = f"a:{link}"

        async def run():
            fmt = "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best"
            res = await _with_sem(loop.run_in_executor(None, _do_smart_download, link, fmt))
            return res

        return await _dedup(key, run)

    if type == "video":
        key = f"v:{link}"

        async def run():
            formats = (
                (
                    "18/best[height<=480][ext=mp4]/best[height<=480]/bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best",
                    "bestvideo[height<=480]+bestaudio/best[height<=480]/best",
                    "best[height<=720]/best",
                )
                if IS_LOW_RESOURCE
                else (
                    "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio/best[height<=720]/best",
                    "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
                    "bestvideo+bestaudio/best",
                )
            )

            def _video_file_exists(video_id: str) -> Optional[str]:
                """Check for genuine video files specifically — never return audio-only m4a/webm."""
                return find_valid_video_file(video_id)

            def _do():
                # Check if a genuine video file already exists before re-downloading
                existing = _video_file_exists(vid)
                if existing:
                    LOGGER(__name__).info(f"[DL] Video cache hit: {existing}")
                    return existing

                # Try SmartYTDL multi-client video race first (ios_producer, android_vr, etc.)
                _smart_fmt = (
                    "18/best[height<=480][ext=mp4]/best[height<=480]/bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best"
                    if IS_LOW_RESOURCE
                    else "18/best[height<=720][ext=mp4]/best[height<=720]/bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best"
                )
                try:
                    smart_vid = smart_download(
                        vid,
                        _DOWNLOAD_DIR,
                        _smart_fmt,
                    )
                    verified_smart = _video_file_exists(vid) or (
                        smart_vid if smart_vid and is_valid_video_file(smart_vid) else None
                    )
                    if verified_smart:
                        LOGGER(__name__).info(f"[DL] SmartYTDL video ok: {verified_smart}")
                        return verified_smart
                except Exception as _sv_err:
                    LOGGER(__name__).debug(f"[DL] SmartYTDL video fallback error for {vid}: {_sv_err}")

                cookie_file = _find_cookie_file()
                last_error = None
                cookie_modes = [None]
                if cookie_file:
                    cookie_modes.append(cookie_file)

                for cookie in cookie_modes:
                    for fmt in formats:
                        opts = _ytdlp_base_opts()
                        opts.update({
                            "format": fmt,
                            "prefer_ffmpeg": True,
                            "merge_output_format": "mp4",
                        })
                        if cookie:
                            opts["cookiefile"] = cookie
                        try:
                            with YoutubeDL(opts) as ydl:
                                ydl.download([link])
                        except Exception as e:
                            last_error = e
                            LOGGER(__name__).debug(
                                f"[DL] Video attempt failed for {vid} "
                                f"(cookies={'yes' if cookie else 'no'}, format={fmt}): {e}"
                            )
                            continue

                        downloaded = _video_file_exists(vid)
                        if downloaded:
                            LOGGER(__name__).info(
                                f"[DL] Video download succeeded for {vid} "
                                f"(cookies={'yes' if cookie else 'no'}, format={fmt})"
                            )
                            return downloaded

                LOGGER(__name__).warning(
                    f"[DL] Video download failed for {vid} after format/cookie fallbacks: "
                    f"{last_error.__class__.__name__ if last_error else 'no video output'}: "
                    f"{last_error or 'no video file produced'}"
                )

                # Return video file specifically — do NOT fall back to audio-only m4a
                return _video_file_exists(vid)

            return await _with_sem(loop.run_in_executor(None, _do))

        return await _dedup(key, run)

    if type == "song_video" and format_id and title:
        safe_title = _safe_filename(title)
        key = f"sv:{link}:{format_id}:{safe_title}"

        async def run():
            def _do():
                fmt = f"{format_id}+bestaudio[ext=m4a]/{format_id}+bestaudio/bestvideo[height<=720]+bestaudio/best"
                opts = _ytdlp_base_opts()
                opts.update({
                    "format": fmt,
                    "outtmpl": f"{_DOWNLOAD_DIR}/{safe_title}.%(ext)s",
                    "prefer_ffmpeg": True,
                    "merge_output_format": "mp4",
                    "postprocessors": [{"key": "FFmpegVideoConvertor", "preferedformat": "mp4"}],
                })
                try:
                    with YoutubeDL(opts) as ydl:
                        ydl.extract_info(link, download=True)
                except DownloadError as de:
                    try:
                        opts["format"] = "bestvideo[height<=720]+bestaudio/best"
                        with YoutubeDL(opts) as ydl:
                            ydl.extract_info(link, download=True)
                    except Exception as fe:
                        LOGGER(__name__).error(f"[DL] song_video fallback: {fe}")
                except Exception as e:
                    LOGGER(__name__).error(f"[DL] song_video: {e}")

                for ext in ("mp4", "mkv", "webm", "mov"):
                    p = f"{_DOWNLOAD_DIR}/{safe_title}.{ext}"
                    if os.path.exists(p) and os.path.getsize(p) > 0:
                        return p
                return None

            return await _with_sem(loop.run_in_executor(None, _do))

        return await _dedup(key, run)

    if type == "song_audio" and format_id and title:
        safe_title = _safe_filename(title)
        key = f"sa:{link}:{format_id}:{safe_title}"

        async def run():
            def _do():
                opts = _ytdlp_base_opts()
                opts.update({
                    "format": f"{format_id}/bestaudio[ext=m4a]/bestaudio/best",
                    "outtmpl": f"{_DOWNLOAD_DIR}/{safe_title}.%(ext)s",
                })
                try:
                    with YoutubeDL(opts) as ydl:
                        ydl.extract_info(link, download=True)
                except DownloadError as de:
                    LOGGER(__name__).warning(f"[DL] song_audio DownloadError: {de}")
                except Exception as e:
                    LOGGER(__name__).error(f"[DL] song_audio error: {e}")

                for ext in ("m4a", "webm", "opus", "ogg", "mp3"):
                    p = f"{_DOWNLOAD_DIR}/{safe_title}.{ext}"
                    if os.path.exists(p) and os.path.getsize(p) > 0:
                        return p
                return None

            return await _with_sem(loop.run_in_executor(None, _do))

        return await _dedup(key, run)

    return None


async def download_from_own_api(vid: str) -> Optional[str]:
    """Call internal webserver /api/ytdl to download audio as MP3."""
    out_path = f"{_DOWNLOAD_DIR}/{vid}.mp3"
    if os.path.exists(out_path) and os.path.getsize(out_path) > 1024:
        return out_path
    try:
        url = f"{_YTDL_ENDPOINT}?v={vid}&key={get_secret()}"
        timeout = aiohttp.ClientTimeout(total=180, connect=5)
        async with aiohttp.ClientSession(timeout=timeout) as sess:
            async with sess.get(url) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
                path = data.get("path")
                if path and os.path.exists(path) and os.path.getsize(path) > 1024:
                    LOGGER(__name__).info(f"[YTDL-API] MP3 ready: {path}")
                    return path
    except Exception as e:
        LOGGER(__name__).debug(f"[YTDL-API] Failed for {vid}: {e}")
    return None


_bg_download_tasks: Dict[str, asyncio.Task] = {}
_fgs_inflight: Dict[str, asyncio.Task] = {}  # dedup concurrent fast_get_stream calls

_DISK_WARN_PCT  = 85   # warn and skip download above this
_DISK_CLEAN_PCT = 90   # auto-delete oldest files above this


def _free_disk_space_if_needed() -> bool:
    """
    Check disk usage. If above _DISK_CLEAN_PCT, delete the oldest cached audio
    files until usage drops below _DISK_WARN_PCT or no more files remain.
    Returns True if enough space is available, False if still critically full.
    """
    try:
        usage = shutil.disk_usage(_DOWNLOAD_DIR)
        pct = usage.used / usage.total * 100
        if pct < _DISK_WARN_PCT:
            return True
        LOGGER(__name__).warning(f"[Disk] Usage {pct:.1f}% — cleaning old downloads")
        exts = ("m4a", "mp3", "opus", "webm", "mp4")
        files = []
        for ext in exts:
            files.extend(_glob_mod.glob(os.path.join(_DOWNLOAD_DIR, f"*.{ext}")))
        files.sort(key=lambda f: os.path.getmtime(f))
        for f in files:
            try:
                os.remove(f)
                LOGGER(__name__).info(f"[Disk] Removed old file: {f}")
            except Exception:
                pass
            usage = shutil.disk_usage(_DOWNLOAD_DIR)
            pct = usage.used / usage.total * 100
            if pct < _DISK_WARN_PCT:
                break
        return pct < _DISK_CLEAN_PCT
    except Exception as e:
        LOGGER(__name__).debug(f"[Disk] Space check failed: {e}")
        return True


async def _trigger_bg_cache(vid: str) -> None:
    """Start a background download to cache the file locally when resources allow."""
    if IS_LOW_RESOURCE:
        # On Render Free Plan (512MB RAM / 0.1 vCPU), skip redundant full-file
        # background downloads so live FFmpeg VC playback never gets CPU-throttled.
        try:
            from KHUSHI.core.call import JARVIS as _J
            if _J.active_calls:
                return
        except Exception:
            return
    if file_exists(vid):
        return
    if not _free_disk_space_if_needed():
        LOGGER(__name__).warning(f"[Disk] Skipping BG cache for {vid} — disk critically full")
        return
    if vid in _bg_download_tasks:
        t = _bg_download_tasks[vid]
        if not t.done():
            return

    async def _bg():
        try:
            from KHUSHI.utils.cf_yt_client import CloudflareYouTubeClient

            cf = CloudflareYouTubeClient()
            path = None
            if cf.is_configured:
                try:
                    path = await cf.download_file(
                        vid,
                        download_dir=_DOWNLOAD_DIR,
                        media_type="audio",
                        filename_stem=vid,
                    )
                except Exception as cf_err:
                    LOGGER(__name__).debug(f"[BG-CACHE] CF download failed for {vid}: {cf_err}")

            if not path and not cf.is_configured:
                # Also tell the webserver to download in its own thread pool
                try:
                    params = {"v": vid, "key": get_secret()}
                    timeout = aiohttp.ClientTimeout(total=5)
                    async with aiohttp.ClientSession(timeout=timeout) as s:
                        await s.get(_PREPARE_ENDPOINT, params=params)
                except Exception:
                    pass
                loop = asyncio.get_running_loop()
                fmt = "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best"
                path = await loop.run_in_executor(None, smart_download, vid, _DOWNLOAD_DIR, fmt)

            if path:
                LOGGER(__name__).info(f"[BG-CACHE] Cached for next play: {path}")
                try:
                    from KHUSHI.utils.url_cache import put_file_path as _pfp
                    await _pfp(vid, os.path.abspath(path))
                except Exception:
                    pass
        except asyncio.CancelledError:
            pass
        except Exception as e:
            LOGGER(__name__).debug(f"[BG-CACHE] Failed for {vid}: {e}")
        finally:
            _bg_download_tasks.pop(vid, None)

    task = asyncio.create_task(_bg())
    _bg_download_tasks[vid] = task


async def fast_get_stream(vid: str, *, video: bool = False) -> Optional[str]:
    """
    Return a file path or CDN URL for the given YouTube video ID as fast as possible.

    Priority:
      1. Cached local file             → instant (0 ms)
      2. In-process CDN URL cache      → instant (<1 ms) — set by prefetch or prior plays
      3. MongoDB persistent URL cache  → ~10-50 ms — shared across restarts and all users
      4. Webserver cache + SmartYTDL extraction run IN PARALLEL:
         - Webserver hits  → returns immediately (~10 ms)
         - Webserver miss  → SmartYTDL extraction already running → returns in 5-8 s
      5. Full local download fallback  → only if all extraction paths fail

    Every successfully extracted URL is saved to MongoDB so any future request
    (by any user, even after a restart) for the same song is near-instant.
    """
    from KHUSHI.utils.url_cache import (
        get_url_with_age as _mongo_get_age, put_url as _mongo_put,
        get_file_path as _mongo_get_file, put_file_path as _mongo_put_file,
        invalidate_url as _mongo_invalidate,
    )

    # Stale-cache validation threshold (4 minutes) — matches Worker's 5-min info
    # cache so expired/revoked CDN or proxy URLs are refreshed before playback.
    _STALE_AFTER = 240

    # ── 1. Local file on disk (fastest path) ──────────────────────────────────
    if not video:
        cached = file_exists(vid)
        if cached:
            return cached

    # ── 2. In-process URL cache FIRST (0 ms) + parallel MongoDB file/URL check ─
    if not video:
        hit = _get_cached_cdn_url(vid)
        if hit:
            cdn_url, _ext = hit
            age = _cache_age_seconds(vid) or 0
            if age > _STALE_AFTER:
                if await _head_validate_cdn(cdn_url):
                    LOGGER(__name__).info(f"[FAST] In-process URL hit for {vid} (age={age}s, validated)")
                    asyncio.create_task(_trigger_bg_cache(vid))
                    return cdn_url
                _url_cache.pop(vid, None)
                LOGGER(__name__).info(f"[FAST] In-process URL stale for {vid} (age={age}s) — refreshing")
            else:
                LOGGER(__name__).info(f"[FAST] In-process URL hit for {vid} (age={age}s)")
                asyncio.create_task(_trigger_bg_cache(vid))
                return cdn_url

        try:
            mongo_file, mongo_hit = await asyncio.gather(
                _mongo_get_file(vid),
                _mongo_get_age(vid),
                return_exceptions=True,
            )
            if isinstance(mongo_file, str) and mongo_file:
                LOGGER(__name__).info(f"[FAST] MongoDB FILE cache hit for {vid}: {mongo_file}")
                asyncio.create_task(_trigger_bg_cache(vid))
                return mongo_file
            if isinstance(mongo_hit, tuple) and mongo_hit:
                cdn_url, ext, age = mongo_hit
                if age > _STALE_AFTER:
                    if await _head_validate_cdn(cdn_url):
                        _cache_cdn_url(vid, cdn_url, ext)
                        LOGGER(__name__).info(f"[FAST] MongoDB URL hit for {vid} (age={age}s, validated)")
                        asyncio.create_task(_trigger_bg_cache(vid))
                        return cdn_url
                    asyncio.create_task(_mongo_invalidate(vid))
                    LOGGER(__name__).info(f"[FAST] MongoDB URL stale for {vid} (age={age}s) — refreshing")
                else:
                    _cache_cdn_url(vid, cdn_url, ext)
                    LOGGER(__name__).info(f"[FAST] MongoDB URL hit for {vid} (age={age}s)")
                    asyncio.create_task(_trigger_bg_cache(vid))
                    return cdn_url
        except Exception as e:
            LOGGER(__name__).debug(f"[FAST] MongoDB cache check failed for {vid}: {e}")

    # ── Slow path: deduplicate concurrent calls for the same video ID ────────────
    # When play.py fires fast_get_stream as a background task AND YouTube.download()
    # calls it simultaneously, they share the same in-flight task instead of running
    # two independent extractions. This eliminates the duplicate SmartYTDL race and
    # shaves 1-3 seconds off first-play latency on cache miss.
    inflight_key = f"v:{vid}" if video else vid
    existing = _fgs_inflight.get(inflight_key)
    if existing and not existing.done():
        LOGGER(__name__).info(f"[FAST] Sharing in-flight extraction for {vid}")
        try:
            return await asyncio.shield(existing)
        except Exception:
            pass

    async def _slow_extract() -> Optional[str]:
        from KHUSHI.utils.url_cache import put_url as _put_url
        loop = asyncio.get_running_loop()

        async def _webserver_check():
            try:
                result = await api_get_stream_url(vid)
                if result:
                    cdn_url, ext = result
                    _cache_cdn_url(vid, cdn_url, ext)
                    asyncio.create_task(_put_url(vid, cdn_url, ext))
                    LOGGER(__name__).info(f"[FAST] Webserver cache hit for {vid}")
                    return cdn_url
            except Exception as e:
                LOGGER(__name__).debug(f"[FAST] Webserver URL cache miss for {vid}: {e}")
            return None

        async def _extract():
            try:
                info = await loop.run_in_executor(None, smart_extract_url, vid)
                if info and info.get("url"):
                    cdn_url = info["url"]
                    ext = info.get("ext", "m4a")
                    _cache_cdn_url(vid, cdn_url, ext)
                    asyncio.create_task(_put_url(vid, cdn_url, ext))
                    LOGGER(__name__).info(
                        f"[FAST] SmartYTDL extracted URL for {vid} via {info.get('client', '?')}"
                    )
                    return cdn_url
            except Exception as e:
                LOGGER(__name__).debug(f"[FAST] URL extraction failed for {vid}: {e}")
            return None

        async def _cf_worker_check():
            from KHUSHI.utils.cf_yt_client import CloudflareYouTubeClient

            cf = CloudflareYouTubeClient()
            if not cf.is_configured:
                return None
            media_type = "video" if video else "audio"
            try:
                stream_url = await cf.get_stream_url(vid, media_type=media_type, prefer_proxy=True)
                if stream_url:
                    ext = "mp4" if video else "m4a"
                    if not video:
                        _cache_cdn_url(vid, stream_url, ext)
                        asyncio.create_task(_put_url(vid, stream_url, ext))
                    LOGGER(__name__).info(f"[FAST] CF Worker stream hit for {vid} ({media_type})")
                    return stream_url
            except Exception as e:
                LOGGER(__name__).debug(f"[FAST] CF Worker stream miss for {vid}: {e}")
            return None

        from KHUSHI.utils.cf_yt_client import CloudflareYouTubeClient

        cf = CloudflareYouTubeClient()
        url = None
        if cf.is_configured:
            url = await _cf_worker_check()

        if not url:
            tasks = []
            if not video:
                tasks.append(asyncio.create_task(_webserver_check()))
                tasks.append(asyncio.create_task(_extract()))
            for coro in asyncio.as_completed(tasks):
                try:
                    result = await coro
                    if result:
                        url = result
                        break
                except Exception:
                    pass
            for t in tasks:
                if not t.done():
                    t.cancel()

        if url:
            if video and str(url).startswith("http"):
                local_mp4 = os.path.join(_DOWNLOAD_DIR, f"{vid}.mp4")
                if os.path.isfile(local_mp4) and os.path.getsize(local_mp4) > 32768:
                    return local_mp4
                try:
                    sess = await _get_session()
                    tmp_mp4 = local_mp4 + ".tmp"
                    async with sess.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=aiohttp.ClientTimeout(total=25)) as _r:
                        if _r.status in (200, 206):
                            with open(tmp_mp4, "wb") as _fp:
                                async for _chunk in _r.content.iter_chunked(262144):
                                    if _chunk:
                                        _fp.write(_chunk)
                            if os.path.isfile(tmp_mp4) and os.path.getsize(tmp_mp4) > 32768:
                                os.replace(tmp_mp4, local_mp4)
                                return local_mp4
                except Exception:
                    pass
                finally:
                    try:
                        if os.path.exists(local_mp4 + ".tmp"):
                            os.remove(local_mp4 + ".tmp")
                    except Exception:
                        pass
            if not video and not cf.is_configured:
                asyncio.create_task(_trigger_bg_cache(vid))
            return url

        if video:
            cached_vid = find_valid_video_file(vid)
            if cached_vid:
                return cached_vid
            link_full = f"https://www.youtube.com/watch?v={vid}"
            path = await yt_dlp_download(link_full, type="video")
            return path

        # Check if background cache completed during URL extraction
        cached_now = file_exists(vid)
        if cached_now:
            LOGGER(__name__).info(f"[FAST] BG cache hit after extraction for {vid}")
            return cached_now

        # Wait for in-flight BG download task — avoids duplicate full download
        bg_task = _bg_download_tasks.get(vid)
        if bg_task and not bg_task.done():
            LOGGER(__name__).info(f"[FAST] Waiting for in-flight BG task for {vid}")
            try:
                await asyncio.wait_for(asyncio.shield(bg_task), timeout=35.0)
            except Exception:
                pass
            cached_after_bg = file_exists(vid)
            if cached_after_bg:
                LOGGER(__name__).info(f"[FAST] BG task completed, using: {cached_after_bg}")
                return cached_after_bg

        # Full download fallback (only if BG task also failed or doesn't exist)
        LOGGER(__name__).warning(f"[FAST] All URL methods failed for {vid}, falling back to full download")
        link_full = f"https://www.youtube.com/watch?v={vid}"
        path = await download_audio_concurrent(link_full)
        if path:
            LOGGER(__name__).info(f"[FAST] Fallback download done: {path}")
        return path

    task = asyncio.create_task(_slow_extract())
    _fgs_inflight[inflight_key] = task
    try:
        return await task
    except Exception:
        return None
    finally:
        _fgs_inflight.pop(inflight_key, None)


def _kick_bg_download(vid: str, link: str) -> None:
    """Fire-and-forget background download to cache the file locally."""
    if vid in _bg_download_tasks:
        t = _bg_download_tasks[vid]
        if not t.done():
            return

    async def _bg():
        try:
            loop = asyncio.get_running_loop()
            fmt = "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best"
            path = await loop.run_in_executor(None, smart_download, vid, _DOWNLOAD_DIR, fmt)
            if path:
                LOGGER(__name__).info(f"[BG-DL] Cached for future plays: {path}")
        except Exception as e:
            LOGGER(__name__).debug(f"[BG-DL] Background download failed for {vid}: {e}")
        finally:
            _bg_download_tasks.pop(vid, None)

    try:
        task = asyncio.get_event_loop().create_task(_bg())
        _bg_download_tasks[vid] = task
    except Exception:
        pass


async def download_audio_concurrent(link: str) -> Optional[str]:
    """
    Main audio download function — parallel CDN + direct download race.

    Flow:
    1. File cache — instant if already downloaded
    2. CDN path + Direct download run IN PARALLEL — first to finish wins
       CDN path: Internal /api/yturl → CDN download (near-instant on cache hit)
                 Fallback: fresh SmartYTDL URL extract → CDN download
       Direct:   SmartYTDL direct yt-dlp download (always works, 10-25s)
    3. External API race (only if API_URL configured)

    Parallel approach ensures: if CDN gets 403 after 2s, direct download
    is already 2s into its run → total wait ~15s instead of 40-50s.
    """
    vid = extract_video_id(link)
    cached = file_exists(vid)
    if cached:
        return cached

    key = f"rac:{link}"

    async def run():
        from KHUSHI.utils.cf_yt_client import CloudflareYouTubeClient

        cf = CloudflareYouTubeClient()
        if cf.is_configured:
            try:
                cf_path = await cf.download_file(
                    vid,
                    download_dir=_DOWNLOAD_DIR,
                    media_type="audio",
                    filename_stem=vid,
                )
                if cf_path:
                    return cf_path
            except Exception as e:
                LOGGER(__name__).debug(f"[CF-DL] Failed for {vid}, falling back: {e}")

        loop = asyncio.get_running_loop()
        from KHUSHI.utils.ytdl_smart import _CLIENT_UA, _JSLESS_CLIENTS

        def _client_headers(client: str) -> dict:
            """Return CDN headers matching the client that extracted the URL."""
            ua = _CLIENT_UA.get(client, _CLIENT_UA.get("android_vr", ""))
            return {
                "User-Agent": ua,
                "Accept": "*/*",
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "identity",
                "Referer": "https://www.youtube.com/",
                "Origin": "https://www.youtube.com",
            }

        # ── CDN path (fast — tries cached URL then fresh extract) ──────────
        async def _cdn_path() -> Optional[str]:
            # Step A: Cached URL from internal webserver
            try:
                result = await api_get_stream_url(vid)
                if result:
                    cdn_url, ext = result
                    local = await download_from_cdn_url(vid, cdn_url, ext)
                    if local:
                        LOGGER(__name__).info(f"[OWN-API] CDN download ok: {local}")
                        return local
                    LOGGER(__name__).info(f"[OWN-API] CDN blocked, falling through for {vid}")
            except Exception as e:
                LOGGER(__name__).debug(f"[OWN-API] yturl failed for {vid}: {e}")

            # Step B: Fresh SmartYTDL extract → CDN download with matching headers
            try:
                info = await loop.run_in_executor(None, smart_extract_url, vid)
                if info:
                    cdn_url = info["url"]
                    ext = info["ext"]
                    client = info.get("client", "android_vr")
                    _cache_cdn_url(vid, cdn_url, ext)
                    hdrs = _client_headers(client)
                    local = await download_from_cdn_url(vid, cdn_url, ext, headers=hdrs)
                    if local:
                        LOGGER(__name__).info(
                            f"[SMART] CDN download ok via {client}: {local}"
                        )
                        return local
                    LOGGER(__name__).info(f"[SMART] CDN blocked for {vid}")
            except Exception as e:
                LOGGER(__name__).debug(f"[SMART] URL extract failed for {vid}: {e}")

            return None

        # ── Direct download (reliable but slower — yt-dlp handles everything) ─
        async def _direct_path() -> Optional[str]:
            try:
                fmt = "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best"
                path = await loop.run_in_executor(None, smart_download, vid, _DOWNLOAD_DIR, fmt)
                if path:
                    LOGGER(__name__).info(f"[SMART] Direct download ok: {path}")
                    return path
            except Exception as e:
                LOGGER(__name__).debug(f"[SMART] Direct download failed for {vid}: {e}")
            return None

        # ── Race: CDN and Direct in parallel — whoever finishes first wins ──
        cdn_task    = asyncio.create_task(_cdn_path())
        direct_task = asyncio.create_task(_direct_path())

        done, pending = await asyncio.wait(
            {cdn_task, direct_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for t in done:
            try:
                res = t.result()
                if res:
                    for p in pending:
                        p.cancel()
                    return res
            except Exception:
                pass

        # One task finished with None — wait for the other
        for p in pending:
            try:
                res = await p
                if res:
                    return res
            except Exception:
                pass

        # ── External API race (only if configured) ──────────────────────────
        if USE_API:
            try:
                yt_task  = asyncio.create_task(yt_dlp_download(link, type="audio"))
                api_task = asyncio.create_task(api_download_song(link))
                done2, pending2 = await asyncio.wait(
                    {yt_task, api_task}, return_when=asyncio.FIRST_COMPLETED
                )
                for t in done2:
                    try:
                        res = t.result()
                        if res:
                            for p in pending2:
                                p.cancel()
                            return res
                    except Exception:
                        pass
                for p in pending2:
                    try:
                        res = await p
                        if res:
                            return res
                    except Exception:
                        pass
            except Exception as e:
                LOGGER(__name__).debug(f"[API-RACE] Failed for {vid}: {e}")

        LOGGER(__name__).error(f"[DL] All methods failed for {vid}")
        return None

    return await _dedup(key, lambda: _with_sem(run()))
