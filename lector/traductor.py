"""Motor de traduccion local EN<->ES con NLLB-200 en CTranslate2 int8 (spec 24).

Los modelos viven en ``<BASE>/traductor/<id>`` y se cargan una sola vez por proceso
(``asistente()``): asi la pestaña del traductor abre y traduce al instante, sin volver a
leer 600 MB de disco cada vez.

Por defecto corre en **CPU**: int8 traduce una frase en milisegundos y no gasta VRAM, que
es lo que necesitan el dictado y el asistente. Con ``dispositivo="cuda"`` usa la GPU y, si
faltan cuBLAS/cuDNN, vuelve sola a CPU dejando el motivo en ``motivo``.

Uso como script (lo llama ``descargar``):
  python traductor.py --descargar nllb-600m <carpeta>
"""

import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger("traductor")

ES_WINDOWS = sys.platform == "win32"
SIN_VENTANA = 0x08000000 if ES_WINDOWS else 0
URL_HF = "https://huggingface.co/{repo}/resolve/main/{archivo}"
MAX_CARACTERES = 4000
TIMEOUT_DESCARGA = 120
TIMEOUT_INSTALAR = 3600

# NLLB usa codigos FLORES-200, no "en"/"es"
IDIOMAS = {"es": "spa_Latn", "en": "eng_Latn"}
NOMBRES = {"es": "Español", "en": "English"}

# Catalogo comprobado con la API de Hugging Face (ficheros y tamaños reales).
# Los dos repos tienen sentencepiece.bpe.model, asi que se cargan igual.
MODELOS = [
    {
        "id": "nllb-600m",
        "nombre": "NLLB 200 · 600M (ligero)",
        "repo": "luigi000/nllb-200-distilled-600M-ct2-int8",
        "archivos": ["model.bin", "config.json", "shared_vocabulary.json",
                     "sentencepiece.bpe.model"],
        "mb": 630,
        "detalle": "Lo normal: rápido y correcto en frases sueltas. Licencia CC-BY-NC-4.0.",
    },
    {
        "id": "nllb-1.3b",
        "nombre": "NLLB 200 · 1.3B (calidad)",
        "repo": "JustFrederik/nllb-200-distilled-1.3B-ct2-int8",
        "archivos": ["model.bin", "config.json", "shared_vocabulary.txt",
                     "sentencepiece.bpe.model"],
        "mb": 1400,
        "detalle": "Más fino en matices; tarda el doble. Licencia CC-BY-NC-4.0.",
    },
]

# No cortar la frase en "Mr." o "e.g."
ABREVIATURAS = {"mr.", "mrs.", "ms.", "dr.", "dra.", "sr.", "sra.", "st.", "vs.", "etc.",
                "ej.", "e.g.", "i.e.", "a.m.", "p.m.", "no.", "núm.", "pag.", "pág."}


class ErrorTraductor(Exception):
    """Fallo con un mensaje corto y entendible para la ventana."""


def _base_sistema():
    if ES_WINDOWS:
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "asistente-voz-local"
    datos = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(datos) / "asistente-voz-local"


# --- Catalogo y rutas ---

def modelos():
    return [dict(m) for m in MODELOS]


def modelo_por_id(ident):
    for modelo in MODELOS:
        if modelo["id"] == ident:
            return dict(modelo)
    return None


def modelo_por_defecto():
    return MODELOS[0]["id"]


def carpeta(base, ident):
    return Path(base or _base_sistema()) / "traductor" / str(ident)


def instalado(base, ident):
    """MB del ``model.bin`` si esta descargado, o None."""
    ruta = carpeta(base, ident) / "model.bin"
    try:
        return round(ruta.stat().st_size / 1_000_000, 1)
    except OSError:
        return None


# --- Frases ---

def _es_abreviatura(frase):
    ultima = frase.split()[-1].lower() if frase.split() else ""
    return ultima in ABREVIATURAS


