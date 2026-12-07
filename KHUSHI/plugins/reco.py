"""KHUSHI — Song Recommendation Plugin: /reco, /rconfig."""

import asyncio
import html
import random

from pyrogram import enums, filters
from pyrogram.types import InlineKeyboardButton as _PlainBtn
from pyrogram.types import InlineKeyboardMarkup, Message

from KHUSHI.utils.inline import ICONS, InlineKeyboardButton

from KHUSHI import app
from KHUSHI.core.mongo import mongodb
from KHUSHI.utils.decorators import KhushiGroupAdmin as AdminRightsCheck
from KHUSHI.utils.decorators_annie.admins import ActualAdminCB
from config import BANNED_USERS, SUPPORT_CHAT

_recodb = mongodb.reco_settings

_BRAND = ""

_EM = {
    "music":  '<emoji id="5463107823946717464">🎵</emoji>',
    "star":   '<emoji id="5972072533833289156">🔹</emoji>',
    "dot":    '<emoji id="5972072533833289156">🔹</emoji>',
    "zap":    '<emoji id="6095843123252957701">⚡️</emoji>',
    "mic":    '<emoji id="5933678317935791830">🎤</emoji>',
    "fire":   '<emoji id="5039644681583985437">🔥</emoji>',
}

# ── Massive Hindi/Punjabi-first song database ──────────────────────────────────
_GENRES: dict[str, list[str]] = {
    "bollywood": [
        "Tum Hi Ho", "Channa Mereya", "Ae Dil Hai Mushkil", "Raabta",
        "Kesariya Brahmastra", "Phir Bhi Tumko Chaahunga", "Bekhayali",
        "Hawayein", "Tera Ban Jaunga", "Pachtaoge", "Ik Vaari Aa",
        "Zaalima", "Kabira", "Tujhe Kitna Chahne Lage", "Enna Sona",
        "Ve Maahi", "Dil Diyan Gallan", "Sooraj Dooba Hai", "Ilahi",
        "Humdard", "Sab Tera", "Galliyan", "Teri Galiyan", "Judaai",
        "Agar Tum Saath Ho", "Khairiyat", "Arijit Singh Best Songs",
        "Phir Le Aaya Dil", "Tu Jaane Na", "Dooba Dooba Rehta Hoon",
        "Meri Aashiqui", "Meri Zindagi Hai Tu", "Tum Se Hi",
        "Tere Liye Prince", "Hasi Ban Gaye", "Hamari Adhuri Kahani",
        "Kalank Title Track", "Aashiqui 2 Tum Hi Ho", "Sun Saathiya",
        "Bahara", "Tere Mast Mast Do Nain", "Teri Meri Prem Kahani",
        "Jo Bhi Main", "Jeena Jeena", "O Sanam Lucky Ali",
    ],
    "punjabi": [
        "Lahore Guru Randhawa", "Morni Banke", "Kala Chashma",
        "Proper Patola", "Illegal Weapon", "Nit Khair Manga",
        "Jatt Da Muqabla", "Backbone", "Slowly Slowly Guru Randhawa",
        "Coka Sukh E", "Ban Ja Rani", "Lamberghini", "Naah Harrdy Sandhu",
        "Surma", "Nikle Currant", "Nach Punjaban", "Lover Diljit",
        "Yeah Baby Garry Sandhu", "Devil Karan Aujla", "Baller",
        "Chull", "Koi Vi Nahi", "Hasina Pagal Deewani",
        "Paani Paani Badshah", "Ik Tara Rabbi Shergill",
        "Jind Mahi Harshdeep Kaur", "Suit Suit", "Taare Ginn",
        "Burjkhalifa", "2 Phone", "Rolex Karan Aujla",
        "Ik Pal Ka Jeena", "Jatt Ludhiane Da", "Ikk Kudi Udta Punjab",
        "Dilnasheen", "Reh Ja Amrinder Gill", "Jinke Liye Neha Kakkar",
        "Tera Ghata Gajendra Verma", "Dildarian", "Sajjna",
        "Nakhre", "Chitta Kurta", "High End Yaarian Jasmine Sandlas",
        "Kali Teri Gut", "Vaaste Dhvani Bhanushali Punjab Version",
    ],
    "romantic": [
        "Tum Hi Ho", "Pehla Nasha", "Aankhon Mein Teri", "Main Shayar Toh Nahin",
        "Dil Ko Maine Di Kasam", "Tera Zikr", "Zindagi Do Pal Ki",
        "Kuch Kuch Hota Hai Title", "O Heeriye", "Sau Dard Hain",
        "Wanna Be Meri Girlfriend", "Kuch Is Tarah Atif Aslam",
        "Woh Lamhe Atif Aslam", "Tera Hone Laga Hoon",
        "Meri Zindagi Hai Tu", "Main Rang Sharbaton Ka",
        "Raabta Deepika", "Enna Sona Arijit", "Hasi Ban Gaye Shreya",
        "Kya Mujhe Pyaar Hai KK", "Aankhon Mein Teri KK",
        "Tu Hi Mera Dil Hans Raj Hans", "Sooraj Ki Baahon Mein",
        "Ek Ladki Ko Dekha To Aisa Laga Old", "Yeh Dil Deewana",
        "Mere Yaar Ki Shaadi Hai", "Dil Ne Yeh Kaha Hai",
    ],
    "sad": [
        "Bekhayali", "Pachtaoge", "Ik Vaari Aa Rockstar", "Main Agar Saamne",
        "Judaai Atif Aslam", "Phir Mohabbat Murda", "Jo Bhi Main Rockstar",
        "Tadap Tadap Ke Devdas", "Dil Ibadat KK", "Tera Hone Laga Hoon",
        "Tu Hi Mera Dil", "Woh Lamhe", "Channa Mereya", "Kya Hua Tera Wada",
        "Mere Bina Creed", "Dil Ko Karar Aaya", "Yaad Piya Ki Aane Lagi Neha",
        "Neele Neele Ambar Par Old", "Teri Yaad Atif Aslam",
        "Kal Ho Naa Ho Title", "Ae Dil Hai Mushkil Title",
        "Ae Zindagi Gale Laga Le", "Kyon Ki Atif Aslam",
        "Mujhse Dosti Karoge Title", "Pyaar Tune Kya Kiya",
        "Tere Bina Jiya Na Jaaye", "Alvida Arijit Singh",
    ],
    "party": [
        "Balam Pichkari", "Desi Beat Bodyguard", "Sheila Ki Jawani",
        "Munni Badnaam", "Fevicol Se", "Tune Maari Entriyaan",
        "Abhi Toh Party Shuru Hui Hai", "Amplifier Imran Khan",
        "Nachde Ne Saare", "Gallan Goodiyaan", "Kar Gayi Chull",
        "Alcoholia", "Husn Hai Suhana", "Dil Luteya", "London Thumakda",
        "Badtameez Dil", "Character Dheela", "Dilbar Dilbar New",
        "Kamariya Mitron", "Slow Motion Bharat",
        "Psycho Saiyaan Saaho", "Genda Phool Badshah",
        "Kala Chashma Baar Baar Dekho", "Naagin Dance",
        "Sauda Khara Khara", "Proper Patola Party",
        "Break Up Party Song", "Dua Karo 83 Film",
    ],
    "hiphop": [
        "Mere Gully Mein Gully Boy", "DIVINE Mirchi", "Emiway Machayenge",
        "Raftaar Black White", "Badshah Paagal", "MC Stan Insaan",
        "KR$NA Asal Mein", "Seedhe Maut Nanchaku", "Yo Yo Honey Singh Blue Eyes",
        "Naezy Aafat", "Gully Boy Asli Hip Hop", "Sher Aaya Sher Gully Boy",
        "Azadi Gully Boy", "BloodClaat Remix Divine", "Bhai Bhai Salman",
        "Dooriyan Badh Gayi AP Dhillon", "With You AP Dhillon",
        "Excuses AP Dhillon", "Arjan Vailly Animal", "Nseeb Karan Aujla",
        "Hundred Proof Karan Aujla", "Not Ur Friend Karan Aujla",
        "47 Karan Aujla", "23 Karan Aujla", "Softly Karan Aujla",
    ],
    "lofi": [
        "Tum Hi Ho Lofi Mix", "Bekhayali Lofi", "Kesariya Lofi Mix",
        "Slow Reverb Hindi Songs", "Channa Mereya Lofi",
        "Pachtaoge Lofi Version", "Raabta Lofi", "Zaalima Lofi Mix",
        "Night Drive Lofi Hindi", "Kho Gaye Hum Kahan Lofi",
        "Tera Hua Lofi", "Vaaste Lofi", "Night Changes Lofi",
        "Death Bed Powfu", "Snowfall Oneheart",
        "Bulleya Lofi Mix", "Nashe Si Chadh Gayi Lofi",
        "Sadda Haq Lofi Rockstar",
    ],
    "phonk": [
        "METAMORPHOSIS INTERWORLD", "Murder In My Mind Kordhell",
        "Close Eyes DVRST", "RAVE Dxrk", "SAHARA Hensonn",
        "SCOPIN Kordhell", "NEON BLADE MoonDeity",
        "LOVELY BASTARDS ZWE1HVNDER", "MONTAGEM PR FUNK",
        "SLAY Eternxlkz", "LAND OF FIRE Kordhell", "Override KSLV Noh",
        "WARNING MC ORSEN", "PSYCHO CRUISE ONIMXRU",
        "VENDETTA MUPP", "Shadow Lady Portwave Phonk",
        "PRINCE OF DARKNESS SHADXWBXRN", "GigaChad Theme Phonk",
        "MTG MANDA BALA", "MONTAGEM BIONICA",
    ],
    "english": [
        "Blinding Lights The Weeknd", "Starboy The Weeknd",
        "Shape of You Ed Sheeran", "Stay The Kid LAROI Justin Bieber",
        "Levitating Dua Lipa", "Heat Waves Glass Animals",
        "Believer Imagine Dragons", "Bones Imagine Dragons",
        "As It Was Harry Styles", "Mockingbird Eminem",
        "Die With A Smile Bruno Mars", "Night Changes One Direction",
        "Lovely Billie Eilish", "Sunflower Post Malone",
        "Cruel Summer Taylor Swift", "After Hours The Weeknd",
        "Counting Stars OneRepublic", "Attention Charlie Puth",
    ],
    "edm": [
        "Faded Alan Walker", "Alone Alan Walker", "Wake Me Up Avicii",
        "Levels Avicii", "Titanium David Guetta", "Animals Martin Garrix",
        "Closer The Chainsmokers", "Don't Let Me Down Chainsmokers",
        "Lean On Major Lazer", "Summer Calvin Harris",
        "Silence Marshmello", "Happier Marshmello",
        "Spectre Alan Walker", "Heroes Tonight Janji",
        "On My Way Alan Walker", "Runaway Galantis",
    ],
    "indie": [
        "Husn Anuv Jain", "Baarishein Anuv Jain", "Alag Aasmaan Anuv Jain",
        "Kasoor Prateek Kuhad", "Cold Mess Prateek Kuhad",
        "Choo Lo The Local Train", "Aaoge Tum Kabhi The Local Train",
        "Dil Mere The Local Train", "Faasle Aditya Rikhari",
        "Samjho Na Aditya Rikhari", "Tu Aisa Kaise Hai Osho Jain",
        "Gul Anuv Jain", "Jo Tum Mere Ho Anuv Jain",
        "Tere Hi Hum Prateek Kuhad", "Waqt Ki Baatein Dream Note",
    ],
    "devotional": [
        "Hanuman Chalisa Shankar Mahadevan", "Jai Shri Ram",
        "Om Namah Shivaya", "Gayatri Mantra", "Wah Wah Ramji",
        "Shree Ram Stuti", "Jai Ganesh Deva", "Allah Ke Bande Kailash",
        "Ik Onkar Waheguru", "Ardas Bhai Gurbani",
        "Deh Shiva Bar Mohe", "Satnam Waheguru Simran",
        "Mahamrityunjaya Mantra", "Om Jai Jagdish Hare Aarti",
        "Teri Mitti Kesari Patriotic",
    ],
    "retro": [
        "Ek Ladki Ko Dekha Roop Kumar Rathod", "Bahut Pyaar Karte Hain",
        "Tere Bina Zindagi Se Koi", "Dil Dhadakne Do Old",
        "Kabhi Kabhi Amitabh", "Mere Mehboob Qayamat Hogi",
        "Yeh Dosti Hum Nahi Todenge", "Aanewala Pal Jaane Wala",
        "Gulabi Aankhen", "Ajeeb Dastan Hai Yeh", "Lag Ja Gale",
        "Tere Bina Jiya Na Jaaye Old", "Pyar Kiya To Darna Kya",
        "Teri Aankhon Mein Andha Koi", "Wada Karo Nahin Chodoge",
        "Mere Naina Sawan Bhadon", "Aapki Nazron Ne Samjha",
        "Dum Maro Dum", "O Mere Dil Ke Chain",
    ],
}

