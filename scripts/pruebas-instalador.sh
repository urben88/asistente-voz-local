#!/usr/bin/env bash
# Pruebas de los flujos del instalador (spec 23) en Linux. Equivalente de pruebas-instalador.ps1.
# Uso: bash scripts/pruebas-instalador.sh
#
# Todo ocurre en un HOME FALSO (mktemp -d). No toca la instalacion real, ni Handy, ni Ollama,
# ni procesos reales (solo uno propio de prueba, y solo si hay pgrep/pkill).
# Salida: una linea PASA/FALLA por prueba y codigo 1 si falla alguna.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
RAIZ="$(mktemp -d)"
case "$RAIZ" in /tmp/*|/var/*|*/Temp/*|*/tmp.*|*/tmp*) ;; *) echo "mktemp devolvio una ruta rara: $RAIZ"; exit 1 ;; esac
PROC_PRUEBA=""
limpiar() {
    [ -n "$PROC_PRUEBA" ] && kill "$PROC_PRUEBA" 2>/dev/null
    # Solo se borra la carpeta temporal propia de esta prueba
    case "$(basename "$RAIZ")" in tmp.*|tmp*) rm -rf -- "$RAIZ" ;; esac
}
trap limpiar EXIT

export HOME="$RAIZ/home"
unset XDG_DATA_HOME XDG_CONFIG_HOME
mkdir -p "$HOME"

PASAN=0; FALLAN=0
comprobar() { # nombre condicion(0=ok)
    if [ "$2" -eq 0 ]; then PASAN=$((PASAN + 1)); printf 'PASA   %s\n' "$1"
    else FALLAN=$((FALLAN + 1)); printf 'FALLA  %s\n' "$1"; fi
}

# shellcheck source=comun.sh
. "$SCRIPT_DIR/comun.sh"
# BASE_DIR queda dentro de $HOME falso

crear_instalacion_falsa() {
    mkdir -p "$LECTOR_DIR/modelo" "$LECTOR_DIR/.venv/bin" "$PANEL_DIR" "$BASE_DIR/config" "$BASE_DIR/prompts" \
        "$HOME/.config/autostart" "$HOME/.local/share/com.pais.handy" "$HOME/.local/share/otra-app"
    echo "# codigo" > "$LECTOR_DIR/lector.py"
    echo '{"voz":"la-de-Ana"}' > "$LECTOR_DIR/lector.json"
    echo "#!/bin/sh" > "$LECTOR_DIR/.venv/bin/python"; chmod +x "$LECTOR_DIR/.venv/bin/python"
    echo "#!/bin/sh" > "$LECTOR_DIR/.venv/bin/asistente-modo"; chmod +x "$LECTOR_DIR/.venv/bin/asistente-modo"
    echo modelo > "$LECTOR_DIR/modelo/kokoro.onnx"
    echo "# panel" > "$PANEL_DIR/panel.py"
    echo '{"lector":true}' > "$BASE_DIR/estado.json"
    echo '{"atajo":"ctrl+alt+p"}' > "$BASE_DIR/config/panel.json"
    echo '{"modos":["mio"]}' > "$BASE_DIR/config/modos.json"
    echo "mi prompt editado" > "$BASE_DIR/prompts/explicar-codigo.md"
    echo x > "$LECTOR_DESKTOP"; echo x > "$PANEL_DESKTOP"; mkdir -p "$(dirname "$PANEL_MENU")"; echo x > "$PANEL_MENU"
    echo '{"microfono":"Yeti"}' > "$HOME/.local/share/com.pais.handy/settings_store.json"
    echo "no tocar" > "$HOME/.local/share/otra-app/dato.txt"
}
vaciar_raiz() { rm -rf -- "$HOME"; mkdir -p "$HOME"; }
foto() { find "$RAIZ" -type f -printf '%p|%s|%T@\n' 2>/dev/null | sort; }
# install.sh como proceso aparte, sin teclado (stdin = /dev/null)
instalador() { bash "$SCRIPT_DIR/install.sh" "$@" </dev/null 2>&1; }

