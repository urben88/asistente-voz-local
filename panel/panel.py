"""Panel de voz - Asistente de voz local (spec 07).

Ventana Tk + icono en la bandeja (spec 19): una sola vista con las cuatro partes
(Dictado/Handy, Asistente IA/Ollama, Lector y Traducción), cada una con su interruptor y el
desplegable de lo instalado, y la VRAM arriba con «Liberar VRAM». Todo cambio se
persiste al momento y las acciones lentas van en hilos para no bloquear la UI.

El traductor (spec 24) abre su propia pestaña, que se crea una sola vez y se reutiliza;
Ctrl+Alt+T traduce lo seleccionado en cualquier aplicación.

Uso:
  panel.py            abre el panel (pythonw, sin consola)
  panel.py --simular  no toca Handy/Ollama/lector (solo pruebas de UI)
"""

import argparse
import logging
import os
import re
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

DIR = Path(__file__).resolve().parent
ES_WINDOWS = sys.platform == "win32"

# pythonw arranca sin stdout/stderr: se les da un destino valido antes de todo
if sys.stdout is None or sys.stderr is None:
    _nulo = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stdout or _nulo
    sys.stderr = sys.stderr or _nulo


def _base_sistema():
    if ES_WINDOWS:
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "asistente-voz-local"
    datos = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(datos) / "asistente-voz-local"


# Con el pythonw base (arranque automatico) hay que usar las librerias del venv del lector
if ES_WINDOWS and sys.prefix == sys.base_prefix:
    _VENV_LIBS = _base_sistema() / "lector" / ".venv" / "Lib" / "site-packages"
    if _VENV_LIBS.is_dir():
        import site
        site.addsitedir(str(_VENV_LIBS))

try:
    from . import ayuda, control, estado, icono, tema, toast, voces
    from . import ventana_traductor
except ImportError:  # lanzado como script (pythonw panel/panel.py)
    sys.path.insert(0, str(DIR))
    import ayuda
    import control
    import estado
    import icono
    import tema
    import toast
    import voces
    import ventana_traductor
import modos  # noqa: E402  (lector/: canal lector-peticion.json; control ya lo deja en sys.path)

log = logging.getLogger("panel")

# Tema oscuro como la pildora de Handy (vive en panel/tema.py: lo comparte el traductor)
FONDO = tema.FONDO
TARJETA = tema.TARJETA
TEXTO = tema.TEXTO
GRIS = tema.GRIS
ACENTO = tema.ACENTO
BORDE = tema.BORDE
VERDE = tema.VERDE
AMBAR = tema.AMBAR
ROJO = tema.ROJO
FAMILIA = tema.FAMILIA
ANCHO = tema.ANCHO
ANCHO_TEXTO = tema.ANCHO_TEXTO

_CANDADO = None  # mutex/flock de instancia unica (se mantiene vivo todo el proceso)

IDIOMAS = {"es": "Español", "en": "English"}
MOTORES = {"supertonic": "Supertonic", "piper": "Piper", "kokoro": "Kokoro",
          "chatterbox": "Chatterbox", "xtts": "XTTS"}
VELOCIDADES = {"lenta": 0.9, "normal": 1.0, "rapida": 1.1}
ETIQUETAS_VELOCIDAD = {"lenta": "Lenta", "normal": "Normal", "rapida": "Rápida"}
# Una linea por motor: dónde corre, qué cuesta y para qué sirve (se ve bajo los botones)
RESUMEN_MOTOR = {
    "supertonic": ("CPU", "Natural y rápida. No usa la GPU (~550 MB de RAM). Voz por defecto."),
    "piper": ("CPU", "La más ligera y rápida (60-110 MB por voz). Buena para leer a diario."),
    "kokoro": ("CPU", "Muy buena en inglés, floja en español (~450 MB de RAM)."),
    "chatterbox": ("GPU", "La más natural en español, pero lenta: puede hacer pausas. ~3,2 GB de VRAM."),
    "xtts": ("GPU", "Mejor calidad y 58 voces. Gasta ~1,8 GB de VRAM: puede ralentizar el dictado."),
}


def _parsear_atajo(atajo):
    """'ctrl+alt+p' -> (mods, vk) con los valores de RegisterHotKey, o None."""
    mods = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
    teclas = {"space": 0x20, "espacio": 0x20, "enter": 0x0D, "tab": 0x09}
    mod, vk = 0x4000, None  # MOD_NOREPEAT
    for parte in (atajo or "").lower().split("+"):
        if parte in mods:
            mod |= mods[parte]
        elif parte in teclas:
            vk = teclas[parte]
        elif re.fullmatch(r"f([1-9]|1[0-2])", parte):
            vk = 0x6F + int(parte[1:])
        elif len(parte) == 1 and parte.isalnum():
            vk = ord(parte.upper())
    return (mod, vk) if vk is not None else None


def _texto_para_traducir():
    """Lo seleccionado en cualquier aplicación; si no hay, el portapapeles. Nunca lanza.

    Se llama desde un hilo (UI Automation o un Ctrl+C temporal pueden tardar), nunca desde
    la UI. ``seleccion`` y ``portapapeles`` viven en ``lector/``.
    """
    try:
        import portapapeles
        import seleccion
        previo = portapapeles.leer_portapapeles()
        return (seleccion.texto_seleccionado(previo) or previo or "").strip()
    except Exception:
        log.exception("No se pudo leer la selección para traducir")
    return ""


