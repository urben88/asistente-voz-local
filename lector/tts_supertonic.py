"""Supertonic 3 (Supertone): TTS multilingüe de ~99M parámetros con ONNX Runtime en CPU.

Adaptado del ejemplo oficial ``py/helper.py`` de supertone-inc/supertonic (archivado en
github.com/supertone-oss-archive/supertonic). Solo usa ``numpy`` y ``onnxruntime``
(``onnxruntime`` ya viene con ``kokoro-onnx``). Nunca usa CUDA: no gasta VRAM.

Modelo: Hugging Face ``supertone-oss-archive/supertonic-3`` (revisión fijada), licencia
OpenRAIL-M. Carpeta esperada: ``<dir_modelo>/onnx/*`` y ``<dir_modelo>/voice_styles/*.json``.

Descarga:  python tts_supertonic.py --descargar <dir_modelo>
"""

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from unicodedata import normalize

import numpy as np

REPO = "supertone-oss-archive/supertonic-3"
REVISION = "aafc6e32416a594460b32413efc49d7fe4ce6d46"
URL_BASE = f"https://huggingface.co/{REPO}/resolve/{REVISION}/"

IDIOMAS = ["en", "ko", "ja", "ar", "bg", "cs", "da", "de", "el", "es", "et", "fi", "fr",
           "hi", "hr", "hu", "id", "it", "lt", "lv", "nl", "pl", "pt", "ro", "ru", "sk",
           "sl", "sv", "tr", "uk", "vi", "na"]

VOCES = ["M1", "M2", "M3", "M4", "M5", "F1", "F2", "F3", "F4", "F5"]

