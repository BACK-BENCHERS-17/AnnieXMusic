from . import ICONS, InlineKeyboardButton


def song_markup(_, vidid):
    return [
        [
            InlineKeyboardButton(
                text=_["SG_B_2"],
                callback_data=f"song_helper audio|{vidid}",
                style="primary",
                icon_custom_emoji_id=ICONS["music"],
            ),
            InlineKeyboardButton(
                text=_["SG_B_3"],
                callback_data=f"song_helper video|{vidid}",
                style="default",
                icon_custom_emoji_id=ICONS["video"],
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
        ],
    ]
