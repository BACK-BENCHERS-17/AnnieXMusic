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


async def _get_shared_session() -> aiohttp.ClientSession:
    global _shared_session
    if _shared_session is not None and not _shared_session.closed:
        return _shared_session
    async with _session_lock:
        if _shared_session is not None and not _shared_session.closed:
            return _shared_session
        connector = aiohttp.TCPConnector(limit=50, ttl_dns_cache=300, enable_cleanup_closed=True)
        timeout = aiohttp.ClientTimeout(total=30.0, sock_connect=10.0)
        _shared_session = aiohttp.ClientSession(connector=connector, timeout=timeout)
        return _shared_session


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
                            await asyncio.sleep(0.35 * (attempt + 1))
                            continue
                        raise err
                    return data
            except (aiohttp.ClientError, asyncio.TimeoutError) as net_err:
                last_err = net_err
                if attempt < retries:
                    await asyncio.sleep(0.35 * (attempt + 1))
                    continue
                raise
        raise last_err or RuntimeError("Cloudflare Worker API request failed")

    async def search(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        data = await self._get_json("/api/search", {"q": query, "limit": limit})
        return self._normalize_items(data.get("results", []))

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
        return await self._get_json("/api/info", {"id": link_or_query})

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

        data = await self._get_json("/api/stream", params)
        if not data.get("stream_url") and not data.get("hls_manifest_url") and not data.get("format_id"):
            return None
        if data.get("is_live") and data.get("hls_manifest_url"):
            return data["hls_manifest_url"]
        proxy_url = data.get("proxy_stream_url")
        direct_url = data.get("stream_url")
        if prefer_proxy and proxy_url:
            if direct_url and not str(direct_url).endswith(".m3u8"):
                try:
                    sess = await _get_shared_session()
                    async with sess.get(
                        proxy_url,
                        headers={"Range": "bytes=0-0"},
                        timeout=aiohttp.ClientTimeout(total=2.5),
                    ) as probe:
                        ctype = (probe.headers.get("Content-Type") or "").lower()
                        if probe.status in (200, 206) and "json" not in ctype and "text/html" not in ctype:
                            return proxy_url
                except Exception:
                    pass
                if not refresh:
                    return await self.get_stream_url(
                        link_or_id,
                        media_type=media_type,
                        format_id=None,
                        prefer_proxy=prefer_proxy,
                        refresh=True,
                    )
                return direct_url if "googlevideo.com" not in str(direct_url) else None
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
    ) -> str:
        if not self.is_configured:
            raise RuntimeError("CF_YT_API_URL and CF_YT_API_KEY must be set")

        stream_meta = await self._get_json(
            "/api/stream",
            {
                "id": link_or_id,
                "type": media_type,
                "mode": "url",
                **({"format_id": format_id} if format_id else {}),
            },
        )
        download_url = stream_meta.get("download_url")
        if not download_url:
            raise RuntimeError("Worker API did not return a download_url")

        ext = stream_meta.get("ext") or ("mp4" if media_type == "video" else "m4a")
        if stream_meta.get("is_live") or ext == "m3u8":
            raise RuntimeError("Stream is HLS/live; use yt-dlp or stream_url")
        vid = stream_meta.get("id") or "track"
        resolved_title = title or stream_meta.get("title") or vid
        out_dir = Path(download_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = filename_stem if filename_stem else f"{resolved_title}_{vid}"
        dest_path = out_dir / _safe_filename(stem, ext)
        tmp_path = dest_path.with_suffix(dest_path.suffix + ".tmp")

        dl_timeout = aiohttp.ClientTimeout(total=180.0, sock_connect=10.0)
        session = await _get_shared_session()
        total = 0
        expected_total = 0
        try:
            for attempt in range(3):
                hdrs = {"Range": f"bytes={total}-"} if total > 0 else {}
                async with session.get(download_url, headers=hdrs, timeout=dl_timeout) as resp:
                    if resp.status >= 400:
                        if attempt == 0:
                            raise RuntimeError(f"Download failed with HTTP {resp.status}")
                        break
                    if attempt == 0:
                        try:
                            expected_total = int(resp.headers.get("Content-Length") or 0)
                        except (TypeError, ValueError):
                            expected_total = 0
                    elif resp.status == 200 and total > 0:
                        total = 0
                        try:
                            expected_total = int(resp.headers.get("Content-Length") or 0)
                        except (TypeError, ValueError):
                            expected_total = 0
                    mode = "ab" if (total > 0 and resp.status == 206) else "wb"
                    with tmp_path.open(mode) as fp:
                        async for chunk in resp.content.iter_chunked(131072):
                            if chunk:
                                fp.write(chunk)
                                total += len(chunk)
                if expected_total <= 0 or total >= expected_total:
                    break
            if expected_total > 0 and total < expected_total:
                raise RuntimeError(f"Incomplete Worker download ({total}/{expected_total}B)")
            os.replace(tmp_path, dest_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
        return str(dest_path)
