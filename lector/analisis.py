"""Analisis gramatical con spaCy: categorias, morfologia y funcion (spec 24).

Esto es gramatica deterministica, no un modelo generativo: sale en milisegundos y no
inventa. Un modelo de traduccion (NLLB) devuelve texto, no etiquetas; por eso las dos
cosas van separadas.

Las etiquetas de spaCy se traducen al español (`categoria`, `rol`, `morfologia`) porque
lo que se lee es una ficha para estudiar, no un arbol de dependencias.

Ojo con dos detalles reales de los modelos `_sm`:
  - En ingles "yesterday" sale como NOUN con `npadvmod`; se reconoce como adverbio por
    la lista de adverbios, no por su categoria.
  - En español la raíz de una copulativa no es el verbo: «Es muy rápido» tiene ROOT en
    «rápido» (adjetivo) y «fui» sale como AUX/`cop` aunque sea un verbo léxico. Por eso la
    función de ROOT y de `cop` mira la categoría y el lema, no sólo la etiqueta.
"""

import logging
import threading
import unicodedata

log = logging.getLogger("analisis")

IDIOMAS = {"es": "Español", "en": "English"}
MODELOS = {"en": "en_core_web_sm", "es": "es_core_news_sm"}
MAX_CARACTERES = 1200

CATEGORIAS = {
    "VERB": "verbo", "AUX": "verbo auxiliar", "NOUN": "sustantivo",
    "PROPN": "nombre propio", "ADJ": "adjetivo", "ADV": "adverbio",
    "DET": "determinante", "PRON": "pronombre", "ADP": "preposición",
    "CCONJ": "conjunción", "SCONJ": "conjunción", "NUM": "numeral",
    "PART": "partícula", "INTJ": "interjección", "PUNCT": "signo",
    "SYM": "símbolo", "X": "otro", "SPACE": "espacio",
}

TIEMPOS = {"Past": "pasado", "Pres": "presente", "Fut": "futuro", "Imp": "imperfecto",
           "Cnd": "condicional", "Pqp": "pluscuamperfecto"}
MODOS = {"Ind": "indicativo", "Sub": "subjuntivo", "Imp": "imperativo",
         "Cnd": "condicional", "Inf": "infinitivo"}
FORMAS = {"Fin": "conjugado", "Inf": "infinitivo", "Ger": "gerundio", "Part": "participio"}
GENEROS = {"Masc": "masculino", "Fem": "femenino", "Neut": "neutro"}
NUMEROS = {"Sing": "singular", "Plur": "plural"}
GRADOS = {"Pos": "positivo", "Cmp": "comparativo", "Sup": "superlativo"}
TIEMPOS_TAG = {"VBD": "pasado", "VBN": "pasado", "VBZ": "presente", "VBP": "presente"}

ROLES = {
    "ROOT": "verbo principal", "nsubj": "sujeto", "nsubjpass": "sujeto paciente",
    "obj": "objeto directo", "dobj": "objeto directo", "iobj": "objeto indirecto",
    "obl": "complemento circunstancial", "advmod": "modificador adverbial",
    "npadvmod": "complemento de tiempo", "amod": "modificador adjetivo",
    "det": "determinante", "aux": "auxiliar", "auxpass": "auxiliar pasivo",
    "cop": "cópula", "conj": "conjunción", "cc": "conector", "prep": "preposición",
    "case": "preposición", "pobj": "complemento", "mark": "marcador",
    "punct": "puntuación", "xcomp": "complemento verbal", "acomp": "complemento verbal",
    "ccomp": "complemento verbal", "attr": "atributo", "appos": "aposición",
    "poss": "posesivo", "neg": "negación", "nummod": "numeral",
    "relcl": "oración relativa", "advcl": "oración subordinada", "compound": "compuesto",
    "expl": "expletivo", "prt": "partícula verbal", "quantmod": "modificador de cantidad",
}

