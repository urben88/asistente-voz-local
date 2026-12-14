# Spec 24 — Traductor con explicación (pestaña rápida + modelo NLLB local)

Estado: aprobada (peticiones del usuario 2026-11-05), implementada (sin commit). Rama: `feat/panel-y-lectura-natural`.
Pruebas: `lector/pruebas_traductor.py` (`python lector/pruebas_traductor.py`, mismo estilo que `pruebas_modos.py`).

## Specs

- **S1 — Cuarta parte en el panel.** En la vista única del panel (spec 19) hay una fila
  **Traducción** con punto de estado, interruptor, desplegable de modelo y botón **Abrir traductor**.
  Apagada libera la memoria del modelo. Literal:
  > «quiero abrir una herramienta donde pueda en el panel cargar este modelo de traducción»
- **S2 — Pestaña pequeña y rápida.** Traducir abre una ventana **aparte, chica**, creada una sola vez
  y reutilizada (mostrar/ocultar), con el cursor ya puesto en el cuadro de texto: abrir y traducir no
  puede esperar a cargar modelos. `Intro` traduce, `Esc` cierra, `Ctrl+Intro` lee en voz alta.
  Nada de pasos extra ni de scroll para ver lo importante. Literal:
  > «cuando quiero traducir, quiero que me abro una pequeña pestaña solo para esto de la traducción y
  > la explicación, que sea muy rápido de usar y de ver. Quiero máxima velocidad ante eso, para poder
  > entender las cosas más rápido, que no me haga una pereza tener que verlo y estudiarlo.»
- **S3 — Traducción EN↔ES con un modelo local.** Sólo inglés↔español de momento. Botón `⇄` invierte
  la dirección. Texto largo se traduce por frases. Modelo: **NLLB-200 en CTranslate2 int8**, en **CPU
  por defecto** (0 VRAM, no compite con Whisper ni con el asistente) y GPU opcional. Literal:
  > «un modelo recomendable es NLLB-200-distilled-600M … que pueda correr local en mi tarjeta gráfica»
- **S4 — Análisis de la frase, instantáneo.** Debajo de la traducción, la frase original aparece
  tokenizada y **clickeable**. Al tocar una palabra: traducción de esa palabra **como glosa (sin
  contexto)**, lema, categoría (verbo, sustantivo, adjetivo, adverbio…), morfología (tiempo, modo,
  persona, número, grado), función en la oración (sujeto, verbo, objeto directo…) y, si es adverbio,
  su tipo. Debe salir en milisegundos: es gramática determinística (spaCy), no un LLM. Literal:
  > «Cuando yo pueda seleccionar cada palabra, que me la traduzca específicamente, me diga es un verbo,
  > un sustantivo … Los tiempos verbales que usa, si esto es un adverbio, qué tipo de adverbio»
- **S5 — Explicación semántica, asíncrona y cacheada.** Un bloque de texto explica el sentido de la
  frase: qué quiere decir, registro, por qué ese tiempo verbal, matices. Usa **el modelo de Ollama que
  el panel ya tiene elegido** (no se instala otro). Nunca bloquea la traducción ni el análisis: aparece
  cuando está. Si Ollama no responde, se avisa en el bloque y todo lo demás sigue funcionando.
  Repetir la misma frase no vuelve a preguntar. Literal:
  > «que me explique la frase semánticamente»
- **S6 — Atajo global.** `Ctrl+Alt+T` toma el texto seleccionado en cualquier aplicación y lo traduce,
  con la ventana ya abierta y la traducción hecha. Sin selección, traduce el portapapeles.
- **S7 — Leer en voz alta.** Botón **Leer** en la pestaña: entrega la traducción al lector existente
  por su canal normal (nada de un segundo camino de TTS), así usa la voz y la pronunciación de siempre.
- **S8 — Dos modelos y nada falla en silencio.** Desplegable con **NLLB 200 · 600M (ligero, por
  defecto)** y **NLLB 200 · 1.3B (calidad)**. El instalador baja el 600M; el 1.3B se baja desde el
  panel al elegirlo, con progreso. Sin modelo instalado, la pestaña lo dice y ofrece descargarlo.
  Errores con motivo corto y entendible, nunca una ventana muda.
- **S9 — Reusar, no reinventar.** Todo lo que ya existe se reusa: tema y estilo del panel, hilos y
  avisos (`toast`), descarga por subprocess con el Python del venv (patrón de `voces.py`),
  `preguntar_ollama` de `modo_asistente.py`, `texto_seleccionado` de `seleccion.py`, el canal
  `lector-peticion.json` del lector y `estado.py` para la configuración.
