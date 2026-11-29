from typing import Union
from . import ICONS, InlineKeyboardButton


def setting_markup(_):
    return [
        [
            InlineKeyboardButton(
                text=_["ST_B_1"],
                callback_data="AUTH_SETTINGS",
                style="default",
                icon_custom_emoji_id=ICONS["shield"],
            ),
            InlineKeyboardButton(
                text=_["ST_B_3"],
                callback_data="LANGUAGE_SETTINGS",
                style="default",
                icon_custom_emoji_id=ICONS["globe"],
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["ST_B_2"],
                callback_data="PLAYBACK_SETTINGS",
                style="default",
                icon_custom_emoji_id=ICONS["music"],
            ),
            InlineKeyboardButton(
                text=_["ST_B_4"],
                callback_data="VOTE_SETTINGS",
                style="default",
                icon_custom_emoji_id=ICONS["settings"],
            ),
        ],
        [
            InlineKeyboardButton(
                text="ᴀᴜᴛᴏᴘʟᴀʏ",
                callback_data="AUTOPLAY_SETTINGS",
                style="primary",
                icon_custom_emoji_id=ICONS["repeat"],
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


def vote_mode_markup(_, current, mode: Union[bool, str] = None):
    is_on = mode is True
    return [
        [
            InlineKeyboardButton(
                text="ᴠᴏᴛɪɴɢ ᴍᴏᴅᴇ",
                callback_data="VOTE_MODE_INFO",
                style="default",
                icon_custom_emoji_id=ICONS["settings"],
            ),
            InlineKeyboardButton(
                text=_["ST_B_5"] if is_on else _["ST_B_6"],
                callback_data="TOGGLE_VOTE_MODE",
                style="success" if is_on else "default",
                icon_custom_emoji_id=ICONS["check"] if is_on else ICONS["close"],
            ),
        ],
        [
            InlineKeyboardButton(text="-2", callback_data="DECREASE_VOTE_COUNT", style="default"),
            InlineKeyboardButton(
                text=f"ᴠᴏᴛᴇs : {current}",
                callback_data="CURRENT_VOTE_INFO",
                style="primary",
            ),
            InlineKeyboardButton(text="+2", callback_data="INCREASE_VOTE_COUNT", style="default"),
        ],
        [
            InlineKeyboardButton(
                text=_["BACK_BUTTON"],
                callback_data="SETTINGS_BACK",
                style="default",
                icon_custom_emoji_id=ICONS["prev"],
            ),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
        ],
    ]


def auth_users_markup(_, status: Union[bool, str] = None):
    admins_only = status is True
    return [
        [
            InlineKeyboardButton(text=_["ST_B_7"], callback_data="AUTH_USERS_INFO", style="default"),
            InlineKeyboardButton(
                text=_["ST_B_8"] if admins_only else _["ST_B_9"],
                callback_data="TOGGLE_AUTH_MODE",
                style="success" if admins_only else "default",
                icon_custom_emoji_id=ICONS["shield"] if admins_only else ICONS["user"],
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["ST_B_1"],
                callback_data="VIEW_AUTH_USERS",
                style="primary",
                icon_custom_emoji_id=ICONS["user"],
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["BACK_BUTTON"],
                callback_data="SETTINGS_BACK",
                style="default",
                icon_custom_emoji_id=ICONS["prev"],
            ),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
        ],
    ]


def playmode_users_markup(
    _,
    Direct: Union[bool, str] = None,
    Group: Union[bool, str] = None,
    Playtype: Union[bool, str] = None,
):
    is_direct = Direct is True
    is_admins = Group is True
    is_play_admin = Playtype is True
    return [
        [
            InlineKeyboardButton(text=_["ST_B_10"], callback_data="SEARCH_MODE_INFO", style="default"),
            InlineKeyboardButton(
                text=_["ST_B_11"] if is_direct else _["ST_B_12"],
                callback_data="TOGGLE_SEARCH_MODE",
                style="success" if is_direct else "default",
                icon_custom_emoji_id=ICONS["zap"] if is_direct else ICONS["music"],
            ),
        ],
        [
            InlineKeyboardButton(text=_["ST_B_13"], callback_data="CHANNEL_MODE_INFO", style="default"),
            InlineKeyboardButton(
                text=_["ST_B_8"] if is_admins else _["ST_B_9"],
                callback_data="TOGGLE_CHANNEL_MODE",
                style="success" if is_admins else "default",
                icon_custom_emoji_id=ICONS["shield"] if is_admins else ICONS["user"],
            ),
        ],
        [
            InlineKeyboardButton(text=_["ST_B_14"], callback_data="PLAY_TYPE_INFO", style="default"),
            InlineKeyboardButton(
                text=_["ST_B_8"] if is_play_admin else _["ST_B_9"],
                callback_data="TOGGLE_PLAY_TYPE",
                style="success" if is_play_admin else "default",
                icon_custom_emoji_id=ICONS["shield"] if is_play_admin else ICONS["user"],
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["BACK_BUTTON"],
                callback_data="SETTINGS_BACK",
                style="default",
                icon_custom_emoji_id=ICONS["prev"],
            ),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data="close",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
        ],
    ]
