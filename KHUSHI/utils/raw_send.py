import logging
import re
from random import randint

from pyrogram import raw
from pyrogram.enums import ParseMode
from pyrogram.parser import html as html_mod

_log = logging.getLogger(__name__)


def _strip_invisible_link(text: str) -> str:
    """Remove the invisible-link anchor prefix used for the invert_media trick."""
    return re.sub(
        r'^<a href="[^"]*">(?:\u200c|\u200b|&#8203;|&#8204;)</a>',
        "",
        text,
        count=1,
    )


def _strip_all_anchors(text: str) -> str:
    """Remove ALL <a href> tags from HTML text, keeping visible link text."""
    text = re.sub(r'<a\b[^>]*>', "", text)
    text = re.sub(r'</a>', "", text)
    return text


async def send_msg_invert_preview(
    client,
    chat_id: int,
    text: str,
    reply_markup=None,
    reply_to_message_id: int = None,
):
    """
    Send a message with an invisible-link media preview displayed ABOVE the text
    (invert_media=True) using Pyrogram's raw API, preserving clickable title &
    user-mention anchors. Falls back cleanly through multiple layers if needed.
    """
    # ── Layer 1: Raw SendMedia with InputMediaWebPage(force_large_media=True) ─
    try:
        from KHUSHI.utils.owner_brand import apply_powered_by
        text = apply_powered_by(text)
    except Exception:
        pass
    try:
        media_match = re.match(r'^<a href="([^"]+)">(?:\u200c|\u200b|&#8203;|&#8204;)</a>', text, re.IGNORECASE)
        if media_match and hasattr(raw.types, "InputMediaWebPage"):
            clean_text = _strip_invisible_link(text)
            parser = html_mod.HTML(client)
            parsed = await parser.parse(clean_text)
            peer = await client.resolve_peer(chat_id)
            raw_markup = await reply_markup.write(client) if reply_markup else None
            reply_to = (
                raw.types.InputReplyToMessage(reply_to_msg_id=reply_to_message_id)
                if reply_to_message_id
                else None
            )
            result = await client.invoke(
                raw.functions.messages.SendMedia(
                    peer=peer,
                    media=raw.types.InputMediaWebPage(
                        url=media_match.group(1),
                        force_large_media=True,
                        optional=True,
                    ),
                    message=parsed["message"],
                    random_id=randint(1, 2**31 - 1),
                    invert_media=True,
                    reply_markup=raw_markup,
                    entities=parsed.get("entities", []),
                    reply_to=reply_to,
                )
            )
            if hasattr(result, "updates"):
                for update in result.updates:
                    if isinstance(
                        update,
                        (raw.types.UpdateNewMessage, raw.types.UpdateNewChannelMessage),
                    ):
                        return await client.get_messages(chat_id, update.message.id)
                for update in result.updates:
                    if isinstance(update, raw.types.UpdateMessageID):
                        try:
                            return await client.get_messages(chat_id, update.id)
                        except Exception:
                            pass
            elif hasattr(result, "id"):
                try:
                    return await client.get_messages(chat_id, result.id)
                except Exception:
                    pass
    except Exception as e:
        _log.debug("[raw_send] Layer 0 (InputMediaWebPage force_large_media) skipped for chat=%s: %s", chat_id, e)

    # ── Layer 2: Raw API with invert_media (invisible link preview above text) ─
    try:
        parser = html_mod.HTML(client)
        parsed = await parser.parse(text)
        msg_text = parsed["message"]
        entities = parsed.get("entities", [])

        peer = await client.resolve_peer(chat_id)
        raw_markup = await reply_markup.write(client) if reply_markup else None

        reply_to = None
        if reply_to_message_id:
            reply_to = raw.types.InputReplyToMessage(reply_to_msg_id=reply_to_message_id)

        result = await client.invoke(
            raw.functions.messages.SendMessage(
                peer=peer,
                message=msg_text,
                random_id=randint(1, 2**31 - 1),
                no_webpage=False,
                invert_media=True,
                reply_markup=raw_markup,
                entities=entities,
                reply_to=reply_to,
            )
        )

        if hasattr(result, "updates"):
            for update in result.updates:
                if isinstance(
                    update,
                    (raw.types.UpdateNewMessage, raw.types.UpdateNewChannelMessage),
                ):
                    return await client.get_messages(chat_id, update.message.id)

            for update in result.updates:
                if isinstance(update, raw.types.UpdateMessageID):
                    try:
                        return await client.get_messages(chat_id, update.id)
                    except Exception:
                        pass

        elif hasattr(result, "id"):
            try:
                return await client.get_messages(chat_id, result.id)
            except Exception:
                pass

        _log.warning(
            "[raw_send] Layer 1 sent but could not resolve message object "
            "for chat=%s — falling through to Layer 3", chat_id
        )

    except Exception as e:
        _log.warning("[raw_send] Layer 1 (raw+invert_media) failed for chat=%s: %s", chat_id, e)

    # ── Layer 3: Regular send_message with link preview ──────────────────────
    try:
        return await client.send_message(
            chat_id,
            text=text,
            reply_markup=reply_markup,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=False,
            reply_to_message_id=reply_to_message_id,
        )
    except Exception as e:
        _log.warning("[raw_send] Layer 3 (send_message w/ preview) failed for chat=%s: %s", chat_id, e)

    # ── Layer 4: Plain send_message without link preview ────────────────────
    try:
        clean_text = _strip_all_anchors(_strip_invisible_link(text))
        return await client.send_message(
            chat_id,
            text=clean_text,
            reply_markup=reply_markup,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
            reply_to_message_id=reply_to_message_id,
        )
    except Exception as e:
        _log.error("[raw_send] Layer 4 (plain send_message) also failed for chat=%s: %s", chat_id, e)
        return None


async def edit_msg_invert_preview(
    client,
    message,
    text: str,
    reply_markup=None,
    preview_url: str = None,
) -> bool:
    """Edit a rich text/preview message in place without creating another chat post."""
    has_media = bool(getattr(message, "photo", None) or getattr(message, "video", None))
    payload = (
        f'<a href="{preview_url}">\u200c</a>{text}'
        if preview_url and not has_media
        else text
    )
    try:
        parser = html_mod.HTML(client)
        parsed = await parser.parse(payload)
        raw_markup = await reply_markup.write(client) if reply_markup else None
        await client.invoke(
            raw.functions.messages.EditMessage(
                peer=await client.resolve_peer(message.chat.id),
                id=message.id,
                message=parsed["message"],
                entities=parsed.get("entities") or [],
                reply_markup=raw_markup,
                no_webpage=not bool(preview_url and not has_media),
                invert_media=bool(preview_url and not has_media),
            )
        )
        return True
    except Exception as e:
        if "MESSAGE_NOT_MODIFIED" in str(e):
            return True
        _log.warning(
            "[raw_send] In-place edit failed for chat=%s message=%s: %s",
            message.chat.id,
            message.id,
            e,
        )

    try:
        if has_media:
            await message.edit_caption(
                text,
                reply_markup=reply_markup,
                parse_mode=ParseMode.HTML,
            )
        else:
            await message.edit_text(
                payload,
                reply_markup=reply_markup,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=not bool(preview_url),
            )
        return True
    except Exception as e:
        if "MESSAGE_NOT_MODIFIED" in str(e):
            return True
        _log.warning(
            "[raw_send] Fallback edit failed for chat=%s message=%s: %s",
            message.chat.id,
            message.id,
            e,
        )
        return False