# (ruta relativa, bytes, sha256 o None). Los tres modelos grandes se verifican con sha256.
ARCHIVOS = [
    ("onnx/duration_predictor.onnx", 3700147,
     "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
    ("onnx/text_encoder.onnx", 36416150,
     "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
    ("onnx/vector_estimator.onnx", 256534781,
     "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c"),
    ("onnx/vocoder.onnx", 101424195,
     "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba"),
    ("onnx/tts.json", 8253, None),
    ("onnx/unicode_indexer.json", 277676, None),
    ("voice_styles/F1.json", 292046, None),
    ("voice_styles/F2.json", 292423, None),
    ("voice_styles/F3.json", 290794, None),
    ("voice_styles/F4.json", 291808, None),
    ("voice_styles/F5.json", 291479, None),
    ("voice_styles/M1.json", 291748, None),
    ("voice_styles/M2.json", 292055, None),
    ("voice_styles/M3.json", 290198, None),
    ("voice_styles/M4.json", 291522, None),
    ("voice_styles/M5.json", 291469, None),
]

_EMOJIS = re.compile(
    "[\U0001f600-\U0001f64f\U0001f300-\U0001f5ff\U0001f680-\U0001f6ff\U0001f700-\U0001f77f"
    "\U0001f780-\U0001f7ff\U0001f800-\U0001f8ff\U0001f900-\U0001f9ff\U0001fa00-\U0001fa6f"
    "\U0001fa70-\U0001faff☀-⛿✀-➿\U0001f1e6-\U0001f1ff]+", flags=re.UNICODE)

_REEMPLAZOS = {
    "–": "-", "‑": "-", "—": "-", "_": " ", "“": '"', "”": '"',
    "‘": "'", "’": "'", "´": "'", "`": "'", "[": " ", "]": " ", "|": " ",
    "/": " ", "#": " ", "→": " ", "←": " ",
}


def _preparar_texto(texto, idioma):
    """Normaliza el texto como el ejemplo oficial y lo envuelve en ``<idioma>...</idioma>``."""
    if idioma not in IDIOMAS:
        raise ValueError(f"Idioma no soportado por Supertonic: {idioma}")
    texto = normalize("NFKD", texto)
    texto = _EMOJIS.sub("", texto)
    for k, v in _REEMPLAZOS.items():
        texto = texto.replace(k, v)
    texto = re.sub(r"[♥☆♡©\\]", "", texto)
    for k, v in ((" ,", ","), (" .", "."), (" !", "!"), (" ?", "?"), (" ;", ";"),
                 (" :", ":"), (" '", "'")):
        texto = texto.replace(k, v)
    for comillas in ('""', "''", "``"):
        while comillas in texto:
            texto = texto.replace(comillas, comillas[0])
    texto = re.sub(r"\s+", " ", texto).strip()
    if not re.search(r"[.!?;:,'\"')\]}…。」』】〉》›»]$", texto):
        texto += "."
    return f"<{idioma}>{texto}</{idioma}>"


def _mascara(longitudes, maximo=None):
    maximo = maximo or int(longitudes.max())
    ids = np.arange(0, maximo)
    m = (ids < np.expand_dims(longitudes, axis=1)).astype(np.float32)
    return m.reshape(-1, 1, maximo)


def _mascara_latente(long_wav, base, compresion):
    tam = base * compresion
    return _mascara((long_wav + tam - 1) // tam)


def trocear_texto(texto, maximo=300):
    """Parte el texto en trozos de hasta ``maximo`` caracteres, por párrafos y frases."""
    trozos = []
    for parrafo in (p.strip() for p in re.split(r"\n\s*\n+", texto.strip())):
        if not parrafo:
            continue
        frases = re.split(r"(?<=[.!?])\s+", parrafo)
        actual = ""
        for frase in frases:
            if len(actual) + len(frase) + 1 <= maximo:
                actual += (" " if actual else "") + frase
            else:
                if actual:
                    trozos.append(actual.strip())
                actual = frase
        if actual:
            trozos.append(actual.strip())
    return trozos


class Supertonic:
    """Cuatro sesiones ONNX en CPU + una voz (estilo) cargada desde JSON."""

    def __init__(self, dir_modelo, voz="M1", hilos=0):
        import onnxruntime as ort

        dir_modelo = Path(dir_modelo)
        onnx = dir_modelo / "onnx"
        opciones = ort.SessionOptions()
        if hilos:
            opciones.intra_op_num_threads = int(hilos)
        proveedores = ["CPUExecutionProvider"]  # nunca CUDA: el lector no debe usar la GPU

        def cargar(nombre):
            return ort.InferenceSession(str(onnx / nombre), sess_options=opciones,
                                        providers=proveedores)

        with open(onnx / "tts.json", "r", encoding="utf-8") as f:
            cfg = json.load(f)
        with open(onnx / "unicode_indexer.json", "r", encoding="utf-8") as f:
            self._indexador = json.load(f)
        self._dp = cargar("duration_predictor.onnx")
        self._enc = cargar("text_encoder.onnx")
        self._vec = cargar("vector_estimator.onnx")
        self._voc = cargar("vocoder.onnx")
        self.sr = int(cfg["ae"]["sample_rate"])
        self._base = cfg["ae"]["base_chunk_size"]
        self._compresion = cfg["ttl"]["chunk_compress_factor"]
        self._ldim = cfg["ttl"]["latent_dim"]
        self.estilo_ttl, self.estilo_dp = self._cargar_estilo(dir_modelo / "voice_styles" / f"{voz}.json")

    @staticmethod
    def _cargar_estilo(ruta):
        with open(ruta, "r", encoding="utf-8") as f:
            datos = json.load(f)
        ttl, dp = datos["style_ttl"], datos["style_dp"]
        a = np.array(ttl["data"], dtype=np.float32).reshape(1, ttl["dims"][1], ttl["dims"][2])
        b = np.array(dp["data"], dtype=np.float32).reshape(1, dp["dims"][1], dp["dims"][2])
        return a, b

    def _ids(self, texto):
        valores = [self._indexador[ord(c)] for c in texto]
        ids = np.array([valores], dtype=np.int64)
        longitud = np.array([len(valores)], dtype=np.int64)
        return ids, _mascara(longitud)

    def _inferir(self, texto, idioma, pasos, velocidad):
        ids, mascara = self._ids(_preparar_texto(texto, idioma))
        dur, *_ = self._dp.run(None, {"text_ids": ids, "style_dp": self.estilo_dp,
                                      "text_mask": mascara})
        dur = dur / velocidad
        emb, *_ = self._enc.run(None, {"text_ids": ids, "style_ttl": self.estilo_ttl,
                                       "text_mask": mascara})
        long_wav = (dur * self.sr).astype(np.int64)
        tam = self._base * self._compresion
        largo = int(((dur.max() * self.sr + tam - 1) / tam))
        mascara_lat = _mascara_latente(long_wav, self._base, self._compresion)
        xt = np.random.randn(1, self._ldim * self._compresion, largo).astype(np.float32)
        xt = xt * mascara_lat
        total = np.array([pasos], dtype=np.float32)
        for paso in range(pasos):
            xt, *_ = self._vec.run(None, {
                "noisy_latent": xt, "text_emb": emb, "style_ttl": self.estilo_ttl,
                "text_mask": mascara, "latent_mask": mascara_lat,
                "current_step": np.array([paso], dtype=np.float32), "total_step": total})
        wav, *_ = self._voc.run(None, {"latent": xt})
        return np.asarray(wav, dtype=np.float32).reshape(-1)

    def sintetizar(self, texto, idioma="es", pasos=8, velocidad=1.05, pausa_trozos=0.3):
        """Texto -> audio float32 mono a ``self.sr``. Trozos largos con una pausa entre ellos."""
        maximo = 120 if idioma in ("ko", "ja") else 300
        trozos = trocear_texto(texto, maximo)
        salida = []
        for i, trozo in enumerate(trozos):
            if i:
                salida.append(np.zeros(int(pausa_trozos * self.sr), dtype=np.float32))
            salida.append(self._inferir(trozo, idioma, pasos, velocidad))
        return np.concatenate(salida) if salida else np.zeros(0, dtype=np.float32)


# --- Descarga del modelo ---

def _sha256(ruta):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def _correcto(ruta, tam, sha):
    if not ruta.is_file() or ruta.stat().st_size != tam:
        return False
    return sha is None or _sha256(ruta) == sha


def instalado(dir_modelo, voz="M1"):
    """True si el modelo y la voz pedida están completos en ``dir_modelo``."""
    dir_modelo = Path(dir_modelo)
    for ruta, tam, _sha in ARCHIVOS:
        if ruta.startswith("onnx/") or ruta == f"voice_styles/{voz}.json":
            p = dir_modelo / ruta
            if not p.is_file() or p.stat().st_size != tam:
                return False
    return True


def descargar(dir_modelo, avisar=print):
    """Descarga y verifica el modelo (≈ 400 MB). Lanza OSError/ValueError si falla."""
    dir_modelo = Path(dir_modelo)
    for ruta, tam, sha in ARCHIVOS:
        destino = dir_modelo / ruta
        if _correcto(destino, tam, sha):
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        avisar(f"Descargando {ruta} ({tam / 1e6:.1f} MB)…")
        parcial = destino.with_name(destino.name + ".part")
        req = urllib.request.Request(URL_BASE + ruta, headers={"User-Agent": "asistente-voz-local"})
        with urllib.request.urlopen(req, timeout=60) as r, open(parcial, "wb") as f:
            while True:
                bloque = r.read(1 << 20)
                if not bloque:
                    break
                f.write(bloque)
        if not _correcto(parcial, tam, sha):
            parcial.unlink(missing_ok=True)
            raise ValueError(f"Descarga corrupta: {ruta}")
        os.replace(parcial, destino)
    avisar("Supertonic listo")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Descarga del modelo Supertonic 3")
    ap.add_argument("--descargar", metavar="DIR_MODELO", required=True)
    args = ap.parse_args()
    try:
        descargar(args.descargar)
    except (OSError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
