# Spec 23 — Instalador con flujos (detectar, actualizar, reparar, reinstalar, desinstalar)

Estado: aprobada (petición del usuario 2026-10-29), en implementación. Rama: `feat/panel-y-lectura-natural`, sin commit.
Prueba: `-Simular` / `--simular` (ya existe) + script de pruebas con raíz falsa (`LOCALAPPDATA`/`HOME` temporales).

## Specs

- **S1 — Estado previo.** Al arrancar detecta qué hay instalado (Handy y versión, Ollama, modelos, venv del lector,
  lanzador `asistente-modo`, panel, voz, autoarranques, ajustes) y lo muestra. `-Estado` / `--estado` solo informa, sin tocar nada.
- **S2 — Menú si ya está instalado.** «1 Actualizar (por defecto) · 2 Reparar · 3 Reinstalar limpio · 4 Desinstalar · 5 Salir».
  Instalación nueva: resumen con tamaño y «¿Instalar? [S/n]». `-Accion instalar|actualizar|reparar|reinstalar|desinstalar`.
- **S3 — Actualizar** copia código, `modos.json` y prompts nuevos (copia `.bak` si el instalado difiere), actualiza Handy si es antiguo,
  baja solo lo que falte. Conserva micrófono, atajos, prompts de Handy, `lector.json`, `estado.json`, `panel.json`.
- **S4 — Reparar** comprueba cada pieza (sha256, venv, voz, modelos, accesos directos, lanzador) y rehace solo lo roto.
- **S5 — Reinstalar limpio**: copia de seguridad de los ajustes en `backup-<fecha>/`, borra lector y panel, instala de cero y restaura ajustes.
  Modelos de Ollama y de Handy se mantienen.
- **S6 — Desinstalar** (decisión del usuario: «Solo lo del proyecto»): borra lector, panel, venv, lanzador y autoarranques; conserva
  ajustes, Handy, Ollama y sus modelos, preguntando aparte por cada uno de esos (por defecto «no»). Solo borra rutas del proyecto
  comprobadas (nunca sobre una variable vacía).
- **S7 — Programas abiertos.** Handy, panel, lector: «X está abierto. ¿Lo cierro? [S/n]»; cierre amable, espera, forzado si hace falta;
  reabre al final lo que cerró. Ollama solo se para si lo arrancó el instalador. En `-Si` cierra solo con `-Cerrar`.
- **S8 — Preguntas.** Una sola función de pregunta con texto, opciones, defecto y timeout de 20 s; las destructivas sin timeout y con
  defecto «no». `-Si` / `--si` o consola no interactiva usan el defecto; lo destructivo exige `-Accion` explícita.
- **S9 — Casos.** Falta una pieza → «Falta X. ¿Instalarlo?». Sin red → reintentar / seguir con lo local / salir. Sin GPU suficiente y
  calidad elegida → avisar y proponer el ligero. Poco espacio → pregunta con timeout. Fallo a mitad → «Falló X. ¿Reintento solo X?».
- **S10 — Paridad** Windows (`install.ps1`, `Instalar.cmd` pasa los parámetros nuevos; `-Estado` sin UAC) y Linux (`install.sh`, `comun.sh`).
- **S11 — Docs**: `docs/detalle.md` (sección de instalación y parámetros) y una línea en el README.

## Tareas

| ID | Specs | Ruta | Estado |
|---|---|---|---|
| T1 | S1, S8, S10 | delegada (resolutor) | hecha (sin commit): `scripts/flujos.ps1`, `comun.sh`, `-Estado`/`--estado`, `Preguntar`/`preguntar`, `-Si`/`--si` |
| T2 | S2, S3, S4, S7, S9 | delegada (resolutor) | hecha (sin commit): menú, actualizar/reparar, cierre de programas, red, GPU, reintento |
| T3 | S5, S6 | delegada (resolutor) | hecha (sin commit): reinstalar limpio y desinstalar con copia de seguridad y borrado seguro |
| T4 | S11 | delegada (resolutor) | hecha (sin commit): `docs/detalle.md` y README |

Riesgo: ítem 1 (borra carpetas del usuario) e ítem 5 (instalador) → verificador independiente.

## Log

