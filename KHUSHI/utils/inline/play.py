from . import ICONS, InlineKeyboardButton
from config import BOT_USERNAME as _BOT_USERNAME

_PLAYED = "▰"
_REMAIN = "▱"
_BAR_LEN = 10


def _progress_bar(played_sec: int, duration_sec: int) -> str:
    """Return the styled progress bar string."""
    if duration_sec <= 0:
        return _REMAIN * _BAR_LEN
    pct = min(max(played_sec, 0) / duration_sec, 1.0)
    filled = max(0, min(int(round(_BAR_LEN * pct)), _BAR_LEN))
    return _PLAYED * filled + _REMAIN * (_BAR_LEN - filled)


def _fmt(sec: int) -> str:
    """Format seconds as M:SS or H:MM:SS."""
    m, s = divmod(max(0, int(sec)), 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _add_group_btn():
    """Return the Add to Group button row."""
    return [[
        InlineKeyboardButton(
            text="ᴀᴅᴅ ᴛᴏ ɢʀᴏᴜᴩ",
            url=f"https://t.me/{_BOT_USERNAME.lstrip('@')}?startgroup=true",
            style="primary",
            icon_custom_emoji_id=ICONS["zap"],
        )
    ]]


def track_markup(_, videoid, user_id, channel, fplay):
    return [
        [
            InlineKeyboardButton(
                text=_["P_B_1"],
                callback_data=f"MusicStream {videoid}|{user_id}|a|{channel}|{fplay}",
                style="primary",
                icon_custom_emoji_id=ICONS["music"],
            ),
            InlineKeyboardButton(
                text=_["P_B_2"],
                callback_data=f"MusicStream {videoid}|{user_id}|v|{channel}|{fplay}",
                style="default",
                icon_custom_emoji_id=ICONS["video"],
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data=f"forceclose {videoid}|{user_id}",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            )
        ],
    ]


def control_buttons(_, chat_id, autoplay_on=None):
    ap_label = "ᴀᴜᴛᴏ · ᴏɴ" if autoplay_on else "ᴀᴜᴛᴏ · ᴏꜰꜰ"
    ap_style = "success" if autoplay_on else "default"
    return [
        [
            InlineKeyboardButton(
                text="▷",
                callback_data=f"ADMIN Resume|{chat_id}",
                style="default",
            ),
            InlineKeyboardButton(
                text="II",
                callback_data=f"ADMIN Pause|{chat_id}",
                style="default",
            ),
            InlineKeyboardButton(
                text="↻",
                callback_data=f"ADMIN Replay|{chat_id}",
                style="default",
            ),
            InlineKeyboardButton(
                text="‣‣I",
                callback_data=f"ADMIN Skip|{chat_id}",
                style="default",
            ),
            InlineKeyboardButton(
                text="▢",
                callback_data=f"ADMIN Stop|{chat_id}",
                style="danger",
            ),
        ],
        [
            InlineKeyboardButton(
                text=ap_label,
                callback_data=f"ADMIN Autoplay|{chat_id}",
                style=ap_style,
                icon_custom_emoji_id=ICONS["repeat"],
            ),
            InlineKeyboardButton(
                text="ǫᴜᴇᴜᴇ",
                callback_data=f"ADMIN Queue|{chat_id}",
                style="default",
                icon_custom_emoji_id=ICONS["queue"],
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


def stream_markup_timer(_, chat_id, played, dur, autoplay_on=None):
    from KHUSHI.utils.formatters import time_to_seconds

    played_sec = max(0, time_to_seconds(played))
    duration_sec = max(0, time_to_seconds(dur))
    if duration_sec > 0:
        played_sec = min(played_sec, duration_sec)
    bar = _progress_bar(played_sec, duration_sec)
    dur_label = str(dur).strip() if duration_sec > 0 and ":" in str(dur) else _fmt(duration_sec)

    progress_row = [
        InlineKeyboardButton(
            text=f"{_fmt(played_sec)} {bar} {dur_label}",
            callback_data=f"ADMIN Progress|{chat_id}",
            style="default",
        )
    ]
    return [progress_row] + control_buttons(_, chat_id, autoplay_on=autoplay_on)


def stream_markup(_, chat_id, autoplay_on=None):
    return control_buttons(_, chat_id, autoplay_on=autoplay_on)


def playlist_markup(_, videoid, user_id, ptype, channel, fplay):
    return [
        [
            InlineKeyboardButton(
                text=_["P_B_1"],
                callback_data=f"AnniePlaylists {videoid}|{user_id}|{ptype}|a|{channel}|{fplay}",
                style="primary",
                icon_custom_emoji_id=ICONS["music"],
            ),
            InlineKeyboardButton(
                text=_["P_B_2"],
                callback_data=f"AnniePlaylists {videoid}|{user_id}|{ptype}|v|{channel}|{fplay}",
                style="default",
                icon_custom_emoji_id=ICONS["video"],
            ),
        ],
        [
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data=f"forceclose {videoid}|{user_id}",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
        ],
    ]


def livestream_markup(_, videoid, user_id, mode, channel, fplay):
    return [
        [
            InlineKeyboardButton(
                text=_["P_B_3"],
                callback_data=f"LiveStream {videoid}|{user_id}|{mode}|{channel}|{fplay}",
                style="primary",
                icon_custom_emoji_id=ICONS["play"],
            )
        ],
        [
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data=f"forceclose {videoid}|{user_id}",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            )
        ],
    ]


def slider_markup(_, videoid, user_id, query, query_type, channel, fplay):
    short_query = query[:20]
    return [
        [
            InlineKeyboardButton(
                text=_["P_B_1"],
                callback_data=f"MusicStream {videoid}|{user_id}|a|{channel}|{fplay}",
                style="primary",
                icon_custom_emoji_id=ICONS["music"],
            ),
            InlineKeyboardButton(
                text=_["P_B_2"],
                callback_data=f"MusicStream {videoid}|{user_id}|v|{channel}|{fplay}",
                style="default",
                icon_custom_emoji_id=ICONS["video"],
            ),
        ],
        [
            InlineKeyboardButton(
                text="‹ ᴘʀᴇᴠ",
                callback_data=f"slider B|{query_type}|{short_query}|{user_id}|{channel}|{fplay}",
                style="default",
            ),
            InlineKeyboardButton(
                text=_["CLOSE_BUTTON"],
                callback_data=f"forceclose {short_query}|{user_id}",
                style="danger",
                icon_custom_emoji_id=ICONS["close"],
            ),
            InlineKeyboardButton(
                text="ɴᴇxᴛ ›",
                callback_data=f"slider F|{query_type}|{short_query}|{user_id}|{channel}|{fplay}",
                style="default",
            ),
        ],
    ]
