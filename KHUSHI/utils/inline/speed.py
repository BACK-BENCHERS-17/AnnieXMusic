from pyrogram.types import InlineKeyboardMarkup
from . import ICONS, InlineKeyboardButton


def speed_markup(_, chat_id, current_speed: float = 1.0):
    def _btn(label: str, val: str, speed_num: float):
        is_active = abs(float(current_speed) - speed_num) < 0.05
        return InlineKeyboardButton(
            text=label,
            callback_data=f"SpeedUP {chat_id}|{val}",
            style="success" if is_active else "default",
            icon_custom_emoji_id=ICONS["check"] if is_active else ICONS["zap"],
        )

    return InlineKeyboardMarkup(
        [
            [
                _btn("0.5x", "0.5", 0.5),
                _btn("0.75x", "0.75", 0.75),
                _btn(_["P_B_4"], "1.0", 1.0),
            ],
            [
                _btn("1.5x", "1.5", 1.5),
                _btn("2.0x", "2.0", 2.0),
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
    )