# Tipo semantico de adverbio. Deterministico: si no esta, lo explica el LLM.
TIPOS_ADVERBIO = {
    "en": {
        "now": "tiempo", "today": "tiempo", "yesterday": "tiempo", "tomorrow": "tiempo",
        "tonight": "tiempo", "always": "tiempo", "never": "tiempo", "soon": "tiempo",
        "already": "tiempo", "still": "tiempo", "later": "tiempo", "before": "tiempo",
        "after": "tiempo", "then": "tiempo", "recently": "tiempo", "lately": "tiempo",
        "here": "lugar", "there": "lugar", "everywhere": "lugar", "outside": "lugar",
        "inside": "lugar", "above": "lugar", "below": "lugar", "nearby": "lugar",
        "away": "lugar", "home": "lugar",
        "quickly": "modo", "slowly": "modo", "well": "modo", "badly": "modo",
        "carefully": "modo", "easily": "modo", "quietly": "modo", "suddenly": "modo",
        "together": "modo", "hard": "modo",
        "very": "cantidad", "too": "cantidad", "quite": "cantidad", "almost": "cantidad",
        "enough": "cantidad", "more": "cantidad", "less": "cantidad", "much": "cantidad",
        "little": "cantidad", "really": "cantidad",
        "often": "frecuencia", "sometimes": "frecuencia", "rarely": "frecuencia",
        "usually": "frecuencia", "seldom": "frecuencia", "frequently": "frecuencia",
        "maybe": "duda", "perhaps": "duda", "probably": "duda", "possibly": "duda",
        "not": "negación", "no": "negación", "yes": "afirmación",
        "when": "interrogativo", "where": "interrogativo", "how": "interrogativo",
        "why": "interrogativo",
    },
    "es": {
        "hoy": "tiempo", "ayer": "tiempo", "mañana": "tiempo", "anoche": "tiempo",
        "siempre": "tiempo", "nunca": "tiempo", "ya": "tiempo", "todavia": "tiempo",
        "pronto": "tiempo", "luego": "tiempo", "antes": "tiempo", "despues": "tiempo",
        "ahora": "tiempo", "entonces": "tiempo", "recientemente": "tiempo",
        "aqui": "lugar", "alli": "lugar", "alla": "lugar", "cerca": "lugar",
        "lejos": "lugar", "arriba": "lugar", "abajo": "lugar", "dentro": "lugar",
        "fuera": "lugar", "enfrente": "lugar",
        "rapidamente": "modo", "lentamente": "modo", "bien": "modo", "mal": "modo",
        "cuidadosamente": "modo", "facilmente": "modo", "tranquilamente": "modo",
        "asi": "modo", "mejor": "modo", "peor": "modo",
        "muy": "cantidad", "demasiado": "cantidad", "bastante": "cantidad",
        "casi": "cantidad", "poco": "cantidad", "mucho": "cantidad", "mas": "cantidad",
        "menos": "cantidad", "tan": "cantidad",
        "a menudo": "frecuencia", "a veces": "frecuencia", "rara vez": "frecuencia",
        "normalmente": "frecuencia", "siempre": "frecuencia", "frecuentemente": "frecuencia",
        "quiza": "duda", "probablemente": "duda", "posiblemente": "duda", "tal vez": "duda",
        "no": "negación", "tampoco": "negación", "si": "afirmación",
        "cuando": "interrogativo", "donde": "interrogativo", "como": "interrogativo",
        "por que": "interrogativo",
    },
}

# Forma en la que se sabe que es de modo aunque no esté en el léxico
ADVERBIOS_LY = "ly"
ADVERBIOS_MENTE = "mente"
# Adverbios en -ly que NO son de modo: la regla de la forma no puede con ellos
ADVERBIOS_NO_MODO = {"only", "early", "daily", "weekly", "monthly", "yearly",
                     "likely", "nearly", "hardly"}

# Verbos que no son "verbo principal" aunque salgan como ROOT/AUX
COPULAS = {"be", "is", "are", "was", "were", "ser", "es", "son", "era", "fue", "estar",
           "esta", "estaba", "estuvo", "parecer", "parece"}


class ErrorAnalisis(Exception):
    """Fallo con un mensaje corto y entendible para la ventana."""


def _sin_acentos(texto):
    normal = unicodedata.normalize("NFD", (texto or "").lower())
    return "".join(c for c in normal if unicodedata.category(c) != "Mn")


def _numero_ordinal(valor):
    """'3' -> '3ª'."""
    return f"{valor}ª" if str(valor).isdigit() else str(valor)


def _morfologia(token, idioma):
    """Features universales en claves y valores españoles."""
    datos = token.morph.to_dict()
    salida = {}
    for clave, valor in datos.items():
        if clave == "Tense":
            salida["tiempo"] = TIEMPOS.get(valor, valor)
        elif clave == "Mood":
            salida["modo"] = MODOS.get(valor, valor)
        elif clave == "VerbForm":
            salida["forma"] = FORMAS.get(valor, valor)
        elif clave == "Person":
            salida["persona"] = _numero_ordinal(valor)
        elif clave == "Number":
            salida["número"] = NUMEROS.get(valor, valor)
        elif clave == "Gender":
            salida["género"] = GENEROS.get(valor, valor)
        elif clave == "Degree":
            salida["grado"] = GRADOS.get(valor, valor)
        elif clave == "Aspect":
            salida["aspecto"] = {"Prog": "progresivo", "Perf": "perfectivo",
                                 "Imp": "imperfectivo"}.get(valor, valor)
        elif clave == "NumType":
            salida["tipo de numeral"] = valor
        elif clave == "Case":
            salida["caso"] = valor
        elif clave == "Polarity":
            salida["polaridad"] = {"Neg": "negativa", "Pos": "afirmativa"}.get(valor, valor)
        else:
            salida[clave] = valor

    # El tag PTB completa lo que el modelo ingles no da en features
    tag = getattr(token, "tag_", "") or ""
    if idioma == "en":
        if tag == "VBG":
            salida["forma"] = "gerundio"
        elif tag == "VBN" and "forma" not in salida:
            salida["forma"] = "participio"
        if "tiempo" not in salida and tag in TIEMPOS_TAG:
            salida["tiempo"] = TIEMPOS_TAG[tag]
        if tag == "MD":
            salida.setdefault("forma", "modal")
    return salida


