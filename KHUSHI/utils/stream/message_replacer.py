import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any


_messages: dict[tuple[int, str], Any] = {}
_locks: dict[tuple[int, str], asyncio.Lock] = {}
_LOGGER = logging.getLogger(__name__)


async def replace_message(
    chat_id: int,
    scope: str,
    send: Callable[[], Awaitable[Any]],
    text: str,
    **edit_kwargs: Any,
) -> Any:
    """Replace the previous bot message for this chat and message category."""
    key = (chat_id, scope)
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        previous = _messages.get(key)
        if previous:
            try:
                await previous.delete()
            except Exception as delete_error:
                _LOGGER.warning(
                    "Could not delete previous %s message in chat %s: %s",
                    scope,
                    chat_id,
                    delete_error,
                )
                if hasattr(previous, "edit_text"):
                    try:
                        await previous.edit_text(text, **edit_kwargs)
                        return previous
                    except Exception as edit_error:
                        _LOGGER.warning(
                            "Could not edit previous %s message in chat %s: %s",
                            scope,
                            chat_id,
                            edit_error,
                        )
            _messages.pop(key, None)

        message = await send()
        if message is not None:
            _messages[key] = message
        return message
