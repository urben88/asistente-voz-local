"""Modos del asistente IA (spec 22): catalogo, prompts, ajustes de Handy y canal al lector.

Solo libreria estandar: lo usan el panel (desplegable «Modo»), el script del modo
(``modo_asistente.py``), el lector (fichero de peticion) y las pruebas.

Piezas puras (sin tocar disco salvo donde se indica):
  - catalogo: ``config/modos.json`` + un ``.md`` por modo en ``prompts/``
  - ``construir_prompt``: codigo del portapapeles + duda dictada
  - ajustes de Handy al entrar en un modo de voz y al volver a Libre
  - fichero de peticion al lector (``lector-peticion.json``, escritura atomica)
"""

import json
import logging
import os
import re
import sys
import time
from pathlib import Path

log = logging.getLogger("modos")

ES_WINDOWS = sys.platform == "win32"
DIR = Path(__file__).resolve().parent

ID_LIBRE = "libre"
ENTRADAS = ("ninguna", "portapapeles")
SALIDAS = ("pegar", "voz")
NOMBRE_LANZADOR = "asistente-modo"
# El codigo copiado puede ser enorme y el modelo local tiene poco contexto (4096)
MAX_CODIGO = 8000
# Una peticion mas vieja que esto es de un lector que ya no estaba: se descarta
EDAD_MAX_PETICION_S = 60

# Prompt de Handy que solo limpia la transcripcion (existe en el config del repo)
PROMPT_LIMPIEZA = "default_improve_transcriptions"
# Las cuatro claves de Handy que cambia un modo de voz (y que hay que restaurar)
CLAVES_HANDY = ("paste_method", "external_script_path", "clipboard_handling",
                "post_process_selected_prompt_id")

LIBRE = {"id": ID_LIBRE, "nombre": "Libre", "entrada": "ninguna", "salida": "pegar",
         "prompt": "", "descripcion": "Handy funciona como siempre: pega el texto."}


# --- Rutas ---

def base_sistema():
    """Carpeta de datos (la misma que ``panel/estado.py``); ``ASISTENTE_VOZ_BASE`` la cambia."""
    forzada = os.environ.get("ASISTENTE_VOZ_BASE")
    if forzada:
        return Path(forzada)
    if ES_WINDOWS:
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "asistente-voz-local"
    datos = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(datos) / "asistente-voz-local"


def raiz_datos(base=None):
    """Carpeta que tiene ``config/modos.json`` y ``prompts/``: la instalada o la del repo."""
    base = Path(base) if base else base_sistema()
    for raiz in (base, DIR.parent):
        if (raiz / "config" / "modos.json").is_file():
            return raiz
    return base


def ruta_lanzador(base=None):
    """El ejecutable que Handy lanza con la duda dictada (lo instala el instalador)."""
    base = Path(base) if base else base_sistema()
    venv = base / "lector" / ".venv"
    if ES_WINDOWS:
        return venv / "Scripts" / (NOMBRE_LANZADOR + ".exe")
    return venv / "bin" / NOMBRE_LANZADOR


# --- Catalogo ---