- **S10 — Paridad e instalación.** `requirements.txt` con `ctranslate2`, `sentencepiece`, `spacy` y los
  modelos `en_core_web_sm`/`es_core_news_sm`; `install.ps1` e `install.sh` los instalan y bajan el
  NLLB 600M, con `-Simular` correcto.
- **S11 — Docs y ayuda.** `docs/detalle.md`, `panel/ayuda.py`, README y la nota de licencia
  (**NLLB es CC-BY-NC-4.0: uso personal sí, comercial no**).
- **S12 — Grupos de palabras.** En la frase analizada se puede **arrastrar el mouse sobre varias
  palabras** (o parte de ellas) y ver qué significan **en conjunto**, no una por una: la traducción
  del trozo como una sola unidad (sin trocear por frases), su patrón gramatical, y una explicación
  de por qué esa combinación significa eso (modismo, phrasal verb, colocación) y cuál es el error
  típico de traducirla literal. La explicación del grupo se **suma** a la de la frase, no la pisa.
  Literal:
  > «en la frase quiero poder seleccionar parte de la frase o un conjunto de frases. Es decir, una
  > combinación de palabras y ver qué significado trae esas combinaciones. […] Que voy a
  > seleccionarlo y decir, vale, estas palabras en conjunto significan esto, porque en inglés
  > funciona así.»

## Diseño

**Tres piezas, cada una con la herramienta que corresponde.** Un modelo de traducción devuelve texto,
no etiquetas gramaticales: pedirle POS a NLLB es pedirle que invente.

| Pieza | Herramienta | Coste | Por qué |
|---|---|---|---|
| Traducir | NLLB-200 int8 (CTranslate2) | 630 MB disco, ~600 MB RAM, CPU | Especializado, determinístico, sin PyTorch |
| Gramática | spaCy `en_core_web_sm` + `es_core_news_sm` | ~25 MB cada uno, CPU, ms | Morfología real (Tense/Mood/Person/Number), dependencias, lema |
| Explicación | gemma vía Ollama (el que ya está) | ~0 extra | Único que puede explicar sentido y matices |

**Modelos verificados en Hugging Face** (lista de ficheros comprobada por API):

- `luigi000/nllb-200-distilled-600M-ct2-int8` — `model.bin` 622,6 MB · `config.json` ·
  `shared_vocabulary.json` · `sentencepiece.bpe.model` 4,9 MB. Receta del autor: prefijo `src_Lang`
  en los tokens de entrada y `target_prefix=[["tgt_Lang"]]` en el decodificador.
- `JustFrederik/nllb-200-distilled-1.3B-ct2-int8` — `model.bin` 1381,8 MB · `config.json` ·
  `shared_vocabulary.txt` · `sentencepiece.bpe.model`. Misma forma de carga: **un solo camino de
  código**, con `sentencepiece` y prefijo de idioma, para los dos modelos.
- Descartados por tamaño: Hunyuan-MT-7B (~4,5 GB q4), Tower+ 9B, ALMA-7B, NLLB-3.3B int8 (3,4 GB).

**Velocidad (S2).** El motor vive en el proceso del panel y se carga una vez, en segundo plano: abrir
la pestaña es mostrar una ventana Tk que ya existe; traducir es una llamada de ~200-400 ms en CPU.
La explicación del LLM (2-5 s) va en su propio hilo y se cachea por `(texto, dirección)`: lo urgente
—traducción y gramática— aparece primero, sin esperar a nadie.

**Interfaces entre módulos** (las tres primeras son independientes entre sí):

- `lector/traductor.py` — `MODELOS`, `modelo_por_defecto()`, `carpeta(base, id)`, `instalado(base, id)`,
  `descargar(id, base, progreso=None)` → `(ok, mensaje)`, y `Traductor` con `cargar()`, `cargado`,
  `traducir(texto, origen, destino)` y `traducir_palabra(palabra, origen, destino)`.
  Se puede ejecutar como script para descargar (`python traductor.py --descargar <id> <carpeta>`).
  Acepta `motor=` para las pruebas (nunca descarga ni traduce de verdad en los tests).
- `lector/analisis.py` — `disponible()`, `Analizador().analizar(texto, idioma)` → objeto con
  `tokens` (`texto`, `lema`, `categoria`, `tag`, `morfologia` dict, `rol`, `cabeza`), `frases` y
  `resumen`; y `ficha(token)` → texto de una línea en español.
- `lector/explicar.py` — `explicar(texto, traduccion, idioma, resumen, preguntar=None, modelo=None)`
  → texto en español; usa `prompts/traducir-explicar.md` como instrucción.
- `panel/tema.py` — la paleta del panel, compartida por `panel.py` y `ventana_traductor.py`
  (extracción sin cambio de comportamiento).
