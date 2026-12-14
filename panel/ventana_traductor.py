"""Ventana del traductor (spec 24): traducir, analizar y explicar, sin esperas.

Se crea una sola vez y se muestra/oculta: no se destruye. El motor NLLB, spaCy y la
cache de explicaciones quedan calientes en el proceso del panel, asi que abrir la
pestaña es instantaneo y traducir es una llamada de milisegundos en CPU.

Lo urgente aparece primero: la traduccion y la ficha gramatical salen en cuanto estan;
la explicacion del modelo de Ollama llega despues, en su propio hilo, sin bloquear nada.

Atajos: Intro traduce · Mayus+Intro renglon nuevo · Ctrl+Intro lee · Esc cierra.
"""

import logging
import sys
import threading
import tkinter as tk
from pathlib import Path

DIR = Path(__file__).resolve().parent
if str(DIR) not in sys.path:
    sys.path.insert(0, str(DIR))

import tema  # noqa: E402

log = logging.getLogger("traductor")

SIGLA = {"es": "ES", "en": "EN"}
ANCHO = 560


def indices_seleccionados(tramos, desde, hasta):
    """Índices de los tokens que toca la selección ``[desde, hasta)`` del análisis.

    ``tramos`` son ``(inicio, fin, indice)`` en caracteres, tal como los dejó
    `_pintar_analisis`. Se incluye un token cuando la selección lo cruza, aunque sea
    parcialmente, porque arrastrar con el mouse casi nunca cae justo en el borde.
    """
    if hasta <= desde:
        return []
    return [indice for (inicio, fin, indice) in tramos if fin > desde and inicio < hasta]


def _importar_motores():
    """Importa los modulos del lector (motor, gramatica, explicacion).

    Devuelve (motor, analisis, explicar, error). Importar el motor no carga el modelo:
    eso pasa al traducir, y por eso la ventana abre al instante.
    """
    try:
        import estado
        candidatos = [estado.LECTOR_DIR, DIR.parent / "lector"]
    except Exception:  # el panel no esta disponible (uso suelto)
        candidatos = [DIR.parent / "lector"]
    for candidato in candidatos:
        if not (Path(candidato) / "traductor.py").is_file():
            continue
        ruta = str(candidato)
        if ruta not in sys.path:
            sys.path.insert(0, ruta)
        try:
            import analisis
            import explicar
            import traductor
            return traductor, analisis, explicar, ""
        except ImportError as e:
            return None, None, None, f"Faltan librerías del traductor: {e}"
    return None, None, None, "No encuentro los módulos del traductor"