# Flat pool of popular multi-genre songs for random suggestions
_DEFAULT_POOL = (
    _GENRES["bollywood"][:10]
    + _GENRES["punjabi"][:10]
    + _GENRES["phonk"][:6]
    + _GENRES["english"][:6]
    + _GENRES["romantic"][:6]
    + _GENRES["sad"][:5]
    + _GENRES["party"][:5]
)

_GENRE_ALIASES: dict[str, str] = {
    "hindi": "bollywood",
    "desi": "bollywood",
    "bwood": "bollywood",
    "punj": "punjabi",
    "love": "romantic",
    "chill": "lofi",
    "lo-fi": "lofi",
    "slowed": "lofi",
    "reverb": "lofi",
    "rap": "hiphop",
    "hip-hop": "hiphop",
    "dhh": "hiphop",
    "dance": "party",
    "club": "party",
    "dj": "party",
    "funk": "phonk",
    "montagem": "phonk",
    "drift": "phonk",
    "brazilian": "phonk",
    "workout": "phonk",
    "gym": "phonk",
    "pop": "english",
    "eng": "english",
    "hollywood": "english",
    "western": "english",
    "electronic": "edm",
    "techno": "edm",
    "house": "edm",
    "bhajan": "devotional",
    "bhakti": "devotional",
    "spiritual": "devotional",
    "old": "retro",
    "classic": "retro",
    "90s": "retro",
    "80s": "retro",
}


