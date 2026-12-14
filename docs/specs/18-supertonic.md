# Spec 18 — Supertonic 3 como voz por defecto (CPU, sin VRAM)

Estado: implementada e instalada en Windows (2026-10-28), pendiente de la prueba de oído del usuario.
Fecha: 2026-10-28

## Objetivo

Que el lector deje de usar la GPU. XTTS ocupaba ~1,8 GB de VRAM (y compite con Handy y Ollama).
Supertonic 3 corre en CPU/RAM con ONNX Runtime y habla español e inglés.

## Fuente

- Modelo: Hugging Face `supertone-oss-archive/supertonic-3` (revisión `aafc6e32…` fijada). El repo original está archivado.
- Código de referencia: `py/helper.py` de `supertone-oss-archive/supertonic` (el lector lo adapta; no usa el paquete pip).
- Licencia del modelo: OpenRAIL-M (uso permitido con restricciones de uso responsable).
- 99M parámetros, 31 idiomas (`es`, `en`…), salida 44,1 kHz, 10 voces: `M1`-`M5`, `F1`-`F5` (valen para todos los idiomas).

## Requisitos

R1. `lector/tts_supertonic.py`: inferencia ONNX (4 modelos) solo con `numpy` + `onnxruntime` (ya viene con `kokoro-onnx`). Solo `CPUExecutionProvider`.
R2. `SupertonicMotor` en `lector/motor.py`: misma interfaz que los demás (`sr`, `nombre`, `motor`, `voz`, `crear`) y `crear_segmentos` como XTTS, para los tramos en inglés con la misma voz (spec 17; opción `ingles_xtts`).
R3. `cargar_motor` con `{"motor": "supertonic", "voz": "M1"}`; si falta el modelo, error claro («Instala la voz desde el panel»).
R4. Modelo en `lector/modelo/supertonic/` (~400 MB). Descarga con verificación de tamaño y sha256 (los 4 ONNX grandes): `python tts_supertonic.py --descargar <dir>`.
R5. Panel: motor «Supertonic» (recomendado), 10 voces, fila «supertonic» en «Instalar voces…» que descarga el modelo y lo elige.
R6. Instalador de Windows: descarga el modelo en la fase 6. Config por defecto: `voces.es` y `voces.en` = `supertonic` / `M1`.

## Decisiones

- Voz por defecto `M1`: es la que usan los ejemplos oficiales y la masculina, como la «Luis Moray» que había. No se pudo comparar de oído; las otras 9 están en el selector.
- Velocidad: `1,05 × velocidad del lector` (1,05 es el valor por defecto de Supertonic). 8 pasos de difusión (valor por defecto).
- Con `ingles_xtts` activo, las frases en inglés de 3 palabras o más salen con `lang="en"` y la misma voz.
- XTTS y Chatterbox siguen disponibles como opcionales (GPU).

## Medido en este PC (CPU, voz ya cargada)

- Carga: 1,6-3,2 s. RAM del proceso: ~550 MB. VRAM del proceso: 0 (no aparece en `nvidia-smi --query-compute-apps`).
- Velocidad: 2,3-3,7× más rápido que el tiempo real (frases de ~6 s en 1,6-2,6 s).

## Pendiente

- Linux (`install.sh`/`comun.sh`): no se ha tocado. Hace falta descargar el modelo igual (`tts_supertonic.py --descargar`) y poner el motor por defecto. El panel y el lector ya son multiplataforma.
- `onnxruntime` llega como dependencia de `kokoro-onnx`; si algún día se quita Kokoro, añadirlo a `requirements.txt`.
- Prueba de oído: comparar `M1` con otras voces y con XTTS.
