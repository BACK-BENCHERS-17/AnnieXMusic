import os
import asyncio


def _detect_low_resource() -> bool:
    """Detect constrained hosts such as Render Free Plan (512 MB RAM / <=1 shared vCPU)."""
    if os.getenv("RENDER") or os.getenv("RENDER_SERVICE_ID") or os.getenv("LOW_RESOURCE") == "1":
        return True
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fp:
            for line in fp:
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return kb <= 1_572_864  # <= 1.5 GB RAM
    except Exception:
        pass
    return False


IS_LOW_RESOURCE = _detect_low_resource()
CPU = os.cpu_count() or 2

MAX_CONCURRENT = int(os.getenv("MAX_CONCURRENT", "4" if IS_LOW_RESOURCE else str(min(32, CPU * 4))))
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", str(128 * 1024 if IS_LOW_RESOURCE else 512 * 1024)))

YTDLP_TIMEOUT = int(os.getenv("YTDLP_TIMEOUT", "25"))
YOUTUBE_META_TTL = int(os.getenv("YOUTUBE_META_TTL", "900" if IS_LOW_RESOURCE else "600"))
YOUTUBE_META_MAX = int(os.getenv("YOUTUBE_META_MAX", "512" if IS_LOW_RESOURCE else "1024"))
URL_CACHE_MAX = int(os.getenv("URL_CACHE_MAX", "512" if IS_LOW_RESOURCE else "1024"))

SEM = asyncio.Semaphore(MAX_CONCURRENT)