# ---------- 1. --estado no cambia nada ----------
crear_instalacion_falsa
antes="$(foto)"
salida="$(instalador --estado)"; rc=$?
despues="$(foto)"
[ "$rc" -eq 0 ] && grep -q "Estado actual" <<< "$salida" && grep -q "Ajustes guardados" <<< "$salida"; comprobar "--estado: codigo 0 y muestra el estado" $?
[ "$antes" = "$despues" ]; comprobar "--estado: no cambia nada en disco" $?
grep -q "lector.json" <<< "$salida"; comprobar "--estado: detecta los ajustes de la instalacion previa" $?

# ---------- 2. Menu con instalacion previa (simulado, sin teclado = defecto) ----------
antes="$(foto)"
salida="$(instalador --simular --no-abrir)"
despues="$(foto)"
grep -q "Ya hay una instalacion" <<< "$salida" && grep -q "Reinstalar limpio" <<< "$salida" && grep -q "Desinstalar" <<< "$salida" && grep -q "Salir" <<< "$salida"; comprobar "Menu: con instalacion previa ofrece actualizar/reparar/reinstalar/desinstalar/salir" $?
grep -q "Elige \[1/2/3/4/5\] -> 1" <<< "$salida" && [ "$antes" = "$despues" ]; comprobar "Menu: sin teclado elige Actualizar (defecto) y la simulacion no cambia el disco" $?
vaciar_raiz
salida="$(instalador --simular --no-abrir)"
grep -q "Instalacion nueva" <<< "$salida" && grep -q "Instalar? \[S/n\] -> s" <<< "$salida"; comprobar "Menu: sin instalacion previa pregunta 'Instalar?' (defecto si)" $?

# ---------- 3. Desinstalar conserva ajustes y borra solo lo del proyecto ----------
crear_instalacion_falsa
salida="$(instalador --accion desinstalar --si --no-abrir)"; rc=$?
[ "$rc" -eq 0 ]; comprobar "Desinstalar: termina con codigo 0" $?
[ ! -e "$LECTOR_DIR/lector.py" ] && [ ! -e "$LECTOR_DIR/.venv" ] && [ ! -e "$LECTOR_DIR/modelo" ]; comprobar "Desinstalar: borra codigo, entorno y modelos del lector" $?
[ ! -e "$PANEL_DIR" ] && [ ! -e "$LECTOR_DESKTOP" ] && [ ! -e "$PANEL_DESKTOP" ]; comprobar "Desinstalar: borra el panel y los dos autoarranques" $?
[ ! -e "$PANEL_MENU" ]; comprobar "Desinstalar: borra el lanzador del menu de aplicaciones" $?
grep -q "la-de-Ana" "$LECTOR_DIR/lector.json" 2>/dev/null; comprobar "Desinstalar: conserva lector.json con su contenido" $?
[ -f "$BASE_DIR/estado.json" ] && [ -f "$BASE_DIR/config/panel.json" ] && [ -f "$BASE_DIR/config/modos.json" ] && grep -q "mi prompt editado" "$BASE_DIR/prompts/explicar-codigo.md"; comprobar "Desinstalar: conserva estado.json, panel.json, modos.json y prompts" $?
[ -f "$HOME/.local/share/otra-app/dato.txt" ] && [ -f "$HOME/.local/share/com.pais.handy/settings_store.json" ]; comprobar "Desinstalar: no toca lo ajeno (otra app, ajustes de Handy)" $?
salida="$(instalador --accion desinstalar --si --borrar-ajustes --no-abrir)"
[ ! -e "$BASE_DIR" ] && [ -f "$HOME/.local/share/otra-app/dato.txt" ] && [ -f "$HOME/.local/share/com.pais.handy/settings_store.json" ]; comprobar "Desinstalar --borrar-ajustes: borra la carpeta de datos y solo esa" $?

