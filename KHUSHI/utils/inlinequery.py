import os
from typing import Optional

from pyrogram.types import InlineQueryResultArticle, InputTextMessageContent

_BOT_PFP_PATH = "KHUSHI/assets/bot_pfp.png"
INLINE_THUMB_URL = ""


def get_live_bot_pfp_url() -> Optional[str]:
    """Return public HTTPS URL to the bot's live profile photo if web base is available."""
    try:
        from KHUSHI.utils.uptimer import resolve_keepalive_url

        health_url = resolve_keepalive_url()
    except Exception:
        health_url = ""

    if not health_url:
        return None
    base = health_url[:-len("/health")] if health_url.endswith("/health") else health_url.rstrip("/")
    if not base.startswith("https://"):
        # Only HTTPS URLs work reliably for Telegram inline thumbnail_url; accept http only if explicit
        if not base.startswith("http://"):
            return None
    try:
        ver = int(os.path.getmtime(_BOT_PFP_PATH)) if os.path.isfile(_BOT_PFP_PATH) else 0
    except OSError:
        ver = 0
    return f"{base}/api/bot_pfp.jpg?v={ver}" if ver else f"{base}/api/bot_pfp.jpg"


def build_default_inline_answers(thumb_url: Optional[str] = None):
    thumb = thumb_url if thumb_url is not None else get_live_bot_pfp_url()
    items = [
        ("Pᴀᴜsᴇ", "ᴘᴀᴜsᴇ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/pause"),
        ("Rᴇsᴜᴍᴇ", "ʀᴇsᴜᴍᴇ ᴛʜᴇ ᴘᴀᴜsᴇᴅ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/resume"),
        ("Sᴋɪᴘ", "sᴋɪᴘ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴀɴᴅ ᴍᴏᴠᴇ ᴛᴏ ᴛʜᴇ ɴᴇxᴛ ᴛʀᴀᴄᴋ.", "/skip"),
        ("Eɴᴅ", "ᴇɴᴅ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/end"),
        ("Sʜᴜғғʟᴇ", "sʜᴜғғʟᴇ ᴛʜᴇ ǫᴜᴇᴜᴇᴅ sᴏɴɢs ɪɴ ᴛʜᴇ ᴘʟᴀʏʟɪsᴛ.", "/shuffle"),
        ("Lᴏᴏᴘ", "ʟᴏᴏᴘ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ ᴛʀᴀᴄᴋ 3 ᴛɪᴍᴇs ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.", "/loop 3"),
        ("Aᴜᴛᴏᴘʟᴀʏ", "ᴛᴏɢɢʟᴇ sᴍᴀʀᴛ ᴀᴜᴛᴏᴘʟᴀʏ ᴍᴏᴅᴇ ғᴏʀ ᴛʜɪs ɢʀᴏᴜᴘ.", "/autoplay"),
    ]
    return [
        InlineQueryResultArticle(
            title=title,
            description=desc,
            thumb_url=thumb or None,
            input_message_content=InputTextMessageContent(cmd),
        )
        for title, desc, cmd in items
    ]


answer = build_default_inline_answers()
