# -*- coding: utf-8 -*-
# viddya.py — Viddya: yt-dlp para a-Shell mini (se usa desde el atajo "Viddya")
# Ubicacion: ~/Documents/Viddya/viddya.py  (todo vive en ~/Documents/Viddya/: script, descargas, cache y temporales)
#   python3 ~/Documents/Viddya/viddya.py list  URL            -> lista de formatos (una linea por opcion)
#   python3 ~/Documents/Viddya/viddya.py langs "<linea>"      -> idiomas de audio disponibles (vacio si no hay varios)
#   python3 ~/Documents/Viddya/viddya.py get "<linea>" "<idioma principal>" "<lin1,lin2,...>"
#   python3 ~/Documents/Viddya/viddya.py haptic all|scan|ready|down|conv|done|error  -> prueba el Taptic Engine
# Carpetas (junto al script, en ~/Documents/Viddya/): Descargas/ (resultado), .cache/ (lista), .tmp/ (temporales)
# Marcas: apple + check = compatible con Apple tal cual (se copia sin recodificar)
#         flecha ↻     = requiere conversion (ffmpeg + videotoolbox/aac)
import sys, os, re, json, glob, shutil, time, copy, threading

# Carpeta propia: todo (cache, temporales, descargas) cuelga de la carpeta del script, sin depender del cwd.
BASE = os.path.dirname(os.path.abspath(__file__))
DOWNLOADS = os.path.join(BASE, "Descargas")
CACHE_DIR = os.path.join(BASE, ".cache")
TMP_DIR = os.path.join(BASE, ".tmp")
HAP_DIR = os.path.join(BASE, ".haptics")
HAP_OFF = os.path.join(BASE, ".haptics_off")  # si existe, la vibracion esta desactivada
for _d in (DOWNLOADS, CACHE_DIR, TMP_DIR, HAP_DIR):
    try:
        os.makedirs(_d, exist_ok=True)
    except OSError:
        pass
try:
    os.chdir(BASE)
except OSError:
    pass

# Marcas: manzana mordida (U+F8FF) + check = compatible; flecha = conversion.
OK = "\uf8ff\u2714\ufe0e"
CONV = "\u21bb"
CACHE = os.path.join(CACHE_DIR, "Viddya_cache.json")
INFO = os.path.join(CACHE_DIR, "Viddya_info.json")  # info completa de yt-dlp que dejo `list` para reutilizarla en `get`
INFO_MAX_AGE = 600  # segundos; pasado ese tiempo los enlaces pueden haber caducado y se vuelve a analizar

# --- Idioma de los mensajes (el atajo lo pasa con -l en|es; por defecto ingles) ---------------
LANG = "en"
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
    "usage":  ("usage: viddya.py [-l en|es] list URL | langs SEL | get SEL [MAIN] [EXTRAS]",
               "uso: viddya.py [-l en|es] list URL | langs SEL | get SEL [PRINCIPAL] [EXTRAS]"),
    "unknown": ("unknown command", "comando desconocido"),
    "converted": ("converted", "convertido"),
    "inst":   ("Installing", "Instalando"),
    "instfail": ("could not install", "no se pudo instalar"),
    "copied": ("copied without re-encoding", "copiado sin recodificar"),
}


def t(key):
    return TXT[key][1 if LANG == "es" else 0]


V_OK = ("avc1", "h264", "hvc1", "hev1", "hevc")
A_OK = ("mp4a", "aac", "mp3", "alac", "ac-3", "ec-3")
ISO3 = dict(en="eng", es="spa", fr="fra", de="deu", it="ita", pt="por", ja="jpn",
            ko="kor", zh="zho", ru="rus", ar="ara", hi="hin", tr="tur", nl="nld",
            pl="pol", id="ind", vi="vie", th="tha", uk="ukr", sv="swe", he="heb",
            cs="ces", el="ell", ro="ron", hu="hun", da="dan", fi="fin", no="nor")