# --si sin --accion explicita: lo destructivo no se hace
vaciar_raiz; crear_instalacion_falsa
SI=1; ACCION=""
antes="$(foto)"
hacer_desinstalacion 0 0 0 0 >/dev/null 2>&1; rc=$?
[ "$rc" -ne 0 ] && [ "$antes" = "$(foto)" ]; comprobar "Desinstalar con --si pero sin --accion explicita: no borra nada" $?
SI=0

# ---------- 4. Borrado seguro ----------
mkdir -p "$HOME/.local/share/asistente-voz-local-otro"; echo x > "$HOME/.local/share/asistente-voz-local-otro/x.txt"
borrar_ruta_proyecto "$HOME/.local/share/otra-app" >/dev/null 2>&1; r1=$?
[ "$r1" -ne 0 ] && [ -d "$HOME/.local/share/otra-app" ]; comprobar "Borrado seguro: rechaza una ruta fuera del proyecto" $?
borrar_ruta_proyecto "$HOME/.local/share/asistente-voz-local-otro" >/dev/null 2>&1; r1=$?
[ "$r1" -ne 0 ] && [ -d "$HOME/.local/share/asistente-voz-local-otro" ]; comprobar "Borrado seguro: rechaza una carpeta hermana con el mismo prefijo" $?
borrar_ruta_proyecto "" >/dev/null 2>&1; [ $? -ne 0 ]; comprobar "Borrado seguro: rechaza ruta vacia" $?
es_ruta_proyecto "$BASE_DIR"; [ $? -ne 0 ]; comprobar "Borrado seguro: rechaza la carpeta de datos sin permitir_base" $?
es_ruta_proyecto "$LECTOR_DIR/../../otra-app"; [ $? -ne 0 ]; comprobar "Borrado seguro: rechaza '..' que se sale de la carpeta" $?
(BASE_DIR=""; es_ruta_proyecto "$LECTOR_DIR"); [ $? -ne 0 ]; comprobar "Borrado seguro: BASE_DIR vacia no permite borrar nada" $?
mkdir -p "$BASE_DIR"; ln -s "$HOME/.local/share/otra-app" "$BASE_DIR/enlace"
if [ -L "$BASE_DIR/enlace" ]; then
    borrar_ruta_proyecto "$BASE_DIR/enlace" >/dev/null 2>&1; [ $? -ne 0 ] && [ -f "$HOME/.local/share/otra-app/dato.txt" ]; comprobar "Borrado seguro: un enlace simbolico no se borra ni se sigue" $?
else
    printf 'OMITE  Enlace simbolico: este sistema no crea symlinks reales (la prueba corre en Linux)
'
fi
rm -rf -- "$BASE_DIR/enlace"

# ---------- 5. Reinstalar limpio: copia de seguridad y ajustes restaurados ----------
vaciar_raiz; crear_instalacion_falsa
preparar_reinstalacion >/dev/null 2>&1
copia="$COPIA_AJUSTES"
[ -n "$copia" ] && [ -f "$copia/lector/lector.json" ] && [ -f "$copia/prompts/explicar-codigo.md" ]; comprobar "Reinstalar: crea copia de seguridad backup-<fecha> con los ajustes" $?
[ ! -e "$LECTOR_DIR/lector.py" ] && [ ! -e "$LECTOR_DIR/.venv" ] && [ ! -e "$PANEL_DIR" ] && [ ! -e "$PANEL_DESKTOP" ]; comprobar "Reinstalar: borra codigo, entorno y panel antiguos" $?
grep -q "la-de-Ana" "$LECTOR_DIR/lector.json" && grep -q "ctrl+alt+p" "$BASE_DIR/config/panel.json" && grep -q lector "$BASE_DIR/estado.json" && grep -q "mi prompt editado" "$BASE_DIR/prompts/explicar-codigo.md"; comprobar "Reinstalar: restaura los ajustes del usuario" $?
[ -f "$HOME/.local/share/otra-app/dato.txt" ] && [ -f "$HOME/.local/share/com.pais.handy/settings_store.json" ]; comprobar "Reinstalar: no toca lo ajeno" $?

