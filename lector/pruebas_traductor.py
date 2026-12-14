"""Pruebas del traductor (spec 24). Sin audio, sin Ollama, sin descargar modelos.

Uso:  python lector/pruebas_traductor.py            (motor, frases, analisis, explicacion)
      python lector/pruebas_traductor.py --ventana  (ademas la pestaña, con Tk oculto)
Salida: una linea "OK ..." por comprobacion; codigo 0 si todo pasa, 1 si no.

Nunca se baja el modelo NLLB de 600 MB ni se llama a Ollama de verdad: el motor, el
tokenizer y el preguntador se inyectan. Cada prueba usa una carpeta temporal, asi que la
configuracion real del usuario no se toca. Sin --ventana no se abre ninguna ventana.
"""

import shutil
import sys
import tempfile
import time
from pathlib import Path

DIR = Path(__file__).resolve().parent
REPO = DIR.parent
sys.path.insert(0, str(DIR))
sys.path.append(str(REPO / "panel"))

import analisis  # noqa: E402
import explicar  # noqa: E402
import traductor  # noqa: E402

fallos = []


def comprobar(nombre, condicion, detalle=""):
    if condicion:
        print(f"OK   {nombre}")
    else:
        print(f"FALLO {nombre}" + (f" -> {detalle}" if detalle else ""))
        fallos.append(nombre)


# --- Dobles de prueba (nunca cargan el modelo real) ---

class SpFalso:
    """Tokeniza por espacios y deshace igual: suficiente para probar el pegamento."""

    def encode(self, texto, out_type=str):
        return str(texto).split()

    def decode(self, piezas):
        return " ".join(piezas)


class MotorFalso:
    """Devuelve los tokens en mayusculas y antepone el token de idioma destino."""

    def __init__(self):
        self.llamadas = []

    def translate_batch(self, lote, target_prefix=None, beam_size=2):
        self.llamadas.append((lote, target_prefix, beam_size))
        destino = (target_prefix or [["spa_Latn"]])[0][0]

        class Resultado:
            pass

        fuera = Resultado()
        # el primer token del lote es el idioma de origen: no se traduce
        hipotesis = [destino] + [t.upper() for t in lote[0][1:] if t != "</s>"]
        fuera.hypotheses = [hipotesis]
        return [fuera]


class SpGuionFalso(SpFalso):
    """Como el modelo a veces devuelve "- palabra" al traducir una sola: prueba la limpieza."""

    def decode(self, piezas):
        return "- " + " ".join(piezas)


def doble(dispositivo="cpu"):
    return traductor.Traductor(Path("/no/existe"), dispositivo=dispositivo,
                               motor=MotorFalso(), sp=SpFalso())


def doble_guion():
    """Doble que imita al modelo devolviendo la glosa con un guion delante."""
    return traductor.Traductor(Path("/no/existe"), motor=MotorFalso(), sp=SpGuionFalso())


# --- Catalogo y rutas ---

def pruebas_catalogo(tmp):
    comprobar("modelo por defecto es el 600M",
              traductor.modelo_por_defecto() == "nllb-600m",
              traductor.modelo_por_defecto())
    ids = [m["id"] for m in traductor.modelos()]
    comprobar("catalogo con los dos modelos", ids == ["nllb-600m", "nllb-1.3b"], ids)
    ligeros = traductor.modelo_por_id("nllb-600m")
    calidad = traductor.modelo_por_id("nllb-1.3b")
    comprobar("repo del 600M verificado",
              ligeros["repo"] == "luigi000/nllb-200-distilled-600M-ct2-int8", ligeros["repo"])
    comprobar("repo del 1.3B verificado",
              calidad["repo"] == "JustFrederik/nllb-200-distilled-1.3B-ct2-int8", calidad["repo"])
    comprobar("los dos bajan sentencepiece.bpe.model",
              all("sentencepiece.bpe.model" in m["archivos"] for m in traductor.modelos()))
    comprobar("no se baja tokenizer.json",
              all("tokenizer.json" not in m["archivos"] for m in traductor.modelos()))
    comprobar("codigos FLORES-200", traductor.IDIOMAS == {"es": "spa_Latn", "en": "eng_Latn"},
              traductor.IDIOMAS)
    comprobar("carpeta del modelo", traductor.carpeta(tmp, "nllb-600m")
              == Path(tmp) / "traductor" / "nllb-600m")
    comprobar("sin descargar, instalado() es None", traductor.instalado(tmp, "nllb-600m") is None)


