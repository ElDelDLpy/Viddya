# viddya.py — Viddya: yt-dlp for a-Shell mini (used from the "Viddya" shortcut)
# Location: ~/Documents/Viddya/viddya.py  (everything lives in ~/Documents/Viddya/: script, downloads, cache and temp files)
#   Options (before the command, in any order; they only apply to that run and are not saved):
#     -l en|es                    message language
#     --haptic auto|core|system   vibration mode (overrides haptic_mode in config.json); e.g.: viddya.py --haptic system get ...
#   python3 ~/Documents/Viddya/viddya.py list  URL            -> list of formats (one line per option), then a line "---", then the audio
#                                                               (with --json before `list`: {"title", "formats", "audio", "extras"})
#                                                               languages (nothing after "---" if there are not several): ONE analysis for everything
#   python3 ~/Documents/Viddya/viddya.py langs "<line>"      -> available audio languages (empty if there are not several)
#   python3 ~/Documents/Viddya/viddya.py get "<line>" "<main language>" "<line1,line2,...>"
#         -> prints ONE JSON line: result_ok, abs_file_path, abs_file_title, rel_file_path (from ~/Documents), get_info (size, HDR, status), done_msg ("Done"/"Listo"),
#            view_in_quicklook (true ONLY if the Preview setting is on and the iPhone is unlocked; otherwise the key is absent) and
#            With unlock_wait on, a locked iPhone makes `get` wait for the unlock before printing the JSON.
#            notify_title / notify_body = the final notification already composed (also when it aborts): the shortcut only shows them.
#            Always (also when it aborts): waited_seconds and wait_msg = one line "pause + waited + (why) + saved/not saved" (e.g. "Waited 1:23 (unlock) · saved a.mp4 in Viddya/Downloads").
#   python3 ~/Documents/Viddya/viddya.py lock [seconds]     -> tests the lock detection (lock/unlock the iPhone while it runs)
#   python3 ~/Documents/Viddya/viddya.py haptic all|scan|ready|down|tick|conv|update|done|error|heat|crit|attn  -> tests the Taptic Engine
#   python3 ~/Documents/Viddya/viddya.py settings [NN [MM]]  -> settings menu GENERATED HERE (the shortcut only shows it):
#         settings        -> one line per setting: "NN Label: current value"
#         settings NN     -> options of that setting, one per line: "MM option" (current one marked)
#         settings NN MM  -> applies the option and prints "Label: value"
#       To add a setting, add a row to SETTINGS: the shortcut does not need to change.
# Folders (next to the script, in ~/Documents/Viddya/): Downloads/ (result), Cache/ (list), Temp/ (temporary files)
# Marks: check ✓   = Apple-compatible as is (copied without re-encoding)
#         check ✓?  = codec not detected, it may already be compatible (the real file is checked after downloading)
#         arrow ↻    = probably needs conversion (ffmpeg + videotoolbox/aac)
# The list is built BEFORE downloading, only from what yt-dlp says, and it is sometimes wrong. That is why, when
# each download finishes, the REAL FILE IS CHECKED (container, codecs, pixel format) and only then is it decided:
# compatible -> copied | only the container differs -> repackaged | not compatible -> converted.
# At the end of `get` (video) the RESULT file is read again and the banner / get_info shows its dynamic range and bit depth:
#   "HDR10 10-bit" (kept) | "HDR10 10-bit → SDR 8-bit" (HDR dropped: keep_hdr off or 8-bit encoder) | "SDR 8-bit" | HLG | DV (Dolby Vision)
#   python3 ~/Documents/Viddya/viddya.py info     -> free space (iOS figure and statvfs), memory available, device model/RAM and hardware decoders
#   python3 ~/Documents/Viddya/viddya.py version  -> prints the version
#   python3 ~/Documents/Viddya/viddya.py update   -> updates pip and yt-dlp right now and prints their versions
#   python3 ~/Documents/Viddya/viddya.py shortcut VERSION -> compares the shortcut's VERSION with shortcut/version.json of the repo and prints ONE JSON line:
#                   {"state": "update", "version": ..., "notes": ...} | {"state": "ok", "version": ...} | {"state": "fail", "msg": "no connection"...}
#   URL for `list` and the 3 arguments of `get`: the shortcut sends them as "b64:" + Base64 (so quotes, $ or ` coming from the
#                   site never reach the shell as such); without the "b64:" prefix they are used as is (older shortcuts).
import sys, os, re, json, glob, shutil, time, copy, threading, subprocess, atexit, unicodedata, warnings, hashlib
# In Execute Long Command stderr is merged into the output the shortcut parses: a stray Python warning would corrupt the JSON.
warnings.filterwarnings("ignore")
os.environ.setdefault("PYTHONWARNINGS", "ignore")

BASE = os.path.dirname(os.path.abspath(__file__))
DOWNLOADS = os.path.join(BASE, "Downloads")
CACHE_DIR = os.path.join(BASE, "Cache")
TMP_DIR = os.path.join(BASE, "Temp")
HAP_DIR = os.path.join(BASE, "Haptics")
CONFIG = os.path.join(BASE, "config.json")
VERSION = "0.1.5.35"
for _d in (DOWNLOADS, CACHE_DIR, TMP_DIR):
    try:
        os.makedirs(_d, exist_ok=True)
    except OSError:
        pass
try:
    os.chdir(BASE)
except OSError:
    pass

# --- Configuration (config.json, next to the script; it can be edited by hand) --------------
#   haptics  : true/false  vibration at each stage (also: viddya.py haptics on|off|toggle|status)
#   haptic_mode : "auto" (Core Haptics and, if it fails, system haptics) | "core" (Core Haptics only, no fallback)
#                 | "system" (system haptics only) -- also: viddya.py haptics auto|core|system
#   lang     : "shortcut" (uses the shortcut's -l) | "en" | "es"
#   keep_hdr : true = keeps 10 bits and HDR when converting | false = always converts to 8 bits (no tone mapping)
#   author_mode  : "both" (default: "Name, @user") | "name" (profile name) | "handle" (@username, falls back to the name) | "off" (hides the author line) -- only the format menu title
#   metadata     : what is written inside the file:
#                  "off" = nothing | "basic" = title, author and source link (comment)
#                  | "author" = basic + @user as a second author ("Name, @user")
#                  | "extra" = basic + hidden tags Files does not show (composer = @user, date, description = original caption)
#                  | "all" (default) = author + extra
#   folder_by    : "off" (default: everything in Downloads/) | "author" | "site" | "author/site" | "site/author" | "album" | "year" = how the
#                  result is sorted into folders inside Downloads/ (Downloads/<Author>/<file>, Downloads/<Author>/<Site>/<file>...).
#                  author = profile name (or @user) | site = e.g. "youtube.com" | album = album tag or playlist title | year = upload year.
#                  A part that is unknown is skipped (no author = the file stays in the level above). Settings > Folder order.
#   write_mode   : "new" (default, how it always worked) | "overwrite" = what to do when a file with the same name already exists in the
#                  destination folder: new = a variant is created (Title (2).mp4) | overwrite = the old file is replaced and the
#                  notification says so. Everything is built in Temp/ and only at the very end (converted and checked) the result is
#                  MOVED to Downloads/ (or the author folder), so the old file is never touched if something fails. Settings > If name exists.
#   show_free    : true = shows the free space (GB) as the last line of the format menu title | false = hides it
#   show_ram     : false (default) | true = the banner text line shows the free RAM of the whole iPhone / total RAM, e.g.
#                  "\u25a4 2.1/5.6 GB" (shorter if it does not fit). Estimate: free + inactive pages. Settings > Show free RAM.
#   show_title   : "list" (default) | "off" | "download" | "both" = where the original title of the video is shown: the format
#                  menu title (list), the banner title during `get` (download). Settings > Show title.
#   show_ffmpeg      : true (default) | false = while ffmpeg converts, the banner text line shows the encoder, ffmpeg's real speed
#                  (x times the video's duration) and the codec of the source, e.g. "hevc-vt 1.8x vp9" (shorter if it does not
#                  fit; false = only the encoder). Settings > Show ffmpeg details.
#   show_site    : false (default) | true = shows the site the file comes from (e.g. "youtube.com"): a line in the format menu title, the
#                  banner title during `get`, a page of the Wi-Fi pause and the "site" key of the JSON (empty if off or unknown)
#   heat_warn : true (default) | false = off | WARNING only: if the iPhone is in thermal state serious/critical, the banner title
#                  shows "Viddya ♨︎ Hot serious" at any stage (analyzing, downloading, converting). It never pauses or stops anything.
#                  Changed from Settings > Heat warning in the shortcut.
#   preview      : "files" (default, opens the Files app via shareddocuments) | "ashell" (a-Shell Get File + Quick Look) | "ios" (iOS Get File + Quick Look)
#                  | "off". The JSON of `get` carries "preview_mode", plus "view_in_quicklook": true if not off and unlocked.
#   codec        : "auto" (default) | "hevc" | "h264" = VIDEO codec to prefer WHEN a conversion is needed (already compatible video is
#                  still copied as is). auto = HEVC, or H.264 when HDR/10 bits are dropped (keep_hdr off). hevc/h264 = that one
#                  first, the other as a fallback. H.264 is never used for HDR or 10 bits while keep_hdr is on.
#   auto_update  : true (default) | false = once a week, at the start of `list`, updates pip and yt-dlp (pip install -U) in
#                  silence. If there is no network it just tries again later. Changed from Settings > Weekly updates.
#   analysis_cache    : true (default) | false = `list` reuses the last analysis of the SAME url instead of querying the site again
#                  (only if it is recent, see LIST_CACHE_MAX_AGE, and the video is not a live stream). With it off, every
#                  `list` queries the site. Also: viddya.py haptics cache on|off|toggle|status|list
#   dl_cache     : true (default) | false = download cache of 24 h: the tracks `get` downloads (video, each audio language) are kept in
#                  Cache/Dl/ and reused if the SAME video asks for the SAME format again within 24 h (another language, another
#                  quality's audio, a new conversion...). If every track is saved, `get` does not use the network at all. It is a
#                  hard link of the downloaded file (no extra space while it exists). Entries older than 24 h, or beyond DLC_MAX_BYTES
#                  (oldest first), are deleted at the start of every `get`; turning it off deletes everything. Settings > Download cache.
#   cell_warn     : true (default) | false = WARNING only: with cellular data (and mobile data NOT blocked) the banner title shows
#                  "\u21c5 Cell" in the phases that use the network, only if the download is heavy (see CELL_WARN_MB). (The "waits for
#                  Wi-Fi" notice of block_cell and "no connection" are not warnings: they always show.) `list`/`get` stop at once
#                  with "no connection". Settings > Mobile data warning.
#   block_cell   : true (default) | false = BLOCK mobile data in `get`: with cellular data `get` PAUSES (before analyzing/downloading,
#                  or in the middle if the iPhone switches to cellular): the banner says "Connect to Wi-Fi" and rotates a hint (turn off the block in Config) and it continues by
#                  itself when Wi-Fi/Ethernet is back. false = downloads normally on cellular data. The weekly update also skips
#                  cellular data while it is blocked. Settings > Block mobile data.
#                  (Replaces the old "cell_data" on|off|min: the old key is dropped from the config file; the "min" mode no longer exists.)
#   max_wait    : 4 (default) | 1 | 2 | 8 | 15 | 30 = minutes `get` waits when it NEEDS ATTENTION (the pause above): it vibrates ("attn",
#                  3 long vibrations) every ATTN_EVERY (4) seconds; if nobody attends it in that time it aborts and prints
#                  "VIDDYA_ERROR: Waited ... and it was not attended; aborted the process of: ..." (+ wait and site lines), like any error.
#   (banner: the text line shows "\u25a6 N" = fragments being downloaded in parallel right now, only on HLS/DASH)
#   frag_threads : 4 (default) | 1 | 2 | 8 | 16 = fragments downloaded in parallel (yt-dlp concurrent_fragment_downloads). Only HLS/DASH
#                  (many small fragments) gain speed; a direct MP4 is unchanged. It is capped at 2 when the iPhone is in thermal state
#                  serious/critical or has little memory. Changed from Settings > Parallel fragments.
#   parallel_dl  : 4 (default) | 1 ... 1000 = tracks downloaded AT THE SAME TIME (video + audio languages of one video; playlists later).
#                  The real number is never above the tracks that exist, and it is capped at 2 when the iPhone is hot or low on memory.
#                  The banner shows "\u21c9 N" = downloads running right now. Changed from Settings > Parallel downloads.
#   battery_warn   : true (default) | false = off | WARNING only (never pauses anything): the banner title shows "Bat NN%" when the
#                  battery is at 20% or less and unplugged, and "Eco" (Ahorro) when Low Power Mode is on. Settings > Battery warning.
#   unlock_wait  : true (default) = if locked when the file is ready, it vibrates and WAITS | false = `get` ignores the lock screen when the file is ready, it vibrates
#                  and WAITS for the unlock (up to max_wait minutes, 3 vibrations every ATTN_EVERY s) before printing the JSON.
# If the file is missing, corrupt or lacks keys, the default values are used and it is rewritten in full.
# --- Glyphs: ONE definition per idea, reused by the banner, the lists and the settings menu (\ufe0e = text style, never a color emoji) ---
G_OK, G_UNK, G_FAIL = "\u2713", "\u2713?", "\u2715"
G_SCAN, G_DOWN, G_CONV, G_PROC, G_TIME = "\u2315", "\u2913", "\u21bb", "\u2699\ufe0e", "\u25f7"
G_PAUSE, G_BLOCK, G_CACHE = "\u23f8\ufe0e", "\u2298", "\u26c3"
G_WARN, G_HEAT, G_CHG, G_DIS = "\u26a0\ufe0e", "\u2668\ufe0e", "\u26a1\ufe0e", "\u25be"
G_WIFI, G_ETH, G_CELL = "\u224b", "\u21c4", "\u21c5"
G_FRAG, G_PAR, G_RAM = "\u25a6", "\u21c9", "\u25a4"
G_AUTHOR, G_TITLE, G_FREE, G_SITE = "\u25ce", "\u25b7", "\u26c1", "\u2302"
G_LANG, G_HAPTIC, G_PREVIEW, G_UPDATE, G_HDR, G_INFO = "\u6587A", "\u223f", "\u2750", "\u2912", "\u2600\ufe0e", "\u2139\ufe0e"
G_STAR, G_TO, G_PATH = "\u2605", "\u2192", "\u25b8"
# --- Settings: ONE row per setting. Defaults, validation and the menu all come from here ---
ONOFF = (True, False)
# key: (glyph, label en, label es, allowed values, default). The order here is the order in the menu.
SETTINGS = {
    "lang": (G_LANG, "Script language", "Idioma del script", ("shortcut", "en", "es"), "shortcut"),
    "haptics": (G_HAPTIC, "Haptics", "Vibraci\u00f3n", ("auto", "core", "system", "off"), True),
    "heat_warn": (G_HEAT, "Heat warning", "Aviso de calor", ONOFF, True),
    "cell_warn": (G_CELL, "Mobile data warning", "Aviso de datos m\u00f3viles", ONOFF, True),
    "block_cell": (G_BLOCK, "Block mobile data", "Bloquear datos m\u00f3viles", ONOFF, True),
    "max_wait": (G_TIME, "Max wait (min)", "Espera m\u00e1xima (min)", (1, 2, 4, 8, 15, 30), 4),
    "battery_warn": (G_CHG, "Battery warning", "Aviso de bater\u00eda", ONOFF, True),
    "frag_threads": (G_FRAG, "Parallel fragments", "Fragmentos paralelos", (1, 2, 4, 8, 16), 4),
    "parallel_dl": (G_PAR, "Parallel downloads", "Descargas paralelas", (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1000), 4),
    "analysis_cache": (G_SCAN, "Analysis cache", "Cach\u00e9 de an\u00e1lisis", ONOFF, True),
    "dl_cache": (G_CACHE, "Download cache (24 h)", "Cach\u00e9 de descargas (24 h)", ONOFF, True),
    "preview": (G_PREVIEW, "Preview", "Vista previa", ("off", "files", "ashell", "ios"), "files"),
    "unlock_wait": (G_PAUSE, "Wait for unlock", "Esperar desbloqueo", ONOFF, True),
    "auto_update": (G_UPDATE, "Weekly updates", "Actualizaci\u00f3n semanal", ONOFF, True),
    "codec": (G_CONV, "Video codec", "C\u00f3dec de video", ("auto", "hevc", "h264"), "auto"),
    "keep_hdr": (G_HDR, "Keep HDR", "Mantener HDR", ONOFF, True),
    "author_mode": (G_AUTHOR, "Author in list", "Autor en lista", ("name", "handle", "both", "off"), "both"),
    "metadata": (G_INFO, "Metadata", "Metadatos", ("off", "basic", "author", "extra", "all"), "all"),
    "folder_by": (G_PATH, "Folder order", "Orden de carpetas", ("off", "author", "site", "author/site", "site/author", "album", "year"), "off"),
    "write_mode": (G_TO, "If name exists", "Si el nombre existe", ("new", "overwrite"), "new"),
    "show_free": (G_FREE, "Show free space", "Mostrar espacio libre", ONOFF, True),
    "show_title": (G_TITLE, "Show title", "Mostrar t\u00edtulo", ("off", "list", "download", "both"), "list"),
    "show_site": (G_SITE, "Show site", "Mostrar sitio", ONOFF, False),
    "show_ram": (G_RAM, "Show free RAM", "Mostrar RAM libre", ONOFF, False),
    "show_ffmpeg": (G_PROC, "Show ffmpeg details", "Mostrar detalles de ffmpeg", ONOFF, True),
}
# "haptics" is one menu row but two keys in config.json: haptics (on/off) and haptic_mode
CFG_DEFAULT = {k: r[4] for k, r in SETTINGS.items()}
CFG_DEFAULT["haptic_mode"] = "auto"
CFG = dict(CFG_DEFAULT)


def cfg_valid(k, v):
    if type(v) is not type(CFG_DEFAULT[k]):
        return False
    if k == "haptics":
        return True
    return v in (("auto", "core", "system") if k == "haptic_mode" else SETTINGS[k][3])


def cfg_save():
    try:
        with open(CONFIG, "w", encoding="utf-8") as fh:
            json.dump(CFG, fh, indent=2)
            fh.write("\n")
    except OSError:
        pass


def cfg_load():
    try:
        with open(CONFIG, encoding="utf-8") as fh:
            raw = json.load(fh)
        raw = raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        raw = {}
    old = dict(raw)
    if isinstance(raw.get("preview"), bool):      # older config: true/false
        old["preview"] = "files" if raw["preview"] else "off"
    if isinstance(raw.get("show_title"), bool):   # older config: true/false
        old["show_title"] = "download" if raw["show_title"] else "list"
    for k, d in CFG_DEFAULT.items():
        CFG[k] = old[k] if (k in old and cfg_valid(k, old[k])) else d
    if raw != CFG:
        cfg_save()


cfg_load()

CACHE = os.path.join(CACHE_DIR, "Viddya_cache.json")
INFO = os.path.join(CACHE_DIR, "Viddya_info.json")
INFO_MAX_AGE = 600  # seconds; after that the links may have expired and the video is analyzed again
# `list` (with analysis_cache on) is stricter than `get`: the age always counts from the REAL extraction (a cache hit never
# renews it), so a hit must leave time to choose in the shortcut's menus before `get` would have to analyze again.
LIST_CACHE_MAX_AGE = INFO_MAX_AGE - 180

