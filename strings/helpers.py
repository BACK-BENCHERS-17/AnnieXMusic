
_MUSIC   = '<emoji id="5463107823946717464">🎵</emoji>'
_SHUFFLE = '<emoji id="5129905231785624480">🔀</emoji>'
_ZAP     = '<emoji id="5042334757040423886">⚡️</emoji>'
_DOT     = '<emoji id="5972072533833289156">🔹</emoji>'
_STAR    = '<emoji id="5972072533833289156">🔹</emoji>'
_SPARKLE = '<emoji id="5039827436737397847">✨</emoji>'
_VIDEO   = '<emoji id="5375464961822695044">🎬</emoji>'
_SHIELD  = '<emoji id="5895483165182529286">🛡</emoji>'
_CROWN   = '<emoji id="5039727497143387500">👑</emoji>'
_SEARCH  = '<emoji id="5972072533833289156">🔍</emoji>'
_GIFT    = '<emoji id="5409029744693897259">🎁</emoji>'

BILLI_LOGO = (
    '<emoji id="5042192219960771668">🧸</emoji>'
    '<emoji id="5213400521301313365">🔤</emoji>'
    '<emoji id="5211032856154885824">🔤</emoji>'
    '<emoji id="5211009208064953810">🔤</emoji>'
    '<emoji id="5211009208064953810">🔤</emoji>'
    '<emoji id="5211032856154885824">🔤</emoji>'
)
BILLI_BRAND = BILLI_LOGO
_HELP_HEADER = f"<blockquote>{BILLI_LOGO}</blockquote>\n"
_HELP_FOOTER = (
    '\n<blockquote>ᴘᴏᴡᴇʀᴇᴅ ʙʏ :- '
    '<a href="tg://user?id=8867554878">𝚱 𝚮 𝐔 𝛅 𝚮 𝚰</a></blockquote>'
)

HELP_1 = _HELP_HEADER + f"""
<blockquote><b><u>{_MUSIC} ᴘʟᴀʏ ᴄᴏᴍᴍᴀɴᴅs</u></b></blockquote>

<blockquote>
<b>• /play</b> / <b>,play</b> / <b>play</b> <code>[song name / link]</code>
  ↳ ᴀᴜᴅɪᴏ sᴛʀᴇᴀᴍ ɪɴ ᴠᴏɪᴄᴇ ᴄʜᴀᴛ (ᴡᴏʀᴋs ᴡɪᴛʜᴏᴜᴛ <code>/</code> ᴛᴏᴏ)

<b>• /vplay</b> <code>[song name / link]</code>
  ↳ ᴠɪᴅᴇᴏ sᴛʀᴇᴀᴍ ɪɴ ᴠɪᴅᴇᴏ ᴄʜᴀᴛ

<b>• /cplay</b> <code>[song name / link]</code>
  ↳ ᴘʟᴀʏ ɪɴ ʟɪɴᴋᴇᴅ ᴄʜᴀɴɴᴇʟ

<b>• /playforce</b> <code>[song]</code>
  ↳ ꜰᴏʀᴄᴇ ᴘʟᴀʏ, sᴋɪᴘs ǫᴜᴇᴜᴇ

<b>• /card</b> <code>[song name / link]</code>
  ↳ sᴇɴᴅ ʀɪᴄʜ sᴏɴɢ ᴄᴀʀᴅ (ɪɴʟɪɴᴇ: <code>@bot card [song]</code>)

<b>• /play</b> <code>[YouTube live / radio URL]</code>
  ↳ sᴛʀᴇᴀᴍ ʟɪᴠᴇ / ᴍ3ᴜ8 / ʀᴀᴅɪᴏ
</blockquote>

<blockquote>{_DOT} <b>ɪɴʟɪɴᴇ ᴍᴏᴅᴇ :</b> <code>@bot card</code> · <code>@bot play</code> · <code>@bot vplay</code> · <code>@bot song</code></blockquote>
""" + _HELP_FOOTER