def _resolve_genre_name(raw: str | None) -> str | None:
    if not raw:
        return None
    key = raw.strip().lower().lstrip("#")
    if key in _GENRES:
        return key
    return _GENRE_ALIASES.get(key)


def _detect_reco_genre(text: str | None) -> str | None:
    """Detect the closest matching genre from a user query or seed song title."""
    import re as _re
    import unicodedata as _ud
    norm = _ud.normalize("NFKC", str(text or "")).lower().strip()
    if not norm:
        return None
    direct = _resolve_genre_name(norm)
    if direct:
        return direct
    tokens = _re.findall(r"[a-z0-9-]+", norm)
    for tok in tokens:
        matched = _resolve_genre_name(tok)
        if matched:
            return matched
    if any(k in norm for k in ("kordhell", "interworld", "dvrst", "dxrk", "hensonn", "moondeity", "eternxlkz", "kslv", "automotivo", "krushfunk", "memphis")):
        return "phonk"
    if any(k in norm for k in ("alan walker", "avicii", "marshmello", "chainsmokers", "martin garrix", "calvin harris")):
        return "edm"
    if any(k in norm for k in ("weeknd", "ed sheeran", "billie eilish", "eminem", "dua lipa", "justin bieber", "taylor swift")):
        return "english"
    if any(k in norm for k in ("anuv jain", "prateek kuhad", "local train", "aditya rikhari")):
        return "indie"
    return None

_reco_cache: dict[int, dict] = {}

# ── Per-message session for the "Load More" button ─────────────────────────────
# Keyed by sent-message-id. Each entry tracks the chat, the original query (if
# any), the genre fallback, every song already shown, and the running list of
# all picks so we can rebuild the message after each Load More click.
_reco_session: dict[int, dict] = {}
_RECO_MAX_PICKS = 12  # Stop expanding after this many songs in one message


def _reply(text: str) -> str:
    return f"<blockquote>{text}</blockquote>"


