# Spec 22 — Modos del asistente IA («Libre» y «Explicar código»)

Estado: aprobada (petición del usuario 2026-10-29), implementada (sin commit). Rama: `feat/panel-y-lectura-natural`
(con cambios sin commit de las specs 18-21: no se hace commit sin que lo pida el usuario).
Pruebas: `lector/pruebas_filtro.py` (script propio, `python lector/pruebas_filtro.py`) y pruebas nuevas en el mismo estilo.

## Specs

- **S1 — Desplegable de modo.** En la fila **Asistente IA** del panel hay un desplegable «Modo» con los
  modos del catálogo. De momento: **Libre** (el comportamiento actual) y **Explicar código**. Literal:
  > «quiero que en el apartado haya un desplegable donde pueda elegir el modo que quiero que funcione el
  > asistente de IA. Es decir, modo libre de momento, que sería el actual, y por ejemplo ahora el explicar
  > código. Y añadiré más a futuro.»
- **S2 — Catálogo ampliable.** Los modos viven en un fichero de datos (`config/modos.json`) y cada modo
  con prompt propio en `prompts/` (por ejemplo, `prompts/explicar-codigo.md`). Para añadir un modo basta
  con una entrada nueva y su prompt, sin tocar código. Campos mínimos: `id`, `nombre`, `entrada`
  (`"ninguna"` | `"portapapeles"`), `salida` (`"pegar"` | `"voz"`) y `prompt` (ruta del `.md`).
  «Libre» es `salida: "pegar"` y no usa script: Handy funciona exactamente como ahora.
- **S3 — Explicar código.** Literal:
  > «yo tengo copiado el código, hablo a la gente, le digo, vale, no entiendo el código […] usará este
  > prompt y me lo hará como de profesor, me explicará lo más importante de forma breve y sencilla según
  > lo que yo le haya determinado de oye no entiendo esto en concreto.»
  Con el modo activo, al dictar con cualquiera de los dos atajos de Handy, la IA recibe **el código del
  portapapeles + la duda dictada** y responde como profesor: breve, sencillo, centrado en lo que se
  preguntó, en español y en texto apto para leer en voz alta (sin bloques de código largos).
- **S4 — Se lee en voz alta, no se pega.** Literal:
  > «que solamente me lo dicte y que no lo pegue. Es decir, que se me guarde como está haciendo ahora en
  > el clipboard pero que me lo hable directamente.»
  La respuesta queda en el portapapeles y el lector la dice en voz alta (con su limpieza y pronunciación
  de siempre). No se pega nada.
- **S5 — Activación solo por ajuste.** Literal: «solamente si tengo una opción activada en mis ajustes».
  Es el modo del desplegable: con **Libre** nada cambia. Mientras el modo no es Libre, **todo** dictado
  se trata como pregunta de ese modo (Handy no distingue atajos al entregar el texto; el usuario lo aceptó).
- **S6 — Avisos, nunca fallos silenciosos.** Portapapeles vacío → aviso «Copia primero el código».
  Ollama caído o error → aviso con el motivo. Lector apagado → la respuesta queda en el portapapeles
  y aviso «Lector apagado: la respuesta está en el portapapeles». Reutiliza la píldora/toast existentes.
- **S7 — Paridad Linux.** Mismo comportamiento en Linux (`install.sh`/`comun.sh`), con su script ejecutable.
- **S8 — Docs y ayuda.** `docs/detalle.md` (sección del panel y atajos), ayuda del panel
  (`panel/ayuda.py`) y una línea en el README.

## Diseño (comprobado en el código de Handy v0.9.7)

- Handy solo sustituye `${output}` en el prompt; el prompt activo y la forma de pegar son **globales**.
- `paste_method: "external_script"` + `external_script_path`: Handy ejecuta
  `Command::new(ruta).arg(texto)` (un solo argumento, sin stdio, no espera a hijos).
  `clipboard_handling: "dont_modify"` evita que Handy pise el portapapeles después.
- **Al pasar a un modo con `salida: "voz"`** el panel, con `_cambiar_ajuste_handy` (cierra, cambia, reabre):
  pone `paste_method: "external_script"`, `external_script_path` al lanzador, `clipboard_handling:
  "dont_modify"` y `post_process_selected_prompt_id` al de limpieza (`default_improve_transcriptions`),
  para que la duda llegue limpia y el prompt maestro no responda sin ver el código.
  Guarda los valores anteriores en `estado.json` y **los restaura al volver a Libre**. Si algo falla,
  deja Handy como estaba y lo dice. Al arrancar, el panel comprueba que Handy coincide con el modo guardado.
