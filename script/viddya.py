# -*- coding: utf-8 -*-
# viddya.py — Viddya: yt-dlp para a-Shell mini (se usa desde el atajo "Viddya")
# Ubicacion: ~/Documents/Viddya/viddya.py  (todo vive en ~/Documents/Viddya/: script, descargas, cache y temporales)
#   Opciones (antes del comando, en cualquier orden; solo valen para esa ejecucion, no se guardan):
#     -l en|es                    idioma de los mensajes
#     --haptic auto|core|system   modo de vibracion (manda sobre haptic_mode de config.json); ej.: viddya.py --haptic system get ...
#   python3 ~/Documents/Viddya/viddya.py list  URL            -> lista de formatos (una linea por opcion)
#   python3 ~/Documents/Viddya/viddya.py langs "<linea>"      -> idiomas de audio disponibles (vacio si no hay varios)
#   python3 ~/Documents/Viddya/viddya.py get "<linea>" "<idioma principal>" "<lin1,lin2,...>"
#   python3 ~/Documents/Viddya/viddya.py haptic all|scan|ready|down|tick|conv|done|error  -> prueba el Taptic Engine
# Carpetas (junto al script, en ~/Documents/Viddya/): Descargas/ (resultado), .cache/ (lista), .tmp/ (temporales)
# Marcas: apple + check = compatible con Apple tal cual (se copia sin recodificar)
#         flecha ↻     = probablemente requiere conversion (ffmpeg + videotoolbox/aac)
# La lista se arma ANTES de bajar, solo con lo que dice yt-dlp, y a veces se equivoca. Por eso, al terminar
# cada descarga se REVISA EL ARCHIVO REAL (contenedor, codecs, formato de pixel) y solo entonces se decide:
# compatible -> se copia | solo cambia el contenedor -> se reempaqueta | no compatible -> se convierte.
# viddya-rev: check13  (el atajo busca esta marca para saber si debe reinstalar el script)
import sys, os, re, json, glob, shutil, time, copy, threading, subprocess, atexit

# Carpeta propia: todo (cache, temporales, descargas) cuelga de la carpeta del script, sin depender del cwd.
BASE = os.path.dirname(os.path.abspath(__file__))
DOWNLOADS = os.path.join(BASE, "Descargas")
CACHE_DIR = os.path.join(BASE, "Cache")
TMP_DIR = os.path.join(BASE, "Temp")
HAP_DIR = os.path.join(BASE, "Haptics")  # patrones .ahap: solo existe mientras la vibracion esta activada
CONFIG = os.path.join(BASE, "config.json")
for _d in (DOWNLOADS, CACHE_DIR, TMP_DIR):
    try:
        os.makedirs(_d, exist_ok=True)
    except OSError:
        pass
try:
    os.chdir(BASE)
except OSError:
    pass

# --- Configuracion (config.json, visible junto al script; se puede editar a mano) --------------
#   haptics  : true/false  vibracion en cada etapa (tambien: viddya.py haptics on|off|toggle|status)
#   haptic_mode : "auto" (Core Haptics y, si falla, haptica de sistema) | "core" (solo Core Haptics, sin respaldo)
#                 | "system" (solo haptica de sistema) -- tambien: viddya.py haptics auto|core|system
#   lang     : "auto" (usa el -l del atajo) | "en" | "es"
#   keep_hdr : true = conserva 10 bits y HDR al convertir | false = convierte siempre a 8 bits (sin tone mapping)
# Si el archivo falta, esta danado o le faltan claves, se usan los valores por defecto y se reescribe completo.
CFG_DEFAULT = {"haptics": True, "haptic_mode": "auto", "lang": "auto", "keep_hdr": True}
CFG = dict(CFG_DEFAULT)


def cfg_valid(k, v):
    if k == "lang":
        return v in ("auto", "en", "es")
    if k == "haptic_mode":
        return v in ("auto", "core", "system")
    return isinstance(v, bool)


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
    for k, d in CFG_DEFAULT.items():
        CFG[k] = raw[k] if (k in raw and cfg_valid(k, raw[k])) else d
    if raw != CFG:
        cfg_save()


cfg_load()