LANG = "en"
MODE_OVERRIDE = None
TXT = {
    "scan":   ("Analyzing", "Analizando"),
    "down":   ("Downloading", "Descargando"),
    "conv":   ("Converting", "Convirtiendo"),
    "proc":   ("Processing", "Procesando"),
    "init":   ("Starting", "Iniciando"),
    "done":   ("Done", "Listo"),
    "audio":  ("Audio", "Audio"),
    "video":  ("video", "video"),
    "nofmt":  ("no downloadable formats found", "no se encontraron formatos descargables"),
    "badsel": ("invalid selection", "seleccion invalida"),
    "nofile": ("the final file was not created (check ffmpeg)", "no se genero el archivo final (revisa ffmpeg)"),
    "usage":  ("usage: viddya.py [-l en|es] [--haptic auto|core|system] list URL | langs SEL | get SEL [MAIN] [EXTRAS] | settings [N [M]]",
               "uso: viddya.py [-l en|es] [--haptic auto|core|system] list URL | langs SEL | get SEL [PRINCIPAL] [EXTRAS] | settings [N [M]]"),
    "unknown": ("unknown command", "comando desconocido"),
    "converted": ("converted", "convertido"),
    "inst":   ("Installing", "Instalando"),
    "upd":    ("Updating", "Actualizando"),
    "updfail": ("update failed", "fallo la actualizacion"),
    "instfail": ("could not install", "no se pudo instalar"),
    "copied": ("copied without re-encoding", "copiado sin recodificar"),
    "remuxed": ("repackaged without re-encoding", "reempaquetado sin recodificar"),
    "check":  ("Checking file", "Revisando archivo"),
    "checked": ("checked", "revisado"),
    "already": ("already compatible", "ya era compatible"),
    "cached": ("From cache", "Desde cache"),
    "movefail": ("could not save the result (it stays in", "no se pudo guardar el resultado (queda en"),
    "replaced": ("Replaced the existing file", "Reemplazo el archivo existente"),
    "kept":   ("conversion failed, original kept", "no se pudo convertir, se conservo el original"),
    "convfail": ("could not convert; files kept in", "no se pudo convertir; archivos conservados en"),
    "hot":    ("Hot", "Caliente"),
    "freegb": ("%s GB free", "%s GB libres"),
    "nospace": ("not enough space: needs ~%s GB, %s GB free", "no hay espacio: se necesitan ~%s GB, hay %s GB libres"),
    "offline": ("no connection", "sin conexion"),
    "nodata": ("No data", "Sin datos"),
    "pausetitle": ("Connect to Wi-Fi", "Con\u00e9ctate a Wi-Fi"),
    "pausetxt": ("Paused \u00b7 auto-resumes", "Pausado \u00b7 reanuda solo"),
    "pausehint1": ("or turn off mobile data block", "o desactiva bloqueo de datos"),
    "pausehint2": ("in Config " + G_PATH + " Block mobile data", "en Config " + G_PATH + " Bloquear datos m\u00f3viles"),
    "bat":    ("Bat", "Bat"),
    "eco":    ("Eco", "Ahorro"),
    "cell":   ("Cell", "Datos"),
    "netok":  ("Network", "Red"),
    "nodl":   ("Waits for Wi-Fi", "Esperar\u00e1 Wi-Fi"),
    "unlock": ("Unlock iPhone", "Desbloquea"),
    "ready":  ("Ready \u00b7 waiting for you", "Listo \u00b7 te espero"),
    "p_scan": ("Analysis", "An\u00e1lisis"),
    "p_down": ("Download", "Descarga"),
    "w_none": ("No wait", "Sin espera"),
    "w_wait": ("Waited %s", "Esper\u00e9 %s"),
    "w_net": ("Wi-Fi", "Wi-Fi"),
    "w_unlock": ("unlock", "desbloqueo"),
    "w_saved": ("saved %s in %s", "se guard\u00f3 %s en %s"),
    "w_nosave": ("nothing saved", "no se guard\u00f3 nada"),
    "abortmsg": ("Waited %s and it was not attended; aborted the process of:", "Se esper\u00f3 durante %s y no se atendi\u00f3; se abort\u00f3 el proceso de:"),
}


def t(key):
    return TXT[key][1 if LANG == "es" else 0]


# One for the file name (FILE_MAX) and a shorter one for the progress banner (SHOW_MAX). They remove what
# breaks file names, the shell or the banner (emoji, control characters, / \\ : * ? " < > | $ ` etc.)
# and cut at a word boundary. The FULL original title always goes to the file metadata.
FILE_MAX = 60
FILE_MAX_BYTES = 150
SHOW_MAX = 32
HEAD_AUTHOR_MAX = 28
HEAD_TITLE_MAX = 52
_SEP = re.compile(r"\s*[/\\|]+\s*")
_DROP = re.compile(r"[*?\"<>$`^~#%;!{}\[\]=@]")


def safe_title(raw, maxlen=FILE_MAX, ell=False, maxbytes=FILE_MAX_BYTES):
    s = unicodedata.normalize("NFKC", str(raw or ""))
    s = s.replace("&", " y " if LANG == "es" else " and ")
    s = "".join(" " if ch in "\r\n\t" else ch for ch in s
                if unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Co", "Cn", "So", "Sk")
                and not 0xFE00 <= ord(ch) <= 0xFE0F or ch in "\r\n\t")
    s = _SEP.sub(" - ", s).replace(":", " -")
    s = _DROP.sub("", s)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"(?:\s*-\s*){2,}", " - ", s).strip(" .-_,")
    if not s:
        return "video"
    room = maxlen - (1 if ell else 0)
    if len(s) <= maxlen and len(s.encode("utf-8")) <= maxbytes:
        return s
    s = s[:room]
    while len(s.encode("utf-8")) > maxbytes:
        s = s[:-1]
    k = s.rfind(" ")
    if k >= len(s) * 0.6:
        s = s[:k]
    s = s.rstrip(" .-_,'(")
    return (s + "\u2026") if ell else (s or "video")


def site_host(info=None, url=""):
    """Site the file comes from (\"youtube.com\"): the domain of the page, without www/m. \"\" if it cannot be told."""
    from urllib.parse import urlparse
    h = ""
    try:
        if isinstance(info, dict):
            h = info.get("webpage_url_domain") or urlparse(info.get("webpage_url") or "").hostname or ""
        if not h:
            h = urlparse(url or "").hostname or ""
    except Exception:
        h = ""
    return re.sub(r"[^a-z0-9.\-]", "", re.sub(r"^(www|m|mobile)\.", "", h.lower()))[:30]


def list_head(info, url=""):
    mode, name, hd = CFG["author_mode"], pick_author(info), pick_handle(info)
    nm = safe_title(name, HEAD_AUTHOR_MAX, True) if any(ch.isalnum() for ch in name) else ""
    hh = ("@" + safe_title(hd, 20, True)) if any(ch.isalnum() for ch in hd) else ""
    if mode == "off":
        head = ""
    elif mode == "handle":
        head = hh or nm
    elif mode == "both" and nm and hh and hd.lower() != name.lower():
        head = nm + ", " + hh
    else:
        head = nm
    lines = [G_AUTHOR + " " + head] if head else []
    if CFG["show_title"] in ("list", "both"):
        lines.append(G_TITLE + " " + safe_title(info.get("title"), HEAD_TITLE_MAX, True))
    site = site_host(info, url) if CFG["show_site"] else ""
    return "\n".join(lines + ([G_SITE + " " + site] if site else []))


def folder_parts(meta, base, url):
    """Subfolders of Downloads/ for CFG["folder_by"] ("author/site" -> ["Author", "youtube.com"]); an unknown part is skipped."""
    meta, base = meta or {}, base if isinstance(base, dict) else {}
    vals = {"author": meta.get("author") or meta.get("handle") or "",
            "site": site_host(base, url),
            "album": str(base.get("album") or base.get("playlist_title") or "").strip(),
            "year": (str(meta.get("date") or base.get("upload_date") or "")[:4] if re.match(r"\d{4}", str(meta.get("date") or base.get("upload_date") or "")) else "")}
    out = []
    for k in CFG["folder_by"].split("/"):
        v = vals.get(k, "")
        if any(ch.isalnum() for ch in v):
            out.append(safe_title(v, 40))
    return out


def unique_path(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists("%s (%d)%s" % (base, n, ext)):
        n += 1
    return "%s (%d)%s" % (base, n, ext)


def pick_author(info):
    if not isinstance(info, dict):
        return ""
    for k in ("artist", "creator", "uploader", "channel", "uploader_id"):
        v = info.get(k)
        if isinstance(v, (list, tuple)):
            v = ", ".join(str(x) for x in v if x)
        if v and str(v).strip():
            return str(v).strip()
    return ""


def pick_handle(info):
    if isinstance(info, dict):
        for k in ("uploader_id", "channel", "uploader"):
            v = str(info.get(k) or "").strip().lstrip("@")
            if v and not v.isdigit() and " " not in v:
                return v
    return ""


def meta_text(s, maxlen=250):
    s = unicodedata.normalize("NFC", str(s or ""))
    s = "".join(" " if ch in "\r\n\t" else ch for ch in s if unicodedata.category(ch) not in ("Cc", "Cs", "Co", "Cn") or ch in "\r\n\t")
    s = s.replace('"', "'").replace("\\", "/")
    for ch in "$`":
        s = s.replace(ch, "")
    return re.sub(r"\s+", " ", s).strip()[:maxlen]


def meta_args(meta):
    """ffmpeg -metadata options: original title, author (artist + album artist) and source page (comment).
    CFG["metadata"]: "off" = nothing | "basic" = the above | "author" = + @user as a second author | "extra" = + hidden tags
    Files does not show (composer = @user, date, description = original caption) | "all" = author + extra."""
    if not meta or CFG["metadata"] == "off":
        return []
    name, hd, mode = meta.get("author") or "", meta.get("handle") or "", CFG["metadata"]
    new_hd = bool(hd) and hd.lower() != name.lower()
    as_author = new_hd and mode in ("author", "all")
    artist = (("%s, @%s" % (name, hd)) if name else "@" + hd) if as_author else name
    pairs = [("title", meta.get("title")), ("artist", artist), ("album_artist", name), ("comment", meta.get("url"))]
    if mode in ("extra", "all"):
        if new_hd:
            pairs.append(("composer", "@" + hd))
        dt = str(meta.get("date") or "")
        if re.fullmatch(r"\d{8}", dt):
            pairs.append(("date", "%s-%s-%s" % (dt[:4], dt[4:6], dt[6:])))
        desc = meta_text(meta.get("desc"), 1000)
        if desc and desc != meta_text(meta.get("title")):
            pairs.append(("description", desc))
    out = []
    for key, val in pairs:
        val = val if key == "description" else meta_text(val)
        if val:
            out += ["-metadata", q("%s=%s" % (key, val))]
    return out


def fmt_speed(bps):
    if not bps or bps <= 0:
        return ""
    return ("%.1f MB/s" % (bps / 1048576.0)) if bps >= 1048576 else ("%d KB/s" % round(bps / 1024.0))


V_OK = ("avc1", "h264", "hvc1", "hev1", "hevc")
A_OK = ("mp4a", "aac", "mp3", "alac", "ac-3", "ec-3")
ISO3 = dict(en="eng", es="spa", fr="fra", de="deu", it="ita", pt="por", ja="jpn",
            ko="kor", zh="zho", ru="rus", ar="ara", hi="hin", tr="tur", nl="nld",
            pl="pol", id="ind", vi="vie", th="tha", uk="ukr", sv="swe", he="heb",
            cs="ces", el="ell", ro="ron", hu="hun", da="dan", fi="fin", no="nor")


# --- Taptic Engine: vibration only, no sound ------------------------------------------------
# Each process has its own pattern: scan = analysis, ready = list ready, down = download,
# conv = conversion, update = updating pip / yt-dlp (three taps going up), done = finished, error = error, heat = thermal state serious, crit = thermal state critical.
# 1) Core Haptics (ctypes + own AHAP patterns (defined in this script and kept in Haptics/ while enabled), engine in "haptics only" mode:
#    it creates no audio and does not touch the audio session, so it neither pauses music nor makes any sound).
# 2) Fallback: system haptics through AudioServices (1519 peek, 1520 pop, 1521 nope; they are
#    pure vibrations, no sound).
# ("t", time, intensity, sharpness)  = sharp tap (HapticTransient)
# ("c", time, duration, intensity, sharpness, int_curve[, sharp_curve]) = continuous vibration
#     curve = [(relative_t, value), ...]: the intensity curve multiplies, the sharpness curve adds.
AHAP_DEF = dict(
    scan=[("t", 0, .80, .86), ("t", .052, .52, .95)],
    ready=[("t", 0, .58, .60), ("t", .066, .92, .82)],
    down=[("t", 0, .78, .50),
          ("c", .012, .150, .42, .22, [(0, .55), (.055, 1), (.150, 0)])],
    tick=[("t", 0, .70, .90)],
    conv=[("t", 0, .66, .56), ("t", .066, .92, .78)],
    update=[("t", 0, .40, .40), ("t", .060, .62, .62), ("t", .120, .88, .84)],
    done=[("t", 0, .62, .56), ("t", .115, 1.0, .86),
          ("c", .121, .170, .50, .20, [(0, 1), (.065, .55), (.170, 0)], [(0, .25), (.170, -.20)])],
    error=[("t", 0, .86, .78), ("t", .075, .80, .70), ("t", .155, .76, .60), ("t", .260, 1.0, .28),
           ("c", .262, .120, 1.0, .12, [(0, 1), (.120, 0)])],
    heat=[("c", 0, .55, .90, .30, [(0, .10), (.45, 1), (.55, 0)], [(0, 0), (.55, .60)])],
    crit=[("c", 0, .18, .85, .05, [(0, 1), (.18, .8)]),
          ("c", .30, .18, .85, .05, [(0, 1), (.18, .8)])],
    attn=[("c", 0, .40, .62, .35, [(0, 1), (.40, .85)]),
          ("c", .60, .40, .62, .35, [(0, 1), (.40, .85)]),
          ("c", 1.20, .40, .62, .35, [(0, 1), (.40, .85)])],
)
# Fallback (when Core Haptics does not start, e.g. with the script running in the background from a shortcut):
# system haptics through AudioServices. With only three system taps the AHAP patterns cannot be
# imitated, so each stage is told apart by the NUMBER of taps, their strength and a final long vibration.
#   1519 = soft | 1520 = strong | 1521 = dry triple ("nope") | 4095 = long vibration (~0.4 s)
# [(seconds from the start, id)]; spaced 0.12 s apart so the system does not merge them into one.
FALLBACK = dict(
    scan=[(0, 1519), (.12, 1519)],
    ready=[(0, 1519), (.12, 1520)],
    down=[(0, 1520)],
    tick=[(0, 1519)],
    conv=[(0, 1519), (.12, 1519), (.24, 1519)],
    update=[(0, 1519), (.12, 1519), (.24, 1520)],
    done=[(0, 1519), (.12, 1520), (.30, 4095)],
    error=[(0, 1521), (.20, 4095)],
    heat=[(0, 1519), (.12, 1520), (.24, 1520)],
    crit=[(0, 4095), (.60, 4095)],
    attn=[(0, 4095), (.6, 4095), (1.2, 4095)],
)
FB_LONG = .45


def _fb_dur(kind):
    tm, hid = FALLBACK[kind][-1]
    return tm + (FB_LONG if hid == 4095 else .06)


_hc = {}
_sy = {}
_FW = "/System/Library/Frameworks/%s.framework/%s"


def _ahap(kind):
    r = lambda x: round(float(x), 4)
    pat = []
    for ev in AHAP_DEF[kind]:
        if ev[0] == "t":
            _, t0, i, s = ev
            pat.append({"Event": {"Time": r(t0), "EventType": "HapticTransient", "EventParameters": [
                {"ParameterID": "HapticIntensity", "ParameterValue": r(i)},
                {"ParameterID": "HapticSharpness", "ParameterValue": r(s)}]}})
        else:
            t0, d, i, s, ci = ev[1:6]
            cs = ev[6] if len(ev) > 6 else None
            pat.append({"Event": {"Time": r(t0), "EventType": "HapticContinuous", "EventDuration": r(d),
                                  "EventParameters": [
                {"ParameterID": "HapticIntensity", "ParameterValue": r(i)},
                {"ParameterID": "HapticSharpness", "ParameterValue": r(s)}]}})
            for pid, cv in (("HapticIntensityControl", ci), ("HapticSharpnessControl", cs)):
                if cv:
                    pat.append({"ParameterCurve": {"ParameterID": pid, "Time": r(t0),
                                "ParameterCurveControlPoints": [{"Time": r(a), "ParameterValue": r(b)} for a, b in cv]}})
    return {"Version": 1.0,
            "Metadata": {"Project": "Viddya", "Created": "Viddya", "Description": "Viddya " + kind},
            "Pattern": pat}


def _sysinfo():
    """(app state, low power mode) as text, for diagnostics. Never raises.
    state: active | inactive | background | ? (if the process does not expose UIApplication, e.g. inside an extension)."""
    state, low = "?", "?"
    try:
        import ctypes as c
        try:
            c.CDLL(_FW % ("UIKit", "UIKit"))
        except OSError:
            pass
        try:
            oc = c.CDLL("/usr/lib/libobjc.A.dylib")
        except OSError:
            oc = c.CDLL(None)
        oc.objc_getClass.restype = c.c_void_p
        oc.objc_getClass.argtypes = [c.c_char_p]
        oc.sel_registerName.restype = c.c_void_p
        oc.sel_registerName.argtypes = [c.c_char_p]

        def send(res, *args):
            return c.CFUNCTYPE(res, c.c_void_p, c.c_void_p, *args)(("objc_msgSend", oc))

        def sel(n):
            return oc.sel_registerName(n.encode())

        def has(obj, name):
            return bool(obj) and bool(send(c.c_bool, c.c_void_p)(obj, sel("respondsToSelector:"), sel(name)))

        pcls = oc.objc_getClass(b"NSProcessInfo")
        if has(pcls, "processInfo"):
            pi = send(c.c_void_p)(pcls, sel("processInfo"))
            if has(pi, "isLowPowerModeEnabled"):
                low = "yes" if send(c.c_bool)(pi, sel("isLowPowerModeEnabled")) else "no"
        acls = oc.objc_getClass(b"UIApplication")
        if has(acls, "sharedApplication"):
            app = send(c.c_void_p)(acls, sel("sharedApplication"))
            if has(app, "applicationState"):
                v = send(c.c_long)(app, sel("applicationState"))
                state = {0: "active", 1: "inactive", 2: "background"}.get(v, str(v))
    except Exception:
        pass
    return state, low


def _dur(kind):
    end = 0.0
    for ev in AHAP_DEF[kind]:
        end = max(end, ev[1] + (ev[2] if ev[0] == "c" else .01))
    return end


def _cf():
    if "cf" not in _sy:
        import ctypes as c
        cf = c.CDLL(_FW % ("CoreFoundation", "CoreFoundation"))
        cf.CFURLCreateFromFileSystemRepresentation.restype = c.c_void_p
        cf.CFURLCreateFromFileSystemRepresentation.argtypes = [c.c_void_p, c.c_char_p, c.c_long, c.c_ubyte]
        cf.CFRelease.argtypes = [c.c_void_p]
        cf.CFRelease.restype = None
        _sy["cf"] = cf
    return _sy["cf"]


def _at():
    if "at" not in _sy:
        import ctypes as c
        at = c.CDLL(_FW % ("AudioToolbox", "AudioToolbox"))
        at.AudioServicesPlaySystemSound.argtypes = [c.c_uint32]
        at.AudioServicesPlaySystemSound.restype = None
        _sy["at"] = at
    return _sy["at"]


def _engine():
    """Haptics-only CHHapticEngine, created and started once per process (through the
    Objective-C runtime). Raises OSError if the device has no Taptic Engine."""
    if _hc.get("eng"):
        return _hc
    if _hc.get("why"):
        raise OSError(_hc["why"])
    try:
        import ctypes as c
        c.CDLL(_FW % ("CoreHaptics", "CoreHaptics"))
        try:
            oc = c.CDLL("/usr/lib/libobjc.A.dylib")
        except OSError:
            oc = c.CDLL(None)
        oc.objc_getClass.restype = c.c_void_p
        oc.objc_getClass.argtypes = [c.c_char_p]
        oc.sel_registerName.restype = c.c_void_p
        oc.sel_registerName.argtypes = [c.c_char_p]

        def send(res, *args):
            return c.CFUNCTYPE(res, c.c_void_p, c.c_void_p, *args)(("objc_msgSend", oc))

        def sel(n):
            return oc.sel_registerName(n.encode())

        def has(obj, name):  # avoids "unrecognized selector", which would abort all of a-Shell
            return bool(send(c.c_bool, c.c_void_p)(obj, sel("respondsToSelector:"), sel(name)))

        cls = oc.objc_getClass(b"CHHapticEngine")
        if not cls:
            raise OSError("CHHapticEngine does not exist")
        if not has(cls, "capabilitiesForHardware"):
            raise OSError("CHHapticEngine lacks capabilitiesForHardware")
        caps = send(c.c_void_p)(cls, sel("capabilitiesForHardware"))
        if not caps or not has(caps, "supportsHaptics"):
            raise OSError("CHHapticEngine lacks supportsHaptics")
        if not send(c.c_bool)(caps, sel("supportsHaptics")):
            raise OSError("this device has no Taptic Engine")
        err = c.c_void_p(0)
        oc.objc_getAssociatedObject.restype = c.c_void_p
        oc.objc_getAssociatedObject.argtypes = [c.c_void_p, c.c_void_p]
        oc.objc_setAssociatedObject.restype = None
        oc.objc_setAssociatedObject.argtypes = [c.c_void_p, c.c_void_p, c.c_void_p, c.c_ulong]
        pcls = oc.objc_getClass(b"NSProcessInfo")
        anchor = send(c.c_void_p)(pcls, sel("processInfo")) if pcls and has(pcls, "processInfo") else None
        key = sel("viddya.haptic.engine")
        eng, src = None, "new"
        if anchor:
            eng = oc.objc_getAssociatedObject(anchor, key) or None
            if eng:
                alive = has(eng, "startAndReturnError:") and send(c.c_bool, c.POINTER(c.c_void_p))(
                    eng, sel("startAndReturnError:"), c.byref(err))
                if alive:
                    src = "reused"
                else:
                    oc.objc_setAssociatedObject(anchor, key, None, 1)
                    eng = None
        if not eng:
            eng = send(c.c_void_p, c.POINTER(c.c_void_p))(
                send(c.c_void_p)(cls, sel("alloc")), sel("initAndReturnError:"), c.byref(err))
            if not eng:
                raise OSError("could not create CHHapticEngine")
            for name in ("setPlaysHapticsOnly:", "setIsMutedForAudio:", "setAutoShutdownEnabled:"):
                if has(eng, name):
                    send(None, c.c_bool)(eng, sel(name), True)
            send(c.c_bool, c.POINTER(c.c_void_p))(eng, sel("startAndReturnError:"), c.byref(err))
            if anchor:
                oc.objc_setAssociatedObject(anchor, key, eng, 1)
                send(None)(eng, sel("release"))
        _hc.update(c=c, send=send, sel=sel, has=has, eng=eng, done=set(), oc=oc, anchor=anchor, key=key, src=src)
    except Exception as e:
        _hc["why"] = str(e) or type(e).__name__
        raise
    return _hc


def _engine_drop():
    eng = _hc.pop("eng", None)
    if not eng:
        return
    try:
        c, send, sel, has = _hc["c"], _hc["send"], _hc["sel"], _hc["has"]
        if has(eng, "stopWithCompletionHandler:"):
            send(None, c.c_void_p)(eng, sel("stopWithCompletionHandler:"), None)
        if _hc.get("anchor"):
            _hc["oc"].objc_setAssociatedObject(_hc["anchor"], _hc["key"], None, 1)
        else:
            send(None)(eng, sel("release"))
    except Exception:
        pass


def _engine_close():
    _hc.pop("eng", None)


atexit.register(_engine_close)


def hap_files():
    return {os.path.join(HAP_DIR, k + ".ahap"): json.dumps(_ahap(k), indent=1) for k in AHAP_DEF}


def hap_sync():
    if not CFG["haptics"]:
        shutil.rmtree(HAP_DIR, ignore_errors=True)
        return
    try:
        os.makedirs(HAP_DIR, exist_ok=True)
        for path, data in hap_files().items():
            try:
                same = open(path, encoding="utf-8").read() == data
            except OSError:
                same = False
            if not same:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(data)
    except OSError:
        pass


def _nserr(h, err):
    try:
        c, send, sel = h["c"], h["send"], h["sel"]
        if not err.value or not h["has"](err.value, "localizedDescription"):
            return ""
        desc = send(c.c_void_p)(err.value, sel("localizedDescription"))
        txt = send(c.c_char_p)(desc, sel("UTF8String")) if desc else None
        return (txt or b"").decode("utf-8", "replace")[:120]
    except Exception:
        return ""


def _play_file(h, kind):
    path = os.path.join(HAP_DIR, kind + ".ahap")
    if kind not in h["done"]:
        if not os.path.exists(path):
            os.makedirs(HAP_DIR, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(_ahap(kind), indent=1))
        h["done"].add(kind)
    c, send, sel, eng = h["c"], h["send"], h["sel"], h["eng"]
    if not (h["has"](eng, "startAndReturnError:") and h["has"](eng, "playPatternFromURL:error:")):
        _hc["last"] = "file: the engine lacks startAndReturnError:/playPatternFromURL:error:"
        return False
    cf = _cf()
    raw = path.encode("utf-8")
    url = cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), 0)
    try:
        err = c.c_void_p(0)
        ok = send(c.c_bool, c.POINTER(c.c_void_p))(eng, sel("startAndReturnError:"), c.byref(err))
        ok2 = bool(ok and send(c.c_bool, c.c_void_p, c.POINTER(c.c_void_p))(
            eng, sel("playPatternFromURL:error:"), url, c.byref(err)))
        _hc["last"] = "engine=%s start=%s play=%s" % (_hc.get("src", "?"), bool(ok), ok2)
        if not ok2:
            e = _nserr(h, err)
            if e:
                _hc["last"] += " error=" + e
        return ok2
    finally:
        cf.CFRelease(url)


