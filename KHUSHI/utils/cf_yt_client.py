import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import aiohttp

try:
    from config import CF_YT_API_KEY as _DEFAULT_API_KEY, CF_YT_API_URL as _DEFAULT_API_URL
except Exception:
    _DEFAULT_API_URL = "https://khushi-yt-worker-api.botxcore.workers.dev"
    _DEFAULT_API_KEY = "mine"


def _safe_filename(name: str, ext: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", name).strip()[:100] or "youtube_media"
    clean_ext = re.sub(r"[^a-zA-Z0-9]", "", ext) or "m4a"
    return f"{cleaned}.{clean_ext}"


class CloudflareYouTubeClient:
    """Async client for the KHUSHI Cloudflare Worker YouTube API."""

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

    async def _get_json(self, path: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if not self.is_configured:
            raise RuntimeError("CF_YT_API_URL and CF_YT_API_KEY must be set")

        url = f"{self.base_url}{path}"
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.get(url, params=params, headers=self._headers()) as resp:
                data = await resp.json(content_type=None)
                if resp.status >= 400:
                    msg = data.get("error") if isinstance(data, dict) else f"HTTP {resp.status}"
                    raise RuntimeError(f"Cloudflare Worker API error ({resp.status}): {msg}")
                return data

    async def search(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        data = await self._get_json("/api/search", {"q": query, "limit": limit})
        results = []
        for r in data.get("results", []):
            results.append(
                {
                    "id": r.get("id", ""),
                    "title": r.get("title", "Unknown"),
                    "duration": r.get("duration", "0:00"),
                    "thumbnails": [{"url": r.get("thumb", "")}],
                    "channel": {"name": r.get("channel", "")},
                    "link": r.get("url", f"https://www.youtube.com/watch?v={r.get('id', '')}"),
                    "thumbnail": r.get("thumb", ""),
                    "viewCount": {"short": ""},
                }
            )
        return results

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
    ) -> Optional[str]:
        params: Dict[str, Any] = {
            "id": link_or_id,
            "type": media_type,
            "mode": "url",
        }
        if format_id:
            params["format_id"] = format_id

        data = await self._get_json("/api/stream", params)
        if data.get("is_live") and data.get("hls_manifest_url"):
            return data["hls_manifest_url"]
        if prefer_proxy and data.get("proxy_stream_url"):
            return data["proxy_stream_url"]
        return data.get("stream_url") or data.get("proxy_stream_url")

    async def download_file(
        self,
        link_or_id: str,
        *,
        download_dir: str = "downloads",
        media_type: str = "audio",
        format_id: Optional[str] = None,
        title: Optional[str] = None,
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
        vid = stream_meta.get("id") or "track"
        resolved_title = title or stream_meta.get("title") or vid
        out_dir = Path(download_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        dest_path = out_dir / _safe_filename(f"{resolved_title}_{vid}", ext)

        dl_timeout = aiohttp.ClientTimeout(total=300.0, sock_connect=15.0)
        async with aiohttp.ClientSession(timeout=dl_timeout) as session:
            async with session.get(download_url) as resp:
                if resp.status >= 400:
                    raise RuntimeError(f"Download failed with HTTP {resp.status}")
                with dest_path.open("wb") as fp:
                    async for chunk in resp.content.iter_chunked(65536):
                        if chunk:
                            fp.write(chunk)

        return str(dest_path)
