"""
KHUSHI Bot — Entry Point
Run with:  python -m KHUSHI
"""

import asyncio
import importlib
import os
import signal

import requests
from pyrogram import idle
from pytgcalls.exceptions import NoActiveGroupCall

import config
from KHUSHI import LOGGER, app, userbot
from KHUSHI.core.call import JARVIS
from KHUSHI.misc import sudo
from KHUSHI.utils.database import get_banned_users, get_gbanned
from config import BANNED_USERS

_PLUGIN_DIR = os.path.join(os.path.dirname(__file__), "plugins")
_WEB_RUNNER = None
_UPTIMER_TASK = None


async def _start_web_server():
    """Start the player/API server on Render's injected port when enabled."""
    global _WEB_RUNNER
    try:
        from web_config import WEB_ENABLED, WEB_HOST, WEB_PORT
        if not WEB_ENABLED:
            return

        from KHUSHI.utils.webserver import start_webserver

        _WEB_RUNNER = await start_webserver(WEB_HOST, WEB_PORT)
        if _WEB_RUNNER:
            LOGGER("KHUSHI").info(
                f"Web player/API ready on {WEB_HOST}:{WEB_PORT}"
            )
    except Exception as e:
        # The bot must remain usable if an optional web port is unavailable.
        LOGGER("KHUSHI").warning(f"Web player could not start: {e}")


def _log_env_info():
    try:
        import pyrogram
        version = pyrogram.__version__
    except Exception:
        version = "unknown"
    try:
        from pyrogram.enums import ButtonStyle
        btn_ok = f"OK ({ButtonStyle.SUCCESS})"
    except Exception as e:
        btn_ok = f"MISSING ({e})"
    LOGGER("KHUSHI").info(
        f"ENV: pyrogram={version} | ButtonStyle={btn_ok}"
    )


def _load_plugins():
    import glob
    paths = glob.glob(_PLUGIN_DIR + "/*.py")
    count = 0
    failed = []
    for path in sorted(paths):
        name = os.path.basename(path).replace(".py", "")
        if name == "__init__":
            continue
        try:
            importlib.import_module(f"KHUSHI.plugins.{name}")
            LOGGER("KHUSHI").info(f"  ✅ KHUSHI.plugins.{name}")
            count += 1
        except Exception as e:
            LOGGER("KHUSHI").error(f"  ❌ KHUSHI.plugins.{name}: {e}")
            failed.append(f"{name}: {e}")
    LOGGER("KHUSHI").info(f"KHUSHI: {count}/{len(paths)-1} plugins loaded.")
    return failed