# copiar_con_bak
echo nuevo > "$RAIZ/orig.md"; echo viejo > "$RAIZ/dest.md"
copiar_con_bak "$RAIZ/orig.md" "$RAIZ/dest.md"
[ -f "$RAIZ/dest.md.bak" ] && grep -q viejo "$RAIZ/dest.md.bak" && grep -q nuevo "$RAIZ/dest.md"; comprobar "Actualizar: si el instalado difiere, deja .bak y pone el nuevo" $?
rm -f "$RAIZ/dest.md.bak"
copiar_con_bak "$RAIZ/orig.md" "$RAIZ/dest.md"
[ ! -e "$RAIZ/dest.md.bak" ]; comprobar "Actualizar: si es igual no crea .bak" $?

# ---------- 6. --si: ninguna pregunta espera teclado ----------
es_interactivo() { return 0; }
SI=1
t0=$SECONDS
preguntar "Prueba" sn s </dev/null >/dev/null; r1="$PREGUNTA_RESP"
preguntar "Elige" 123 1 </dev/null >/dev/null; r2="$PREGUNTA_RESP"
preguntar "Borrar?" sn s 20 1 </dev/null >/dev/null; r3="$PREGUNTA_RESP"
[ "$r1" = "s" ] && [ "$r2" = "1" ] && [ "$r3" = "n" ] && [ $((SECONDS - t0)) -lt 2 ]; comprobar "--si: usa el defecto sin leer el teclado ni esperar" $?
SI=0

# ---------- 7. Destructiva: sin timeout y defecto no; normal: timeout y defecto ----------
t0=$SECONDS
preguntar "Borrar todo?" sn n 1 1 < <(sleep 3; echo s) >/dev/null; r1="$PREGUNTA_RESP"
dt=$((SECONDS - t0))
[ "$r1" = "s" ] && [ "$dt" -ge 2 ]; comprobar "Destructiva: espera sin limite (aunque se pida 1 s) y devuelve lo escrito" $?
t0=$SECONDS
preguntar "Seguir?" sn n 1 < <(sleep 3; echo s) >/dev/null; r1="$PREGUNTA_RESP"
dt=$((SECONDS - t0))
[ "$r1" = "n" ] && [ "$dt" -lt 3 ]; comprobar "Normal: al agotar el tiempo devuelve el defecto" $?
preguntar "Borrar?" sn s 20 1 < <(echo) >/dev/null; [ "$PREGUNTA_RESP" = "n" ]; comprobar "Destructiva: Intro = no" $?
es_interactivo() { return 1; }
preguntar "Borrar?" sn s 20 1 </dev/null >/dev/null; [ "$PREGUNTA_RESP" = "n" ]; comprobar "Destructiva: sin teclado = no" $?
confirmar_destructivo "Borrar?" 1 </dev/null >/dev/null; [ $? -ne 0 ]; comprobar "confirmar_destructivo: sin teclado y sin --si no confirma" $?

# ---------- 8. Programas abiertos: se cierran solo con permiso ----------
if command -v pgrep >/dev/null 2>&1 && command -v pkill >/dev/null 2>&1; then
    vaciar_raiz; crear_instalacion_falsa
    bash -c 'sleep 120' "$PANEL_DIR/panel.py" &
    PROC_PRUEBA=$!
    sleep 1
    SI=1; CERRAR=0
    cerrar_programas_abiertos panel >/dev/null 2>&1
    kill -0 "$PROC_PRUEBA" 2>/dev/null; vive=$?
    [ "$CIERRE_OK" -eq 0 ] && [ "$vive" -eq 0 ]; comprobar "Cerrar: con --si y sin --cerrar no cierra el panel de prueba" $?
    CERRAR=1
    cerrar_programas_abiertos panel >/dev/null 2>&1
    sleep 1
    kill -0 "$PROC_PRUEBA" 2>/dev/null; vive=$?
    [ "$CIERRE_OK" -eq 1 ] && [ "$vive" -ne 0 ] && [[ "$CERRADOS" == *panel* ]]; comprobar "Cerrar: con --si --cerrar lo cierra y lo anota para reabrirlo" $?
    SI=0; CERRAR=0