class Panel:
    """Ventana principal, icono de bandeja y atajo global."""

    def __init__(self, raiz):
        self.raiz = raiz
        self.cfg = estado.leer_lector_json()
        self.cfg_panel = estado.cargar_panel_json()
        self.estado = estado.leer_estado()
        self.hay_gpu = control.gpu_disponible()
        self.motor_rec = voces.motor_recomendado(self.hay_gpu)
        self.ocupado = False
        self.cerrando = False
        self.icono = None
        self._ventana_voces = None
        self._filas_voces = {}
        self._progreso_voces = None
        self._ventana_traductor = None   # pestaña del traductor: se crea una sola vez (spec 24)
        self._modelos_traductor = []     # catalogo NLLB con lo que hay descargado
        self._traductor_hilo = None
        self._descargando_traductor = ""  # id del modelo que se esta bajando, o ""
        self._seleccion_hilo = None
        self._map_traductor = {}
        self._snap = {"cargados": [], "whisper": []}  # ultimo estado leido de Ollama/Handy
        self._cargando = set()   # filas con una accion en curso (punto ambar)
        self._map_dictado, self._map_ia, self._map_lector = {}, {}, {}
        self._map_modo = {}
        self._dictado_actual = self._ia_actual = ""
        self._mb_dictado = 0
        self._gpu_ultimo = 0.0
        self._gpu_hilo = None
        self._handy_en_marcha = None
        self._modelos = []
        self._modelos_hilo = None
        self._atajo_r_hilo = None
        self._atajo_r_id = None
        self._atajo_t_hilo = None
        self._atajo_t_id = None
        self._controles = []

        self._configurar_ventana()
        self._construir()
        self._cargar_modelos()
        self._cargar_modelos_traductor()
        self._actualizar_todo()

    # --- Ventana ---

    def _configurar_ventana(self):
        self.raiz.title("Panel de voz")
        # ANCHO x520 en pantallas al 100 % como maximo; escalado en pantallas con DPI alto
        self.escala = max(1.0, self.raiz.winfo_fpixels("1i") / 96.0)
        self.raiz.geometry(f"{round(ANCHO * self.escala)}x{round(520 * self.escala)}")
        self.raiz.resizable(False, False)
        self.raiz.configure(bg=FONDO)
        self.raiz.protocol("WM_DELETE_WINDOW", self.ocultar)
        self.raiz.option_add("*TCombobox*Listbox.background", TARJETA)
        self.raiz.option_add("*TCombobox*Listbox.foreground", TEXTO)
        self.raiz.option_add("*TCombobox*Listbox.selectBackground", ACENTO)
        self.raiz.option_add("*TCombobox*Listbox.selectForeground", FONDO)

        estilo = ttk.Style(self.raiz)
        try:
            estilo.theme_use("clam")
        except tk.TclError:
            pass
        estilo.configure("Voz.TCombobox", fieldbackground=TARJETA, background=TARJETA,
                         foreground=TEXTO, arrowcolor=TEXTO, bordercolor=TARJETA,
                         lightcolor=TARJETA, darkcolor=TARJETA, padding=3)
        estilo.map("Voz.TCombobox", fieldbackground=[("readonly", TARJETA)],
                   foreground=[("readonly", TEXTO)], selectbackground=[("readonly", TARJETA)],
                   selectforeground=[("readonly", TEXTO)])
        estilo.map("Voz.TCombobox", background=[("disabled", TARJETA)],
                   foreground=[("disabled", GRIS)])
        # Desplegable dentro de una tarjeta: campo mas oscuro que el fondo de la fila
        estilo.configure("Fila.TCombobox", fieldbackground=FONDO, background=FONDO,
                         foreground=TEXTO, arrowcolor=TEXTO, bordercolor=FONDO,
                         lightcolor=FONDO, darkcolor=FONDO, padding=3)
        estilo.map("Fila.TCombobox", fieldbackground=[("readonly", FONDO), ("disabled", FONDO)],
                   foreground=[("readonly", TEXTO), ("disabled", GRIS)],
                   selectbackground=[("readonly", FONDO)], selectforeground=[("readonly", TEXTO)])

    def _px(self, valor):
        """Pixeles logicos -> reales segun el DPI de la pantalla."""
        return max(1, int(round(valor * self.escala)))

    def _botones_fila(self, fila, items, comando, tip=None, marca=None):
        """Botones del mismo ancho que reparten toda la fila: {clave: boton}."""
        grupo = {}
        for i, (clave, etiqueta) in enumerate(items.items()):
            fila.columnconfigure(i, weight=1, uniform="g")
            texto = f"★ {etiqueta}" if clave == marca else etiqueta
            b = self._boton(fila, texto, lambda c=clave: comando(c), ancho=1)
            b.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else self._px(3), 0))
            if tip:
                ayuda.Tooltip(b, tip)
            grupo[clave] = b
        return grupo

    def _boton(self, padre, texto, comando, ancho=10):
        b = tk.Button(padre, text=texto, command=comando, width=ancho,
                      bg=TARJETA, fg=TEXTO, activebackground=ACENTO, activeforeground=FONDO,
                      relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                      font=(FAMILIA, 9), padx=self._px(4), pady=self._px(4))
        self._controles.append(b)
        return b

    # --- Construcción: una sola vista (spec 19) ---

    def _construir(self):
        cab = tk.Frame(self.raiz, bg=FONDO)
        cab.pack(fill="x", padx=self._px(18), pady=(self._px(14), self._px(2)))
        tk.Label(cab, text="Panel de voz", bg=FONDO, fg=TEXTO,
                 font=(FAMILIA, 16, "bold")).pack(side="left")
        self.b_liberar = self._boton(cab, "Liberar VRAM", self.liberar_vram, ancho=13)
        self.b_liberar.pack(side="right")
        ayuda.Tooltip(self.b_liberar, "Descarga los modelos de Ollama y cierra Handy. "
                                      "Si el lector usa la GPU, también lo apaga.")

        vram = tk.Frame(self.raiz, bg=FONDO)
        vram.pack(fill="x", padx=self._px(18), pady=(self._px(4), self._px(6)))
        self.l_vram = tk.Label(vram, text="VRAM: comprobando…", bg=FONDO, fg=GRIS,
                               font=(FAMILIA, 9), anchor="w")
        self.l_vram.pack(fill="x")
        self.barra_vram = tk.Canvas(vram, height=self._px(8), bg=BORDE, highlightthickness=0, bd=0)
        self.barra_vram.pack(fill="x", pady=(self._px(3), 0))

        self.f_dictado = self._fila("dictado", "Dictado (Handy)",
                                    "Enciende o apaga Handy. Apagado libera la VRAM de Whisper.")
        self.f_ia = self._fila("ia", "Asistente IA (Ollama)",
                               "Encendido: modelo cargado en la GPU. Apagado: descargado; "
                               "se vuelve a cargar solo al usar el atajo del asistente.")
        self.f_lector = self._fila("lector", "Lector",
                                   "Enciende o apaga el lector de voz (Ctrl+Alt+R).")
        self.f_traduccion = self._fila("traduccion", "Traducción",
                                       "Enciende o apaga el traductor EN↔ES. Encendido deja el "
                                       "modelo cargado; apagado libera su memoria.")
        self.f_dictado["combo"].bind("<<ComboboxSelected>>", self._dictado_elegido)
        self.f_ia["combo"].bind("<<ComboboxSelected>>", self._ia_elegido)
        self.f_lector["combo"].bind("<<ComboboxSelected>>", self._lector_elegido)
        self.f_traduccion["combo"].bind("<<ComboboxSelected>>", self._traduccion_elegido)
        ayuda.Tooltip(self.f_dictado["combo"], "Modelos de Whisper descargados en Handy. "
                                               "Cambiar reinicia Handy unos segundos.")
        ayuda.Tooltip(self.f_ia["combo"], "Modelos instalados en Ollama (resumen/asistente). "
                                          "Cambiar reinicia Handy unos segundos.")
        ayuda.Tooltip(self.f_lector["combo"], "Motor y voz instalados del idioma elegido.")
        ayuda.Tooltip(self.f_traduccion["combo"], "Modelos NLLB de traducción. El que no esté "
                                                   "descargado se baja al elegirlo (~630 MB el "
                                                   "600M, ~1,4 GB el 1.3B).")
        self._construir_modo(self.f_ia)
        self._construir_mas_ajustes(self.f_lector["marco"])
        self._construir_traductor(self.f_traduccion)

        self.l_mensaje = tk.Label(self.raiz, text="", bg=FONDO, fg=GRIS, font=(FAMILIA, 9),
                                  anchor="w", justify="left", wraplength=self._px(ANCHO - 40))
        self.l_mensaje.pack(fill="x", padx=self._px(18), pady=(self._px(6), 0))

        tk.Label(self.raiz, text="Leer Ctrl+Alt+R · Dictar Ctrl+Alt+Espacio · "
                                 "Asistente Ctrl+Shift+Espacio · Panel Ctrl+Alt+P",
                 bg=FONDO, fg=GRIS, font=(FAMILIA, 8), wraplength=self._px(ANCHO - 40)
                 ).pack(side="bottom", pady=(0, self._px(8)))
        self._ajustar_ventana()

    def _fila(self, clave, titulo, tip_interruptor):
        """Tarjeta de una parte: punto de estado, nombre, interruptor, desplegable y detalle."""
        marco = tk.Frame(self.raiz, bg=TARJETA)
        marco.pack(fill="x", padx=self._px(14), pady=(self._px(4), 0))
        arriba = tk.Frame(marco, bg=TARJETA)
        arriba.pack(fill="x", padx=self._px(10), pady=(self._px(8), 0))
        punto = tk.Label(arriba, text="●", bg=TARJETA, fg=GRIS, font=(FAMILIA, 12))
        punto.pack(side="left")
        tk.Label(arriba, text=titulo, bg=TARJETA, fg=TEXTO,
                 font=(FAMILIA, 10, "bold")).pack(side="left", padx=(self._px(6), 0))
        interruptor = self._boton(arriba, "Apagado", lambda c=clave: self._alternar(c), ancho=10)
        interruptor.configure(bg=BORDE)
        interruptor.pack(side="right")
        ayuda.Tooltip(interruptor, tip_interruptor)
        var = tk.StringVar()
        combo = ttk.Combobox(marco, textvariable=var, state="readonly", style="Fila.TCombobox",
                             font=(FAMILIA, 9))
        combo.pack(fill="x", padx=self._px(10), pady=(self._px(6), 0))
        self._controles.append(combo)
        detalle = tk.Label(marco, text="", bg=TARJETA, fg=GRIS, font=(FAMILIA, 8),
                           anchor="w", justify="left", wraplength=self._px(ANCHO - 70))
        detalle.pack(fill="x", padx=self._px(10), pady=(self._px(3), self._px(8)))
        return {"marco": marco, "punto": punto, "boton": interruptor, "var": var,
                "combo": combo, "detalle": detalle}

    def _construir_modo(self, fila):
        """Desplegable «Modo» dentro de la fila del Asistente IA (spec 22)."""
        marco = tk.Frame(fila["marco"], bg=TARJETA)
        marco.pack(fill="x", padx=self._px(10), pady=(self._px(6), 0), before=fila["detalle"])
        tk.Label(marco, text="Modo", bg=TARJETA, fg=GRIS, font=(FAMILIA, 9)).pack(side="left")
        self.var_modo = tk.StringVar()
        self.combo_modo = ttk.Combobox(marco, textvariable=self.var_modo, state="readonly",
                                       style="Fila.TCombobox", font=(FAMILIA, 9))
        b = self._boton(marco, "?", lambda: ayuda.mostrar_ayuda(self.raiz, "modo"), ancho=2)
        b.pack(side="right", padx=(self._px(5), 0))
        ayuda.Tooltip(b, "Qué hace cada modo.")
        self.combo_modo.pack(side="left", fill="x", expand=True, padx=(self._px(8), 0))
        self._controles.append(self.combo_modo)
        self.combo_modo.bind("<<ComboboxSelected>>", self._modo_elegido)
        ayuda.Tooltip(self.combo_modo, "Cómo se comporta el asistente. Libre: Handy pega como siempre. "
                                       "Cambiar reinicia Handy unos segundos.")
        self.l_modo = tk.Label(fila["marco"], text="", bg=TARJETA, fg=GRIS, font=(FAMILIA, 8),
                               anchor="w", justify="left", wraplength=self._px(ANCHO - 70))
        self.l_modo.pack(fill="x", padx=self._px(10), pady=(self._px(3), 0), before=fila["detalle"])

    def _construir_traductor(self, fila):
        """Botón «Abrir traductor» dentro de la tarjeta (spec 24, S1)."""
        marco = tk.Frame(fila["marco"], bg=TARJETA)
        marco.pack(fill="x", padx=self._px(10), pady=(self._px(6), 0), before=fila["detalle"])
        b = self._boton(marco, "Abrir traductor", self.abrir_traductor, ancho=14)
        b.pack(side="left")
        ayuda.Tooltip(b, "Abre la pestaña para traducir EN↔ES con el análisis de la frase "
                         "(Ctrl+Alt+T traduce lo seleccionado).")
        self.b_dispositivo = self._boton(marco, "CPU", self.alternar_dispositivo, ancho=4)
        self.b_dispositivo.pack(side="left", padx=(self._px(6), 0))
        ayuda.Tooltip(self.b_dispositivo,
                      "CPU (por defecto): no gasta VRAM. GPU: traduce más rápido usando ~1 GB; "
                      "si falta CUDA o está ocupada, vuelve sola a CPU.")
        b = self._boton(marco, "?", lambda: ayuda.mostrar_ayuda(self.raiz, "traduccion"), ancho=2)
        b.pack(side="right", padx=(self._px(5), 0))
        ayuda.Tooltip(b, "Qué hace el traductor y su atajo.")
        self._pintar_dispositivo()

    def _pintar_dispositivo(self):
        """El botón dice en qué está: CPU o GPU (spec 24, S3)."""
        boton = getattr(self, "b_dispositivo", None)
        if boton is None:
            return
        try:
            boton.configure(text="GPU" if self._dispositivo_traductor() == "cuda" else "CPU")
        except tk.TclError:
            pass

    def alternar_dispositivo(self):
        """Pasa el traductor entre CPU y GPU: se guarda y el motor se vuelve a cargar."""
        nuevo = "cpu" if self._dispositivo_traductor() == "cuda" else "cuda"
        self.cfg_panel["traductor_dispositivo"] = nuevo
        estado.guardar_panel_json(self.cfg_panel)
        if self._ventana_traductor is not None:
            self._ventana_traductor.usar_dispositivo(nuevo)
        control.olvidar_traductor()   # el motor cacheado era del otro dispositivo
        self._pintar_dispositivo()
        self._actualizar_filas()
        if nuevo == "cuda":
            self._mensaje("Traducción en GPU: usa ~1 GB de VRAM; si no hay CUDA vuelve a CPU")
        else:
            self._mensaje("Traducción en CPU: sin gastar VRAM")

    def _construir_mas_ajustes(self, marco):
        """«Más ajustes» plegable del lector: idioma, velocidad, voces."""
        self._mas_abierto = False
        self.b_mas = tk.Button(marco, text="Más ajustes ▸", command=self._alternar_mas,
                               bg=TARJETA, fg=ACENTO, activebackground=TARJETA,
                               activeforeground=TEXTO, relief="flat", bd=0, highlightthickness=0,
                               cursor="hand2", font=(FAMILIA, 8, "bold"), anchor="w")
        self.b_mas.pack(fill="x", padx=self._px(10), pady=(0, self._px(6)))
        self.f_mas = tk.Frame(marco, bg=TARJETA)

        fila = tk.Frame(self.f_mas, bg=TARJETA)
        fila.pack(fill="x", padx=self._px(10), pady=(0, self._px(6)))
        self.b_idioma = self._botones_fila(fila, IDIOMAS, self.poner_idioma,
                                           "Cambia la pronunciación (no traduce).")
        fila = tk.Frame(self.f_mas, bg=TARJETA)
        fila.pack(fill="x", padx=self._px(10), pady=(0, self._px(6)))
        self.b_velocidad = self._botones_fila(fila, ETIQUETAS_VELOCIDAD, self.poner_velocidad,
                                              "Ritmo de lectura; cambia la duración, no el tono.")
        fila = tk.Frame(self.f_mas, bg=TARJETA)
        fila.pack(fill="x", padx=self._px(10), pady=(0, self._px(8)))
        b = self._boton(fila, "Instalar voces…", self.abrir_instalador, ancho=14)
        b.pack(side="left")
        ayuda.Tooltip(b, "Descarga Supertonic o voces de Piper (60-400 MB).")
        b = self._boton(fila, "Guía de voces", lambda: ayuda.mostrar_guia(self.raiz), ancho=12)
        b.pack(side="left", padx=(self._px(5), 0))
        ayuda.Tooltip(b, "Compara las voces y dice cuál elegir.")

    def _alternar_mas(self):
        self._mas_abierto = not self._mas_abierto
        if self._mas_abierto:
            self.f_mas.pack(fill="x")
            self.b_mas.configure(text="Más ajustes ▾")
        else:
            self.f_mas.pack_forget()
            self.b_mas.configure(text="Más ajustes ▸")
        self._ajustar_ventana()

    def _ajustar_ventana(self):
        """Alto justo para el contenido (+ margen), con 700 logicos como tope."""
        try:
            self.raiz.update_idletasks()
            requerido = self.raiz.winfo_reqheight() / self.escala
            alto = min(700.0, max(380.0, requerido + 12))
            self.raiz.geometry(f"{round(ANCHO * self.escala)}x{round(alto * self.escala)}")
        except tk.TclError:
            pass

    def _cargar_modelos(self):
        """Lista de modelos de Ollama en un hilo (ollama list tarda un poco)."""
        if self._modelos_hilo is not None and self._modelos_hilo.is_alive():
            return

        def trabajo():
            try:
                modelos = control.modelos_ollama(recargar=True)
            except Exception:
                log.exception("No se pudieron listar los modelos de Ollama")
                modelos = []
            try:
                self.raiz.after(0, self._poner_modelos, modelos)
            except (tk.TclError, RuntimeError):
                pass

        self._modelos_hilo = threading.Thread(target=trabajo, daemon=True)
        self._modelos_hilo.start()

    def _poner_modelos(self, modelos):
        self._modelos = modelos or []
        self._actualizar_desplegables(self.cfg.get("idioma") or "es")

    def _cargar_modelos_traductor(self):
        """Catálogo NLLB en un hilo (la primera vez importa los módulos del lector)."""
        if self._traductor_hilo is not None and self._traductor_hilo.is_alive():
            return

        def trabajo():
            try:
                modelos = control.modelos_traductor()
            except Exception:
                log.exception("No se pudo leer el catálogo del traductor")
                modelos = []
            try:
                self.raiz.after(0, self._poner_modelos_traductor, modelos)
            except (tk.TclError, RuntimeError):
                pass

        self._traductor_hilo = threading.Thread(target=trabajo, daemon=True)
        self._traductor_hilo.start()

    def _poner_modelos_traductor(self, modelos):
        self._modelos_traductor = modelos or []
        self._actualizar_desplegables(self.cfg.get("idioma") or "es")
        self._actualizar_filas()

    # --- Interruptores y desplegables de las tres partes ---

    def _alternar(self, clave):
        if clave == "dictado":
            self.poner_dictado(not self._handy_en_marcha)
        elif clave == "ia":
            self.poner_ia(not self._snap["cargados"])
        elif clave == "traduccion":
            self._alternar_traductor()
        else:
            self._alternar_lector()

    def poner_dictado(self, encendido):
        if encendido:
            self._accion("Abriendo Handy…", control.arrancar_handy, ("dictado",))
        else:
            self._accion("Cerrando Handy…", control.parar_handy, ("dictado",))

    def _modelo_ia(self):
        """Modelo de Ollama del resumen: el de Handy o, si no, el elegido en la lista."""
        ajustes = estado.leer_handy_settings() or {}
        return ajustes.get("modelo_resumen") or self._map_ia.get(self.f_ia["var"].get(), "")

    def poner_ia(self, encendido):
        if encendido:
            modelo = self._modelo_ia()
            self._accion(f"Cargando {modelo} en la GPU…",
                         lambda: control.precargar_ollama(modelo), ("ia",))
        else:
            def descargar():
                n = control.parar_ollama()
                return control.Resultado(True, f"Ollama descargado ({n} modelo(s)). "
                                               "Se carga solo al usar el asistente.")
            self._accion("Descargando los modelos de Ollama…", descargar, ("ia",))

    def liberar_vram(self):
        self._accion("Liberando VRAM…", self._liberar, ("dictado", "ia"))

    def _liberar(self):
        resultado = control.liberar_vram()
        motor = (self._bloque_voz().get("motor") or "").lower()
        if motor in voces.INFO_CALIDAD and self.estado.get("lector"):  # XTTS / Chatterbox
            self._apagar_y_avisar()
            return control.Resultado(resultado.ok, resultado.mensaje + " Lector apagado.")
        return resultado

    def _dictado_elegido(self, _e=None):
        modelo = self._map_dictado.get(self.f_dictado["var"].get())
        if not modelo or modelo == self._dictado_actual:
            return
        self._accion(f"Dictado con {modelo}: reiniciando Handy…",
                     lambda: control.cambiar_modelo_dictado(modelo), ("dictado",))

    def _ia_elegido(self, _e=None):
        modelo = self._map_ia.get(self.f_ia["var"].get())
        if not modelo or modelo == self._ia_actual:
            return
        self._accion(f"Resumen con {modelo}: reiniciando Handy…",
                     lambda: control.cambiar_modelo_resumen(modelo), ("ia",))

    def _modo_elegido(self, _e=None):
        ident = self._map_modo.get(self.var_modo.get())
        if not ident:
            return
        self._accion(f"Modo «{self.var_modo.get()}»: reiniciando Handy si hace falta…",
                     lambda: control.cambiar_modo(ident), ("ia",))

    def _lector_elegido(self, _e=None):
        par = self._map_lector.get(self.f_lector["var"].get())
        if not par:
            return
        motor, voz = par
        bloque = self._bloque_voz(crear=True)
        bloque["motor"], bloque["voz"] = motor, voz
        estado.guardar_lector_json(self.cfg)
        self._mensaje(f"Lector: {MOTORES.get(motor, motor)} · {voz}")
        self._actualizar_todo()

    # --- Traducción (spec 24, S1 y S6) ---

    def _modelo_traductor(self):
        """Id del modelo de traducción elegido en ``panel.json`` (o el de por defecto)."""
        ident = self.cfg_panel.get("traductor_modelo") or estado.PANEL_DEFECTO["traductor_modelo"]
        if self._modelos_traductor and not any(m["id"] == ident for m in self._modelos_traductor):
            return self._modelos_traductor[0]["id"]  # catalogo nuevo: ese ya no esta
        return ident

    def _dispositivo_traductor(self):
        dispositivo = str(self.cfg_panel.get("traductor_dispositivo") or "cpu").lower()
        return "cuda" if dispositivo == "cuda" else "cpu"

    def _nombre_modelo(self, ident):
        return next((m["nombre"] for m in self._modelos_traductor if m["id"] == ident), ident)

    def _alternar_traductor(self):
        self.poner_traductor(not self.estado.get("traductor"))

    def poner_traductor(self, encendido):
        """Encendido carga el modelo; apagado suelta su memoria (spec 24, S1).

        El interruptor queda «Encendido» sólo si el modelo cargó de verdad: si la carga
        falla se queda apagado, con el motivo en el mensaje y el punto en gris.
        """
        encendido = bool(encendido)
        if self.ocupado:
            self._mensaje("Espera a que termine la acción anterior", error=True)
            return
        if not encendido:
            if not estado.guardar_claves(traductor=False):
                self._mensaje("No se pudo guardar el estado del traductor", error=True)
                return
            self.estado = estado.leer_estado()
            resultado = control.olvidar_traductor()
            self._mensaje(resultado.mensaje, error=not resultado.ok)
            self._actualizar_filas()
            return
        ident = self._modelo_traductor()
        self._actualizar_filas()
        self._accion(f"Preparando {self._nombre_modelo(ident)}…",
                     lambda: self._cargar_traductor(ident), ("traduccion",))

    def _cargar_traductor(self, ident):
        """Carga el modelo en el hilo de la acción y enciende el interruptor si salió bien."""
        resultado = control.traductor_listo(ident)
        if not resultado.ok:
            return resultado
        if not estado.guardar_claves(traductor=True):
            return control.Resultado(False, f"{resultado.mensaje}. No se pudo guardar el "
                                            "estado del traductor")
        return resultado

    def _precargar_traductor(self):
        """Deja el motor caliente si el interruptor quedó encendido (spec 24, S1).

        Va en su propio hilo: el panel abre a la misma velocidad y no se marca ocupado,
        porque el modelo puede tardar y el resto del panel tiene que seguir usable.
        """
        ident = self._modelo_traductor()

        def trabajo():
            try:
                resultado = control.traductor_listo(ident)
            except Exception as e:
                resultado = control.Resultado(False, str(e))
            if resultado.ok:
                log.info("Traductor precargado: %s", resultado.mensaje)
            else:
                log.warning("No se pudo precargar el traductor: %s", resultado.mensaje)

        threading.Thread(target=trabajo, daemon=True).start()

    def _traduccion_elegido(self, _e=None):
        ident = self._map_traductor.get(self.f_traduccion["var"].get())
        if not ident or ident == self._modelo_traductor():
            return
        modelo = next((m for m in self._modelos_traductor if m["id"] == ident), {})
        anterior = self._modelo_traductor()
        # En memoria ya (el desplegable y la pestaña lo usan al momento); en panel.json se
        # guarda cuando el modelo está descargado o al terminar la descarga.
        self.cfg_panel["traductor_modelo"] = ident
        if self._ventana_traductor is not None:
            self._ventana_traductor.usar_modelo(ident)
        if modelo.get("instalado") is not None:
            estado.guardar_panel_json(self.cfg_panel)
            self._mensaje(f"Traducción con {self._nombre_modelo(ident)}")
            self._actualizar_filas()
            return
        self._descargar_traductor(ident, anterior)

    def _descargar_traductor(self, ident, anterior=""):
        """Baja el modelo en segundo plano; el progreso va al mensaje del panel."""
        if self._descargando_traductor:
            self._mensaje("Ya se está descargando un modelo de traducción", error=True)
            return
        self._descargando_traductor = ident
        self._mensaje(f"Descargando {self._nombre_modelo(ident)}… puede tardar unos minutos")
        self._actualizar_filas()

        def progreso(texto):
            try:
                self.raiz.after(0, self._mensaje, texto)
            except (tk.TclError, RuntimeError):
                pass

        def trabajo():
            try:
                resultado = control.descargar_traductor(ident, progreso)
            except Exception as e:
                log.exception("Fallo descargando el modelo de traducción")
                resultado = control.Resultado(False, f"Error: {e}")
            try:
                self.raiz.after(0, self._fin_descarga_traductor, ident, anterior, resultado)
            except (tk.TclError, RuntimeError):
                pass

        threading.Thread(target=trabajo, daemon=True).start()

    def _fin_descarga_traductor(self, ident, anterior, resultado):
        self._descargando_traductor = ""
        if not resultado.ok and self.cfg_panel.get("traductor_modelo") == ident:
            # No se guardó nada: el desplegable vuelve al modelo que ya estaba
            previo = anterior or estado.PANEL_DEFECTO["traductor_modelo"]
            self.cfg_panel["traductor_modelo"] = previo
            if self._ventana_traductor is not None:
                self._ventana_traductor.usar_modelo(previo)
        if resultado.ok:
            estado.guardar_panel_json(self.cfg_panel)
        self._mensaje(resultado.mensaje, error=not resultado.ok)
        self._cargar_modelos_traductor()  # el catálogo cambia: ya está descargado
        self._actualizar_filas()

    def abrir_traductor(self, texto=None, traducir=False):
        """Muestra la pestaña del traductor (se crea una sola vez, spec 24, S2)."""
        ventana = self._pestana_traductor()
        if ventana is None:
            return
        self._mensaje("")
        ventana.mostrar(texto, traducir=traducir)

    def _pestana_traductor(self):
        """Crea la pestaña la primera vez, con el modelo y el dispositivo elegidos."""
        if self._ventana_traductor is not None:
            return self._ventana_traductor
        try:
            ventana = ventana_traductor.VentanaTraductor(
                self.raiz, base=estado.BASE,
                al_leer=lambda texto: modos.escribir_peticion(texto, base=estado.BASE))
        except Exception:
            log.exception("No se pudo crear la pestaña del traductor")
            self._mensaje("No se pudo abrir el traductor", error=True)
            return None
        ventana.usar_modelo(self._modelo_traductor())
        ventana.usar_dispositivo(self._dispositivo_traductor())
        self._ventana_traductor = ventana
        return ventana

    def traducir_seleccion(self):
        """Ctrl+Alt+T: traduce lo seleccionado en cualquier aplicación (spec 24, S6)."""
        if self._seleccion_hilo is not None and self._seleccion_hilo.is_alive():
            return

        def trabajo():
            texto = _texto_para_traducir()
            try:
                self.raiz.after(0, self._traducir_seleccion, texto)
            except (tk.TclError, RuntimeError):
                pass

        self._seleccion_hilo = threading.Thread(target=trabajo, daemon=True)
        self._seleccion_hilo.start()

    def _traducir_seleccion(self, texto):
        ventana = self._pestana_traductor()
        if ventana is None:
            return
        if not texto:
            ventana.mostrar()
            self._mensaje("Ctrl+Alt+T: no hay nada seleccionado ni en el portapapeles",
                          error=True)
            return
        ventana.mostrar(texto, traducir=True)
        self._mensaje(f"Traduciendo lo seleccionado ({len(texto)} caracteres)…")

    # --- Acciones de UI (las llaman los botones y la bandeja) ---

    def _alternar_lector(self):
        self.poner_lector(not self.estado.get("lector"))

    def poner_lector(self, encendido):
        encendido = bool(encendido)
        if self.ocupado:
            self._mensaje("Espera a que termine la acción anterior", error=True)
            return
        self.estado = estado.guardar_estado(lector=encendido)
        self._actualizar_todo()
        self._refrescar_icono()
        if encendido:
            self._liberar_atajo_r()  # el atajo pasa a ser del lector
            self._accion("Arrancando el lector…", control.arrancar_lector)
        else:
            self._accion("Apagando el lector…", self._apagar_y_avisar)

    def _apagar_y_avisar(self):
        """Apaga el lector y se queda él con Ctrl+Alt+R para avisar de que está apagado."""
        resultado = control.apagar_lector()
        if resultado.ok:
            self._registrar_atajo_r()
        return resultado

    # --- Aviso cuando el lector está apagado ---

    def _registrar_atajo_r(self):
        """Mientras el lector está apagado, el panel escucha Ctrl+Alt+R para avisar."""
        if self._atajo_r_hilo is not None:
            return

        def escuchar():
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            mod = 0x1 | 0x2 | 0x4000  # ALT | CONTROL | MOD_NOREPEAT
            if not user32.RegisterHotKey(None, 4, mod, 0x52):  # R
                log.info("Ctrl+Alt+R ocupado: no puedo avisar de que el lector está apagado")
                return
            self._atajo_r_id = ctypes.windll.kernel32.GetCurrentThreadId()
            msg = wintypes.MSG()
            try:
                while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    if msg.message == 0x0312:  # WM_HOTKEY
                        try:
                            self.raiz.after(0, self._avisar_apagado)
                        except (tk.TclError, RuntimeError):
                            pass
            finally:
                user32.UnregisterHotKey(None, 4)
                self._atajo_r_id = None

        self._atajo_r_hilo = threading.Thread(target=escuchar, daemon=True)
        self._atajo_r_hilo.start()

    def _avisar_apagado(self):
        toast.mostrar(self.raiz, "Lector apagado.\nEnciéndelo en el panel (Ctrl+Alt+P).", 3.5)

    def _liberar_atajo_r(self):
        """Suelta Ctrl+Alt+R (antes de arrancar el lector, que lo registra él)."""
        if self._atajo_r_hilo is None:
            return
        try:
            import ctypes
            if self._atajo_r_id:
                ctypes.windll.user32.PostThreadMessageW(self._atajo_r_id, 0x0012, 0, 0)  # WM_QUIT
        except Exception:
            pass
        self._atajo_r_hilo.join(1.0)
        self._atajo_r_hilo = None

    # --- Atajo global del traductor (Ctrl+Alt+T, spec 24, S6) ---

    def _registrar_atajo_t(self):
        """Mientras el panel vive, Ctrl+Alt+T traduce lo seleccionado en cualquier app.

        Si el atajo ya está ocupado se anota en el log y se sigue: abrir el traductor desde
        el panel funciona igual, y el panel no puede fallar por esto.
        """
        if self._atajo_t_hilo is not None:
            return

        def escuchar():
            try:
                if ES_WINDOWS:
                    self._atajo_t_windows()
                else:
                    self._atajo_t_linux()
            except Exception:
                log.exception("El atajo Ctrl+Alt+T ha dejado de funcionar (el resto sigue)")

        self._atajo_t_hilo = threading.Thread(target=escuchar, daemon=True)
        self._atajo_t_hilo.start()

    def _atajo_t_windows(self):
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        mod = 0x1 | 0x2 | 0x4000  # ALT | CONTROL | MOD_NOREPEAT
        if not user32.RegisterHotKey(None, 5, mod, 0x54):  # T
            log.info("Ctrl+Alt+T ocupado: el traductor se abre desde el panel")
            return
        log.info("Atajo Ctrl+Alt+T activo")
        self._atajo_t_id = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:  # WM_HOTKEY
                    try:
                        self.raiz.after(0, self.traducir_seleccion)
                    except (tk.TclError, RuntimeError):
                        break
        finally:
            user32.UnregisterHotKey(None, 5)
            self._atajo_t_id = None

    def _atajo_t_linux(self):
        from pynput import keyboard

        log.info("Atajo <ctrl>+<alt>+t activo")

        def al_pulsar():
            try:
                self.raiz.after(0, self.traducir_seleccion)
            except (tk.TclError, RuntimeError):
                pass

        with keyboard.GlobalHotKeys({"<ctrl>+<alt>+t": al_pulsar}) as h:
            h.join()

    def _liberar_atajo_t(self):
        """Suelta Ctrl+Alt+T al cerrar el panel."""
        if self._atajo_t_hilo is None:
            return
        try:
            import ctypes
            if self._atajo_t_id:
                ctypes.windll.user32.PostThreadMessageW(self._atajo_t_id, 0x0012, 0, 0)  # WM_QUIT
        except Exception:
            pass
        self._atajo_t_hilo.join(1.0)
        self._atajo_t_hilo = None

    def poner_idioma(self, idioma):
        if idioma not in IDIOMAS:
            return
        anterior = self.cfg.get("idioma") or "es"
        self.cfg["idioma"] = idioma
        bloque = self._bloque_voz(crear=True)
        disponibles = voces.instaladas(estado.LECTOR_DIR, bloque.get("motor"), idioma)
        if disponibles:
            if bloque.get("voz") not in disponibles:
                bloque["voz"] = disponibles[0]
            self._mensaje(f"Idioma: {IDIOMAS[idioma]}")
            self.cfg_panel["idioma_voz"] = idioma
            estado.guardar_panel_json(self.cfg_panel)
        else:
            # Sin voces en ese idioma no se cambia nada: el lector se quedaria mudo
            self.cfg["idioma"] = anterior
            self._mensaje(f"No hay voces en {IDIOMAS[idioma]}: usa Instalar voces…", error=True)
        estado.guardar_lector_json(self.cfg)
        self._actualizar_todo()

    def poner_velocidad(self, clave):
        if clave not in VELOCIDADES:
            return
        self.cfg["velocidad"] = VELOCIDADES[clave]
        estado.guardar_lector_json(self.cfg)
        self._mensaje(f"Velocidad: {ETIQUETAS_VELOCIDAD[clave]}")
        self._actualizar_todo()

    def _bloque_voz(self, crear=False):
        idioma = self.cfg.get("idioma") or "es"
        voces_cfg = self.cfg.get("voces")
        if not isinstance(voces_cfg, dict):
            voces_cfg = self.cfg["voces"] = {}
        bloque = voces_cfg.get(idioma)
        if not isinstance(bloque, dict):
            if not crear:
                return {}
            bloque = {"motor": "piper", "voz": ""}
            voces_cfg[idioma] = bloque
        bloque.setdefault("motor", "piper")
        bloque.setdefault("voz", "")
        return bloque

    # --- Estado de la UI ---

    def _accion(self, mensaje, funcion, filas=()):
        """Lanza una accion lenta en un hilo; controles deshabilitados y filas «cargando»."""
        if self.ocupado:
            self._mensaje("Espera a que termine la acción anterior", error=True)
            return
        self.ocupado = True
        self._cargando = set(filas)
        self._mensaje(mensaje)
        self._habilitar(False)
        self._actualizar_filas()

        def trabajo():
            try:
                resultado = funcion()
            except Exception as e:
                log.exception("Accion fallida (%s)", mensaje)
                resultado = control.Resultado(False, f"Error: {e}")
            try:
                self.raiz.after(0, self._fin_accion, resultado)
            except (tk.TclError, RuntimeError):
                pass  # la ventana ya se cerro

        threading.Thread(target=trabajo, daemon=True).start()

    def _fin_accion(self, resultado):
        self.ocupado = False
        self._cargando = set()
        self.estado = estado.leer_estado()
        self._habilitar(True)
        if resultado is not None:
            self._mensaje(resultado.mensaje, error=not resultado.ok)
        self._gpu_ultimo = 0.0  # refresca ya VRAM y estados
        self._refrescar_gpu()
        self._actualizar_todo()
        self._refrescar_icono()

    def _habilitar(self, activo):
        for control_ in self._controles:
            try:
                if isinstance(control_, ttk.Combobox):
                    control_.configure(state="readonly" if activo else "disabled")
                else:
                    control_.configure(state="normal" if activo else "disabled")
            except tk.TclError:
                pass

    def _mensaje(self, texto, error=False):
        self.l_mensaje.configure(text=texto or "", fg=ACENTO if error else GRIS)

    def _pintar_grupo(self, grupo, elegido):
        for clave, boton in grupo.items():
            activo = clave == elegido
            boton.configure(bg=ACENTO if activo else BORDE,
                            fg=FONDO if activo else TEXTO,
                            activebackground=ACENTO, activeforeground=FONDO)

    def _poner_fila(self, fila, encendido, texto, detalle, color=None):
        """Punto + interruptor + línea de detalle de una fila. ``encendido`` None = cargando."""
        if encendido is None:
            color_punto, boton = AMBAR, ("Cargando…", BORDE, TEXTO)
        elif encendido:
            color_punto, boton = VERDE, ("Encendido", VERDE, FONDO)
        else:
            color_punto, boton = GRIS, ("Apagado", BORDE, TEXTO)
        fila["punto"].configure(fg=color or color_punto)
        fila["boton"].configure(text=boton[0], bg=boton[1], fg=boton[2],
                                activebackground=ACENTO, activeforeground=FONDO)
        fila["detalle"].configure(text=detalle)

    def _actualizar_todo(self):
        """Refresco completo: desplegables, idioma y velocidad (tras cada acción)."""
        idioma = self.cfg.get("idioma") or "es"
        self._pintar_grupo(self.b_idioma, idioma)
        velocidad = float(self.cfg.get("velocidad") or 1.0)
        clave_velocidad = min(VELOCIDADES, key=lambda c: abs(VELOCIDADES[c] - velocidad))
        self._pintar_grupo(self.b_velocidad, clave_velocidad)
        self._actualizar_desplegables(idioma)
        self._actualizar_filas()

    @staticmethod
    def _gb(mb):
        return f"{mb / 1024:.1f}".replace(".", ",") + " GB" if mb >= 1024 else f"{mb} MB"

    @staticmethod
    def _norm_ollama(nombre):
        nombre = (nombre or "").strip()
        return nombre if ":" in nombre else nombre + ":latest"

    def _fijar_combo(self, fila, etiquetas, actual):
        fila["combo"].configure(values=etiquetas)
        if actual in etiquetas:
            fila["var"].set(actual)
        elif not fila["var"].get():
            fila["var"].set(actual or "")

    def _actualizar_desplegables(self, idioma):
        ajustes = estado.leer_handy_settings() or {}
        # Dictado: modelos de Whisper descargados en Handy
        modelos = list(self._snap["whisper"])
        actual = ajustes.get("modelo_id") or ""
        if actual and actual not in [m["id"] for m in modelos]:
            modelos.append({"id": actual, "nombre": ajustes.get("modelo") or actual, "mb": 0})
        self._map_dictado = {}
        for m in modelos:
            tam = f" · {self._gb(m['mb'])}" if m["mb"] else ""
            self._map_dictado[f"{m['nombre']}{tam}"] = m["id"]
        self._dictado_actual = actual
        etiqueta = next((e for e, i in self._map_dictado.items() if i == actual), "")
        self._fijar_combo(self.f_dictado, list(self._map_dictado), etiqueta)
        self._mb_dictado = next((m["mb"] for m in modelos if m["id"] == actual), 0)

        # Asistente IA: modelos de `ollama list` con su tamaño
        self._map_ia = {}
        for m in self._modelos:
            self._map_ia[f"{m['nombre']} · {self._gb(m['mb'])}" if m["mb"] else m["nombre"]] = m["nombre"]
        self._ia_actual = self._norm_ollama(ajustes.get("modelo_resumen") or "")
        etiqueta = next((e for e, n in self._map_ia.items()
                         if self._norm_ollama(n) == self._ia_actual), "")
        self._fijar_combo(self.f_ia, list(self._map_ia), etiqueta)
        self._ia_actual = next((n for n in self._map_ia.values()
                                if self._norm_ollama(n) == self._ia_actual), self._ia_actual)

        # Modo del asistente (catalogo de config/modos.json) y si Handy coincide con el guardado
        self._actualizar_modo()

        # Lector: motor + voz instalados (idioma elegido)
        bloque = self._bloque_voz()
        self._map_lector = {}
        for motor in MOTORES:
            for voz in voces.instaladas(estado.LECTOR_DIR, motor, idioma):
                nombre = voces.etiqueta_voz(voz, motor, idioma)
                self._map_lector[f"{MOTORES[motor]} · {nombre}"] = (motor, voz)
        etiqueta = next((e for e, p in self._map_lector.items()
                         if p == (bloque.get("motor"), bloque.get("voz"))), "")
        self._fijar_combo(self.f_lector, list(self._map_lector), etiqueta)

        # Traducción: los dos modelos NLLB del catálogo y cuál está descargado
        self._map_traductor = {}
        for m in self._modelos_traductor:
            if m["instalado"] is None:
                tam = f" · descargar ({self._gb(m['mb'])})"
            else:
                tam = f" · {self._gb(int(m['instalado']))}"
            self._map_traductor[f"{m['nombre']}{tam}"] = m["id"]
        elegido = self._modelo_traductor()
        etiqueta = next((e for e, i in self._map_traductor.items() if i == elegido), "")
        self._fijar_combo(self.f_traduccion, list(self._map_traductor),
                          etiqueta if self._map_traductor else "")

    def _actualizar_modo(self):
        try:
            catalogo = control.modos_disponibles()
            activo = control.modo_activo()
            coincide = control.comprobar_modo()
        except Exception:
            log.exception("No se pudo leer el modo del asistente")
            return
        self._map_modo = {m["nombre"]: m["id"] for m in catalogo}
        self.combo_modo.configure(values=list(self._map_modo))
        self.var_modo.set(activo["nombre"])
        if not coincide.ok:
            self.l_modo.configure(text=coincide.mensaje, fg=ACENTO)
            return
        texto = activo.get("descripcion") or ""
        if activo.get("salida") == "voz":
            texto = (texto + " " if texto else "") + ("Mientras este modo esté activo, todo lo que dictes "
                                                       "(con cualquiera de los dos atajos) se lee en voz alta y no se pega.")
        self.l_modo.configure(text=texto, fg=GRIS)

    def _actualizar_filas(self):
        """Refresco ligero (cada segundo): puntos, interruptores y textos de estado."""
        cargando = self._cargando
        # Dictado
        en = self._handy_en_marcha
        if "dictado" in cargando:
            self._poner_fila(self.f_dictado, None, "", "Trabajando…")
        elif en is None:
            self._poner_fila(self.f_dictado, False, "", "Comprobando…")
        elif en:
            gb = f" · ~{self._gb(self._mb_dictado)} de VRAM (aprox.)" if self._mb_dictado else ""
            self._poner_fila(self.f_dictado, True, "", f"Activo con Whisper{gb}")
        else:
            self._poner_fila(self.f_dictado, False, "", "Cerrado: no usa VRAM. Los atajos de dictado no funcionan.")
        # Asistente IA
        cargados = self._snap["cargados"]
        if "ia" in cargando:
            self._poner_fila(self.f_ia, None, "", "Trabajando…")
        elif cargados:
            lista = ", ".join(f"{c['nombre']} ({self._gb(c['mb'])})" if c["mb"] else c["nombre"]
                              for c in cargados)
            self._poner_fila(self.f_ia, True, "", f"Cargado: {lista}")
        else:
            self._poner_fila(self.f_ia, False, "",
                             "Descargado: no usa VRAM. Se carga solo al usar el atajo del asistente.")
        # Lector
        texto, color = self._texto_lector()
        vivo = estado.lector_vivo() or {}
        motor = (vivo.get("motor") or self._bloque_voz().get("motor") or "").lower()
        donde = RESUMEN_MOTOR.get(motor, ("", ""))[0]
        if texto == "parado":
            self._poner_fila(self.f_lector, False, "", "Cerrado: no gasta RAM ni CPU.")
        else:
            extra = f" · {donde}" if donde else ""
            if donde == "GPU" and motor in voces.INFO_CALIDAD:
                extra += f" ~{str(voces.INFO_CALIDAD[motor]['vram_gb']).replace('.', ',')} GB de VRAM"
            self._poner_fila(self.f_lector, True, "", f"{texto.capitalize()}{extra}",
                             color=color)
        # Traducción
        self._poner_fila_traduccion(cargando)

    def _poner_fila_traduccion(self, cargando):
        """Punto, interruptor y detalle del traductor (modelo, CPU/GPU y si está bajado)."""
        if "traduccion" in cargando:
            self._poner_fila(self.f_traduccion, None, "", "Trabajando…")
            return
        if self._descargando_traductor:
            nombre = self._nombre_modelo(self._descargando_traductor)
            self._poner_fila(self.f_traduccion, None, "", f"Descargando {nombre}…")
            return
        if not self._modelos_traductor:
            # El catálogo llega en un hilo: mientras tanto no es que falten librerías
            cargando_catalogo = (self._traductor_hilo is not None
                                 and self._traductor_hilo.is_alive())
            self._poner_fila(self.f_traduccion, None if cargando_catalogo else False, "",
                             "Comprobando el modelo…" if cargando_catalogo else
                             "No encuentro el motor de traducción "
                             "(faltan librerías del lector).")
            return
        ident = self._modelo_traductor()
        modelo = next((m for m in self._modelos_traductor if m["id"] == ident), {})
        nombre = modelo.get("nombre") or ident
        donde = "GPU" if self._dispositivo_traductor() == "cuda" else "CPU · sin usar la GPU"
        if modelo.get("instalado") is None:
            nota = f"sin descargar ({self._gb(modelo.get('mb') or 0)}): se baja al elegirlo"
        else:
            nota = f"descargado ({self._gb(int(modelo['instalado']))})"
        encendido = bool(self.estado.get("traductor"))
        self._poner_fila(self.f_traduccion, encendido, "", f"{nombre} · {donde} · {nota}")

    def _texto_lector(self):
        """(texto corto, color) del estado del lector."""
        if not estado.lector_en_marcha():
            if self.estado.get("lector"):
                return "arrancando…", AMBAR
            return "parado", GRIS
        vivo = estado.lector_vivo() or {}
        if vivo.get("estado") == "cargando":
            return "cargando la voz…", AMBAR
        if vivo.get("estado") == "leyendo":
            return "leyendo", VERDE
        return "listo", VERDE

    # --- GPU y estado de Handy/Ollama (en hilo: arranca procesos) ---

    def _refrescar_gpu(self):
        if self._gpu_hilo is not None and self._gpu_hilo.is_alive():
            return
        if time.monotonic() - self._gpu_ultimo < 3:
            return
        self._gpu_ultimo = time.monotonic()

        def trabajo():
            try:
                datos = {"handy": control.handy_en_marcha(),
                         "cargados": control.ollama_cargados(),
                         "vram": control.vram_gpu(),
                         "whisper": control.modelos_whisper()}
            except Exception:
                log.exception("No se pudo comprobar la GPU")
                datos = {"handy": False, "cargados": [], "vram": None, "whisper": []}
            try:
                self.raiz.after(0, self._poner_gpu, datos)
            except (tk.TclError, RuntimeError):
                pass

        self._gpu_hilo = threading.Thread(target=trabajo, daemon=True)
        self._gpu_hilo.start()

    def _poner_gpu(self, datos):
        self._handy_en_marcha = datos["handy"]
        self._snap = {"cargados": datos["cargados"], "whisper": datos["whisper"]}
        vram = datos["vram"]
        if vram:
            usada, total = vram
            fraccion = min(1.0, usada / total) if total else 0
            color = VERDE if fraccion < 0.6 else (AMBAR if fraccion < 0.85 else ROJO)
            self.l_vram.configure(
                text=f"VRAM  {usada / 1024:.1f} / {total / 1024:.0f} GB".replace(".", ","), fg=TEXTO)
            self.barra_vram.update_idletasks()
            ancho = self.barra_vram.winfo_width()
            self.barra_vram.delete("barra")
            self.barra_vram.create_rectangle(0, 0, ancho * fraccion, self._px(8), fill=color,
                                             outline="", tags="barra")
        else:
            self.l_vram.configure(text="VRAM: no hay GPU NVIDIA que leer", fg=GRIS)
        if not self.ocupado:
            self._actualizar_desplegables(self.cfg.get("idioma") or "es")
        self._actualizar_filas()

    # --- Instalador de voces ---

    def abrir_instalador(self):
        if self._ventana_voces is not None and self._ventana_voces.winfo_exists():
            self._ventana_voces.lift()
            return
        ventana = tk.Toplevel(self.raiz)
        self._ventana_voces = ventana
        ventana.title("Instalar voces")
        ventana.configure(bg=FONDO)
        ventana.geometry(f"{round(470 * self.escala)}x{round(400 * self.escala)}")
        ventana.transient(self.raiz)
        idioma = self.cfg.get("idioma") or "es"
        tk.Label(ventana, text=f"Voces · {IDIOMAS.get(idioma, idioma)}",
                 bg=FONDO, fg=TEXTO, font=(FAMILIA, 13, "bold")).pack(
                     anchor="w", padx=self._px(16), pady=(self._px(14), self._px(2)))
        tk.Label(ventana, text="Supertonic: modelo de ~400 MB (CPU). Voces Piper: 60–120 MB cada una.",
                 bg=FONDO, fg=GRIS, font=(FAMILIA, 9)).pack(anchor="w", padx=self._px(16))

        self._filas_voces = {}
        for entrada in voces.catalogo(idioma):
            fila = tk.Frame(ventana, bg=FONDO)
            fila.pack(fill="x", padx=self._px(16), pady=(self._px(8), 0))
            izq = tk.Frame(fila, bg=FONDO)
            izq.pack(side="left", fill="x", expand=True)
            tk.Label(izq, text=entrada["id"], bg=FONDO, fg=TEXTO,
                     font=(FAMILIA, 10, "bold")).pack(anchor="w")
            tk.Label(izq, text=entrada["descripcion"], bg=FONDO, fg=GRIS,
                     font=(FAMILIA, 8)).pack(anchor="w")
            der = tk.Frame(fila, bg=FONDO)
            der.pack(side="right")
            estado_voz = tk.Label(der, text="", bg=FONDO, fg=GRIS, font=(FAMILIA, 8))
            estado_voz.pack(side="left", padx=(0, self._px(6)))
            boton = tk.Button(der, text="Descargar", command=lambda e=entrada: self._descargar(e),
                              bg=TARJETA, fg=TEXTO, activebackground=ACENTO,
                              activeforeground=FONDO, relief="flat", bd=0,
                              highlightthickness=0, cursor="hand2",
                              padx=self._px(8), pady=self._px(2),
                              font=(FAMILIA, 9))
            boton.pack(side="left")
            self._filas_voces[entrada["id"]] = (estado_voz, boton)

        self._progreso_voces = tk.Label(ventana, text="", bg=FONDO, fg=GRIS,
                                        font=(FAMILIA, 9), wraplength=self._px(430),
                                        justify="left")
        self._progreso_voces.pack(side="bottom", anchor="w", padx=self._px(16),
                                  pady=(self._px(8), self._px(12)))
        self._refrescar_instalador(idioma)

    def _refrescar_instalador(self, idioma):
        for entrada in voces.catalogo(idioma):
            fila = self._filas_voces.get(entrada["id"])
            if not fila:
                continue
            etiqueta, boton = fila
            mb = voces.tamano_mb_instalada(entrada["id"], estado.LECTOR_DIR)
            if mb is not None:
                etiqueta.configure(text=f"instalada · {mb:g} MB")
                boton.configure(state="disabled", text="Instalada")
            else:
                etiqueta.configure(text=f"{entrada['mb']} MB")
                boton.configure(state="normal", text="Descargar")

    def _descargar(self, entrada):
        fila = self._filas_voces.get(entrada["id"])
        if fila:
            _etiqueta, boton = fila
            boton.configure(state="disabled", text="Descargando…")
        if self._progreso_voces is not None:
            self._progreso_voces.configure(text=f"Descargando {entrada['id']}…")

        def progreso(texto):
            try:
                self.raiz.after(0, self._progreso_voces.configure, {"text": texto})
            except (tk.TclError, RuntimeError):
                pass

        def trabajo():
            ok, mensaje = voces.descargar(entrada["id"], estado.LECTOR_DIR, progreso)
            try:
                self.raiz.after(0, self._fin_descarga, entrada["id"], ok, mensaje)
            except (tk.TclError, RuntimeError):
                pass

        threading.Thread(target=trabajo, daemon=True).start()

    def _fin_descarga(self, nombre, ok, mensaje):
        ventana = self._ventana_voces
        if ventana is None or not ventana.winfo_exists():
            return
        if self._progreso_voces is not None:
            self._progreso_voces.configure(text=mensaje, fg=GRIS if ok else ACENTO)
        self._refrescar_instalador(self.cfg.get("idioma") or "es")
        if ok:
            bloque = self._bloque_voz(crear=True)
            if nombre == "supertonic":
                bloque["motor"] = "supertonic"
                bloque["voz"] = voces.recomendada("supertonic", self.cfg.get("idioma") or "es")
                estado.guardar_lector_json(self.cfg)
                mensaje = "Supertonic instalado y elegido como motor"
            elif (bloque.get("motor") or "piper") == "piper":
                bloque["voz"] = nombre
                estado.guardar_lector_json(self.cfg)
            else:
                mensaje = f"{nombre} instalada: cambia el motor a Piper para usarla"
        self._actualizar_todo()
        self._mensaje(mensaje, error=not ok)

    # --- Ventana: mostrar/ocultar/salir ---

    def mostrar(self):
        self._cargar_modelos()
        try:
            self.raiz.deiconify()
            self.raiz.lift()
            self.raiz.focus_force()
        except tk.TclError:
            pass

    def ocultar(self):
        try:
            ayuda.cerrar_todas()  # tooltips y ventanas de ayuda no deben quedar flotando
        except Exception:
            log.exception("No se pudieron cerrar las ayudas")
        try:
            self.raiz.withdraw()
        except tk.TclError:
            pass

    def alternar_visible(self):
        try:
            if self.raiz.state() == "withdrawn":
                self.mostrar()
            else:
                self.ocultar()
        except tk.TclError:
            pass

    def salir(self):
        """Termina el panel sin tocar el lector."""
        self.cerrando = True
        try:
            self._liberar_atajo_r()
        except Exception:
            log.exception("No se pudo soltar el atajo del aviso")
        try:
            self._liberar_atajo_t()
        except Exception:
            log.exception("No se pudo soltar el atajo del traductor")
        try:
            ayuda.cerrar_todas()
            toast.cerrar_todos()
        except Exception:
            log.exception("No se pudieron cerrar las ventanas de ayuda")
        if self.icono is not None:
            try:
                self.icono.stop()
            except Exception:
                log.exception("No se pudo parar el icono de la bandeja")
        try:
            self.raiz.destroy()
        except tk.TclError:
            pass

    # --- Bandeja y atajo ---

    def _refrescar_icono(self):
        if self.icono is not None:
            try:
                self.icono.update_menu()
            except Exception:
                log.exception("No se pudo actualizar el menu del icono")

    def iniciar_bandeja(self):
        def abrir():
            self.raiz.after(0, self.mostrar)

        def lector(valor):
            self.raiz.after(0, self.poner_lector, valor)

        def salir():
            self.raiz.after(0, self.salir)

        try:
            self.icono = icono.crear_icono(abrir, lector, salir, lambda: self.estado)
        except Exception:
            log.exception("No se pudo crear el icono de la bandeja")
            self.icono = None
            return

        def run():
            try:
                self.icono.run()
            except Exception:
                log.exception("El icono de la bandeja ha dejado de funcionar")

        threading.Thread(target=run, daemon=True).start()

    def iniciar_atajo(self):
        atajo = self.cfg_panel.get("atajo") or "ctrl+alt+p"
        threading.Thread(target=self._escuchar_atajo, args=(atajo,), daemon=True).start()

    def _escuchar_atajo(self, atajo):
        try:
            if ES_WINDOWS:
                self._atajo_windows(atajo)
            else:
                self._atajo_linux(atajo)
        except Exception:
            log.exception("El atajo %s ha dejado de funcionar (la bandeja sigue)", atajo)

    def _atajo_windows(self, atajo):
        import ctypes
        from ctypes import wintypes

        datos = _parsear_atajo(atajo)
        if datos is None:
            log.warning("Atajo no valido: %s (se usa solo la bandeja)", atajo)
            return
        mod, vk = datos
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 2, mod, vk):
            log.warning("El atajo %s ya esta en uso (se usa solo la bandeja)", atajo)
            return
        log.info("Atajo %s activo", atajo)
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:  # WM_HOTKEY
                    try:
                        self.raiz.after(0, self.alternar_visible)
                    except (tk.TclError, RuntimeError):
                        break
        finally:
            user32.UnregisterHotKey(None, 2)

    def _atajo_linux(self, atajo):
        from pynput import keyboard

        nombres = {"ctrl": "<ctrl>", "control": "<ctrl>", "alt": "<alt>", "shift": "<shift>",
                   "win": "<cmd>", "super": "<cmd>", "space": "<space>", "espacio": "<space>"}
        partes = []
        for parte in atajo.lower().split("+"):
            if parte in nombres:
                partes.append(nombres[parte])
            elif re.fullmatch(r"f([1-9]|1[0-2])", parte):
                partes.append(f"<{parte}>")
            else:
                partes.append(parte)
        combo = "+".join(partes)
        log.info("Atajo %s activo", combo)

        def al_pulsar():
            try:
                self.raiz.after(0, self.alternar_visible)
            except (tk.TclError, RuntimeError):
                pass

        with keyboard.GlobalHotKeys({combo: al_pulsar}) as h:
            h.join()

    # --- Arranque ---

    def arrancar(self):
        self._tick()
        self.iniciar_bandeja()
        self.iniciar_atajo()
        self._registrar_atajo_t()  # Ctrl+Alt+T traduce lo seleccionado (spec 24)
        self.raiz.after(300, self._aplicar_estado_inicial)

    def _aplicar_estado_inicial(self):
        """Solo hay un estado: el lector encendido o apagado (los atajos conviven)."""
        encendido = bool(self.estado.get("lector"))
        log.info("Estado inicial: lector %s", "encendido" if encendido else "apagado")
        try:
            coincide = control.comprobar_modo()
            if not coincide.ok:
                log.warning("Modo del asistente: %s", coincide.mensaje)
        except Exception:
            log.exception("No se pudo comprobar el modo del asistente")
        if self.estado.get("traductor"):
            self._precargar_traductor()  # en un hilo: el panel no espera al modelo
        if not encendido:
            self._registrar_atajo_r()  # para avisar si se pulsa Ctrl+Alt+R
            return
        self._accion("Arrancando el lector…", control.arrancar_lector)

    def _tick(self):
        if self.cerrando:
            return
        try:
            self._actualizar_filas()
            self._refrescar_gpu()
            self._vigilar_lector()
        except Exception:
            log.exception("Error refrescando el estado")
        try:
            self.raiz.after(1000, self._tick)
        except (tk.TclError, RuntimeError):
            pass

    def _vigilar_lector(self):
        """Si debe estar encendido y lleva ~10 s sin latido, se vuelve a arrancar."""
        if not self.estado.get("lector") or self.ocupado:
            self._sin_latido = 0
            return
        if estado.lector_en_marcha():
            self._sin_latido = 0
            return
        self._sin_latido = getattr(self, "_sin_latido", 0) + 1
        if self._sin_latido >= 10:
            self._sin_latido = 0
            log.info("El lector no responde: se vuelve a arrancar")
            self._liberar_atajo_r()  # por si el panel lo estaba escuchando
            self._accion("Reiniciando el lector…", control.arrancar_lector)


