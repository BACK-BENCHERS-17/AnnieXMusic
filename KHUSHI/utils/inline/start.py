import config
from . import ICONS, InlineKeyboardButton


def start_panel(_):
    from KHUSHI import app

    return [
        [
            InlineKeyboardButton(
                text=_["S_B_1"],
                url=f"https://t.me/{app.username}?startgroup=true",
                style="primary",
                icon_custom_emoji_id=ICONS["zap"],
            ),
            InlineKeyboardButton(
                text=_["S_B_2"],
                url=config.SUPPORT_CHANNEL,
                style="default",
                icon_custom_emoji_id=ICONS["globe"],
            ),
        ],
    ]


def private_panel(_):
    from KHUSHI import app

    return [
        [
            InlineKeyboardButton(
                text=_["S_B_1"],
                url=f"https://t.me/{app.username}?startgroup=true",
                style="primary",
                icon_custom_emoji_id=ICONS["zap"],
            )
        ],
        [
            InlineKeyboardButton(
                text=_["S_B_3"],
                callback_data="open_help",
                style="default",
                icon_custom_emoji_id=ICONS["sparkle"],
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["S_B_4"],
                url=config.SUPPORT_CHAT,
                style="default",
                icon_custom_emoji_id=ICONS["user"],
            ),
            InlineKeyboardButton(
                text=_["S_B_2"],
                url=config.SUPPORT_CHANNEL,
                style="default",
                icon_custom_emoji_id=ICONS["globe"],
            ),
        ],
    ]