# Marcas: manzana mordida (U+F8FF) + check = compatible; flecha = conversion.
OK = "\uf8ff\u2714\ufe0e"
CONV = "\u21bb"
CACHE = os.path.join(CACHE_DIR, "Viddya_cache.json")
INFO = os.path.join(CACHE_DIR, "Viddya_info.json")  # info completa de yt-dlp que dejo `list` para reutilizarla en `get`
INFO_MAX_AGE = 600  # segundos; pasado ese tiempo los enlaces pueden haber caducado y se vuelve a analizar

# --- Idioma de los mensajes (el atajo lo pasa con -l en|es; por defecto ingles) ---------------
LANG = "en"
MODE_OVERRIDE = None  # --haptic auto|core|system del atajo: manda sobre config.json solo en esta ejecucion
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
    "usage":  ("usage: viddya.py [-l en|es] [--haptic auto|core|system] list URL | langs SEL | get SEL [MAIN] [EXTRAS]",
               "uso: viddya.py [-l en|es] [--haptic auto|core|system] list URL | langs SEL | get SEL [PRINCIPAL] [EXTRAS]"),
    "unknown": ("unknown command", "comando desconocido"),
    "converted": ("converted", "convertido"),
    "inst":   ("Installing", "Instalando"),
    "instfail": ("could not install", "no se pudo instalar"),
    "copied": ("copied without re-encoding", "copiado sin recodificar"),
    "remuxed": ("repackaged without re-encoding", "reempaquetado sin recodificar"),
    "check":  ("Checking file", "Revisando archivo"),
    "checked": ("checked", "revisado"),
    "already": ("already compatible", "ya era compatible"),
    "kept":   ("conversion failed, original kept", "no se pudo convertir, se conservo el original"),
    "convfail": ("could not convert; files kept in", "no se pudo convertir; archivos conservados en"),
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
# 1) Core Haptics (ctypes + patrones AHAP propios (definidos en este script y guardados en Haptics/ mientras esten activados), motor en modo "solo haptica":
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
    # tick: un solo golpe seco y corto al terminar cada pista descargada (1/n, 2/n...)
    tick=[("t", 0, .70, .90)],
    # conv: dos engranajes, de menos a mas
    conv=[("t", 0, .66, .56), ("t", .066, .92, .78)],
    # done: toque + golpe pleno + "floracion" que se desvanece mientras la nitidez baja
    done=[("t", 0, .62, .56), ("t", .115, 1.0, .86),
          ("c", .121, .170, .50, .20, [(0, 1), (.065, .55), (.170, 0)], [(0, .25), (.170, -.20)])],
    # error: tres golpes descendentes y un "thud" grave y pesado
    error=[("t", 0, .86, .78), ("t", .075, .80, .70), ("t", .155, .76, .60), ("t", .260, 1.0, .28),
           ("c", .262, .120, 1.0, .12, [(0, 1), (.120, 0)])],
)
# Respaldo (cuando Core Haptics no arranca, p. ej. con el script corriendo en segundo plano desde un atajo):
# haptica de sistema por AudioServices. Con solo tres golpes de sistema los patrones AHAP no se pueden
# imitar, asi que cada etapa se distingue por CANTIDAD de golpes, su fuerza y una vibracion larga final.
#   1519 = suave | 1520 = fuerte | 1521 = triple seco ("nope") | 4095 = vibracion larga (~0.4 s)
# [(segundos desde el inicio, id)]; separados 0.12 s para que el sistema no los funda en uno.
FALLBACK = dict(
    scan=[(0, 1519), (.12, 1519)],                    # dos suaves
    ready=[(0, 1519), (.12, 1520)],                   # suave + fuerte
    down=[(0, 1520)],                                 # uno fuerte
    tick=[(0, 1519)],                                 # uno suave
    conv=[(0, 1519), (.12, 1519), (.24, 1519)],       # tres suaves
    done=[(0, 1519), (.12, 1520), (.30, 4095)],       # suave + fuerte + vibracion larga
    error=[(0, 1521), (.20, 4095)],                   # triple seco + vibracion larga
)
FB_LONG = .45  # lo que dura el id 4095


def _fb_dur(kind):
    tm, hid = FALLBACK[kind][-1]
    return tm + (FB_LONG if hid == 4095 else .06)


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