- `panel/ventana_traductor.py` — `VentanaTraductor` con `mostrar(texto="", traducir=False)` y
  `ocultar()`; el motor entra por constructor o se crea perezoso, así las pruebas usan un doble.
  Se llama así (y no `traductor.py`) para no chocar con `lector/traductor.py`, que el proceso
  del panel importa por nombre plano.

## Tareas

| ID | Specs | Ruta | Estado |
|---|---|---|---|
| T1 | S3, S8 | inline (parent) | hecho: `lector/traductor.py` (carga, troceo, descarga, caché) |
| T2 | S4 | inline (parent) | hecho: `lector/analisis.py` (spaCy, morfología española) |
| T3 | S5 | inline (parent) | hecho: `lector/explicar.py` + `prompts/traducir-explicar.md` |
| T4 | S2, S4, S5, S7 | inline (parent) | hecho: `panel/tema.py` + `panel/ventana_traductor.py` |
| T5 | S1, S6 | worker | hecho: `panel/panel.py`, `control.py`, `estado.py`, `ayuda.py` |
| T6 | S10, S11 | worker | hecho: `requirements.txt`, instaladores, docs, pruebas |
| T7 | S1, S4, S5, S7, S8 | worker | hecho: correcciones de la verificación independiente (L5) |
| T8 | S12 | inline (parent) | hecho: grupos de palabras (arrastrar sobre la frase) |

Los writers exigen el documento `odd/tasks/…`, que este repo no usa (acá el documento es
`docs/specs/NN-*.md`): T1-T4 se hicieron inline y T5-T6 se delegan por el límite de contexto.

Riesgo: ítem 5 (dependencias nuevas en el entorno real del lector e instaladores) e ítem 6 (una
traducción mala no la detecta ningún test automático; se comprueba a mano con frases conocidas).

## Log

- **L1 (2026-11-05, petición original):**
  > «Quiero añadir una nueva herramienta para el uso de traducciones. Es decir, quiero también tener en
  > el panel de control un nuevo modelo, el LM, pero que sea solamente especializado para traducciones y
  > que pueda correr local en mi tarjeta gráfica. Por lo que he visto, un modelo recomendable es
  > NLLB-200-distilled-600M No sé si es posible o si puede ver en Hugenface a un modelo de este estilo,
  > especializado en traducción, que pueda estar cuantizado, que sea más inteligente, pero cuantizado y
  > que pueda correr en mi ordenador con mis 8 GB de overrun, que al final son unas 6 o 7, unas 6 diría
  > yo. Entonces, quería abrir una herramienta donde pueda en el panel cargar este modelo de traducción
  > y luego diseñar una herramienta en la que yo estoy leyendo texto. Entonces lo que quiero es una
  > especie de ventanita traductora en la cual me traduzca el texto y me dé información de explicación
  > de la frase. Pero que sea un menú muy sencillo. Yo pongo la frase, puedo traducir entre inglés y
  > español, solamente de momento. y también haya un apartado dentro de esa ventana, más abajo, que me
  > muestre la frase y me explique conceptos de la frase, explicaciones. Cuando yo pueda seleccionar
  > cada palabra, que me la traduzca específicamente, me diga es un verbo, un sustantivo, y además, que
  > me explique la frase semánticamente. Los tiempos verbales que usa, si esto es un adverbio, qué tipo
  > de adverbio, que haga estas cosas. Quiero una herramienta que me ayude a traducir y que esté dentro
  > de esta herramienta»
- **L2 (2026-11-05):**
  > «Quiero que reutilices todo lo posible, busque en internet herramientas que puedas reutilizar para
  > sacar un mejor resultado. Además que cuando quiero traducir, quiero que me abro una pequeña pestaña
  > solo para esto de la traducción y la explicación, que sea muy rápido de usar y de ver. Quiero máxima
  > velocidad ante eso, para poder entender las cosas más rápido, que no me haga una pereza tener que
  > verlo y estudiarlo.»
- **L3 (2026-11-05, decisiones):** medidas de la máquina: RTX 3070 8 GB, 7658 MiB ocupados con gemma
  cargado → 6 GB útiles reales. Se acuerda con el usuario: (1) análisis = spaCy + Ollama; (2) traducción
  en CPU int8 con GPU opcional; (3) atajo global `Ctrl+Alt+T`; (4) 600M por defecto + 1.3B «Calidad».
- **L4 (2026-11-05, investigación):** verificado por API de Hugging Face que los dos repos CT2 tienen
  `sentencepiece.bpe.model` (misma receta de carga). Descartados por tamaño: Hunyuan-MT-7B, Tower+ 9B,
  ALMA-7B, NLLB-3.3B (3,4 GB). Licencia NLLB: CC-BY-NC-4.0 (no comercial).