- **Lanzador en Windows:** tiene que ser un `.exe` que reciba el argumento intacto (Python no está en el
  PATH y un `.cmd` destroza `%`, `&`, `^`, comillas y saltos de línea). Opción preferida: entrada
  `gui-scripts` de un `pyproject.toml` mínimo instalado en el venv del lector (genera `…\Scripts\<nombre>.exe`).
  El argumento es solo la duda dictada, que es corta; el código se lee del portapapeles.
- **Script del modo** (`lector/modo_asistente.py` o similar): lee el modo activo y su catálogo, toma el
  portapapeles, llama a Ollama (`/api/chat`, el modelo de post-proceso configurado en Handy) con el prompt
  del modo, escribe la respuesta en el portapapeles y la entrega al lector.
- **Canal hacia el lector:** el lector no tiene hoy ninguna entrada de texto. Se añade un fichero de
  petición en la carpeta de datos (junto a `lector-vivo.json`), con escritura atómica, que el lector
  vigila y lee por **su camino normal** (`limpiar` → `trocear` → pronunciación → motor). No se monta un
  segundo camino de TTS.

## Tareas

| ID | Specs | Ruta | Estado |
|---|---|---|---|
| T1 | S2, S3 | delegada (resolutor) | hecho: `config/modos.json` + `prompts/explicar-codigo.md` + `lector/modos.py` (catálogo validado) |
| T2 | S4, S6 | delegada (resolutor) | hecho: `lector/modo_asistente.py`, `lector/portapapeles.py`, canal `lector-peticion.json` en `lector.py`, lanzador `asistente-modo.exe` (`lector/pyproject.toml`) |
| T3 | S1, S5 | delegada (resolutor) | hecho: desplegable «Modo» + `control.cambiar_modo` / `comprobar_modo` (`panel/panel.py`, `panel/control.py`, `panel/estado.py`) |
| T4 | S7, S8 | delegada (resolutor) | hecho: `install.ps1`, `install.sh`, `comun.sh`, `docs/detalle.md`, `panel/ayuda.py`, `README.md` (sin commit) |

Ruta: delegada por el límite de contexto del hilo principal (~110k tokens). Riesgo: ítem 1 (reescribe el
`settings_store.json` real de Handy; si la restauración falla, el usuario se queda sin pegado), así que
hay verificador independiente.

## Log

- **L1 (2026-10-29, petición original):**
  > «Quiero aplicar unas mejoras y es que por ejemplo a la hora de usar el asistente quiero poder añadir un
  > prompt. Este prompt va a ser que yo simplemente tenga copiado código y quiero que me explique las cosas
  > que me llaman la atención. Es decir, yo tengo copiado el código y yo le explico qué quiero que me
  > explique y qué no entiendo y él me lo explicará de forma sencilla. Por lo tanto, esta gente, quiero
  > poner una nueva característica dentro del menú de la aplicación. quiero que cuando el agente genere el
  > código luego automáticamente lo lea a la voz, solamente si tengo una opción activada en mis ajustes para
  > eso. […] Quiero que tenga esa funcionalidad y además me lo pueda dictar una vez lo ejecute. Es decir, que
  > solamente me lo dicte y que no lo pegue. Es decir, que se me guarde como está haciendo ahora en el
  > clipboard pero que me lo hable directamente.»
- **L2 (2026-10-29):** se acepta que, con un modo activo, todo dictado vaya a ese modo. Literal:
  > «quiero que en el apartado haya un desplegable donde pueda elegir el modo que quiero que funcione el
  > asistente de IA. Es decir, modo libre de momento, que sería el actual, y por ejemplo ahora el explicar
  > código. Y añadiré más a futuro. Pero sí quiero que hagas estos cambios.»
- **L3 (2026-10-29, implementación T1-T4, resolutor):** S1-S8 implementados, sin commit. Pruebas con salida
  observada: `lector/pruebas_modos.py` (catálogo, prompt, ida y vuelta de los ajustes de Handy, `cambiar_modo`
  sobre copias, fichero de petición, flujo con Ollama/portapapeles/lector falsos, lector) y `pruebas_filtro.py`,
  ambas con 0 fallos. El lanzador `asistente-modo.exe` (gui-script de `lector/pyproject.toml`, instalado con
  `uv pip install -e`) conserva intacto un argumento con saltos de línea, comillas, `%`, `&`, `^`, acentos y emoji
  (`pruebas_modos.py --exe`). Decisiones: el lanzador arranca un trabajador suelto y sale al instante (Handy espera
  al script); lo guardado de Handy (`handy_previo`) se escribe en `estado.json` antes de tocar Handy y solo al salir
  de Libre; tras la primera respuesta el portapapeles contiene la respuesta, así que una segunda duda sin copiar
  nada nuevo reutiliza el último código. Sin verificar sin el usuario: dictado real en Handy, audio, Linux.
