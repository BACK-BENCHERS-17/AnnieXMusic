from pyrogram.types import InlineQueryResultArticle, InputTextMessageContent

INLINE_THUMB_URL = "https://files.catbox.moe/bzo99y.jpg"

answer = [
    InlineQueryResultArticle(
        title="Pᴀᴜsᴇ",
        description="ᴘᴀᴜsᴇ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.",
        thumb_url=INLINE_THUMB_URL,
        input_message_content=InputTextMessageContent("/pause"),
    ),
    InlineQueryResultArticle(
        title="Rᴇsᴜᴍᴇ",
        description="ʀᴇsᴜᴍᴇ ᴛʜᴇ ᴘᴀᴜsᴇᴅ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.",
        thumb_url=INLINE_THUMB_URL,
        input_message_content=InputTextMessageContent("/resume"),
    ),
    InlineQueryResultArticle(
        title="Sᴋɪᴘ",
        description="sᴋɪᴘ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴀɴᴅ ᴍᴏᴠᴇ ᴛᴏ ᴛʜᴇ ɴᴇxᴛ ᴛʀᴀᴄᴋ.",
        thumb_url=INLINE_THUMB_URL,
        input_message_content=InputTextMessageContent("/skip"),
    ),
    InlineQueryResultArticle(
        title="Eɴᴅ",
        description="ᴇɴᴅ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ sᴛʀᴇᴀᴍ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.",
        thumb_url=INLINE_THUMB_URL,
        input_message_content=InputTextMessageContent("/end"),
    ),
    InlineQueryResultArticle(
        title="Sʜᴜғғʟᴇ",
        description="sʜᴜғғʟᴇ ᴛʜᴇ ǫᴜᴇᴜᴇᴅ sᴏɴɢs ɪɴ ᴛʜᴇ ᴘʟᴀʏʟɪsᴛ.",
        thumb_url=INLINE_THUMB_URL,
        input_message_content=InputTextMessageContent("/shuffle"),
    ),
    InlineQueryResultArticle(
        title="Lᴏᴏᴘ",
        description="ʟᴏᴏᴘ ᴛʜᴇ ᴄᴜʀʀᴇɴᴛ ᴘʟᴀʏɪɴɢ ᴛʀᴀᴄᴋ 3 ᴛɪᴍᴇs ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.",
        thumb_url=INLINE_THUMB_URL,
        input_message_content=InputTextMessageContent("/loop 3"),
    ),
    InlineQueryResultArticle(
        title="Aᴜᴛᴏᴘʟᴀʏ",
        description="ᴛᴏɢɢʟᴇ sᴍᴀʀᴛ ᴀᴜᴛᴏᴘʟᴀʏ ᴍᴏᴅᴇ ғᴏʀ ᴛʜɪs ɢʀᴏᴜᴘ.",
        thumb_url=INLINE_THUMB_URL,
        input_message_content=InputTextMessageContent("/autoplay"),
    ),
]