# --- Frases ---

def pruebas_trocear():
    texto = ("Mr. Smith went to Washington. He arrived at 9 a.m. and said: \"back home\".\n"
             "Then he left.")
    parrafos = traductor.trocear(texto)
    comprobar("dos parrafos", len(parrafos) == 2, parrafos)
    comprobar("dos frases en el primer parrafo", len(parrafos[0]) == 2, parrafos[0])
    comprobar("la abreviatura Mr. no corta la frase",
              parrafos[0][0].startswith("Mr. Smith") and parrafos[0][0].endswith("Washington."),
              parrafos[0][0])
    comprobar("'a.m.' no corta la frase",
              parrafos[0][1].startswith("He arrived") and 'back home".' in parrafos[0][1],
              parrafos[0][1])
    comprobar("sin frase no hay nada", traductor.trocear("   \n\n  ") == [])
    comprobar("texto sin puntuacion es una frase", len(traductor.trocear("hola que tal")[0]) == 1)


# --- Traduccion con doble ---

def pruebas_traducir():
    motor = doble()
    comprobar("texto vacio no traduce", motor.traducir("") == "")
    comprobar("solo espacios no traduce", motor.traducir("  \n ") == "")
    comprobar("misma direccion devuelve igual", motor.traducir("hola", "es", "es") == "hola")
    salida = motor.traducir("one two", "en", "es")
    comprobar("traduce y quita el token de idioma destino",
              salida == "ONE TWO", salida)
    comprobar("conserva parrafos",
              doble().traducir("one.\n\ntwo.", "en", "es") == "ONE.\nTWO.",
              doble().traducir("one.\n\ntwo.", "en", "es"))
    # S4: la palabra se devuelve como glosa de diccionario, sin la frase (el sentido de la
    # frase lo dan la traducción de la oración y la explicación)
    motor_palabra = doble()
    palabra = motor_palabra.traducir_palabra("light")
    lote = motor_palabra._motor.llamadas[-1][0][0]
    comprobar("traducir_palabra devuelve solo la glosa, no la frase",
              palabra == "LIGHT" and lote == ["eng_Latn", "light", "</s>"], (palabra, lote))
    limpia = doble_guion().traducir_palabra("light")
    comprobar("la glosa sale limpia, sin guiones", limpia == "LIGHT", limpia)
    try:
        doble().traducir_palabra("light", contexto="I need light")
        comprobar("traducir_palabra no acepta contexto: es una glosa", False)
    except TypeError:
        comprobar("traducir_palabra no acepta contexto: es una glosa", True)
    try:
        doble().traducir("hola", "es", "fr")
        comprobar("idioma desconocido avisa", False)
    except traductor.ErrorTraductor:
        comprobar("idioma desconocido avisa", True)
    try:
        doble().traducir("x" * (traductor.MAX_CARACTERES + 10))
        comprobar("texto demasiado largo avisa", False)
    except traductor.ErrorTraductor:
        comprobar("texto demasiado largo avisa", True)
    real = traductor.Traductor(Path("/no/existe"))
    try:
        real.traducir("hola")
        comprobar("sin modelo instalado avisa y no revienta", False)
    except traductor.ErrorTraductor as e:
        comprobar("sin modelo instalado avisa y no revienta", "modelo" in str(e).lower(), str(e))


# --- S12: combinaciones de palabras ---

