from . import InlineKeyboardButton
import config


def start_panel(_):
    from KHUSHI import app

    return [
        [
            InlineKeyboardButton(
                text=f"➕ {_['S_B_1']}",
                url=f"https://t.me/{app.username}?startgroup=true",
                style="primary",
            ),
            InlineKeyboardButton(
                text=_["S_B_2"],
                url=config.SUPPORT_CHANNEL,
                style="default",
            ),
        ],
    ]


def private_panel(_):
    from KHUSHI import app

    return [
        [
            InlineKeyboardButton(
                text=f"➕ {_['S_B_1']}",
                url=f"https://t.me/{app.username}?startgroup=true",
                style="primary",
            )
        ],
        [
            InlineKeyboardButton(
                text=f"📖 {_['S_B_3']}",
                callback_data="open_help",
                style="success",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["S_B_4"],
                url=config.SUPPORT_CHAT,
                style="default",
            ),
            InlineKeyboardButton(
                text=_["S_B_2"],
                url=config.SUPPORT_CHANNEL,
                style="default",
            ),
        ],
    ]