def una_sola_instancia():
    """Mutex de Windows / flock de Linux. None si ya hay un panel abierto."""
    try:
        estado.BASE.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    if ES_WINDOWS:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        handle = kernel32.CreateMutexW(None, False, "Local\\asistente-voz-local-panel")
        if not handle or kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return handle
    import fcntl
    f = open(estado.BASE / "panel.lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def main():
    ap = argparse.ArgumentParser(description="Panel de voz del asistente local")
    ap.add_argument("--simular", action="store_true",
                    help="no toca Handy, Ollama ni el lector (pruebas de UI)")
    args = ap.parse_args()

    destinos = []
    try:
        destinos.append(logging.FileHandler(DIR / "panel.log", encoding="utf-8"))
    except OSError:
        pass
    if sys.stdout:
        destinos.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=destinos or [logging.NullHandler()],
                        format="%(asctime)s %(levelname)s %(message)s")

    if args.simular:
        control.SIMULAR = True
        log.info("Modo simulacion: Handy, Ollama y lector no se tocan")
    global _CANDADO
    _CANDADO = una_sola_instancia()
    if _CANDADO is None:
        log.info("Ya hay un panel abierto: se sale")
        return

    if ES_WINDOWS:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except OSError:
            pass

    raiz = tk.Tk()
    panel = Panel(raiz)
    panel.arrancar()
    try:
        raiz.mainloop()
    except KeyboardInterrupt:
        pass
    finally:
        if panel.icono is not None:
            try:
                panel.icono.stop()
            except Exception:
                pass
        log.info("Panel cerrado")


if __name__ == "__main__":
    main()

