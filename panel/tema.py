"""Paleta y tipografia del panel (spec 24).

Estaba dentro de ``panel.py``; se saca aqui para que la ventana del traductor use
exactamente los mismos colores y la misma fuente, sin copiarlos.
"""

import sys

ES_WINDOWS = sys.platform == "win32"

# Tema oscuro como la pildora de Handy
FONDO = "#2c2b29"
TARJETA = "#3a3936"
TEXTO = "#fbfbfb"
GRIS = "#a3a09a"
ACENTO = "#f28cbb"
BORDE = "#4a4944"
VERDE = "#8fd8a0"   # encendido / listo
AMBAR = "#f2c46b"   # cargando / arrancando
ROJO = "#ff8a80"    # error
FAMILIA = "Segoe UI" if ES_WINDOWS else "DejaVu Sans"
ANCHO = 500         # ancho de la ventana (px logicos)
ANCHO_TEXTO = ANCHO - 76
