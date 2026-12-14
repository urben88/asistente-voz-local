"""Script de los modos de voz del asistente (spec 22): lo lanza Handy al dictar.

Handy ejecuta ``asistente-modo "<duda dictada>"`` (un solo argumento) cuando el modo
activo del panel es de voz (p. ej. «Explicar código»). Este script:

  1. toma el codigo del portapapeles y la duda dictada,
  2. se la pasa a Ollama (el modelo de post-proceso de Handy) con el prompt del modo,
  3. deja la respuesta en el portapapeles y se la da al lector para que la diga en voz alta.

Nada se pega. Cualquier fallo se avisa (pildora del lector o aviso flotante) y el
script termina siempre con codigo 0: para Handy un codigo distinto de 0 es un error.

Handy espera a que el script termine, y Ollama puede tardar: el proceso que lanza Handy
solo arranca un trabajador separado y sale al instante.

Variables de entorno (solo pruebas y diagnostico):
  ASISTENTE_VOZ_BASE      carpeta de datos alternativa
  ASISTENTE_MODO_VOLCAR   fichero donde se anota el argv recibido (y no se hace nada mas)
"""

import json
import logging
import logging.handlers
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

DIR = Path(__file__).resolve().parent
ES_WINDOWS = sys.platform == "win32"

# El panel (estado.py, toast.py) vive en la carpeta hermana, instalada o en el repo
_PANEL = DIR.parent / "panel"
if _PANEL.is_dir() and str(_PANEL) not in sys.path:
    sys.path.append(str(_PANEL))

import estado  # noqa: E402  (panel/estado.py: rutas y ajustes de Handy)
import modos  # noqa: E402
from portapapeles import escribir_portapapeles, leer_portapapeles  # noqa: E402

log = logging.getLogger("modo_asistente")

URL_OLLAMA = "http://127.0.0.1:11434"
TIMEOUT_OLLAMA = 180   # la primera vez carga el modelo en la GPU
VAR_TRABAJADOR = "ASISTENTE_MODO_TRABAJADOR"
VAR_VOLCAR = "ASISTENTE_MODO_VOLCAR"

# --- Mensajes (S6) ---
MSG_SIN_CODIGO = "Copia primero el código"
MSG_SIN_DUDA = "No he oído la duda"
MSG_LECTOR_APAGADO = "Lector apagado: la respuesta está en el portapapeles"
MSG_MODO_LIBRE = "Modo Libre: lo dictado está en el portapapeles"


class ErrorModo(Exception):
    """Fallo con un mensaje corto y entendible para el aviso."""


class Resultado:
    def __init__(self, ok, mensaje="", respuesta=""):
        self.ok = bool(ok)
        self.mensaje = mensaje
        self.respuesta = respuesta

    def __repr__(self):
        return f"Resultado(ok={self.ok!r}, mensaje={self.mensaje!r})"


# --- Ollama ---

def modelo_ollama():
    """Modelo de post-proceso configurado en Handy (el mismo que usa el panel)."""
    datos = estado._leer_json(estado.ruta_handy_settings()) or {}
    ajustes = datos.get("settings") if isinstance(datos.get("settings"), dict) else {}
    modelo = estado._modelo_resumen(ajustes)
    proveedor = str(ajustes.get("post_process_provider_id") or "")
    if not modelo or modelo in ("—", proveedor):
        raise ErrorModo("Handy no tiene modelo de IA elegido: elígelo en el panel")
    return modelo


def limpiar_respuesta(texto):
    """Quita el razonamiento ``<think>`` de algunos modelos y los espacios sobrantes."""
    texto = re.sub(r"<think>.*?</think>", "", texto or "", flags=re.DOTALL | re.IGNORECASE)
    return texto.strip()


