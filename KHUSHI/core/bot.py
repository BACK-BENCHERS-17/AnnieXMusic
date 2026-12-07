import asyncio

from pyrogram import Client, enums, errors

import config
from KHUSHI.logger_setup import LOGGER

BOT_PFP_PATH = "KHUSHI/assets/bot_pfp.png"


class KhushiBot(Client):
    """
    KHUSHI's own Pyrogram client.
    Super fast: 80 workers, 10 concurrent transmissions,
    no_updates=False for full handler support.
    """

    def __init__(self):
        from KHUSHI.utils.tuning import IS_LOW_RESOURCE
        super().__init__(
            name="KhushiX",
            api_id=config.API_ID,
            api_hash=config.API_HASH,
            bot_token=config.BOT_TOKEN,
            in_memory=True,
            parse_mode=enums.ParseMode.HTML,
            workers=48 if IS_LOW_RESOURCE else 80,
            max_concurrent_transmissions=4 if IS_LOW_RESOURCE else 10,
        )
        LOGGER(__name__).info("KHUSHI Bot client initialized.")

    async def start(self):
        try:
            await super().start()
        except errors.FloodWait as fw:
            LOGGER(__name__).warning(f"FloodWait: waiting {fw.value}s...")
            await asyncio.sleep(fw.value)
            await super().start()

        me = await self.get_me()
        self.username = me.username
        self.id = me.id
        self.name = f"{me.first_name} {me.last_name or ''}".strip()
        self.mention = me.mention

        try:
            await self.get_chat(config.LOGGER_ID)
            await self.send_message(
                config.LOGGER_ID,
                (
                    f"<blockquote><b>" '<emoji id="5852871561983299073">✅</emoji>' f" {self.mention} ꜱᴛᴀʀᴛᴇᴅ</b>\n\n"
                    f"ɪᴅ : <code>{self.id}</code>\n"
                    f"ɴᴀᴍᴇ : {self.name}\n"
                    f"ᴜꜱᴇʀɴᴀᴍᴇ : @{self.username}\n"
                    f"ᴍᴏᴅᴇ : <b>" '<emoji id="5042334757040423886">⚡️</emoji>' f" ʙɪʟʟɪ</b></blockquote>"
                ),
            )
        except Exception as e:
            LOGGER(__name__).warning(f"Log channel not accessible: {e}")

        LOGGER(__name__).info(f"KHUSHI Bot started as {self.name} (@{self.username})")
        await self._cache_pfp()

    async def _cache_pfp(self):
        try:
            import os
            os.makedirs("KHUSHI/assets", exist_ok=True)
            tmp_path = f"{BOT_PFP_PATH}.tmp"
            async for p in self.get_chat_photos(self.id, limit=1):
                await self.download_media(p.file_id, file_name=tmp_path)
                if os.path.isfile(tmp_path) and os.path.getsize(tmp_path) > 0:
                    os.replace(tmp_path, BOT_PFP_PATH)
                    LOGGER(__name__).info("KHUSHI: Bot PFP cached live.")
                    return
            if os.path.isfile(BOT_PFP_PATH):
                os.remove(BOT_PFP_PATH)
            LOGGER(__name__).info("KHUSHI: No PFP set on bot.")
        except Exception as e:
            LOGGER(__name__).warning(f"KHUSHI: PFP cache failed: {e}")