def prueba_trozo():
    """Un grupo de palabras se traduce como una unidad, no se trocea por frases."""
    motor = MotorFalso()
    tr = traductor.Traductor(Path("/no/existe"), motor=motor, sp=SpFalso())
    salida = tr.traducir_trozo("raining cats and dogs")
    comprobar("un grupo se traduce como una unidad", salida == "RAINING CATS AND DOGS", salida)
    comprobar("el grupo va en una sola llamada al motor", len(motor.llamadas) == 1,
              len(motor.llamadas))
    comprobar("el grupo vacío no traduce", tr.traducir_trozo("   ") == "")
    comprobar("misma dirección en el grupo devuelve igual",
              tr.traducir_trozo("hola", "es", "es") == "hola")

    suelto = MotorFalso()
    tr2 = traductor.Traductor(Path("/no/existe"), motor=suelto, sp=SpFalso())
    tr2.traducir_trozo("stop. go.")
    comprobar("el grupo con dos oraciones sigue siendo una sola llamada",
              len(suelto.llamadas) == 1, len(suelto.llamadas))
    completa = MotorFalso()
    tr3 = traductor.Traductor(Path("/no/existe"), motor=completa, sp=SpFalso())
    tr3.traducir("stop. go.")
    comprobar("la frase completa sí se traduce oración por oración",
              len(completa.llamadas) == 2, len(completa.llamadas))


def prueba_indices_seleccion():
    """La selección de varias palabras se traduce en índices de token."""
    try:
        import ventana_traductor
    except Exception as e:   # sin tkinter no hay ventana que probar
        print(f"SALTO indices de seleccion: {e}")
        return
    tramos = [(0, 5, 0), (6, 9, 1), (10, 14, 2)]
    comprobar("seleccionar dos palabras devuelve sus índices",
              ventana_traductor.indices_seleccionados(tramos, 6, 14) == [1, 2],
              ventana_traductor.indices_seleccionados(tramos, 6, 14))
    comprobar("el borde que toca la palabra siguiente no la incluye",
              ventana_traductor.indices_seleccionados(tramos, 0, 6) == [0],
              ventana_traductor.indices_seleccionados(tramos, 0, 6))
    comprobar("una selección vacía no devuelve palabras",
              ventana_traductor.indices_seleccionados(tramos, 3, 3) == [])


def pruebas_descarga(tmp):
    ok, mensaje = traductor.descargar("no-existe", tmp)
    comprobar("modelo desconocido no descarga", ok is False and "no-existe" in mensaje, mensaje)
    ok, mensaje = traductor.descargar("nllb-600m", tmp, python=str(tmp / "no-hay-python"))
    comprobar("sin interprete avisa en vez de lanzar", ok is False and "Python" in mensaje, mensaje)


def prueba_progreso(tmp):
    """S8: el porcentaje que imprime el hijo llega línea a línea (antes se perdía)."""
    carpeta = Path(tmp) / "progreso"
    carpeta.mkdir(parents=True, exist_ok=True)
    guion = carpeta / "descarga_falsa.py"
    guion.write_text('import sys\nsys.stdout.reconfigure(encoding="utf-8")\n'
                     'for linea in ("Descargando nllb-600m…", "", "  25 %", "model.bin 100 %"):\n'
                     '    print(linea, flush=True)\n', encoding="utf-8")
    lineas = []
    ok, detalle = traductor._correr_descarga([sys.executable, str(guion)], lineas.append)
    comprobar("la descarga devuelve (ok, mensaje) sin lanzar", ok is True and detalle == "",
              (ok, detalle))
    comprobar("el progreso del hijo llega línea a línea y sin vacías",
              lineas == ["Descargando nllb-600m…", "25 %", "model.bin 100 %"], lineas)
    comprobar("el porcentaje de la descarga llega al panel",
              any("%" in linea for linea in lineas), lineas)

    falla = carpeta / "falla_falsa.py"
    falla.write_text('import sys\nprint("Error: sin red", file=sys.stderr, flush=True)\n'
                     'sys.exit(1)\n', encoding="utf-8")
    ok, detalle = traductor._correr_descarga([sys.executable, str(falla)], lambda _linea: None)
    comprobar("una descarga fallida devuelve (False, motivo)",
              ok is False and "sin red" in detalle, (ok, detalle))


# --- Analisis gramatical ---

