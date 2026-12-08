import asyncio
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

import yt_dlp
from pyrogram.enums import MessageEntityType
from pyrogram.types import Message
from youtubesearchpython.__future__ import VideosSearch

from KHUSHI.core.dir import DOWNLOAD_DIR
from KHUSHI.logger_setup import LOGGER
from KHUSHI.utils.cf_yt_client import CloudflareYouTubeClient, get_shared_http_session
from KHUSHI.utils.downloader import (
    _cache_cdn_url,
    extract_video_id,
    fast_get_stream,
    find_valid_video_file,
    yt_dlp_download,
)
from KHUSHI.utils.errors import capture_internal_err
from KHUSHI.utils.formatters import time_to_seconds
from KHUSHI.utils.tuning import IS_LOW_RESOURCE, YTDLP_TIMEOUT, YOUTUBE_META_MAX, YOUTUBE_META_TTL
from KHUSHI.utils.yt_api import is_api_available, yt_api_search, yt_api_video_details
from KHUSHI.utils.ytdl_smart import _find_cookie_file

_cache: Dict[str, Tuple[float, List[Dict]]] = {}
_cache_lock = asyncio.Lock()
_formats_cache: Dict[str, Tuple[float, List[Dict], str]] = {}
_formats_lock = asyncio.Lock()
_video_url_cache: Dict[str, Tuple[str, float]] = {}
_cookie_file_cache: Optional[str] = None

cf_client = CloudflareYouTubeClient()


def _warm_worker_stream_caches(info: Dict) -> None:
    vid = info.get("id")
    if not vid:
        return
    audio_url = info.get("audio_stream_url")
    if isinstance(audio_url, str) and audio_url:
        ext = (info.get("best_audio") or {}).get("ext") or "m4a"
        _cache_cdn_url(vid, audio_url, ext)
    video_url = info.get("video_stream_url")
    if isinstance(video_url, str) and video_url:
        _video_url_cache[vid] = (video_url, time.time() + 3300)
    try:
        from KHUSHI.utils.stream_hints import record_info_payload
        record_info_payload(info)
    except Exception:
        pass


def _warm_stream_payload(payload: Optional[Dict]) -> None:
    if not isinstance(payload, dict):
        return
    vid = payload.get("id")
    if not vid:
        return
    direct_url = payload.get("stream_url")
    proxy_url = payload.get("proxy_stream_url")
    if payload.get("is_live") and payload.get("hls_manifest_url"):
        stream_url = payload.get("hls_manifest_url")
    elif direct_url and not any(h in str(direct_url) for h in ("googlevideo.com", "youtube.com")):
        stream_url = direct_url
    else:
        stream_url = proxy_url or direct_url
    if not isinstance(stream_url, str) or not stream_url:
        return
    if payload.get("type") == "video":
        _video_url_cache[vid] = (stream_url, time.time() + 3300)
    else:
        _cache_cdn_url(vid, stream_url, payload.get("ext") or "m4a")
    try:
        from KHUSHI.utils.stream_hints import record_stream_payload
        record_stream_payload(payload)
    except Exception:
        pass


def invalidate_video_cache(vid: str) -> None:
    if vid:
        _video_url_cache.pop(vid, None)