def _categoria(token):
    categoria = CATEGORIAS.get(token.pos_, token.pos_ or "otro")
    # Copulativa: "fui al mercado" sale AUX/cop; para estudiar es «verbo»
    if token.pos_ == "AUX" and token.dep_ == "cop":
        return "verbo"
    return categoria


def _rol(token):
    """Función en la oración. La raíz y la cópula no siempre son lo mismo (S4)."""
    if token.dep_ == "ROOT":
        # «Es muy rápido»: la raíz es el adjetivo, no un verbo principal
        return "verbo principal" if token.pos_ in ("VERB", "AUX") else "núcleo de la oración"
    if token.dep_ == "cop" and _sin_acentos(token.lemma_ or token.text) not in COPULAS:
        # «Ayer no fui al mercado»: spaCy marca el verbo léxico «fui» como cópula; no lo es
        if token.pos_ in ("VERB", "AUX"):
            return "verbo principal"
        return ROLES.get(token.dep_, "")
    return ROLES.get(token.dep_, token.dep_ or "")


def _tipo_adverbio(token, idioma):
    """Tipo semantico del adverbio; '' si no se sabe.

    Manda el léxico y, si no está, la forma: en inglés todo adverbio en ``-ly`` y en
    español todo adverbio en ``-mente`` es de modo («beautifully», «alegremente»).
    """
    tabla = TIPOS_ADVERBIO.get(idioma) or {}
    palabra = _sin_acentos(token.text)
    lema = _sin_acentos(token.lemma_)
    if palabra in tabla:
        return tabla[palabra]
    if lema in tabla:
        return tabla[lema]
    # Frases de dos palabras: "a menudo", "por que"
    if token.i > 0:
        anterior = _sin_acentos(token.doc[token.i - 1].text)
        for frase, tipo in tabla.items():
            if " " in frase and frase.split()[1] == palabra and frase.split()[0] == anterior:
                return tipo
    if token.pos_ == "ADV" and palabra not in ADVERBIOS_NO_MODO:
        if (idioma == "en" and palabra.endswith(ADVERBIOS_LY)) or \
                (idioma == "es" and palabra.endswith(ADVERBIOS_MENTE)):
            return "modo"
    return ""


def _es_adverbio(token, idioma):
    if token.pos_ == "ADV":
        return True
    # "yesterday" sale NOUN/npadvmod; si esta en la lista, es adverbio igual
    return token.dep_ in ("npadvmod", "advmod") and bool(_tipo_adverbio(token, idioma))


class Analizador:
    """Analiza con spaCy; carga cada idioma una sola vez y lo deja cacheado."""

    def __init__(self, cargar=None):
        self._modelos = {}
        self._cargar_externo = cargar
        # RLock: dos primeras frases seguidas no cargan el modelo dos veces (S4.7)
        self._candado = threading.RLock()

    def cargar(self, idioma):
        with self._candado:
            idioma = "es" if idioma not in MODELOS else idioma
            if idioma in self._modelos:
                return self._modelos[idioma]
            if self._cargar_externo is not None:
                self._modelos[idioma] = self._cargar_externo(idioma)
                return self._modelos[idioma]
            try:
                import spacy
            except ImportError as e:
                raise ErrorAnalisis("Falta spaCy en el entorno del lector") from e
            try:
                modelo = spacy.load(MODELOS[idioma], exclude=["ner"])
            except (OSError, ImportError) as e:
                raise ErrorAnalisis(f"Falta el modelo de spaCy para {IDIOMAS.get(idioma, idioma)}"
                                    f" ({MODELOS[idioma]})") from e
            self._modelos[idioma] = modelo
            return modelo

    def analizar(self, texto, idioma="en"):
        texto = (texto or "").strip()
        idioma = "es" if idioma not in MODELOS else idioma
        vacio = {"idioma": idioma, "tokens": [], "frases": [], "resumen": ""}
        if not texto:
            return vacio
        aviso = ""
        if len(texto) > MAX_CARACTERES:
            texto = texto[:MAX_CARACTERES]
            aviso = f" (analizado hasta {MAX_CARACTERES} caracteres)"

        modelo = self.cargar(idioma)
        doc = modelo(texto)
        tokens = []
        for token in doc:
            tipo = _tipo_adverbio(token, idioma)
            tokens.append({
                "texto": token.text,
                "lema": token.lemma_,
                "categoria": _categoria(token),
                "tag": getattr(token, "tag_", "") or "",
                "morfologia": _morfologia(token, idioma),
                "rol": _rol(token),
                "cabeza": "" if token.dep_ == "ROOT" else token.head.text,
                "indice": token.i,
                "es_adverbio": _es_adverbio(token, idioma),
                "tipo_adverbio": tipo,
            })
        return {
            "idioma": idioma,
            "tokens": tokens,
            "frases": [frase.text for frase in doc.sents],
            "resumen": _resumen(doc, idioma) + aviso,
        }