def pruebas_analisis():
    listo, motivo = analisis.disponible()
    if not listo:
        comprobar("spaCy y modelos disponibles", False, motivo)
        return
    comprobar("spaCy y modelos disponibles", True)

    en = analisis.analizar("I went to the store yesterday because I needed milk.", "en")
    por_palabra = {t["texto"].lower(): t for t in en["tokens"]}
    went = por_palabra["went"]
    comprobar("'went' es verbo en pasado",
              went["categoria"] == "verbo" and went["morfologia"].get("tiempo") == "pasado",
              went)
    comprobar("'yesterday' se reconoce como adverbio de tiempo",
              por_palabra["yesterday"]["es_adverbio"]
              and por_palabra["yesterday"]["tipo_adverbio"] == "tiempo",
              por_palabra["yesterday"])
    comprobar("el resumen dice el verbo y el tiempo",
              "went" in en["resumen"] and "pasado" in en["resumen"], en["resumen"])
    comprobar("los signos de puntuacion tambien son tokens",
              any(t["categoria"] == "signo" for t in en["tokens"]))
    comprobar("los tokens reconstruyen la frase",
              " ".join(t["texto"] for t in en["tokens"]).replace(" .", ".")
              == "I went to the store yesterday because I needed milk.")

    es = analisis.analizar("Ayer no fui al mercado porque estaba cansado.", "es")
    otro = {t["texto"].lower(): t for t in es["tokens"]}
    comprobar("'ayer' es adverbio de tiempo (español)",
              otro["ayer"]["tipo_adverbio"] == "tiempo", otro["ayer"])
    comprobar("'no' es adverbio de negación", otro["no"]["tipo_adverbio"] == "negación",
              otro["no"])
    comprobar("'fui' lleva tiempo pasado", otro["fui"]["morfologia"].get("tiempo") == "pasado",
              otro["fui"])
    comprobar("'mercado' es sustantivo", otro["mercado"]["categoria"] == "sustantivo",
              otro["mercado"])

    continuo = analisis.analizar("She is reading a book.", "en")
    reading = {t["texto"].lower(): t for t in continuo["tokens"]}["reading"]
    comprobar("'reading' es gerundio", reading["morfologia"].get("forma") == "gerundio", reading)

    vacio = analisis.analizar("", "en")
    comprobar("texto vacio devuelve estructura vacia",
              vacio["tokens"] == [] and vacio["resumen"] == "", vacio)

    ficha_verbo = analisis.ficha(went)
    comprobar("la ficha del verbo dice tiempo y persona",
              "verbo" in ficha_verbo and "pasado" in ficha_verbo, ficha_verbo)
    ficha_adverbio = analisis.ficha(por_palabra["yesterday"])
    comprobar("la ficha del adverbio dice su tipo",
              "adverbio" in ficha_adverbio and "tiempo" in ficha_adverbio, ficha_adverbio)


def prueba_gramatica_roles():
    """S4: la raíz y la cópula dependen de la categoría y del lema (hallazgos del verificador)."""
    listo, motivo = analisis.disponible()
    if not listo:
        comprobar("spaCy y modelos disponibles (roles)", False, motivo)
        return
    rapido = analisis.analizar("Es muy rápido.", "es")
    por_palabra = {t["texto"].lower(): t for t in rapido["tokens"]}
    comprobar("un adjetivo raíz es «núcleo de la oración», no «verbo principal»",
              por_palabra["rápido"]["rol"] == "núcleo de la oración",
              por_palabra["rápido"]["rol"])
    comprobar("«Es» sigue siendo la cópula de la frase",
              por_palabra["es"]["rol"] == "cópula", por_palabra["es"]["rol"])
    comprobar("el resumen dice el verbo, no el adjetivo raíz",
              "«Es»" in rapido["resumen"], rapido["resumen"])

    mercado = analisis.analizar("Ayer no fui al mercado.", "es")
    otro = {t["texto"].lower(): t for t in mercado["tokens"]}
    comprobar("«fui al mercado» no es cópula: es el verbo principal",
              otro["fui"]["rol"] == "verbo principal", otro["fui"]["rol"])
    comprobar("«mercado» (raíz nominal) es «núcleo de la oración»",
              otro["mercado"]["rol"] == "núcleo de la oración", otro["mercado"]["rol"])
    comprobar("el resumen sigue diciendo el verbo y su tiempo",
              "fui" in mercado["resumen"] and "pasado" in mercado["resumen"],
              mercado["resumen"])

    ingles = analisis.analizar("She sings beautifully.", "en")
    adverbio = {t["texto"].lower(): t for t in ingles["tokens"]}["beautifully"]
    comprobar("un adverbio en -ly sin listar es de modo",
              adverbio["es_adverbio"] and adverbio["tipo_adverbio"] == "modo", adverbio)
    comprobar("la ficha de «beautifully» dice adverbio y modo",
              "modo" in analisis.ficha(adverbio), analisis.ficha(adverbio))

    grado = analisis.analizar("She sings better.", "en")
    mejor = {t["texto"].lower(): t for t in grado["tokens"]}["better"]
    comprobar("la ficha de «better» dice el grado comparativo",
              "comparativo" in analisis.ficha(mejor), analisis.ficha(mejor))


