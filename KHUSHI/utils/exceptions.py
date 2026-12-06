import re
from typing import Union

_API_URL_RE = re.compile(
    r"https?://(?!t\.me/|telegram\.me/|www\.youtube\.com/|youtube\.com/|youtu\.be/)[^\s\"'<>]+",
    re.IGNORECASE,
)


def sanitize_error_text(text: object) -> str:
    """Redact internal Worker API / CDN stream URLs and signatures before logging or replying."""
    raw = str(text or "")
    if not raw:
        return ""
    if "no video source found on" in raw.lower() or "no audio source found on" in raw.lower():
        return "Stream source temporarily unavailable. Please try again."
    cleaned = _API_URL_RE.sub("[internal-stream]", raw)
    cleaned = re.sub(r"([?&](?:sig|exp|key|token|api_key)=)[^&\s\"'<>]+", r"\1[redacted]", cleaned, flags=re.IGNORECASE)
    return cleaned


class AssistantErr(Exception):
    def __init__(self, errr: str):
        super().__init__(sanitize_error_text(errr))

IGNORED_ERROR_KEYWORDS = [
    "Nᴏ ᴀᴄᴛɪᴠᴇ ᴠɪᴅᴇᴏᴄʜᴀᴛ ғᴏᴜɴᴅ",
    "لم يتم العثور على مكالمة فيديو نشطة",
    "Активный видеочат не найден",
    "Aktif video sohbet bulunamadı",
    "कोई सक्रिय वीडियोचैट नहीं मिला।"
]

IGNORED_EXCEPTION_CLASSES = (
)

def is_ignored_error(err: Union[Exception, BaseException]) -> bool:
    if isinstance(err, IGNORED_EXCEPTION_CLASSES):
        return True

    err_str = str(err).lower()
    return any(keyword.lower() in err_str for keyword in IGNORED_ERROR_KEYWORDS)
