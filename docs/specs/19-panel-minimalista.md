# Spec 19 — Panel minimalista con control de las tres partes

Estado: aprobada (petición del usuario 2026-10-28), pendiente de implementar.

## Petición (literal)

> «quiero que la interfaz de la aplicación de panel … hagan mucho más minimalista, con las opciones
> correctas, que funcione bien, que me muestre lo que tengo instalado, que puedo hacer cambios en las
> tres partes, pero más minimalista, es más fácil de tener el control de apagar, encender las cosas,
> los modelos, para poder limpiar mi VRAM, por ejemplo, si no quiero la herramienta.»

## Cambio de criterio

Spec 07 decía que el panel **no abre ni cierra Handy ni Ollama**. El usuario lo cambia: ahora el
panel **sí** enciende y apaga las tres partes para liberar VRAM. Handy sigue siendo el motor de
dictado (no se reimplementa); el panel es el único sitio de control.

## Requisitos

- **R1 — Una sola vista, sin pestañas.** Cabecera con la VRAM usada / total (barra + «4,3 / 8 GB»)
  y un botón **«Liberar VRAM»** (descarga los modelos de Ollama y cierra Handy; el lector usa CPU,
  salvo XTTS/Chatterbox, y entonces también se apaga).
- **R2 — Tres filas iguales**: **Dictado** (Handy), **Asistente IA** (Ollama), **Lector**. Cada fila:
  punto de estado (verde activo / gris apagado / ámbar cargando), nombre, modelo en uso, VRAM que
  ocupa si se sabe, y un interruptor encender/apagar.
  - Dictado: encender = abrir Handy; apagar = cerrar Handy (libera Whisper).
  - Asistente IA: encender = precargar el modelo del resumen; apagar = `ollama stop` de los modelos
    cargados (vuelve a cargarse solo si se usa el atajo del asistente; dilo en el tooltip).
  - Lector: igual que ahora.
- **R3 — Lo instalado y cambiarlo.** Cada fila tiene un desplegable con **lo instalado**:
  - Dictado: modelos de Whisper descargados en Handy; elegir uno lo escribe en los ajustes de Handy
    y reinicia Handy (como ya hace `cambiar_modelo_resumen`).
  - Asistente IA: modelos de `ollama list` con su tamaño (reutiliza `modelos_ollama`,
    `cambiar_modelo_resumen`).
  - Lector: motor + voz instalados.
- **R4 — Ajustes secundarios plegados.** Idioma, velocidad, instalar voces y guía de voces del
  lector quedan en un «Más ajustes» plegable de la fila Lector. Atajos: una sola línea al pie.
  Fuera los párrafos explicativos; lo necesario va en tooltips.
- **R5 — Funciona bien.** Las acciones lentas (arrancar Handy, cargar modelos) van en hilo con
  estado «cargando…» y no congelan la ventana; los errores se ven en la línea de mensaje. El estado
  se refresca solo (el `_tick` actual) tras cada acción.
- **R6 — Sin regresiones.** Se mantienen: bandeja, `Ctrl+Alt+P`, una sola instancia, el toast de
  `Ctrl+Alt+R` con el lector apagado (spec 16), la recarga del lector al cambiar `lector.json`.

## Fuera de alcance

Cambiar prompts o atajos de Handy desde el panel (se puede en otra spec).

## Comprobación

- El panel arranca sin errores (`python panel/panel.py`) y se ve en una sola vista.
- Apagar las tres partes deja la VRAM de Handy y Ollama en ~0 (`nvidia-smi`); encenderlas la recupera.
- Cambiar de modelo en Dictado y en IA queda escrito en `settings_store.json` de Handy.
- `lector/pruebas_filtro.py` sigue todo OK.
