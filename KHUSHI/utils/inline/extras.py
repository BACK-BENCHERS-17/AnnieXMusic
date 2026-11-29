from pyrogram.types import InlineKeyboardMarkup
from config import SUPPORT_CHAT
from . import ICONS, InlineKeyboardButton


def botplaylist_markup(_):
    return [
        [
            InlineKeyboardButton(
                text=_["S_B_4"],
                url=SUPPORT_CHAT,
                style="default",
                icon_custom_emoji_id=ICONS["globe"],
            ),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
        ],
    ]


def close_markup(_):
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_["CLOSE_BUTTON"],
                    callback_data="close",
                    style="danger",
                    icon_custom_emoji_id=ICONS["close"],
                ),
            ]
        ]
    )


def add_to_channel_markup(_, bot_username):
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text="ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴘ",
                    url=f"https://t.me/{bot_username}?startgroup=true",
                    style="primary",
                    icon_custom_emoji_id=ICONS["zap"],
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


def supp_markup(_):
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_["S_B_4"],
                    url=SUPPORT_CHAT,
                    style="default",
                    icon_custom_emoji_id=ICONS["globe"],
                ),
            ]
        ]
    )