- **L1 (2026-10-29):** «Quiere que mejores mucho más el instalador, que tenga comprobaciones de lo que está instalado, si algo está
  abierto, si lo puede cerrar él, dar más preguntas al usuario, controlar si ya está instalado, volver a reinstalar. Piensa primero en
  los flujos típicos que tendría que tener en el instalador y luego añádelos.»
- **L2 (2026-10-29):** Desinstalar por defecto: «Solo lo del proyecto (Recommended)». Cierre de procesos y alcance: lo recomendado
  (preguntar con defecto sí; entrega completa).
- **L3 (2026-10-29, evidencias del resolutor):** S1-S11 implementados en `scripts/flujos.ps1` (nuevo), `scripts/install.ps1`,
  `scripts/comun.sh`, `scripts/install.sh`, `Instalar.cmd` (`-Estado` sin UAC), `Instalar.sh` (ayuda), `docs/detalle.md`, `README.md`.
  Pruebas: `scripts/pruebas-instalador.ps1` 36 PASAN / 0 FALLAN; `scripts/pruebas-instalador.sh` 32 PASAN / 0 FALLAN (2 OMITEN en
  Git Bash de Windows: enlace simbolico y cierre de programas, porque no hay symlinks reales ni pgrep/pkill; corren en Linux).
  Diferencias de `-Simular` / `--simular` antes y despues (instalacion nueva, raiz falsa): solo (a) el bloque nuevo «Estado actual» +
  «Instalar? [S/n] -> s (simulacion)», (b) la linea de Handy abierto «preguntaria: ... Lo cierro?» (ps1, Handy real abierto en la prueba),
  (c) dos lineas de copia con el texto ampliado («solo si no existe» para panel.json y «si difieren, deja una copia .bak» para
  modos/prompts). Cambios de comportamiento deliberados: `panel.json` ya no se pisa al actualizar (S3); `modos.json` y prompts dejan
  `.bak` si difieren; el espacio escaso ahora tiene 20 s y defecto «no»; con `-Modelos calidad` por parametro y GPU insuficiente se
  mantiene el modelo ligero de siempre (la pregunta de cambio solo tiene defecto «si» si la opcion se eligio a mano).
  Pendiente de verificador independiente (riesgo items 1 y 5) y de probar en un Linux real (pgrep/pkill, symlinks, apt).
- **L4 (2026-10-29, correccion tras el verificador independiente):**
  1. Enlaces (S6): `Es-RutaProyecto` (flujos.ps1) recorre desde la carpeta de datos hasta la ruta y rechaza cualquier tramo que sea
     ReparsePoint; `Vaciar-CarpetaProyecto`, `Borrar-RutaProyecto` y la restauracion pasan por ahi. `comun.sh` hace lo mismo con
     `[ -L ]` sobre la ruta sin resolver. `Hacer-Desinstalacion` ahora devuelve falso si algo no se pudo borrar.
  2. Reparar (S4): `Obtener-Estado` / `obtener_estado` miran el modelo del asistente en Ollama (recomendado, o calidad con su respaldo
     ligero, o solo ligero; con el servidor apagado no se afirma nada) y el modelo de dictado Whisper (cualquiera de las dos variantes
     con su tamano; en Linux con sha256 via `verificar_dictado`). `Obtener-Rotos` / `obtener_rotos` los listan; en Linux sin IA (solo
     dictado) no se exige Ollama ni su modelo.
  3. Reabrir (S7): bloque `try/finally` en install.ps1 y `trap ... EXIT` en install.sh reabren lo cerrado (Handy, lector, panel) en
     cualquier salida, incluida la de «no se ha cerrado un programa»; lector y panel se omiten si una fase ya los reinicio. El reintento
     de Linux ya no usa `exec`.
  4. Copia de seguridad: `-ErrorAction Stop` + comprobacion de cada copia (ps1) y `cp && cmp` por fichero (sh); si falla, reinstalar
     avisa «no se ha borrado nada» y se detiene.
  Pruebas: `pruebas-instalador.ps1` 54 PASAN / 0 FALLAN; `pruebas-instalador.sh` 44 PASAN / 0 FALLAN (3 OMITEN en Git Bash de Windows:
  symlinks reales y pgrep/pkill). Pendiente: correr la bateria `.sh` en un Linux real, donde se ejercen los symlinks.

