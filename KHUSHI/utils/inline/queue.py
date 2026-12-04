from typing import Union
from pyrogram.types import InlineKeyboardMarkup

from config import BOT_USERNAME as _BOT_USERNAME
from . import ICONS, InlineKeyboardButton


def queue_markup(
    _,
    DURATION,
    CPLAY,
    videoid,
    played: Union[bool, int] = None,
    dur: Union[bool, int] = None,
):
    not_dur = [
        [
            InlineKeyboardButton(
                text=_["QU_B_1"],
                callback_data=f"GetQueued {CPLAY}|{videoid}",
                style="default",
                icon_custom_emoji_id=ICONS["queue"],
            ),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
        ]
    ]
    dur_rows = [
        [
            InlineKeyboardButton(
                text=_["QU_B_2"].format(played, dur),
                url=f"https://t.me/{_BOT_USERNAME.lstrip('@')}?startgroup=true",
                style="default",
                icon_custom_emoji_id=ICONS["music"],
            )
        ],
        [
            InlineKeyboardButton(
                text=_["QU_B_1"],
                callback_data=f"GetQueued {CPLAY}|{videoid}",
                style="default",
                icon_custom_emoji_id=ICONS["queue"],
            ),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
        ],
    ]
    return InlineKeyboardMarkup(not_dur if DURATION == "Unknown" else dur_rows)


def queue_back_markup(_, CPLAY):
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_["BACK_BUTTON"],
                    callback_data=f"queue_back_timer {CPLAY}",
                    style="default",
                    icon_custom_emoji_id=ICONS["prev"],
                ),
                InlineKeyboardButton(
                    text=_["CLOSE_BUTTON"],
                    callback_data="close",
                    style="danger",
                    icon_custom_emoji_id=ICONS["close"],
                ),
            ]
        ]
    )


def queue_panel_markup(_, chat_id: int, has_next: bool = False):
    row1 = [
        InlineKeyboardButton(
            text="ʀᴇꜰʀᴇsʜ",
            callback_data=f"ADMIN QueueRefresh|{chat_id}",
            style="primary",
            icon_custom_emoji_id=ICONS["repeat"],
        ),
    ]
    if has_next:
        row1.append(InlineKeyboardButton(
            text="sʜᴜꜰꜰʟᴇ",
            callback_data=f"ADMIN Shuffle|{chat_id}",
            style="success",
            icon_custom_emoji_id=ICONS["shuffle"],
        ))
        row1.append(InlineKeyboardButton(
            text="sᴋɪᴘ",
            callback_data=f"ADMIN Skip|{chat_id}",
            style="primary",
            icon_custom_emoji_id=ICONS["skip"],
        ))
    return InlineKeyboardMarkup([
        row1,
        [
            InlineKeyboardButton(text="▷", callback_data=f"ADMIN Resume|{chat_id}", style="success"),
            InlineKeyboardButton(text="II", callback_data=f"ADMIN Pause|{chat_id}", style="primary"),
            InlineKeyboardButton(text="▢", callback_data=f"ADMIN Stop|{chat_id}", style="danger"),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
        ],
    ])


def aq_markup(_, chat_id):
    return [
        [
            InlineKeyboardButton(text="▷", callback_data=f"ADMIN Resume|{chat_id}", style="success"),
            InlineKeyboardButton(text="II", callback_data=f"ADMIN Pause|{chat_id}", style="primary"),
            InlineKeyboardButton(text="‣‣I", callback_data=f"ADMIN Skip|{chat_id}", style="primary"),
            InlineKeyboardButton(text="▢", callback_data=f"ADMIN Stop|{chat_id}", style="danger"),
        ],
        [
            InlineKeyboardButton(
                text="ǫᴜᴇᴜᴇ",
                callback_data=f"ADMIN Queue|{chat_id}",
                style="primary",
                icon_custom_emoji_id=ICONS["queue"],
            ),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
        ],
    ]
