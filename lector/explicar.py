"""Explicacion semantica de una frase traducida, con el modelo de Ollama (spec 24).

El analisis gramatical lo hace spaCy y es deterministico; esto es lo unico que necesita
un modelo generativo: decir que significa la frase y por que esta escrita asi.

Reusa `modo_asistente.preguntar_ollama` (misma conexion y mismos mensajes de error que el
resto de la app) y el modelo que el panel ya tiene elegido: no se instala otro modelo.

Las respuestas se cachean por frase: volver a mirar la misma frase es instantaneo.
"""

import logging
import re
import sys
import threading
from pathlib import Path

DIR = Path(__file__).resolve().parent

# El panel (estado.py) vive en la carpeta hermana, instalada o en el repo
_PANEL = DIR.parent / "panel"
if _PANEL.is_dir() and str(_PANEL) not in sys.path:
    sys.path.append(str(_PANEL))

import modo_asistente  # noqa: E402  (reusa preguntar_ollama, modelo_ollama, ErrorModo)
import modos  # noqa: E402  (raiz_datos: donde estan config/ y prompts/)

log = logging.getLogger("explicar")

ARCHIVO = Path("prompts") / "traducir-explicar.md"
MAX_SALIDA = 1200
MAX_CACHE = 200

_CACHE = {}
_CANDADO = threading.Lock()

NOMBRES = {"es": "español", "en": "inglés"}


class ErrorExplicacion(modo_asistente.ErrorModo):
    """Mismo trato que los errores del asistente: mensaje corto para la ventana."""


def _instruccion(base=None):
    """Lee el prompt del modo desde la copia instalada o la del repo."""
    for raiz in (modos.raiz_datos(base), DIR.parent):
        ruta = Path(raiz) / ARCHIVO
        try:
            return ruta.read_text(encoding="utf-8")
        except OSError:
            continue
    raise ErrorExplicacion("Falta prompts/traducir-explicar.md")


def _armar_prompt(instruccion, texto, traduccion, idioma, resumen, trozo="",
                  traduccion_trozo=""):
    idioma = idioma if idioma in NOMBRES else "en"
    prompt = (f"{instruccion.strip()}\n\n"
              f"FRASE ORIGINAL ({NOMBRES[idioma]}): {texto}\n"
              f"TRADUCCION: {traduccion}\n"
              f"RESUMEN GRAMATICAL: {resumen or '(no disponible)'}\n")
    if trozo:
        prompt += (f"TROZO ELEGIDO: {trozo}\n"
                   f"TRADUCCION DEL TROZO: {traduccion_trozo or '(no disponible)'}\n\n"
                   "Explicá qué significa ese trozo dentro de la frase y por qué esa "
                   "combinación funciona así en el idioma original.\n\n")
    return prompt + "Explicación: "


def _limpiar(texto):
    """Quita markdown y razonamiento, junta espacios y corta en una frase entera."""
    limpio = modo_asistente.limpiar_respuesta(texto or "")
    limpio = re.sub(r"```.*?```", "", limpio, flags=re.DOTALL)
    limpio = re.sub(r"\*\*(.+?)\*\*", r"\1", limpio)
    limpio = re.sub(r"[`*_#]+", "", limpio)
    limpio = re.sub(r"(?m)^\s*[-•]\s+", "", limpio)
    limpio = re.sub(r"[ \t]+", " ", limpio)
    limpio = re.sub(r"\n{3,}", "\n\n", limpio).strip()
    if len(limpio) <= MAX_SALIDA:
        return limpio
    corte = limpio[:MAX_SALIDA]
    ultimo = max(corte.rfind("."), corte.rfind("\n"))
    return (corte[:ultimo + 1] if ultimo > MAX_SALIDA // 2 else corte).strip()


def _guardar(clave, valor):
    with _CANDADO:
        _CACHE[clave] = valor
        while len(_CACHE) > MAX_CACHE:
            _CACHE.pop(next(iter(_CACHE)))


def limpiar_cache():
    with _CANDADO:
        _CACHE.clear()


def explicar(texto, traduccion, idioma="en", resumen="", *, preguntar=None, modelo=None,
             base=None, trozo="", traduccion_trozo=""):
    """Explicación en español de la frase (o de un trozo elegido dentro de ella).

    Con ``trozo`` explica la combinación de palabras dentro de la frase: qué significa
    como unidad y por qué funciona así en el idioma original.
    Propaga ``ErrorModo`` con el motivo si falla.
    """
    texto = (texto or "").strip()
    traduccion = (traduccion or "").strip()
    if not texto or not traduccion:
        return ""

    clave = (texto, traduccion, idioma, resumen or "", trozo or "", traduccion_trozo or "")
    with _CANDADO:
        if clave in _CACHE:
            return _CACHE[clave]

    preguntar = preguntar or modo_asistente.preguntar_ollama
    modelo = modelo or modo_asistente.modelo_ollama()
    prompt = _armar_prompt(_instruccion(base), texto, traduccion, idioma, resumen,
                           trozo, traduccion_trozo)
    respuesta = _limpiar(preguntar(modelo, prompt))
    if respuesta:
        _guardar(clave, respuesta)
    return respuesta