async def _fetch_oembed_meta(video_id: str) -> Optional[Dict]:
    """Fast metadata-only fallback via YouTube oEmbed when player extraction is unavailable."""
    if not video_id:
        return None
    try:
        session = await get_shared_http_session()
        watch_url = f"https://www.youtube.com/watch?v={video_id}"
        async with session.get(
            "https://www.youtube.com/oembed",
            params={"url": watch_url, "format": "json"},
            timeout=3.5,
        ) as resp:
            if resp.status != 200:
                return None
            data = await resp.json(content_type=None)
            title = (data or {}).get("title")
            if not title:
                return None
            return {
                "id": video_id,
                "title": title,
                "duration": "0:00",
                "duration_sec": 0,
                "thumb": (data.get("thumbnail_url") or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg").split("?")[0],
            }
    except Exception:
        return None


async def _direct_video_fallback(link: str) -> Optional[str]:
    """Resolve a playable MP4 URL directly from the bot host when Worker/yt-dlp cannot extract video."""
    vid = extract_video_id(link)
    watch_url = f"https://www.youtube.com/watch?v={vid}" if vid else link
    if not watch_url.startswith("http"):
        return None
    from urllib.parse import quote as _q

    endpoints = [
        f"https://apis.davidcyriltech.my.id/download/ytmp4?url={_q(watch_url, safe='')}",
        f"https://apis.davidcyriltech.my.id/download/ytmp4?url={_q(watch_url, safe='')}&quality=360",
    ]
    try:
        session = await get_shared_http_session()
    except Exception:
        return None

    for endpoint in endpoints:
        try:
            async with session.get(
                endpoint,
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                timeout=9.0,
            ) as resp:
                if resp.status != 200:
                    continue
                payload = await resp.json(content_type=None)
            res_obj = (payload or {}).get("result") or {}
            dl_url = res_obj.get("download_url") or res_obj.get("url")
            if not (payload or {}).get("success") or not dl_url:
                continue
            async with session.get(
                dl_url,
                headers={"Range": "bytes=0-511", "User-Agent": "Mozilla/5.0"},
                timeout=4.5,
            ) as probe:
                ctype = (probe.headers.get("Content-Type") or "").lower()
                if probe.status in (200, 206) and "text/html" not in ctype and "application/json" not in ctype:
                    return dl_url
        except Exception:
            continue
    return None


def _resolve_cookie_file() -> Optional[str]:
    global _cookie_file_cache
    smart_cookie = _find_cookie_file()
    if smart_cookie:
        return smart_cookie

    if _cookie_file_cache and Path(_cookie_file_cache).is_file():
        return _cookie_file_cache

    explicit_path = os.getenv("YT_COOKIEFILE", "").strip()
    if explicit_path and Path(explicit_path).is_file():
        _cookie_file_cache = explicit_path
        return _cookie_file_cache

    raw_cookies = os.getenv("YT_COOKIES", "").strip()
    if not raw_cookies:
        return None

    normalized = raw_cookies.replace("\\n", "\n")
    fd, path = tempfile.mkstemp(prefix="khushi_yt_cookies_", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as fp:
        fp.write(normalized)
        if not normalized.endswith("\n"):
            fp.write("\n")
    _cookie_file_cache = path
    return _cookie_file_cache


def _format_duration_str(raw_duration: Union[int, float, str, None]) -> Tuple[Optional[str], int]:
    if isinstance(raw_duration, (int, float)):
        secs = max(0, int(raw_duration))
        hrs, rem = divmod(secs, 3600)
        mins, s = divmod(rem, 60)
        text = f"{hrs}:{mins:02d}:{s:02d}" if hrs > 0 else f"{mins}:{s:02d}"
        return text, secs
    if isinstance(raw_duration, str) and raw_duration.strip():
        return raw_duration.strip(), int(time_to_seconds(raw_duration.strip()) or 0)
    return None, 0


def _ydl_base_opts() -> Dict:
    opts: Dict = {
        "quiet": True,
        "no_warnings": True,
        "nocheckcertificate": True,
        "geo_bypass": True,
        "source_address": "0.0.0.0",
        "remote_components": ["ejs:github"],
    }

    cookie_file = _resolve_cookie_file()
    if cookie_file:
        opts["cookiefile"] = cookie_file
        opts["extractor_args"] = {
            "youtube": {
                "player_client": ["tv_samsung", "web_embedded", "web"],
                "skip": ["hls", "translated_subs"],
            }
        }
    else:
        opts["extractor_args"] = {
            "youtube": {
                "player_client": ["ios_producer", "android", "tv_samsung", "web"],
                "skip": ["hls", "translated_subs"],
            }
        }

    proxy = (os.getenv("YT_PROXY") or os.getenv("YTDL_PROXY") or "").strip()
    if proxy:
        opts["proxy"] = proxy

    return opts


def _extract_info_sync(link: str, opts: Optional[Dict] = None) -> Optional[Dict]:
    final_opts = _ydl_base_opts()
    if link.startswith("ytsearch"):
        final_opts.pop("extractor_args", None)
    if opts:
        final_opts.update(opts)
    with yt_dlp.YoutubeDL(final_opts) as ydl:
        return ydl.extract_info(link, download=False)


async def _extract_info(link: str, opts: Optional[Dict] = None) -> Optional[Dict]:
    try:
        return await asyncio.wait_for(asyncio.to_thread(_extract_info_sync, link, opts), timeout=YTDLP_TIMEOUT)
    except Exception:
        return None


def _pick_stream_url(info: Dict) -> Optional[str]:
    if not info:
        return None
    if info.get("url"):
        return info["url"]
    requested_downloads = info.get("requested_downloads") or []
    if len(requested_downloads) == 1 and requested_downloads[0].get("url"):
        return requested_downloads[0]["url"]
    requested_formats = info.get("requested_formats") or []
    if len(requested_formats) == 1 and requested_formats[0].get("url"):
        return requested_formats[0]["url"]
    return None


def _best_token_result(query: str, entries: List[Dict]) -> Optional[Dict]:
    query_tokens = [re.sub(r"[^a-z0-9]", "", token.lower()) for token in query.split()]
    query_tokens = [token for token in query_tokens if token]
    if not entries or not query_tokens:
        return None

    def score(entry: Dict) -> Tuple[int, int, int]:
        title = re.sub(r"[^a-z0-9]", "", (entry.get("title") or "").lower())
        matched_indexes = [index for index, token in enumerate(query_tokens) if token in title]
        return len(matched_indexes), max(matched_indexes, default=-1), -len(title)

    best = max(entries, key=score)
    return best if score(best)[0] else None


def _normalize_api_results(api_results: List[Dict]) -> List[Dict]:
    normalized = []
    for r in api_results:
        dur_str = r.get("duration", "0:00")
        parts = dur_str.split(":")
        yt_dur = f"{parts[0]}:{parts[1]}" if len(parts) == 2 else dur_str
        normalized.append(
            {
                "id": r.get("id", ""),
                "title": r.get("title", "Unknown"),
                "duration": yt_dur,
                "thumbnails": [{"url": r.get("thumb", "")}],
                "channel": {"name": r.get("channel", "")},
                "link": r.get("url", f"https://www.youtube.com/watch?v={r.get('id', '')}"),
                "thumbnail": r.get("thumb", ""),
                "viewCount": {"short": ""},
            }
        )
    return normalized


@capture_internal_err
async def cached_youtube_search(query: str, *, resolve_media: Optional[str] = None) -> List[Dict]:
    key = f"q:{query}"
    now = time.time()
    async with _cache_lock:
        if key in _cache:
            ts, val = _cache[key]
            if now - ts < YOUTUBE_META_TTL:
                return val
            _cache.pop(key, None)
        if len(_cache) > YOUTUBE_META_MAX:
            _cache.clear()

    _put_search = None
    if not (cf_client.is_configured and resolve_media):
        # ── Check MongoDB persistent search cache (survives restarts) ─────────
        try:
            from KHUSHI.utils.url_cache import get_search as _get_search, put_search as _put_search

            mongo_hit = await _get_search(key)
            if mongo_hit:
                async with _cache_lock:
                    _cache[key] = (now, mongo_hit)
                return mongo_hit
        except Exception:
            _put_search = None

    result: List[Dict] = []

    if cf_client.is_configured:
        try:
            if resolve_media in ("audio", "video"):
                result, top_stream = await cf_client.search_with_resolve(query, limit=5, media_type=resolve_media)
                if top_stream:
                    _warm_stream_payload(top_stream)
            else:
                result = await cf_client.search(query, limit=5)
        except Exception as err:
            LOGGER(__name__).warning(f"CF Worker search failed, falling back: {err}")
        if not result:
            try:
                result = await cf_client.search(query, limit=5)
            except Exception:
                result = []

    if not result and is_api_available():
        try:
            api_results = await yt_api_search(query, max_results=5)
            if api_results:
                result = _normalize_api_results(api_results)
        except Exception:
            pass

    if not result:
        try:
            data = await VideosSearch(query, limit=1).next()
            result = data.get("result", [])
        except Exception:
            result = []

    if result:
        async with _cache_lock:
            _cache[key] = (now, result)
        try:
            if _put_search:
                asyncio.create_task(_put_search(key, result))
        except Exception:
            pass
    return result


class YouTubeAPI:
    def __init__(self) -> None:
        self.base_url = "https://www.youtube.com/watch?v="
        self.playlist_url = "https://youtube.com/playlist?list="
        self._url_pattern = re.compile(r"(?:youtube\.com|youtu\.be)")

    def _prepare_link(self, link: str, videoid: Union[str, bool, None] = None) -> str:
        if isinstance(videoid, str) and videoid.strip():
            link = self.base_url + videoid.strip()
        if "youtu.be" in link:
            link = self.base_url + link.split("/")[-1].split("?")[0]
        elif "youtube.com/shorts/" in link or "youtube.com/live/" in link:
            link = self.base_url + link.split("/")[-1].split("?")[0]
        return link.split("&")[0]

    @capture_internal_err
    async def exists(self, link: str, videoid: Union[str, bool, None] = None) -> bool:
        return bool(self._url_pattern.search(self._prepare_link(link, videoid)))

    @capture_internal_err
    async def url(self, message: Message) -> Optional[str]:
        msgs = [message] + ([message.reply_to_message] if message.reply_to_message else [])
        for msg in msgs:
            text = msg.text or msg.caption or ""
            entities = msg.entities or msg.caption_entities or []
            for ent in entities:
                if ent.type == MessageEntityType.URL:
                    return text[ent.offset : ent.offset + ent.length]
                if ent.type == MessageEntityType.TEXT_LINK:
                    return ent.url
        return None

    @capture_internal_err
    async def _fetch_video_info(self, query: str, *, use_cache: bool = True) -> Optional[Dict]:
        q = self._prepare_link(query)

        if q.startswith("http") and cf_client.is_configured:
            try:
                info = await cf_client.info(q)
                _warm_worker_stream_caches(info)
                return info
            except Exception as err:
                LOGGER(__name__).warning(f"CF Worker info failed, falling back: {err}")

        if q.startswith("http"):
            info = await _extract_info(q, {"skip_download": True})
            if not info:
                video_id = extract_video_id(q)
                if video_id:
                    from KHUSHI.utils.ytdl_smart import smart_extract_url

                    info = await asyncio.to_thread(smart_extract_url, video_id)
            if info:
                dt, _ = _format_duration_str(info.get("duration"))
                return {
                    "id": info.get("id", ""),
                    "title": info.get("title", ""),
                    "duration": dt or "0:00",
                    "thumbnail": info.get("thumbnail", ""),
                    "webpage_url": info.get("webpage_url", q),
                }

        if use_cache and not q.startswith("http"):
            res = await cached_youtube_search(q)
            if res:
                return res[0]

            info = await _extract_info(f"ytsearch1:{q}", {"skip_download": True})
            entries = (info or {}).get("entries") or []
            if entries:
                dt, _ = _format_duration_str(entries[0].get("duration"))
                entries[0]["duration"] = dt
                return entries[0]

            token_entries = []
            for token in q.split():
                if len(token) < 3:
                    continue
                token_info = await _extract_info(f"ytsearch3:{token}", {"skip_download": True})
                token_entries.extend((token_info or {}).get("entries") or [])
            token_match = _best_token_result(q, token_entries)
            if token_match:
                dt, _ = _format_duration_str(token_match.get("duration"))
                token_match["duration"] = dt
                return token_match

            if is_api_available():
                try:
                    api_results = await yt_api_search(q, max_results=1)
                    if api_results:
                        return _normalize_api_results(api_results)[0]
                except Exception:
                    pass
            return None

        try:
            data = await VideosSearch(q, limit=1).next()
            result = data.get("result", [])
            return result[0] if result else None
        except Exception:
            return None

    @capture_internal_err
    async def is_live(self, link: str) -> bool:
        prepared = self._prepare_link(link)
        if cf_client.is_configured:
            try:
                info = await cf_client.info(prepared)
                return bool(info.get("is_live"))
            except Exception:
                pass
        info = await _extract_info(prepared, {"skip_download": True})
        return bool(info and info.get("is_live"))

    async def check_live(self, link: str) -> bool:
        """
        Fast live-stream detector.
        - Instant pattern check for /live/ and /shorts/ URLs (no network call).
        - Falls back to yt-dlp is_live() only for ambiguous watch URLs.
        """
        if "/live/" in link or "youtube.com/live" in link:
            return True
        try:
            return await self.is_live(link)
        except Exception:
            return False

    async def details(
        self,
        link: str,
        videoid: Union[str, bool, None] = None,
        *,
        resolve_media: Optional[str] = None,
    ) -> Tuple[str, Optional[str], int, str, str]:
        if videoid is True and link and not str(link).startswith("http"):
            prepared = self.base_url + str(link).strip()
        else:
            prepared = self._prepare_link(link, videoid)
        if prepared and cf_client.is_configured:
            if not prepared.startswith("http"):
                try:
                    results = await cached_youtube_search(prepared, resolve_media=resolve_media)
                    if results:
                        top = results[0]
                        dt, ds = _format_duration_str(top.get("duration_sec") or top.get("duration"))
                        thumb = (top.get("thumb") or top.get("thumbnail") or "").split("?")[0]
                        return top.get("title", ""), dt, ds, thumb, top.get("id", "")
                except Exception as err:
                    LOGGER(__name__).debug(f"CF Worker search details skipped: {err}")
            try:
                info = await cf_client.info(prepared)
                _warm_worker_stream_caches(info)
                return (
                    info.get("title", ""),
                    info.get("duration"),
                    int(info.get("duration_sec") or 0),
                    (info.get("thumb") or "").split("?")[0],
                    info.get("id", ""),
                )
            except Exception as err:
                LOGGER(__name__).debug(f"CF Worker details skipped: {err}")

        vid = extract_video_id(prepared) if prepared.startswith("http") else None
        if vid and cf_client.is_configured:
            try:
                id_results = await cf_client.search(vid, limit=3)
                matched = next((r for r in id_results if r.get("id") == vid), id_results[0] if id_results else None)
                if matched and matched.get("title"):
                    dt, ds = _format_duration_str(matched.get("duration_sec") or matched.get("duration"))
                    thumb = (matched.get("thumb") or matched.get("thumbnail") or "").split("?")[0]
                    return matched.get("title", ""), dt, ds, thumb, matched.get("id", vid)
            except Exception:
                pass

        if is_api_available():
            try:
                api_vid = vid or extract_video_id(prepared)
                if api_vid:
                    api_info = await yt_api_video_details(api_vid)
                    if api_info:
                        dt, ds = _format_duration_str(api_info.get("duration_sec") or api_info.get("duration"))
                        thumb = (api_info.get("thumb") or "").split("?")[0]
                        return api_info.get("title", ""), dt, ds, thumb, api_info.get("id", api_vid)
            except Exception:
                pass

        info = await self._fetch_video_info(prepared)
        if not info and vid:
            info = await _fetch_oembed_meta(vid)
        if not info:
            LOGGER(__name__).warning(f"YouTube metadata lookup returned no result for: {prepared[:160]}")
            raise ValueError("Video not found")
        dt, ds = _format_duration_str(info.get("duration_sec") or info.get("duration"))
        thumb = (
            info.get("thumb") or info.get("thumbnail") or info.get("thumbnails", [{}])[0].get("url", "")
        ).split("?")[0]
        return info.get("title", ""), dt, ds, thumb, info.get("id", vid or "")

    @capture_internal_err
    async def title(self, link: str, videoid: Union[str, bool, None] = None) -> str:
        info = await self._fetch_video_info(self._prepare_link(link, videoid))
        return info.get("title", "") if info else ""

    @capture_internal_err
    async def duration(self, link: str, videoid: Union[str, bool, None] = None) -> Optional[str]:
        info = await self._fetch_video_info(self._prepare_link(link, videoid))
        if not info:
            return None
        dt, _ = _format_duration_str(info.get("duration"))
        return dt

    @capture_internal_err
    async def thumbnail(self, link: str, videoid: Union[str, bool, None] = None) -> str:
        info = await self._fetch_video_info(self._prepare_link(link, videoid))
        return (
            (info.get("thumb") or info.get("thumbnail") or info.get("thumbnails", [{}])[0].get("url", "")).split("?")[0]
            if info
            else ""
        )

    @capture_internal_err
    async def video(self, link: str, videoid: Union[str, bool, None] = None) -> Tuple[int, str]:
        prepared = self._prepare_link(link, videoid)
        if cf_client.is_configured:
            try:
                stream_url = await cf_client.get_stream_url(prepared, media_type="video", prefer_proxy=True)
                if stream_url:
                    return 1, stream_url
            except Exception as err:
                LOGGER(__name__).warning(f"CF Worker video stream failed, falling back: {err}")

        fb_url = await _direct_video_fallback(prepared)
        if fb_url:
            return 1, fb_url

        info = await _extract_info(
            prepared,
            {
                "format": "best[height<=?720][width<=?1280]/best",
                "skip_download": True,
            },
        )
        stream_url = _pick_stream_url(info or {})
        return (1, stream_url) if stream_url else (0, "Unable to fetch stream URL")

    @capture_internal_err
    async def playlist(self, link: str, limit: int, user_id, videoid: Union[str, bool, None] = None) -> List[str]:
        if videoid:
            link = self.playlist_url + str(videoid)
        link = link.split("&")[0]
        info = await _extract_info(
            link,
            {
                "extract_flat": "in_playlist",
                "skip_download": True,
                "playlistend": limit,
            },
        )
        entries = info.get("entries", []) if info else []
        items = []
        for entry in entries[:limit]:
            vid = entry.get("id")
            if vid:
                items.append(vid)
        return items

    @capture_internal_err
    async def track(self, link: str, videoid: Union[str, bool, None] = None) -> Tuple[Dict, str]:
        prepared = self._prepare_link(link, videoid)
        info = await self._fetch_video_info(prepared)
        if not info:
            ydl_info = await _extract_info(prepared, {"skip_download": True})
            if not ydl_info:
                raise ValueError("Track not found")
            dt, _ = _format_duration_str(ydl_info.get("duration"))
            thumb = (ydl_info.get("thumbnail") or "").split("?")[0]
            details = {
                "title": ydl_info.get("title", ""),
                "link": ydl_info.get("webpage_url", prepared),
                "vidid": ydl_info.get("id", ""),
                "duration_min": dt,
                "thumb": thumb,
            }
            return details, ydl_info.get("id", "")
        dt, _ = _format_duration_str(info.get("duration"))
        thumb = (
            info.get("thumb") or info.get("thumbnail") or info.get("thumbnails", [{}])[0].get("url", "")
        ).split("?")[0]
        details = {
            "title": info.get("title", ""),
            "link": info.get("webpage_url", prepared),
            "vidid": info.get("id", ""),
            "duration_min": dt,
            "thumb": thumb,
        }
        return details, info.get("id", "")

    @capture_internal_err
    async def formats(self, link: str, videoid: Union[str, bool, None] = None) -> Tuple[List[Dict], str]:
        link = self._prepare_link(link, videoid)
        key = f"f:{link}"
        now = time.time()
        async with _formats_lock:
            cached = _formats_cache.get(key)
            if cached and now - cached[0] < YOUTUBE_META_TTL:
                return cached[1], cached[2]

        out: List[Dict] = []
        if cf_client.is_configured:
            try:
                data = await cf_client.formats(link)
                out = data.get("formats", [])
            except Exception as err:
                LOGGER(__name__).warning(f"CF Worker formats failed, falling back: {err}")

        if not out:
            info = await _extract_info(link, {"skip_download": True})
            for fmt in (info or {}).get("formats", []):
                if "dash" in str(fmt.get("format", "")).lower():
                    continue
                size = fmt.get("filesize") or fmt.get("filesize_approx")
                if not size:
                    continue
                if not all(k in fmt for k in ("format", "format_id", "ext", "format_note")):
                    continue
                out.append(
                    {
                        "format": fmt["format"],
                        "filesize": size,
                        "format_id": fmt["format_id"],
                        "ext": fmt["ext"],
                        "format_note": fmt["format_note"],
                        "yturl": link,
                    }
                )

        async with _formats_lock:
            if len(_formats_cache) > YOUTUBE_META_MAX:
                _formats_cache.clear()
            _formats_cache[key] = (now, out, link)

        return out, link

    @capture_internal_err
    async def slider(self, link: str, query_type: int, videoid: Union[str, bool, None] = None) -> Tuple[str, Optional[str], str, str]:
        prepared = self._prepare_link(link, videoid)
        results = await cf_client.search(prepared, limit=10) if cf_client.is_configured else []
        if not results:
            data = await VideosSearch(prepared, limit=10).next()
            results = data.get("result", [])
        if not results or query_type >= len(results):
            raise IndexError(f"Query type index {query_type} out of range (found {len(results)} results)")
        r = results[query_type]
        return (
            r.get("title", ""),
            r.get("duration"),
            (r.get("thumbnail") or r.get("thumbnails", [{}])[0].get("url", "")).split("?")[0],
            r.get("id", ""),
        )

    @capture_internal_err
    async def download(
        self,
        link: str,
        mystic,
        *,
        video: Union[bool, str, None] = None,
        videoid: Union[str, bool, None] = None,
        songaudio: Union[bool, str, None] = None,
        songvideo: Union[bool, str, None] = None,
        format_id: Union[bool, str, None] = None,
        title: Union[bool, str, None] = None,
    ) -> Union[Tuple[str, Optional[bool]], Tuple[None, None]]:
        link = self._prepare_link(link, videoid)
        fmt_id = str(format_id) if isinstance(format_id, str) and format_id else None
        title_str = str(title) if isinstance(title, str) and title else None

        if songvideo:
            if cf_client.is_configured:
                try:
                    p = await cf_client.download_file(
                        link, download_dir=DOWNLOAD_DIR, media_type="video", format_id=fmt_id, title=title_str
                    )
                    return p, True
                except Exception as err:
                    LOGGER(__name__).warning(f"CF Worker songvideo download failed, falling back: {err}")
            p = await yt_dlp_download(link, type="song_video", format_id=format_id, title=title)
            return (p, True) if p else (None, None)

        if songaudio:
            if cf_client.is_configured:
                try:
                    p = await cf_client.download_file(
                        link, download_dir=DOWNLOAD_DIR, media_type="audio", format_id=fmt_id, title=title_str
                    )
                    return p, True
                except Exception as err:
                    LOGGER(__name__).warning(f"CF Worker songaudio download failed, falling back: {err}")
            p = await yt_dlp_download(link, type="song_audio", format_id=format_id, title=title)
            return (p, True) if p else (None, None)

        if video:
            if await self.is_live(link):
                status, stream_url = await self.video(link)
                if status == 1:
                    return stream_url, None
                raise ValueError("Unable to fetch live stream link")
            vid = extract_video_id(link)
            if vid:
                _local_v = find_valid_video_file(vid)
                if _local_v:
                    return _local_v, True

            async def _bg_cache_video_mp4(candidate_url: str, v_id: str) -> None:
                if IS_LOW_RESOURCE or not candidate_url or not v_id:
                    return
                os.makedirs(DOWNLOAD_DIR, exist_ok=True)
                out_mp4 = os.path.join(DOWNLOAD_DIR, f"{v_id}.mp4")
                if os.path.isfile(out_mp4) and os.path.getsize(out_mp4) > 32768:
                    return
                tmp_mp4 = out_mp4 + ".tmp"
                try:
                    import aiohttp as _aio
                    timeout = _aio.ClientTimeout(total=45, connect=8)
                    async with _aio.ClientSession(timeout=timeout) as _s:
                        async with _s.get(candidate_url, headers={"User-Agent": "Mozilla/5.0"}) as _r:
                            if _r.status in (200, 206):
                                with open(tmp_mp4, "wb") as _fp:
                                    async for _chunk in _r.content.iter_chunked(262144):
                                        if _chunk:
                                            _fp.write(_chunk)
                                if os.path.isfile(tmp_mp4) and os.path.getsize(tmp_mp4) > 32768:
                                    os.replace(tmp_mp4, out_mp4)
                except Exception:
                    pass
                finally:
                    try:
                        if os.path.exists(tmp_mp4):
                            os.remove(tmp_mp4)
                    except Exception:
                        pass

            cached_vid = _video_url_cache.get(vid) if vid else None
            if cached_vid and time.time() < cached_vid[1]:
                if vid and not IS_LOW_RESOURCE:
                    asyncio.create_task(_bg_cache_video_mp4(cached_vid[0], vid))
                return cached_vid[0], False
            if cf_client.is_configured:
                try:
                    stream_url = await cf_client.get_stream_url(link, media_type="video", prefer_proxy=True)
                    if stream_url:
                        is_unproxied_gv = "googlevideo.com" in stream_url and "/api/stream" not in stream_url
                        if is_unproxied_gv:
                            from KHUSHI.utils.downloader import _head_validate_cdn
                            if not await _head_validate_cdn(stream_url):
                                stream_url = None
                        if stream_url:
                            if vid:
                                _video_url_cache[vid] = (stream_url, time.time() + 1800)
                                if not IS_LOW_RESOURCE:
                                    asyncio.create_task(_bg_cache_video_mp4(stream_url, vid))
                            return stream_url, False
                except Exception as err:
                    LOGGER(__name__).warning(f"CF Worker video stream failed, falling back: {err}")
            fb_url = await _direct_video_fallback(link)
            if fb_url:
                if vid:
                    _video_url_cache[vid] = (fb_url, time.time() + 1800)
                return fb_url, False
            p = await yt_dlp_download(link, type="video")
            return (p, True) if p else (None, None)

        vid = extract_video_id(link)
        if vid:
            p = await fast_get_stream(vid)
            if p:
                is_local = not p.startswith("http")
                return (p, is_local)

        if cf_client.is_configured:
            try:
                stream_url = await cf_client.get_stream_url(link, media_type="audio", prefer_proxy=True)
                if stream_url:
                    return stream_url, False
            except Exception as err:
                LOGGER(__name__).warning(f"CF Worker audio stream failed, falling back: {err}")

        p = await yt_dlp_download(link, type="audio", title=title)
        return (p, True) if p else (None, None)