# --- Taptic Engine: solo vibracion, sin sonido ------------------------------------------------
# Cada proceso tiene su patron: scan = analisis, ready = lista lista, down = descarga,
# conv = conversion, done = finalizado, error = error.
# 1) Core Haptics (ctypes + patrones .ahap propios en .haptics/, motor en modo "solo haptica":
#    no crea audio ni toca la sesion de audio, asi que no pausa musica ni suena nada).
# 2) Respaldo: haptica de sistema por AudioServices (1519 peek, 1520 pop, 1521 nope; son
#    vibraciones puras, sin sonido).
# ("t", tiempo, intensidad, nitidez)  = golpe seco (HapticTransient)
# ("c", tiempo, duracion, intensidad, nitidez, curva_int[, curva_nit]) = vibracion continua
#     curva = [(t_relativo, valor), ...]: la de intensidad multiplica, la de nitidez suma.
AHAP_DEF = dict(
    # scan: dos "ticks" secos y agudos, el segundo mas suave (eco de radar)
    scan=[("t", 0, .80, .86), ("t", .052, .52, .95)],
    # ready: dos golpes ascendentes, el segundo firme y nitido
    ready=[("t", 0, .58, .60), ("t", .066, .92, .82)],
    # down: golpe + "caida" suave que se hincha y se apaga
    down=[("t", 0, .78, .50),
          ("c", .012, .150, .42, .22, [(0, .55), (.055, 1), (.150, 0)])],
    # conv: dos engranajes, de menos a mas
    conv=[("t", 0, .66, .56), ("t", .066, .92, .78)],
    # done: toque + golpe pleno + "floracion" que se desvanece mientras la nitidez baja
    done=[("t", 0, .62, .56), ("t", .115, 1.0, .86),
          ("c", .121, .170, .50, .20, [(0, 1), (.065, .55), (.170, 0)], [(0, .25), (.170, -.20)])],
    # error: tres golpes descendentes y un "thud" grave y pesado
    error=[("t", 0, .86, .78), ("t", .075, .80, .70), ("t", .155, .76, .60), ("t", .260, 1.0, .28),
           ("c", .262, .120, 1.0, .12, [(0, 1), (.120, 0)])],
)
HAPTIC = dict(scan=(1519, 1519), ready=(1520, 1519), down=(1519,), conv=(1519, 1519),
              done=(1520, 1519), error=(1521, 1519))
_hc = {}   # estado de Core Haptics (motor, runtime ObjC, motivo del fallo)
_sy = {}   # CoreFoundation / AudioToolbox, cargados solo cuando hacen falta
_FW = "/System/Library/Frameworks/%s.framework/%s"


def _ahap(kind):
    """Construye el diccionario AHAP (JSON de Core Haptics) del proceso `kind`."""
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


def _dur(kind):
    """Segundos que dura el patron (calculado del propio patron)."""
    end = 0.0
    for ev in AHAP_DEF[kind]:
        end = max(end, ev[1] + (ev[2] if ev[0] == "c" else .01))
    return end


def _cf():
    """CoreFoundation (solo para crear el NSURL del .ahap)."""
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
    """AudioToolbox (solo para la haptica de sistema de respaldo)."""
    if "at" not in _sy:
        import ctypes as c
        at = c.CDLL(_FW % ("AudioToolbox", "AudioToolbox"))
        at.AudioServicesPlaySystemSound.argtypes = [c.c_uint32]
        at.AudioServicesPlaySystemSound.restype = None
        _sy["at"] = at
    return _sy["at"]