def _build_reco_text(picks: list[str], query: str | None, genre: str) -> str:
    safe_picks = [html.escape(s) for s in picks]
    lines = "\n".join(
        f"{_EM['dot']} <b>{i+1}.</b> <code>{s}</code>"
        for i, s in enumerate(safe_picks)
    )
    header = (
        f"{_EM['fire']} <b><u>˹ ꜱᴏɴɢ ꜱᴜɢɢᴇꜱᴛɪᴏɴꜱ ˼</u></b>\n"
        + (
            f"{_EM['mic']} ꜰᴏʀ: <b>{html.escape(query)}</b>\n"
            if query
            else f"{_EM['zap']} ɢᴇɴʀᴇ: <code>{genre}</code>\n"
        )
        + "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n\n"
        f"{lines}\n\n"
        f"{_EM['star']} ᴛᴀᴘ ᴀɴʏ ʙᴜᴛᴛᴏɴ ʙᴇʟᴏᴡ ᴛᴏ ᴘʟᴀʏ ɪɴsᴛᴀɴᴛʟʏ!"
    )
    return _reply(header)


def _safe_rp_cb(title: str) -> str:
    """Encode `rp:<title>` cleanly within Telegram's 64-byte callback_data limit."""
    clean = _clean_reco_title(title)[:40] or "song"
    raw = clean.encode("utf-8")
    if len(raw) > 58:
        clean = raw[:58].decode("utf-8", errors="ignore").strip() or "song"
    return f"rp:{clean}"


def _build_reco_markup(picks: list[str], can_load_more: bool) -> InlineKeyboardMarkup:
    rows = []
    for s in picks:
        label = s[:35] + "…" if len(s) > 35 else s
        rows.append([InlineKeyboardButton(
            label, callback_data=_safe_rp_cb(s), style="default", icon_custom_emoji_id=ICONS["music"],
        )])
    bottom = []
    if can_load_more:
        bottom.append(InlineKeyboardButton(
            "ʟᴏᴀᴅ ᴍᴏʀᴇ", callback_data="rml:0", style="primary", icon_custom_emoji_id=ICONS["zap"],
        ))
    bottom.append(InlineKeyboardButton(
        "ʀᴇsʜᴜғғʟᴇ", callback_data="rsh:0", style="default", icon_custom_emoji_id=ICONS["shuffle"],
    ))
    bottom.append(InlineKeyboardButton("ᴄʟᴏꜱᴇ", callback_data="close", style="danger", icon_custom_emoji_id=ICONS["close"]))
    rows.append(bottom)
    rows.append([InlineKeyboardButton("ꜱᴜᴘᴘᴏʀᴛ", url=_sc_url(), style="default", icon_custom_emoji_id=ICONS["globe"])])
    return InlineKeyboardMarkup(rows)


def _build_plain_markup(picks: list[str]) -> InlineKeyboardMarkup:
    rows = [
        [_PlainBtn(s[:35] + "…" if len(s) > 35 else s, callback_data=_safe_rp_cb(s))]
        for s in picks
    ]
    rows.append([
        _PlainBtn("˹ꜱᴜᴘᴘᴏʀᴛ˼", url=_sc_url()),
        _PlainBtn("˹ᴄʟᴏꜱᴇ˼", callback_data="close"),
    ])
    return InlineKeyboardMarkup(rows)


async def _generate_more_picks(query: str | None, genre: str, exclude: set[str], n: int) -> list[str]:
    """Return up to n new song suggestions excluding any in `exclude`."""
    new_picks: list[str] = []
    direct_genre = _resolve_genre_name(query) if query else None
    if direct_genre:
        pool = _GENRES.get(direct_genre, _DEFAULT_POOL)
        avail = [s for s in pool if s not in exclude and s not in new_picks]
        if avail:
            random.shuffle(avail)
            return avail[:n]
    if query:
        try:
            yt_picks = await _yt_related(query, n + 4)
            for p in yt_picks:
                if p not in exclude and p not in new_picks:
                    new_picks.append(p)
                    if len(new_picks) >= n:
                        return new_picks
        except Exception:
            pass
    detected = _detect_reco_genre(query) if query else None
    pool = _GENRES.get(detected or genre, _DEFAULT_POOL)
    avail = [s for s in pool if s not in exclude and s not in new_picks]
    if avail:
        random.shuffle(avail)
        for s in avail:
            new_picks.append(s)
            if len(new_picks) >= n:
                break
    return new_picks


def _sc_url() -> str:
    return SUPPORT_CHAT if SUPPORT_CHAT.startswith("http") else f"https://t.me/{SUPPORT_CHAT.lstrip('@')}"


async def _get_rconfig(chat_id: int) -> dict:
    if chat_id in _reco_cache:
        return _reco_cache[chat_id]
    doc = await _recodb.find_one({"chat_id": chat_id})
    cfg = doc if doc else {"chat_id": chat_id, "genre": "bollywood", "count": 5}
    _reco_cache[chat_id] = cfg
    return cfg


async def _save_rconfig(chat_id: int, data: dict):
    _reco_cache[chat_id] = data
    await _recodb.update_one({"chat_id": chat_id}, {"$set": data}, upsert=True)


_RECO_SKIP_BASE_KW = {
    "jukebox", "playlist", "non stop", "nonstop", "mashup",
    "top 10", "top 20", "top 50", "compilation", "jhankar",
    "ringtone", "full album", "all songs", "audio jukebox",
    "video jukebox", "best of", "hits of", "back to back",
    "reaction", "explained", "status", "shorts", "1 hour",
    "karaoke", "cover by", "unplugged", "teaser", "trailer", "podcast",
}
_RECO_SKIP_VIBE_KW = {
    "slowed", "reverb", "lofi", "lo-fi", "remix", "instrumental",
    "bgm", "edit", "bass boosted",
}
_RECO_SKIP_KW = _RECO_SKIP_BASE_KW | _RECO_SKIP_VIBE_KW