def _sysinfo():
    """(estado de la app, modo de bajo consumo) como texto, para diagnosticar. Nunca lanza excepcion.
    estado: active | inactive | background | ? (si el proceso no expone UIApplication, p. ej. dentro de una extension)."""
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
                low = "si" if send(c.c_bool)(pi, sel("isLowPowerModeEnabled")) else "no"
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
        if not has(cls, "capabilitiesForHardware"):
            raise OSError("CHHapticEngine sin capabilitiesForHardware")
        caps = send(c.c_void_p)(cls, sel("capabilitiesForHardware"))
        if not caps or not has(caps, "supportsHaptics"):
            raise OSError("CHHapticEngine sin supportsHaptics")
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
        _hc.update(c=c, send=send, sel=sel, has=has, eng=eng, done=set())
    except Exception as e:
        _hc["why"] = str(e) or type(e).__name__
        raise
    return _hc


def _engine_close():
    """Para y libera el motor. a-Shell corre python3 dentro del mismo proceso de la app: si el motor
    queda vivo, la siguiente ejecucion en la misma terminal no consigue crear/arrancar otro."""
    eng = _hc.pop("eng", None)
    if not eng:
        return
    try:
        c, send, sel, has = _hc["c"], _hc["send"], _hc["sel"], _hc["has"]
        if has(eng, "stopWithCompletionHandler:"):
            send(None, c.c_void_p)(eng, sel("stopWithCompletionHandler:"), None)
        send(None)(eng, sel("release"))
    except Exception:
        pass


atexit.register(_engine_close)


def hap_files():
    """{ruta: contenido} de los patrones, generados desde AHAP_DEF."""
    return {os.path.join(HAP_DIR, k + ".ahap"): json.dumps(_ahap(k), indent=1) for k in AHAP_DEF}


def hap_sync():
    """Vibracion activada: deja los patrones en Haptics/ (los escribe si faltan o cambiaron). Desactivada: borra la carpeta."""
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
    """Texto de un NSError (localizedDescription) o "" si no hay error. Nunca lanza excepcion."""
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
    """Toca el patron leyendo Haptics/<kind>.ahap (si falta lo crea)."""
    path = os.path.join(HAP_DIR, kind + ".ahap")
    if kind not in h["done"]:
        if not os.path.exists(path):
            os.makedirs(HAP_DIR, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(_ahap(kind), indent=1))
        h["done"].add(kind)
    c, send, sel, eng = h["c"], h["send"], h["sel"], h["eng"]
    if not (h["has"](eng, "startAndReturnError:") and h["has"](eng, "playPatternFromURL:error:")):
        _hc["last"] = "archivo: el motor no tiene startAndReturnError:/playPatternFromURL:error:"
        return False
    cf = _cf()
    raw = path.encode("utf-8")
    url = cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), 0)
    try:
        err = c.c_void_p(0)
        ok = send(c.c_bool, c.POINTER(c.c_void_p))(eng, sel("startAndReturnError:"), c.byref(err))
        ok2 = bool(ok and send(c.c_bool, c.c_void_p, c.POINTER(c.c_void_p))(
            eng, sel("playPatternFromURL:error:"), url, c.byref(err)))
        _hc["last"] = "archivo: start=%s play=%s" % (bool(ok), ok2)
        if not ok2:
            e = _nserr(h, err)
            if e:
                _hc["last"] += " error=" + e
        return ok2
    finally:
        cf.CFRelease(url)


def haptic(kind, force=False):
    """Toca el patron de `kind` en el Taptic Engine. True si Core Haptics lo acepto.
    force=True (modo "core") ignora la pausa tras un fallo y lo intenta siempre."""
    if not force and _hc.get("skip", 0) > time.time():  # fallo hace poco (p. ej. en segundo plano): directo al respaldo
        return False
    for _ in range(2):  # 2.o intento con un motor nuevo si el sistema paro el anterior
        try:
            h = _engine()
            if _play_file(h, kind):
                return True
            _engine_close()  # motor parado (p. ej. app suspendida): se libera y se recrea
        except Exception:
            return False
    _hc["skip"] = time.time() + 15  # se vuelve a intentar Core Haptics pasados 15 s (el fallo puede ser pasajero)
    return False


