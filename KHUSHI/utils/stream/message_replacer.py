import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any


_messages: dict[tuple[int, str], Any] = {}
_locks: dict[tuple[int, str], asyncio.Lock] = {}
_auto_del_tasks: dict[tuple[int, str], asyncio.Task] = {}
_LOGGER = logging.getLogger(__name__)


def _cancel_timer(key: tuple[int, str]) -> None:
    task = _auto_del_tasks.pop(key, None)
    if task and not task.done():
        task.cancel()


def _schedule_auto_delete(key: tuple[int, str], msg: Any, delay_sec: int) -> None:
    _cancel_timer(key)
    if delay_sec <= 0 or msg is None:
        return

    async def _worker() -> None:
        try:
            await asyncio.sleep(delay_sec)
            lock = _locks.setdefault(key, asyncio.Lock())
            async with lock:
                if _messages.get(key) is msg:
                    _messages.pop(key, None)
                    try:
                        await msg.delete()
                    except Exception:
                        pass
        except asyncio.CancelledError:
            pass
        finally:
            _auto_del_tasks.pop(key, None)

    try:
        _auto_del_tasks[key] = asyncio.create_task(_worker())
    except RuntimeError:
        pass


async def register_message(
    chat_id: int,
    scope: str,
    message: Any,
    *,
    auto_delete_sec: int = 0,
) -> Any:
    """Replace any previous message in (chat_id, scope) and optionally auto-delete it."""
    key = (chat_id, scope)
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        _cancel_timer(key)
        previous = _messages.pop(key, None)
        if previous and previous is not message and getattr(previous, "id", None) != getattr(message, "id", None):
            try:
                await previous.delete()
            except Exception:
                pass
        if message is not None:
            _messages[key] = message
            if auto_delete_sec > 0:
                _schedule_auto_delete(key, message, auto_delete_sec)
        return message


async def clear_scope(chat_id: int, *scopes: str) -> None:
    """Delete tracked UI messages for one or more scopes in `chat_id`."""
    for scope in scopes:
        key = (chat_id, scope)
        lock = _locks.get(key)
        if lock is None:
            _cancel_timer(key)
            previous = _messages.pop(key, None)
            if previous:
                try:
                    await previous.delete()
                except Exception:
                    pass
            continue
        async with lock:
            _cancel_timer(key)
            previous = _messages.pop(key, None)
            if previous:
                try:
                    await previous.delete()
                except Exception:
                    pass
        if not lock.locked():
            _locks.pop(key, None)


async def replace_message(
    chat_id: int,
    scope: str,
    send: Callable[[], Awaitable[Any]],
    text: str,
    *,
    auto_delete_sec: int = 0,
    **edit_kwargs: Any,
) -> Any:
    """Replace the previous bot message for this chat and message category."""
    key = (chat_id, scope)
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        _cancel_timer(key)
        previous = _messages.get(key)
        if previous:
            try:
                await previous.delete()
            except Exception as delete_error:
                _LOGGER.debug(
                    "Could not delete previous %s message in chat %s: %s",
                    scope,
                    chat_id,
                    delete_error,
                )
                if hasattr(previous, "edit_text"):
                    try:
                        await previous.edit_text(text, **edit_kwargs)
                        if auto_delete_sec > 0:
                            _schedule_auto_delete(key, previous, auto_delete_sec)
                        return previous
                    except Exception as edit_error:
                        _LOGGER.debug(
                            "Could not edit previous %s message in chat %s: %s",
                            scope,
                            chat_id,
                            edit_error,
                        )
            _messages.pop(key, None)

        message = await send()
        if message is not None:
            _messages[key] = message
            if auto_delete_sec > 0:
                _schedule_auto_delete(key, message, auto_delete_sec)
        return message