def preguntar_ollama(modelo, prompt, url=URL_OLLAMA, timeout=TIMEOUT_OLLAMA):
    """Una respuesta de ``/api/chat`` (sin streaming). ``ErrorModo`` con el motivo si falla."""
    cuerpo = json.dumps({"model": modelo, "stream": False,
                         "messages": [{"role": "user", "content": prompt}]}).encode("utf-8")
    peticion = urllib.request.Request(url + "/api/chat", data=cuerpo,
                                      headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(peticion, timeout=timeout) as r:
            datos = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ErrorModo(f"Ollama no tiene el modelo {modelo}") from e
        raise ErrorModo(f"Ollama ha dado un error ({e.code})") from e
    except TimeoutError as e:
        raise ErrorModo("Ollama tarda demasiado en contestar") from e
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):
            raise ErrorModo("Ollama tarda demasiado en contestar") from e
        raise ErrorModo("Ollama no responde: ¿está abierto?") from e
    except (OSError, ValueError) as e:
        raise ErrorModo(f"Ollama no responde bien: {e}") from e
    mensaje = datos.get("message") if isinstance(datos, dict) else None
    contenido = mensaje.get("content") if isinstance(mensaje, dict) else ""
    respuesta = limpiar_respuesta(contenido if isinstance(contenido, str) else "")
    if not respuesta:
        raise ErrorModo("La IA no ha contestado nada")
    return respuesta


# --- Ultimo codigo y respuesta (para encadenar preguntas) ---

def _ruta_ultimo(base):
    return Path(base) / "modo-ultimo.json"


def leer_ultimo(base):
    datos = estado._leer_json(_ruta_ultimo(base)) or {}
    return str(datos.get("codigo") or ""), str(datos.get("respuesta") or "")


def guardar_ultimo(base, codigo, respuesta):
    estado._escribir_atomico(_ruta_ultimo(base), {"codigo": codigo, "respuesta": respuesta})


def elegir_codigo(portapapeles, ultimo_codigo, ultima_respuesta):
    """El codigo sobre el que preguntar.

    Tras la primera respuesta el portapapeles contiene esa respuesta, no el codigo: si
    la segunda duda llega sin haber copiado nada nuevo, se vuelve al codigo anterior.
    """
    copiado = (portapapeles or "").strip()
    if copiado and ultima_respuesta and copiado == ultima_respuesta.strip() and ultimo_codigo.strip():
        return ultimo_codigo
    return copiado


# --- Avisos ---

def mostrar_toast(texto, segundos=4.0):
    """Aviso flotante propio (sin el panel ni el lector). Nunca lanza."""
    try:
        import tkinter as tk
        import toast
        raiz = tk.Tk()
        raiz.withdraw()
        toast.mostrar(raiz, texto, segundos)
        raiz.after(int(segundos * 1000) + 400, raiz.destroy)
        raiz.mainloop()
    except Exception:
        log.exception("No se pudo mostrar el aviso: %s", texto)


def avisar(texto, base=None):
    """Pildora del lector si esta vivo; si no, un aviso flotante."""
    if estado.lector_en_marcha() and modos.escribir_peticion(texto, "aviso", base):
        return
    mostrar_toast(texto)


# --- Flujo ---

