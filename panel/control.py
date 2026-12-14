"""Control de Handy, Ollama y del proceso del lector (spec 07, R5).

Nada de aqui lanza excepciones hacia la UI: todo devuelve ``Resultado(ok, mensaje)``
o un valor neutro (lista vacia, False) si algo no esta disponible. Los comandos
externos van con timeout y las acciones lentas se llaman desde hilos del panel.
"""

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    from . import estado
except ImportError:  # ejecutado como script suelto desde panel/
    import estado

# modos.py vive en lector/ (lo comparten el panel, el lector y modo_asistente.py); se anade al final
# de sys.path para no tapar nada del panel. Misma disposicion instalada y en el repo.
_LECTOR = Path(__file__).resolve().parent.parent / "lector"
if str(_LECTOR) not in sys.path:
    sys.path.append(str(_LECTOR))
import modos  # noqa: E402

log = logging.getLogger("panel.control")

ES_WINDOWS = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008

# Solo pruebas/simulacion: las acciones reales sobre Handy/Ollama/lector no se ejecutan
SIMULAR = False

_pid_lector = None  # PID arrancado por este panel (atajo barato para apagarlo)


class Resultado:
    def __init__(self, ok, mensaje=""):
        self.ok = bool(ok)
        self.mensaje = mensaje

    def __bool__(self):
        return self.ok

    def __repr__(self):
        return f"Resultado(ok={self.ok!r}, mensaje={self.mensaje!r})"


def _banderas():
    return CREATE_NO_WINDOW if ES_WINDOWS else 0


