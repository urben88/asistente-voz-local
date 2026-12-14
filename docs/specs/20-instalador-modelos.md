# Spec 20 — Elegir modelos en el instalador (recomendado por defecto)

Estado: aprobada (petición del usuario 2026-10-28), pendiente de implementar. Solo Windows
(`scripts/install.ps1`); Linux en otra spec.

## Petición (literal)

> «quiero que dé la opción dentro del instalador para poder instalarlo, el que recomiendo, el que lo
> ponga por defecto.»

## Requisitos

- **R1 — Pregunta al instalar.** Antes de descargar modelos, el instalador muestra:
  1. **Recomendado (ligero)** — por defecto: dictado Whisper large-v3-turbo **q8_0**, asistente
     **Gemma 4 E2B QAT** con contexto 4096 (modelo `asistente-gemma4-e2b`), modelos siempre cargados.
  2. **Calidad (pesado)**: lo que instala hoy (Whisper large-v3-turbo, `gemma4:e4b` y
     `qwen3:4b-instruct` de respaldo).
  Enter (o no responder en 15 s) elige el 1. Cada opción muestra su descarga aproximada y la VRAM.
- **R2 — Sin preguntar.** Un parámetro `-Modelos recomendado|calidad` evita la pregunta. Con
  `-AsistenteModelo` sigue mandando el modelo indicado. `-Simular` muestra lo que haría.
- **R3 — Opción recomendada completa.** Descarga `ggml-large-v3-turbo-q8_0.bin` con verificación
  sha256 y pone `selected_model` a ese id en `settings_store.json`. Crea `asistente-gemma4-e2b`
  con un Modelfile del repo (`config/`) desde el modelo base QAT, con `num_ctx 4096`. Configura
  `OLLAMA_KEEP_ALIVE=-1` en el entorno del usuario. Handy usa ese modelo para el resumen.
- **R4 — Idempotente.** Si ya está todo, no descarga ni crea nada otra vez (como el resto del
  instalador).
- **R5 — Docs.** README: pasos y tamaños de descarga de las dos opciones, y el parámetro nuevo.

## Comprobación

- `install.ps1 -Simular` con cada opción muestra los modelos correctos y no toca nada.
- En esta máquina (ya instalada), la opción recomendada no descarga nada y termina en verde.
