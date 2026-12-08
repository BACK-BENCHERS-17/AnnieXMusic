import asyncio
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import aiohttp

_NO_RETRY_CODES = {"YOUTUBE_BOT_OR_LOGIN_REQUIRED", "EXTRACTION_FAILED", "STREAM_UNAVAILABLE", "NOT_FOUND", "UNAUTHORIZED"}

try:
    from config import CF_YT_API_KEY as _DEFAULT_API_KEY, CF_YT_API_URL as _DEFAULT_API_URL
except Exception:
    _DEFAULT_API_URL = "https://khushi-yt-worker-api.botxcore.workers.dev"
    _DEFAULT_API_KEY = "mine"

_shared_session: Optional[aiohttp.ClientSession] = None
_session_lock = asyncio.Lock()
_inflight_json: Dict[str, asyncio.Task] = {}


async def _get_shared_session() -> aiohttp.ClientSession:
    global _shared_session
    if _shared_session is not None and not _shared_session.closed:
        return _shared_session
    async with _session_lock:
        if _shared_session is not None and not _shared_session.closed:
            return _shared_session
        connector = aiohttp.TCPConnector(
            limit=150,
            limit_per_host=80,
            keepalive_timeout=60,
            ttl_dns_cache=300,
            enable_cleanup_closed=True,
        )
        timeout = aiohttp.ClientTimeout(total=30.0, sock_connect=10.0)
        _shared_session = aiohttp.ClientSession(connector=connector, timeout=timeout)
        return _shared_session


async def get_shared_http_session() -> aiohttp.ClientSession:
    """Expose the shared keep-alive aiohttp ClientSession for high-concurrency reuse."""
    return await _get_shared_session()