# --- Explicacion (Ollama falso) ---

def pruebas_explicar():
    llamadas = []

    def falso(modelo, prompt):
        llamadas.append(prompt)
        return "  <think>dudando</think>\n**Sentido**: es una pregunta de cortesía.  \n"

    explicar.limpiar_cache()
    texto = explicar.explicar("How are you?", "¿Cómo estás?", "en", "oración interrogativa",
                              preguntar=falso, modelo="falso")
    comprobar("quita el razonamiento y el markdown",
              "think" not in texto and "**" not in texto and "cortesía" in texto, texto)
    comprobar("llama una vez al modelo", len(llamadas) == 1, len(llamadas))
    repetido = explicar.explicar("How are you?", "¿Cómo estás?", "en", "oración interrogativa",
                                 preguntar=falso, modelo="falso")
    comprobar("la segunda vez sale de la cache",
              len(llamadas) == 1 and repetido == texto, len(llamadas))
    explicar.limpiar_cache()
    explicar.explicar("How are you?", "¿Cómo estás?", "en", "oración interrogativa",
                      preguntar=falso, modelo="falso")
    comprobar("limpiar_cache obliga a preguntar otra vez", len(llamadas) == 2, len(llamadas))
    comprobar("sin frase o sin traduccion no pregunta",
              explicar.explicar("", "hola", modelo="falso") == ""
              and explicar.explicar("hola", "", modelo="falso") == "")
    comprobar("el prompt lleva la frase, la traduccion y la gramatica",
              "How are you?" in llamadas[0] and "¿Cómo estás?" in llamadas[0]
              and "oración interrogativa" in llamadas[0])

    def rompe(modelo, prompt):
        raise explicar.modo_asistente.ErrorModo("Ollama no responde: ¿está abierto?")

    try:
        explicar.explicar("Otra frase", "Another sentence", "es", modelo="falso",
                          preguntar=rompe)
        comprobar("el fallo de Ollama se propaga tal cual", False)
    except explicar.modo_asistente.ErrorModo as e:
        comprobar("el fallo de Ollama se propaga tal cual", "Ollama" in str(e), str(e))


# --- Pestaña del traductor (solo con --ventana: Tk oculto, dobles de motor y analizador) ---

def pruebas_explicar_trozo():
    """La explicación de un grupo lleva la frase, el grupo y su traducción."""
    llamadas = []

    def falso(modelo, prompt):
        llamadas.append(prompt)
        return "es una expresión idiomática: quiere decir que llueve muchísimo"

    explicar.limpiar_cache()
    explicar.explicar("It's raining cats and dogs.", "Está lloviendo perros y gatos.",
                      "en", "oración declarativa", preguntar=falso, modelo="falso",
                      trozo="cats and dogs", traduccion_trozo="gatos y perros")
    comprobar("el prompt del grupo nombra el trozo elegido",
              "cats and dogs" in llamadas[0], llamadas[0][:300])
    comprobar("el prompt del grupo lleva su traducción",
              "gatos y perros" in llamadas[0], llamadas[0][:300])
    comprobar("el prompt del grupo conserva la frase completa",
              "raining cats and dogs" in llamadas[0], llamadas[0][:300])
    explicar.explicar("It's raining cats and dogs.", "Está lloviendo perros y gatos.",
                      "en", "oración declarativa", preguntar=falso, modelo="falso")
    comprobar("la explicación del grupo no se confunde con la de la frase",
              len(llamadas) == 2, len(llamadas))