def _clean_reco_title(raw: str) -> str:
    import re as _re
    import unicodedata as _ud
    norm = _ud.normalize("NFKC", str(raw or ""))
    t = _re.sub(r"[\(\[][^\)\]]{1,60}[\)\]]", " ", norm)
    t = _re.sub(
        r"\b(official\s+(music\s+|lyrical\s+)?video|official\s+audio|lyrical\s+video|full\s+(song|video)|"
        r"4k\s+video|hd\s+video|t-?series|zee\s+music|sony\s+music|yrf|saregama|tips\s+official|"
        r"latest\s+songs?\s*\d{0,4}|new\s+hindi\s+songs?\s*\d{0,4})\b",
        " ",
        t,
        flags=_re.IGNORECASE,
    )
    t = _re.sub(r"\s*[|│•]\s*.*$", "", t)
    t = _re.sub(r"\s{2,}", " ", t).strip(" -–—|:")
    return t or norm.strip()


def _reco_stem(raw: str) -> str:
    import re as _re
    cleaned = _clean_reco_title(raw)
    cleaned = _re.sub(r"\b(ft|feat|featuring)\b.*$", "", cleaned, flags=_re.IGNORECASE)
    stop = {"the", "a", "an", "and", "of", "in", "on", "to", "for", "with", "by", "from", "song", "music", "audio", "video"}
    words = [w for w in _re.findall(r"[a-z0-9]+", cleaned.lower()) if w not in stop and len(w) > 1]
    return " ".join(words[:6])


def _reco_is_duplicate(cand: str, seen_stems: list[str]) -> bool:
    cs = _reco_stem(cand)
    if not cs:
        return False
    cw = set(cs.split())
    for past in seen_stems:
        if not past:
            continue
        if cs == past or (len(past) >= 5 and len(cs) >= 5 and (past in cs or cs in past)):
            return True
        pw = set(past.split())
        if cw and pw and (len(cw & pw) / min(len(cw), len(pw))) >= 0.6:
            return True
    return False


async def _yt_related(query: str, n: int) -> list[str]:
    """Fetch Spotify-style related tracks for `query` using YouTube Radio Mix + genre/stem awareness."""
    import unicodedata as _ud
    from KHUSHI.utils.formatters import time_to_seconds as _tts

    # If the query itself is a genre keyword (e.g. /reco phonk, /reco lofi), pick from curated genre + live hits.
    direct_genre = _resolve_genre_name(query)
    if direct_genre:
        pool = list(_GENRES.get(direct_genre, _DEFAULT_POOL))
        random.shuffle(pool)
        return pool[:n]

    try:
        from KHUSHI.utils.cf_yt_client import CloudflareYouTubeClient
        _cf = CloudflareYouTubeClient()
    except Exception:
        _cf = None

    try:
        from youtubesearchpython.__future__ import VideosSearch
    except Exception:
        VideosSearch = None

    clean_q = _clean_reco_title(query)
    q_genre = _detect_reco_genre(clean_q)
    allow_vibe_tags = q_genre in ("phonk", "lofi", "edm", "party") or any(
        v in clean_q.lower() for v in ("slowed", "reverb", "lofi", "lo-fi", "remix", "bass boosted")
    )
    min_dur = 30 if q_genre in ("phonk", "edm") else 50
    skip_kw = _RECO_SKIP_BASE_KW if allow_vibe_tags else _RECO_SKIP_KW

    seen_stems: list[str] = []
    seed_stem = _reco_stem(clean_q)
    if seed_stem:
        seen_stems.append(seed_stem)

    titles: list[str] = []

    def _collect(items: list):
        for item in items:
            raw_title = item.get("title", "")
            dur = item.get("duration") or ""
            dur_sec_val = item.get("duration_sec")
            if not raw_title or (not dur and not dur_sec_val):
                continue
            tl = _ud.normalize("NFKC", str(raw_title)).lower()
            if any(kw in tl for kw in skip_kw):
                continue
            if _reco_is_duplicate(raw_title, seen_stems):
                continue
            try:
                dur_s = int(dur_sec_val) if dur_sec_val else int(_tts(str(dur)) or 0)
            except Exception:
                dur_s = 0
            if dur_s and not (min_dur <= dur_s <= 600):
                continue
            display = _clean_reco_title(raw_title)[:45]
            if not display:
                continue
            st = _reco_stem(display)
            if st:
                seen_stems.append(st)
            if display not in titles:
                titles.append(display)

    if _cf and _cf.is_configured:
        try:
            rel_items = await asyncio.wait_for(
                _cf.related(query, seed_query=query, limit=max(16, n * 3)),
                timeout=7,
            )
            if rel_items:
                _collect(rel_items)
        except Exception:
            pass

    if len(titles) < n:
        artist = ""
        if " - " in clean_q:
            artist = clean_q.split(" - ", 1)[0].strip()
        if artist:
            fallback_queries = [f"{artist} best songs audio".strip()]
        elif q_genre == "phonk":
            fallback_queries = ["brazilian phonk montagem", "drift phonk hits"]
        elif q_genre == "lofi":
            fallback_queries = ["lofi chill songs", "slowed reverb lofi"]
        elif q_genre == "edm":
            fallback_queries = ["edm electronic dance hits"]
        elif q_genre:
            fallback_queries = [f"{q_genre} hit songs audio", f"{clean_q} similar vibe songs"]
        else:
            fallback_queries = [f"{clean_q} similar vibe songs", "top trending music hits audio"]
        for sq in fallback_queries:
            if len(titles) >= n * 2:
                break
            items = []
            if _cf and _cf.is_configured:
                try:
                    items = await asyncio.wait_for(_cf.search(sq, limit=12), timeout=6)
                except Exception:
                    items = []
            if not items and VideosSearch is not None:
                try:
                    res = await asyncio.wait_for(VideosSearch(sq, limit=12).next(), timeout=6)
                    items = res.get("result") or []
                except Exception:
                    items = []
            _collect(items)

    if len(titles) > n:
        pool = list(titles[:max(n * 2, 10)])
        random.shuffle(pool)
        return pool[:n]
    return titles[:n]