def _engine():
    """CHHapticEngine solo-haptica, creado y arrancado una vez por proceso (via runtime de
    Objective-C). Lanza OSError si el dispositivo no tiene Taptic Engine."""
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

        def send(res, *args):  # objc_msgSend con el prototipo exacto de cada llamada
            return c.CFUNCTYPE(res, c.c_void_p, c.c_void_p, *args)(("objc_msgSend", oc))

        def sel(n):
            return oc.sel_registerName(n.encode())

        def has(obj, name):  # evita "unrecognized selector", que abortaria todo a-Shell
            return bool(send(c.c_bool, c.c_void_p)(obj, sel("respondsToSelector:"), sel(name)))

        cls = oc.objc_getClass(b"CHHapticEngine")
        if not cls:
            raise OSError("CHHapticEngine no existe")
        caps = send(c.c_void_p)(cls, sel("capabilitiesForHardware"))
        if not send(c.c_bool)(caps, sel("supportsHaptics")):
            raise OSError("este dispositivo no tiene Taptic Engine")
        err = c.c_void_p(0)
        eng = send(c.c_void_p, c.POINTER(c.c_void_p))(
            send(c.c_void_p)(cls, sel("alloc")), sel("initAndReturnError:"), c.byref(err))
        if not eng:
            raise OSError("no se pudo crear CHHapticEngine")
        # Solo vibracion: sin recursos de audio, sin tocar la sesion de audio de a-Shell
        # (categoria .playback no mezclable: sin esto podria pausar la musica del usuario).
        for name in ("setPlaysHapticsOnly:", "setIsMutedForAudio:", "setAutoShutdownEnabled:"):
            if has(eng, name):
                send(None, c.c_bool)(eng, sel(name), True)
        send(c.c_bool, c.POINTER(c.c_void_p))(eng, sel("startAndReturnError:"), c.byref(err))  # calentar
        _hc.update(c=c, send=send, sel=sel, eng=eng, done=set())
    except Exception as e:
        _hc["why"] = str(e) or type(e).__name__
        raise
    return _hc


def haptic(kind):
    """Toca el patron AHAP de `kind` en el Taptic Engine. True si Core Haptics lo acepto."""
    for _ in range(2):  # 2.o intento con un motor nuevo si el sistema paro el anterior
        try:
            h = _engine()
            path = os.path.join(HAP_DIR, kind + ".ahap")
            if kind not in h["done"]:
                data = json.dumps(_ahap(kind), indent=1)
                try:
                    same = open(path, encoding="utf-8").read() == data
                except OSError:
                    same = False
                if not same:
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(data)
                h["done"].add(kind)
            c, send, sel, eng = h["c"], h["send"], h["sel"], h["eng"]
            cf = _cf()
            raw = path.encode("utf-8")
            url = cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), 0)
            try:
                err = c.c_void_p(0)
                ok = send(c.c_bool, c.POINTER(c.c_void_p))(eng, sel("startAndReturnError:"), c.byref(err))
                ok = ok and send(c.c_bool, c.c_void_p, c.POINTER(c.c_void_p))(
                    eng, sel("playPatternFromURL:error:"), url, c.byref(err))
            finally:
                cf.CFRelease(url)
            if ok:
                return True
            _hc.pop("eng", None)  # motor parado (p. ej. app suspendida): se recrea
        except Exception:
            return False
    return False


def buzz(kind, wait=False, force=False):
    """Vibra con el patron de `kind` (nunca suena). wait=True espera a que termine.
    Devuelve "taptic", "sistema" o None. No hace nada si la vibracion esta desactivada
    (archivo .haptics_off), salvo force=True. Es opcional: si algo falla, el script sigue."""
    if not force and os.path.exists(HAP_OFF):
        return None
    used, spent = None, 0.0
    if haptic(kind):
        used = "taptic"
    else:  # respaldo: haptica de sistema
        try:
            at = _at()
            for i, hid in enumerate(HAPTIC[kind]):
                if i:
                    time.sleep(.075)
                at.AudioServicesPlaySystemSound(hid)
            spent = .075 * (len(HAPTIC[kind]) - 1)
            used = "sistema"
        except Exception:
            pass
    if wait and used:
        time.sleep(max(0.0, _dur(kind) + .03 - spent))
    return used