else
    printf 'OMITE  Cerrar programas: este sistema no tiene pgrep/pkill (la prueba corre en Linux)\n'
fi

# ---------- 9. Enlaces simbolicos: nunca se borra a traves de ellos ----------
vaciar_raiz
victima="$RAIZ/victima"; mkdir -p "$victima" "$BASE_DIR"
echo importante > "$victima/documento.txt"; echo '{"voz":"x"}' > "$victima/lector.json"
ln -s "$victima" "$LECTOR_DIR" 2>/dev/null
if [ -L "$LECTOR_DIR" ]; then
    es_ruta_proyecto "$LECTOR_DIR"; r1=$?
    es_ruta_proyecto "$LECTOR_DIR/documento.txt"; r2=$?
    [ "$r1" -ne 0 ] && [ "$r2" -ne 0 ]; comprobar "Enlace: es_ruta_proyecto rechaza el symlink y lo que cuelga de el" $?
    vaciar_carpeta_proyecto "$LECTOR_DIR" >/dev/null 2>&1; r1=$?
    [ "$r1" -ne 0 ] && [ -f "$victima/documento.txt" ]; comprobar "Enlace: vaciar_carpeta_proyecto no entra en un symlink (el destino queda intacto)" $?
    borrar_ruta_proyecto "$LECTOR_DIR/documento.txt" >/dev/null 2>&1; r1=$?
    [ "$r1" -ne 0 ] && [ -f "$victima/documento.txt" ]; comprobar "Enlace: borrar_ruta_proyecto no borra a traves de un symlink ancestro" $?
    SI=1; ACCION=desinstalar
    hacer_desinstalacion 0 0 0 0 >/dev/null 2>&1; r1=$?
    SI=0; ACCION=""
    [ "$r1" -ne 0 ] && [ -f "$victima/documento.txt" ] && [ -f "$victima/lector.json" ]; comprobar "Enlace: desinstalar con lector como symlink falla y deja el destino intacto" $?
    preparar_reinstalacion >/dev/null 2>&1; r1=$?
    [ "$r1" -ne 0 ] && [ -f "$victima/documento.txt" ]; comprobar "Enlace: reinstalar con lector como symlink se detiene y deja el destino intacto" $?
    rm -f "$LECTOR_DIR"
else
    printf 'OMITE  Enlaces: este sistema no crea symlinks reales (la prueba corre en Linux)\n'
fi
rm -rf -- "$victima"

# ---------- 10. Reparar mira tambien los modelos de Ollama y Whisper ----------
vaciar_raiz
MODELOS_FALSOS=()
ollama() { :; }
probar_ollama() { return 0; }
obtener_modelos_ollama() { [ "${#MODELOS_FALSOS[@]}" -gt 0 ] && printf '%s\n' "${MODELOS_FALSOS[@]}"; return 0; }
verificar_dictado() { [ -f "$DICT_FILE" ]; }
obtener_estado >/dev/null 2>&1
rotos="$(obtener_rotos 0 1)"
[ "$E_ASISTENTE_OK" = "0" ] && grep -q "modelo del asistente en Ollama" <<< "$rotos"; comprobar "Reparar: sin modelo del asistente en Ollama lo marca como roto" $?
grep -q "modelo de dictado" <<< "$rotos"; comprobar "Reparar: sin modelo de dictado lo marca como roto" $?
MODELOS_FALSOS=("$MODELO_RECOMENDADO:latest")
mkdir -p "$(handy_models_dir)"; : > "$(handy_models_dir)/ggml-large-v3-turbo-q8_0.bin"
obtener_estado >/dev/null 2>&1
rotos="$(obtener_rotos 0 1)"
[ "$E_ASISTENTE_OK" = "1" ] && [ "$E_DICTADO_OK" = "1" ] && ! grep -q "modelo" <<< "$rotos"; comprobar "Reparar: con modelo del asistente y de dictado correctos no marca ninguno" $?
MODELOS_FALSOS=("$MODELO_ESTANDAR")
obtener_estado >/dev/null 2>&1
grep -q "$MODELO_LIGERO" <<< "$(obtener_rotos 0 1)"; comprobar "Reparar: calidad sin el modelo de respaldo ligero marca el que falta" $?
rm -f "$(handy_models_dir)/ggml-large-v3-turbo-q8_0.bin"
obtener_estado >/dev/null 2>&1
[ "$E_DICTADO_OK" = "0" ]; comprobar "Reparar: un modelo de dictado ausente o invalido cuenta como roto" $?
rotos="$(obtener_rotos 0 0)"
! grep -q "asistente en Ollama" <<< "$rotos" && ! grep -q "^Ollama" <<< "$rotos"; comprobar "Reparar: sin IA (solo dictado) no exige Ollama ni su modelo" $?
probar_ollama() { return 1; }
obtener_estado >/dev/null 2>&1
! grep -q "asistente en Ollama" <<< "$(obtener_rotos 0 1)"; comprobar "Reparar: con el servidor de Ollama apagado no inventa un modelo roto" $?
unset -f ollama probar_ollama obtener_modelos_ollama verificar_dictado