class MotorVentanaFalso:
    """Traduce al instante, sin modelo: cada direccion devuelve un texto fijo."""

    RESPUESTAS = {("en", "es"): "HOLA MUNDO", ("es", "en"): "HELLO WORLD"}

    def traducir(self, texto, origen="en", destino="es"):
        return self.RESPUESTAS.get((origen, destino), texto)

    def traducir_palabra(self, palabra, origen="en", destino="es"):
        return str(palabra).upper()


    def traducir_trozo(self, texto, origen="en", destino="es"):
        self.trozos = getattr(self, "trozos", [])
        self.trozos.append(texto)
        return f"[{texto}]"


class AnalizadorFalso:
    """Tokens con la forma que pinta la ventana (indice, categoria, adverbio), sin spaCy."""

    def analizar(self, texto, idioma="en"):
        palabras = str(texto or "").split()
        tokens = [
            {"texto": palabra, "lema": palabra.lower(), "categoria": "sustantivo", "tag": "NN",
             "morfologia": {}, "rol": "sujeto", "cabeza": "", "indice": indice,
             "es_adverbio": False, "tipo_adverbio": ""}
            for indice, palabra in enumerate(palabras)
        ]
        return {"idioma": idioma, "tokens": tokens, "frases": [str(texto)],
                "resumen": f"oración declarativa · {len(tokens)} palabra(s)"}


def _esperar(raiz, condicion, segundos=10.0):
    """Corre el bucle de Tk (el panel real usa mainloop) hasta que se cumpla la condicion.

    No basta con raiz.update(): la ventana entrega los resultados de los hilos con
    raiz.after(), y llamar a after() desde otro hilo solo funciona si el hilo principal
    esta dentro de mainloop. El tope de tiempo evita quedarse colgado.
    """
    import tkinter as tk

    limite = time.monotonic() + segundos

    def revisar():
        try:
            hecho = condicion() or time.monotonic() >= limite
        except tk.TclError:
            hecho = True
        if hecho:
            raiz.quit()
        else:
            raiz.after(20, revisar)

    raiz.after(0, revisar)
    raiz.mainloop()
    return condicion()


def prueba_ventana():
    """Humo de la pestaña: traduce, pinta los tokens clickeables e invierte la direccion."""
    try:
        import tkinter as tk
    except ImportError as e:
        print(f"SALTO ventana del traductor: Tk no esta disponible ({e})")
        return
    try:
        raiz = tk.Tk()
    except tk.TclError as e:
        print(f"SALTO ventana del traductor: Tk no arranca ({e})")
        return
    raiz.withdraw()
    try:
        try:
            import ventana_traductor
        except Exception as e:  # tkinter sin entorno grafico, imports del panel rotos
            comprobar("la pestaña del traductor se puede importar", False, str(e))
            return
        ventana = ventana_traductor.VentanaTraductor(
            raiz, motor=MotorVentanaFalso(), analizador=AnalizadorFalso(),
            preguntar=lambda modelo, prompt: "Se usa para saludar.")
        comprobar("la pestaña arranca en EN → ES",
                  (ventana.origen, ventana.destino) == ("en", "es"),
                  (ventana.origen, ventana.destino))

        ventana.poner_entrada("hello world")
        ventana.traducir()
        listo = _esperar(raiz, lambda: ventana._leer_caja(ventana.b_trad) == "HOLA MUNDO"
                         and len(ventana.tokens) == 2)
        comprobar("la pestaña traduce y muestra la traduccion", listo,
                  ventana._leer_caja(ventana.b_trad))
        comprobar("la traduccion es la esperada",
                  ventana._leer_caja(ventana.b_trad) == "HOLA MUNDO",
                  ventana._leer_caja(ventana.b_trad))
        tocables = [t for t in ventana.tokens if t.get("indice") is not None]
        comprobar("los tokens de la frase son clickeables",
                  len(tocables) == 2
                  and all(ventana.t_analisis.tag_ranges(f"t{t['indice']}") for t in tocables),
                  ventana.tokens)

        ventana.invertir()
        comprobar("invertir() cambia la direccion a ES → EN",
                  (ventana.origen, ventana.destino) == ("es", "en"),
                  (ventana.origen, ventana.destino))
        comprobar("invertir() actualiza el boton de direccion",
                  ventana.b_dir.cget("text") == "ES → EN", ventana.b_dir.cget("text"))
        invertido = _esperar(raiz, lambda: ventana._leer_caja(ventana.b_trad) == "HELLO WORLD")
        comprobar("invertir() vuelve a traducir al otro idioma", invertido,
                  ventana._leer_caja(ventana.b_trad))
    finally:
        try:
            raiz.destroy()
        except tk.TclError:
            pass