def cmd_haptic(which):
    """Prueba los patrones: `haptic all` o `haptic scan|ready|down|conv|done|error`."""
    kinds = list(AHAP_DEF) if which == "all" else [which]
    names = {"taptic": "Taptic Engine (Core Haptics)", "sistema": "haptica de sistema (respaldo)"}
    for k in kinds:
        if k not in AHAP_DEF:
            fail(t("unknown"))
        print("%-6s %s" % (k, names.get(buzz(k, True, True), "SIN vibracion")))
        time.sleep(.5)
    if _hc.get("why"):
        print("Core Haptics: " + _hc["why"])


def cmd_haptics(which):
    """Activa/desactiva la vibracion: `haptics on|off|toggle|status` (se guarda en .haptics_off)."""
    off = os.path.exists(HAP_OFF)
    if which == "on" or (which == "toggle" and off):
        off = False
        if os.path.exists(HAP_OFF):
            os.remove(HAP_OFF)
    elif which == "off" or which == "toggle":
        off = True
        open(HAP_OFF, "w").close()
    elif which != "status":
        fail(t("unknown"))
    print("Haptics: " + ("OFF" if off else "ON"))


# --- Progreso -------------------------------------------------------------------------------
# Reglas (leidas en el source de a-Shell, ExecuteLongCommandIntent/ProgressCommand):
#  * `progress` SOLO funciona desde el hilo principal: los hilos nuevos de Python no tienen el
#    contexto de la sesion del intent y la llamada se ignora en silencio.
#  * iOS vigila las unidades (completedUnitCount). Un texto suelto NO cuenta como avance, asi que
#    el latido sube 1 unidad (de TOTAL) en cada tick.
# Por eso el trabajo pesado corre en un hilo y el hilo principal solo espera y reporta (run_bg).
TOTAL = 10000
# Glifos de texto (no emoji) para el subtitulo del Live Activity
G_SCAN, G_DOWN, G_CONV, G_PROC, G_TIME, G_DONE = "\u2315", "\u21a7", "\u21bb", "\u2699\ufe0e", "\u25f7", "\u2714\ufe0e"
_u = [0]
# fases (unidades): analizar 0-500, descargar 500-8500, procesar 8500-9900
U_EXTRACT = (0, 500)
U_DOWNLOAD = (500, 8500)
U_PROCESS = (8500, 9900)


def clean(text):
    """Quita metacaracteres de shell: el texto viaja como argumento de `progress`."""
    return re.sub(r"[;|&<>$`\"'\\()*?~#!{}\[\]]", "", text or "").strip()


def report(target, text="", bump=False):
    """Solo desde el hilo principal. Las unidades nunca bajan; con bump siempre suben al menos 1."""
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


def set_title(name="Viddya"):
    try:
        os.system('progress --title "%s" 2>/dev/null' % clean(name)[:40])
    except Exception:
        pass


def run_bg(fn, label, span=(0, 0), frac_fn=None, every=1.5):
    """Ejecuta fn() en un hilo; el hilo principal late (progress) hasta que termina.
    frac_fn() -> 0..1 (o None) lee el avance real que el hilo de trabajo va dejando."""
    box = {}

    def work():
        try:
            box["r"] = fn()
        except BaseException as e:  # se relanza en el hilo principal
            box["e"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t0 = time.time()
    lo, hi = span
    report(lo, label, bump=True)
    while t.is_alive():
        t.join(every)
        fr = None
        try:
            fr = frac_fn() if frac_fn else None
        except Exception:
            fr = None
        target = lo + (hi - lo) * max(0.0, min(1.0, fr or 0.0))
        report(target, "%s %s %s" % (label, G_TIME, mmss(time.time() - t0)), bump=True)
    if "e" in box:
        raise box["e"]
    return box.get("r")


def fail(msg):
    # El intent descarta la salida si el comando termina con codigo != 0, asi que el error se
    # imprime y se sale con 0 (el atajo se ejecuta con "Continue After Error").
    print("VIDDYA_ERROR: %s" % str(msg)[:400])
    set_title()
    finish("\u2716\ufe0e " + str(msg)[:120])
    buzz("error", True)
    sys.exit(0)


class _Quiet(object):
    """Logger mudo: yt-dlp escribe avisos/reintentos en stderr y el intent los mezcla con la salida."""
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): pass
    def error(self, m): pass


