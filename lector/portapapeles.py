"""Portapapeles del sistema (leer y escribir texto). Solo libreria estandar.

Vive aparte de ``lector.py`` para que el script de los modos del asistente
(``modo_asistente.py``) lo use sin cargar numpy, onnxruntime ni Tk en cada dictado.
``lector.py`` lo importa, asi que ``lector.leer_portapapeles`` sigue existiendo
(``seleccion.py`` lo busca ahi).
"""

import logging
import subprocess
import sys

ES_WINDOWS = sys.platform == "win32"
log = logging.getLogger("lector")


def leer_portapapeles():
    if ES_WINDOWS:
        return _portapapeles_windows()
    # Linux: Wayland (wl-paste) o X11 (xclip / xsel)
    for cmd in (["wl-paste", "--no-newline"],
                ["xclip", "-o", "-selection", "clipboard"],
                ["xsel", "--clipboard", "--output"]):
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=3)
            if r.returncode == 0:
                return r.stdout.decode("utf-8", errors="replace")
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    log.warning("No hay xclip, xsel ni wl-paste para leer el portapapeles")
    return ""


def _portapapeles_windows():
    import ctypes
    import time

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    CF_UNICODETEXT = 13

    # Otra app puede tener el portapapeles abierto un momento: se reintenta hasta 2 s
    for _ in range(40):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        log.warning("Portapapeles ocupado por otra aplicacion")
        return ""
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            formatos, f = [], 0
            while True:
                f = user32.EnumClipboardFormats(f)
                if not f:
                    break
                formatos.append(f)
            log.info("El portapapeles no tiene texto (formatos: %s)", formatos)
            return ""
        p = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p) if p else ""
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def escribir_portapapeles(texto):
    """Deja ``texto`` en el portapapeles (para restaurar lo que había)."""
    if ES_WINDOWS:
        return _escribir_portapapeles_windows(texto)
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
        try:
            r = subprocess.run(cmd, input=texto.encode("utf-8"), capture_output=True, timeout=3)
            if r.returncode == 0:
                return True
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return False


def _escribir_portapapeles_windows(texto):
    import ctypes
    import time

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002

    for _ in range(20):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        datos = (texto or "") + "\0"
        tam = len(datos) * ctypes.sizeof(ctypes.c_wchar)
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, tam)
        if not handle:
            return False
        puntero = kernel32.GlobalLock(handle)
        if not puntero:
            return False
        try:
            ctypes.memmove(puntero, ctypes.create_unicode_buffer(datos), tam)
        finally:
            kernel32.GlobalUnlock(handle)
        user32.EmptyClipboard()
        return bool(user32.SetClipboardData(CF_UNICODETEXT, handle))
    finally:
        user32.CloseClipboard()
