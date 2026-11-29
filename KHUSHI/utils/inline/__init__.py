from pyrogram.types import InlineKeyboardButton as OriginalIKB
import inspect

try:
    from pyrogram.enums import ButtonStyle
    _HAS_BUTTON_STYLE = True
except ImportError:
    ButtonStyle = None
    _HAS_BUTTON_STYLE = False

_IKB_PARAMS = set(inspect.signature(OriginalIKB.__init__).parameters.keys())
_HAS_ICON  = "icon_custom_emoji_id" in _IKB_PARAMS
_HAS_STYLE = "style" in _IKB_PARAMS and _HAS_BUTTON_STYLE

if _HAS_BUTTON_STYLE:
    _STYLE_MAP = {
        "primary": ButtonStyle.PRIMARY,
        "success": ButtonStyle.SUCCESS,
        "danger":  ButtonStyle.DANGER,
        "default": ButtonStyle.DEFAULT,
    }
else:
    _STYLE_MAP = {}

def InlineKeyboardButton(*args, **kwargs):
    raw_style = kwargs.pop("style", None)

    if _HAS_STYLE and raw_style is not None:
        if isinstance(raw_style, str):
            kwargs["style"] = _STYLE_MAP.get(raw_style.lower(), ButtonStyle.DEFAULT)
        else:
            kwargs["style"] = raw_style

    if not _HAS_ICON:
        kwargs.pop("icon_custom_emoji_id", None)
    else:
        icon = kwargs.get("icon_custom_emoji_id")
        if icon and isinstance(icon, str):
            try:
                kwargs["icon_custom_emoji_id"] = int(icon)
            except ValueError:
                kwargs.pop("icon_custom_emoji_id", None)

    return OriginalIKB(*args, **kwargs)


from pyrogram.types import InlineKeyboardMarkup


# Verified Telegram custom emoji IDs already used in this bot for native button icons
ICONS = {
    "play":     5039937555403899813,
    "pause":    5039937555403899813,
    "skip":     6192553546102085729,
    "prev":     4981358569468200584,
    "stop":     5040042498634810056,
    "close":    5040042498634810056,
    "check":    5852871561983299073,
    "repeat":   6030657343744644592,
    "shuffle":  5129905231785624480,
    "queue":    6039454987250044861,
    "music":    5994566609002303309,
    "video":    5375464961822695044,
    "zap":      5042334757040423886,
    "settings": 5895592588064328942,
    "globe":    5316832074047441823,
    "user":     5884366771913233289,
    "shield":   5895483165182529286,
    "sparkle":  5039827436737397847,
    "clock":    5123230779593196220,
}


def close_markup(_):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            text=_["CLOSE_BUTTON"],
            callback_data="close",
            style="danger",
            icon_custom_emoji_id=ICONS["close"],
        )
    ]])


from .extras import *
from .help import *
from .play import *
from .queue import *
from .settings import *
from .speed import *
from .start import *
from .speed import *