def prueba_ventana_resumen():
    """S5: la explicación arranca al terminar el análisis y recibe el resumen de spaCy."""
    try:
        import tkinter as tk
    except ImportError as e:
        print(f"SALTO explicación de la pestaña: Tk no esta disponible ({e})")
        return
    try:
        raiz = tk.Tk()
    except tk.TclError as e:
        print(f"SALTO explicación de la pestaña: Tk no arranca ({e})")
        return
    raiz.withdraw()
    try:
        try:
            import ventana_traductor
        except Exception as e:  # tkinter sin entorno grafico, imports del panel rotos
            comprobar("la pestaña del traductor se puede importar (explicación)", False, str(e))
            return
        prompts = []

        def preguntar(modelo, prompt):
            prompts.append(prompt)
            return "Se usa para saludar."

        explicar.limpiar_cache()
        ventana = ventana_traductor.VentanaTraductor(
            raiz, motor=MotorVentanaFalso(), analizador=AnalizadorFalso(),
            preguntar=preguntar)
        ventana.poner_entrada("good morning")
        ventana.traducir()
        listo = _esperar(raiz, lambda: ventana._leer_caja(ventana.t_explicacion)
                         == "Se usa para saludar.")
        comprobar("la explicación aparece al terminar el análisis", listo,
                  ventana._leer_caja(ventana.t_explicacion))
        comprobar("la explicación recibe el resumen real de spaCy",
                  any("oración declarativa" in p for p in prompts), prompts)
        comprobar("la explicación no recibe el texto de espera del panel",
                  all("tocá una palabra" not in p for p in prompts), prompts)
    finally:
        try:
            raiz.destroy()
        except tk.TclError:
            pass


def prueba_ventana_grupo():
    """S12: elegir varias palabras muestra el significado del conjunto."""
    try:
        import tkinter as tk
        import ventana_traductor
    except Exception as e:
        print(f"SALTO ventana grupo: {e}")
        return
    try:
        raiz = tk.Tk()
    except tk.TclError as e:
        print(f"SALTO ventana grupo: Tk no arranca ({e})")
        return
    raiz.withdraw()

    class ExplicarFalso:
        def __init__(self):
            self.llamadas = []

        def explicar(self, texto, traduccion, idioma, resumen, **kw):
            self.llamadas.append((texto, traduccion, kw.get("trozo"),
                                  kw.get("traduccion_trozo")))
            return "explicación del grupo"

    try:
        motor = MotorVentanaFalso()
        ventana = ventana_traductor.VentanaTraductor(raiz, motor=motor,
                                                    analizador=AnalizadorFalso())
        ex = ExplicarFalso()
        ventana.explicar_modulo = ex
        ventana.poner_entrada("raining cats and dogs")
        ventana.traducir()
        _esperar(raiz, lambda: len(ventana.tokens) >= 4, 10)
        ventana._elegir_grupo([t["indice"] for t in ventana.tokens])
        _esperar(raiz, lambda: bool(getattr(motor, "trozos", [])), 10)
        _esperar(raiz, lambda: any(c[2] for c in ex.llamadas), 10)
        comprobar("el grupo elegido se manda al motor como una unidad",
                  bool(motor.trozos) and motor.trozos[-1].strip() == "raining cats and dogs",
                  getattr(motor, "trozos", None))
        comprobar("la ficha muestra el grupo y su significado",
                  "[raining cats and dogs]" in ventana.l_ficha.cget("text"),
                  ventana.l_ficha.cget("text"))
        comprobar("la explicación del grupo conoce el trozo elegido",
                  any(c[2] == "raining cats and dogs" for c in ex.llamadas), ex.llamadas)
        comprobar("la explicación del grupo no pisa la de la frase",
                  any(c[2] is None for c in ex.llamadas), ex.llamadas)
    finally:
        try:
            raiz.destroy()
        except tk.TclError:
            pass