@app.on_message(
    filters.command(["reco", "recommend", "suggest"], prefixes=["/", ".", "!"]) & ~BANNED_USERS
)
async def reco_cmd(client, message: Message):
    try:
        await message.delete()
    except Exception:
        pass

    chat_id = message.chat.id
    query = message.text.split(None, 1)[1].strip() if len(message.command) > 1 else None

    cfg = await _get_rconfig(chat_id)
    count = min(cfg.get("count", 5), 6)
    genre = cfg.get("genre", "bollywood")

    picks: list[str] = []
    direct_genre = _resolve_genre_name(query) if query else None

    if direct_genre:
        genre = direct_genre
        query_label = None
        pool = list(_GENRES[direct_genre])
        picks = random.sample(pool, min(count, len(pool)))
    elif query:
        query_label = query
        # Try YouTube-based related song search first
        loading = await app.send_message(
            chat_id,
            f"<blockquote>{_EM['zap']} ꜱᴇᴀʀᴄʜɪɴɢ ʀᴇʟᴀᴛᴇᴅ ꜱᴏɴɢꜱ…</blockquote>",
        )
        picks = await _yt_related(query, count)
        try:
            await loading.delete()
        except Exception:
            pass
    else:
        query_label = None

    if not picks:
        # Fallback: local genre pool (also used when no query given)
        if query:
            detected_g = _detect_reco_genre(query)
            if detected_g:
                songs_pool = _GENRES[detected_g]
            else:
                q_lower = query.lower()
                songs_pool = []
                for g, songs in _GENRES.items():
                    if g in q_lower or any(
                        any(w in s.lower() for w in q_lower.split() if len(w) > 2)
                        for s in songs
                    ):
                        songs_pool.extend(songs)
                if not songs_pool:
                    songs_pool = _GENRES.get(genre, _DEFAULT_POOL)
        else:
            songs_pool = _GENRES.get(genre, _DEFAULT_POOL)

        picks = random.sample(songs_pool, min(count, len(songs_pool)))

    can_more = len(picks) < _RECO_MAX_PICKS
    text = _build_reco_text(picks, query_label, genre)
    markup = _build_reco_markup(picks, can_load_more=can_more)

    try:
        sent = await message.reply_text(
            text, reply_markup=markup, parse_mode=enums.ParseMode.HTML,
        )
    except Exception:
        try:
            sent = await message.reply_text(
                text, reply_markup=_build_plain_markup(picks),
                parse_mode=enums.ParseMode.HTML,
            )
        except Exception:
            return

    while len(_reco_session) >= 40:
        _reco_session.pop(next(iter(_reco_session)), None)
    _reco_session[sent.id] = {
        "chat_id": chat_id,
        "query": query_label,
        "genre": genre,
        "shown": set(picks),
        "all_picks": list(picks),
    }
    try:
        from KHUSHI.utils.stream.message_replacer import register_message
        await register_message(chat_id, "sugg", sent)
    except Exception:
        pass

    # Auto-delete after 120 seconds (also drops the session entry)
    async def _auto_del():
        await asyncio.sleep(120)
        try:
            await sent.delete()
        except Exception:
            pass
        _reco_session.pop(sent.id, None)

    asyncio.create_task(_auto_del())


# ── Reshuffle callback ────────────────────────────────────────────────────────
@app.on_callback_query(filters.regex(r"^rsh:") & ~BANNED_USERS)
async def reco_reshuffle_cb(client, query):
    msg = query.message
    sess = _reco_session.get(msg.id)
    if not sess:
        return await query.answer(
            "Session expired — send /reco again", show_alert=True
        )

    await query.answer("Reshuffling…")

    chat_id = sess.get("chat_id", msg.chat.id)
    cfg = await _get_rconfig(chat_id)
    count = min(cfg.get("count", 5), 6)
    user_query = sess.get("query")
    genre = sess.get("genre", "bollywood")

    # Exclude the current set so reshuffle actually returns different songs
    exclude = set(sess.get("all_picks", []))
    new_picks = await _generate_more_picks(user_query, genre, exclude, count)

    # Fallback: if exclusion left nothing, allow repeats from the pool
    if not new_picks:
        new_picks = await _generate_more_picks(user_query, genre, set(), count)

    if not new_picks:
        return await query.answer("Couldn't fetch fresh picks.", show_alert=True)

    sess["all_picks"] = list(new_picks)
    sess["shown"] = set(new_picks)

    can_more = len(new_picks) < _RECO_MAX_PICKS
    new_text = _build_reco_text(new_picks, user_query, genre)
    new_markup = _build_reco_markup(new_picks, can_load_more=can_more)
    try:
        await msg.edit_text(
            new_text, reply_markup=new_markup, parse_mode=enums.ParseMode.HTML,
        )
    except Exception:
        try:
            await msg.edit_text(
                new_text, reply_markup=_build_plain_markup(new_picks),
                parse_mode=enums.ParseMode.HTML,
            )
        except Exception:
            pass


