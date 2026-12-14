#!/usr/bin/env bash
# Funciones y constantes comunes - Asistente de voz local (Linux)
# Se carga con "source" desde install.sh, patch-config.sh y apply-config.sh.
#
# Equivalente Linux de la parte compartida de settings-merge.ps1 y de las
# utilidades de install.ps1. Estilo del repo: espanol sin tildes, salida con color.

# --- Colores (se desactivan si la salida no es un terminal) ---
if [ -t 1 ]; then
    C_RESET=$'\033[0m'; C_VERDE=$'\033[32m'; C_AMAR=$'\033[33m'
    C_ROJO=$'\033[31m'; C_CYAN=$'\033[36m'; C_GRIS=$'\033[90m'
else
    C_RESET=""; C_VERDE=""; C_AMAR=""; C_ROJO=""; C_CYAN=""; C_GRIS=""
fi

# --- Constantes del proyecto ---
MODELO_ESTANDAR="gemma4:e4b"
MODELO_LIGERO="qwen3:4b-instruct"
# Opcion recomendada (ligera): Gemma 4 E2B QAT con contexto 4096 (se crea con el Modelfile del repo)
MODELO_RECOMENDADO="asistente-gemma4-e2b"
MODELO_RECOMENDADO_BASE="MobiusDevelopment/gemma-4-E2B-it-qat-q4_0-gguf:latest"
VRAM_MINIMA=8000

FALLOS=0
AVISOS=0
SIMULAR=0

# --- Salida ---
paso()   { printf '\n%s%s%s\n' "$C_AMAR" "$1" "$C_RESET"; }
ok()     { printf '  %sOK%s     %s\n' "$C_VERDE" "$C_RESET" "$1"; }
aviso()  { printf '  %sAVISO%s  %s\n' "$C_AMAR" "$C_RESET" "$1"; AVISOS=$((AVISOS + 1)); }
fallo()  { printf '  %sFALLO%s  %s\n' "$C_ROJO" "$C_RESET" "$1"; FALLOS=$((FALLOS + 1)); }
simula() { [ "$SIMULAR" -eq 1 ] && printf '  %sSIMULA%s %s\n' "$C_CYAN" "$C_RESET" "$1"; return 0; }
dato()   { printf '  %-18s: %s\n' "$1" "$2"; }

# --- Rutas ---
# OJO: Handy (Tauri) guarda la config en app_data_dir, que en Linux es
# $XDG_DATA_HOME/com.pais.handy (~/.local/share/com.pais.handy), NO en ~/.config.
handy_cfg_dir()  { printf '%s\n' "${XDG_DATA_HOME:-$HOME/.local/share}/com.pais.handy"; }
handy_cfg_file() { printf '%s\n' "$(handy_cfg_dir)/settings_store.json"; }
handy_models_dir() { printf '%s\n' "$(handy_cfg_dir)/models"; }

# --- Comprobaciones ---
probar_puerto() { # host [puerto]
    local host="$1" puerto="${2:-443}"
    timeout 5 bash -c "exec 3<>/dev/tcp/$host/$puerto" 2>/dev/null
}

probar_ollama() {
    curl -s --max-time 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:11434/api/tags" 2>/dev/null | grep -q '^200$'
}

obtener_modelos_ollama() {
    curl -s --max-time 5 "http://127.0.0.1:11434/api/tags" 2>/dev/null \
        | python3 -c 'import json,sys
try:
    data=json.load(sys.stdin)
except Exception:
    sys.exit(0)
for m in data.get("models",[]):
    print(m.get("name",""))'
}

tiene_modelo() { # lista_texto modelo
    local lista="$1" modelo="$2"
    printf '%s\n' "$lista" | grep -qxF "$modelo" && return 0
    printf '%s\n' "$lista" | grep -qxF "$modelo:latest" && return 0
    return 1
}

obtener_vram_nvidia() {
    command -v nvidia-smi >/dev/null 2>&1 || return 1
    local salida
    salida=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null) || return 1
    [ -n "$salida" ] || return 1
    printf '%s\n' "$salida" | tr -dc '0-9\n' | sort -n | tail -1
}

handy_en_ejecucion() {
    pgrep -x handy >/dev/null 2>&1 || pgrep -f '/[Hh]andy' >/dev/null 2>&1
}

handy_ejecutable() {
    local c
    for c in \
        "$(command -v handy 2>/dev/null)" \
        "/usr/bin/handy" \
        "/usr/local/bin/handy" \
        "$HOME/.local/bin/handy" \
        "/opt/Handy/handy" \
        "/opt/handy/handy"; do
        [ -n "$c" ] && [ -x "$c" ] && { printf '%s\n' "$c"; return 0; }
    done
    return 1
}

handy_version() {
    # El binario de Handy no imprime version de forma fiable; se mira dpkg si aplica
    if dpkg -s handy >/dev/null 2>&1; then
        dpkg -s handy 2>/dev/null | awk -F': ' '/^Version:/{print $2; exit}'
    fi
}