async def _set_commands():
    try:
        cmds = [
            {"command": "play",      "description": "ꜱᴛʀᴇᴀᴍ ᴀᴜᴅɪᴏ ɪɴ ᴠᴏɪᴄᴇ ᴄʜᴀᴛ"},
            {"command": "vplay",     "description": "ꜱᴛʀᴇᴀᴍ ᴠɪᴅᴇᴏ ɪɴ ᴠɪᴅᴇᴏ ᴄʜᴀᴛ"},
            {"command": "song",      "description": "ᴅᴏᴡɴʟᴏᴀᴅ ᴀᴜᴅɪᴏ / ᴠɪᴅᴇᴏ ᴛʀᴀᴄᴋ"},
            {"command": "pause",     "description": "ᴘᴀᴜꜱᴇ ᴘʟᴀʏʙᴀᴄᴋ"},
            {"command": "resume",    "description": "ʀᴇꜱᴜᴍᴇ ᴘʟᴀʏʙᴀᴄᴋ"},
            {"command": "skip",      "description": "ꜱᴋɪᴘ ᴄᴜʀʀᴇɴᴛ ᴛʀᴀᴄᴋ"},
            {"command": "stop",      "description": "ꜱᴛᴏᴘ & ᴄʟᴇᴀʀ ǫᴜᴇᴜᴇ"},
            {"command": "queue",     "description": "ꜱʜᴏᴡ ᴄᴜʀʀᴇɴᴛ ǫᴜᴇᴜᴇ"},
            {"command": "seek",      "description": "ꜱᴇᴇᴋ ᴛᴏ ᴀ ᴛɪᴍᴇꜱᴛᴀᴍᴘ"},
            {"command": "speed",     "description": "ᴀᴅᴊᴜꜱᴛ ᴘʟᴀʏʙᴀᴄᴋ ꜱᴘᴇᴇᴅ"},
            {"command": "volume",    "description": "ꜱᴇᴛ ᴠᴏʟᴜᴍᴇ [0-200]"},
            {"command": "loop",      "description": "ʟᴏᴏᴘ ᴛʀᴀᴄᴋ [1-10]"},
            {"command": "shuffle",   "description": "ꜱʜᴜꜰꜰʟᴇ ᴛʜᴇ ǫᴜᴇᴜᴇ"},
            {"command": "reco",      "description": "ꜱᴍᴀʀᴛ ᴛʀᴀᴄᴋ ʀᴇᴄᴏᴍᴍᴇɴᴅᴀᴛɪᴏɴꜱ"},
            {"command": "settings",  "description": "ɢʀᴏᴜᴘ ᴘʟᴀʏᴇʀ ꜱᴇᴛᴛɪɴɢꜱ"},
            {"command": "language",  "description": "ᴄʜᴀɴɢᴇ ʙᴏᴛ ʟᴀɴɢᴜᴀɢᴇ"},
            {"command": "ping",      "description": "ʙᴏᴛ ꜱᴛᴀᴛᴜꜱ & ꜱʏꜱᴛᴇᴍ ꜱᴛᴀᴛꜱ"},
            {"command": "stats",     "description": "ʙᴏᴛ ꜱᴛᴀᴛɪꜱᴛɪᴄꜱ"},
            {"command": "start",     "description": "ꜱᴛᴀʀᴛ ʙɪʟʟɪ"},
            {"command": "help",      "description": "ʙɪʟʟɪ ʜᴇʟᴘ ᴍᴇɴᴜ"},
        ]
        url = f"https://api.telegram.org/bot{config.BOT_TOKEN}/setMyCommands"
        r = await asyncio.to_thread(requests.post, url, json={"commands": cmds}, timeout=10)
        if r.json().get("ok"):
            LOGGER("KHUSHI").info("✅ Bot commands registered.")
    except Exception as e:
        LOGGER("KHUSHI").warning(f"setMyCommands failed: {e}")


async def _set_menu_button():
    try:
        url = f"https://api.telegram.org/bot{config.BOT_TOKEN}/setChatMenuButton"
        payload = {"menu_button": {"type": "commands"}}
        await asyncio.to_thread(requests.post, url, json=payload, timeout=10)
    except Exception:
        pass


async def _set_bot_settings():
    """Apply bot settings and verify inline query support via getMe."""
    try:
        from KHUSHI.utils.draft_stream import get_bot_full_info, set_my_settings

        ok = await set_my_settings(
            can_join_groups=True,
            supports_inline_queries=True,
            inline_query_placeholder="Search a song to play or download...",
            callback_query_mode="default",
        )
        info = await get_bot_full_info()
        if info:
            inline_enabled = info.get("supports_inline_queries")
            LOGGER("KHUSHI").info(
                f"Bot settings={'OK' if ok else 'SKIP'} | "
                f"inline_mode={inline_enabled} | "
                f"usernames={info.get('active_usernames')} | "
                f"topic_sidebar={info.get('has_topic_sidebar')}"
            )
            if inline_enabled is False:
                uname = getattr(app, "username", None) or info.get("username") or "your_bot"
                warn_msg = (
                    f"⚠️ Inline Mode is DISABLED on @BotFather for @{uname}!\n"
                    f"Open @BotFather -> /setinline -> Select @{uname} -> Enter placeholder."
                )
                LOGGER("KHUSHI").warning(warn_msg)
                if config.LOGGER_ID:
                    try:
                        await app.send_message(config.LOGGER_ID, warn_msg)
                    except Exception:
                        pass
    except Exception as e:
        LOGGER("KHUSHI").debug(f"setMySettings skipped: {e}")