# ── Load-More callback ────────────────────────────────────────────────────────
@app.on_callback_query(filters.regex(r"^rml:") & ~BANNED_USERS)
async def reco_more_cb(client, query):
    msg = query.message
    sess = _reco_session.get(msg.id)
    if not sess:
        return await query.answer(
            "Session expired — send /reco again", show_alert=True
        )

    if len(sess["all_picks"]) >= _RECO_MAX_PICKS:
        return await query.answer("Reached the maximum suggestions!", show_alert=True)

    await query.answer("Fetching more…")

    needed = min(4, _RECO_MAX_PICKS - len(sess["all_picks"]))
    new_picks = await _generate_more_picks(
        sess.get("query"), sess.get("genre", "bollywood"),
        sess["shown"], needed,
    )
    if not new_picks:
        return await query.answer("No more suggestions left.", show_alert=True)

    sess["all_picks"].extend(new_picks)
    sess["shown"].update(new_picks)

    can_more = len(sess["all_picks"]) < _RECO_MAX_PICKS
    new_text = _build_reco_text(
        sess["all_picks"], sess.get("query"), sess.get("genre", "bollywood"),
    )
    new_markup = _build_reco_markup(sess["all_picks"], can_load_more=can_more)
    try:
        await msg.edit_text(
            new_text, reply_markup=new_markup, parse_mode=enums.ParseMode.HTML,
        )
    except Exception:
        try:
            await msg.edit_text(
                new_text, reply_markup=_build_plain_markup(sess["all_picks"]),
                parse_mode=enums.ParseMode.HTML,
            )
        except Exception:
            pass


# ── Public helper used by core/call.py when the queue ends ────────────────────
async def auto_reco_on_queue_end(chat_id: int, last_title: str | None) -> None:
    """Send a /reco-style message in `chat_id` based on the last played song.

    Called by `KHUSHI.core.call.Call.stop_or_autoplay` when autoplay is OFF
    and the queue has just been exhausted, so the user gets fresh suggestions
    without having to type /reco manually.
    """
    try:
        cfg = await _get_rconfig(chat_id)
        genre = cfg.get("genre", "bollywood")
        count = min(cfg.get("count", 5), 6)

        picks: list[str] = []
        query_used = (last_title or "").strip() or None

        if query_used:
            try:
                picks = await _yt_related(query_used, count)
            except Exception:
                picks = []

        if not picks:
            detected_g = _detect_reco_genre(query_used) if query_used else None
            pool = _GENRES.get(detected_g or genre, _DEFAULT_POOL)
            picks = random.sample(pool, min(count, len(pool)))

        if not picks:
            return

        text_body = _build_reco_text(picks, query_used, genre)
        # Prepend a small "queue ended" header so users know why this appeared
        intro = (
            f"<blockquote>{_EM['fire']} <b>ǫᴜᴇᴜᴇ ᴇɴᴅᴇᴅ — ʜᴇʀᴇ'ꜱ ᴡʜᴀᴛ ᴛᴏ ᴘʟᴀʏ ɴᴇxᴛ</b></blockquote>\n"
        )
        full_text = intro + text_body
        markup = _build_reco_markup(picks, can_load_more=len(picks) < _RECO_MAX_PICKS)

        try:
            sent = await app.send_message(
                chat_id, full_text, reply_markup=markup,
                parse_mode=enums.ParseMode.HTML,
            )
        except Exception:
            sent = await app.send_message(
                chat_id, full_text, reply_markup=_build_plain_markup(picks),
                parse_mode=enums.ParseMode.HTML,
            )

        while len(_reco_session) >= 40:
            _reco_session.pop(next(iter(_reco_session)), None)
        _reco_session[sent.id] = {
            "chat_id": chat_id,
            "query": query_used,
            "genre": genre,
            "shown": set(picks),
            "all_picks": list(picks),
        }

        async def _auto_del():
            await asyncio.sleep(180)
            try:
                await sent.delete()
            except Exception:
                pass
            _reco_session.pop(sent.id, None)

        asyncio.create_task(_auto_del())
    except Exception:
        # Never let auto-reco break stream cleanup
        pass


def _build_rconfig_panel(genre: str, count: int) -> tuple[str, InlineKeyboardMarkup]:
    genres_list = "  ".join(f"<code>{g}</code>" for g in _GENRES)
    text = _reply(
        f"{_EM['fire']} <b>˹ ʀᴇᴄᴏ ᴄᴏɴꜰɪɢ ˼</b>\n\n"
        f"{_EM['dot']} ɢᴇɴʀᴇ: <code>{genre}</code>\n"
        f"{_EM['dot']} ᴄᴏᴜɴᴛ: <code>{count}</code>\n\n"
        f"<b>ᴀᴠᴀɪʟᴀʙʟᴇ:</b>\n{genres_list}\n\n"
        f"{_EM['zap']} ᴛᴀᴘ ᴀ ɢᴇɴʀᴇ ʙᴇʟᴏᴡ ᴏʀ ᴜꜱᴇ:\n"
        f"{_EM['dot']} <code>/rconfig genre [name]</code>\n"
        f"{_EM['dot']} <code>/rconfig count [1-6]</code>"
    )
    genre_keys = list(_GENRES.keys())
    rows = []
    for i in range(0, len(genre_keys), 3):
        chunk = genre_keys[i:i + 3]
        rows.append([
            InlineKeyboardButton(
                f"✓ {g}" if g == genre else g,
                callback_data=f"rcg:{g}",
                style="primary" if g == genre else "default",
            )
            for g in chunk
        ])
    rows.append([
        InlineKeyboardButton(
            f"✓ {n}" if n == count else str(n),
            callback_data=f"rcn:{n}",
            style="primary" if n == count else "default",
        )
        for n in range(1, 7)
    ])
    rows.append([InlineKeyboardButton("˹ᴄʟᴏꜱᴇ˼", callback_data="close", style="danger")])
    return text, InlineKeyboardMarkup(rows)