def procesar(pregunta, base=None, *, leer_cb=leer_portapapeles, escribir_cb=escribir_portapapeles,
             preguntar=preguntar_ollama, modelo=modelo_ollama, avisar_cb=avisar,
             lector_vivo=None):
    """Una dictado del modo activo. Devuelve ``Resultado``; los fallos ya se han avisado."""
    base = Path(base) if base else estado.BASE
    lector_vivo = lector_vivo or estado.lector_en_marcha

    def fallo(mensaje):
        log.warning("Aviso: %s", mensaje)
        avisar_cb(mensaje, base)
        return Resultado(False, mensaje)

    catalogo = modos.cargar_catalogo(base)
    activo = modos.modo_por_id(catalogo, estado.leer_estado().get(modos.CLAVE_MODO))
    if not modos.es_modo_voz(activo):
        # Handy sigue apuntando aqui con el modo Libre: que el dictado no se pierda
        if (pregunta or "").strip():
            escribir_cb(pregunta)
        return fallo(MSG_MODO_LIBRE)
    if not (pregunta or "").strip():
        return fallo(MSG_SIN_DUDA)

    codigo = ""
    if activo["entrada"] == "portapapeles":
        ultimo_codigo, ultima_respuesta = leer_ultimo(base)
        codigo = elegir_codigo(leer_cb(), ultimo_codigo, ultima_respuesta)
        if not codigo:
            return fallo(MSG_SIN_CODIGO)

    try:
        plantilla = modos.leer_prompt(activo, base)
        prompt = modos.construir_prompt(plantilla, codigo, pregunta,
                                        activo.get("max_codigo", modos.MAX_CODIGO))
        respuesta = preguntar(modelo(), prompt)
    except ErrorModo as e:
        return fallo(str(e))
    except OSError as e:
        return fallo(f"No se pudo leer el prompt del modo: {e}")

    copiada = escribir_cb(respuesta)
    guardar_ultimo(base, codigo, respuesta)
    if not copiada:
        log.warning("No se pudo copiar la respuesta al portapapeles")
    if not lector_vivo():
        avisar_cb(MSG_LECTOR_APAGADO if copiada else "Lector apagado y no pude copiar la respuesta", base)
        return Resultado(True, MSG_LECTOR_APAGADO, respuesta)
    if not modos.escribir_peticion(respuesta, "leer", base):
        return fallo("No se pudo avisar al lector")
    return Resultado(True, "", respuesta)


# --- Arranque ---

def _configurar_log():
    destinos = []
    try:
        destinos.append(logging.handlers.RotatingFileHandler(
            estado.BASE / "modo-asistente.log", maxBytes=200_000, backupCount=1, encoding="utf-8"))
    except OSError:
        pass
    if sys.stderr:
        destinos.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=destinos or None,
                        format="%(asctime)s %(levelname)s %(message)s")


def _interprete_trabajador():
    """En Windows, el pythonw.exe del Python base: el del venv es un lanzador de consola que
    abre una ventana (ver install.ps1). El trabajador solo usa la libreria estandar."""
    if ES_WINDOWS:
        base = Path(getattr(sys, "_base_executable", "") or sys.executable)
        gui = base.with_name("pythonw.exe")
        if gui.is_file():
            return str(gui)
    return sys.executable


def _lanzar_trabajador(argv):
    """Arranca el mismo script en otro proceso, suelto, y vuelve ya: Handy no espera."""
    entorno = {**os.environ, VAR_TRABAJADOR: "1"}
    cmd = [_interprete_trabajador(), str(Path(__file__).resolve()), *argv]
    if ES_WINDOWS:
        banderas = 0x00000008 | 0x08000000 | 0x00000200  # DETACHED | NO_WINDOW | NEW_PROCESS_GROUP
        subprocess.Popen(cmd, env=entorno, creationflags=banderas, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(cmd, env=entorno, start_new_session=True, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _volcar(ruta, argv):
    try:
        Path(ruta).write_text(json.dumps({"argv": argv, "ejecutable": sys.executable}, ensure_ascii=False),
                              encoding="utf-8")
    except OSError:
        pass


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if os.environ.get("ASISTENTE_VOZ_BASE"):
        estado.usar_base(os.environ["ASISTENTE_VOZ_BASE"])
    trabajador = os.environ.get(VAR_TRABAJADOR) == "1"
    volcar = os.environ.get(VAR_VOLCAR)
    if volcar:  # diagnostico: anota lo recibido en cada paso (lanzador y trabajador)
        _volcar(volcar + (".trabajador" if trabajador else ""), argv)
        if trabajador:
            return 0
    _configurar_log()
    try:
        if not trabajador:
            _lanzar_trabajador(argv)
            return 0
        pregunta = " ".join(argv).strip()
        log.info("Dictado recibido (%d caracteres)", len(pregunta))
        r = procesar(pregunta)
        log.info("Resultado: %s", "ok" if r.ok else r.mensaje)
    except Exception:
        log.exception("Fallo inesperado en el modo del asistente")
        try:
            avisar("El modo del asistente ha fallado: mira modo-asistente.log")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