def yopts(**kw):
    o = {"quiet": True, "no_warnings": True, "noplaylist": True, "logger": _Quiet(),
         "socket_timeout": 60, "retries": 10, "fragment_retries": 10}
    o.update(kw)
    return o


def _site_dirs():
    """Carpetas donde pip puede haber dejado el paquete (a-Shell usa ~/Library/lib/python3.x/site-packages)."""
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
    """Devuelve el modulo; si falta lo instala con pip (en silencio) y lo vuelve a importar."""
    import importlib
    try:
        return importlib.import_module(mod)
    except ImportError:
        pass
    report(0, G_DOWN + " " + t("inst") + " " + pkg, bump=True)
    os.environ["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    os.system("pip install -q --disable-pip-version-check %s >/dev/null 2>&1" % pkg)
    importlib.invalidate_caches()
    for d in _site_dirs():
        if d not in sys.path:
            sys.path.append(d)
    importlib.invalidate_caches()
    try:
        return importlib.import_module(mod)
    except ImportError:
        fail("%s %s" % (t("instfail"), pkg))


def get_ydl():
    return need("yt_dlp", "yt-dlp")


def has(c, prefixes):
    c = (c or "none").lower()
    return c != "none" and c.startswith(prefixes)


def v_present(f):
    vc = f.get("vcodec")
    if vc == "none":
        return False
    if vc:
        return True
    # codec desconocido (None): es video si trae dimensiones (tipico de HLS/MP4 directo de muchos sitios)
    return bool(vheight(f) or f.get("width")) and f.get("ext") != "mhtml"


def a_present(f):
    ac = f.get("acodec")
    if ac == "none":
        return False
    if ac:
        return True
    # audio desconocido: si tampoco se conoce el video, es audio solo o video con audio incluido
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
    """alto del formato: height, o deducido de resolution (1280x720) / format_note (720p)."""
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
    # --- video: TODOS los formatos detectados (sin agrupar; solo se omiten ids repetidos) ---
    rows, seen = [], set()
    for f in fmts:
        h = vheight(f)
        if not v_present(f) or not h or f.get("format_id") in seen:
            continue
        seen.add(f.get("format_id"))
        muxed = a_present(f)
        ok = v_ok(f) and (a_ok(f) if muxed else True)
        rows.append((f, h, muxed, ok))
    rows.sort(key=lambda r: (-r[1], -int(r[0].get("fps") or 30), 0 if r[3] else 1, fam(r[0])[1], -(r[0].get("tbr") or 0)))
    for f, h, muxed, ok in rows:
        fps = int(f.get("fps") or 30)
        proto = str(f.get("protocol") or "")
        tag = " hls" if "m3u8" in proto else (" dash" if "dash" in proto else "")
        tbr = f.get("tbr") or f.get("vbr")
        items.append(dict(kind="m" if muxed else "v", fid=f["format_id"], ok=ok, height=h,
                          label="%dp%s %s %s%s%s%s %s" % (h, str(fps) if fps > 30 else "", fam(f)[0],
                                                          f.get("ext", ""), " +audio" if muxed else "", tag,
                                                          (" %dk" % tbr) if tbr else "", mb(size_of(f, dur)))))
    # --- audio: todos (uno por codec/contenedor, el de mayor bitrate) ---
    abest = {}
    for f in fmts:
        if not a_present(f) or v_present(f):
            continue
        key = ((f.get("acodec") or "?")[:4], f.get("ext"), int(f.get("abr") or 0))
        if key not in abest or (f.get("abr") or 0) > (abest[key].get("abr") or 0):
            abest[key] = f
    for f in sorted(abest.values(), key=lambda f: (0 if a_ok(f) else 1, -(f.get("abr") or 0))):
        ok = a_ok(f)
        items.append(dict(kind="a", fid=f["format_id"], ok=ok,
                          label="%s %s %s %dk%s" % (t("audio"), (f.get("acodec") or "?").split(".")[0], f.get("ext"), f.get("abr") or 0,
                                                       "" if ok else " \u2192 m4a")))
    lines = []
    for i, it in enumerate(items, 1):
        it["idx"] = i
        lines.append("%02d %s %s" % (i, OK if it["ok"] else CONV, it["label"]))
    return items, lines


def audio_by_lang(fmts):
    """mejor audio por idioma -> {codigo: formato}; prefiere compatible y mayor bitrate."""
    out = {}
    for f in fmts:
        if not a_present(f) or v_present(f):
            continue
        lang = (f.get("language") or "").strip()
        if not lang:
            continue
        rank = (0 if a_ok(f) else 1, -(f.get("abr") or f.get("tbr") or 0))
        if lang not in out or rank < out[lang][0]:
            out[lang] = (rank, f)
    return {k: v[1] for k, v in out.items()}


def is_default(f):
    n = (f.get("format_note") or "").lower()
    return "default" in n or "original" in n


def load_info(url):
    """info completa guardada por `list` si es de este enlace y reciente; si no, None."""
    try:
        with open(INFO, encoding="utf-8") as fh:
            d = json.load(fh)
        if d.get("url") == url and time.time() - d.get("t", 0) < INFO_MAX_AGE:
            return d["info"]
    except Exception:
        pass
    return None


def load():
    with open(CACHE, encoding="utf-8") as fh:
        return json.load(fh)


def cmd_list(url):
    set_title()
    report(0, G_SCAN + " " + t("scan"))
    buzz("scan")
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
    try:  # guarda la info completa para que `get` no tenga que analizar otra vez
        with open(INFO, "w", encoding="utf-8") as fh:
            json.dump(dict(url=url, t=time.time(), info=yt.YoutubeDL.sanitize_info(info)), fh)
    except Exception:
        try:
            os.remove(INFO)
        except OSError:
            pass
    json.dump(dict(url=url, title=info.get("title", "video"), id=info.get("id", ""), duration=info.get("duration") or 0,
                   items=items, langs=ldata), open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    print("\n".join(lines))
    buzz("ready", True)


def pick(sel):
    m = re.match(r"\s*(\d+)", sel or "")
    if not m:
        fail(t("badsel"))
    return int(m.group(1))


def first_token(s):
    s = (s or "").strip()
    return s.split()[0] if s else ""


def cmd_langs(sel, exclude=""):
    d = load()
    it = d["items"][pick(sel) - 1]
    if it["kind"] == "m" or len(d["langs"]) < 2:
        return
    if exclude and it["kind"] == "a":  # solo audio: un unico idioma, sin adicionales
        return
    skip = first_token(exclude)
    order = sorted(d["langs"].items(), key=lambda kv: (not kv[1]["default"], kv[0]))
    for code, l in order:
        if code == skip:
            continue
        print("%s %s %s %dk%s" % (code, OK if l["ok"] else CONV, l["ext"], l["abr"],
                                  " \u2605" if l["default"] else ""))


def run_ffmpeg(args, out, tmpdir, dur=0):
    buzz("conv")
    prog = os.path.join(tmpdir, "ff_prog.txt")
    cmd = "ffmpeg -y -hide_banner -loglevel error -nostats -progress %s %s" % (q(prog), " ".join(args))

    def frac():
        m = re.findall(r"out_time_us=(\d+)", open(prog).read())
        return min(float(m[-1]) / 1e6 / dur, 1.0) if (m and dur) else None
    run_bg(lambda: os.system(cmd), G_CONV + " " + t("conv"), U_PROCESS, frac)
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        # respaldo: algunas compilaciones de ffmpeg solo funcionan en el hilo principal (sin latido)
        report(U_PROCESS[0], G_CONV + " " + t("conv"), bump=True)
        os.system(cmd)


def q(p): return '"%s"' % p


def cmd_get(sel, main, extras):
    d = load()
    it = d["items"][pick(sel) - 1]
    set_title()
    report(0, G_PROC + " " + t("init"))
    yt = get_ydl()
    url = d["url"]
    title = yt.utils.sanitize_filename(d["title"])[:80].replace('"', "").replace("$", "").replace("`", "") or "video"

    # idiomas (principal primero, luego adicionales sin duplicar)
    langs = []
    for tok in [first_token(main)] + [first_token(x) for x in (extras or "").split(",")]:
        if tok and tok in d["langs"] and tok not in langs:
            langs.append(tok)

    streams = []  # (format_id, ok, kind)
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
                # sin idiomas: mejor audio compatible disponible
                best = None
                for c, l in d["langs"].items():
                    if best is None or (not best["ok"] and l["ok"]):
                        best = l
                if best:
                    streams.append((best["fid"], best["ok"], "a"))
                else:
                    streams.append(("bestaudio[ext=m4a]/bestaudio", True, "a"))

    for old in glob.glob(os.path.join(TMP_DIR, "tmp_*")):
        try:
            if time.time() - os.path.getmtime(old) > 86400:
                shutil.rmtree(old, ignore_errors=True)
        except Exception:
            pass
    tmp = os.path.join(TMP_DIR, "tmp_%d" % int(time.time()))  # ruta absoluta: ffmpeg corre en otro hilo
    os.makedirs(tmp, exist_ok=True)
    files = []
    n = len(streams)

    # Una sola extraccion del video (cada extract_info repite resolver firmas/JS: lento en el iPhone).
    # Si falla, cada stream vuelve al metodo anterior (extract_info por stream).
    def extract_once():
        with yt.YoutubeDL(yopts(skip_download=True)) as y:
            return y.extract_info(url, download=False)
    base = load_info(url)  # reutiliza lo que ya analizo `list`
    if base is None:
        try:
            base = run_bg(extract_once, G_SCAN + " " + t("scan"), U_EXTRACT)
        except Exception:
            base = None

    span = U_DOWNLOAD[1] - U_DOWNLOAD[0]
    buzz("down")
    for i, (fid, ok, kind) in enumerate(streams):
        st = {"frac": 0.0}

        def hook(h, st=st):  # corre en el hilo de trabajo: solo guarda el avance, NO llama a progress
            if h.get("status") == "downloading":
                tot = h.get("total_bytes") or h.get("total_bytes_estimate") or 0
                st["frac"] = ((h.get("downloaded_bytes") or 0) / tot) if tot else st["frac"]
        opts = yopts(format=fid, outtmpl=os.path.join(tmp, "s%d.%%(ext)s" % i),
                     progress_hooks=[hook], noprogress=True)

        def fetch(opts=opts, base=base):
            if base is not None:
                try:
                    with yt.YoutubeDL(opts) as y:
                        return y.process_ie_result(copy.deepcopy(base), download=True)
                except Exception:
                    pass
            with yt.YoutubeDL(opts) as y:
                return y.extract_info(url, download=True)
        lo = U_DOWNLOAD[0] + span * i / n
        hi = U_DOWNLOAD[0] + span * (i + 1) / n
        info = run_bg(fetch, "%s %s %d/%d" % (G_DOWN, t("down"), i + 1, n), (lo, hi), lambda st=st: st["frac"])
        path = (info.get("requested_downloads") or [{}])[0].get("filepath") or (glob.glob(os.path.join(tmp, "s%d.*" % i)) or [None])[0]
        if kind == "v":
            ok = v_ok(info) and (a_ok(info) if a_present(info) else True)
        else:
            ok = a_ok(info)
        files.append((path, ok, kind, info))

    # destino
    out_dir = DOWNLOADS

    report(U_PROCESS[0], G_PROC + " " + t("proc"), bump=True)
    audio_only = it["kind"] == "a"
    out = os.path.join(out_dir, "%s%s.%s" % (title, (" [%s]" % langs[0]) if audio_only and langs else "", "m4a" if audio_only else "mp4"))
    vpath, vok, _, vinfo = files[0]
    converted = False
    conv_parts = []

    if audio_only:
        if vok:
            shutil.copyfile(vpath, out)
        else:
            run_ffmpeg(["-i", q(vpath), "-vn", "-c:a", "aac", "-b:a", "256k", q(out)], out, tmp, d.get("duration") or 0)
            converted = True
    elif it["kind"] == "m":
        if vok:
            shutil.copyfile(vpath, out)
        else:
            run_ffmpeg(["-i", q(vpath), "-c:v", "h264_videotoolbox", "-b:v", "%dk" % min(int(vinfo.get("tbr") or 6000), 20000),
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", q(out)], out, tmp, d.get("duration") or 0)
            converted = True
    else:
        args = ["-i", q(vpath)]
        for p, _, _, _ in files[1:]:
            args += ["-i", q(p)]
        args += ["-map", "0:v:0"]
        for k in range(1, len(files)):
            args += ["-map", "%d:a:0" % k]
        if vok:
            args += ["-c:v", "copy"]
            if has(vinfo.get("vcodec"), ("hvc", "hev")):
                args += ["-tag:v", "hvc1"]
        else:
            args += ["-c:v", "h264_videotoolbox", "-b:v", "%dk" % min(int(vinfo.get("tbr") or 6000), 20000),
                     "-pix_fmt", "yuv420p"]
            converted = True
            conv_parts.append(t("video"))
        for k, (p, aok, _, _) in enumerate(files[1:]):
            if aok:
                args += ["-c:a:%d" % k, "copy"]
            else:
                args += ["-c:a:%d" % k, "aac", "-b:a:%d" % k, "192k"]
                converted = True
                conv_parts.append(t("audio").lower() + " " + langs[k])
        for k, c in enumerate(langs):
            iso = ISO3.get(c.split("-")[0].lower(), c.split("-")[0].lower())
            # iOS reproduce por defecto la pista que coincide con el idioma del sistema (espanol), ignorando "default".
            # Por eso solo el principal lleva idioma; los extras van como 'und' + titulo con el codigo.
            lang_tag = iso if k == 0 else "und"
            args += ["-metadata:s:a:%d" % k, "language=%s" % lang_tag,
                     "-metadata:s:a:%d" % k, "title=%s" % c,
                     "-disposition:a:%d" % k, "default" if k == 0 else "0"]
        args += ["-movflags", "+faststart", q(out)]
        run_ffmpeg(args, out, tmp, d.get('duration') or 0)

    shutil.rmtree(tmp, ignore_errors=True)
    try:
        os.remove(INFO)
    except OSError:
        pass
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        fail(t("nofile"))
    status = (t("converted") + ": " + ", ".join(conv_parts)) if conv_parts else (t("converted") if converted else t("copied"))
    size = "%.1f MB" % (os.path.getsize(out) / 1048576)
    set_title(title)
    finish(" \u00b7 ".join([G_DONE + " " + t("done"), size, status] + (["audio: " + ", ".join(langs)] if langs else [])))
    print("%s %s" % (CONV if converted else OK, status))
    print(out)
    print("%s%s" % (size, (" | audio: " + ", ".join(langs)) if langs else ""))
    buzz("done", True)


def main():
    global LANG
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] in ("-l", "--lang"):
        LANG = "es" if a[1].lower().startswith("es") else "en"
        a = a[2:]
    sys.argv[:] = [sys.argv[0]] + a
    if len(sys.argv) < 3:
        fail(t("usage"))
    c = sys.argv[1]
    try:
        if c == "list": cmd_list(sys.argv[2])
        elif c == "langs": cmd_langs(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
        elif c == "haptic": cmd_haptic(sys.argv[2])
        elif c == "haptics": cmd_haptics(sys.argv[2])
        elif c == "get": cmd_get(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "", sys.argv[4] if len(sys.argv) > 4 else "")
        else:
            fail(t("unknown"))
    except SystemExit:
        raise
    except Exception as e:
        fail(e)


main()