HELP_2 = _HELP_HEADER + f"""
<blockquote><b><u>{_MUSIC} ᴘʟᴀʏʙᴀᴄᴋ ᴄᴏɴᴛʀᴏʟs</u></b></blockquote>

<blockquote>
<b>• /pause</b>                ↳ ᴘᴀᴜsᴇ ᴛʜᴇ sᴛʀᴇᴀᴍ
<b>• /resume</b>               ↳ ʀᴇsᴜᴍᴇ ᴛʜᴇ sᴛʀᴇᴀᴍ
<b>• /skip</b>                 ↳ sᴋɪᴘ ᴄᴜʀʀᴇɴᴛ ᴛʀᴀᴄᴋ
<b>• /skip</b> <code>[N]</code>          ↳ sᴋɪᴘ ɴ ᴛʀᴀᴄᴋs
<b>• /stop</b>                 ↳ sᴛᴏᴘ &amp; ᴄʟᴇᴀʀ ǫᴜᴇᴜᴇ
<b>• /loop</b>                 ↳ ᴛᴏɢɢʟᴇ ʟᴏᴏᴘ ᴏɴ/ᴏꜰꜰ
<b>• /loop</b> <code>[count]</code>      ↳ ʟᴏᴏᴘ ɴ ᴛɪᴍᴇs
<b>• /seek</b> <code>[seconds]</code>   ↳ ꜰᴏʀᴡᴀʀᴅ ʙʏ sᴇᴄᴏɴᴅs
<b>• /seekback</b> <code>[seconds]</code> ↳ ʙᴀᴄᴋᴡᴀʀᴅ ʙʏ sᴇᴄᴏɴᴅs
<b>• /speed</b> <code>[0.25–2.0]</code> ↳ ᴘʟᴀʏʙᴀᴄᴋ sᴘᴇᴇᴅ
<b>• /player</b>               ↳ ɪɴᴛᴇʀᴀᴄᴛɪᴠᴇ ᴘʟᴀʏᴇʀ ᴘᴀɴᴇʟ
</blockquote>

<blockquote>{_SPARKLE} ᴀᴅᴅ <b>c</b> ᴘʀᴇꜰɪx ꜰᴏʀ ᴄʜᴀɴɴᴇʟ ᴘʟᴀʏʙᴀᴄᴋ <code>(e.g. /cpause)</code></blockquote>
""" + _HELP_FOOTER

HELP_3 = _HELP_HEADER + f"""
<blockquote><b><u>{_SHUFFLE} ǫᴜᴇᴜᴇ ᴍᴀɴᴀɢᴇᴍᴇɴᴛ</u></b></blockquote>

<blockquote>
<b>• /queue</b>    ↳ ᴠɪᴇᴡ ᴄᴜʀʀᴇɴᴛ ǫᴜᴇᴜᴇ ʟɪsᴛ
<b>• /shuffle</b>  ↳ sʜᴜꜰꜰʟᴇ ᴛʜᴇ ǫᴜᴇᴜᴇ
<b>• /skip</b> <code>[N]</code>  ↳ sᴋɪᴘ ᴛᴏ ᴛʀᴀᴄᴋ ɴ ɪɴ ǫᴜᴇᴜᴇ
</blockquote>

<blockquote>{_DOT} ǫᴜᴇᴜᴇ ᴄᴀᴘᴀᴄɪᴛʏ ɪs ᴜɴʟɪᴍɪᴛᴇᴅ — sᴛᴀᴄᴋ ᴀs ᴍᴀɴʏ ᴛʀᴀᴄᴋs ᴀs ʏᴏᴜ ᴡᴀɴᴛ!</blockquote>
""" + _HELP_FOOTER