@app.on_message(
    filters.command(["rconfig"], prefixes=["/", ".", "!"]) & filters.group & ~BANNED_USERS
)
@AdminRightsCheck
async def rconfig_cmd(client, message: Message, lang, chat_id):
    args = message.command[1:]
    cfg = await _get_rconfig(chat_id)

    if not args:
        genre = cfg.get("genre", "bollywood")
        count = cfg.get("count", 5)
        panel_text, panel_markup = _build_rconfig_panel(genre, count)
        return await message.reply_text(panel_text, reply_markup=panel_markup)

    sub = args[0].lower()

    if sub == "genre" and len(args) >= 2:
        new_genre = _resolve_genre_name(args[1])
        if not new_genre:
            return await message.reply_text(
                _reply(
                    f"❌ ɪɴᴠᴀʟɪᴅ ɢᴇɴʀᴇ.\n"
                    f"{_EM['dot']} ᴀᴠᴀɪʟᴀʙʟᴇ: {', '.join(_GENRES.keys())}"
                ),
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("˹ᴄʟᴏꜱᴇ˼", callback_data="close", style="danger"),
                ]]),
            )
        cfg["genre"] = new_genre
        await _save_rconfig(chat_id, cfg)
        return await message.reply_text(
            _reply(
                f"{_EM['fire']} ɢᴇɴʀᴇ ꜱᴇᴛ → <code>{new_genre}</code>\n"
                f"{_EM['dot']} ʙʏ: {message.from_user.mention}"
            ),
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("˹ᴄʟᴏꜱᴇ˼", callback_data="close", style="danger"),
            ]]),
        )

    if sub == "count" and len(args) >= 2:
        try:
            new_count = max(1, min(int(args[1]), 6))
        except ValueError:
            return await message.reply_text(
                _reply(f"❌ ᴘʀᴏᴠɪᴅᴇ ᴀ ɴᴜᴍʙᴇʀ <code>1–6</code>."),
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("˹ᴄʟᴏꜱᴇ˼", callback_data="close", style="danger"),
                ]]),
            )
        cfg["count"] = new_count
        await _save_rconfig(chat_id, cfg)
        return await message.reply_text(
            _reply(
                f"{_EM['fire']} ᴄᴏᴜɴᴛ ꜱᴇᴛ → <code>{new_count}</code>\n"
                f"{_EM['dot']} ʙʏ: {message.from_user.mention}"
            ),
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("˹ᴄʟᴏꜱᴇ˼", callback_data="close", style="danger"),
            ]]),
        )

    # Shorthand: `/rconfig phonk` directly sets the genre if args[0] is a valid genre/alias.
    direct_set = _resolve_genre_name(sub)
    if direct_set:
        cfg["genre"] = direct_set
        await _save_rconfig(chat_id, cfg)
        return await message.reply_text(
            _reply(
                f"{_EM['fire']} ɢᴇɴʀᴇ ꜱᴇᴛ → <code>{direct_set}</code>\n"
                f"{_EM['dot']} ʙʏ: {message.from_user.mention}"
            ),
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("˹ᴄʟᴏꜱᴇ˼", callback_data="close", style="danger"),
            ]]),
        )

    await message.reply_text(
        _reply(
            f"{_EM['zap']} ᴜꜱᴇ:\n"
            f"{_EM['dot']} <code>/rconfig genre [name]</code>\n"
            f"{_EM['dot']} <code>/rconfig count [1-6]</code>"
        ),
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("˹ᴄʟᴏꜱᴇ˼", callback_data="close"),
        ]]),
    )


@app.on_callback_query(filters.regex(r"^rc[gn]:") & ~BANNED_USERS)
@ActualAdminCB
async def rconfig_cb(client, query, _):
    chat_id = query.message.chat.id
    cfg = await _get_rconfig(chat_id)
    data = query.data or ""
    if data.startswith("rcg:"):
        new_genre = _resolve_genre_name(data[4:])
        if not new_genre:
            return await query.answer("Invalid genre", show_alert=True)
        cfg["genre"] = new_genre
        await _save_rconfig(chat_id, cfg)
        await query.answer(f"Genre → {new_genre}")
    elif data.startswith("rcn:"):
        try:
            new_count = max(1, min(int(data[4:]), 6))
        except ValueError:
            return await query.answer("Invalid count", show_alert=True)
        cfg["count"] = new_count
        await _save_rconfig(chat_id, cfg)
        await query.answer(f"Count → {new_count}")

    panel_text, panel_markup = _build_rconfig_panel(
        cfg.get("genre", "bollywood"),
        cfg.get("count", 5),
    )
    try:
        await query.message.edit_text(panel_text, reply_markup=panel_markup)
    except Exception:
        pass