def _verbo_principal(doc):
    """ROOT si es verbo; si no, el primer verbo/auxiliar conjugado de la frase."""
    raiz = [t for t in doc if t.dep_ == "ROOT"]
    if raiz and raiz[0].pos_ in ("VERB", "AUX"):
        return raiz[0]
    candidatos = [t for t in doc if t.pos_ in ("VERB", "AUX")
                  and t.morph.to_dict().get("VerbForm") != "Inf"]
    if candidatos:
        return candidatos[0]
    verbos = [t for t in doc if t.pos_ in ("VERB", "AUX")]
    return verbos[0] if verbos else None


def _resumen(doc, idioma):
    """Una linea: tipo de oracion + verbo principal y su tiempo + sujeto."""
    texto = doc.text.strip()
    tipo = "oración"
    if texto.endswith("?"):
        tipo = "oración interrogativa"
    elif texto.endswith("!"):
        tipo = "oración exclamativa"
    elif doc[0].pos_ == "VERB" and doc[0].morph.to_dict().get("VerbForm") == "Imp":
        tipo = "oración imperativa"
    elif texto:
        tipo = "oración declarativa"

    verbo = _verbo_principal(doc)
    if verbo is None:
        return tipo
    morfologia = _morfologia(verbo, idioma)
    tiempo = morfologia.get("tiempo") or morfologia.get("forma") or ""
    parte_verbo = f"verbo principal «{verbo.text}»"
    if tiempo:
        parte_verbo += f" en {tiempo}"
    sujeto = [t for t in doc if t.dep_ in ("nsubj", "nsubjpass")]
    if sujeto:
        return f"{tipo} · {parte_verbo} · sujeto «{sujeto[0].text}»"
    return f"{tipo} · {parte_verbo}"


def ficha(token, idioma=None):
    """Una linea en español: «verbo · pasado · indicativo · 1ª persona del singular»."""
    if not token:
        return ""
    categoria = token.get("categoria") or "palabra"
    # "yesterday" sale NOUN en spaCy pero se usa como adverbio de tiempo: manda el uso
    if token.get("es_adverbio"):
        categoria = "adverbio"
    partes = [categoria]
    if token.get("es_adverbio"):
        tipo = token.get("tipo_adverbio") or ""
        if tipo:
            partes.append(tipo)
        # «better»: el grado también se dice en los adverbios
        grado = (token.get("morfologia") or {}).get("grado")
        if grado and grado != "positivo":
            partes.append(grado)
    else:
        morfologia = token.get("morfologia") or {}
        for clave in ("tiempo", "modo"):
            if morfologia.get(clave):
                partes.append(morfologia[clave])
        if morfologia.get("forma"):
            partes.append(morfologia["forma"])
        if morfologia.get("persona") and morfologia.get("número"):
            partes.append(f"{morfologia['persona']} persona del {morfologia['número']}")
        elif morfologia.get("número"):
            partes.append(morfologia["número"])
        if morfologia.get("grado") and morfologia["grado"] != "positivo":
            partes.append(morfologia["grado"])
    if token.get("rol"):
        partes.append(token["rol"])
    return " · ".join(p for p in partes if p)


def disponible():
    """(bool, mensaje): si se puede analizar (spaCy y los modelos instalados)."""
    try:
        import spacy
    except ImportError:
        return False, "Falta spaCy en el entorno del lector"
    for idioma, nombre in MODELOS.items():
        try:
            spacy.load(nombre)
        except (OSError, ImportError):
            return False, f"Falta el modelo de spaCy {nombre} ({IDIOMAS[idioma]})"
    return True, ""


_ADJUNTO = {}


def analizar(texto, idioma="en"):
    """Atajo: usa un ``Analizador`` unico por proceso (asi los modelos quedan cargados)."""
    if "unico" not in _ADJUNTO:
        _ADJUNTO["unico"] = Analizador()
    return _ADJUNTO["unico"].analizar(texto, idioma)