async def _graceful_shutdown():
    global _WEB_RUNNER, _UPTIMER_TASK
    if _UPTIMER_TASK and not _UPTIMER_TASK.done():
        _UPTIMER_TASK.cancel()
        try:
            await _UPTIMER_TASK
        except asyncio.CancelledError:
            pass
        finally:
            _UPTIMER_TASK = None
    try:
        from KHUSHI.utils.database import get_active_chats
        for cid in await get_active_chats():
            try:
                await JARVIS.stop_stream(cid)
            except (NoActiveGroupCall, Exception):
                pass
    except Exception:
        pass
    if _WEB_RUNNER:
        try:
            await _WEB_RUNNER.cleanup()
        except Exception:
            pass
        finally:
            _WEB_RUNNER = None
    try:
        await userbot.stop()
    except Exception:
        pass
    try:
        await app.stop()
    except Exception:
        pass


def _sigterm(sig, frame):
    LOGGER("KHUSHI").info("SIGTERM — shutting down...")
    asyncio.get_event_loop().create_task(_graceful_shutdown())


async def main():
    signal.signal(signal.SIGTERM, _sigterm)

    LOGGER("KHUSHI").info("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    LOGGER("KHUSHI").info("       A N N I E  |  Music Bot     ")
    LOGGER("KHUSHI").info("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    _log_env_info()

    # Render web services must bind their injected $PORT. Start this before
    # Telegram connects so the health check can pass during bot startup.
    await _start_web_server()

    # Populate banned sets
    try:
        for uid in await get_banned_users():
            BANNED_USERS.add(uid)
        for uid in await get_gbanned():
            BANNED_USERS.add(uid)
    except Exception as e:
        LOGGER("KHUSHI").warning(f"Could not load banned users from DB (bot will still start): {e}")

    # Start KHUSHI's bot client
    await app.start()

    try:
        from KHUSHI.utils.owner_brand import init_powered_by

        pb_url = await init_powered_by(app)
        LOGGER("KHUSHI").info(f"Powered-by link resolved: {pb_url}")
    except Exception as e:
        LOGGER("KHUSHI").debug(f"Could not resolve powered-by link: {e}")

    # Wire assistants into JARVIS before starting PyTgCalls
    JARVIS.setup_clients(userbot)

    # Start PyTgCalls (starts the Pyrogram assistant clients internally)
    await JARVIS.start()

    # Register PyTgCalls StreamEnded / ChatUpdate handlers so songs transition & leave VC on end
    await JARVIS.decorators()

    # Setup assistant metadata now that clients are running
    await userbot.post_start()

    # Load sudo users
    try:
        await sudo()
    except Exception as e:
        LOGGER("KHUSHI").warning(f"Could not load sudo users from DB (bot will still start): {e}")

    # Load all KHUSHI plugins
    failed_plugins = _load_plugins()
    if failed_plugins and config.LOGGER_ID:
        try:
            await app.send_message(
                config.LOGGER_ID,
                "⚠️ Plugin load errors:\n" + "\n".join(failed_plugins[:10]),
            )
        except Exception:
            pass

    # Start background admin list refresh
    try:
        from KHUSHI.plugins.broadcast import _refresh_adminlist
        asyncio.get_event_loop().create_task(_refresh_adminlist())
    except Exception:
        pass

    await _set_commands()
    await _set_menu_button()
    await _set_bot_settings()

    # Start built-in Render/cloud keep-alive uptimer
    global _UPTIMER_TASK
    try:
        from KHUSHI.utils.uptimer import run_uptimer

        _UPTIMER_TASK = asyncio.create_task(run_uptimer())
    except Exception as e:
        LOGGER("KHUSHI").warning(f"Uptimer could not start: {e}")

    # Pre-warm CF Worker TLS connection + ffmpeg/ffprobe flag cache so first /play is <1s
    async def _warmup_pipeline():
        try:
            from KHUSHI.platforms.Youtube import cf_client
            from KHUSHI.core.call import prewarm_ffmpeg_flags

            await asyncio.gather(
                cf_client.warmup(),
                prewarm_ffmpeg_flags(),
                return_exceptions=True,
            )
        except Exception:
            pass

    asyncio.create_task(_warmup_pipeline())

    LOGGER("KHUSHI").info("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    LOGGER("KHUSHI").info("       A N N I E  is  L I V E !   ")
    LOGGER("KHUSHI").info("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")

    await idle()
    await _graceful_shutdown()


if __name__ == "__main__":
    try:
        asyncio.get_event_loop().run_until_complete(main())
    except KeyboardInterrupt:
        LOGGER("KHUSHI").info("Stopped by user.")