HELP_4 = _HELP_HEADER + f"""
<blockquote><b><u>{_SHIELD} ᴀᴜᴛʜᴏʀɪᴢᴇᴅ ᴜsᴇʀs</u></b></blockquote>

<blockquote>
<b>• /auth</b> <code>[user]</code>     ↳ ɢɪᴠᴇ ᴜsᴇʀ ᴀᴅᴍɪɴ-ʟɪᴋᴇ ᴍᴜsɪᴄ ʀɪɢʜᴛs
<b>• /unauth</b> <code>[user]</code>   ↳ ʀᴇᴠᴏᴋᴇ ᴍᴜsɪᴄ ʀɪɢʜᴛs
<b>• /authusers</b>           ↳ ʟɪsᴛ ᴀʟʟ ᴀᴜᴛʜ ᴜsᴇʀs
</blockquote>

<blockquote>{_DOT} ᴀᴜᴛʜ ᴜsᴇʀs ᴄᴀɴ ᴄᴏɴᴛʀᴏʟ ᴍᴜsɪᴄ ᴡɪᴛʜᴏᴜᴛ ʙᴇɪɴɢ ɢʀᴏᴜᴘ ᴀᴅᴍɪɴ</blockquote>
""" + _HELP_FOOTER

HELP_5 = _HELP_HEADER + f"""
<blockquote><b><u>{_ZAP} ᴅᴏᴡɴʟᴏᴀᴅ</u></b></blockquote>

<blockquote>
<b>• /song</b> <code>[song name or YouTube URL]</code>
   ↳ ᴅᴏᴡɴʟᴏᴀᴅ ᴀᴜᴅɪᴏ ᴏʀ ᴠɪᴅᴇᴏ ꜰɪʟᴇ ᴅɪʀᴇᴄᴛʟʏ ᴛᴏ ᴅᴍ

<b>• /dl</b> <code>[name or URL]</code>
   ↳ sᴀᴍᴇ ᴀs /sᴏɴɢ (sʜᴏʀᴛ ᴀʟɪᴀs)

<b>• /card</b> <code>[name or URL]</code>
   ↳ sᴇɴᴅ ʀɪᴄʜ sᴏɴɢ ᴄᴀʀᴅ (ᴏʀ ɪɴʟɪɴᴇ <code>@bot card [song]</code>)
</blockquote>

<blockquote>{_DOT} <b>ǫᴜᴀʟɪᴛɪᴇs:</b>
• {_MUSIC} ᴀᴜᴅɪᴏ 128ᴋ / ʙᴇsᴛ
• {_VIDEO} ᴠɪᴅᴇᴏ 360ᴘ / 720ᴘ</blockquote>

<blockquote>{_ZAP} ᴡᴏʀᴋs ɪɴ ᴘʀɪᴠᴀᴛᴇ ᴄʜᴀᴛ ᴏɴʟʏ · 48 ᴍʙ ʟɪᴍɪᴛ · ʏᴏᴜᴛᴜʙᴇ sᴜᴘᴘᴏʀᴛ</blockquote>
""" + _HELP_FOOTER