- **L5 (2026-11-05, correcciones del verificador independiente — T7):** se corrigieron los once
  defectos de la verificación, sin refactorizar nada que ya funcionara.
  1. **La glosa no lleva contexto (S4).** `traducir_palabra` aceptaba `contexto` y lo ignoraba: era una
     promesa falsa. Decisión: la palabra se devuelve como **glosa de diccionario**, sin la frase; el
     sentido que tiene *en esa frase* lo dan la traducción de la oración (justo arriba) y la
     explicación. El parámetro se quitó (`traducir_palabra(palabra, origen, destino)`) y así figura
     en S4 y en las interfaces.
  2. **La explicación recibe el resumen de verdad (S5).** Arrancaba leyendo la etiqueta del análisis,
     que todavía decía «Análisis: tocá una palabra». Ahora la explicación se dispara cuando termina el
     análisis y recibe su `resumen`; si el análisis falla, se explica igual con `resumen=""`.
     Traducción y análisis siguen sin esperarse entre sí ni esperar a la explicación.
  3. **Roles gramaticales (S4).** ROOT ya no es «verbo principal» a secas: sólo si es VERB/AUX; si no
     es «núcleo de la oración» («Es muy **rápido**»). `cop` es «cópula» sólo si el lema es copulativo;
     «**fui** al mercado» (lema `ir`) es «verbo principal».
  4. **Tipo y grado del adverbio (S4).** Respaldo morfológico del léxico: adverbio en `-ly` (inglés) o
     `-mente` (español) no listado es de **modo** («beautifully», «alegremente»); y la ficha del
     adverbio dice el `grado` cuando no es positivo («better» → comparativo).
  5. **La descarga informa progreso (S8).** `subprocess.run(capture_output=True)` se comía el
     porcentaje del hijo: ahora es `Popen` con `stdout=PIPE` leído línea a línea, cada línea con
     contenido va al aviso de progreso, y el hijo se mata si pasa el `timeout`. Siempre devuelve
     `(ok, mensaje)`. El panel y la pestaña muestran el porcentaje.
  6. **El interruptor no miente (S1).** Encender carga primero: `traductor: true` se guarda sólo si la
     carga salió bien; si falla queda en `false`, con el motivo y el punto en gris. Apagar sigue
     guardando `false` al instante. Al arrancar con el interruptor encendido, el panel precarga el
     motor en un hilo (sin bloquear la UI y sin marcar ocupado).
  7. **Concurrencia.** `Traductor.cargar()` y `Analizador.cargar()` van completos bajo un `RLock`: dos
     `Intro` seguidos ya no cargan 600 MB dos veces.
  8. **Modelo incompleto (S8).** «El modelo está incompleto: falta sentencepiece.bpe.model» también
     ofrece el botón de descarga.
  9. **«Leer» con el lector apagado (S7).** Si `escribir_peticion` devuelve falso, el estado dice que
     el lector está apagado y que la traducción queda a la vista, en vez de «Leyendo la traducción».
  10. **Resultado de palabra pisado.** El resultado de `traducir_palabra` se descarta si cambió la
      frase **o** la palabra elegida, no sólo la generación de la traducción.
  11. **Pruebas.** Se fijó el contrato nuevo de la glosa, y se agregaron `prueba_progreso`,
      `prueba_gramatica_roles`, `prueba_ventana_resumen` y una prueba del interruptor sobre un panel
      con base temporal. `requirements.txt` aclara que los modelos de spaCy los baja el instalador.
- **L6 (2026-11-05, grupos de palabras):**
  > «Quiero hacer una pequeña mejora y es que en la frase quiero poder seleccionar parte de la frase
  > o un conjunto de frases. Es decir, una combinación de palabras y ver qué significado trae esas
  > combinaciones. Quiero que también tenga en cuenta eso. Que voy a seleccionarlo y decir, vale,
  > estas palabras en conjunto significan esto, porque en inglés funciona así.»
  Implementado (S12, T8): se arrastra sobre la frase analizada; `indices_seleccionados` traduce la
  selección (en caracteres) a índices de token; `traducir_trozo` traduce el grupo **como una unidad**
  (una sola llamada, sin trocear por frases, mismo texto si origen y destino coinciden);
  `explicar(..., trozo=..., traduccion_trozo=...)` agrega el bloque `TROZO ELEGIDO` al prompt y la
  cache distingue grupo de frase; la explicación del grupo se **suma** al cuadro, no lo pisa.
  Verificado con el modelo real: `cats and dogs` → `gatos y perros` y explicación de que es un
  modismo que no se traduce literal; `turn off` → `apagar`, «verbo + preposición».
  Gotcha anotado: al probar contra la copia **instalada** el motor viejo no tenía `traducir_trozo`;
  hay que volver a correr el instalador para desplegar esta mejora.