def _safe_filename(name: str, ext: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", name).strip()[:100] or "youtube_media"
    clean_ext = re.sub(r"[^a-zA-Z0-9]", "", ext) or "m4a"
    return f"{cleaned}.{clean_ext}"


class CloudflareYouTubeClient:
    """Async keep-alive client for the KHUSHI Cloudflare Worker YouTube API."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout_sec: float = 25.0,
    ) -> None:
        self.base_url = (base_url or os.getenv("CF_YT_API_URL") or _DEFAULT_API_URL).rstrip("/")
        self.api_key = api_key or os.getenv("CF_YT_API_KEY") or _DEFAULT_API_KEY
        self.timeout = aiohttp.ClientTimeout(total=timeout_sec, sock_connect=10.0)

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    def _headers(self) -> Dict[str, str]:
        return {
            "X-API-Key": self.api_key,
            "Accept": "application/json",
        }

    async def _get_json(self, path: str, params: Dict[str, Any], retries: int = 1) -> Dict[str, Any]:
        if not self.is_configured:
            raise RuntimeError("CF_YT_API_URL and CF_YT_API_KEY must be set")

        key_items = tuple(sorted((str(k), str(v)) for k, v in params.items()))
        dedup_key = f"{self.base_url}{path}:{key_items}"
        existing = _inflight_json.get(dedup_key)
        if existing and not existing.done() and str(params.get("refresh", "")) != "1":
            return await asyncio.shield(existing)

        async def _fetch() -> Dict[str, Any]:
            url = f"{self.base_url}{path}"
            session = await _get_shared_session()
            last_err: Optional[Exception] = None
            for attempt in range(retries + 1):
                try:
                    async with session.get(url, params=params, headers=self._headers(), timeout=self.timeout) as resp:
                        data = await resp.json(content_type=None)
                        if resp.status >= 400:
                            msg = data.get("error") if isinstance(data, dict) else f"HTTP {resp.status}"
                            code = data.get("code", "") if isinstance(data, dict) else ""
                            err = RuntimeError(f"Cloudflare Worker API error ({resp.status}): {msg}")
                            if code not in _NO_RETRY_CODES and resp.status in (429, 500, 502, 503, 504) and attempt < retries:
                                last_err = err
                                await asyncio.sleep(0.25 * (attempt + 1))
                                continue
                            raise err
                        return data
                except (aiohttp.ClientError, asyncio.TimeoutError) as net_err:
                    last_err = net_err
                    if attempt < retries:
                        await asyncio.sleep(0.25 * (attempt + 1))
                        continue
                    raise
            raise last_err or RuntimeError("Cloudflare Worker API request failed")

        task = asyncio.create_task(_fetch())
        _inflight_json[dedup_key] = task
        try:
            return await task
        finally:
            if _inflight_json.get(dedup_key) is task:
                _inflight_json.pop(dedup_key, None)

    async def warmup(self) -> bool:
        """Pre-warm TLS keep-alive connection to Cloudflare Worker at startup."""
        if not self.is_configured:
            return False
        try:
            session = await _get_shared_session()
            async with session.get(
                f"{self.base_url}/health",
                timeout=aiohttp.ClientTimeout(total=5.0),
            ) as resp:
                return resp.status == 200
        except Exception:
            return False

    async def search(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        data = await self._get_json("/api/search", {"q": query, "limit": limit})
        return self._normalize_items(data.get("results", []))

    async def search_with_resolve(
        self,
        query: str,
        limit: int = 5,
        media_type: str = "audio",
    ) -> tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """Single-roundtrip search + top track stream URL resolution."""
        resolve_mode = "video" if media_type == "video" else "audio"
        data = await self._get_json(
            "/api/search",
            {"q": query, "limit": limit, "resolve": resolve_mode},
        )
        top_stream = data.get("top_stream") if isinstance(data, dict) else None
        if isinstance(top_stream, dict):
            from KHUSHI.utils.stream_hints import record_stream_payload
            record_stream_payload(top_stream)
        return self._normalize_items(data.get("results", [])), top_stream

    def _normalize_items(self, raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        results = []
        for r in raw_items or []:
            vid = r.get("id", "")
            results.append(
                {
                    "id": vid,
                    "title": r.get("title", "Unknown"),
                    "duration": r.get("duration", "0:00"),
                    "duration_sec": r.get("duration_sec", 0),
                    "thumbnails": [{"url": r.get("thumb", "")}],
                    "channel": {"name": r.get("channel", "")},
                    "link": r.get("url", f"https://www.youtube.com/watch?v={vid}"),
                    "thumbnail": r.get("thumb", ""),
                    "viewCount": {"short": ""},
                }
            )
        return results

    async def related(
        self,
        link_or_id: str,
        seed_query: Optional[str] = None,
        limit: int = 15,
    ) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"id": link_or_id, "limit": limit}
        if seed_query:
            params["q"] = seed_query
        data = await self._get_json("/api/related", params)
        return self._normalize_items(data.get("results", []))

    async def info(self, link_or_query: str) -> Dict[str, Any]:
        data = await self._get_json("/api/info", {"id": link_or_query})
        from KHUSHI.utils.stream_hints import record_info_payload
        record_info_payload(data)
        return data

    async def formats(self, link_or_id: str) -> Dict[str, Any]:
        return await self._get_json("/api/formats", {"id": link_or_id})

    async def get_stream_url(
        self,
        link_or_id: str,
        *,
        media_type: str = "audio",
        format_id: Optional[str] = None,
        prefer_proxy: bool = True,
        refresh: bool = False,
        expected_dur_sec: Optional[int] = None,
    ) -> Optional[str]:
        params: Dict[str, Any] = {
            "id": link_or_id,
            "type": media_type,
            "mode": "url",
        }
        if format_id:
            params["format_id"] = format_id
        if refresh:
            params["refresh"] = "1"
        if expected_dur_sec and int(expected_dur_sec) > 0:
            params["dur"] = int(expected_dur_sec)

        data = await self._get_json("/api/stream", params)
        if not data.get("stream_url") and not data.get("hls_manifest_url") and not data.get("format_id"):
            return None
        from KHUSHI.utils.stream_hints import record_stream_payload
        record_stream_payload(data)
        if data.get("is_live") and data.get("hls_manifest_url"):
            return data["hls_manifest_url"]
        proxy_url = data.get("proxy_stream_url")
        direct_url = data.get("stream_url")
        if direct_url and not any(h in str(direct_url) for h in ("googlevideo.com", "youtube.com")):
            return direct_url
        if prefer_proxy and proxy_url:
            return proxy_url
        return direct_url or proxy_url

    async def download_file(
        self,
        link_or_id: str,
        *,
        download_dir: str = "downloads",
        media_type: str = "audio",
        format_id: Optional[str] = None,
        title: Optional[str] = None,
        filename_stem: Optional[str] = None,
        expected_dur_sec: int = 0,
    ) -> str:
        if not self.is_configured:
            raise RuntimeError("CF_YT_API_URL and CF_YT_API_KEY must be set")

        from KHUSHI.utils.downloader import download_url_resumable

        base_params: Dict[str, Any] = {
            "id": link_or_id,
            "type": media_type,
            "mode": "url",
            **({"format_id": format_id} if format_id else {}),
            **({"dur": int(expected_dur_sec)} if expected_dur_sec and int(expected_dur_sec) > 0 else {}),
        }

        last_err: Optional[Exception] = None
        for resolve_try in range(2):
            params = dict(base_params)
            if resolve_try > 0:
                params["refresh"] = "1"
            stream_meta = await self._get_json("/api/stream", params)

            ext = str(stream_meta.get("ext") or ("mp4" if media_type == "video" else "m4a")).lower()
            mime_low = str(stream_meta.get("mime_type") or "").lower()
            direct_url = str(stream_meta.get("stream_url") or "")
            download_url = str(stream_meta.get("download_url") or "")
            if (
                stream_meta.get("is_live")
                or ext == "m3u8"
                or "mpegurl" in mime_low
                or ".m3u8" in direct_url.lower()
            ):
                raise RuntimeError("Stream is HLS/live; use yt-dlp or stream_url")

            candidates: List[tuple[str, Dict[str, str]]] = []
            if direct_url and not any(h in direct_url for h in ("googlevideo.com", "youtube.com")):
                candidates.append((direct_url, {"User-Agent": "Mozilla/5.0"}))
            if download_url:
                candidates.append((download_url, {}))
            if not candidates:
                raise RuntimeError("Worker API did not return a downloadable URL")

            vid = stream_meta.get("id") or "track"
            resolved_title = title or stream_meta.get("title") or vid
            out_dir = Path(download_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            stem = filename_stem if filename_stem else f"{resolved_title}_{vid}"
            dest_path = out_dir / _safe_filename(stem, ext)
            expected_size = int(stream_meta.get("filesize") or 0)
            exp_dur = int(expected_dur_sec or stream_meta.get("duration_sec") or 0)

            session = await _get_shared_session()
            for cand_url, cand_hdrs in candidates:
                try:
                    done_path = await download_url_resumable(
                        session,
                        cand_url,
                        str(dest_path),
                        headers=cand_hdrs,
                        expected_size=expected_size,
                        expected_dur_sec=exp_dur,
                        max_attempts=8,
                        total_timeout=180.0,
                        sock_connect=10.0,
                        chunk_size=131072,
                        min_bytes=4097,
                    )
                    if done_path and os.path.isfile(done_path):
                        return done_path
                    last_err = RuntimeError("Downloaded Worker media was incomplete or truncated")
                except Exception as err:
                    last_err = err
                    continue

        raise RuntimeError(f"Incomplete/failed Worker download: {last_err}")