def _run(cmd, timeout=10, **kw):
    """subprocess.run sin ventana y sin excepciones: CompletedProcess o None."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                              timeout=timeout, creationflags=_banderas(),
                              stdin=subprocess.DEVNULL, **kw)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("No se pudo ejecutar %s: %s", cmd, e)
        return None


def _popen(cmd, cwd=None):
    """Proceso desacoplado (sigue vivo si se cierra el panel)."""
    return subprocess.Popen(
        cmd, cwd=str(cwd) if cwd else None,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=(DETACHED_PROCESS | CREATE_NO_WINDOW) if ES_WINDOWS else 0,
        close_fds=True,
        start_new_session=not ES_WINDOWS,
    )


# --- Handy (el panel solo cambia el modelo del resumen) ---

def gpu_disponible():
    """True si hay una GPU NVIDIA que responda (para recomendar XTTS o Piper)."""
    if SIMULAR:
        return True
    try:
        exe = shutil.which("nvidia-smi")
        if not exe and ES_WINDOWS:
            exe = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe")
        if not exe:
            return False
        r = _run([exe, "-L"], timeout=8)
        return bool(r and r.returncode == 0 and "GPU" in (r.stdout or "").upper())
    except Exception:
        log.exception("No se pudo comprobar la GPU")
        return False


def handy_en_marcha():
    if SIMULAR:
        return False
    try:
        if ES_WINDOWS:
            r = _run(["tasklist", "/FI", "IMAGENAME eq handy.exe", "/NH"], timeout=8)
            return bool(r and r.returncode == 0 and "handy.exe" in r.stdout.lower())
        r = _run(["pgrep", "-x", "handy"], timeout=5)
        return bool(r and r.returncode == 0 and r.stdout.strip())
    except Exception:
        log.exception("No se pudo comprobar si Handy esta en marcha")
        return False


# --- Ollama: modelos y modelo del resumen ---

RECOMENDADOS_RESUMEN = {
    "gemma4:e4b": "★ el que usas: rápido, cabe en la GPU y resume bien.",
    "qwen3:4b-instruct": "★ ligero y bueno para resumir textos largos.",
    "phi4-mini:latest": "★ muy rápido para resúmenes cortos.",
    "qwen2.5:3b-instruct": "★ pequeño; resúmenes sencillos.",
}


def nota_modelo_resumen(nombre, mb=0):
    """Frase corta para la lista: recomendación o aviso por tamaño."""
    if nombre in RECOMENDADOS_RESUMEN:
        return RECOMENDADOS_RESUMEN[nombre]
    if mb >= 4500:
        return "⚠ grande: con el lector en la GPU puede no caber y tardar más."
    return ""


_CACHE_MODELOS = {"cuando": 0.0, "lista": []}


def modelos_ollama(recargar=False):
    """Modelos instalados en Ollama: [{"nombre", "mb", "nota"}]. Cachea 10 s."""
    if SIMULAR:
        return []
    ahora = time.monotonic()
    if not recargar and (ahora - _CACHE_MODELOS["cuando"]) < 10:
        return [dict(m) for m in _CACHE_MODELOS["lista"]]
    exe = _ollama_exe()
    if exe is None:
        return []
    try:
        r = _run([str(exe), "list"], timeout=15)
        modelos = []
        for linea in (r.stdout or "").splitlines()[1:]:
            partes = linea.split()
            if len(partes) < 3 or not partes[0]:
                continue
            nombre = partes[0]
            mb = 0
            try:
                if len(partes) > 3 and partes[2].upper() == "GB":
                    mb = int(float(partes[1]) * 1024)
                elif len(partes) > 3 and partes[2].upper() == "MB":
                    mb = int(float(partes[1]))
                elif "GB" in linea:
                    mb = int(float(linea.split("GB")[0].split()[-1]) * 1024)
                elif "MB" in linea:
                    mb = int(float(linea.split("MB")[0].split()[-1]))
            except (ValueError, IndexError):
                mb = 0
            modelos.append({"nombre": nombre, "mb": mb,
                            "nota": nota_modelo_resumen(nombre, mb)})
        _CACHE_MODELOS.update(cuando=ahora, lista=modelos)
        return [dict(m) for m in modelos]
    except Exception:
        log.exception("No se pudo listar los modelos de Ollama")
        return []


def _handy_exe():
    cfg = estado.cargar_panel_json()
    candidatos = [cfg.get("handy_exe") or ""]
    if ES_WINDOWS:
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        candidatos.append(str(Path(local) / "Handy" / "handy.exe"))
        candidatos.append(shutil.which("handy") or "")
    else:
        candidatos.append(shutil.which("handy") or "")
    for ruta in candidatos:
        if ruta and Path(ruta).is_file():
            return Path(ruta)
    return None


def _ollama_exe():
    cfg = estado.cargar_panel_json()
    candidatos = [cfg.get("ollama_exe") or ""]
    if ES_WINDOWS:
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        candidatos.append(str(Path(local) / "Programs" / "Ollama" / "ollama.exe"))
    candidatos.append(shutil.which("ollama") or "")
    for ruta in candidatos:
        if ruta and Path(ruta).is_file():
            return Path(ruta)
    return None


def parar_handy():
    """Cierra Handy (WM_CLOSE y, si no se va, forzado). Devuelve Resultado."""
    if SIMULAR:
        return Resultado(True, "Handy cerrado (simulado)")
    if not handy_en_marcha():
        return Resultado(True, "Handy ya estaba cerrado")
    try:
        if ES_WINDOWS:
            _run(["taskkill", "/IM", "handy.exe"], timeout=8)
        else:
            _run(["pkill", "-x", "handy"], timeout=5)
        limite = time.monotonic() + 5
        while time.monotonic() < limite:
            if not handy_en_marcha():
                return Resultado(True, "Handy cerrado")
            time.sleep(0.25)
        if ES_WINDOWS:
            _run(["taskkill", "/F", "/IM", "handy.exe"], timeout=8)
        else:
            _run(["pkill", "-9", "-x", "handy"], timeout=5)
        time.sleep(0.5)
        if handy_en_marcha():
            return Resultado(False, "No consigo cerrar Handy")
        return Resultado(True, "Handy cerrado (forzado)")
    except Exception as e:
        log.exception("Error cerrando Handy")
        return Resultado(False, f"No se pudo cerrar Handy: {e}")


def arrancar_handy():
    if SIMULAR:
        return Resultado(True, "Handy abierto (simulado)")
    if handy_en_marcha():
        return Resultado(True, "Handy ya estaba abierto")
    exe = _handy_exe()
    if exe is None:
        return Resultado(False, "No encuentro Handy en %LOCALAPPDATA%\\Handy\\handy.exe")
    try:
        _popen([str(exe)], cwd=exe.parent)
        for _ in range(30):
            if handy_en_marcha():
                return Resultado(True, "Handy abierto")
            time.sleep(0.1)
        return Resultado(True, "Handy lanzado")
    except Exception as e:
        log.exception("Error arrancando Handy")
        return Resultado(False, f"No se pudo abrir Handy: {e}")


def _cambiar_ajuste_handy(aplicar, comprobar, descripcion):
    """Edita ``settings`` de Handy con Handy cerrado y lo reabre si estaba abierto.

    ``aplicar(ajustes)`` modifica el dict y devuelve el valor anterior; ``comprobar(ajustes)``
    dice si el cambio quedo guardado. Handy reescribe su configuración al salir, por eso se
    cierra antes de editar. Se deja una copia ``.bak-panel`` y se verifica el cambio.
    Devuelve ``(Resultado, anterior)``.
    """
    ruta = Path(estado.ruta_handy_settings())
    if not ruta.is_file():
        return Resultado(False, f"No encuentro la configuración de Handy en {ruta}"), None

    estaba_abierto = handy_en_marcha()
    cerrado = parar_handy()
    if not cerrado.ok:
        return cerrado, None

    try:
        respaldo = Path(str(ruta) + ".bak-panel")
        respaldo.write_text(ruta.read_text(encoding="utf-8"), encoding="utf-8")
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        anterior = aplicar(datos.setdefault("settings", {}))
        tmp = Path(str(ruta) + ".tmp")
        tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, ruta)

        guardado = json.loads(ruta.read_text(encoding="utf-8"))
        if not comprobar(guardado.get("settings", {})):
            raise ValueError("la configuración no se ha guardado")
    except Exception as e:
        log.exception("No se pudo cambiar %s", descripcion)
        if estaba_abierto:
            arrancar_handy()
        return Resultado(False, f"No se pudo cambiar {descripcion}: {e}"), None

    if estaba_abierto:
        abierto = arrancar_handy()
        if not abierto.ok:
            return Resultado(False, f"Guardado, pero no pude abrir Handy: {abierto.mensaje}"), anterior
    return Resultado(True), anterior


def cambiar_modelo_resumen(modelo):
    """Pone ``modelo`` como modelo de post-procesado de Handy (resumen/asistente)."""
    modelo = (modelo or "").strip()
    if not modelo:
        return Resultado(False, "Elige un modelo")
    if SIMULAR:
        return Resultado(True, f"Modelo de resumen: {modelo} (simulado)")

    proveedor = {"id": "custom"}

    def aplicar(ajustes):
        proveedor["id"] = str(ajustes.get("post_process_provider_id") or "custom")
        modelos = ajustes.get("post_process_models")
        if not isinstance(modelos, dict):
            modelos = {}
            ajustes["post_process_models"] = modelos
        anterior = modelos.get(proveedor["id"]) or "ninguno"
        modelos[proveedor["id"]] = modelo
        return anterior

    def comprobar(ajustes):
        return (ajustes.get("post_process_models") or {}).get(proveedor["id"]) == modelo

    r, anterior = _cambiar_ajuste_handy(aplicar, comprobar, "el modelo de resumen")
    if not r.ok:
        return r
    return Resultado(True, f"Resumen con {modelo} (antes: {anterior}).")


# --- Dictado: modelos de Whisper de Handy ---

# Fichero de los modelos que trae Handy -> su id en settings_store.json
_ID_INCORPORADOS = {"ggml-large-v3-turbo": "turbo", "ggml-large-v3": "large-v3",
                    "ggml-small": "small"}


def carpeta_modelos_handy():
    return Path(estado.ruta_handy_settings()).parent / "models"


def modelos_whisper():
    """Modelos de dictado descargados en Handy: [{"id", "nombre", "mb"}]."""
    if SIMULAR:
        return []
    modelos = []
    try:
        for f in sorted(carpeta_modelos_handy().glob("*.bin")):
            modelos.append({"id": _ID_INCORPORADOS.get(f.stem, f.stem), "nombre": f.stem,
                            "mb": int(f.stat().st_size / (1024 * 1024))})
    except OSError:
        log.exception("No se pudo leer la carpeta de modelos de Handy")
    return modelos


def cambiar_modelo_dictado(modelo_id):
    """Pone ``modelo_id`` como modelo de dictado de Handy (``selected_model``)."""
    modelo_id = (modelo_id or "").strip()
    if not modelo_id:
        return Resultado(False, "Elige un modelo")
    if SIMULAR:
        return Resultado(True, f"Modelo de dictado: {modelo_id} (simulado)")

    def aplicar(ajustes):
        anterior = ajustes.get("selected_model") or "ninguno"
        ajustes["selected_model"] = modelo_id
        return anterior

    r, anterior = _cambiar_ajuste_handy(
        aplicar, lambda a: a.get("selected_model") == modelo_id, "el modelo de dictado")
    if not r.ok:
        return r
    return Resultado(True, f"Dictado con {modelo_id} (antes: {anterior}).")


def _ollama_exe():
    cfg = estado.cargar_panel_json()
    candidatos = [cfg.get("ollama_exe") or ""]
    if ES_WINDOWS:
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        candidatos.append(str(Path(local) / "Programs" / "Ollama" / "ollama.exe"))
    candidatos.append(shutil.which("ollama") or "")
    for ruta in candidatos:
        if ruta and Path(ruta).is_file():
            return Path(ruta)
    return None


# --- Modos del asistente (spec 22): catalogo y ajustes de Handy ---

def modos_disponibles():
    """Modos del catalogo (``config/modos.json``), «Libre» el primero."""
    return modos.cargar_catalogo(estado.BASE)


def modo_activo():
    """El modo guardado en estado.json (Libre si no hay, o si ya no existe en el catalogo)."""
    catalogo = modos_disponibles()
    guardado = estado.leer_estado().get(modos.CLAVE_MODO)
    return modos.modo_por_id(catalogo, guardado) or catalogo[0]


def _libre_por_defecto():
    """Valores de Handy de «Libre» si se perdieron los guardados: los del config del repo."""
    base = {"paste_method": "ctrl_v", "external_script_path": None,
            "clipboard_handling": "copy_to_clipboard"}
    repo = estado._leer_json(estado.REPO_CONFIG / "handy-settings.json") or {}
    prompt = (repo.get("settings") or {}).get("post_process_selected_prompt_id")
    if prompt:
        base["post_process_selected_prompt_id"] = prompt
    return base


def comprobar_modo():
    """¿Handy coincide con el modo guardado? ``Resultado``; ok=False con el motivo si no."""
    ajustes = estado.leer_handy_ajustes()
    if ajustes is None:
        return Resultado(True)  # sin Handy configurado no hay nada que comparar
    guardado = estado.leer_estado().get(modos.CLAVE_MODO) or modos.ID_LIBRE
    activo = modos.modo_por_id(modos_disponibles(), guardado)
    if activo is None:
        return Resultado(False, f"El modo «{guardado}» ya no está en el catálogo: elige otro.")
    lanzador = modos.ruta_lanzador(estado.BASE)
    if modos.handy_coincide(ajustes, activo, lanzador):
        return Resultado(True)
    if modos.es_modo_voz(activo):
        return Resultado(False, f"Handy no está configurado para «{activo['nombre']}» "
                                "(¿se ha reinstalado o restablecido?). Vuelve a elegir el modo.")
    return Resultado(False, "Handy sigue enviando el dictado al modo de voz. "
                            "Elige «Libre» otra vez para dejarlo como estaba.")


def _handy_como_estaba(originales):
    """Si un cambio fallido dejó las cuatro claves distintas, las devuelve a ``originales``."""
    actuales = estado.leer_handy_ajustes()
    if actuales is None or modos.extraer_previo(actuales) == originales:
        return True
    r, _ = _cambiar_ajuste_handy(lambda a: modos.restaurar(a, originales),
                                 lambda a: modos.extraer_previo(a) == originales,
                                 "los ajustes de Handy")
    return r.ok


def cambiar_modo(modo_id):
    """Pone ``modo_id`` como modo del asistente y deja Handy acorde. Devuelve ``Resultado``.

    Un modo de voz hace que Handy lance el lanzador con la duda dictada en vez de pegar:
    cambia ``paste_method``, ``external_script_path``, ``clipboard_handling`` y el prompt
    activo. Lo anterior se guarda en estado.json (antes de tocar Handy) y se devuelve al
    volver a Libre. Si algo falla, Handy se queda como estaba y se dice.
    """
    nuevo = modos.modo_por_id(modos_disponibles(), (modo_id or "").strip())
    if nuevo is None:
        return Resultado(False, "Ese modo no existe en el catálogo")
    actuales = estado.leer_handy_ajustes()
    if actuales is None:
        return Resultado(False, f"No encuentro la configuración de Handy en {estado.ruta_handy_settings()}")

    datos = estado.leer_estado()
    guardado = datos.get(modos.CLAVE_MODO) or modos.ID_LIBRE
    previo_guardado = datos.get(modos.CLAVE_PREVIO)
    previo_guardado = previo_guardado if isinstance(previo_guardado, dict) else None
    lanzador = modos.ruta_lanzador(estado.BASE)
    en_voz = modos.apunta_al_lanzador(actuales, lanzador)

    if modos.es_modo_voz(nuevo):
        return _entrar_voz(nuevo, guardado, actuales, previo_guardado, en_voz, lanzador)
    return _volver_libre(nuevo, guardado, actuales, previo_guardado, en_voz)


def _entrar_voz(nuevo, guardado, actuales, previo_guardado, en_voz, lanzador):
    if not Path(lanzador).is_file():
        return Resultado(False, f"Falta el lanzador del modo ({lanzador}): ejecuta el instalador.")
    if not modos.tiene_prompt(actuales):
        return Resultado(False, f"Handy no tiene el prompt «{modos.PROMPT_LIMPIEZA}»: no se cambia nada.")
    coincide = modos.handy_coincide(actuales, nuevo, lanzador)
    if coincide and guardado == nuevo["id"]:
        return Resultado(True, f"Modo «{nuevo['nombre']}» ya activo.")

    # Lo de antes se guarda UNA vez, al salir de Libre: cambiar de un modo de voz a otro no lo pisa
    previo = previo_guardado if (en_voz and previo_guardado) else (
        _libre_por_defecto() if en_voz else modos.extraer_previo(actuales))
    originales = modos.extraer_previo(actuales)
    if not estado.guardar_claves(**{modos.CLAVE_PREVIO: previo}):
        return Resultado(False, "No se pudo guardar el estado del panel: Handy sigue como estaba.")

    if not coincide:
        r, _ = _cambiar_ajuste_handy(
            lambda a: modos.aplicar_voz(a, lanzador),
            lambda a: modos.handy_coincide(a, nuevo, lanzador),
            "el modo del asistente")
        if not r.ok:
            _handy_como_estaba(originales)
            estado.guardar_claves(**{modos.CLAVE_PREVIO: previo_guardado})
            return Resultado(False, r.mensaje + " Handy sigue como estaba.")
        aviso = r.mensaje
    else:
        aviso = ""
    if not estado.guardar_claves(**{modos.CLAVE_MODO: nuevo["id"]}):
        _handy_como_estaba(originales)
        estado.guardar_claves(**{modos.CLAVE_PREVIO: previo_guardado})
        return Resultado(False, "No se pudo guardar el modo: Handy se ha dejado como estaba.")
    return Resultado(True, aviso or f"Modo «{nuevo['nombre']}»: lo dictado se lee en voz alta, no se pega.")


def _volver_libre(nuevo, guardado, actuales, previo_guardado, en_voz):
    if guardado == nuevo["id"] and not en_voz:
        return Resultado(True, f"Modo «{nuevo['nombre']}» ya activo.")
    if en_voz:
        previo = previo_guardado or _libre_por_defecto()
        originales = modos.extraer_previo(actuales)
        r, _ = _cambiar_ajuste_handy(
            lambda a: modos.restaurar(a, previo),
            lambda a: modos.extraer_previo(a) == {k: previo[k] for k in modos.CLAVES_HANDY if k in previo},
            "el modo del asistente")
        if not r.ok:
            _handy_como_estaba(originales)
            return Resultado(False, r.mensaje + " Handy sigue como estaba.")
    if not estado.guardar_claves(**{modos.CLAVE_MODO: nuevo["id"], modos.CLAVE_PREVIO: None}):
        return Resultado(False, "Handy está como antes, pero no se pudo guardar el modo.")
    return Resultado(True, f"Modo «{nuevo['nombre']}»: Handy pega como siempre.")


def ollama_en_uso():
    """Modelos cargados segun ``ollama ps`` (columna NAME); [] si no hay Ollama."""
    if SIMULAR:
        return []
    exe = _ollama_exe()
    if exe is None:
        return []
    try:
        r = _run([str(exe), "ps"], timeout=10)
        if r is None or r.returncode != 0:
            return []
        modelos = []
        for linea in r.stdout.splitlines():
            linea = linea.strip()
            if not linea:
                continue
            partes = linea.split()
            nombre = partes[0]
            if nombre.upper() == "NAME":  # cabecera
                continue
            if set(nombre) <= {"-", "="}:
                continue
            if nombre not in modelos:
                modelos.append(nombre)
        return modelos
    except Exception:
        log.exception("No se pudo consultar ollama ps")
        return []


def parar_ollama():
    """Descarga de la memoria los modelos de Ollama (``ollama stop``). Devuelve cuántos."""
    if SIMULAR:
        return 0
    exe = _ollama_exe()
    if exe is None:
        return 0
    parados = 0
    for modelo in ollama_en_uso():
        r = _run([str(exe), "stop", modelo], timeout=20)
        if r is not None and r.returncode == 0:
            parados += 1
        else:
            log.warning("No se pudo parar el modelo %s", modelo)
    return parados


def gpu_libre():
    return not handy_en_marcha() and not ollama_en_uso()


def ollama_cargados():
    """Modelos cargados con su tamaño en memoria: [{"nombre", "mb"}] (de ``ollama ps``)."""
    if SIMULAR:
        return []
    exe = _ollama_exe()
    if exe is None:
        return []
    r = _run([str(exe), "ps"], timeout=10)
    if r is None or r.returncode != 0:
        return []
    cargados = []
    for linea in r.stdout.splitlines()[1:]:
        partes = linea.split()
        if not partes:
            continue
        mb = 0
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(GB|MB)", linea, re.IGNORECASE)
        if m:
            valor = float(m.group(1).replace(",", "."))
            mb = int(valor * 1024) if m.group(2).upper() == "GB" else int(valor)
        cargados.append({"nombre": partes[0], "mb": mb})
    return cargados


def precargar_ollama(modelo):
    """Carga ``modelo`` en memoria y lo deja fijo (keep_alive -1), sin generar texto."""
    modelo = (modelo or "").strip()
    if not modelo:
        return Resultado(False, "No hay modelo de IA elegido")
    if SIMULAR:
        return Resultado(True, f"{modelo} cargado (simulado)")
    import urllib.error
    import urllib.request
    peticion = urllib.request.Request(
        "http://127.0.0.1:11434/api/generate",
        data=json.dumps({"model": modelo, "keep_alive": -1}).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(peticion, timeout=180) as r:
            r.read()
        return Resultado(True, f"{modelo} cargado en memoria")
    except urllib.error.HTTPError as e:
        return Resultado(False, f"Ollama no pudo cargar {modelo} (error {e.code})")
    except (OSError, ValueError) as e:
        return Resultado(False, f"Ollama no responde: {e}")


def liberar_vram():
    """Descarga los modelos de Ollama y cierra Handy (el lector lo decide el panel)."""
    descargados = parar_ollama()
    handy = parar_handy()
    return Resultado(handy.ok, f"Ollama: {descargados} modelo(s) descargado(s). {handy.mensaje}")


def vram_gpu():
    """(usada_mb, total_mb) de la primera GPU NVIDIA, o None si no se puede leer."""
    if SIMULAR:
        return None
    exe = shutil.which("nvidia-smi")
    if not exe and ES_WINDOWS:
        exe = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe")
    if not exe:
        return None
    r = _run([exe, "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
             timeout=8)
    if r is None or r.returncode != 0:
        return None
    try:
        usada, total = (int(x) for x in r.stdout.splitlines()[0].split(","))
        return usada, total
    except (ValueError, IndexError):
        return None


# --- Proceso del lector ---

def python_venv():
    """Interprete del venv del lector (para descargar voces)."""
    if ES_WINDOWS:
        return estado.LECTOR_DIR / ".venv" / "Scripts" / "python.exe"
    return estado.LECTOR_DIR / ".venv" / "bin" / "python"


def _vivo(pid):
    """True si el proceso sigue vivo (sin lanzar excepciones)."""
    try:
        if ES_WINDOWS:
            import ctypes
            from ctypes import wintypes
            PROCESO = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
            STILL_ACTIVE = 259
            kernel32 = ctypes.windll.kernel32
            kernel32.OpenProcess.restype = ctypes.c_void_p
            handle = kernel32.OpenProcess(PROCESO, False, int(pid))
            if not handle:
                return False
            try:
                codigo = wintypes.DWORD()
                if not kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(codigo)):
                    return False
                return codigo.value == STILL_ACTIVE
            finally:
                kernel32.CloseHandle(ctypes.c_void_p(handle))
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False
    except Exception:
        log.exception("No se pudo comprobar el proceso %s", pid)
        return False


def _pids_lector():
    """PIDs de procesos python que ejecutan el ``lector.py`` de nuestra BASE."""
    script = str(estado.LECTOR_DIR / "lector.py")
    if ES_WINDOWS:
        ps = ('Get-CimInstance Win32_Process -Filter "Name LIKE \'python%\'" | '
              f"Where-Object {{ $_.CommandLine -like '*{script}*' }} | "
              "Select-Object -ExpandProperty ProcessId")
        r = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=15)
        pids = []
        if r is not None and r.returncode == 0:
            for linea in r.stdout.splitlines():
                linea = linea.strip()
                if linea.isdigit():
                    pids.append(int(linea))
        return pids
    r = _run(["pgrep", "-f", script], timeout=5)
    if r is None or r.returncode != 0:
        return []
    return [int(x) for x in r.stdout.split() if x.strip().isdigit()]


def arrancar_lector():
    global _pid_lector
    if SIMULAR:
        return Resultado(True, "Lector arrancado (simulado)")
    # El lector sale solo si estado.json dice lector=false: se marca antes de lanzarlo
    estado.guardar_estado(lector=True)
    pids = _pids_lector()
    if pids:
        _pid_lector = pids[0]
        return Resultado(True, "El lector ya estaba en marcha")
    script = estado.LECTOR_DIR / "lector.py"
    if not script.is_file():
        return Resultado(False, f"No encuentro el lector en {script}")
    try:
        proceso = _popen([sys.executable, str(script)], cwd=estado.LECTOR_DIR)
        _pid_lector = proceso.pid
        log.info("Lector arrancado (pid %s)", proceso.pid)
        return Resultado(True, "Lector arrancado")
    except Exception as e:
        log.exception("No se pudo arrancar el lector")
        return Resultado(False, f"No se pudo arrancar el lector: {e}")


def apagar_lector():
    """Pide al lector que se cierre (``lector=false``); si no se va en 5 s, lo mata."""
    global _pid_lector
    if SIMULAR:
        estado.guardar_estado(lector=False)
        return Resultado(True, "Lector apagado (simulado)")
    # El python del venv de uv lanza un hijo con el interprete base: hay que vigilar ambos.
    # Se buscan antes de pedir el cierre (el lector se va en ~0,5 s y ya no aparecerian).
    pids = set(_pids_lector())
    if _pid_lector and _vivo(_pid_lector):
        pids.add(_pid_lector)
    pids = sorted(pids)
    estado.guardar_estado(lector=False)
    if not pids:
        return Resultado(True, "El lector no estaba en marcha")
    limite = time.monotonic() + 5
    while time.monotonic() < limite:
        if not any(_vivo(pid) for pid in pids):
            _pid_lector = None
            return Resultado(True, "Lector apagado")
        time.sleep(0.2)
    for pid in pids:
        try:
            if ES_WINDOWS:
                _run(["taskkill", "/F", "/PID", str(pid)], timeout=8)
            else:
                os.kill(int(pid), 9)
        except OSError:
            pass
    _pid_lector = None
    if any(_vivo(pid) for pid in pids):
        return Resultado(False, "No consigo cerrar el lector")
    return Resultado(True, "Lector cerrado a la fuerza")


# --- Traductor (spec 24) ---

# Los modelos viven en ``<BASE>/traductor/<id>`` (los baja ``lector/traductor.py``)

def _modulos_traductor():
    """(motor, analisis, explicar, error) de la pestaña del traductor.

    ``ventana_traductor`` deja la carpeta del lector en ``sys.path`` una sola vez; aquí no
    se repite ese baile. Importar el motor no carga ningún modelo: eso pasa al traducir.
    """
    try:
        try:
            from . import ventana_traductor
        except ImportError:  # ejecutado como script suelto desde panel/
            import ventana_traductor
        return ventana_traductor._importar_motores()
    except Exception as e:
        log.exception("No se pudieron importar los módulos del traductor")
        return None, None, None, f"No se pudo cargar el traductor: {e}"


def _dispositivo_traductor():
    """``cpu`` (por defecto: no gasta VRAM) o ``cuda``, según ``panel.json``."""
    dispositivo = str(estado.cargar_panel_json().get("traductor_dispositivo") or "cpu").lower()
    return "cuda" if dispositivo == "cuda" else "cpu"


def modelos_traductor():
    """Catálogo del traductor: [{"id", "nombre", "mb", "instalado"}].

    ``instalado`` son los MB del ``model.bin`` ya descargado, o None si falta. Sin los
    módulos del lector devuelve [] (el panel lo dice en la fila, no falla).
    """
    motor, _analisis, _explicar, error = _modulos_traductor()
    if motor is None:
        log.info("Traductor no disponible: %s", error)
        return []
    try:
        return [{"id": modelo["id"], "nombre": modelo["nombre"], "mb": modelo.get("mb", 0),
                 "instalado": motor.instalado(estado.BASE, modelo["id"])}
                for modelo in motor.modelos()]
    except Exception:
        log.exception("No se pudo leer el catálogo del traductor")
        return []


def traductor_listo(ident=None):
    """Carga el modelo en este proceso y lo deja caliente (abrir la pestaña es instantáneo).

    ``ident`` es el id del catálogo (por defecto, el de ``panel.json``). Nunca lanza.
    """
    motor, _analisis, _explicar, error = _modulos_traductor()
    if motor is None:
        return Resultado(False, error or "No encuentro los módulos del traductor")
    ident = ident or estado.cargar_panel_json().get("traductor_modelo") \
        or motor.modelo_por_defecto()
    modelo = motor.modelo_por_id(ident)
    if modelo is None:
        return Resultado(False, f"No conozco el modelo {ident}")
    if SIMULAR:
        return Resultado(True, f"{modelo['nombre']} preparado (simulado)")
    if motor.instalado(estado.BASE, ident) is None:
        return Resultado(False, f"Falta {modelo['nombre']}: descárgalo en el desplegable "
                                "de Traducción del panel")
    dispositivo = _dispositivo_traductor()
    try:
        caliente = motor.asistente(estado.BASE, ident, dispositivo)
        caliente.cargar()
    except Exception as e:  # ErrorTraductor y cualquier fallo de librería
        log.warning("No se pudo preparar el traductor: %s", e)
        return Resultado(False, f"No se pudo cargar el traductor: {e}")
    mensaje = f"{modelo['nombre']} listo en {'GPU' if dispositivo == 'cuda' else 'CPU'}"
    if getattr(caliente, "motivo", ""):
        mensaje += f" ({caliente.motivo})"
    return Resultado(True, mensaje)


def descargar_traductor(ident, progreso=None):
    """Baja un modelo NLLB con el Python del entorno del lector (patrón de ``voces.py``).

    ``progreso(texto)`` se llama desde el hilo que descarga: el panel lo pasa a la UI.
    """
    motor, _analisis, _explicar, error = _modulos_traductor()
    if motor is None:
        return Resultado(False, error or "No encuentro los módulos del traductor")
    modelo = motor.modelo_por_id(ident)
    if modelo is None:
        return Resultado(False, f"No conozco el modelo {ident}")
    if SIMULAR:
        return Resultado(True, f"{modelo['nombre']} descargado (simulado)")
    ok, mensaje = motor.descargar(ident, estado.BASE, progreso, python=python_venv())
    return Resultado(ok, mensaje)


def olvidar_traductor():
    """Suelta el modelo cargado (interruptor apagado: deja de ocupar memoria)."""
    motor, _analisis, _explicar, error = _modulos_traductor()
    if motor is None:
        return Resultado(False, error or "No encuentro los módulos del traductor")
    try:
        motor.olvidar()
    except Exception:
        log.exception("No se pudo soltar el motor del traductor")
        return Resultado(False, "No se pudo liberar el modelo de traducción")
    if SIMULAR:
        return Resultado(True, "Traducción apagada (simulado)")
    return Resultado(True, "Traducción apagada: el modelo ya no ocupa memoria")