# ---------- 11. Reabrir lo cerrado (unidad, con lanzadores simulados) ----------
LOG="$RAIZ/lanzados.log"; : > "$LOG"
vaciar_raiz; crear_instalacion_falsa
setsid() { echo "$1" >> "$LOG"; }
nohup() { echo "$3" >> "$LOG"; }
handy_ejecutable() { echo "$RAIZ/handy-falso"; }
handy_en_ejecucion() { return 1; }
lector_en_marcha() { return 1; }
panel_en_marcha() { return 1; }
CERRADOS="handy lector panel"; LECTOR_REINICIADO=0; PANEL_REINICIADO=0
reabrir_cerrados >/dev/null 2>&1; wait
[ "$(wc -l < "$LOG")" -eq 3 ] && grep -q "handy-falso" "$LOG" && grep -q "lector.py" "$LOG" && grep -q "panel.py" "$LOG"; comprobar "Reabrir: vuelve a abrir Handy, el lector y el panel que cerro el instalador" $?
: > "$LOG"; LECTOR_REINICIADO=1; PANEL_REINICIADO=1
reabrir_cerrados >/dev/null 2>&1; wait
[ "$(wc -l < "$LOG")" -eq 1 ] && grep -q "handy-falso" "$LOG"; comprobar "Reabrir: no relanza el lector ni el panel que una fase del instalador ya reinicio" $?
: > "$LOG"; CERRADOS="handy"; SIMULAR=1
reabrir_cerrados >/dev/null 2>&1; wait
SIMULAR=0
[ ! -s "$LOG" ]; comprobar "Reabrir: en simulacion no abre nada" $?
unset -f setsid nohup handy_ejecutable handy_en_ejecucion lector_en_marcha panel_en_marcha
CERRADOS=""

# ---------- 12. Copia de seguridad que falla: reinstalar se detiene sin borrar nada ----------
vaciar_raiz; crear_instalacion_falsa
cp() { return 1; }
preparar_reinstalacion >/dev/null 2>&1; r1=$?
unset -f cp
[ "$r1" -ne 0 ] && [ -f "$LECTOR_DIR/lector.py" ] && [ -d "$LECTOR_DIR/.venv" ] && [ -f "$PANEL_DIR/panel.py" ] && [ -f "$LECTOR_DIR/lector.json" ] && [ -f "$BASE_DIR/estado.json" ]; comprobar "Copia fallida: reinstalar se detiene y no borra nada (codigo, entorno, panel y ajustes siguen)" $?
salida="$(cp() { return 1; }; preparar_reinstalacion 2>&1)"
grep -q "no se ha borrado nada" <<< "$salida"; comprobar "Copia fallida: avisa de que no se ha borrado nada" $?

printf '\nResultado: %s PASAN, %s FALLAN\n' "$PASAN" "$FALLAN"
[ "$FALLAN" -eq 0 ]