def haptic(kind, force=False):
    """Plays the pattern of `kind` on the Taptic Engine. True if Core Haptics accepted it.
    force=True ("core" mode) ignores the pause after a failure and always tries."""
    if not force and _hc.get("skip", 0) > time.time():  # failed recently (e.g. in the background): straight to the fallback
        return False
    for _ in range(2):  # 2nd attempt with a new engine if the system stopped the previous one
        try:
            h = _engine()
            if _play_file(h, kind):
                return True
            _engine_drop()
        except Exception:
            return False
    _hc["skip"] = time.time() + 15  # Core Haptics is tried again after 15 s (the failure may be temporary)
    return False


def buzz(kind, wait=False, force=False):
    """Vibrates with the pattern of `kind` (never makes sound). wait=True waits for it to finish.
    Returns "taptic", "system" or None. Does nothing if vibration is disabled
    (config.json: haptics), except with force=True. It is optional: if something fails, the script goes on."""
    if not force and not CFG["haptics"]:
        return None
    used, spent = None, 0.0
    mode = MODE_OVERRIDE or CFG["haptic_mode"]
    if mode != "system" and haptic(kind, mode == "core"):
        used = "taptic"
    elif mode != "core":
        try:
            at = _at()
            t0 = time.time()
            for tm, hid in FALLBACK[kind]:
                wait_s = tm - (time.time() - t0)
                if wait_s > 0:
                    time.sleep(wait_s)
                at.AudioServicesPlaySystemSound(hid)
            spent = time.time() - t0
            used = "system"
        except Exception:
            pass
    if wait and used:
        time.sleep(max(0.0, (_dur(kind) + .03 if used == "taptic" else _fb_dur(kind)) - spent))
    return used


def cmd_haptic(which):
    kinds = list(AHAP_DEF) if which == "all" else [which]
    names = {"taptic": "Taptic Engine (Core Haptics)", "system": "system haptics (fallback)"}
    st, low = _sysinfo()
    print("app: %s | low power: %s" % (st, low))
    for k in kinds:
        if k not in AHAP_DEF:
            fail(t("unknown"))
        _hc.pop("skip", None)
        print("%-6s %s  [%s]" % (k, names.get(buzz(k, True, True), "NO vibration"), _hc.get("last", "")))
        time.sleep(.5)
    if _hc.get("why"):
        print("Core Haptics: " + _hc["why"])
    _engine_close()  # the engine stays alive in the app process: the next run reuses it
    if not CFG["haptics"]:
        shutil.rmtree(HAP_DIR, ignore_errors=True)


HAP_OPTIONS = ("auto", "core", "system", "off")
THERMAL_OPTIONS = ("on", "off")
CACHE_OPTIONS = ("on", "off")


def cmd_haptics(which):
    """Vibration: `haptics list|status|on|off|toggle|auto|core|system` (saved in config.json).
    Also: `haptics thermal list|on|off|toggle|status` (thermal warning in the banner title).
    Also: `haptics cache list|on|off|toggle|status` (`list` reuses a recent analysis of the same url).
    list = available options, one per line (used by the shortcut's Haptics menu)."""
    if which == "list":
        print("\n".join(HAP_OPTIONS))
        return
    if which.lower().startswith("cache"):
        w = which.lower().split()
        a = w[1] if len(w) == 2 else ""
        if a == "list":
            print("\n".join(CACHE_OPTIONS))
            return
        if a in ("on", "off"):
            CFG["analysis_cache"] = (a == "on")
        elif a == "toggle":
            CFG["analysis_cache"] = not CFG["analysis_cache"]
        elif a != "status":
            fail(t("unknown"))
        cfg_save()
        print("Analysis cache: %s" % ("ON" if CFG["analysis_cache"] else "OFF"))
        return
    if which.lower().startswith("thermal"):
        w = which.lower().split()
        a = w[1] if len(w) == 2 else ""
        if a == "list":
            print("\n".join(THERMAL_OPTIONS))
            return
        if a in ("on", "off"):
            CFG["heat_warn"] = (a == "on")
        elif a == "toggle":
            CFG["heat_warn"] = not CFG["heat_warn"]
        elif a != "status":
            fail(t("unknown"))
        cfg_save()
        print("Heat warning: %s" % ("ON" if CFG["heat_warn"] else "OFF"))
        return
    if which in ("on", "off", "toggle"):
        CFG["haptics"] = (which == "on") or (which == "toggle" and not CFG["haptics"])
        cfg_save()
        hap_sync()
    elif which in ("auto", "core", "system"):
        CFG["haptic_mode"] = which
        CFG["haptics"] = True
        cfg_save()
        hap_sync()
    elif which != "status":
        fail(t("unknown"))
    print("Haptics: %s | mode: %s" % ("ON" if CFG["haptics"] else "OFF", MODE_OVERRIDE or CFG["haptic_mode"]))


# --- Settings menu (generated here; the shortcut only shows the lines and sends back the choice) ---
def setting_get(key):
    if key == "haptics":
        return CFG["haptic_mode"] if CFG["haptics"] else "off"
    v = CFG[key]
    return ("on" if v else "off") if isinstance(v, bool) else str(v)


def setting_set(key, v):
    if key == "haptics":
        CFG["haptics"] = v != "off"
        if v != "off":
            CFG["haptic_mode"] = v
    else:
        CFG[key] = v


def opt_text(o):
    return ("on" if o else "off") if isinstance(o, bool) else str(o)


def setting_line(key):
    glyph, en, es = SETTINGS[key][:3]
    return "%s %s: %s" % (glyph, es if LANG == "es" else en, setting_get(key))


def setting_options(key):
    cur = setting_get(key)
    return [opt_text(o) + (" \u2713" if opt_text(o) == cur else "") for o in SETTINGS[key][3]]


def pick_setting(sel):
    """Index (1..n) of the chosen setting. The menu shows "Label: value" (no number); the old "NN Label: value" still works."""
    sel = (sel or "").strip()
    fold = lambda s: "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c) and c != "\ufe0e").lower()
    name = fold(sel.split(": ", 1)[0]).strip()
    for i, r in enumerate(SETTINGS.values(), 1):
        glyph = fold(r[0])
        rest = name[len(glyph):].strip() if (glyph and name.startswith(glyph)) else name
        if rest in (fold(r[1]), fold(r[2])):
            return i
    return pick_num(sel)


def pick_option(opt, opts):
    """Index (1..n) of the chosen option: by its text ("auto", "4", with or without the trailing check mark) or, for old
    shortcuts, by the "NN text" number."""
    txt = (opt or "").replace("\u2713", "").strip()
    for i, o in enumerate(opts, 1):
        if txt == str(o):
            return i
    return pick_num(opt)


def cmd_settings(sel="", opt=""):
    global LANG
    if not sel:
        if JSON_OUT:     # whole menu in one call: {"menu": [lines], "options": {line: [options]}}
            lines = [setting_line(k) for k in SETTINGS]
            print(json.dumps(dict(menu=lines, options={setting_line(k): setting_options(k) for k in SETTINGS}), ensure_ascii=False))
        else:
            print("\n".join(setting_line(k) for k in SETTINGS))
        return
    n = pick_setting(sel)
    if not 1 <= n <= len(SETTINGS):
        fail(t("badsel"))
    key = list(SETTINGS)[n - 1]
    if not opt:
        print("\n".join(setting_options(key)))
        return
    opts = SETTINGS[key][3]
    m = pick_option(opt, [opt_text(o) for o in opts])
    if not 1 <= m <= len(opts):
        fail(t("badsel"))
    setting_set(key, opts[m - 1])
    cfg_save()
    if key == "lang" and CFG["lang"] in ("en", "es"):
        LANG = CFG["lang"]
    if key == "haptics":
        hap_sync()
    if key == "dl_cache" and not CFG["dl_cache"]:
        dlc_clean(True)
    print(setting_line(key))


# Rules (read in the a-Shell source, ExecuteLongCommandIntent/ProgressCommand):
#  * `progress` ONLY works from the main thread: new Python threads do not have the intent
#    session context and the call is silently ignored.
#  * iOS watches the units (completedUnitCount). Loose text does NOT count as progress, so
#    the heartbeat raises 1 unit (out of TOTAL) on each tick. That unit is only a keep-alive for the intent: TOTAL is big
#    (100000) so it is worth 0.001 % of the bar and never looks like progress. The bar only moves for real work (bytes
#    downloaded, ffmpeg time); when nothing moves the TEXT says so (no connection / no data) instead of looking busy.
# That is why the heavy work runs in a thread and the main thread only waits and reports (run_bg).
TOTAL = 100000
_u = [0]
# phases (units): analyze 0-5000, download 5000-85000, process 85000-99000
U_EXTRACT = (0, 5000)
U_DOWNLOAD = (5000, 85000)
U_PROCESS = (85000, 99000)


def clean(text):
    """Strips shell metacharacters: the text travels as an argument of `progress`. Line breaks and other control characters
    become spaces: a newline would end the command and run the rest of the text as another one (e.g. a multi-line error)."""
    text = re.sub(r"[\x00-\x1f\x7f\u2028\u2029]+", " ", str(text or ""))
    return re.sub(r"\s+", " ", re.sub(r"[;|&<>$`\"'\\()*?~#!{}\[\]]", "", text)).strip()


def report(target, text="", bump=False):
    u = max(int(target), _u[0] + (1 if bump else 0))
    u = min(u, TOTAL - 1)
    _u[0] = max(u, _u[0])
    text = clean(text)
    try:
        os.system("progress %d/%d %s 2>/dev/null" % (_u[0], TOTAL, text))
    except Exception:
        pass


def finish(text=None):
    text = clean(text or t("done"))
    _u[0] = TOTAL
    try:
        os.system("progress %d/%d %s 2>/dev/null" % (TOTAL, TOTAL, text))
    except Exception:
        pass