def prueba_panel_traductor(tmp):
    """S1: el interruptor queda «Encendido» solo si el modelo realmente cargó."""
    try:
        import tkinter as tk
        import control
        import estado
        import panel
    except Exception as e:  # Tk sin entorno grafico, imports del panel rotos
        print(f"SALTO interruptor del traductor: {e}")
        return
    try:
        raiz = tk.Tk()
    except tk.TclError as e:
        print(f"SALTO interruptor del traductor: Tk no arranca ({e})")
        return
    raiz.withdraw()
    base = Path(tmp) / "panel-traductor"
    base.mkdir(parents=True, exist_ok=True)
    base_previa = estado.BASE
    simular_previo = control.SIMULAR
    cargar_previo = control.traductor_listo
    handy_previo = estado.ruta_handy_settings
    control.SIMULAR = True  # ni Handy, ni Ollama, ni el modelo real
    estado.usar_base(base)
    estado.ruta_handy_settings = lambda: base / "handy" / "settings_store.json"
    try:
        try:
            app = panel.Panel(raiz)
        except Exception as e:
            comprobar("el panel se puede crear sobre una base temporal", False, str(e))
            return
        catalogo = _esperar(raiz, lambda: bool(app._modelos_traductor))
        comprobar("el catálogo del traductor llega al panel", catalogo)
        comprobar("el panel arranca con el traductor apagado",
                  app.f_traduccion["boton"].cget("text") == "Apagado",
                  app.f_traduccion["boton"].cget("text"))

        def falla(ident=None):
            return control.Resultado(False, "No se pudo cargar el traductor: falta el modelo")

        control.traductor_listo = falla
        app.poner_traductor(True)
        comprobar("la carga fallida termina y deja el panel libre",
                  _esperar(raiz, lambda: not app.ocupado))
        comprobar("la carga fallida deja «traductor» en False",
                  estado.leer_estado().get("traductor") is False, estado.leer_estado())
        comprobar("la carga fallida deja el botón en «Apagado»",
                  app.f_traduccion["boton"].cget("text") == "Apagado",
                  app.f_traduccion["boton"].cget("text"))
        comprobar("la carga fallida dice el motivo",
                  "No se pudo cargar" in app.l_mensaje.cget("text"),
                  app.l_mensaje.cget("text"))

        control.traductor_listo = lambda ident=None: control.Resultado(
            True, "nllb-600m listo en CPU")
        app.poner_traductor(True)
        comprobar("la carga buena termina", _esperar(raiz, lambda: not app.ocupado))
        comprobar("la carga buena deja «traductor» en True",
                  estado.leer_estado().get("traductor") is True, estado.leer_estado())
        comprobar("la carga buena deja el botón en «Encendido»",
                  app.f_traduccion["boton"].cget("text") == "Encendido",
                  app.f_traduccion["boton"].cget("text"))

        app.poner_traductor(False)
        comprobar("apagar guarda el interruptor en False al instante",
                  estado.leer_estado().get("traductor") is False, estado.leer_estado())
        comprobar("apagar deja el botón en «Apagado»",
                  app.f_traduccion["boton"].cget("text") == "Apagado",
                  app.f_traduccion["boton"].cget("text"))
    finally:
        control.traductor_listo = cargar_previo
        control.SIMULAR = simular_previo
        estado.usar_base(base_previa)
        estado.ruta_handy_settings = handy_previo
        try:
            raiz.destroy()
        except tk.TclError:
            pass


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    # La consola de Windows puede no ser UTF-8: los nombres llevan tildes y flechas
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    tmp = tempfile.mkdtemp(prefix="pruebas-traductor-")
    try:
        pruebas_catalogo(Path(tmp))
        pruebas_trocear()
        pruebas_traducir()
        prueba_trozo()
        prueba_indices_seleccion()
        pruebas_descarga(Path(tmp))
        prueba_progreso(Path(tmp))
        pruebas_analisis()
        prueba_gramatica_roles()
        pruebas_explicar()
        pruebas_explicar_trozo()
        if "--ventana" in argv:
            prueba_ventana()
            prueba_ventana_resumen()
            prueba_ventana_grupo()
            prueba_panel_traductor(Path(tmp))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{len(fallos)} fallo(s)")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