HELP_6 = _HELP_HEADER + f"""
<blockquote><b><u>{_SPARKLE} sᴇᴛᴛɪɴɢs &amp; ᴍᴏᴅᴇs</u></b></blockquote>

<blockquote>
<b>• /settings</b>        ↳ ɪɴᴛᴇʀᴀᴄᴛɪᴠᴇ sᴇᴛᴛɪɴɢs ᴘᴀɴᴇʟ
<b>• /playmode</b>        ↳ ᴛᴏɢɢʟᴇ ᴀᴅᴍɪɴ-ᴏɴʟʏ ᴘʟᴀʏ ᴍᴏᴅᴇ
<b>• /autoplay</b>        ↳ ᴛᴏɢɢʟᴇ ᴀᴜᴛᴏᴘʟᴀʏ (ʟɪᴋᴇ sᴘᴏᴛɪꜰʏ ʀᴀᴅɪᴏ)
<b>• /autoend</b>         ↳ ᴀᴜᴛᴏ-ᴇɴᴅ ᴡʜᴇɴ ᴠᴄ ɪs ᴇᴍᴘᴛʏ
<b>• /language</b>        ↳ ᴄʜᴀɴɢᴇ ʙᴏᴛ ʟᴀɴɢᴜᴀɢᴇ
<b>• /antilink on|off</b> ↳ ᴅᴇʟᴇᴛᴇ ʟɪɴᴋs sᴇɴᴛ ʙʏ ɴᴏɴ-ᴀᴅᴍɪɴs
<b>• /antiflood on|off</b> ↳ ꜰʟᴏᴏᴅ ᴘʀᴏᴛᴇᴄᴛɪᴏɴ
<b>• /nsfw on|off</b>     ↳ ɴsꜰᴡ ᴄᴏɴᴛᴇɴᴛ ꜰɪʟᴛᴇʀ
</blockquote>

<blockquote>{_SPARKLE} ᴀʟʟ sᴇᴛᴛɪɴɢs ᴀʀᴇ ᴘᴇʀ-ɢʀᴏᴜᴘ ᴀɴᴅ sᴀᴠᴇᴅ ɪɴ ᴅᴀᴛᴀʙᴀsᴇ</blockquote>
""" + _HELP_FOOTER

HELP_7 = _HELP_HEADER + f"""
<blockquote><b><u>{_MUSIC} ˹ sᴏɴɢ ʀᴇᴄᴏ ˼</u></b></blockquote>

<blockquote>
<b>• /reco</b>
  ↳ ɢᴇᴛ sᴏɴɢ ʀᴇᴄᴏᴍᴍᴇɴᴅᴀᴛɪᴏɴs

<b>• /reco</b> <code>[song / genre]</code>
  ↳ ʀᴇᴄᴏᴍᴍᴇɴᴅ ʙᴀsᴇᴅ ᴏɴ ǫᴜᴇʀʏ

<b>• /rconfig</b>
  ↳ ᴠɪᴇᴡ / ᴄʜᴀɴɢᴇ ʀᴇᴄᴏ sᴇᴛᴛɪɴɢs

<b>• /rconfig genre</b> <code>[name]</code>
  ↳ ꜱᴇᴛ ᴘʀᴇꜰᴇʀʀᴇᴅ ɢᴇɴʀᴇ

<b>• /rconfig count</b> <code>[1-10]</code>
  ↳ ꜱᴇᴛ ɴᴜᴍʙᴇʀ ᴏꜰ sᴜɢɢᴇsᴛɪᴏɴs
</blockquote>

<blockquote>{_DOT} ɢᴇɴʀᴇs: pop · hiphop · lofi · rock · indie · rnb · edm · classic · bollywood</blockquote>
""" + _HELP_FOOTER

HELP_8 = _HELP_HEADER + f"""
<blockquote><b><u>{_DOT} ʙᴏᴛ sᴛᴀᴛs &amp; ɪɴꜰᴏ</u></b></blockquote>

<blockquote>
<b>• /ping</b>       ↳ ᴄʜᴇᴄᴋ ʙᴏᴛ ʀᴇsᴘᴏɴsᴇ ᴛɪᴍᴇ
<b>• /stats</b>      ↳ ꜰᴜʟʟ sʏsᴛᴇᴍ &amp; ʙᴏᴛ sᴛᴀᴛɪsᴛɪᴄs
<b>• /speedtest</b>  ↳ sᴇʀᴠᴇʀ sᴘᴇᴇᴅ ᴛᴇsᴛ
<b>• /active</b>     ↳ sʜᴏᴡ ᴀᴄᴛɪᴠᴇ sᴛʀᴇᴀᴍɪɴɢ ᴄʜᴀᴛs
</blockquote>

<blockquote>{_STAR} ᴀʟʟ sᴛᴀᴛs ᴀʀᴇ ʀᴇᴀʟ-ᴛɪᴍᴇ ᴀɴᴅ ᴜᴘᴅᴀᴛᴇᴅ ʟɪᴠᴇ</blockquote>
""" + _HELP_FOOTER