def trocear(texto):
    """[[frase, ...], ...] por parrafo: traduce de a una y respeta los cortes de parrafo."""
    parrafos = []
    for bloque in re.split(r"\n\s*|\n", texto or ""):
        bloque = bloque.strip()
        if not bloque:
            continue
        frases, inicio = [], 0
        for encontrado in re.finditer(r"[.!?…]+[\"'»)\]]*(\s+|$)", bloque):
            posible = bloque[inicio:encontrado.end()].strip()
            if not posible or _es_abreviatura(posible):
                continue
            frases.append(posible)
            inicio = encontrado.end()
        resto = bloque[inicio:].strip()
        if resto:
            frases.append(resto)
        if frases:
            parrafos.append(frases)
    return parrafos


# --- Motor ---

class Traductor:
    """Un modelo NLLB cargado. ``motor`` y ``sp`` se pueden inyectar en las pruebas."""

    def __init__(self, carpeta, dispositivo="cpu", motor=None, sp=None):
        self.ruta = Path(carpeta)
        self.dispositivo = "cpu" if not dispositivo or dispositivo == "auto" else dispositivo
        self.motivo = ""
        self._motor = motor
        self._sp = sp
        self._cargado = bool(motor is not None and sp is not None)
        # RLock: traducir() vuelve a tomarlo después de cargar (y entre dos Enter rápidos
        # el modelo se carga UNA sola vez, no dos)
        self._candado = threading.RLock()

    @property
    def cargado(self):
        return self._cargado

    def cargar(self):
        """Lee el modelo del disco. ``ErrorTraductor`` con el motivo si no puede."""
        with self._candado:
            if self._cargado:
                return
            if not (self.ruta / "model.bin").is_file():
                raise ErrorTraductor("Falta el modelo de traducción: "
                                     "descárgalo en el panel (Traducción)")
            if self._motor is None:
                self._motor = self._crear_motor()
            if self._sp is None:
                ruta_sp = self.ruta / "sentencepiece.bpe.model"
                if not ruta_sp.is_file():
                    raise ErrorTraductor("El modelo está incompleto: falta "
                                         "sentencepiece.bpe.model")
                try:
                    import sentencepiece as spm
                except ImportError as e:
                    raise ErrorTraductor("Falta sentencepiece en el entorno del lector") from e
                self._sp = spm.SentencePieceProcessor(model_file=str(ruta_sp))
            self._cargado = True

    def _crear_motor(self):
        try:
            import ctranslate2
        except ImportError as e:
            raise ErrorTraductor("Falta ctranslate2 en el entorno del lector") from e
        hilos = max(1, (os.cpu_count() or 4) // 2)
        if self.dispositivo != "cpu":
            try:
                return ctranslate2.Translator(str(self.ruta), device=self.dispositivo,
                                              compute_type="int8_float16", inter_threads=1,
                                              intra_threads=hilos)
            except Exception as e:  # falta cuBLAS/cuDNN, GPU ocupada, driver viejo...
                log.warning("GPU no disponible para NLLB (%s): sigo en CPU", e)
                self.motivo = "GPU no disponible: traduce en CPU"
        try:
            return ctranslate2.Translator(str(self.ruta), device="cpu", compute_type="int8",
                                          inter_threads=1, intra_threads=hilos)
        except Exception as e:
            raise ErrorTraductor(f"No se pudo cargar el modelo: {e}") from e

    def _una(self, frase, origen, destino, beam_size=2):
        tokens = [IDIOMAS[origen]] + self._sp.encode(frase, out_type=str) + ["</s>"]
        resultado = self._motor.translate_batch([tokens],
                                                target_prefix=[[IDIOMAS[destino]]],
                                                beam_size=beam_size)
        piezas = [t for t in resultado[0].hypotheses[0] if t != IDIOMAS[destino]]
        return self._sp.decode(piezas).strip()

    def traducir(self, texto, origen="en", destino="es"):
        """Traduce ``texto`` frase a frase; conserva los parrafos."""
        texto = (texto or "").strip()
        if not texto:
            return ""
        if origen == destino:
            return texto
        if origen not in IDIOMAS or destino not in IDIOMAS:
            raise ErrorTraductor(f"No sé traducir de {origen} a {destino}")
        if len(texto) > MAX_CARACTERES:
            raise ErrorTraductor(f"Texto demasiado largo ({len(texto)} de {MAX_CARACTERES} "
                                 "caracteres): selecciona un trozo")
        self.cargar()
        with self._candado:
            salida = []
            for parrafo in trocear(texto):
                salida.append(" ".join(self._una(f, origen, destino) for f in parrafo))
        return "\n".join(salida)

    def traducir_trozo(self, texto, origen="en", destino="es"):
        """Traduce un trozo suelto (una combinación de palabras) como una sola unidad.

        No se trocea por frases: si elegiste "raining cats and dogs" se traduce entero de
        una vez, que es lo que hace falta para ver qué significa el conjunto.
        """
        texto = (texto or "").strip()
        if not texto:
            return ""
        if origen == destino:
            return texto
        if origen not in IDIOMAS or destino not in IDIOMAS:
            raise ErrorTraductor(f"No sé traducir de {origen} a {destino}")
        self.cargar()
        with self._candado:
            return self._una(texto, origen, destino, beam_size=2)

    def traducir_palabra(self, palabra, origen="en", destino="es"):
        """Glosa de diccionario de la palabra sola, sin contexto.

        No se le pasa la frase: el sentido que tiene la palabra *en esa frase* lo dan la
        traducción de la oración y la explicación. Sirve para saber qué quiere decir la
        palabra, no para resolver la ambigüedad del contexto.
        """
        palabra = (palabra or "").strip()
        if not palabra or origen == destino:
            return ""
        if origen not in IDIOMAS or destino not in IDIOMAS:
            raise ErrorTraductor(f"No sé traducir de {origen} a {destino}")
        self.cargar()
        with self._candado:
            salida = self._una(palabra, origen, destino, beam_size=1)
        # El modelo a veces devuelve "- palabra" o comillas al traducir una sola palabra
        salida = re.sub(r"^[\s\-–—•*:¿¡\"'«»]+|[\s\"'«»]+$", "", salida or "")
        return salida.strip()


_CACHE = {}
_CANDADO_CACHE = threading.Lock()


def asistente(base=None, ident=None, dispositivo="cpu"):
    """Traductor cacheado por (carpeta, modelo, dispositivo): el modelo queda caliente."""
    ident = ident or modelo_por_defecto()
    clave = (str(carpeta(base, ident)), dispositivo)
    with _CANDADO_CACHE:
        if clave not in _CACHE:
            _CACHE[clave] = Traductor(carpeta(base, ident), dispositivo=dispositivo)
        return _CACHE[clave]


def olvidar():
    """Suelta los modelos cargados (lo usa el interruptor del panel al apagarse)."""
    with _CANDADO_CACHE:
        _CACHE.clear()


# --- Descarga ---

def _bajar_archivo(url, destino, progreso=None, nombre=""):
    """Baja ``url`` a ``destino`` (via ``.parcial``) con un reintento. (ok, mensaje)."""
    parcial = destino.with_suffix(destino.suffix + ".parcial")
    for intento in (1, 2):
        try:
            peticion = urllib.request.Request(url, headers={"User-Agent": "asistente-voz-local"})
            with urllib.request.urlopen(peticion, timeout=TIMEOUT_DESCARGA) as respuesta:
                total = int(respuesta.headers.get("Content-Length") or 0)
                leido = 0
                with open(parcial, "wb") as salida:
                    while True:
                        trozo = respuesta.read(1 << 20)
                        if not trozo:
                            break
                        salida.write(trozo)
                        leido += len(trozo)
                        if progreso and total:
                            progreso(f"{nombre} {int(leido * 100 / total)} %")
            if total and parcial.stat().st_size != total:
                raise OSError(f"faltan datos ({parcial.stat().st_size} de {total})")
            os.replace(parcial, destino)
            return True, ""
        except (urllib.error.URLError, OSError, ValueError) as e:
            log.warning("Descarga de %s fallida (intento %d): %s", url, intento, e)
            mensaje = str(e)
            try:
                parcial.unlink()
            except OSError:
                pass
    return False, mensaje


def _bajar_modelo(modelo, destino, progreso=None):
    """Baja todos los ficheros del modelo. (ok, mensaje)."""
    destino = Path(destino)
    try:
        destino.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return False, f"no se pudo crear {destino}: {e}"
    for archivo in modelo["archivos"]:
        if progreso:
            progreso(f"Descargando {modelo['nombre']}…")
        url = URL_HF.format(repo=modelo["repo"], archivo=archivo)
        ok, mensaje = _bajar_archivo(url, Path(destino) / archivo, progreso, modelo["nombre"])
        if not ok:
            return False, f"{archivo}: {mensaje}"
    return True, ""


def _correr_descarga(comando, avisar):
    """Corre el hijo que baja el modelo leyendo su salida línea a línea (el progreso).

    ``subprocess.run(capture_output=True)`` se comía el porcentaje que imprime el hijo: con
    ``Popen`` y ``stdout=PIPE`` cada línea con contenido va a ``avisar(texto)``, que es lo
    que el panel muestra. Devuelve ``(ok, detalle)``; nunca lanza.
    """
    try:
        proceso = subprocess.Popen(comando, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace",
                                   creationflags=SIN_VENTANA, stdin=subprocess.DEVNULL)
    except (OSError, ValueError) as e:
        return False, str(e)
    lineas = []
    limite = time.monotonic() + TIMEOUT_INSTALAR
    try:
        for linea in proceso.stdout:
            linea = linea.strip()
            if linea:
                lineas.append(linea)
                try:
                    avisar(linea)
                except Exception:  # un aviso roto no puede tumbar la descarga
                    log.debug("Fallo el aviso de progreso", exc_info=True)
            if time.monotonic() > limite:
                proceso.kill()
                proceso.wait()
                return False, f"tardó más de {TIMEOUT_INSTALAR} s"
        try:
            proceso.wait(timeout=max(1, int(limite - time.monotonic()) + 1))
        except subprocess.TimeoutExpired:
            proceso.kill()
            proceso.wait()
            return False, f"tardó más de {TIMEOUT_INSTALAR} s"
    except OSError as e:
        try:
            proceso.kill()
            proceso.wait()
        except OSError:
            pass
        return False, str(e)
    finally:
        try:
            proceso.stdout.close()
        except (OSError, AttributeError):
            pass
    if proceso.returncode != 0:
        return False, (lineas[-1] if lineas else f"codigo {proceso.returncode}")
    return True, ""


def descargar(ident, base=None, progreso=None, python=None):
    """Descarga el modelo con el Python del entorno del lector. Nunca lanza: (ok, mensaje)."""
    modelo = modelo_por_id(ident)
    if modelo is None:
        return False, f"No conozco el modelo {ident}"
    destino = carpeta(base, ident)
    interprete = str(python or sys.executable)
    if not Path(interprete).is_file():
        return False, f"No encuentro el Python del entorno ({interprete})"
    avisar = progreso or (lambda _texto: None)
    try:
        destino.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return False, f"No se pudo crear {destino}: {e}"

    avisar(f"Descargando {modelo['nombre']} (~{modelo['mb']} MB)… si tarda, sigue en segundo plano")
    comando = [interprete, "-I", str(Path(__file__).resolve()), "--descargar", ident, str(destino)]
    ok, detalle = _correr_descarga(comando, avisar)
    if not ok:
        log.warning("Fallo descargando %s: %s", ident, detalle)
        return False, f"No se pudo descargar {modelo['nombre']}: {detalle}"
    mb = instalado(base, ident)
    if mb is None:
        return False, f"No se pudo descargar {modelo['nombre']}: falta model.bin en {destino}"
    return True, f"{modelo['nombre']} descargado ({mb:g} MB)"


def _main(argv):
    # La consola de Windows puede no ser UTF-8: los mensajes llevan acentos y «·»
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    if len(argv) < 3 or argv[0] != "--descargar":
        print("Uso: traductor.py --descargar <modelo> <carpeta>")
        return 2
    modelo = modelo_por_id(argv[1])
    if modelo is None:
        print(f"Modelo desconocido: {argv[1]}")
        return 2
    ok, mensaje = _bajar_modelo(modelo, Path(argv[2]),
                                lambda texto: print(texto, flush=True))
    if not ok:
        print(f"Error: {mensaje}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(_main(sys.argv[1:]))