class VentanaTraductor:
    """Pestaña pequeña: arriba escribís, abajo ves la traducción y el análisis."""

    def __init__(self, raiz, base=None, motor=None, analizador=None,
                 preguntar=None, al_leer=None):
        self.raiz = raiz
        self.base = base
        self._motor = motor
        self._analizador = analizador
        self._preguntar = preguntar
        self.al_leer = al_leer
        self.motor_modulo, self.analisis_modulo, self.explicar_modulo, self.error_modulos = \
            _importar_motores()
        self.modelo = None
        self.dispositivo = "cpu"
        self.origen, self.destino = "en", "es"
        self.tokens = []
        self._tramos = []          # (inicio, fin, indice) en caracteres, para la selección
        self._resumen_actual = ""
        self._frase_actual = ""
        self._ventana = None
        self._version = 0
        self._eleccion = None
        self._crear()

    # --- Construcción ---

    def _crear(self):
        v = tk.Toplevel(self.raiz)
        v.withdraw()
        v.title("Traductor")
        v.configure(bg=tema.FONDO)
        v.protocol("WM_DELETE_WINDOW", self.ocultar)
        v.bind("<Escape>", lambda _e: self.ocultar())
        self._ventana = v

        cab = tk.Frame(v, bg=tema.FONDO)
        cab.pack(fill="x", padx=14, pady=(10, 4))
        tk.Label(cab, text="Traducir", bg=tema.FONDO, fg=tema.TEXTO,
                 font=(tema.FAMILIA, 13, "bold")).pack(side="left")
        self.b_dir = tk.Button(cab, text="", command=self.invertir, bg=tema.TARJETA,
                               fg=tema.ACENTO, activebackground=tema.BORDE,
                               activeforeground=tema.TEXTO, relief="flat", bd=0,
                               highlightthickness=0, cursor="hand2",
                               font=(tema.FAMILIA, 10, "bold"), padx=8)
        self.b_dir.pack(side="right")
        tk.Label(v, text="Ctrl+Alt+T traduce lo seleccionado · Intro traduce · Esc cierra",
                 bg=tema.FONDO, fg=tema.GRIS, font=(tema.FAMILIA, 8)).pack(fill="x", padx=14)

        self.entrada = tk.Text(v, height=3, bg=tema.TARJETA, fg=tema.TEXTO,
                               insertbackground=tema.TEXTO, relief="flat", bd=0,
                               font=(tema.FAMILIA, 11), wrap="word", padx=8, pady=6)
        self.entrada.pack(fill="x", padx=14, pady=(6, 4))
        self.entrada.bind("<Return>", self._tecla_enter)
        self.entrada.bind("<Control-Return>", lambda _e: (self.leer(), "break")[1])
        self.entrada.bind("<Shift-Return>", lambda _e: None)

        fila = tk.Frame(v, bg=tema.FONDO)
        fila.pack(fill="x", padx=14)
        self._boton(fila, "Traducir", self.traducir, 10).pack(side="left")
        self.b_leer = self._boton(fila, "Leer", self.leer, 6)
        self.b_leer.pack(side="left", padx=(6, 0))
        self._boton(fila, "Copiar", self.copiar, 8).pack(side="left", padx=(6, 0))
        self.b_descargar = self._boton(fila, "Descargar modelo", self.descargar, 16)

        self.b_trad = self._texto(v, height=4, fuente=(tema.FAMILIA, 12, "bold"))
        self.l_analisis = tk.Label(v, text="Análisis: tocá una palabra", bg=tema.FONDO,
                                   fg=tema.GRIS, font=(tema.FAMILIA, 8), anchor="w")
        self.l_analisis.pack(fill="x", padx=14, pady=(8, 0))
        self.t_analisis = self._texto(v, height=3, fuente=(tema.FAMILIA, 11))
        self.t_analisis.bind("<Button-1>", self._clic_analisis)
        self.t_analisis.bind("<ButtonRelease-1>", self._soltar_analisis)
        self.l_ficha = tk.Label(v, text="", bg=tema.TARJETA, fg=tema.ACENTO,
                                font=(tema.FAMILIA, 9), anchor="w", justify="left",
                                wraplength=ANCHO - 40)
        self.l_ficha.pack(fill="x", padx=14, pady=(4, 0))
        self.t_explicacion = self._texto(v, height=7, fuente=(tema.FAMILIA, 10))

        self.l_estado = tk.Label(v, text="", bg=tema.FONDO, fg=tema.GRIS,
                                 font=(tema.FAMILIA, 8), anchor="w", justify="left",
                                 wraplength=ANCHO - 30)
        self.l_estado.pack(fill="x", side="bottom", padx=14, pady=(2, 8))
        self._ajustar()
        self._poner_direccion()

    def _boton(self, padre, texto, comando, ancho):
        return tk.Button(padre, text=texto, command=comando, width=ancho, bg=tema.TARJETA,
                         fg=tema.TEXTO, activebackground=tema.BORDE, activeforeground=tema.TEXTO,
                         relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                         font=(tema.FAMILIA, 9), pady=3)

    def _texto(self, padre, height, fuente):
        """Cuadro de solo lectura (se habilita un momento para escribir)."""
        caja = tk.Text(padre, height=height, bg=tema.TARJETA, fg=tema.TEXTO, relief="flat",
                       bd=0, font=fuente, wrap="word", padx=8, pady=6, state="disabled")
        caja.pack(fill="both", expand=True, padx=14, pady=(2, 0))
        return caja

    def _ajustar(self):
        try:
            self._ventana.update_idletasks()
            alto = self._ventana.winfo_reqheight()
            self._ventana.geometry(f"{ANCHO}x{min(max(alto, 520), 760)}")
        except tk.TclError:
            pass

    # --- Mostrar / ocultar ---

    def mostrar(self, texto=None, traducir=False):
        """Muestra la pestaña con el foco listo. Con ``texto`` lo carga (y traduce)."""
        v = self._ventana
        try:
            v.deiconify()
            v.lift()
            v.attributes("-topmost", True)
            v.attributes("-topmost", False)
            if texto is not None:
                self.poner_entrada(texto)
            self.entrada.focus_force()
            self.entrada.tag_add("sel", "1.0", "end-1c")
            v.update_idletasks()
        except tk.TclError:
            return
        if texto is not None and traducir:
            self.traducir()
        elif not self.texto_entrada().strip():
            self._estado("Escribí o pegá una frase y pulsá Intro")

    def ocultar(self):
        try:
            self._ventana.withdraw()
        except tk.TclError:
            pass

    def visible(self):
        try:
            return self._ventana.state() != "withdrawn"
        except tk.TclError:
            return False

    def alternar(self, texto=None):
        if self.visible():
            self.ocultar()
        else:
            self.mostrar(texto, traducir=texto is not None)

    # --- Ajustes que pone el panel ---

    def usar_modelo(self, ident):
        self.modelo = ident

    def usar_dispositivo(self, dispositivo):
        self.dispositivo = dispositivo or "cpu"

    # --- Caja de texto ---

    def _leer_caja(self, caja):
        return caja.get("1.0", "end-1c")

    def _poner_caja(self, caja, texto):
        caja.configure(state="normal")
        caja.delete("1.0", "end")
        caja.insert("1.0", texto or "")
        caja.configure(state="disabled")

    def texto_entrada(self):
        return self._leer_caja(self.entrada)

    def poner_entrada(self, texto):
        self.entrada.delete("1.0", "end")
        self.entrada.insert("1.0", texto or "")

    def _estado(self, mensaje, error=False):
        try:
            self.l_estado.configure(text=mensaje, fg=tema.ROJO if error else tema.GRIS)
        except tk.TclError:
            pass

    def _poner_direccion(self):
        try:
            self.b_dir.configure(text=f"{SIGLA[self.origen]} → {SIGLA[self.destino]}")
        except tk.TclError:
            pass

    def invertir(self):
        self.origen, self.destino = self.destino, self.origen
        self._poner_direccion()
        if self.texto_entrada().strip():
            self.traducir()

    def _tecla_enter(self, evento):
        if evento.state & 0x0001:   # Mayus: renglon nuevo
            return None
        self.traducir()
        return "break"

    # --- Trabajo pesado en hilos ---

    def _en_hilo(self, funcion, al_terminar):
        def trabajo():
            try:
                resultado = funcion()
            except Exception as e:  # ErrorTraductor / ErrorModo / ErrorAnalisis
                resultado = e
            try:
                self.raiz.after(0, al_terminar, resultado)
            except (tk.TclError, RuntimeError):
                pass
        threading.Thread(target=trabajo, daemon=True).start()

    def _motor_listo(self):
        if self._motor is not None:
            return self._motor
        if self.motor_modulo is None:
            raise RuntimeError(self.error_modulos or "Motor de traducción no disponible")
        return self.motor_modulo.asistente(self.base, self.modelo, self.dispositivo)

    # --- Traducir ---

    def traducir(self):
        texto = self.texto_entrada().strip()
        if not texto:
            self._estado("Escribí o pegá una frase y pulsá Intro")
            return
        self._version += 1
        version = self._version
        self._poner_caja(self.b_trad, "Traduciendo…")
        self._poner_caja(self.t_analisis, "")
        self._poner_caja(self.t_explicacion, "")
        self.l_ficha.configure(text="")
        self.l_analisis.configure(text="Análisis: tocá una palabra")
        self.tokens = []
        self._eleccion = None
        self.b_descargar.pack_forget()
        self._estado("Traduciendo en CPU…")
        origen, destino = self.origen, self.destino

        def trabajo():
            return self._motor_listo().traducir(texto, origen, destino)

        def listo(resultado):
            if version != self._version:
                return
            if isinstance(resultado, Exception):
                self._fallo_traduccion(resultado)
                return
            self._poner_caja(self.b_trad, resultado)
            self._frase_actual = texto
            self._estado("Listo. Tocá una palabra o arrastrá varias para ver el grupo.")
            # El análisis manda: la explicación arranca cuando ya está el resumen de spaCy
            self._analizar(texto, version, resultado)

        self._en_hilo(trabajo, listo)

    def _fallo_traduccion(self, error):
        self._poner_caja(self.b_trad, "")
        mensaje = str(error) or "No se pudo traducir"
        self._estado(mensaje, error=True)
        # Sin modelo (o con el modelo incompleto) se ofrece la descarga con un botón
        if any(pista in mensaje for pista in ("descárgalo", "Falta el modelo", "descargar",
                                              "incompleto")):
            self.b_descargar.pack(side="left", padx=(6, 0))

    # --- Análisis ---

    def _analizar(self, texto, version, traduccion):
        if self.analisis_modulo is None:
            self.l_analisis.configure(text="Análisis no disponible")
            self._explicar(texto, traduccion, version, "")
            return
        origen = self.origen

        def trabajo():
            if self._analizador is not None:
                return self._analizador.analizar(texto, origen)
            return self.analisis_modulo.analizar(texto, origen)

        def listo(resultado):
            if version != self._version:
                return
            if isinstance(resultado, Exception):
                # Sin gramática se explica igual, sólo que sin resumen
                self.l_analisis.configure(text="Análisis no disponible")
                self._estado(str(resultado), error=True)
                self._explicar(texto, traduccion, version, "")
                return
            self._pintar_analisis(resultado)
            self._explicar(texto, traduccion, version, resultado.get("resumen") or "")

        self._en_hilo(trabajo, listo)

    def _pintar_analisis(self, datos):
        self.tokens = datos.get("tokens") or []
        self._tramos = []
        caja = self.t_analisis
        caja.configure(state="normal")
        caja.delete("1.0", "end")
        primero = True
        for token in self.tokens:
            indice = token.get("indice")
            texto = token.get("texto") or ""
            if token.get("categoria") == "signo":
                caja.insert("end", texto)
                continue
            if not primero:
                caja.insert("end", " ")
            etiqueta = f"t{indice}"
            inicio = self._offset(caja, "end-1c")
            caja.insert("end", texto, (etiqueta,))
            self._tramos.append((inicio, self._offset(caja, "end-1c"), indice))
            caja.tag_configure(etiqueta, foreground=tema.ACENTO if token.get("es_adverbio")
                               else tema.TEXTO)
            primero = False
        caja.configure(state="disabled")
        resumen = datos.get("resumen") or ""
        self._resumen_actual = resumen
        self.l_analisis.configure(text=resumen or "Análisis: tocá una palabra")
        if resumen:
            self._estado(resumen)

    def _clic_analisis(self, evento):
        caja = self.t_analisis
        punto = caja.index(f"@{evento.x},{evento.y}")
        for etiqueta in caja.tag_names(punto):
            if etiqueta.startswith("t") and etiqueta[1:].isdigit():
                self._elegir(int(etiqueta[1:]))
                return "break"
        return None

    def _elegir(self, indice):
        token = next((t for t in self.tokens if t.get("indice") == indice), None)
        if token is None:
            return
        self._eleccion = token
        ficha = self.analisis_modulo.ficha(token) if self.analisis_modulo else ""
        self.l_ficha.configure(text=f"«{token.get('texto')}» · {ficha}")
        self.l_analisis.configure(text=f"Lema: {token.get('lema') or '—'}")
        version = self._version
        palabra, origen, destino = token.get("texto"), self.origen, self.destino

        def trabajo():
            return self._motor_listo().traducir_palabra(palabra, origen, destino)

        def listo(resultado):
            # Sirve sólo si sigue siendo la misma frase y la misma palabra elegida: si se
            # tocó otra palabra, este resultado ya no interesa
            if version != self._version or self._eleccion is not token:
                return
            if isinstance(resultado, Exception):
                return
            self.l_ficha.configure(text=f"«{token.get('texto')}» → {resultado} · {ficha}")

        self._en_hilo(trabajo, listo)

    # --- Grupos de palabras (S12) ---

    @staticmethod
    def _offset(caja, indice):
        """Posición en caracteres desde el comienzo del cuadro.

        Se usa esto y no ``line.col`` porque el cuadro hace saltos de línea al ajustar.
        """
        cuenta = caja.count("1.0", indice)
        return int(cuenta[0]) if cuenta else 0

    def _soltar_analisis(self, evento):
        """Arrastrar el mouse sobre varias palabras mira la combinación como una unidad."""
        caja = self.t_analisis
        rangos = caja.tag_ranges("sel")
        if len(rangos) < 2:
            return None                       # fue un clic: lo atiende _clic_analisis
        indices = indices_seleccionados(self._tramos,
                                        self._offset(caja, rangos[0]),
                                        self._offset(caja, rangos[1]))
        if not indices:
            return None
        if len(indices) == 1:
            self._elegir(indices[0])
            return "break"
        self._elegir_grupo(indices)
        return "break"

    def _elegir_grupo(self, indices):
        """Ficha, significado y explicación de un conjunto de palabras (S12)."""
        elegidos = [t for t in self.tokens if t.get("indice") in indices]
        if not elegidos:
            return
        # Cambiar la elección invalida cualquier resultado de palabra suelta que venga
        self._eleccion = indices
        trozo = " ".join(t.get("texto") or "" for t in elegidos).strip()
        patron = " + ".join(dict.fromkeys(t.get("categoria") or "" for t in elegidos))
        ficha = f"grupo de {len(elegidos)} palabras · {patron}"
        self.l_ficha.configure(text=f"«{trozo}» · {ficha}")
        self._estado(f"Traduciendo el grupo «{trozo}»…")
        version = self._version
        frase = self._frase_actual
        traduccion_frase = self._leer_caja(self.b_trad)
        resumen = self._resumen_actual
        origen, destino = self.origen, self.destino

        def trabajo():
            return self._motor_listo().traducir_trozo(trozo, origen, destino)

        def listo(resultado):
            if version != self._version or self._eleccion is not indices:
                return
            if isinstance(resultado, Exception):
                self._estado(f"Sin traducción del grupo: {resultado}", error=True)
                return
            self.l_ficha.configure(text=f"«{trozo}» → {resultado} · {ficha}")
            self._estado(f"«{trozo}» → {resultado}")
            self._explicar_trozo(frase, traduccion_frase, resumen, trozo, resultado,
                                 version, indices)

        self._en_hilo(trabajo, listo)

    def _explicar_trozo(self, frase, traduccion, resumen, trozo, traduccion_trozo,
                        version, indices):
        """Por qué esa combinación significa eso (S12), sin borrar la explicación previa."""
        if self.explicar_modulo is None:
            return
        idioma = self.origen
        self._agregar_a_explicacion(f"«{trozo}»: mirando qué significa como conjunto…")

        def trabajo():
            extra = {"trozo": trozo, "traduccion_trozo": traduccion_trozo}
            if self._preguntar is not None:
                extra["preguntar"] = self._preguntar
            return self.explicar_modulo.explicar(frase, traduccion, idioma, resumen, **extra)

        def listo(resultado):
            if version != self._version or self._eleccion is not indices:
                return
            if isinstance(resultado, Exception):
                self._agregar_a_explicacion(f"«{trozo}»: sin explicación ({resultado})")
                return
            self._agregar_a_explicacion(f"«{trozo}»: {resultado}")

        self._en_hilo(trabajo, listo)

    def _agregar_a_explicacion(self, bloque):
        """Suma un bloque al final del cuadro de explicación sin pisar lo que ya había."""
        previo = self._leer_caja(self.t_explicacion).strip()
        if previo.endswith("…") or previo.startswith("Sin explicación"):
            previo = ""
        self._poner_caja(self.t_explicacion, (previo + "\n\n" if previo else "") + bloque)

    # --- Explicación ---

    def _explicar(self, texto, traduccion, version, resumen):
        if self.explicar_modulo is None:
            return
        idioma = self.origen
        self._poner_caja(self.t_explicacion, "Pensando la explicación…")

        def trabajo():
            extra = {}
            if self._preguntar is not None:
                extra["preguntar"] = self._preguntar
            return self.explicar_modulo.explicar(texto, traduccion, idioma, resumen, **extra)

        def listo(resultado):
            if version != self._version:
                return
            if isinstance(resultado, Exception):
                self._poner_caja(self.t_explicacion, f"Sin explicación: {resultado}")
                return
            self._poner_caja(self.t_explicacion, resultado)

        self._en_hilo(trabajo, listo)

    # --- Acciones ---

    def leer(self):
        texto = self._leer_caja(self.b_trad).strip()
        if not texto or texto == "Traduciendo…":
            self._estado("Todavía no hay traducción que leer")
            return
        if self.al_leer is None:
            self._estado("El lector no está disponible")
            return
        try:
            enviado = self.al_leer(texto)
        except Exception as e:
            self._estado(f"No se pudo leer: {e}", error=True)
            return
        if enviado is False:
            # El lector está apagado (o no pudo escribir la petición): la traducción queda ahí
            self._estado("El lector está apagado: la traducción queda a la vista")
            return
        self._estado("Leyendo la traducción")

    def copiar(self):
        texto = self._leer_caja(self.b_trad).strip()
        if not texto:
            return
        try:
            self._ventana.clipboard_clear()
            self._ventana.clipboard_append(texto)
            self._estado("Traducción copiada")
        except tk.TclError:
            pass

    def descargar(self):
        if self.motor_modulo is None:
            self._estado(self.error_modulos or "No disponible", error=True)
            return
        ident = self.modelo or self.motor_modulo.modelo_por_defecto()
        self.b_descargar.pack_forget()
        self._estado(f"Descargando {ident}… puede tardar unos minutos")

        def progreso(texto):
            # El hijo informa el porcentaje línea a línea: se ve en la línea de estado
            try:
                self.raiz.after(0, self._estado, texto)
            except (tk.TclError, RuntimeError):
                pass

        def trabajo():
            return self.motor_modulo.descargar(ident, self.base, progreso)

        def listo(resultado):
            if isinstance(resultado, Exception):
                self._estado(str(resultado), error=True)
                self.b_descargar.pack(side="left", padx=(6, 0))
                return
            ok, mensaje = resultado
            self._estado(mensaje, error=not ok)
            if ok:
                self.traducir()
            else:
                self.b_descargar.pack(side="left", padx=(6, 0))

        self._en_hilo(trabajo, listo)


def main():
    """Uso suelto para probar la pestaña sin abrir el panel."""
    logging.basicConfig(level=logging.INFO)
    raiz = tk.Tk()
    raiz.withdraw()
    ventana = VentanaTraductor(raiz)
    ventana.mostrar()
    raiz.mainloop()


if __name__ == "__main__":
    main()