# --- Lanzador de los modos del asistente (spec 22) ---
# Handy ejecuta .venv/bin/asistente-modo con la duda dictada. Lo genera lector/pyproject.toml
# ([project.gui-scripts]): en Linux es un script ejecutable con shebang al python del venv.
# Instalacion editable: se actualiza al copiar los .py. Necesita $UV, $LECTOR_DIR y $LECTOR_PY.
instalar_lanzador_modo() {
    local lanzador="$LECTOR_DIR/.venv/bin/asistente-modo"
    printf '  Instalando el lanzador de los modos del asistente...\n'
    if "$UV" pip install -p "$LECTOR_PY" -e "$LECTOR_DIR" && [ -x "$lanzador" ]; then
        ok "Lanzador de los modos del asistente listo ($lanzador)"
        return 0
    fi
    aviso "No se ha podido instalar el lanzador de los modos del asistente: el modo Libre funciona igual, pero 'Explicar codigo' no estara disponible hasta repetir el instalador"
    return 1
}

# Copia el catalogo de modos y sus prompts a la carpeta de datos (se reemplazan; si el instalado difiere queda un .bak).
copiar_modos() { # carpeta_base
    local f
    mkdir -p "$1/config" "$1/prompts" \
        && copiar_con_bak "$REPO_ROOT/config/modos.json" "$1/config/modos.json" || return 1
    for f in "$REPO_ROOT"/prompts/*.md; do
        copiar_con_bak "$f" "$1/prompts/$(basename "$f")" || return 1
    done
}

# --- Modelo de dictado (Whisper large-v3-turbo) ---
# Handy guarda los modelos de dictado en <config>/models/. Dos variantes:
#   recomendado -> ggml-large-v3-turbo-q8_0.bin (~0,9 GB, de Hugging Face)
#   calidad     -> ggml-large-v3-turbo.bin      (~1,5 GB, de blob.handy.computer)
# elegir_dictado deja DICT_ID, DICT_FILE, DICT_URL, DICT_SHA, DICT_BYTES, DICT_ORIGEN y DICT_TAM.
elegir_dictado() { # recomendado|calidad
    if [ "$1" = "recomendado" ]; then
        DICT_ID="ggml-large-v3-turbo-q8_0"
        DICT_URL="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q8_0.bin"
        DICT_SHA="317eb69c11673c9de1e1f0d459b253999804ec71ac4c23c17ecf5fbe24e259a1"
        DICT_BYTES=874188075
        DICT_ORIGEN="huggingface.co"
        DICT_TAM="~0,9 GB"
    else
        DICT_ID="ggml-large-v3-turbo"
        DICT_URL="https://blob.handy.computer/ggml-large-v3-turbo.bin"
        DICT_SHA="1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69"
        DICT_BYTES=1624555275
        DICT_ORIGEN="blob.handy.computer"
        DICT_TAM="~1,5 GB"
    fi
    DICT_FILE="$(handy_models_dir)/$DICT_ID.bin"
}

verificar_dictado() { # -> 0 si tamano y sha256 coinciden
    [ -f "$DICT_FILE" ] || return 1
    [ "$(stat -c %s "$DICT_FILE" 2>/dev/null)" = "$DICT_BYTES" ] || return 1
    [ "$(sha256sum "$DICT_FILE" | awk '{print $1}')" = "$DICT_SHA" ] || return 1
}

# Descarga el modelo de dictado elegido (llamar antes a elegir_dictado). 0 si queda verificado.
descargar_dictado() {
    if verificar_dictado; then
        ok "El modelo de dictado ya esta presente y verificado (sha256 y tamano)"
        return 0
    fi
    if [ -f "$DICT_FILE" ]; then
        aviso "El modelo presente no coincide (sha256 o tamano)"
        if [ "$SIMULAR" -eq 1 ]; then simula "lo borraria y lo descargaria de nuevo"; else rm -f "$DICT_FILE"; fi
    else
        aviso "El modelo de dictado todavia no esta descargado"
    fi
    if [ "$SIMULAR" -eq 1 ]; then
        simula "descargaria $(basename "$DICT_FILE") ($DICT_TAM) de $DICT_ORIGEN; verifica sha256 y tamano"
        return 1
    fi
    mkdir -p "$(handy_models_dir)"
    printf 'Descargando desde %s\n' "$DICT_URL"
    if curl -L --fail --retry 3 -o "$DICT_FILE" "$DICT_URL" && verificar_dictado; then
        printf 'Modelo de dictado descargado y verificado.\n'
        return 0
    fi
    rm -f "$DICT_FILE"
    printf '\n%s AVISO: NO se ha podido descargar el modelo de dictado.%s\n' "$C_ROJO" "$C_RESET"
    printf '%s Sin el, Handy arrancara con OTRO modelo. Repite el instalador cuando tengas conexion.%s\n\n' "$C_ROJO" "$C_RESET"
    fallo "Modelo de dictado no descargado"
    return 1
}

# =====================================================================
#  Flujos del instalador (spec 23): estado previo, preguntas, cierre de programas,
#  copia de seguridad, reinstalar limpio y desinstalar. Equivalente de scripts/flujos.ps1.
#  Variables que lee: SI, SIMULAR, CERRAR, ACCION (se ponen desde install.sh).
# =====================================================================

SI=0
CERRAR=0
ACCION=""

# --- Rutas del proyecto (se leen del entorno al cargar este fichero) ---
BASE_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/asistente-voz-local"
LECTOR_DIR="$BASE_DIR/lector"
PANEL_DIR="$BASE_DIR/panel"
PANEL_CONFIG_DIR="$BASE_DIR/config"
VOZ_PIPER_DEFECTO="es_ES-davefx-medium"
VOCES_PIPER_DIR="$LECTOR_DIR/voces/piper"
LECTOR_PY="$LECTOR_DIR/.venv/bin/python"
LECTOR_DESKTOP="$HOME/.config/autostart/lector-voz.desktop"
PANEL_DESKTOP="$HOME/.config/autostart/panel-voz.desktop"
PANEL_MENU="$HOME/.local/share/applications/panel-voz.desktop"
ESTADO_JSON="$BASE_DIR/estado.json"
LECTOR_URL_BASE="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1"
# nombre:bytes:sha256
LECTOR_ARCHIVOS=(
    "kokoro-v1.0.fp16.onnx:163527961:f3a290d384fbb27966d462905c71a46cef9e5fd00516b40df32a0b4afe77ac96"
    "voices-v1.0.bin:28214398:bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"
)

verificar_archivo() { # ruta bytes sha256 -> 0 si tamano y sha256 coinciden
    [ -f "$1" ] || return 1
    [ "$(stat -c %s "$1" 2>/dev/null)" = "$2" ] || return 1
    [ "$(sha256sum "$1" | awk '{print $1}')" = "$3" ] || return 1
}

lector_en_marcha() { pgrep -f "$LECTOR_DIR/lector.py" >/dev/null 2>&1; }
panel_en_marcha() { pgrep -f "$PANEL_DIR/panel.py" >/dev/null 2>&1; }
voz_piper_instalada() { # nombre -> 0 si existen .onnx y .onnx.json
    [ -f "$VOCES_PIPER_DIR/$1.onnx" ] && [ -f "$VOCES_PIPER_DIR/$1.onnx.json" ]
}

# --- Preguntas (una sola funcion para todo el instalador) ---
es_interactivo() { [ -t 0 ]; }

# preguntar "texto" [opciones=sn] [defecto=s] [timeout=20] [destructiva=0]
# Deja la opcion elegida (minuscula) en PREGUNTA_RESP. Las destructivas no tienen limite y su defecto es "n".
# Con SI=1, SIMULAR=1 o sin teclado usa el defecto sin esperar.
preguntar() {
    local texto="$1" ops="${2:-sn}" def="${3:-s}" lim="${4:-20}" destr="${5:-0}"
    local listado="" i c resp="" motivo="sin teclado"
    if [ "$destr" = "1" ]; then lim=0; def="n"; ops="sn"; fi
    def="${def,,}"
    for ((i = 0; i < ${#ops}; i++)); do
        c="${ops:i:1}"
        if [ "${c,,}" = "$def" ]; then listado+="${c^^}/"; else listado+="${c,,}/"; fi
    done
    listado="[${listado%/}]"
    if [ "$SI" -eq 1 ] || [ "$SIMULAR" -eq 1 ] || ! es_interactivo; then
        [ "$SIMULAR" -eq 1 ] && motivo="simulacion"
        [ "$SI" -eq 1 ] && motivo="--si"
        printf '%s  %s %s -> %s (%s)%s\n' "$C_CYAN" "$texto" "$listado" "$def" "$motivo" "$C_RESET"
        PREGUNTA_RESP="$def"
        return 0
    fi
    local limtxt=""
    [ "$lim" -gt 0 ] && limtxt=" ($lim s sin responder = $def)"
    printf '%s  %s %s%s: %s' "$C_CYAN" "$texto" "$listado" "$limtxt" "$C_RESET"
    if [ "$lim" -gt 0 ]; then read -r -t "$lim" resp || resp=""; else read -r resp || resp=""; fi
    resp="$(printf '%s' "$resp" | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]')"
    case "$ops" in *"$resp"*) [ -n "$resp" ] || resp="$def" ;; *) resp="$def" ;; esac
    [ "${#resp}" -eq 1 ] || resp="$def"
    printf '\n'
    PREGUNTA_RESP="$resp"
}

# Confirmacion de una accion que borra cosas. Sin --si pregunta (sin limite, defecto "n").
# Con --si solo sigue si es explicita (2o argumento = 1, p. ej. --accion desinstalar).
confirmar_destructivo() { # texto [explicito=0] -> 0 si se confirma
    local texto="$1" explicito="${2:-0}"
    if [ "$SI" -eq 1 ]; then
        if [ "$explicito" = "1" ]; then
            printf '%s  %s -> s (--si con opcion explicita)%s\n' "$C_CYAN" "$texto" "$C_RESET"; return 0
        fi
        printf '%s  %s -> n (--si sin opcion explicita: no se hace)%s\n' "$C_CYAN" "$texto" "$C_RESET"; return 1
    fi
    preguntar "$texto" sn n 0 1
    [ "$PREGUNTA_RESP" = "s" ]
}

# --- Estado previo (S1) ---
obtener_estado() {
    E_HANDY_EXE=""; E_HANDY_VER=""
    E_HANDY_EXE="$(handy_ejecutable 2>/dev/null || true)"
    [ -n "$E_HANDY_EXE" ] && E_HANDY_VER="$(handy_version 2>/dev/null | head -1)"
    E_OLLAMA="$(command -v ollama 2>/dev/null || true)"
    E_OLLAMA_SRV=0; E_MODELOS=""
    if [ -n "$E_OLLAMA" ] && probar_ollama; then
        E_OLLAMA_SRV=1
        E_MODELOS="$(obtener_modelos_ollama 2>/dev/null)"
    fi
    # Modelo del asistente: recomendado, o calidad (estandar + ligero), o solo ligero. "" = no se sabe (servidor apagado)
    E_ASISTENTE_OK=""; E_ASISTENTE_FALTA=""
    if [ "$E_OLLAMA_SRV" -eq 1 ]; then
        local rec=0 est=0 lig=0
        tiene_modelo "$E_MODELOS" "$MODELO_RECOMENDADO" && rec=1
        tiene_modelo "$E_MODELOS" "$MODELO_ESTANDAR" && est=1
        tiene_modelo "$E_MODELOS" "$MODELO_LIGERO" && lig=1
        if [ "$rec" -eq 1 ] || { [ "$est" -eq 1 ] && [ "$lig" -eq 1 ]; } || { [ "$lig" -eq 1 ] && [ "$est" -eq 0 ]; }; then
            E_ASISTENTE_OK=1
        else
            E_ASISTENTE_OK=0
            if [ "$est" -eq 1 ] && [ "$lig" -eq 0 ]; then E_ASISTENTE_FALTA="$MODELO_LIGERO"; else E_ASISTENTE_FALTA="$MODELO_RECOMENDADO"; fi
        fi
    fi
    # Modelo de dictado (Whisper): vale cualquiera de las dos variantes verificadas (reutiliza elegir_dictado/verificar_dictado)
    E_DICTADO_OK=0
    local variante
    for variante in recomendado calidad; do
        if ( elegir_dictado "$variante"; verificar_dictado ) 2>/dev/null; then E_DICTADO_OK=1; fi
    done
    E_CODIGO_LECTOR=0; [ -f "$LECTOR_DIR/lector.py" ] && E_CODIGO_LECTOR=1
    E_CODIGO_PANEL=0; [ -f "$PANEL_DIR/panel.py" ] && E_CODIGO_PANEL=1
    E_VENV=0; [ -x "$LECTOR_PY" ] && E_VENV=1
    E_LANZADOR=0; [ -x "$LECTOR_DIR/.venv/bin/asistente-modo" ] && E_LANZADOR=1
    E_MODELO_LECTOR=1
    local entrada lnom lbytes lsha
    for entrada in "${LECTOR_ARCHIVOS[@]}"; do
        IFS=: read -r lnom lbytes lsha <<< "$entrada"
        verificar_archivo "$LECTOR_DIR/modelo/$lnom" "$lbytes" "$lsha" || E_MODELO_LECTOR=0
    done
    E_VOZ=0; voz_piper_instalada "$VOZ_PIPER_DEFECTO" && E_VOZ=1
    E_AUTO_PANEL=0; [ -f "$PANEL_DESKTOP" ] && E_AUTO_PANEL=1
    E_AJUSTES=""
    local rel
    for rel in lector/lector.json estado.json config/panel.json config/modos.json; do
        [ -f "$BASE_DIR/$rel" ] && E_AJUSTES+="${rel##*/}, "
    done
    ls "$BASE_DIR"/prompts/*.md >/dev/null 2>&1 && E_AJUSTES+="prompts, "
    E_AJUSTES="${E_AJUSTES%, }"
    E_RUN_HANDY=0; handy_en_ejecucion && E_RUN_HANDY=1
    E_RUN_LECTOR=0; lector_en_marcha && E_RUN_LECTOR=1
    E_RUN_PANEL=0; panel_en_marcha && E_RUN_PANEL=1
    E_INSTALADO=0
    if [ "$E_CODIGO_LECTOR" -eq 1 ] || [ "$E_CODIGO_PANEL" -eq 1 ] || [ "$E_VENV" -eq 1 ] || [ "$E_LANZADOR" -eq 1 ]; then E_INSTALADO=1; fi
}

_linea_estado() { # nombre 0|1 [detalle]
    if [ "$2" = "1" ]; then printf '  %s%-18s%s: si %s\n' "$C_VERDE" "$1" "$C_RESET" "${3:-}"
    else printf '  %s%-18s%s: no\n' "$C_AMAR" "$1" "$C_RESET"; fi
}

mostrar_estado() {
    local h=0 o=0
    [ -n "$E_HANDY_EXE" ] && h=1
    [ -n "$E_OLLAMA" ] && o=1
    _linea_estado "Handy" "$h" "$E_HANDY_VER $E_HANDY_EXE"
    _linea_estado "Ollama" "$o" "$E_OLLAMA"
    if [ "$o" -eq 1 ]; then
        if [ "$E_OLLAMA_SRV" -eq 1 ]; then
            dato "  Servidor" "en marcha, $(printf '%s\n' "$E_MODELOS" | grep -c .) modelo(s)"
        else
            dato "  Servidor" "apagado (no se pueden listar los modelos)"
        fi
    fi
    if [ "$o" -eq 1 ] && [ "$E_OLLAMA_SRV" -eq 1 ]; then _linea_estado "Modelo asistente" "$E_ASISTENTE_OK" "(Ollama)"; fi
    _linea_estado "Modelo dictado" "$E_DICTADO_OK" "(Whisper, sha256 correcto)"
    _linea_estado "Lector (codigo)" "$E_CODIGO_LECTOR"
    _linea_estado "Entorno Python" "$E_VENV"
    _linea_estado "Lanzador modos" "$E_LANZADOR"
    _linea_estado "Modelo del lector" "$E_MODELO_LECTOR" "(sha256 correcto)"
    _linea_estado "Panel (codigo)" "$E_CODIGO_PANEL"
    _linea_estado "Voz Piper" "$E_VOZ"
    _linea_estado "Autoarranque panel" "$E_AUTO_PANEL"
    dato "Ajustes guardados" "${E_AJUSTES:-ninguno}"
    local ab=""
    [ "$E_RUN_HANDY" -eq 1 ] && ab+="Handy, "
    [ "$E_RUN_LECTOR" -eq 1 ] && ab+="lector, "
    [ "$E_RUN_PANEL" -eq 1 ] && ab+="panel, "
    if [ -n "$ab" ]; then dato "Abiertos ahora" "${ab%, }"; else dato "Abiertos ahora" "nada"; fi
}

# Piezas que faltan o estan rotas, una por linea. $1 = 0 si no hay lector/panel (--sin-lector); $2 = 0 si no hay IA (solo dictado)
obtener_rotos() {
    local con_lector="${1:-1}" con_ia="${2:-1}"
    [ -z "$E_HANDY_EXE" ] && echo "Handy"
    if [ "$con_ia" -eq 1 ]; then
        [ -z "$E_OLLAMA" ] && echo "Ollama"
        [ "${E_ASISTENTE_OK:-}" = "0" ] && echo "modelo del asistente en Ollama ($E_ASISTENTE_FALTA)"
    fi
    [ "${E_DICTADO_OK:-1}" = "0" ] && echo "modelo de dictado (Whisper)"
    if [ "$con_lector" -eq 1 ]; then
        [ "$E_CODIGO_LECTOR" -eq 0 ] && echo "codigo del lector"
        [ "$E_VENV" -eq 0 ] && echo "entorno Python del lector"
        [ "$E_LANZADOR" -eq 0 ] && echo "lanzador de los modos del asistente"
        [ "$E_MODELO_LECTOR" -eq 0 ] && echo "modelo del lector (falta o sha256 incorrecto)"
        [ "$E_CODIGO_PANEL" -eq 0 ] && echo "codigo del panel"
        [ "$E_VOZ" -eq 0 ] && echo "voz Piper del panel"
        [ "$E_AUTO_PANEL" -eq 0 ] && echo "autoarranque del panel"
    fi
    return 0
}

# --- Programas abiertos (S7) ---
# cerrar_pid_patron "patron de pgrep -f" | "-x nombre": cierre amable (TERM), espera 5 s y fuerza (KILL)
cerrar_procesos() { # pgrep_args...
    pkill -TERM "$@" 2>/dev/null
    local i
    for i in 1 2 3 4 5 6 7 8 9 10; do
        pgrep "$@" >/dev/null 2>&1 || return 0
        sleep 0.5
    done
    pkill -KILL "$@" 2>/dev/null
    return 0
}

# cerrar_programas_abiertos [handy lector panel]: pregunta por cada uno abierto.
# Deja CIERRE_OK (1/0) y CERRADOS (lista separada por espacios).
cerrar_programas_abiertos() {
    CIERRE_OK=1; CERRADOS=""
    local cuales=("$@") c nombre abierto
    [ "${#cuales[@]}" -eq 0 ] && cuales=(handy lector panel)
    for c in "${cuales[@]}"; do
        abierto=0
        case "$c" in
            handy) nombre="Handy"; handy_en_ejecucion && abierto=1 ;;
            lector) nombre="El lector de voz"; lector_en_marcha && abierto=1 ;;
            panel) nombre="El panel de voz"; panel_en_marcha && abierto=1 ;;
        esac
        [ "$abierto" -eq 1 ] || continue
        if [ "$SIMULAR" -eq 1 ]; then
            simula "preguntaria: $nombre esta abierto. Lo cierro? (defecto: si)"
            continue
        fi
        local cierra=0
        if [ "$SI" -eq 1 ]; then
            if [ "$CERRAR" -eq 1 ]; then cierra=1; else aviso "$nombre esta abierto y no se cierra sin --cerrar"; fi
        else
            preguntar "$nombre esta abierto. Lo cierro?" sn s
            [ "$PREGUNTA_RESP" = "s" ] && cierra=1
        fi
        if [ "$cierra" -eq 1 ]; then
            case "$c" in
                handy) cerrar_procesos -x handy; handy_en_ejecucion && cerrar_procesos -f '/[Hh]andy' ;;
                lector) cerrar_procesos -f "$LECTOR_DIR/lector.py" ;;
                panel) cerrar_procesos -f "$PANEL_DIR/panel.py" ;;
            esac
            ok "$nombre cerrado"
            CERRADOS+="$c "
        else
            CIERRE_OK=0
        fi
    done
    return 0
}

# --- Reabrir lo que cerro el instalador (Handy, lector, panel) ---
# Usa CERRADOS (lista) y los indicadores LECTOR_REINICIADO / PANEL_REINICIADO (una fase del instalador ya lo reinicio).
reabrir_cerrados() {
    [ "$SIMULAR" -eq 0 ] || return 0
    [ -n "${CERRADOS:-}" ] || return 0
    local c exe
    for c in $CERRADOS; do
        case "$c" in
            handy)
                if ! handy_en_ejecucion && exe="$(handy_ejecutable 2>/dev/null)"; then
                    setsid "$exe" >/dev/null 2>&1 &
                    printf '%sHandy reabierto (lo cerro el instalador).%s\n' "$C_VERDE" "$C_RESET"
                fi ;;
            lector)
                if [ "${LECTOR_REINICIADO:-0}" -eq 0 ] && [ -x "$LECTOR_PY" ] && [ -f "$LECTOR_DIR/lector.py" ] && ! lector_en_marcha; then
                    nohup setsid "$LECTOR_PY" "$LECTOR_DIR/lector.py" >/dev/null 2>&1 &
                    printf '%sLector reabierto (lo cerro el instalador).%s\n' "$C_VERDE" "$C_RESET"
                fi ;;
            panel)
                if [ "${PANEL_REINICIADO:-0}" -eq 0 ] && [ -x "$LECTOR_PY" ] && [ -f "$PANEL_DIR/panel.py" ] && ! panel_en_marcha; then
                    nohup setsid "$LECTOR_PY" "$PANEL_DIR/panel.py" >/dev/null 2>&1 &
                    printf '%sPanel reabierto (lo cerro el instalador).%s\n' "$C_VERDE" "$C_RESET"
                fi ;;
        esac
    done
    return 0
}

# --- Borrado seguro (S5, S6) ---
# Solo es borrable lo que esta DENTRO de BASE_DIR (o BASE_DIR con permitir_base=1) y BASE_DIR cuelga de la carpeta de datos
es_ruta_proyecto() { # ruta [permitir_base=0]
    local ruta="$1" permitir="${2:-0}" full base datos
    [ -n "$ruta" ] && [ -n "$BASE_DIR" ] && [ -n "$HOME" ] || return 1
    full="$(realpath -m -- "$ruta" 2>/dev/null)" || return 1
    base="$(realpath -m -- "$BASE_DIR" 2>/dev/null)" || return 1
    datos="$(realpath -m -- "${XDG_DATA_HOME:-$HOME/.local/share}" 2>/dev/null)" || return 1
    [ "$(basename "$base")" = "asistente-voz-local" ] || return 1
    [ "$(dirname "$base")" = "$datos" ] || return 1
    [ "$datos" != "/" ] && [ "$datos" != "$HOME" ] || return 1
    # Ningun tramo de la ruta (sin resolver) dentro de la carpeta de datos puede ser un enlace simbolico
    local p="$ruta"
    while :; do
        case "$p" in "$BASE_DIR"|"$BASE_DIR"/*) ;; *) break ;; esac
        [ -L "$p" ] && return 1
        p="$(dirname "$p")"
    done
    if [ "$full" = "$base" ]; then [ "$permitir" = "1" ]; return; fi
    case "$full" in "$base"/*) return 0 ;; *) return 1 ;; esac
}

borrar_ruta_proyecto() { # ruta [permitir_base=0] -> 0 si ya no existe
    local ruta="$1" permitir="${2:-0}"
    if ! es_ruta_proyecto "$ruta" "$permitir"; then fallo "Ruta fuera del proyecto o con un enlace simbolico, no se borra: $ruta"; return 1; fi
    [ -e "$ruta" ] || [ -L "$ruta" ] || return 0
    if [ -L "$ruta" ]; then fallo "Es un enlace simbolico, no se borra: $ruta"; return 1; fi
    rm -rf -- "$ruta" 2>/dev/null
    if [ -e "$ruta" ]; then fallo "No se ha podido borrar $ruta"; return 1; fi
    return 0
}

vaciar_carpeta_proyecto() { # dir [nombre_a_conservar]
    local dir="$1" conservar="${2:-}" h todo=0
    if ! es_ruta_proyecto "$dir"; then fallo "Ruta fuera del proyecto o con un enlace simbolico, no se vacia: $dir"; return 1; fi
    [ -d "$dir" ] || return 0
    for h in "$dir"/* "$dir"/.[!.]*; do
        [ -e "$h" ] || [ -L "$h" ] || continue
        [ -n "$conservar" ] && [ "$(basename "$h")" = "$conservar" ] && continue
        borrar_ruta_proyecto "$h" || todo=1
    done
    return $todo
}

borrar_autoarranques() { # solo los .desktop del proyecto (dos autoarranques y el lanzador)
    rm -f -- "$LECTOR_DESKTOP" "$PANEL_DESKTOP" "$PANEL_MENU"
}

# --- Copia de seguridad de los ajustes (S5) ---
lista_ajustes() { # una ruta relativa a BASE_DIR por linea
    local rel f
    for rel in lector/lector.json estado.json config/panel.json config/modos.json; do
        [ -f "$BASE_DIR/$rel" ] && echo "$rel"
    done
    for f in "$BASE_DIR"/prompts/*.md; do
        [ -f "$f" ] && echo "prompts/$(basename "$f")"
    done
    return 0
}

# Copia los ajustes a BASE_DIR/backup-<fecha>/ y deja la ruta en COPIA_AJUSTES ("" si no habia nada)
respaldar_ajustes() {
    COPIA_AJUSTES=""
    local lista dest rel n=1
    lista="$(lista_ajustes)"
    [ -n "$lista" ] || return 0
    dest="$BASE_DIR/backup-$(date +%Y%m%d-%H%M%S)"
    while [ -e "$dest" ]; do dest="$BASE_DIR/backup-$(date +%Y%m%d-%H%M%S)-$n"; n=$((n + 1)); done
    es_ruta_proyecto "$dest" || return 1
    while IFS= read -r rel; do
        if ! { mkdir -p "$dest/$(dirname "$rel")" && cp -f "$BASE_DIR/$rel" "$dest/$rel" && cmp -s "$BASE_DIR/$rel" "$dest/$rel"; }; then
            fallo "La copia de seguridad de los ajustes ha fallado en $rel"
            return 1
        fi
    done <<< "$lista"
    COPIA_AJUSTES="$dest"
}

# Devuelve los ajustes de una copia a su sitio; deja el numero de ficheros en N_RESTAURADOS
restaurar_ajustes() { # origen
    N_RESTAURADOS=0
    local origen="$1" f rel
    [ -n "$origen" ] && [ -d "$origen" ] || return 0
    while IFS= read -r f; do
        rel="${f#"$origen"/}"
        es_ruta_proyecto "$BASE_DIR/$rel" || continue
        mkdir -p "$BASE_DIR/$(dirname "$rel")" && cp -f "$f" "$BASE_DIR/$rel" && N_RESTAURADOS=$((N_RESTAURADOS + 1))
    done < <(find "$origen" -type f)
    return 0
}

# Copia origen -> destino; si el destino existe y es distinto deja destino.bak
copiar_con_bak() { # origen destino
    if [ -f "$2" ]; then
        cmp -s "$1" "$2" && return 0
        cp -f "$2" "$2.bak" || return 1
    fi
    cp -f "$1" "$2"
}

# --- Reinstalar limpio (S5) ---
# Copia de seguridad, borra lector y panel (con sus autoarranques) y restaura los ajustes. Devuelve 1 si falla.
preparar_reinstalacion() {
    if [ "$SIMULAR" -eq 1 ]; then
        simula "copiaria los ajustes a $BASE_DIR/backup-<fecha>"
        simula "borraria $LECTOR_DIR y $PANEL_DIR y los autoarranques; luego restauraria los ajustes"
        return 0
    fi
    if ! respaldar_ajustes; then
        fallo "Reinstalar se detiene: no se ha borrado nada porque la copia de seguridad no se pudo hacer"
        return 1
    fi
    if [ -n "$COPIA_AJUSTES" ]; then ok "Ajustes guardados en $COPIA_AJUSTES"; else ok "No habia ajustes que guardar"; fi
    borrar_autoarranques
    borrar_ruta_proyecto "$LECTOR_DIR" || return 1
    borrar_ruta_proyecto "$PANEL_DIR" || return 1
    ok "Lector y panel borrados; se instalan de cero"
    if [ -n "$COPIA_AJUSTES" ]; then
        restaurar_ajustes "$COPIA_AJUSTES"
        ok "Ajustes restaurados ($N_RESTAURADOS fichero(s))"
    fi
    return 0
}

# --- Desinstalar (S6): solo lo del proyecto ---
# hacer_desinstalacion borrar_ajustes borrar_modelos quitar_handy quitar_ollama modelo...   (0/1 cada uno)
hacer_desinstalacion() {
    local b_ajustes="$1" b_modelos="$2" q_handy="$3" q_ollama="$4"; shift 4
    local modelos=("$@") explicito=0
    [ "$ACCION" = "desinstalar" ] && explicito=1
    printf '\n%s  Se BORRARA: el lector y el panel de voz (codigo, entorno Python, modelos y voces) y sus autoarranques.%s\n' "$C_AMAR" "$C_RESET"
    printf '%s  Se CONSERVA: tus ajustes, Handy, Ollama y sus modelos (te pregunto aparte por cada uno).%s\n' "$C_AMAR" "$C_RESET"
    if [ "$SIMULAR" -eq 0 ]; then
        if ! confirmar_destructivo "Desinstalar lo del proyecto?" "$explicito"; then
            printf '%s  No se ha borrado nada.%s\n' "$C_CYAN" "$C_RESET"; return 1
        fi
        if [ "$SI" -eq 0 ]; then
            [ "$b_ajustes" -eq 1 ] || { confirmar_destructivo "Borrar tambien tus ajustes (lector.json, estado, panel, modos, prompts, copias de seguridad)?" && b_ajustes=1; }
            [ "$b_modelos" -eq 1 ] || { confirmar_destructivo "Borrar tambien los modelos del asistente de Ollama?" && b_modelos=1; }
            [ "$q_handy" -eq 1 ] || { confirmar_destructivo "Desinstalar tambien Handy?" && q_handy=1; }
            [ "$q_ollama" -eq 1 ] || { confirmar_destructivo "Desinstalar tambien Ollama?" && q_ollama=1; }
        fi
    fi
    if [ "$SIMULAR" -eq 1 ]; then
        simula "cerraria el lector y el panel si estan abiertos (preguntando)"
        simula "borraria los autoarranques, $PANEL_DIR y el contenido de $LECTOR_DIR salvo lector.json"
        [ "$b_ajustes" -eq 1 ] && simula "borraria tambien toda la carpeta $BASE_DIR"
        [ "$b_modelos" -eq 1 ] && simula "ollama rm ${modelos[*]}"
        [ "$q_handy" -eq 1 ] && simula "quitaria Handy (apt remove handy o su AppImage)"
        [ "$q_ollama" -eq 1 ] && simula "pararia Ollama (su desinstalacion en Linux es manual)"
        return 0
    fi
    local cuales=(lector panel)
    [ "$q_handy" -eq 1 ] && cuales+=(handy)
    cerrar_programas_abiertos "${cuales[@]}"
    if [ "$CIERRE_OK" -eq 0 ]; then
        fallo "Hay programas abiertos que no se han cerrado: no se desinstala. Cierralos y repite."
        return 1
    fi
    borrar_autoarranques
    ok "Autoarranques borrados"
    local r=0
    borrar_ruta_proyecto "$PANEL_DIR" || r=1
    vaciar_carpeta_proyecto "$LECTOR_DIR" lector.json || r=1
    [ "$r" -eq 0 ] && ok "Lector y panel borrados (se conserva lector.json)"
    if [ "$b_ajustes" -eq 1 ]; then
        borrar_ruta_proyecto "$BASE_DIR" 1 && ok "Ajustes y carpeta de datos borrados"
    else
        ok "Ajustes conservados en $BASE_DIR"
    fi
    if [ "$b_modelos" -eq 1 ]; then
        if command -v ollama >/dev/null 2>&1; then
            local m lista
            lista="$(obtener_modelos_ollama)"
            for m in "${modelos[@]}"; do tiene_modelo "$lista" "$m" && ollama rm "$m"; done
            ok "Modelos del asistente borrados de Ollama (los que existian)"
        else aviso "Ollama no esta instalado: no hay modelos que borrar"; fi
    fi
    if [ "$q_handy" -eq 1 ]; then
        if dpkg -s handy >/dev/null 2>&1; then sudo apt remove -y handy
        elif [ -f "$HOME/.local/bin/handy" ]; then rm -f -- "$HOME/.local/bin/handy"; fi
        ok "Handy desinstalado (sus ajustes en com.pais.handy se conservan)"
    fi
    if [ "$q_ollama" -eq 1 ]; then
        pkill -x ollama 2>/dev/null
        aviso "Ollama se ha parado; en Linux se desinstala a mano (ver https://docs.ollama.com/linux#uninstall)"
    fi
    return $r
}