def mmss(sec):
    sec = int(sec)
    return "%d:%02d" % (sec // 60, sec % 60)


def wait_add(sec, why):
    _ctx["wait_total"] = (_ctx.get("wait_total") or 0.0) + max(0.0, sec)
    ws = _ctx.setdefault("wait_why", [])
    if why not in ws:
        ws.append(why)


def site_line():
    return ("%s %s" % (G_SITE, _site[0])) if _site[0] else ""


def wait_secs():
    return int(_ctx.get("wait_total") or 0)


def wait_msg(saved=None, total=None):
    tot = wait_secs() if total is None else int(total)
    why = "/".join(t("w_" + k) for k in (_ctx.get("wait_why") or []))
    head = (t("w_wait") % mmss(tot) + ((" (" + why + ")") if why else "")) if tot >= 1 else t("w_none")
    if saved:
        real = os.path.realpath(saved)
        rel = os.path.relpath(real, os.path.dirname(os.path.realpath(BASE)))
        tail = t("w_saved") % (os.path.basename(real), os.path.dirname(rel) or ".")
    else:
        tail = t("w_nosave")
    return "%s %s \u00b7 %s" % (G_PAUSE, head, tail)


_title = ["Viddya"]
_hot = [""]          # thermal warning shown next to the banner title ("" = none); kept up to date by run_bg
_heat = [0]          # last thermal level that was announced with a vibration (0 = none, 2 = serious, 3 = critical)
_site = [""]         # site of the running `get` (banner title and Wi-Fi pause); "" = none or show_site off
_clock = [""]        # timer of the running phase ("◷ 4:34"), shown in the banner title ("" = none); kept up to date by run_bg


TITLE_MAX = 22   # characters that really fit in the banner title (the share/stop buttons cover the rest)


_video = ["", 0.0]      # [original title of the running `get`, when it was set]
# characters clean() would drop, swapped for look-alikes that are harmless for the shell: the title stays as written
_LOOK = str.maketrans("'\"()?!&#*|$<>;{}[]~`\\", "\u2019\u201d\u2768\u2769\uff1f\u01c3\uff06\uff03\u2217\u01c0\uff04\u2039\u203a\uff1b\u2774\u2775\u2772\u2773\u223c\u2018\u29f5")


def set_video(raw):
    _video[0] = clean(str(raw or "").translate(_LOOK)) if CFG["show_title"] in ("download", "both") else ""
    _video[1] = time.time()


def cut_title(room):
    v = _video[0]
    return v if len(v) <= room else v[:room - 1].rstrip() + "\u2026"


def title_text():
    """Banner title = name + timer + thermal warning, all in the top line, within ~30 characters (what fits there).
    If it does not fit, the "Viddya" word goes: the timer and the warning matter most. The download speed is not here:
    it goes in the text line below (extra of run_bg)."""
    if _pw[0] > 0 or _cellwait[0]:
        return "%s %s" % (G_BLOCK, t("pausetitle"))
    if _video[0]:       # original title (cut to one line) + timer; the site and a warning take turns with it
        clock = _clock[0]
        heads = [cut_title(TITLE_MAX - (len(clock) + 1 if clock else 0))] + [x for x in (_site[0], _hot[0]) if x]
        head = heads[int((time.time() - _video[1]) // WARN_ROT) % len(heads)]
        return " ".join(x for x in (head, clock) if x)
    name = clean(_title[0])[:40] or "Viddya"
    if _site[0] and name == "Viddya":
        name = _site[0]
    extras = [x for x in (_clock[0], _hot[0]) if x]
    if not extras:
        return name
    rest = name[len("Viddya"):].lstrip(" ·") if name.startswith("Viddya") else ""
    full = ""
    for head in (name, rest, ""):
        full = " ".join(([head] if head else []) + extras)
        if len(full) <= TITLE_MAX:
            break
    return full


def set_title(name=None, draw=True):
    """Progress banner title. With a name it stores it; without one it repeats the last one (the video title stays
    during the whole process, errors included). The timer and the thermal warning go next to it (top line, where
    there is free room); the text line below keeps only the phase. draw=False only stores the name (the caller
    redraws right after, so the slow `progress` call is not made twice)."""
    if name:
        _title[0] = name
    if not draw:
        return
    try:
        os.system('progress --title "%s" 2>/dev/null' % title_text())
    except Exception:
        pass


_pw = [0]                      # worker threads paused right now (cellular data not allowed)
_pw_lock = threading.Lock()
_cellwait = [False]            # run_bg sees blocked mobile data: same notice as gate(), even if yt-dlp is stuck and never reaches gate()
_abort = [False]               # set by the main thread when nobody attended the pause in time
_gate = {"t": 0.0, "cell": False}
_xfer = {"bytes": 0}           # size of the selected download (0 = unknown), set by `get`
CELL_WARN_MB = 100             # mobile data not blocked: the banner warns about cellular data from this size
STALL_SEC = 10                 # seconds without any new byte before the banner says "No data" (or "no connection")
ATTN_EVERY = 4                 # seconds between the attention vibrations (3 long ones), in every wait: unlock, Wi-Fi, etc.


class AttnAbort(BaseException):
    """Nobody attended the pause in time (BaseException so no `except Exception` of yt-dlp or ours swallows it)."""


_ctx = {"proc": "", "item": "", "tmp": ""}   # what `get` is doing, for the abort report


def on_cell():
    """True while the iPhone uses cellular data (read at most every 2 s; the hooks call this a lot)."""
    now = time.time()
    if now - _gate["t"] >= 2 or now < _gate["t"]:
        _gate.update(t=now, cell=(net_state() == "cell"))
    return _gate["cell"]


def cell_blocked():
    return CFG["block_cell"] and on_cell()


PAUSE_PAGE = 3   # seconds each message of the pause stays in the text line (it rotates: the line only fits TEXT_MAX characters)


def pause_text(el=0):
    pages = ("%s %s" % (G_BLOCK, t("pausetxt")), t("pausehint1"), t("pausehint2")) + (("%s %s" % (G_SITE, _site[0]),) if _site[0] else ())
    return pages[int(el // PAUSE_PAGE) % len(pages)]


def gate():
    """Called by the worker threads before using the network and from the download hook: while cellular data is not allowed it
    WAITS here (the main thread shows the notice, vibrates and counts the time) and continues by itself when Wi-Fi/Ethernet is
    back. If the main thread gives up (nobody attended it) it raises AttnAbort."""
    if _abort[0]:
        raise AttnAbort()
    if not cell_blocked():
        return
    with _pw_lock:
        _pw[0] += 1
    try:
        while cell_blocked():
            if _abort[0]:
                raise AttnAbort()
            time.sleep(1)
    finally:
        with _pw_lock:
            _pw[0] -= 1


_net_phase = [True]   # True while the running phase uses the network (analyzing, downloading, installing); False while converting
TEXT_MAX = 30   # characters that fit in the text line of the banner (what was visible before it was cut with "...")


def pick_text(lab, ex="", tails=("",)):
    """Text line of the banner. `lab` and `ex` can be a string or a list of versions from the most complete (with words, e.g.
    "Downloading 2/10") to the shortest (glyphs only). The first version that fits in TEXT_MAX is used; if none fits, the shortest."""
    labs = list(lab) if isinstance(lab, (list, tuple)) else [lab]
    exs = list(ex) if isinstance(ex, (list, tuple)) else [ex]
    txt = ""
    for k in range(max(len(labs), len(exs))):
        l, e = labs[min(k, len(labs) - 1)], exs[min(k, len(exs) - 1)]
        for tail in tails:       # `tails` (RAM) goes last, also from the longest to the shortest
            txt = " \u00b7 ".join(x for x in (l, e, tail) if x)
            if len(txt) <= TEXT_MAX:
                return txt
    if tails[-1]:    # RAM on and still too long: no dots and no space after the phase glyph
        txt = " ".join(x for x in (l.replace(" ", "", 1), e, tails[-1]) if x)
    return txt


def ram_free():
    """Free RAM of the WHOLE iPhone (not the margin of this app, that is mem_available): (free + inactive) pages from
    host_statistics64. It is an estimate: iOS gives no official figure. None if it cannot be read."""
    try:
        import ctypes as c
        libc = c.CDLL(None)
        libc.mach_host_self.restype, libc.mach_host_self.argtypes = c.c_uint32, []
        libc.host_statistics64.restype = c.c_int
        libc.host_statistics64.argtypes = [c.c_uint32, c.c_int, c.c_void_p, c.POINTER(c.c_uint32)]
        buf = (c.c_uint32 * 64)()
        count = c.c_uint32(38)                      # HOST_VM_INFO64_COUNT
        if libc.host_statistics64(libc.mach_host_self(), 4, buf, c.byref(count)) != 0:     # 4 = HOST_VM_INFO64
            return None
        page = _sysctl("hw.pagesize", "q")
        v = (buf[0] + buf[2]) * page if page else 0   # buf[0] = free_count, buf[2] = inactive_count
        return v or None
    except Exception:
        return None


def ram_tails():
    """Versions of the RAM text for the banner, longest first; ("",) when off or unknown."""
    free = ram_free() if CFG["show_ram"] else None
    if not free:
        return ("",)
    gb, total = free / 1073741824, ram_total()
    long = [G_RAM + " %.1f/%.1f GB" % (gb, total / 1073741824)] if total else []
    return tuple(long + [G_RAM + " %.1f GB" % gb, G_RAM + "%.1fG" % gb])


def run_bg(fn, label, span=(0, 0), frac_fn=None, every=1.5, on_beat=None, extra=None, stall_fn=None):
    """Runs fn() in a thread; the main thread beats (progress) until it finishes.
    frac_fn() -> 0..1 (or None) reads the real progress the worker thread keeps leaving.
    stall_fn() -> True when the phase has stopped receiving data (the banner then says so instead of showing speed)."""
    box = {}

    def work():
        try:
            box["r"] = fn()
        except BaseException as e:
            box["e"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t0 = time.time()
    lo, hi = span
    lab = lambda: label() if callable(label) else label
    _net_phase[0] = tuple(span) != tuple(U_PROCESS)     # converting/processing is local: no "Cell" warning then
    _clock[0] = ""
    thermal_beat()
    report(lo, pick_text(lab(), "", ram_tails()), bump=True)
    was_paused, pause_t0, last_attn = False, 0.0, 0.0
    bad_t0 = 0.0          # when the network phase stopped moving (no connection / no data); 0 = it moves
    while t.is_alive():
        t.join(every)
        if on_beat:
            try:
                on_beat()
            except Exception:
                pass
        if not t.is_alive():  # it finished: no further report is made (each `progress` is a slow call)
            break
        try:
            thermal_beat(redraw=False)   # the title is redrawn below, together with the timer
        except Exception:                # purely cosmetic: it must never abort a download or a conversion
            pass
        fr = None
        try:
            fr = frac_fn() if frac_fn else None
        except Exception:
            fr = None
        target = lo + (hi - lo) * max(0.0, min(1.0, fr or 0.0))
        ex = ""
        try:
            ex = extra() if extra else ""
        except Exception:
            ex = ""
        # The units that go up on every `progress` call are what keeps the intent alive; the rest is only display.
        _cellwait[0] = bool(_net_phase[0] and not _abort[0] and cell_blocked())
        pz = _pw[0] > 0 or _cellwait[0]
        now_ = time.time()
        if was_paused and not pz and not _abort[0]:
            wait_add(now_ - pause_t0, "net")
        if pz:
            if not was_paused:
                pause_t0, last_attn = now_, 0.0
            if now_ - last_attn >= ATTN_EVERY:
                attn_buzz()
                last_attn = now_
            if now_ - pause_t0 >= CFG["max_wait"] * 60 and not _abort[0]:
                _abort[0] = True
                _ctx["waited"] = now_ - pause_t0
                wait_add(now_ - pause_t0, "net")
        was_paused = pz
        bad = False
        if not pz and _net_phase[0]:
            try:
                bad = offline_now() or bool(stall_fn and stall_fn())
            except Exception:
                bad = False
        bad_t0 = (bad_t0 or now_) if bad else 0.0
        if pz:
            txt = pause_text(now_ - pause_t0)
        elif bad:
            txt = stall_text(now_ - bad_t0)
        else:
            txt = pick_text(lab(), ex, ram_tails())
        report(target, txt, bump=True)     # (inside run_bg `t` is the thread: no t() here)
        _clock[0] = "%s %s" % (G_TIME, mmss(time.time() - t0))
        set_title()
    _cellwait[0] = False
    if was_paused and not _abort[0]:
        wait_add(time.time() - pause_t0, "net")
    if _clock[0]:
        _clock[0] = ""
        set_title()
    if "e" in box:
        raise box["e"]
    return box.get("r")


def attn_abort():
    w = _ctx.get("waited") or CFG["max_wait"] * 60
    proc, item = _ctx.get("proc") or "", _ctx.get("item") or ""
    msg = t("abortmsg") % mmss(w)
    tot = max(int(w), wait_secs())
    # Same channel as fail(): the shortcut's "contains VIDDYA_ERROR:" check shows it and stops (no separate JSON branch needed).
    print("VIDDYA_ERROR: " + "\n".join(x for x in ("\n".join([msg, proc, item]), wait_msg(None, tot), site_line()) if x), flush=True)
    if _ctx.get("tmp"):
        shutil.rmtree(_ctx["tmp"], ignore_errors=True)
    _hot[0] = ""
    _clock[0] = ""
    _pw[0] = 0
    set_title()
    finish(G_FAIL + " " + (msg + " " + proc)[:110])
    buzz("error", True)
    sys.exit(0)


def fail(msg):
    # The intent discards the output if the command ends with a code != 0, so the error is
    # printed and the script exits with 0 (the shortcut runs with "Continue After Error").
    print("VIDDYA_ERROR: %s" % str(msg)[:400])
    _hot[0] = ""
    _clock[0] = ""
    set_title()
    finish(G_FAIL + " " + str(msg)[:120])
    buzz("error", True)
    sys.exit(0)


class _Quiet(object):
    """Mute logger: yt-dlp writes warnings/retries to stderr and the intent mixes them into the output."""
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): pass
    def error(self, m): pass


def yopts(**kw):
    o = {"quiet": True, "no_warnings": True, "noplaylist": True, "logger": _Quiet(),
         "socket_timeout": 60, "retries": 10, "fragment_retries": 10}
    o.update(kw)
    return o


def frag_threads():
    n = CFG["frag_threads"]
    try:
        hot = (thermal_state() or 0) >= 2
        if n > 2 and (hot or mem_low()):
            n = 2
    except Exception:
        pass
    return n


def par_threads():
    n = CFG["parallel_dl"]
    try:
        if n > 2 and ((thermal_state() or 0) >= 2 or mem_low()):
            n = 2
    except Exception:
        pass
    return max(1, n)


def _site_dirs():
    import site
    c = []
    try:
        c += site.getsitepackages()
    except Exception:
        pass
    try:
        c.append(site.getusersitepackages())
    except Exception:
        pass
    h = os.path.expanduser("~")
    c += glob.glob(os.path.join(h, "Library", "lib", "python3*", "site-packages"))
    c += glob.glob(os.path.join(h, "Library", "python3*", "site-packages"))
    return [d for d in c if os.path.isdir(d)]


def need(mod, pkg):
    import importlib
    try:
        return importlib.import_module(mod)
    except ImportError:
        pass
    label = G_DOWN + " " + t("inst") + " " + pkg
    os.environ["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    cmd = "pip install -q --disable-pip-version-check %s >/dev/null 2>&1" % pkg

    def try_import():
        importlib.invalidate_caches()
        for d in _site_dirs():
            if d not in sys.path:
                sys.path.append(d)
        importlib.invalidate_caches()
        try:
            return importlib.import_module(mod)
        except ImportError:
            return None
    # pip runs in a worker thread so run_bg keeps reporting progress (iOS may cancel a long command that goes quiet).
    try:
        run_bg(lambda: os.system(cmd), label, (0, 0))
    except Exception:
        pass
    m = try_import()
    if m is None:       # some builds do not run pip outside the main thread: once more here (no heartbeat)
        report(0, label, bump=True)
        os.system(cmd)
        m = try_import()
    if m is None:
        fail("%s %s" % (t("instfail"), pkg))
    return m


def get_ydl():
    return need("yt_dlp", "yt-dlp")


# --- Weekly update of the dependencies (pip + yt-dlp) -----------------------------------------
# ffmpeg is part of a-Shell itself (it is updated with the app, not from here).
# State in Cache/Viddya_deps.json: "ok" = last time the update ended well, "try" = last attempt (ok or not).
DEPS_FILE = os.path.join(CACHE_DIR, "Viddya_deps.json")
DEPS_EVERY = 7 * 86400     # looks for updates once a week
DEPS_RETRY = 6 * 3600      # if the attempt failed (no network...), it waits this long before trying again
DEPS_PKGS = ("pip", "yt-dlp")


def deps_state():
    try:
        with open(DEPS_FILE, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def deps_save(**kw):
    d = deps_state()
    d.update(kw)
    try:
        with open(DEPS_FILE, "w", encoding="utf-8") as fh:
            json.dump(d, fh)
    except OSError:
        pass


def dep_version(pkg):
    try:
        from importlib import metadata
        return metadata.version(pkg)
    except Exception:
        return ""


def _stamp(d, k, now):
    v = d.get(k, 0)
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v <= now else 0   # clock set back: counts as never


def deps_due():
    if not CFG["auto_update"]:
        return False
    d, now = deps_state(), time.time()
    return now - _stamp(d, "ok", now) >= DEPS_EVERY and now - _stamp(d, "try", now) >= DEPS_RETRY


_dep_fail = {}      # pkg -> True if the last deps_update did NOT really finish (offline, pip error...)


def _pip_log_bad(path):
    """pip exits with 0 when there is no network but the package is already installed ("Requirement already satisfied"):
    the retry / connection warnings in its output are what say that nothing was really checked."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            txt = fh.read().lower()
    except OSError:
        return False
    return any(k in txt for k in ("retrying", "failed to establish", "connection", "could not fetch", "name resolution",
                                  "timed out", "no matching distribution"))


def deps_update(banner=True):
    """pip install -U pip yt-dlp. Silent (the output of `list` is read by the shortcut); with banner it says which one it is
    updating, in the banner. True if yt-dlp ended well."""
    import importlib
    os.environ["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    ok = False
    _dep_fail.clear()
    try:
        if net_state() == "none":                    # no network: nothing to try (and nothing to mark as done)
            for pkg in DEPS_PKGS:
                _dep_fail[pkg] = True
            deps_save(**{"try": time.time()})
            return False
    except Exception:
        pass
    for pkg in DEPS_PKGS:
        log = os.path.join(TMP_DIR, "pip_%s.log" % pkg)
        cmd = 'pip install -q -U --disable-pip-version-check --retries 1 --timeout 15 %s >"%s" 2>&1' % (pkg, log)
        try:
            if banner:
                buzz("update")
                rc = run_bg(lambda: os.system(cmd), G_DOWN + " " + t("upd") + " " + pkg, (0, 0))
            else:
                rc = os.system(cmd)
        except Exception:
            rc = 1
        bad = (rc != 0) or _pip_log_bad(log)
        _dep_fail[pkg] = bad
        try:
            os.remove(log)
        except OSError:
            pass
        if pkg == "yt-dlp":                          # yt-dlp decides if it ended well; a pip hiccup alone does not force a retry
            ok = not bad
    importlib.invalidate_caches()
    for d in _site_dirs():
        if d not in sys.path:
            sys.path.append(d)
    importlib.invalidate_caches()
    deps_save(**{"try": time.time()}, **({"ok": time.time()} if ok else {}))
    return ok


def maybe_update_deps():
    try:
        if not deps_due():
            return
        if CFG["block_cell"] and net_state() == "cell":    # mobile data blocked: no weekly update on cellular data
            return
        import importlib.util
        if importlib.util.find_spec("yt_dlp") is None:    # not installed yet: need() installs the latest one
            deps_save(**{"ok": time.time(), "try": time.time()})
            return
        deps_update()
    except Exception:
        pass


def cmd_update():
    before = dict((p, dep_version(p)) for p in DEPS_PKGS)
    deps_update(banner=False)
    failed = False
    for p in DEPS_PKGS:
        a, b = before[p], dep_version(p)
        if _dep_fail.get(p):      # it did not really update (no network...): NOT a check mark
            failed = True
            print("%s: %s %s" % (p, b or "?", G_FAIL))
        else:
            print("%s: %s" % (p, (a + " " + G_TO + " " + b) if (a and b and a != b) else ((b or "?") + " " + G_OK)))
    if failed:
        fail(t("offline") if net_state() == "none" else t("updfail"))


SHORTCUT_VERSION_URL = "https://raw.githubusercontent.com/ElDelDLpy/Viddya/main/shortcut/version.json"


def cmd_shortcut(current=""):
    """Is there a newer shortcut? Prints one JSON line (the shortcut cannot say "no connection" by itself: its URL action just fails)."""
    import urllib.request, urllib.error

    def out(**kw):
        print(json.dumps(kw, ensure_ascii=False), flush=True)
    if net_state() == "none":
        return out(state="fail", msg=t("offline"))
    try:
        with urllib.request.urlopen(SHORTCUT_VERSION_URL, timeout=5) as r:
            d = json.loads(r.read().decode("utf-8"))
        v, notes = str(d["version"]).strip(), str(d.get("notes", "")).strip()
    except urllib.error.HTTPError as e:
        return out(state="fail", msg="%s (HTTP %d)" % (t("updfail"), e.code))
    except (urllib.error.URLError, OSError):
        return out(state="fail", msg=t("offline"))
    except (ValueError, KeyError, TypeError):
        return out(state="fail", msg=t("updfail"))
    if v != (current or "").strip():
        return out(state="update", version=v, notes=notes)
    out(state="ok", version=v)


def has(c, prefixes):
    c = (c or "none").lower()
    return c != "none" and c.startswith(prefixes)


def v_present(f):
    vc = f.get("vcodec")
    if vc == "none":
        return False
    if vc:
        return True
    # unknown codec (None): it is video if it has dimensions (typical of HLS/direct MP4 on many sites)
    if vheight(f) or f.get("width"):
        return f.get("ext") != "mhtml"
    # nothing known at all (yt-dlp shows "unknown", e.g. Facebook sd/hd): a video file with audio included,
    # unless it says it is audio
    txt = ("%s %s" % (f.get("resolution") or "", f.get("format_note") or "")).lower()
    return f.get("acodec") is None and f.get("ext") in ("mp4", "m4v", "mov", "webm", "mkv", "flv", "3gp") and "audio" not in txt


def a_present(f):
    ac = f.get("acodec")
    if ac == "none":
        return False
    if ac:
        return True
    # unknown audio: if the video is not known either, it is audio only or video with audio included
    return f.get("vcodec") is None and f.get("ext") != "mhtml"
def v_ok(f): return has(f.get("vcodec"), V_OK) and f.get("ext") in ("mp4", "m4v", "mov")
def a_ok(f): return has(f.get("acodec"), A_OK) and f.get("ext") in ("m4a", "mp4", "mp3", "m4v", "mov")


def size_of(f, dur):
    s = f.get("filesize") or f.get("filesize_approx")
    if not s and f.get("tbr") and dur:
        s = f["tbr"] * 1000 / 8 * dur
    return s


def mb(s):
    return ("~%d MB" % round(s / 1048576)) if s else "? MB"


def fam(f):
    c = (f.get("vcodec") or "").lower()
    if c.startswith(("avc", "h264")): return "avc", 0
    if c.startswith(("hvc", "hev")): return "hevc", 1
    if c.startswith("vp9") or c.startswith("vp09"): return "vp9", 2
    if c.startswith("av01"): return "av1", 3
    return c[:6] or "?", 4


def vheight(f):
    h = f.get("height")
    if h:
        return int(h)
    m = re.search(r"(\d+)\s*[x\u00d7]\s*(\d+)", str(f.get("resolution") or ""))
    if m:
        return int(m.group(2))
    m = re.search(r"(\d{3,4})p", str(f.get("format_note") or ""))
    return int(m.group(1)) if m else 0


def build_list(info):
    dur = info.get("duration")
    fmts = info.get("formats") or []
    items = []
    rows, seen = [], set()
    fmts = list(reversed(fmts))  # yt-dlp sorts worst -> best: the list goes best -> worst, in yt-dlp's own order
    for f in fmts:
        h = vheight(f)
        if not v_present(f) or f.get("format_id") in seen:
            continue
        seen.add(f.get("format_id"))
        muxed = a_present(f)
        ok = v_ok(f) and (a_ok(f) if muxed else True)
        rows.append((f, h, muxed, ok))
    for f, h, muxed, ok in rows:
        fps = int(f.get("fps") or 30)
        if h and f.get("width"):
            h = min(h, int(f["width"]))  # vertical video: yt-dlp's resolution is the smaller side (720x1280 = 720p)
        proto = str(f.get("protocol") or "")
        tag = " hls" if "m3u8" in proto else (" dash" if "dash" in proto else "")
        tbr = f.get("tbr") or f.get("vbr")
        vc = fam(f)[0]
        items.append(dict(kind="m" if muxed else "v", fid=f["format_id"], ok=ok, height=h, unk=(vc == "?"),
                          size=int(size_of(f, dur) or 0),
                          label="%s%s %s %s%s%s%s %s" % (("%dp" % h) if h else f.get("format_id"), str(fps) if fps > 30 else "", vc,
                                                          f.get("ext", ""), " +audio" if muxed else "", tag,
                                                          (" %dk" % tbr) if tbr else "", mb(size_of(f, dur)))))
    abest = {}
    for f in fmts:
        if not a_present(f) or v_present(f):
            continue
        key = ((f.get("acodec") or "?")[:4], f.get("ext"), int(f.get("abr") or 0))
        if key not in abest or (f.get("abr") or 0) > (abest[key].get("abr") or 0):
            abest[key] = f
    for f in abest.values():  # dict keeps insertion order = yt-dlp order (best first)
        ok = a_ok(f)
        ac = (f.get("acodec") or "?").split(".")[0]
        items.append(dict(kind="a", fid=f["format_id"], ok=ok, unk=(ac == "?"), size=int(size_of(f, dur) or 0),
                          label="%s %s %s %dk%s" % (t("audio"), ac, f.get("ext"), f.get("abr") or 0,
                                                       "" if ok else " " + G_TO + " m4a")))
    # First the check (compatible as is), then the unknown codec ("?", may turn out compatible), then the rest (need
    # conversion). Video before audio. The sort is stable, so inside each group yt-dlp's own order (best first) is kept.
    items.sort(key=lambda it: (it["kind"] == "a", 0 if it["ok"] else (1 if it["unk"] else 2)))
    lines, used = [], set()
    for it in items:
        line = "%s %s" % (G_OK if it["ok"] else (G_UNK if it["unk"] else G_CONV), it["label"])
        if line in used:
            line += " [%s]" % it["fid"]
        used.add(line)
        it["line"] = line
        lines.append(line)
    return items, lines


_LANG_OK = re.compile(r"[A-Za-z0-9]{1,16}(?:[-_.][A-Za-z0-9]{1,16}){0,3}\Z")   # codes like es, es-419, zh-Hans-CN


def audio_by_lang(fmts):
    out = {}
    for f in fmts:
        if not a_present(f) or v_present(f):
            continue
        lang = str(f.get("language") or "").strip()
        if not lang or not _LANG_OK.match(lang):     # the code goes into file names and ffmpeg arguments: only plain codes
            continue
        rank = (0 if a_ok(f) else 1, -(f.get("abr") or f.get("tbr") or 0))
        if lang not in out or rank < out[lang][0]:
            out[lang] = (rank, f)
    return {k: v[1] for k, v in out.items()}


def is_default(f):
    n = (f.get("format_note") or "").lower()
    return "default" in n or "original" in n


def load_info(url, max_age=INFO_MAX_AGE):
    try:
        with open(INFO, encoding="utf-8") as fh:
            d = json.load(fh)
        if d.get("url") == url and 0 <= time.time() - d.get("t", 0) < max_age:
            return d["info"]
    except Exception:
        pass
    return None


def load():
    with open(CACHE, encoding="utf-8") as fh:
        return json.load(fh)


def cache_hit(url):
    """Only with analysis_cache on: the saved analysis of this exact url, or None (-> normal extraction).
    Not used when: it is too old, it is another url, it has no formats, or the video is/was live (formats change)."""
    if not CFG["analysis_cache"]:
        return None
    info = load_info(url, LIST_CACHE_MAX_AGE)
    if not isinstance(info, dict) or not info.get("formats"):
        return None
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        return None
    return info


GET_END = "\u00a7"   # marker (§) the shortcut puts at the end of each `get` argument before encoding it


def decode_arg(s, end=""):
    """Argument sent by the shortcut: "b64:" + Base64 of the text, or the plain text (older shortcuts).
    end = marker the shortcut adds at the end of the text before encoding (so Base64 never gets an empty text); it is removed."""
    s = (s or "").strip()
    if s.startswith("b64:"):
        import base64
        s = base64.b64decode(s[4:]).decode("utf-8")
        if end and s.endswith(end):
            s = s[:-len(end)]
        return s.strip()
    return s


URL_RE = re.compile(r"https?://[^\s<>\"\u201c\u201d\u2018\u2019\u00ab\u00bb]+", re.I)
URL_QUOTES = "\"'\u201c\u201d\u2018\u2019\u00ab\u00bb`"


def clean_url(s):
    """First http(s) URL found in the text, without the quotes, brackets or punctuation that shared text sticks to it.
    If there is none, the text without quotes and cut at the first space or line break."""
    s = (s or "").strip()
    m = URL_RE.search(s)
    if not m:
        s = s.strip(URL_QUOTES + " \t\r\n")
        return s.split()[0] if s.split() else s
    u = m.group(0)
    while u:
        last = u[-1]
        if last in ".,;:!?'`" or (last == ")" and u.count(")") > u.count("(")) \
                or (last == "]" and u.count("]") > u.count("[")) or last == "}":
            u = u[:-1]
        else:
            break
    return u


# --- Download cache (24 h): the raw tracks `get` downloads, kept to be reused ---------------------
DLC_DIR = os.path.join(CACHE_DIR, "Dl")
DLC_MAX_AGE = 86400              # seconds a saved track stays valid (counted from the download)
DLC_MAX_BYTES = 8 * 1024 ** 3    # cap of the whole cache; beyond it the oldest tracks go first
_DLC_DROP = ("formats", "requested_formats", "requested_downloads", "thumbnails", "subtitles", "automatic_captions",
             "requested_subtitles", "heatmap", "chapters", "http_headers", "_format_sort_fields")


def dlc_key(d, url, fid):
    """Same video + same format = same key. The video is told by site + id (so youtu.be and youtube.com links match); without an id, by the url."""
    ident = "%s|%s" % (d.get("site") or "", d["id"]) if d.get("id") else url
    return hashlib.sha1(("%s\0%s" % (ident, fid)).encode("utf-8")).hexdigest()[:20]


def dlc_meta(key):
    """(meta, path) of a valid saved track (fresh, the file is there and has the size it had), or None."""
    try:
        with open(os.path.join(DLC_DIR, key + ".json"), encoding="utf-8") as fh:
            m = json.load(fh)
        p = os.path.join(DLC_DIR, m["file"])
        if 0 <= time.time() - m["t"] < DLC_MAX_AGE and os.path.getsize(p) == m["size"] > 0:
            return m, p
    except Exception:
        pass
    return None


def dlc_fetch(key, tmp, i):
    """Saved track -> tmp/sN.ext (hard link, or a copy if the link is refused). (path, info) or None. Needs no network."""
    if not CFG["dl_cache"]:
        return None
    hit = dlc_meta(key)
    if not hit:
        return None
    m, p = hit
    dst = os.path.join(tmp, "s%d.%s" % (i, m["ext"]))
    try:
        try:
            os.remove(dst)          # a leftover of an earlier run in the same second would make the link fail (and copying a file onto its own link too)
        except OSError:
            pass
        try:
            os.link(p, dst)
        except OSError:
            shutil.copyfile(p, dst)
        return dst, (m.get("info") or {})
    except OSError:
        try:
            os.remove(dst)
        except OSError:
            pass
        return None


def dlc_put(key, path, info, fid, kind, clean=None):
    """Keeps a downloaded track (hard link: no extra space while the original is in tmp, and it survives tmp being deleted). Never raises."""
    try:
        if not CFG["dl_cache"] or not path or not os.path.exists(path):
            return
        if isinstance(info, dict) and (info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming", "post_live")):
            return
        os.makedirs(DLC_DIR, exist_ok=True)
        ext = os.path.splitext(path)[1].lstrip(".") or "bin"
        name = "%s.%s" % (key, ext)
        dst = os.path.join(DLC_DIR, name)
        if os.path.exists(dst):
            os.remove(dst)
        try:
            os.link(path, dst)
        except OSError:
            shutil.copyfile(path, dst)
        try:
            info = clean(info) if clean else info
        except Exception:
            pass
        slim = {k: v for k, v in (info or {}).items() if k not in _DLC_DROP} if isinstance(info, dict) else {}
        meta = dict(t=time.time(), file=name, ext=ext, size=os.path.getsize(dst), fid=fid, kind=kind, info=slim)
        tj = os.path.join(DLC_DIR, key + ".json.tmp")
        with open(tj, "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False, default=str)
        os.replace(tj, os.path.join(DLC_DIR, key + ".json"))
    except Exception:
        pass


def dlc_clean(everything=False):
    """Deletes expired entries, entries without their file, stray files and, beyond DLC_MAX_BYTES, the oldest ones. Never raises."""
    try:
        names = os.listdir(DLC_DIR)
    except OSError:
        return
    now, live, used = time.time(), [], set()

    def rm(*paths):
        for q_ in paths:
            try:
                os.remove(q_)
            except OSError:
                pass
    for nm in names:
        p = os.path.join(DLC_DIR, nm)
        if nm.endswith(".json"):
            try:
                with open(p, encoding="utf-8") as fh:
                    m = json.load(fh)
                f = os.path.join(DLC_DIR, m["file"])
                ok = (not everything) and 0 <= now - m["t"] < DLC_MAX_AGE and os.path.getsize(f) == m["size"] > 0
            except Exception:
                ok = False
                m, f = {}, ""
            if ok:
                live.append((m["t"], p, f, m["size"]))
                used.add(os.path.basename(f))
            else:
                rm(p, f)
    live.sort()
    total = sum(x[3] for x in live)
    while live and total > DLC_MAX_BYTES:
        tt, pj, f, sz = live.pop(0)
        rm(pj, f)
        used.discard(os.path.basename(f))
        total -= sz
    for nm in names:       # stray files (a crash between the file and its json): only if they are old, a get may be writing one right now
        p = os.path.join(DLC_DIR, nm)
        if nm.endswith(".json") or nm in used:
            continue
        try:
            if everything or now - os.path.getmtime(p) > 3600:
                rm(p)
        except OSError:
            pass


JSON_OUT = False  # --json (shortcut 0.0.23+): `list` prints one JSON line; without it, the old text format


def cmd_list(url):
    url = clean_url(decode_arg(url))
    set_title()
    report(0, G_SCAN + " " + t("scan"))
    buzz("scan")
    info = cache_hit(url)
    if info is None:
        check_online()               # no cached analysis: the site must be queried, so no network = fail now
    maybe_update_deps()
    yt = None
    if info is None:
        yt = get_ydl()

        def extract():
            with yt.YoutubeDL(yopts(skip_download=True)) as y:
                return y.extract_info(url, download=False)
        info = run_bg(extract, G_SCAN + " " + t("scan"), U_EXTRACT)
    items, lines = build_list(info)
    if not lines:
        fail(t("nofmt"))
    langs = audio_by_lang(info.get("formats") or [])
    ldata = {}
    for code, f in langs.items():
        ldata[code] = dict(fid=f["format_id"], ok=a_ok(f), ext=f.get("ext"), abr=f.get("abr") or 0,
                           default=is_default(f))
    if yt is not None:  # fresh extraction only: a cache hit keeps the original time (links must not live longer)
        try:
            with open(INFO, "w", encoding="utf-8") as fh:
                json.dump(dict(url=url, t=time.time(), info=yt.YoutubeDL.sanitize_info(info)), fh)
        except Exception:
            try:
                os.remove(INFO)
            except OSError:
                pass
    json.dump(dict(url=url, title=info.get("title") or "video", id=info.get("id", ""), duration=info.get("duration") or 0,
                   author=pick_author(info), handle=pick_handle(info), page=info.get("webpage_url") or url, site=site_host(info, url),
                   date=info.get("upload_date") or "", desc=meta_text(info.get("description"), 1000),
                   items=items, langs=ldata), open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    out = list(lines)
    out.append("---")  # separator: formats above, audio languages below (empty if there are not several)
    if len(ldata) >= 2:
        for code, l in sorted(ldata.items(), key=lambda kv: (not kv[1]["default"], kv[0])):
            out.append("%s %s %s %dk%s" % (code, G_OK if l["ok"] else G_CONV, l["ext"], l["abr"],
                                           " " + G_STAR if l["default"] else ""))
    fb = free_bytes() if CFG["show_free"] else None
    nl = net_line()
    head = list_head(info, url) + (("\n" + nl) if nl else "") + (("\n" + G_FREE + " " + t("freegb") % ("%.1f" % (fb / 1e9))) if fb else "")  # free space (GB, like iOS) as the last line of the menu title
    out.append("===" + head.lstrip("\n"))  # last line: author + original title for the shortcut's menus ("=" never appears in a safe text)
    if JSON_OUT:
        cut = out.index("---")
        audio = out[cut + 1:-1]
        extras = {a: [b for b in audio if b != a] for a in audio}  # extras menu: every language except the chosen main one
        print(json.dumps(dict(title=head.lstrip("\n"), formats=out[:cut], audio=audio, extras=extras), ensure_ascii=False))
    else:
        print("\n".join(out))
    buzz("ready", True)


def pick_num(sel):
    m = re.match(r"\s*(\d+)", sel or "")
    if not m:
        fail(t("badsel"))
    return int(m.group(1))


def pick(sel, items):
    """index of the chosen item: the shortcut sends back the exact line it was shown."""
    sel = (sel or "").strip()
    for i, it in enumerate(items):
        if it["line"] == sel:
            return i
    fail(t("badsel"))


def first_token(s):
    s = (s or "").strip()
    return s.split()[0] if s else ""


def cmd_langs(sel, exclude=""):
    d = load()
    it = d["items"][pick(sel, d["items"])]
    if it["kind"] == "m" or len(d["langs"]) < 2:
        return
    if exclude and it["kind"] == "a":
        return
    skip = first_token(exclude)
    order = sorted(d["langs"].items(), key=lambda kv: (not kv[1]["default"], kv[0]))
    for code, l in order:
        if code == skip:
            continue
        print("%s %s %s %dk%s" % (code, G_OK if l["ok"] else G_CONV, l["ext"], l["abr"],
                                  " " + G_STAR if l["default"] else ""))


def _objc():
    if "oc" not in _sy:
        import ctypes as c
        try:
            oc = c.CDLL("/usr/lib/libobjc.A.dylib")
        except OSError:
            oc = c.CDLL(None)
        oc.objc_getClass.restype = c.c_void_p
        oc.objc_getClass.argtypes = [c.c_char_p]
        oc.sel_registerName.restype = c.c_void_p
        oc.sel_registerName.argtypes = [c.c_char_p]

        def send(res, *args):
            return c.CFUNCTYPE(res, c.c_void_p, c.c_void_p, *args)(("objc_msgSend", oc))

        def sel(n):
            return oc.sel_registerName(n.encode())

        def has(obj, name):  # avoids "unrecognized selector", which would abort all of a-Shell
            return bool(obj) and bool(send(c.c_bool, c.c_void_p)(obj, sel("respondsToSelector:"), sel(name)))
        _sy["oc"] = (c, oc, send, sel, has)
    return _sy["oc"]


def free_important(path=None):
    """Free space as iOS Settings shows it (NSURLVolumeAvailableCapacityForImportantUsageKey: includes what iOS can
    purge). None if it cannot be read. Never raises."""
    try:
        c, oc, send, sel, has = _objc()
        c.CDLL(_FW % ("Foundation", "Foundation"))
        g = oc.objc_getClass
        ns, url_c, arr_c = g(b"NSString"), g(b"NSURL"), g(b"NSArray")
        if not (ns and url_c and arr_c and has(ns, "stringWithUTF8String:") and has(url_c, "fileURLWithPath:")
                and has(arr_c, "arrayWithObject:")):
            return None
        mk = lambda txt: send(c.c_void_p, c.c_char_p)(ns, sel("stringWithUTF8String:"), txt.encode("utf-8"))
        url = send(c.c_void_p, c.c_void_p)(url_c, sel("fileURLWithPath:"), mk(os.path.abspath(path or BASE)))
        if not url or not has(url, "resourceValuesForKeys:error:"):
            return None
        key = mk("NSURLVolumeAvailableCapacityForImportantUsageKey")  # the constant's value is its own name
        arr = send(c.c_void_p, c.c_void_p)(arr_c, sel("arrayWithObject:"), key)
        err = c.c_void_p(0)
        d = send(c.c_void_p, c.c_void_p, c.POINTER(c.c_void_p))(url, sel("resourceValuesForKeys:error:"), arr, c.byref(err))
        if not d or not has(d, "objectForKey:"):
            return None
        num = send(c.c_void_p, c.c_void_p)(d, sel("objectForKey:"), key)
        if not num or not has(num, "longLongValue"):
            return None
        v = int(send(c.c_longlong)(num, sel("longLongValue")))
        return v if v > 0 else None
    except Exception:
        return None


def free_bytes(path=None):
    v = free_important(path)
    if v:
        return v
    try:
        sv = os.statvfs(path or BASE)
        return sv.f_bavail * sv.f_frsize
    except (OSError, AttributeError):
        return None


LOW_MEM = 700 * 1048576   # fallback (RAM unknown): below this much available memory, the heavy software HEVC encoder (x265) is tried last
LOW_MEM_PCT = 0.12        # of the device RAM (about 700 MB on a 6 GB iPhone), never below LOW_MEM_MIN
LOW_MEM_MIN = 400 * 1048576


def _sysctl(name, kind):
    try:
        import ctypes as c
        libc = c.CDLL(None)
        n = c.c_size_t(0)
        if libc.sysctlbyname(name.encode(), None, c.byref(n), None, 0) != 0 or not n.value:
            return None
        buf = c.create_string_buffer(n.value)
        if libc.sysctlbyname(name.encode(), buf, c.byref(n), None, 0) != 0:
            return None
        if kind == "s":
            return buf.value.decode("ascii", "ignore") or None
        return int.from_bytes(buf.raw[:n.value], "little") or None
    except Exception:
        return None


def device_model():
    if "model" not in _sy:
        _sy["model"] = _sysctl("hw.machine", "s")
    return _sy["model"]


def ram_total():
    if "ram" not in _sy:
        _sy["ram"] = _sysctl("hw.memsize", "q")
    return _sy["ram"]


def low_mem_limit():
    r = ram_total()
    return max(LOW_MEM_MIN, int(r * LOW_MEM_PCT)) if r else LOW_MEM


def hw_decode():
    """Hardware decoders of this device (VTIsHardwareDecodeSupported): {"h264": bool, "hevc": bool, "av1": bool, "vp9": bool}.
    A codec that cannot be asked is left out. INFORMATION only: the list marks and the file check do not depend on it. Never raises."""
    out = {}
    try:
        import ctypes as c
        vt = c.CDLL(_FW % ("VideoToolbox", "VideoToolbox"))
        f = vt.VTIsHardwareDecodeSupported
        f.restype, f.argtypes = c.c_bool, [c.c_uint32]
        for k, cc in (("h264", b"avc1"), ("hevc", b"hvc1"), ("av1", b"av01"), ("vp9", b"vp09")):
            out[k] = bool(f(int.from_bytes(cc, "big")))
    except Exception:
        pass
    return out


def mem_available():
    try:
        import ctypes as c
        f = c.CDLL(None).os_proc_available_memory
        f.restype, f.argtypes = c.c_size_t, []
        v = int(f())
        return v if v > 0 else None
    except Exception:
        return None


def mem_low():
    m = mem_available()
    return m is not None and m < low_mem_limit()


def cmd_info():
    fi, ss, m = free_important(), None, mem_available()
    try:
        sv = os.statvfs(BASE)
        ss = sv.f_bavail * sv.f_frsize
    except (OSError, AttributeError):
        pass
    g = lambda v: ("%.2f GB" % (v / 1e9)) if v else "?"
    print("free (iOS): %s | free (statvfs): %s" % (g(fi), g(ss)))
    print("memory available: %s%s" % (("%d MB" % (m // 1048576)) if m else "?", " (low)" if mem_low() else ""))
    print("free RAM (device, estimate): %s" % g(ram_free()))
    rt = ram_total()
    print("device: %s | RAM: %s | low memory below: %d MB" % (device_model() or "?", ("%.1f GB" % (rt / 1073741824)) if rt else "?", low_mem_limit() // 1048576))
    hd = hw_decode()
    print("hardware decode: %s" % (" ".join("%s %s" % (k, G_OK if v else G_FAIL) for k, v in hd.items()) if hd else "?"))
    d = device_state(True)
    b = d["bat"]
    bat = ("%d%% (%s)" % (round(b[0] * 100), {1: "unplugged", 2: "charging", 3: "full"}.get(b[1], "?"))) if b else "?"
    print("network: %s | battery: %s | low power: %s" % (net_kind() or "?", bat, {True: "on", False: "off"}.get(d["low"], "?")))


def thermal_state():
    """NSProcessInfo.thermalState: 0 nominal | 1 fair | 2 serious | 3 critical. None if it cannot be read.
    Never raises."""
    try:
        c, oc, send, sel, has = _objc()
        pcls = oc.objc_getClass(b"NSProcessInfo")
        if not (pcls and has(pcls, "processInfo")):
            return None
        pi = send(c.c_void_p)(pcls, sel("processInfo"))
        if not (pi and has(pi, "thermalState")):
            return None
        v = int(send(c.c_long)(pi, sel("thermalState")))
        return v if 0 <= v <= 3 else None
    except Exception:
        return None


THERMAL_NAMES = ("nominal", "fair", "serious", "critical")


def thermal_level():
    if not CFG["heat_warn"]:
        return 0
    s = thermal_state()
    return s if (s is not None and s >= 2) else 0


def thermal_beat(redraw=True):
    """Called by run_bg on every beat (so in every phase): shows/hides the warning next to the banner title. It only
    informs, it never waits or stops. It also vibrates once when the level rises (serious: heat, critical: crit).
    With redraw it rewrites the title only when the warning changes (each `progress`
    call is slow); run_bg passes redraw=False in its loop because it redraws the title itself on every beat.
    Never raises."""
    try:
        lvl = thermal_level()
        if lvl > _heat[0]:
            buzz("heat" if lvl == 2 else "crit")
        _heat[0] = lvl
        w = warn_text(lvl)
        if w != _hot[0]:
            _hot[0] = w
            if redraw:
                set_title()
    except Exception:
        pass


# --- Network, battery and Low Power Mode (all plain ctypes, no blocks, no UIApplication: they work inside the extension) ---
BAT_WARN = 0.20        # warn at 20% or less, and only if unplugged
WARN_MAX = 15          # characters of the combined warning in the banner title (it shares the line with the timer: 6 + 1 + 15 = TITLE_MAX)
_dev = {"t": 0.0, "net": None, "bat": None, "low": None}


def net_state():
    try:
        import ctypes as c
        sc = c.CDLL(_FW % ("SystemConfiguration", "SystemConfiguration"))
        sc.SCNetworkReachabilityCreateWithAddress.restype = c.c_void_p
        sc.SCNetworkReachabilityCreateWithAddress.argtypes = [c.c_void_p, c.c_char_p]
        sc.SCNetworkReachabilityGetFlags.restype = c.c_bool
        sc.SCNetworkReachabilityGetFlags.argtypes = [c.c_void_p, c.POINTER(c.c_uint32)]
        addr = bytes([16, 2]) + bytes(14)                 # struct sockaddr_in 0.0.0.0: "is there any route at all"
        ref = sc.SCNetworkReachabilityCreateWithAddress(None, addr)
        fl = c.c_uint32(0)
        ok = bool(ref) and sc.SCNetworkReachabilityGetFlags(ref, c.byref(fl))
        if ref:
            _cf().CFRelease(ref)
        if not ok:
            return None
        if not fl.value & 2:                              # kSCNetworkReachabilityFlagsReachable
            return "none"
        return "cell" if fl.value & (1 << 18) else "ok"   # ...IsWWAN
    except Exception:
        return None


def net_ifaces():
    try:
        import ctypes as c

        class IA(c.Structure):
            pass
        IA._fields_ = [("next", c.POINTER(IA)), ("name", c.c_char_p), ("flags", c.c_uint), ("addr", c.c_void_p),
                       ("mask", c.c_void_p), ("dst", c.c_void_p), ("data", c.c_void_p)]
        libc = c.CDLL(None)
        libc.getifaddrs.argtypes = [c.POINTER(c.POINTER(IA))]
        libc.freeifaddrs.argtypes = [c.POINTER(IA)]
        head = c.POINTER(IA)()
        if libc.getifaddrs(c.byref(head)) != 0:
            return set()
        out, p = set(), head
        while p:
            e = p.contents
            if e.addr and (e.flags & 1) and (e.flags & 0x40):        # IFF_UP and IFF_RUNNING
                b = c.string_at(e.addr, 8)
                if b[1] == 2 and b[4] != 127 and b[4:6] != b"\xa9\xfe":   # AF_INET, not loopback, not link-local
                    out.add(e.name.decode())
            p = e.next
        libc.freeifaddrs(head)
        return out
    except Exception:
        return set()


def net_kind():
    """'wifi' | 'eth' | 'cell' | 'none' | 'ok' (there is network but the type could not be told) | None (unknown).
    en0 = Wi-Fi, enN with N >= 2 = wired adapter, cellular comes from SCNetworkReachability (IsWWAN). Never raises."""
    s = net_state()
    if s in (None, "none", "cell"):
        return s
    en = [n for n in net_ifaces() if re.match(r"en\d+\Z", n)]
    if any(int(n[2:]) >= 2 for n in en):
        return "eth"
    return "wifi" if "en0" in en else "ok"


G_NET = {"wifi": G_WIFI, "eth": G_ETH, "cell": G_CELL, "ok": G_WIFI, "none": G_FAIL}


def net_line():
    """Line for the title of the list menu, ONLY when it is useful: no connection, cellular data with mobile data blocked (it will
    wait for Wi-Fi). On Wi-Fi / Ethernet or with mobile data allowed it is not shown. \"\" if nothing."""
    k = net_kind()
    if k == "none":
        return "%s %s" % (G_NET[k], t("offline"))
    if k != "cell":
        return ""
    if CFG["block_cell"]:
        return "%s %s \u00b7 %s %s" % (G_NET[k], t("cell"), G_BLOCK, t("nodl"))
    return ""


def battery_info():
    try:
        c, oc, send, sel, has = _objc()
        c.CDLL(_FW % ("UIKit", "UIKit"))
        cls = oc.objc_getClass(b"UIDevice")
        if not (cls and has(cls, "currentDevice")):
            return None
        dev = send(c.c_void_p)(cls, sel("currentDevice"))
        if not (dev and has(dev, "setBatteryMonitoringEnabled:") and has(dev, "batteryLevel") and has(dev, "batteryState")):
            return None
        send(None, c.c_bool)(dev, sel("setBatteryMonitoringEnabled:"), True)
        lvl = float(send(c.c_float)(dev, sel("batteryLevel")))
        st = int(send(c.c_long)(dev, sel("batteryState")))
        return (lvl, st) if lvl >= 0 else None
    except Exception:
        return None


def low_power():
    try:
        c, oc, send, sel, has = _objc()
        cls = oc.objc_getClass(b"NSProcessInfo")
        if cls and has(cls, "processInfo"):
            pi = send(c.c_void_p)(cls, sel("processInfo"))
            if pi and has(pi, "isLowPowerModeEnabled"):
                return bool(send(c.c_bool)(pi, sel("isLowPowerModeEnabled")))
    except Exception:
        pass
    return None


def device_state(force=False):
    now = time.time()
    if force or now - _dev["t"] >= 10 or now < _dev["t"]:
        _dev.update(t=now, net=net_state(), bat=battery_info(), low=low_power())
    return _dev


WARN_ROT = 4           # seconds each warning stays in the banner title when several apply at the same time (they rotate)


def warn_items(lvl=None):
    lvl = thermal_level() if lvl is None else lvl
    items = []
    if lvl:
        items.append("%s %s" % (t("hot"), THERMAL_NAMES[lvl]))
    if CFG["battery_warn"] or CFG["cell_warn"]:
        d = device_state()
        if CFG["battery_warn"]:
            b = d["bat"]
            if b and b[0] <= BAT_WARN and b[1] in (1, 2):
                items.append("%s %d%% %s" % (t("bat"), round(b[0] * 100), G_DIS if b[1] == 1 else G_CHG))
            if d["low"]:
                items.append(t("eco"))
        if CFG["cell_warn"] and d["net"] == "cell" and _net_phase[0]:
            if not CFG["block_cell"] and _xfer["bytes"] >= CELL_WARN_MB * 1048576:
                items.append("%s %s" % (G_NET["cell"], t("cell")))
    return items


def warn_text(lvl=None):
    """Banner title warning: \"\u26a0\ufe0e Hot serious\" ... If several apply they take turns (one at a time, every WARN_ROT seconds) so
    each one fits next to the timer. \"\" if nothing applies."""
    items = warn_items(lvl)
    if not items:
        return ""
    item = items[int(time.time() // WARN_ROT) % len(items)]
    heat = item.startswith(t("hot") + " ")
    return "%s %s" % (G_HEAT if heat else G_WARN, item)


_off = {"t": 0.0, "v": False}


def offline_now():
    """True while the iPhone has no route at all (read at most every 2 s; the beat of run_bg calls this). Never raises."""
    now = time.time()
    if now - _off["t"] >= 2 or now < _off["t"]:
        try:
            _off.update(t=now, v=(net_state() == "none"))
        except Exception:
            _off.update(t=now, v=False)
    return _off["v"]


def stall_text(el=0):
    """Text line of the banner while a network phase is NOT really moving: no connection (airplane mode, no Wi-Fi) or no new
    data for a while. It replaces the speed / fragments / hilos, which would look busy, and counts how long it has been so."""
    if offline_now():
        return "%s %s \u00b7 %s" % (G_NET["none"], t("offline"), mmss(el))
    return "%s %s %s" % (G_TIME, t("nodata"), mmss(el))


def check_online():
    """Fails at once (instead of waiting for timeouts) when there is no network. Cellular data with Wi-Fi only on is NOT an
    error: gate() pauses the work until Wi-Fi is back. Does nothing if the state cannot be read."""
    if net_state() == "none":
        fail(t("offline"))


ENC_SHORT = {"hevc_videotoolbox": "hevc-vt", "h264_videotoolbox": "h264-vt", "libx265": "x265", "libx264": "x264",
             "libkvazaar": "kvazaar"}


def enc_name(args):
    try:
        a = list(args)
        n = a[a.index("-c:v") + 1]
    except (ValueError, IndexError, TypeError):
        return ""
    return "" if n == "copy" else ENC_SHORT.get(n, n)


_ff_err = [""]
_ff_in = [""]       # video codec of the SOURCE file being converted ("vp9", "h264"...), set by assemble; "" = unknown or no video


def last_line(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = [ln.strip() for ln in fh if ln.strip()]
        return lines[-1][:160] if lines else ""
    except OSError:
        return ""


def run_ffmpeg(args, out, tmpdir, dur=0, label=None, vib=True):
    if vib:
        buzz("conv")
    prog = os.path.join(tmpdir, "ff_prog.txt")
    err = os.path.join(tmpdir, "ff_err.txt")
    # stdout+stderr of the command are merged into what the shortcut receives, so ffmpeg's messages go to a log file
    cmd = "ffmpeg -y -hide_banner -loglevel error -nostats -progress %s %s > %s 2>&1" % (q(prog), " ".join(args), q(err))

    def frac():
        m = re.findall(r"out_time_us=(\d+)", open(prog).read())
        return min(float(m[-1]) / 1e6 / dur, 1.0) if (m and dur) else None

    def attempt():
        try:
            os.remove(err)
        except OSError:
            pass
        return os.system(cmd)
    label = label or (G_CONV + " " + t("conv"))
    enc = enc_name(args)

    def speed():
        """Real speed of ffmpeg (times the duration of the video per second), from its -progress file. "" until it reports one."""
        try:
            m = re.findall(r"speed=\s*([\d.]+)x", open(prog).read())
            v = float(m[-1]) if m else 0.0
        except (OSError, ValueError):
            return ""
        return ("%dx" % round(v) if v >= 10 else "%.1fx" % v) if v > 0 else ""

    def ff_extra():
        if not CFG["show_ffmpeg"]:
            return enc
        sp, src = speed(), (_ff_in[0] if enc else "")
        full, mid = " ".join(x for x in (enc, sp, src) if x), " ".join(x for x in (enc, sp) if x)
        return [full, full, mid, mid, enc]
    # banner text versions (pick_text takes the first that fits in TEXT_MAX): with words / glyph only, with codec / without it
    glyph = label.split(" ", 1)[0]
    run_bg(attempt, [label, glyph, label, glyph, glyph] if CFG["show_ffmpeg"] else label, U_PROCESS, frac, extra=ff_extra)
    _ff_err[0] = last_line(err)
    if (not os.path.exists(out) or os.path.getsize(out) == 0) and not _ff_err[0]:
        # No file AND ffmpeg wrote no error: it most likely never ran in the worker thread (some builds only work in the
        # main thread; no heartbeat there). If ffmpeg did run and failed, it left its error in the log: no second try.
        report(U_PROCESS[0], label, bump=True)
        attempt()
        _ff_err[0] = last_line(err)


def q(p): return '"%s"' % p


# --- Review of the REAL downloaded file ----------------------------------------------------
# Each file is described as dict(fmt, box, v, a, bad, src):
#   (also: bits = color depth, trc = HDR transfer "smpte2084"/"arib-std-b67" or "", kbps = video bitrate)
#   fmt = container ("mp4", "mp3", "mpegts", "matroska,webm"...), box = True if it is really mp4/m4a/mov,
#   v / a = video / audio codec ("" if none, "?" if unknown), bad = video with a pixel format that
#   iOS does not play (10-bit H.264, 4:2:2, 4:4:4...), retag = HEVC with the hev1 tag (iOS requires hvc1),
#   src = "file" (read from the file) or "meta" (yt-dlp).
V_NAMES = (("avc", "h264"), ("h264", "h264"), ("hvc", "hevc"), ("hev", "hevc"), ("dvh", "hevc"),
           ("vp09", "vp9"), ("vp9", "vp9"), ("av01", "av1"), ("mp4v", "mpeg4"))
A_NAMES = (("mp4a", "aac"), ("aac", "aac"), ("mp3", "mp3"), ("alac", "alac"), ("ac-3", "ac3"), ("ac3", "ac3"),
           ("ec-3", "eac3"), ("eac3", "eac3"), ("opus", "opus"), ("vorbis", "vorbis"), ("flac", "flac"))
V_GOOD = ("h264", "hevc")
A_GOOD = ("aac", "mp3", "alac", "ac3", "eac3")


def norm(codec, table):
    c = (codec or "").lower()
    for pre, name in table:
        if c.startswith(pre):
            return name
    return c.split(".")[0] or "?"


def v_good(x):
    if not CFG["keep_hdr"] and (x.get("bits", 8) > 8 or x.get("trc")):
        return False
    return x["v"] in V_GOOD and not x["bad"]


def a_good(x, need=False):
    return (x["a"] in A_GOOD) if (x["a"] or need) else True


def _boxes(f, a, b):
    while a + 8 <= b:
        f.seek(a)
        h = f.read(8)
        if len(h) < 8:
            return
        n, typ, hd = int.from_bytes(h[:4], "big"), h[4:], 8
        if n == 1:
            n, hd = int.from_bytes(f.read(8), "big"), 16
        elif n == 0:
            n = b - a
        if n < hd:
            return
        yield typ, a + hd, min(a + n, b)
        a += n


def _find(f, a, b, path):
    for typ, s, e in _boxes(f, a, b):
        if typ == path[0]:
            return (s, e) if len(path) == 1 else _find(f, s, e, path[1:])
    return None


def is_bmff(path):
    try:
        with open(path, "rb") as f:
            return f.read(8)[4:] in (b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide")
    except OSError:
        return False


def _esds_oti(b):
    try:
        i = 4
        if b[i] != 3:
            return None
        i += 1
        while b[i] & 128:
            i += 1
        i += 1
        fl = b[i + 2]
        i += 3
        if fl & 128: i += 2
        if fl & 64: i += 1 + b[i]
        if fl & 32: i += 2
        if b[i] != 4:
            return None
        i += 1
        while b[i] & 128:
            i += 1
        return b[i + 1]
    except IndexError:
        return None


def run_capture(args, tmp):
    """Output (stdout+stderr) of a command; subprocess and, if it cannot be launched (a-Shell internal commands),
    os.system redirected to a file. None if it fails."""
    try:
        r = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        return ((r.stdout or b"") + b"\n" + (r.stderr or b"")).decode("utf-8", "ignore")
    except OSError:
        pass
    except Exception:
        return None
    log = os.path.join(tmp, "capture.txt")
    try:
        os.system(" ".join(q(a) for a in args) + ' > "%s" 2>&1' % log)
        with open(log, encoding="utf-8", errors="ignore") as fh:
            return fh.read()
    except Exception:
        return None
    finally:
        try:
            os.remove(log)
        except OSError:
            pass


def pix_bits(pix):
    m = re.search(r"(\d+)(?:le|be)$", pix or "")
    return int(m.group(1)) if m else 8


COVERS = ("mjpeg", "png", "bmp", "gif", "webp")


def probe_ffprobe(path, tmp):
    out = run_capture(["ffprobe", "-v", "error", "-show_entries",
                       "stream=index,codec_type,codec_name,codec_tag_string,pix_fmt,bit_rate,color_transfer:stream_disposition=attached_pic:format=format_name",
                       "-of", "json", "file:" + path], tmp)
    try:
        j = json.loads(out[out.index("{"):out.rindex("}") + 1])
    except Exception:
        return None
    fmt = (j.get("format") or {}).get("format_name") or "?"
    r = dict(fmt=fmt, box=fmt.startswith("mov,mp4"), v="", a="", bad=False, retag=False, src="file", bits=8, trc="", kbps=None)
    for st in j.get("streams", []):
        kind, name = st.get("codec_type"), (st.get("codec_name") or "").lower()
        if kind == "video" and not r["v"]:
            if (st.get("disposition") or {}).get("attached_pic") or name in COVERS:
                continue
            r["v"] = norm(name, V_NAMES)
            px = (st.get("pix_fmt") or "").lower()
            ok_px = ("", "yuv420p", "yuvj420p") + (("yuv420p10le",) if r["v"] == "hevc" else ())
            r["bad"] = px not in ok_px
            r["bits"] = pix_bits(px)
            r["retag"] = r["v"] == "hevc" and (st.get("codec_tag_string") or "").lower() == "hev1"
            r["trc"] = (st.get("color_transfer") or "").lower()
            r["dv"] = (st.get("codec_tag_string") or "").lower().startswith("dvh")
            try:
                r["kbps"] = int(round(int(st.get("bit_rate")) / 1000.0))
            except (TypeError, ValueError):
                pass
        elif kind == "audio" and not r["a"]:
            r["a"] = norm(name, A_NAMES)
    return r if (r["v"] or r["a"]) else None


def probe_mp4(path):
    if not is_bmff(path):
        return None
    r = dict(fmt="mp4", box=True, v="", a="", bad=False, retag=False, src="file", bits=8, trc="", kbps=None)
    try:
        with open(path, "rb") as f:
            moov = _find(f, 0, os.path.getsize(path), [b"moov"])
            if not moov:
                return None
            for typ, s, e in _boxes(f, *moov):
                if typ != b"trak":
                    continue
                h = _find(f, s, e, [b"mdia", b"hdlr"])
                d = _find(f, s, e, [b"mdia", b"minf", b"stbl", b"stsd"])
                if not h or not d:
                    continue
                f.seek(h[0] + 8)
                kind = f.read(4)
                f.seek(d[0] + 12)
                fcc = f.read(4).decode("latin-1")
                data = f.read(4096)
                if kind == b"vide" and not r["v"]:
                    r["v"] = norm(fcc, V_NAMES)
                    r["retag"] = fcc == "hev1"
                    i = data.find(b"avcC")
                    if i >= 0 and r["v"] == "h264":  # High 10 profile / 4:2:2 / 4:4:4: iOS does not play them
                        r["bad"] = data[i + 5] in (110, 122, 244, 44)
                        r["bits"] = 10 if data[i + 5] == 110 else 8
                    i = data.find(b"colr")
                    if i >= 0 and data[i + 4:i + 8] == b"nclx":
                        r["trc"] = {16: "smpte2084", 18: "arib-std-b67"}.get(int.from_bytes(data[i + 10:i + 12], "big"), "")
                    r["dv"] = fcc.startswith("dvh") or b"dvcC" in data or b"dvvC" in data
                    i = data.find(b"hvcC")
                    if i >= 0 and r["v"] == "hevc":
                        c = data[i + 4:]
                        r["bad"] = (c[16] & 3) != 1 or (c[17] & 7) + 8 > 10
                        r["bits"] = (c[17] & 7) + 8
                elif kind == b"soun" and not r["a"]:
                    r["a"] = norm(fcc, A_NAMES)
                    i = data.find(b"esds")
                    if fcc == "mp4a" and i >= 0:
                        oti = _esds_oti(data[i + 4:])
                        r["a"] = {None: "aac", 0x40: "aac", 0x66: "aac", 0x67: "aac", 0x68: "aac",
                                  0x69: "mp3", 0x6B: "mp3"}.get(oti, "mp4a?")
    except Exception:
        return None
    return r if (r["v"] or r["a"]) else None


def probe_ffmpeg(path, tmp):
    log = os.path.join(tmp, "probe.txt")
    try:
        os.system("ffmpeg -hide_banner -i %s > %s 2>&1" % (q(path), q(log)))
        with open(log, encoding="utf-8", errors="replace") as fh:
            txt = fh.read()
    except Exception:
        return None
    m = re.search(r"Input #0, (.+?), from ", txt)
    if not m:
        return None
    r = dict(fmt=m.group(1), box=m.group(1).startswith("mov,mp4"), v="", a="", bad=False, retag=False, src="file", bits=8, trc="", kbps=None)
    for ln in txt.splitlines():
        if "Stream #" not in ln or "attached pic" in ln:   # covers (mjpeg/png) are not video
            continue
        mv, ma = re.search(r" Video: ([\w\-]+)", ln), re.search(r" Audio: ([\w\-]+)", ln)
        if mv and not r["v"]:
            r["v"] = norm(mv.group(1), V_NAMES)
            px = re.search(r",\s*((?:yuvj?|nv|p0|gray|gbr|rgb|bgr|pal8|ya)\w*)", ln)
            px = px.group(1) if px else ""
            ok_px = ("", "yuv420p", "yuvj420p") + (("yuv420p10le", "yuv420p10be") if r["v"] == "hevc" else ())
            r["bad"] = px not in ok_px
            r["bits"] = pix_bits(px)
            tr_ = re.search(r"smpte2084|arib-std-b67", ln)
            r["trc"] = tr_.group(0) if tr_ else ""
            r["dv"] = bool(re.search(r"\bdvh[1e]\b", ln))
            kb = re.search(r",\s*(\d+)\s*kb/s", ln)
            r["kbps"] = int(kb.group(1)) if kb else None
            tag = re.search(r"\((\w{4}) / 0x", ln)
            r["retag"] = r["v"] == "hevc" and bool(tag) and tag.group(1) == "hev1"
        elif ma and not r["a"]:
            r["a"] = norm(ma.group(1), A_NAMES)
    return r if (r["v"] or r["a"]) else None


def meta_desc(path, info):
    ext = info.get("ext")

    def one(codec, table, present):
        c = (codec or "").lower()
        return "" if not present else (norm(c, table) if c and c != "none" else "?")
    box = ext in ("mp4", "m4a", "m4v", "mov") and is_bmff(path)
    return dict(fmt="mp4" if box else str(ext), box=box, bad=False, src="meta", bits=8, trc="", kbps=None,
                retag=(info.get("vcodec") or "").lower().startswith("hev"),
                v=one(info.get("vcodec"), V_NAMES, v_present(info)),
                a=one(info.get("acodec"), A_NAMES, a_present(info)))


def describe(path, info, tmp):
    if path and os.path.exists(path):
        return probe_ffprobe(path, tmp) or probe_mp4(path) or probe_ffmpeg(path, tmp) or meta_desc(path, info)
    return meta_desc(path or "", info)


def hdr_label(x):
    k = [n for n, on in (("DV", x.get("dv")), ({"smpte2084": "HDR10", "arib-std-b67": "HLG"}.get(x.get("trc") or "", ""), True)) if n and on]
    return "%s %d-bit" % ("+".join(k) or "SDR", x.get("bits", 8))


def hdr_change(a, b):
    if not b or b.get("src") != "file" or not b.get("v"):
        return ""
    nb = hdr_label(b)
    na = hdr_label(a) if (a and a.get("src") == "file" and a.get("v")) else ""
    return nb if (not na or na == nb) else "%s %s %s" % (na, G_TO, nb)


def hdr_short(x):
    """"HLG 10-bit -> SDR 8-bit" (with the arrow glyph) becomes "HLG10->SDR8"; "HDR10 10-bit" becomes "HDR10"."""
    x = re.sub(r"HDR10(?= \d)", "HDR", x)
    return re.sub(r" (\d+)-bit", r"\1", x).replace(" %s " % G_TO, G_TO)


_vid = {}


def probe_hdr(path, tmp):
    """Like describe(), but ffmpeg's text goes BEFORE reading the mp4 boxes: x265 / VideoToolbox may write the HDR transfer
    only inside the stream (VUI), and without the `colr` box the box reader would call it SDR."""
    return probe_ffprobe(path, tmp) or probe_ffmpeg(path, tmp) or probe_mp4(path)
HDR_TAGS = {"smpte2084": ("bt2020", "smpte2084", "bt2020nc"), "arib-std-b67": ("bt2020", "arib-std-b67", "bt2020nc")}
_ENC = {}


def ffmpeg_encoders(tmp):
    if "have" not in _ENC:
        have = set()
        for ln in (run_capture(["ffmpeg", "-hide_banner", "-encoders"], tmp) or "").splitlines():
            p = ln.split()
            if len(p) >= 2 and p[0][:1] in "VAS" and "." in p[0]:
                have.add(p[1])
        _ENC["have"] = have
    return _ENC["have"]


def video_attempts(x, info, size, dur, tmp):
    """List of video options to try in order (only encoders of this ffmpeg). Keeps 10 bits and HDR (BT.2020 tags):
    HEVC VideoToolbox -> x265 -> kvazaar (8 bits only) -> x264 -> H.264 VideoToolbox (these two not for HDR or 10 bits).
    The "codec" setting (auto|hevc|h264) moves the preferred family to the front; the other one stays as a fallback."""
    ob = 10 if (x.get("bits", 8) > 8 and CFG["keep_hdr"]) else 8   # Apple plays HEVC up to 10 bits
    pix = "yuv420p10le" if ob == 10 else "yuv420p"
    kb = x.get("kbps") or info.get("tbr") or (size * 8 / 1000.0 / dur if size and dur else 4000)
    kb = int(min(30000, max(500, kb)))
    hdr = HDR_TAGS.get(x.get("trc") or "") if CFG["keep_hdr"] else None
    tags, xp = [], []
    if not CFG["keep_hdr"] and x.get("trc"):                      # HDR source to 8 bits: tagged as SDR so it is not marked wrongly
        tags = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    if hdr:
        tags = ["-color_primaries", hdr[0], "-color_trc", hdr[1], "-colorspace", hdr[2]]
        xp = ["colorprim=%s" % hdr[0], "transfer=%s" % hdr[1], "colormatrix=%s" % hdr[2]]
    vt = ["-c:v", "hevc_videotoolbox", "-b:v", "%dk" % kb, "-allow_sw", "1", "-tag:v", "hvc1", "-pix_fmt", pix] + tags \
        + (["-profile:v", "main10"] if ob == 10 else [])
    ps = (["profile=main10"] if ob == 10 else []) + xp
    x265 = ["-c:v", "libx265", "-preset", "veryfast", "-crf", "26", "-tag:v", "hvc1", "-pix_fmt", pix] + tags \
        + (["-x265-params", ":".join(ps)] if ps else [])
    kvz = ["-c:v", "libkvazaar", "-kvazaar-params", "qp=22,preset=fast", "-tag:v", "hvc1", "-pix_fmt", "yuv420p"] + tags
    x264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-tag:v", "avc1"] + tags
    h264vt = ["-c:v", "h264_videotoolbox", "-b:v", "%dk" % kb, "-allow_sw", "1", "-pix_fmt", "yuv420p", "-tag:v", "avc1"] + tags
    pref = CFG.get("codec", "auto")
    if pref in ("hevc", "h264"):
        hevc_s = [("hevc_videotoolbox", vt), ("libx265", x265)] + ([("libkvazaar", kvz)] if ob == 8 else [])
        h264_s = [("h264_videotoolbox", h264vt), ("libx264", x264)] if (not CFG["keep_hdr"] or (not hdr and ob == 8)) else []
        sets = (h264_s + hevc_s) if pref == "h264" else (hevc_s + h264_s)
    elif not CFG["keep_hdr"]:
        sets = [("h264_videotoolbox", h264vt), ("libx264", x264), ("hevc_videotoolbox", vt), ("libx265", x265), ("libkvazaar", kvz)]
    else:
        sets = [("hevc_videotoolbox", vt), ("libx265", x265)]
        if ob == 8:
            sets.append(("libkvazaar", kvz))
        if not hdr and ob == 8:                                  # HDR or 10 bits to 8 bits without tone mapping would look dull
            sets += [("libx264", x264), ("h264_videotoolbox", h264vt)]
    if mem_low():                                                # little memory: x265 (the heaviest) goes last, hardware first
        sets = [s for s in sets if s[0] != "libx265"] + [s for s in sets if s[0] == "libx265"]
    have = ffmpeg_encoders(tmp)
    return [o for n, o in sets if not have or n in have] or [o for n, o in sets]


def vargs(x, vo):
    if vo is None:
        return ["-c:v", "copy"] + (["-tag:v", "hvc1"] if x["v"] == "hevc" else [])  # iOS requires hvc1 for HEVC
    return vo


def aenc_args(k, copy_it):
    c, b = ("-c:a", "-b:a") if k is None else ("-c:a:%d" % k, "-b:a:%d" % k)
    return [c, "copy"] if copy_it else [c, "aac", b, "192k"]


def lang_meta(langs):
    args = []
    for k, c in enumerate(langs):
        iso = ISO3.get(c.split("-")[0].lower(), c.split("-")[0].lower())
        # By default iOS plays the track that matches the system language (Spanish), ignoring "default".
        # That is why only the main one carries a language; the extras go as 'und' + a title with the code.
        # MP4 does not store a per-track "title": only handler_name survives in the file, so the code goes in both
        # (without handler_name the extra tracks all ended up as an unlabeled "und").
        args += ["-metadata:s:a:%d" % k, "language=%s" % (iso if k == 0 else "und"),
                 "-metadata:s:a:%d" % k, "title=%s" % c,
                 "-metadata:s:a:%d" % k, "handler_name=%s" % c,
                 "-disposition:a:%d" % k, "default" if k == 0 else "0"]
    return args


def run_plans(plans, out, tmp, dur):
    for args, parts in plans:
        run_ffmpeg(args, out, tmp, dur)
        if os.path.exists(out) and os.path.getsize(out) > 0:
            return parts
        try:
            os.remove(out)
        except OSError:
            pass
    return None


def tag_copy(src, dst, ma, tmp, dur):
    ext = os.path.splitext(dst)[1].lower()
    extra = ["-id3v2_version", "3"] if ext == ".mp3" else (["-movflags", "+faststart"] if ext in (".mp4", ".m4a", ".m4v", ".mov") else [])
    args = ["-i", q(src), "-map", "0:v?", "-map", "0:a?", "-c", "copy"] + ma + extra + [q(dst)]
    run_ffmpeg(args, dst, tmp, dur, G_PROC + " " + t("proc"), False)
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        return True
    try:
        os.remove(dst)
    except OSError:
        pass
    return False


def put_file(src, dst, ma, tmp, dur):
    if ma and tag_copy(src, dst, ma, tmp, dur):
        return
    shutil.copyfile(src, dst)


def assemble(it, files, langs, title, tmp, dur, meta=None):
    """Checks the ALREADY DOWNLOADED files and leaves the result in Downloads/.
    Really compatible -> copy | only the container differs -> repackage | not compatible -> convert.
    files = [(path, kind, info)]. Returns (output, how, parts, checked); how = copy | remux | conv | kept | failed.
    If the conversion fails: with a single file the original is kept (kept); with several nothing is deleted (failed).
    meta = dict(title, author, url): written in the metadata of EVERY result (also in the copies). If ffmpeg refuses the
    metadata, it is tried again without it, so a download is never lost because of it.
    The result is built in tmp; cmd_get moves it to Downloads/ at the end (a variant name if it exists, or replaced with write_mode "overwrite")."""
    report(U_DOWNLOAD[1], G_SCAN + " " + t("check"), bump=True)
    ds = [describe(p, i, tmp) for p, _, i in files]
    checked = all(x["src"] == "file" for x in ds)
    report(U_PROCESS[0], G_PROC + " " + t("proc"), bump=True)
    x, info0, src0 = ds[0], files[0][2], q(files[0][0])
    _ff_in[0] = x["v"] if x.get("v") not in ("", "?", None) else ""
    _vid["path"] = files[0][0]
    audio_only = it["kind"] == "a"
    good = a_good(x, True) if audio_only else False
    ext = "m4a" if audio_only else "mp4"
    if audio_only and good and x["fmt"] == "mp3":   # loose mp3: compatible as is, kept as .mp3 (not as a fake .m4a)
        ext = "mp3"
    out = unique_path(os.path.join(tmp, "%s%s.%s" % (title, (" [%s]" % langs[0]) if audio_only and langs else "", ext)))   # worked on in Temp/; cmd_get moves it
    ma = meta_args(meta)

    def att():
        try:
            size = os.path.getsize(files[0][0])
        except OSError:
            size = 0
        return video_attempts(x, info0, size, dur, tmp)

    def make_plans(ma):
        """List/generator of (ffmpeg arguments, converted parts), or None if the file only has to be copied."""
        if audio_only:
            if good and (ext == "mp3" or x["box"]):
                return None
            conv = (["-i", src0, "-vn", "-c:a", "aac", "-b:a", "256k"] + ma + [q(out)], [t("audio").lower()])
            remux = (["-i", src0, "-vn", "-c:a", "copy"] + ([] if x["a"] in ("aac", "alac") else ["-f", "mp4"]) + ma + [q(out)], [])
            return ([remux] if good else []) + [conv]
        if it["kind"] == "m":
            vg, ag = v_good(x), a_good(x)
            if vg and ag and x["box"] and not x["retag"]:
                return None

            def plan(vo, a):
                return (["-i", src0] + vargs(x, vo) + aenc_args(None, a) + ma + ["-movflags", "+faststart", q(out)],
                        ([] if vo is None else [t("video")]) + ([] if a else [t("audio").lower()]))

            def gen_m():
                for vo in ([None] if vg else att()):
                    yield plan(vo, ag)
                if vg or ag:
                    for vo in att():
                        yield plan(vo, False)
            return gen_m()
        ins = []
        for p, _, _ in files:
            ins += ["-i", q(p)]
        maps = ["-map", "0:v:0"] + [a for k in range(1, len(files)) for a in ("-map", "%d:a:0" % k)]
        vg, ags = v_good(x), [a_good(y, True) for y in ds[1:]]

        def plan(vo, aa):
            args = ins + maps + vargs(x, vo)
            for k, a in enumerate(aa):
                args += aenc_args(k, a)
            parts = ([] if vo is None else [t("video")]) + [(t("audio").lower() + ((" " + langs[k]) if k < len(langs) else ""))
                                                            for k, a in enumerate(aa) if not a]
            return args + lang_meta(langs) + ma + ["-movflags", "+faststart", q(out)], parts

        def gen_v():
            # it always goes through ffmpeg (video and audio must be joined), but only re-encodes what is not compatible
            for vo in ([None] if vg else att()):
                yield plan(vo, ags)
            if vg or any(ags):
                for vo in att():
                    yield plan(vo, [False] * len(ags))
        return gen_v()

    plans = make_plans(ma)
    if plans is None:
        put_file(files[0][0], out, ma, tmp, dur)
        return out, "copy", [], checked
    parts = run_plans(plans, out, tmp, dur)
    if parts is None and ma:
        parts = run_plans(make_plans([]), out, tmp, dur)
    if parts is None:
        if len(files) == 1:
            keep = unique_path(os.path.splitext(out)[0] + os.path.splitext(files[0][0])[1])
            put_file(files[0][0], keep, ma, tmp, dur)
            return keep, "kept", [], checked
        return out, "failed", [], checked
    return out, ("conv" if parts else "remux"), parts, checked


# --- Lock screen ---------------------------------------------------------------------------
# Two independent signals, locked if EITHER says so:
#   notify: Darwin state "com.apple.springboard.lockstate" (immediate; not a public API, iOS may stop answering it)
#   file:   a file with Data Protection "complete" cannot be opened while locked (needs a passcode; ~10 s late)
LOCK_PROBE = os.path.join(CACHE_DIR, "Viddya_lock.probe")
_lk = {}


def lock_arm():
    """Creates the protected probe file. Only works while unlocked, so `get` calls it at the start."""
    try:
        import fcntl
        if sys.platform not in ("ios", "darwin"):
            return
        if not os.path.exists(LOCK_PROBE):
            with open(LOCK_PROBE, "wb") as fh:
                fh.write(b"1")
        with open(LOCK_PROBE, "rb") as fh:
            fcntl.fcntl(fh.fileno(), 64, 1)          # F_SETPROTECTIONCLASS, class A (complete)
    except Exception:
        pass


def lock_notify():
    try:
        import ctypes as c
        libc = c.CDLL(None)
        if "token" not in _lk:
            libc.notify_register_check.argtypes = [c.c_char_p, c.POINTER(c.c_int)]
            libc.notify_register_check.restype = c.c_uint32
            tok = c.c_int(0)
            if libc.notify_register_check(b"com.apple.springboard.lockstate", c.byref(tok)) != 0:
                return None
            _lk["token"] = tok.value
        libc.notify_get_state.argtypes = [c.c_int, c.POINTER(c.c_uint64)]
        libc.notify_get_state.restype = c.c_uint32
        st = c.c_uint64(0)
        if libc.notify_get_state(_lk["token"], c.byref(st)) != 0:
            return None
        return st.value != 0
    except Exception:
        return None


def lock_file():
    try:
        import fcntl
        with open(LOCK_PROBE, "rb") as fh:
            fh.read(1)
            return False if fcntl.fcntl(fh.fileno(), 63) == 1 else None   # F_GETPROTECTIONCLASS
    except PermissionError:
        return True
    except Exception:
        return None


def is_locked():
    return lock_notify() is True or lock_file() is True




def attn_buzz():
    """Attention vibration, the same in every wait (unlock, Wi-Fi...): three long system vibrations (Core Haptics does not play in the background)."""
    if not CFG["haptics"]:
        return
    try:
        at = _at()
        for k in range(3):
            at.AudioServicesPlaySystemSound(4095)
            if k < 2:
                time.sleep(.6)
    except Exception:
        pass


def wait_unlock():
    """(was locked, unattended). With unlock_wait on and the iPhone locked, waits for the unlock for up to max_wait
    minutes, with attn_buzz() (3 vibrations) every ATTN_EVERY seconds. Unlocked in time -> (False, False).
    Time out -> (True, False): the file is kept and the JSON says "lock_state": "locked"."""
    if not CFG["unlock_wait"] or not is_locked():
        return False, False
    text = "Desbloquea y desliza \u2191" if LANG == "es" else "Unlock & swipe up"
    t0 = time.time()
    last_buzz = last_report = t0 - 60
    while is_locked():
        now = time.time()
        if now - t0 >= CFG["max_wait"] * 60:
            wait_add(now - t0, "unlock")
            return True, False
        if now - last_report >= 3:
            report(_u[0], text, bump=True)
            last_report = now
        if now - last_buzz >= ATTN_EVERY:
            attn_buzz()
            last_buzz = now
        time.sleep(1)
    wait_add(time.time() - t0, "unlock")
    return False, False


def cmd_lock(seconds="0"):
    """Diagnostic: one line every 2 s with both signals; vibrates once each time the state changes."""
    try:
        total = min(120, max(0, int(seconds)))
    except ValueError:
        total = 0
    lock_arm()
    name = {True: "locked", False: "unlocked", None: "?"}
    t0, prev, rows = time.time(), None, []
    while True:
        el = int(time.time() - t0)
        a, b = lock_notify(), lock_file()
        now = a is True or b is True
        rows.append("%3ds notify=%s file=%s" % (el, name[a], name[b]))
        if prev is not None and now != prev:
            buzz("tick", False, True)
        prev = now
        if el >= total:
            break
        report(TOTAL * el / total, "lock test %d/%d s" % (el, total), bump=True)
        time.sleep(2)
    print("\n".join(rows))


def result_json(out, info, locked=False, unattended=False):
    """JSON that `get` prints at the end for the shortcut (one line)."""
    from urllib.parse import quote
    real = os.path.realpath(out)
    res = dict(result_ok=True, abs_file_path=real, abs_file_title=os.path.basename(real),
               rel_file_path=os.path.relpath(real, os.path.dirname(os.path.realpath(BASE))), get_info=info, done_msg=t("done"),
               files_url="shareddocuments://" + quote(real))
    # view_in_quicklook: only if Preview is on and the iPhone is unlocked; otherwise the key does NOT exist ("has no value").
    res["preview_mode"] = CFG["preview"]      # "off" | "files" | "ashell" | "ios"
    if CFG["preview"] != "off" and not locked:
        res["view_in_quicklook"] = True
    # lock_detection: always "on" / "off". lock_state: "locked" / "unlocked", only with detection on (off = not checked).
    res["lock_detection"] = "on" if CFG["unlock_wait"] else "off"
    if CFG["unlock_wait"]:
        res["lock_state"] = "locked" if locked else "unlocked"
    if unattended:
        res["unattended"] = True
    res["waited_seconds"] = wait_secs()
    res["wait_msg"] = wait_msg(real)
    res["site"] = site_line()
    # Ready-made notification (shortcut 0.0.24+): title and body exactly as the shortcut used to compose them with a Text action.
    res["notify_title"] = "\u2713 " + t("done")
    res["notify_body"] = "\n".join(x for x in ("\u2750 " + res["rel_file_path"], info, res["wait_msg"], res["site"]) if x)
    return json.dumps(res, ensure_ascii=False)


def cmd_get(sel, main, extras):
    d = load()
    _site[0] = (d.get("site") or site_host(None, d.get("page") or d.get("url"))) if CFG["show_site"] else ""
    it = d["items"][pick(sel, d["items"])]
    set_video(d["title"])
    set_title("Viddya")
    if CFG["unlock_wait"]:
        lock_arm()
    _xfer["bytes"] = int(it.get("size") or 0)
    _ctx.update(proc=t("p_scan"), item=d["title"], tmp="", waited=0, wait_total=0.0, wait_why=[])
    report(0, G_PROC + " " + t("init"))
    yt = get_ydl()
    url = d["url"]
    title = safe_title(d["title"], FILE_MAX)

    langs = []
    for tok in [first_token(main)] + [first_token(x) for x in re.split(r"[,\n]", extras or "")]:
        if tok and tok in d["langs"] and tok not in langs:
            langs.append(tok)

    streams = []
    if it["kind"] == "a":
        if langs:
            l = d["langs"][langs[0]]
            streams.append((l["fid"], l["ok"], "a"))
            langs = langs[:1]
        else:
            streams.append((it["fid"], it["ok"], "a"))
    else:
        streams.append((it["fid"], it["ok"], "v"))
        if it["kind"] == "v":
            if langs:
                for c in langs:
                    streams.append((d["langs"][c]["fid"], d["langs"][c]["ok"], "a"))
            else:
                best = None
                for c, l in d["langs"].items():
                    if best is None or (not best["ok"] and l["ok"]):
                        best = l
                if best:
                    streams.append((best["fid"], best["ok"], "a"))
                else:
                    streams.append(("bestaudio[ext=m4a]/bestaudio", True, "a"))

    dlc_clean()
    keys = [dlc_key(d, url, s[0]) for s in streams]
    all_hit = CFG["dl_cache"] and all(dlc_meta(k) for k in keys)      # every track is saved: no network needed at all
    if not all_hit:
        check_online()
    need_b = 0 if all_hit else int(it.get("size") or 0) * 2.2
    fb = free_bytes() if need_b else None
    if fb is not None and fb < need_b:
        dlc_clean(True)                                                 # the saved tracks give way before refusing the download
        fb = free_bytes()
        if fb is not None and fb < need_b:
            fail(t("nospace") % ("%.1f" % (need_b / 1e9), "%.1f" % (fb / 1e9)))

    for old in glob.glob(os.path.join(TMP_DIR, "tmp_*")):
        try:
            if time.time() - os.path.getmtime(old) > 86400:
                shutil.rmtree(old, ignore_errors=True)
        except Exception:
            pass
    tmp = os.path.join(TMP_DIR, "tmp_%d" % int(time.time()))  # absolute path: ffmpeg runs in another thread
    os.makedirs(tmp, exist_ok=True)
    _ctx["tmp"] = tmp
    files = []
    n = len(streams)

    # A single extraction of the video (each extract_info repeats resolving signatures/JS: slow on the iPhone).
    # If it fails, each stream goes back to the previous method (extract_info per stream).
    def extract_once():
        gate()
        with yt.YoutubeDL(yopts(skip_download=True)) as y:
            return y.extract_info(url, download=False)
    base = load_info(url)
    if base is None and not all_hit:
        try:
            base = run_bg(extract_once, G_SCAN + " " + t("scan"), U_EXTRACT)
        except Exception:
            base = None

    buzz("down")
    _ctx["proc"] = t("p_down")
    # One state per track (they download at the same time). The lock only protects the counters of finished tracks.
    sts = [{"frac": 0.0, "sp": None, "ts": 0.0, "last": (0.0, 0), "fc": 0, "fi": 0, "ft": 1, "run": False, "dl": 0, "hk": 0.0} for _ in streams]
    st = {"ticked": 0, "done": 0}
    results = [None] * n
    hits = set()           # tracks that came from the download cache
    lock = threading.Lock()
    retry403 = threading.Lock()

    def download_one(i):
        fid, ok, kind = streams[i]
        s_ = sts[i]
        s_["ft"] = frag_threads()
        s_["run"] = True

        def hook(h):
            gate()                           # Wi-Fi only: waits here (holding the connection) if the iPhone moves to cellular
            if h.get("status") == "downloading":
                tot = h.get("total_bytes") or h.get("total_bytes_estimate") or 0
                dl = h.get("downloaded_bytes") or 0
                if dl != s_["dl"]:
                    s_["dl"], s_["hk"] = dl, time.time()     # real bytes arrived (the stall detector reads this)
                s_["frac"] = (dl / tot) if tot else s_["frac"]
                now, sp = time.time(), h.get("speed")
                if h.get("fragment_count"):
                    s_["fc"], s_["fi"] = int(h["fragment_count"]), int(h.get("fragment_index") or 0)
                if not sp:
                    t0, b0 = s_["last"]
                    if not t0:
                        s_["last"] = (now, dl)
                    elif now - t0 >= 1.0:
                        sp = (dl - b0) / (now - t0) if dl >= b0 else None
                        s_["last"] = (now, dl)
                if sp:
                    s_["sp"], s_["ts"] = float(sp), now
        try:
            got = dlc_fetch(keys[i], tmp, i)
            if got:                                  # saved within the last 24 h: no network, no gate()
                results[i] = (got[0], kind, got[1])
                hits.add(i)
                s_["frac"] = 1.0
                return
            gate()
            opts = yopts(format=fid, outtmpl=os.path.join(tmp, "s%d.%%(ext)s" % i),
                         progress_hooks=[hook], noprogress=True, concurrent_fragment_downloads=s_["ft"])
            info = None
            if base is not None:
                try:
                    with yt.YoutubeDL(opts) as y:
                        info = y.process_ie_result(copy.deepcopy(base), download=True)
                except Exception:
                    info = None
            if info is None:
                try:
                    with yt.YoutubeDL(opts) as y:
                        info = y.extract_info(url, download=True)
                except Exception as e:
                    if "403" not in str(e):
                        raise
                    # 403 with several tracks at once: the failed ones retry ONE AT A TIME, after a pause, with new links
                    with retry403:
                        for k in (1, 2, 3):
                            time.sleep(5 * k)
                            gate()
                            try:
                                with yt.YoutubeDL(opts) as y:
                                    info = y.extract_info(url, download=True)
                                break
                            except Exception as e2:
                                if k == 3 or "403" not in str(e2):
                                    raise
            path = (info.get("requested_downloads") or [{}])[0].get("filepath") or (glob.glob(os.path.join(tmp, "s%d.*" % i)) or [None])[0]
            results[i] = (path, kind, info)
            s_["frac"] = 1.0
        finally:
            s_["run"] = False
            with lock:
                st["done"] += 1

    def download_all():
        # The tracks download at the same time (up to par_threads()); the results keep the order of `streams` (video first).
        # The check comes afterwards (assemble). If one fails, the others finish and then the first error is raised.
        from concurrent.futures import ThreadPoolExecutor
        w = max(1, min(par_threads(), n))
        err = None
        with ThreadPoolExecutor(max_workers=w) as ex:
            futs = [ex.submit(download_one, i) for i in range(n)]
            for f in futs:
                try:
                    f.result()
                except BaseException as e:
                    err = err or e
        if err is not None:
            raise err
        files.extend(results)

    def beat():
        while st["ticked"] < st["done"]:
            st["ticked"] += 1
            buzz("tick")
            if st["ticked"] < st["done"]:
                time.sleep(.12)

    def frags_now(i):
        """Fragments being downloaded RIGHT NOW by track i (0 = not a fragmented download, so nothing is shown).
        yt-dlp writes each in-flight fragment to \"sN.ext.part-FragK.part\" (it loses the last \".part\" when it finishes), so
        counting those files is the real number. If they cannot be seen, it is estimated from the hook (fragments left, capped
        at the threads in use)."""
        s_ = sts[i]
        if not s_["fc"] or not s_["run"]:
            return 0
        try:
            k = len(glob.glob(os.path.join(tmp, "s%d.*-Frag*.part" % i)))
        except Exception:
            k = 0
        if not k:
            k = max(s_["fc"] - s_["fi"], 0)
        return min(k, s_["ft"])

    def speed_txt():
        now = time.time()
        sp = sum(x["sp"] for x in sts if x["sp"] and x["run"] and now - x["ts"] < 15)
        spd = fmt_speed(sp) if sp else "-- MB/s"
        fr = sum(frags_now(i) for i in range(n))
        act = sum(1 for x in sts if x["run"])
        tail = ([("%s%d" % (G_FRAG, fr))] if fr else []) + ([("%s%d" % (G_PAR, act))] if (n > 1 and act) else [])
        # versions: with the words of the label (speed with a space) | glyphs only (compact speed): pick_text takes the first that fits
        return [" ".join([spd] + tail), " ".join([spd.replace(" ", "")] + tail)]

    io = {"b": -1, "h": 0.0, "t": time.time()}

    def stalled():
        """True when NO real byte has arrived for STALL_SEC: the size of the files in tmp (fragments in flight included) did not
        change and no hook reported new bytes. It does not depend on the hook alone (HLS/DASH report once per fragment)."""
        now = time.time()
        if not any(x["run"] for x in sts):
            io["t"] = now
            return False
        try:
            b = sum(e.stat().st_size for e in os.scandir(tmp) if e.is_file())
        except OSError:
            b = io["b"]
        hk = max(x["hk"] for x in sts)
        if b != io["b"] or hk != io["h"]:
            io["b"], io["h"], io["t"] = b, hk, now
        return now - io["t"] >= STALL_SEC

    run_bg(download_all, (lambda: ["%s %s" % (G_CACHE, t("cached")), G_CACHE]) if all_hit else
           (lambda: ["%s %s %d/%d" % (G_DOWN, t("down"), min(st["done"] + 1, n), n), "%s %d/%d" % (G_DOWN, min(st["done"] + 1, n), n)]),
           U_DOWNLOAD, lambda: sum(x["frac"] for x in sts) / n, on_beat=beat, extra=speed_txt, stall_fn=stalled)
    set_title("Viddya")
    beat()
    for i, r in enumerate(results):                 # what was really downloaded is kept for 24 h (the cache ones are already there)
        if r and i not in hits:
            dlc_put(keys[i], r[0], r[2], streams[i][0], streams[i][2], getattr(yt.YoutubeDL, "sanitize_info", None))

    meta = dict(title=d["title"], author=d.get("author") or pick_author(base) or pick_author(files[0][2]),
                handle=d.get("handle") or pick_handle(base) or pick_handle(files[0][2]),
                date=d.get("date") or (base or {}).get("upload_date") or "",
                desc=d.get("desc") or meta_text((base or {}).get("description"), 1000),
                url=(base or {}).get("webpage_url") or d.get("page") or url)
    out, how, conv_parts, checked = assemble(it, files, langs, title, tmp, d.get("duration") or 0, meta)
    converted = how == "conv"

    if how == "failed":                      # nothing is deleted: the downloaded tracks stay in tmp
        fail("%s %s%s" % (t("convfail"), tmp, (" | " + _ff_err[0]) if _ff_err[0] else ""))
    hdr = ""
    if it["kind"] != "a" and os.path.exists(out):      # the RESULT is read again (before deleting tmp): what really remained
        try:
            hdr = hdr_change(probe_hdr(_vid["path"], tmp) if _vid.get("path") and os.path.exists(_vid["path"]) else None, probe_hdr(out, tmp))
        except Exception:
            hdr = ""
    replaced = False
    if os.path.isfile(out) and os.path.getsize(out) > 0:   # EVERYTHING went fine: only now the result leaves Temp/ for its final folder
        dest = os.path.join(DOWNLOADS, *folder_parts(meta, base, url))
        target = os.path.join(dest, os.path.basename(out))
        try:
            os.makedirs(dest, exist_ok=True)
            if CFG["write_mode"] == "overwrite" and os.path.isfile(target):
                replaced = True
            else:
                target = unique_path(target)
            try:
                os.replace(out, target)
            except OSError:
                shutil.move(out, target)
            out = target
        except OSError as e:
            fail("%s %s | %s" % (t("movefail"), tmp, e))
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        os.remove(INFO)
    except OSError:
        pass
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        fail(t("nofile"))
    status = {"copy": t("copied"), "remux": t("remuxed"),
              "kept": t("kept"),
              "conv": t("converted") + ((": " + ", ".join(conv_parts)) if conv_parts else "")}[how]
    if checked and how != "kept":
        status = (t("already") if (not it["ok"] and not converted) else t("checked")) + " \u00b7 " + status
    size = "%.1f MB" % (os.path.getsize(out) / 1048576)
    locked, unattended = wait_unlock()
    _hot[0] = ""
    set_title("Viddya")
    head = " ".join([size] + ([G_HDR + hdr_short(hdr)] if hdr else []))
    mark = {"conv": G_CONV, "kept": G_WARN}.get(how)
    audio = G_LANG + " " + ",".join(langs) if langs else ""
    banner = " ".join([G_OK, head] + ([mark] if mark else []))
    if audio and len((banner + " " + audio).replace("\ufe0e", "")) <= 30:     # languages go only if they fit
        banner += " " + audio
    finish(banner)
    info = "\n".join([head, (mark or "\uff1d") + " " + status]
                     + (["%s %s" % (G_TO, t("replaced"))] if replaced else [])
                     + (["%s %s %d/%d" % (G_CACHE, t("cached"), len(hits), n)] if hits else [])
                     + ([audio] if audio else []))
    print(result_json(out, info, locked, unattended), flush=True)
    buzz("done", True)


def main():
    global LANG, MODE_OVERRIDE, JSON_OUT
    a = sys.argv[1:]
    while len(a) >= 2 and a[0] in ("-l", "--lang", "--haptic"):
        if a[0] == "--haptic":
            if a[1].lower() in ("auto", "core", "system"):
                MODE_OVERRIDE = a[1].lower()
        else:
            LANG = "es" if a[1].lower().startswith("es") else "en"
        a = a[2:]
    if a[:1] == ["--json"]:
        JSON_OUT = True
        a = a[1:]
    if CFG["lang"] in ("en", "es"):
        LANG = CFG["lang"]
    hap_sync()
    sys.argv[:] = [sys.argv[0]] + a
    if sys.argv[1:] == ["version"]:
        print("Viddya %s" % VERSION)
        return
    if sys.argv[1:] == ["update"]:
        cmd_update()
        return
    if sys.argv[1:] == ["info"]:
        cmd_info()
        return
    if sys.argv[1:2] == ["shortcut"]:
        cmd_shortcut(sys.argv[2] if len(sys.argv) > 2 else "")
        return
    if sys.argv[1:2] == ["lock"]:
        cmd_lock(sys.argv[2] if len(sys.argv) > 2 else "0")
        return
    if len(sys.argv) < 3 and sys.argv[1:] != ["settings"]:
        fail(t("usage"))
    c = sys.argv[1]
    try:
        if c == "list": cmd_list(sys.argv[2])
        elif c == "langs": cmd_langs(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
        elif c == "haptic": cmd_haptic(sys.argv[2])
        elif c == "haptics": cmd_haptics(" ".join(sys.argv[2:]))
        elif c == "settings": cmd_settings(sys.argv[2] if len(sys.argv) > 2 else "", sys.argv[3] if len(sys.argv) > 3 else "")
        elif c == "get":
            if len(sys.argv) == 3:     # one argument: "selection§main§extras" (the shortcut's compact form, one Base64) or only the selection
                p = (decode_arg(sys.argv[2]).split(GET_END, 2) + ["", ""])[:3]
                cmd_get(p[0].strip(), p[1].strip(), p[2].strip())
            else:                      # older form: one Base64 per argument, each one ending with the § marker
                cmd_get(decode_arg(sys.argv[2], GET_END), decode_arg(sys.argv[3], GET_END) if len(sys.argv) > 3 else "",
                        decode_arg(sys.argv[4], GET_END) if len(sys.argv) > 4 else "")
        else:
            fail(t("unknown"))
    except SystemExit:
        raise
    except AttnAbort:
        attn_abort()
    except Exception as e:
        fail(e)


main()