def buzz(kind, wait=False, force=False):
    """Vibra con el patron de `kind` (nunca suena). wait=True espera a que termine.
    Devuelve "taptic", "sistema" o None. No hace nada si la vibracion esta desactivada
    (config.json: haptics), salvo force=True. Es opcional: si algo falla, el script sigue."""
    if not force and not CFG["haptics"]:
        return None
    used, spent = None, 0.0
    mode = MODE_OVERRIDE or CFG["haptic_mode"]  # auto | core (sin respaldo) | system (sin Core Haptics)
    if mode != "system" and haptic(kind, mode == "core"):
        used = "taptic"
    elif mode != "core":  # respaldo: haptica de sistema
        try:
            at = _at()
            t0 = time.time()
            for tm, hid in FALLBACK[kind]:
                wait_s = tm - (time.time() - t0)
                if wait_s > 0:
                    time.sleep(wait_s)
                at.AudioServicesPlaySystemSound(hid)
            spent = time.time() - t0
            used = "sistema"
        except Exception:
            pass
    if wait and used:
        time.sleep(max(0.0, (_dur(kind) + .03 if used == "taptic" else _fb_dur(kind)) - spent))
    return used


def cmd_haptic(which):
    """Prueba los patrones: `haptic all` o `haptic scan|ready|down|conv|done|error`."""
    kinds = list(AHAP_DEF) if which == "all" else [which]
    names = {"taptic": "Taptic Engine (Core Haptics)", "sistema": "haptica de sistema (respaldo)"}
    st, low = _sysinfo()
    print("app: %s | bajo consumo: %s" % (st, low))
    for k in kinds:
        if k not in AHAP_DEF:
            fail(t("unknown"))
        _hc.pop("skip", None)  # en la prueba cada patron intenta Core Haptics de nuevo
        print("%-6s %s  [%s]" % (k, names.get(buzz(k, True, True), "SIN vibracion"), _hc.get("last", "")))
        time.sleep(.5)
    if _hc.get("why"):
        print("Core Haptics: " + _hc["why"])
    _engine_close()  # libera el motor para que la siguiente ejecucion en esta terminal funcione
    if not CFG["haptics"]:
        shutil.rmtree(HAP_DIR, ignore_errors=True)  # desactivada: no se dejan archivos


HAP_OPTIONS = ("auto", "core", "system", "off")  # opciones del menu Haptics del atajo


def cmd_haptics(which):
    """Vibracion: `haptics list|status|on|off|toggle|auto|core|system` (se guarda en config.json).
    list = opciones disponibles, una por linea (las usa el menu Haptics del atajo)."""
    if which == "list":
        print("\n".join(HAP_OPTIONS))
        return
    if which in ("on", "off", "toggle"):
        CFG["haptics"] = (which == "on") or (which == "toggle" and not CFG["haptics"])
        cfg_save()
        hap_sync()
    elif which in ("auto", "core", "system"):
        CFG["haptic_mode"] = which
        CFG["haptics"] = True  # elegir un modo tambien activa la vibracion
        cfg_save()
        hap_sync()
    elif which != "status":
        fail(t("unknown"))
    print("Haptics: %s | mode: %s" % ("ON" if CFG["haptics"] else "OFF", MODE_OVERRIDE or CFG["haptic_mode"]))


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


def run_bg(fn, label, span=(0, 0), frac_fn=None, every=1.5, on_beat=None):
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
    lab = lambda: label() if callable(label) else label  # la etiqueta puede cambiar (pista 1/n, 2/n...)
    report(lo, lab(), bump=True)
    while t.is_alive():
        t.join(every)
        if on_beat:
            try:
                on_beat()  # hilo principal: vibraciones, etc.
            except Exception:
                pass
        if not t.is_alive():  # termino: no se hace un reporte mas (cada `progress` es una llamada lenta)
            break
        fr = None
        try:
            fr = frac_fn() if frac_fn else None
        except Exception:
            fr = None
        target = lo + (hi - lo) * max(0.0, min(1.0, fr or 0.0))
        report(target, "%s %s %s" % (lab(), G_TIME, mmss(time.time() - t0)), bump=True)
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