def _validar_modo(crudo, raiz):
    """Modo normalizado o ``ValueError`` con el motivo (en castellano, para el log)."""
    if not isinstance(crudo, dict):
        raise ValueError("la entrada no es un objeto")
    ident = crudo.get("id")
    if not isinstance(ident, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", ident):
        raise ValueError(f"id no valido: {ident!r} (minusculas, numeros y guiones)")
    nombre = crudo.get("nombre")
    if not isinstance(nombre, str) or not nombre.strip():
        raise ValueError("falta el nombre")
    entrada = crudo.get("entrada")
    if entrada not in ENTRADAS:
        raise ValueError(f"entrada {entrada!r} no valida (usa {' o '.join(ENTRADAS)})")
    salida = crudo.get("salida")
    if salida not in SALIDAS:
        raise ValueError(f"salida {salida!r} no valida (usa {' o '.join(SALIDAS)})")
    prompt = crudo.get("prompt") or ""
    if not isinstance(prompt, str):
        raise ValueError("prompt debe ser la ruta de un .md")
    if salida == "voz":
        if not prompt:
            raise ValueError("un modo de voz necesita 'prompt'")
        if not (Path(raiz) / prompt).is_file():
            raise ValueError(f"no existe el prompt {prompt}")
    modo = {"id": ident, "nombre": nombre.strip(), "entrada": entrada, "salida": salida,
            "prompt": prompt, "descripcion": str(crudo.get("descripcion") or "")}
    maximo = crudo.get("max_codigo")
    if isinstance(maximo, int) and not isinstance(maximo, bool) and maximo > 0:
        modo["max_codigo"] = maximo
    return modo


def cargar_catalogo(base=None):
    """Lista de modos validos, con «Libre» siempre primero. Nunca lanza.

    Un fichero ausente o corrupto deja solo Libre; una entrada mala se salta (y se anota
    en el log): anadir un modo roto no puede tumbar el panel.
    """
    raiz = raiz_datos(base)
    modos = [dict(LIBRE)]
    ruta = raiz / "config" / "modos.json"
    try:
        with open(ruta, encoding="utf-8") as f:
            crudo = json.load(f)
        entradas = crudo["modos"] if isinstance(crudo, dict) else crudo
        if not isinstance(entradas, list):
            raise ValueError("'modos' debe ser una lista")
    except FileNotFoundError:
        return modos
    except (OSError, ValueError, KeyError) as e:
        log.warning("No se pudo leer %s: %s (solo queda el modo Libre)", ruta, e)
        return modos
    vistos = {ID_LIBRE}
    for i, entrada in enumerate(entradas, 1):
        try:
            modo = _validar_modo(entrada, raiz)
            if modo["id"] in vistos:
                raise ValueError(f"id repetido: {modo['id']}")
        except ValueError as e:
            log.warning("modos.json, entrada %d ignorada: %s", i, e)
            continue
        vistos.add(modo["id"])
        modos.append(modo)
    return modos


def modo_por_id(catalogo, ident):
    return next((m for m in catalogo if m["id"] == ident), None)


def es_modo_voz(modo):
    return bool(modo) and modo.get("salida") == "voz"


def leer_prompt(modo, base=None):
    """Texto del ``.md`` del modo (UTF-8)."""
    return (raiz_datos(base) / modo["prompt"]).read_text(encoding="utf-8")


def construir_prompt(plantilla, codigo, pregunta, maximo=MAX_CODIGO):
    """Rellena ``{codigo}`` y ``{pregunta}`` de la plantilla (sin ``format``: el codigo lleva llaves).

    El codigo largo se recorta y se dice en el propio prompt, para que el modelo no
    explique como si fuera completo. Si la plantilla no usa un marcador, no se anade.
    """
    codigo = (codigo or "").strip()
    if len(codigo) > maximo:
        codigo = codigo[:maximo].rstrip() + "\n[... código recortado ...]"
    pregunta = (pregunta or "").strip()
    valores = {"codigo": codigo, "pregunta": pregunta}
    # Una sola pasada: si el codigo trae el texto «{pregunta}», no se vuelve a sustituir
    return re.sub(r"\{(codigo|pregunta)\}", lambda m: valores[m.group(1)], plantilla).strip()


# --- Ajustes de Handy ---

def extraer_previo(ajustes):
    """Valores actuales de las claves que cambia un modo de voz.

    Solo estan las claves que existen: restaurar borra las que no estaban (``null`` es un
    valor y se conserva; «ausente» no).
    """
    return {k: ajustes[k] for k in CLAVES_HANDY if k in ajustes}


def tiene_prompt(ajustes, ident=PROMPT_LIMPIEZA):
    prompts = ajustes.get("post_process_prompts")
    return isinstance(prompts, list) and any(
        isinstance(p, dict) and p.get("id") == ident for p in prompts)


def aplicar_voz(ajustes, lanzador, prompt=PROMPT_LIMPIEZA):
    """Pone en ``ajustes`` lo que necesita un modo de voz. Devuelve el valor previo.

    Pega con el lanzador (``external_script``), no toca el portapapeles despues y usa el
    prompt de limpieza. Si ese prompt no existe en Handy no cambia nada y lanza ``ValueError``.
    """
    if not tiene_prompt(ajustes, prompt):
        raise ValueError(f"Handy no tiene el prompt «{prompt}»")
    previo = extraer_previo(ajustes)
    ajustes["paste_method"] = "external_script"
    ajustes["external_script_path"] = str(lanzador)
    ajustes["clipboard_handling"] = "dont_modify"
    ajustes["post_process_selected_prompt_id"] = prompt
    return previo


def restaurar(ajustes, previo):
    """Deja las cuatro claves como estaban antes del modo de voz (borra las que no existian)."""
    for clave in CLAVES_HANDY:
        if clave in previo:
            ajustes[clave] = previo[clave]
        else:
            ajustes.pop(clave, None)
    return ajustes


def apunta_al_lanzador(ajustes, lanzador):
    ruta = str(ajustes.get("external_script_path") or "")
    return (ajustes.get("paste_method") == "external_script"
            and bool(ruta) and os.path.normcase(ruta) == os.path.normcase(str(lanzador)))


def handy_coincide(ajustes, modo, lanzador):
    """True si los ajustes de Handy son los que corresponden a ``modo``.

    Voz: pega con nuestro lanzador y no pisa el portapapeles. Resto: Handy no apunta al
    lanzador (si apuntara, el dictado iria al script con el modo Libre).
    """
    if es_modo_voz(modo):
        return (apunta_al_lanzador(ajustes, lanzador)
                and ajustes.get("clipboard_handling") == "dont_modify")
    return not apunta_al_lanzador(ajustes, lanzador)


# --- Estado del modo (estado.json, junto a «lector») ---

CLAVE_MODO = "modo_asistente"    # id del modo activo
CLAVE_PREVIO = "handy_previo"    # ajustes de Handy de antes del primer modo de voz


# --- Canal hacia el lector ---

def ruta_peticion(base=None):
    return (Path(base) if base else base_sistema()) / "lector-peticion.json"


def escribir_peticion(texto, tipo="leer", base=None):
    """Deja una peticion para el lector (escritura atomica). True si se escribio.

    ``tipo``: ``leer`` (lo dice por su camino normal) o ``aviso`` (pildora con el mensaje).
    """
    ruta = ruta_peticion(base)
    tmp = ruta.with_name(ruta.name + ".tmp")
    datos = {"tipo": tipo, "texto": texto, "creada": time.time(), "id": time.time_ns()}
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False)
        os.replace(tmp, ruta)
        return True
    except OSError:
        log.exception("No se pudo escribir la peticion al lector")
        return False


def tomar_peticion(base=None, edad_max=EDAD_MAX_PETICION_S):
    """Lee y BORRA la peticion pendiente. ``dict`` o None (no hay, ilegible o demasiado vieja)."""
    ruta = ruta_peticion(base)
    try:
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        datos = None  # a medias o corrupta: se borra para no quedarse en bucle
    try:
        os.remove(ruta)
    except OSError:
        pass
    if not isinstance(datos, dict) or datos.get("tipo") not in ("leer", "aviso"):
        return None
    texto = datos.get("texto")
    if not isinstance(texto, str) or not texto.strip():
        return None
    try:
        if time.time() - float(datos.get("creada", 0)) > edad_max:
            return None
    except (TypeError, ValueError):
        return None
    return {"tipo": datos["tipo"], "texto": texto}