# --- Revision del archivo REAL ya descargado ----------------------------------------------------
# Cada archivo se describe como dict(fmt, box, v, a, bad, src):
#   (ademas: bits = profundidad de color, trc = transferencia HDR "smpte2084"/"arib-std-b67" o "", kbps = bitrate del video)
#   fmt = contenedor ("mp4", "mp3", "mpegts", "matroska,webm"...), box = True si ya es mp4/m4a/mov de verdad,
#   v / a = codec de video / audio ("" si no hay, "?" si no se sabe), bad = video con formato de pixel que
#   iOS no reproduce (H.264 de 10 bits, 4:2:2, 4:4:4...), retag = HEVC con etiqueta hev1 (iOS exige hvc1),
#   src = "file" (leido del archivo) o "meta" (yt-dlp).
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
        return False                       # sin conservar HDR/10 bits: se convierte a 8 bits
    return x["v"] in V_GOOD and not x["bad"]


def a_good(x, need=False):
    """need=True: el archivo debe traer audio (sin audio no es valido); si no, 'sin audio' no hay nada que convertir."""
    return (x["a"] in A_GOOD) if (x["a"] or need) else True


def _boxes(f, a, b):
    """Cajas ISO-BMFF (mp4/m4a/mov) entre los bytes a y b: (tipo, inicio de datos, fin)."""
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
    """True si el archivo EMPIEZA como un mp4/mov (un .mp4 de HLS puede ser en realidad MPEG-TS)."""
    try:
        with open(path, "rb") as f:
            return f.read(8)[4:] in (b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide")
    except OSError:
        return False


def _esds_oti(b):
    """objectTypeIndication del descriptor esds (0x40 = AAC, 0x69/0x6B = MP3). None si no se puede leer."""
    try:
        i = 4                          # version + flags
        if b[i] != 3:
            return None
        i += 1
        while b[i] & 128:              # longitud variable del descriptor
            i += 1
        i += 1
        fl = b[i + 2]                  # ES_ID (2 bytes) + flags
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
    """Salida (stdout+stderr) de un comando; subprocess y, si no se puede lanzar (comandos internos de a-Shell),
    os.system redirigido a un archivo. None si falla."""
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
    """Lectura principal: `ffprobe -of json` (codec, formato de pixel, etiqueta, HDR y bitrate exactos). None si no hay ffprobe."""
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
            try:
                r["kbps"] = int(round(int(st.get("bit_rate")) / 1000.0))
            except (TypeError, ValueError):
                pass
        elif kind == "audio" and not r["a"]:
            r["a"] = norm(name, A_NAMES)
    return r if (r["v"] or r["a"]) else None


def probe_mp4(path):
    """Lee las cajas del mp4/m4a/mov real (sin ffmpeg ni procesos). None si no es ISO-BMFF o no se pudo leer."""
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
                kind = f.read(4)                     # vide / soun
                f.seek(d[0] + 12)                    # 1.a entrada del stsd: su tipo = el codec
                fcc = f.read(4).decode("latin-1")
                data = f.read(4096)                  # resto de la entrada (avcC / hvcC / esds)
                if kind == b"vide" and not r["v"]:
                    r["v"] = norm(fcc, V_NAMES)
                    r["retag"] = fcc == "hev1"
                    i = data.find(b"avcC")
                    if i >= 0 and r["v"] == "h264":  # perfil High 10 / 4:2:2 / 4:4:4: iOS no los reproduce
                        r["bad"] = data[i + 5] in (110, 122, 244, 44)
                        r["bits"] = 10 if data[i + 5] == 110 else 8
                    i = data.find(b"colr")
                    if i >= 0 and data[i + 4:i + 8] == b"nclx":  # transferencia: 16 = PQ (HDR10), 18 = HLG
                        r["trc"] = {16: "smpte2084", 18: "arib-std-b67"}.get(int.from_bytes(data[i + 10:i + 12], "big"), "")
                    i = data.find(b"hvcC")
                    if i >= 0 and r["v"] == "hevc":  # solo 4:2:0 de hasta 10 bits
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
    """Respaldo para mkv/ts/webm/mp3...: `ffmpeg -i` lista los flujos en stderr; se redirige a un archivo y se lee."""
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
        if "Stream #" not in ln or "attached pic" in ln:   # las portadas (mjpeg/png) no son video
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
            kb = re.search(r",\s*(\d+)\s*kb/s", ln)
            r["kbps"] = int(kb.group(1)) if kb else None
            tag = re.search(r"\((\w{4}) / 0x", ln)
            r["retag"] = r["v"] == "hevc" and bool(tag) and tag.group(1) == "hev1"
        elif ma and not r["a"]:
            r["a"] = norm(ma.group(1), A_NAMES)
    return r if (r["v"] or r["a"]) else None


def meta_desc(path, info):
    """Ultimo recurso (no se pudo leer el archivo): lo que dijo yt-dlp. Lo desconocido cuenta como 'no compatible'."""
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
    """Que es REALMENTE el archivo descargado."""
    if path and os.path.exists(path):
        return probe_ffprobe(path, tmp) or probe_mp4(path) or probe_ffmpeg(path, tmp) or meta_desc(path, info)
    return meta_desc(path or "", info)


HDR_TAGS = {"smpte2084": ("bt2020", "smpte2084", "bt2020nc"), "arib-std-b67": ("bt2020", "arib-std-b67", "bt2020nc")}
_ENC = {}


def ffmpeg_encoders(tmp):
    """Codificadores que trae ESTE ffmpeg (una sola lectura). Vacio si no se pudo leer (entonces se prueban todos)."""
    if "have" not in _ENC:
        have = set()
        for ln in (run_capture(["ffmpeg", "-hide_banner", "-encoders"], tmp) or "").splitlines():
            p = ln.split()
            if len(p) >= 2 and p[0][:1] in "VAS" and "." in p[0]:
                have.add(p[1])
        _ENC["have"] = have
    return _ENC["have"]


def video_attempts(x, info, size, dur, tmp):
    """Lista de opciones de video a probar en orden (solo codificadores de este ffmpeg). Conserva 10 bits y HDR (etiquetas BT.2020):
    HEVC VideoToolbox -> x265 -> kvazaar (solo 8 bits) -> x264 -> H.264 VideoToolbox (estos dos no para HDR ni 10 bits)."""
    ob = 10 if (x.get("bits", 8) > 8 and CFG["keep_hdr"]) else 8   # Apple reproduce HEVC hasta 10 bits
    pix = "yuv420p10le" if ob == 10 else "yuv420p"
    kb = x.get("kbps") or info.get("tbr") or (size * 8 / 1000.0 / dur if size and dur else 4000)
    kb = int(min(30000, max(500, kb)))
    hdr = HDR_TAGS.get(x.get("trc") or "") if CFG["keep_hdr"] else None
    tags, xp = [], []
    if not CFG["keep_hdr"] and x.get("trc"):                      # origen HDR a 8 bits: se etiqueta como SDR para que no quede mal marcado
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
    if not CFG["keep_hdr"]:                                      # solo 8 bits: H.264 primero (el mas compatible)
        sets = [("h264_videotoolbox", h264vt), ("libx264", x264), ("hevc_videotoolbox", vt), ("libx265", x265), ("libkvazaar", kvz)]
    else:
        sets = [("hevc_videotoolbox", vt), ("libx265", x265)]
        if ob == 8:
            sets.append(("libkvazaar", kvz))
        if not hdr and ob == 8:                                  # HDR o 10 bits a 8 bits sin tone mapping se veria apagado
            sets += [("libx264", x264), ("h264_videotoolbox", h264vt)]
    have = ffmpeg_encoders(tmp)
    return [o for n, o in sets if not have or n in have] or [o for n, o in sets]


def vargs(x, vo):
    """Opciones de video: vo=None -> copiar el flujo tal cual (ya compatible); si no, las del codificador elegido."""
    if vo is None:
        return ["-c:v", "copy"] + (["-tag:v", "hvc1"] if x["v"] == "hevc" else [])  # iOS exige hvc1 para HEVC
    return vo


def aenc_args(k, copy_it):
    """Audio de la pista k (None = sin indice, para archivos con el audio ya incluido)."""
    c, b = ("-c:a", "-b:a") if k is None else ("-c:a:%d" % k, "-b:a:%d" % k)
    return [c, "copy"] if copy_it else [c, "aac", b, "192k"]


def lang_meta(langs):
    args = []
    for k, c in enumerate(langs):
        iso = ISO3.get(c.split("-")[0].lower(), c.split("-")[0].lower())
        # iOS reproduce por defecto la pista que coincide con el idioma del sistema (espanol), ignorando "default".
        # Por eso solo el principal lleva idioma; los extras van como 'und' + titulo con el codigo.
        args += ["-metadata:s:a:%d" % k, "language=%s" % (iso if k == 0 else "und"),
                 "-metadata:s:a:%d" % k, "title=%s" % c, "-disposition:a:%d" % k, "default" if k == 0 else "0"]
    return args


def run_plans(plans, out, tmp, dur):
    """Prueba cada plan de ffmpeg (args, partes recodificadas) hasta que uno genere el archivo. None si ninguno."""
    for args, parts in plans:
        run_ffmpeg(args, out, tmp, dur)
        if os.path.exists(out) and os.path.getsize(out) > 0:
            return parts
        try:
            os.remove(out)
        except OSError:
            pass
    return None


def assemble(it, files, langs, title, tmp, dur):
    """Revisa los archivos YA DESCARGADOS y deja el resultado en Descargas/.
    Compatible de verdad -> copia | solo cambia el contenedor -> reempaqueta | no compatible -> convierte.
    files = [(ruta, tipo, info)]. Devuelve (salida, como, partes, revisado); como = copy | remux | conv | kept | failed.
    Si falla la conversion: con un solo archivo se conserva el original (kept); con varios no se borra nada (failed)."""
    report(U_DOWNLOAD[1], G_SCAN + " " + t("check"), bump=True)
    ds = [describe(p, i, tmp) for p, _, i in files]
    checked = all(x["src"] == "file" for x in ds)
    report(U_PROCESS[0], G_PROC + " " + t("proc"), bump=True)
    x, info0, src0 = ds[0], files[0][2], q(files[0][0])
    audio_only = it["kind"] == "a"
    out = os.path.join(DOWNLOADS, "%s%s.%s" % (title, (" [%s]" % langs[0]) if audio_only and langs else "", "m4a" if audio_only else "mp4"))
    plans = None  # None = el archivo ya es compatible: solo se copia

    def att():
        try:
            size = os.path.getsize(files[0][0])
        except OSError:
            size = 0
        return video_attempts(x, info0, size, dur, tmp)

    if audio_only:
        good = a_good(x, True)
        if good and x["fmt"] == "mp3":       # mp3 suelto: compatible tal cual, se conserva como .mp3 (no como .m4a falso)
            out = out[:-3] + "mp3"
        elif not (good and x["box"]):
            conv = (["-i", src0, "-vn", "-c:a", "aac", "-b:a", "256k", q(out)], [t("audio").lower()])
            remux = (["-i", src0, "-vn", "-c:a", "copy"] + ([] if x["a"] in ("aac", "alac") else ["-f", "mp4"]) + [q(out)], [])
            plans = ([remux] if good else []) + [conv]
    elif it["kind"] == "m":
        vg, ag = v_good(x), a_good(x)
        if not (vg and ag and x["box"] and not x["retag"]):
            def plan(vo, a):
                return (["-i", src0] + vargs(x, vo) + aenc_args(None, a) + ["-movflags", "+faststart", q(out)],
                        ([] if vo is None else [t("video")]) + ([] if a else [t("audio").lower()]))

            def gen_m():
                for vo in ([None] if vg else att()):
                    yield plan(vo, ag)
                if vg or ag:                 # ultimo recurso: recodificar todo
                    for vo in att():
                        yield plan(vo, False)
            plans = gen_m()
    else:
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
            return args + lang_meta(langs) + ["-movflags", "+faststart", q(out)], parts

        def gen_v():
            # siempre pasa por ffmpeg (hay que juntar video y audio), pero solo recodifica lo que no es compatible
            for vo in ([None] if vg else att()):
                yield plan(vo, ags)
            if vg or any(ags):               # ultimo recurso: recodificar todo
                for vo in att():
                    yield plan(vo, [False] * len(ags))
        plans = gen_v()

    if plans is None:
        shutil.copyfile(files[0][0], out)
        return out, "copy", [], checked
    parts = run_plans(plans, out, tmp, dur)
    if parts is None:
        if len(files) == 1:                  # una sola pista: se entrega el original tal cual
            keep = os.path.splitext(out)[0] + os.path.splitext(files[0][0])[1]
            shutil.copyfile(files[0][0], keep)
            return keep, "kept", [], checked
        return out, "failed", [], checked
    return out, ("conv" if parts else "remux"), parts, checked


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

    buzz("down")
    st = {"i": 0, "frac": 0.0, "ticked": 0}

    def download_all():
        # Todas las pistas se bajan una tras otra en este mismo hilo: no se espera al contador del
        # hilo principal entre pistas y no se revisa nada. La revision va despues (assemble).
        for i, (fid, ok, kind) in enumerate(streams):
            st["i"], st["frac"] = i, 0.0

            def hook(h):  # solo guarda el avance, NO llama a progress
                if h.get("status") == "downloading":
                    tot = h.get("total_bytes") or h.get("total_bytes_estimate") or 0
                    st["frac"] = ((h.get("downloaded_bytes") or 0) / tot) if tot else st["frac"]
            opts = yopts(format=fid, outtmpl=os.path.join(tmp, "s%d.%%(ext)s" % i),
                         progress_hooks=[hook], noprogress=True)
            info = None
            if base is not None:
                try:
                    with yt.YoutubeDL(opts) as y:
                        info = y.process_ie_result(copy.deepcopy(base), download=True)
                except Exception:
                    info = None
            if info is None:
                with yt.YoutubeDL(opts) as y:
                    info = y.extract_info(url, download=True)
            path = (info.get("requested_downloads") or [{}])[0].get("filepath") or (glob.glob(os.path.join(tmp, "s%d.*" % i)) or [None])[0]
            files.append((path, kind, info))

    def beat():  # hilo principal: un tic por cada pista terminada (1/n, 2/n...)
        while st["ticked"] < len(files):
            st["ticked"] += 1
            buzz("tick")
            if st["ticked"] < len(files):
                time.sleep(.12)  # varios tics seguidos: separados para que no se sientan como uno

    run_bg(download_all, lambda: "%s %s %d/%d" % (G_DOWN, t("down"), min(st["i"] + 1, n), n),
           U_DOWNLOAD, lambda: (st["i"] + st["frac"]) / n, on_beat=beat)
    beat()

    # Al terminar la descarga se revisa el archivo REAL y se decide: copiar / reempaquetar / convertir
    out, how, conv_parts, checked = assemble(it, files, langs, title, tmp, d.get("duration") or 0)
    converted = how == "conv"

    if how == "failed":                      # no se borra nada: las pistas descargadas quedan en tmp
        fail("%s %s" % (t("convfail"), tmp))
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
    if checked and how != "kept":  # si la lista decia "requiere conversion" pero el archivo real ya era compatible, se avisa
        status = (t("already") if (not it["ok"] and not converted) else t("checked")) + " \u00b7 " + status
    size = "%.1f MB" % (os.path.getsize(out) / 1048576)
    set_title(title)
    finish(" \u00b7 ".join([G_DONE + " " + t("done"), size, status] + (["audio: " + ", ".join(langs)] if langs else [])))
    print("%s %s" % ("\u26a0\ufe0e" if how == "kept" else (CONV if converted else OK), status))
    print(out)
    print("%s%s" % (size, (" | audio: " + ", ".join(langs)) if langs else ""))
    buzz("done", True)


def main():
    global LANG, MODE_OVERRIDE
    a = sys.argv[1:]
    while len(a) >= 2 and a[0] in ("-l", "--lang", "--haptic"):  # opciones del atajo, en cualquier orden
        if a[0] == "--haptic":
            if a[1].lower() in ("auto", "core", "system"):
                MODE_OVERRIDE = a[1].lower()
        else:
            LANG = "es" if a[1].lower().startswith("es") else "en"
        a = a[2:]
    if CFG["lang"] in ("en", "es"):
        LANG = CFG["lang"]
    hap_sync()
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
