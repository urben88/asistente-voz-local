#!/usr/bin/env bash
# Instalador - Asistente de voz local (Handy + Ollama) para Linux
# Equivalente Linux de scripts/install.ps1.
#
# Uso recomendado: ./Instalar.sh   (o: bash scripts/install.sh)
#
# Opciones:
#   --simular             solo comprueba la maquina y explica lo que haria
#                         (no instala, no descarga, no copia y no toca la configuracion)
#   --solo-dictado        SOLO transcripcion: no instala Ollama ni modelos de IA
#                         (alias: --sin-ia). Se activa solo si no hay GPU NVIDIA.
#   --modelos <opcion>    recomendado (ligero, por defecto) o calidad (pesado): evita la pregunta
#   --modelo <modelo>     fuerza el modelo de texto del asistente (p. ej. qwen3:4b-instruct)
#   --no-abrir            no ofrece abrir Handy al terminar
#   --metodo <modo>       como instalar Handy: auto | deb | appimage (por defecto: auto)
#   --sin-lector          no instala el lector de voz ni el panel (fases 6 y 7)
#   --estado              solo muestra lo que hay instalado (no cambia nada)
#   --accion <accion>     instalar | actualizar | reparar | reinstalar | desinstalar (sin ella: detecta y pregunta)
#   --si                  desatendido: las preguntas usan su valor por defecto (lo destructivo exige --accion)
#   --cerrar              con --si, permite cerrar Handy/lector/panel si estan abiertos
#   --borrar-ajustes --borrar-modelos --quitar-handy --quitar-ollama
#                         extras de --accion desinstalar (por defecto no se toca nada de eso)
#
# Handy, lector y panel deben estar CERRADOS: si estan abiertos, el instalador pregunta si los cierra.

set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
# shellcheck source=comun.sh
. "$SCRIPT_DIR/comun.sh"

REPO_CONFIG="$REPO_ROOT/config/handy-settings.json"
MODELFILE_RECOMENDADO="$REPO_ROOT/config/asistente-gemma4-e2b.Modelfile"
ASISTENTE_MODELO=""
MODELOS=""
NO_ABRIR=0
METODO="auto"
SOLO_DICTADO=0
SIN_LECTOR=0
SOLO_ESTADO=0
REINTENTO=0
B_AJUSTES=0; B_MODELOS=0; Q_HANDY=0; Q_OLLAMA=0

uso() {
    sed -n '2,27p' "$0" | sed 's/^# \{0,1\}//'
}

# --- Argumentos ---
while [ $# -gt 0 ]; do
    case "$1" in
        --simular) SIMULAR=1 ;;
        --no-abrir) NO_ABRIR=1 ;;
        --solo-dictado|--sin-ia) SOLO_DICTADO=1 ;;
        --sin-lector) SIN_LECTOR=1 ;;
        --modelo) ASISTENTE_MODELO="${2:-}"; shift ;;
        --modelos)
            MODELOS="${2:-}"; shift
            case "$MODELOS" in
                recomendado|calidad) ;;
                *) printf 'Valor no valido para --modelos: "%s" (usa recomendado o calidad)\n' "$MODELOS" >&2; exit 1 ;;
            esac ;;
        --metodo) METODO="${2:-}"; shift ;;
        --estado) SOLO_ESTADO=1 ;;
        --accion)
            ACCION="${2:-}"; shift
            case "$ACCION" in
                instalar|actualizar|reparar|reinstalar|desinstalar) ;;
                *) printf 'Valor no valido para --accion: "%s" (usa instalar, actualizar, reparar, reinstalar o desinstalar)\n' "$ACCION" >&2; exit 1 ;;
            esac ;;
        --si) SI=1 ;;
        --cerrar) CERRAR=1 ;;
        --borrar-ajustes) B_AJUSTES=1 ;;
        --borrar-modelos) B_MODELOS=1 ;;
        --quitar-handy) Q_HANDY=1 ;;
        --quitar-ollama) Q_OLLAMA=1 ;;
        --reintento) REINTENTO=1 ;;
        -h|--ayuda|--help) uso; exit 0 ;;
        *) printf 'Opcion no reconocida: %s (usa --ayuda)\n' "$1" >&2; exit 1 ;;
    esac
    shift
done

# =====================================================================
#  Acciones de instalacion
# =====================================================================

# URL del asset de Handy en la ultima release (deb o appimage) para esta arquitectura
url_asset_handy() { # deb|appimage
    local tipo="$1" tmp
    tmp="$(mktemp)" || return 1
    if ! curl -sL "https://api.github.com/repos/cjpais/Handy/releases/latest" -o "$tmp"; then
        rm -f "$tmp"; return 1
    fi
    python3 -c '
import json, sys
tipo, arq, path = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    data = json.load(open(path))
except Exception:
    sys.exit(1)
suffix = ".deb" if tipo == "deb" else ".AppImage"
tokens = ["amd64", "x86_64"] if arq in ("x86_64", "amd64") else ["arm64", "aarch64"]
for a in data.get("assets", []):
    n = a.get("name", "")
    if n.endswith(suffix) and any(t in n for t in tokens):
        print(a["browser_download_url"]); break
' "$tipo" "$ARQ" "$tmp"
    rm -f "$tmp"
}

instalar_handy_deb() {
    local url="$1" tmp rc
    [ -n "$url" ] || { printf 'No se encontro el .deb de Handy\n'; return 1; }
    tmp="$(mktemp --suffix=.deb)" || return 1
    printf '  Descargando Handy (.deb)...\n'
    if ! curl -L --fail -o "$tmp" "$url"; then rm -f "$tmp"; return 1; fi
    if [ "$(id -u)" -eq 0 ]; then
        apt-get install -y "$tmp"
    else
        sudo apt-get install -y "$tmp"
    fi
    rc=$?
    rm -f "$tmp"
    return $rc
}

instalar_handy_appimage() {
    local url="$1" dest="$HOME/.local/bin/handy" tmp
    [ -n "$url" ] || { printf 'No se encontro el AppImage de Handy\n'; return 1; }
    mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
    tmp="$(mktemp)" || return 1
    printf '  Descargando Handy (AppImage)...\n'
    if ! curl -L --fail -o "$tmp" "$url"; then rm -f "$tmp"; return 1; fi
    chmod +x "$tmp"
    mv -f "$tmp" "$dest"
    cat > "$HOME/.local/share/applications/handy.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Handy
Comment=Dictado por voz local
Exec=env APPIMAGE_EXTRACT_AND_RUN=1 $dest
Terminal=false
Categories=Utility;Accessibility;
EOF
    printf '  Handy instalado en %s\n' "$dest"
    return 0
}

instalar_handy() {
    local url
    case "$METODO" in
        deb)
            url="$(url_asset_handy deb)"; instalar_handy_deb "$url" || return 1 ;;
        appimage)
            url="$(url_asset_handy appimage)"; instalar_handy_appimage "$url" || return 1 ;;
        auto)
            if command -v apt-get >/dev/null 2>&1 && { [ "$(id -u)" -eq 0 ] || sudo -n true 2>/dev/null || [ -t 0 ]; }; then
                url="$(url_asset_handy deb)"
                if [ -n "$url" ] && instalar_handy_deb "$url"; then return 0; fi
                printf '  El .deb fallo; se intenta con AppImage...\n'
            fi
            url="$(url_asset_handy appimage)"
            instalar_handy_appimage "$url" || return 1 ;;
        *)
            printf 'Metodo no valido: %s\n' "$METODO"; return 1 ;;
    esac
    HANDY_EXE="$(handy_ejecutable)" || true
    return 0
}

arrancar_ollama() {
    # 1) servicio systemd del sistema (si existe y tenemos permisos)
    if systemctl list-unit-files 2>/dev/null | grep -q '^ollama\.service'; then
        if [ "$(id -u)" -eq 0 ]; then
            systemctl start ollama 2>/dev/null && return 0
        elif sudo -n systemctl start ollama 2>/dev/null; then
            return 0
        fi
    fi
    # 2) 'ollama serve' en segundo plano como usuario
    if command -v ollama >/dev/null 2>&1; then
        # con la opcion recomendada ya va exportado OLLAMA_KEEP_ALIVE=-1
        nohup ollama serve >"${TMPDIR:-/tmp}/ollama-serve.log" 2>&1 &
        return 0
    fi
    return 1
}

# Mantener los modelos de Ollama siempre cargados (OLLAMA_KEEP_ALIVE=-1)
# Servicio systemd -> drop-in en /etc/systemd/system/ollama.service.d/ (con sudo);
# si no hay servicio -> entorno del usuario (environment.d y ~/.profile).
KEEPALIVE_DROPIN_DIR="/etc/systemd/system/ollama.service.d"
KEEPALIVE_DROPIN="$KEEPALIVE_DROPIN_DIR/keep-alive.conf"
KEEPALIVE_ENV_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/environment.d/ollama-keep-alive.conf"

ollama_es_servicio() { systemctl list-unit-files 2>/dev/null | grep -q '^ollama\.service'; }

keepalive_configurado() {
    if ollama_es_servicio; then
        grep -rqs 'OLLAMA_KEEP_ALIVE=-1' "$KEEPALIVE_DROPIN_DIR" /etc/systemd/system/ollama.service 2>/dev/null
    else
        [ -f "$KEEPALIVE_ENV_FILE" ] && grep -qs 'OLLAMA_KEEP_ALIVE=-1' "$HOME/.profile" 2>/dev/null
    fi
}

configurar_keepalive() {
    local sudo_cmd=""
    if ollama_es_servicio; then
        [ "$(id -u)" -ne 0 ] && sudo_cmd="sudo"
        printf '  Ollama corre como servicio de systemd: se crea %s (pedira sudo)\n' "$KEEPALIVE_DROPIN"
        $sudo_cmd mkdir -p "$KEEPALIVE_DROPIN_DIR" || return 1
        printf '[Service]\nEnvironment="OLLAMA_KEEP_ALIVE=-1"\n' | $sudo_cmd tee "$KEEPALIVE_DROPIN" >/dev/null || return 1
        $sudo_cmd systemctl daemon-reload || return 1
        $sudo_cmd systemctl restart ollama 2>/dev/null || aviso "Reinicia Ollama para aplicarlo: sudo systemctl restart ollama"
    else
        mkdir -p "$(dirname "$KEEPALIVE_ENV_FILE")" || return 1
        printf 'OLLAMA_KEEP_ALIVE=-1\n' > "$KEEPALIVE_ENV_FILE" || return 1
        if ! grep -qs 'OLLAMA_KEEP_ALIVE=-1' "$HOME/.profile" 2>/dev/null; then
            printf '\n# Ollama: modelos siempre cargados (asistente-voz-local)\nexport OLLAMA_KEEP_ALIVE=-1\n' >> "$HOME/.profile" || return 1
        fi
    fi
    return 0
}

# --- Lector de voz (Supertonic + Kokoro): rutas y comprobaciones en comun.sh ---

buscar_uv() {
    if command -v uv >/dev/null 2>&1; then command -v uv; return 0; fi
    [ -x "$HOME/.local/bin/uv" ] && { printf '%s\n' "$HOME/.local/bin/uv"; return 0; }
    return 1
}


# =====================================================================
#  Cabecera
# =====================================================================

printf '\n%s===============================================%s\n' "$C_CYAN" "$C_RESET"
printf '%s  Asistente de voz local - Instalador Linux    %s\n' "$C_CYAN" "$C_RESET"
printf '%s===============================================%s\n' "$C_CYAN" "$C_RESET"
if [ "$SIMULAR" -eq 1 ]; then
    printf '%s  MODO SIMULACION: no se instala, no se descarga y no se toca nada%s\n' "$C_CYAN" "$C_RESET"
else
    printf '%s  Instalacion real en este PC%s\n' "$C_CYAN" "$C_RESET"
fi

if [ ! -f "$REPO_CONFIG" ]; then
    printf '\n%sNo se encuentra config/handy-settings.json.%s\n' "$C_ROJO" "$C_RESET"
    printf '%sEjecuta el instalador desde la carpeta completa del repositorio.%s\n' "$C_AMAR" "$C_RESET"
    exit 1
fi

# =====================================================================
#  Estado previo y eleccion de accion (spec 23)
# =====================================================================

HANDY_CERRADO_POR_MI=0
ASISTENTE_FORZADO="$ASISTENTE_MODELO"
CON_LECTOR=1; [ "$SIN_LECTOR" -eq 1 ] && CON_LECTOR=0
# Sin GPU NVIDIA (y sin --modelo) el instalador solo instala dictado: ni Ollama ni su modelo cuentan como piezas
CON_IA=1
if [ "$SOLO_DICTADO" -eq 1 ] || { [ -z "$ASISTENTE_MODELO" ] && ! obtener_vram_nvidia >/dev/null 2>&1; }; then CON_IA=0; fi
LECTOR_REINICIADO=0; PANEL_REINICIADO=0

paso "Estado actual"
obtener_estado
mostrar_estado
if [ "$SOLO_ESTADO" -eq 1 ]; then
    printf '\n%sSolo informe (--estado): no se ha cambiado nada.%s\n' "$C_CYAN" "$C_RESET"
    exit 0
fi

ACCION_ELEGIDA="$ACCION"
if [ -z "$ACCION_ELEGIDA" ]; then
    printf '\n'
    if [ "$E_INSTALADO" -eq 1 ]; then
        printf '%s  Ya hay una instalacion. Que quieres hacer?%s\n' "$C_CYAN" "$C_RESET"
        printf '    1. Actualizar (por defecto): pone el codigo al dia y baja solo lo que falte\n'
        printf '    2. Reparar: comprueba cada pieza y rehace solo lo roto\n'
        printf '    3. Reinstalar limpio: guarda tus ajustes, borra lector y panel e instala de cero\n'
        printf '    4. Desinstalar: borra lector y panel (tus ajustes, Handy y Ollama se conservan)\n'
        printf '    5. Salir\n'
        preguntar "Elige" 12345 1
        case "$PREGUNTA_RESP" in
            2) ACCION_ELEGIDA="reparar" ;;
            3) ACCION_ELEGIDA="reinstalar" ;;
            4) ACCION_ELEGIDA="desinstalar" ;;
            5) ACCION_ELEGIDA="salir" ;;
            *) ACCION_ELEGIDA="actualizar" ;;
        esac
    else
        printf '%s  Instalacion nueva. Se instalaran Handy, Ollama, el lector y el panel de voz.%s\n' "$C_CYAN" "$C_RESET"
        printf '%s  Descarga: unos 4 GB con la opcion recomendada (11 GB con la de calidad); ocupa unos 5 GB.%s\n' "$C_CYAN" "$C_RESET"
        preguntar "Instalar?" sn s
        if [ "$PREGUNTA_RESP" != "s" ]; then
            printf '%sNo se ha instalado nada.%s\n' "$C_CYAN" "$C_RESET"
            exit 0
        fi
        ACCION_ELEGIDA="instalar"
    fi
fi
if [ "$ACCION_ELEGIDA" = "salir" ]; then
    printf '%sNo se ha cambiado nada.%s\n' "$C_CYAN" "$C_RESET"
    exit 0
fi

if [ "$ACCION_ELEGIDA" = "desinstalar" ]; then
    paso "Desinstalar"
    if [ "$E_INSTALADO" -eq 0 ] && [ -z "$E_AJUSTES" ]; then
        ok "No hay nada del proyecto instalado: no se borra nada"
        exit 0
    fi
    hacer_desinstalacion "$B_AJUSTES" "$B_MODELOS" "$Q_HANDY" "$Q_OLLAMA" \
        "$MODELO_RECOMENDADO" "$MODELO_RECOMENDADO_BASE" "$MODELO_ESTANDAR" "$MODELO_LIGERO"
    RC_DES=$?
    if [ "$SIMULAR" -eq 1 ]; then
        printf '%sSimulacion terminada. No se ha modificado nada.%s\n' "$C_CYAN" "$C_RESET"; exit 0
    fi
    [ "$RC_DES" -eq 0 ] && printf '%sDesinstalacion terminada.%s\n' "$C_VERDE" "$C_RESET"
    exit "$RC_DES"
fi

if [ "$ACCION_ELEGIDA" = "reparar" ]; then
    paso "Reparar"
    ROTOS="$(obtener_rotos "$CON_LECTOR" "$CON_IA")"
    if [ -z "$ROTOS" ]; then
        ok "Todo esta correcto: no hay nada que reparar"
        exit 0
    fi
    printf '%s  Piezas que faltan o estan rotas: %s%s\n' "$C_AMAR" "$(printf '%s' "$ROTOS" | paste -sd ';' - | sed 's/;/; /g')" "$C_RESET"
    preguntar "Las reparo?" sn s
    if [ "$PREGUNTA_RESP" != "s" ]; then printf '%sNo se ha cambiado nada.%s\n' "$C_CYAN" "$C_RESET"; exit 0; fi
elif [ "$ACCION_ELEGIDA" = "actualizar" ] && [ "$E_INSTALADO" -eq 1 ]; then
    ROTOS="$(obtener_rotos "$CON_LECTOR" "$CON_IA")"
    if [ -n "$ROTOS" ]; then
        printf '%s  Falta: %s%s\n' "$C_AMAR" "$(printf '%s' "$ROTOS" | paste -sd ';' - | sed 's/;/; /g')" "$C_RESET"
        preguntar "Lo instalo?" sn s
        if [ "$PREGUNTA_RESP" != "s" ]; then printf '%sNo se ha cambiado nada.%s\n' "$C_CYAN" "$C_RESET"; exit 0; fi
    fi
elif [ "$ACCION_ELEGIDA" = "reinstalar" ]; then
    paso "Reinstalar limpio"
    printf '%s  Se borran el lector y el panel (los modelos del lector, ~1,1 GB, se vuelven a descargar).%s\n' "$C_AMAR" "$C_RESET"
    printf '%s  Tus ajustes se guardan antes en una copia y se restauran. Handy y Ollama y sus modelos no se tocan.%s\n' "$C_AMAR" "$C_RESET"
    EXPL=0; [ "$ACCION" = "reinstalar" ] && EXPL=1
    if [ "$SIMULAR" -eq 0 ] && ! confirmar_destructivo "Reinstalar limpio?" "$EXPL"; then
        printf '%sNo se ha cambiado nada.%s\n' "$C_CYAN" "$C_RESET"
        exit 0
    fi
fi

# Programas abiertos: se pregunta si se cierran (Handy reescribe su config al salir)
cerrar_programas_abiertos
# Desde aqui, cualquier salida reabre lo que se haya cerrado (incluida la de abajo si el usuario no deja cerrar algo)
trap reabrir_cerrados EXIT
if [ "$CIERRE_OK" -eq 0 ]; then
    printf '%s  Hay programas abiertos que no se han cerrado. Cierralos (o usa --si --cerrar) y vuelve a ejecutar el instalador.%s\n' "$C_AMAR" "$C_RESET"
    exit 1
fi
case " $CERRADOS" in *" handy "*) HANDY_CERRADO_POR_MI=1 ;; esac

if [ "$ACCION_ELEGIDA" = "reinstalar" ]; then
    if ! preparar_reinstalacion; then
        printf '%sNo se ha podido preparar la reinstalacion; no se instala nada.%s\n' "$C_ROJO" "$C_RESET"
        exit 1
    fi
fi

# =====================================================================
#  Preflight
# =====================================================================

paso "[0/7] Comprobaciones previas"

# --- SO de 64 bits y distro ---
ARQ="$(uname -m)"
case "$ARQ" in
    x86_64|amd64) ok "Sistema: Linux $ARQ (64 bits)" ;;
    aarch64|arm64) ok "Sistema: Linux $ARQ (64 bits)" ;;
    *) aviso "Arquitectura $ARQ; se recomienda una distro de 64 bits (x86_64/aarch64)" ;;
esac

DISTRO_ID="desconocida"
if [ -r /etc/os-release ]; then
    # shellcheck disable=SC1091
    DISTRO_ID="$(. /etc/os-release; printf '%s' "${ID:-desconocida}")"
    DISTRO_LIKE="$(. /etc/os-release; printf '%s' "${ID_LIKE:-}")"
    PRETTY="$(. /etc/os-release; printf '%s' "${PRETTY_NAME:-$DISTRO_ID}")"
else
    DISTRO_LIKE=""
    PRETTY="$DISTRO_ID"
fi
if printf '%s %s' "$DISTRO_ID" "$DISTRO_LIKE" | grep -qiE 'debian|ubuntu|mint'; then
    ok "Distro: $PRETTY (paquetes .deb compatibles)"
else
    aviso "Distro: $PRETTY. Se asume paqueteria .deb; si no, usa --metodo appimage"
fi

# --- Espacio libre ---
LIBRE_KB=$(df -Pk "$HOME" 2>/dev/null | awk 'NR==2{print $4}')
LIBRE_GB=""
[ -n "$LIBRE_KB" ] && LIBRE_GB=$(LC_ALL=C awk "BEGIN{printf \"%.1f\", $LIBRE_KB/1024/1024}")
if [ -z "$LIBRE_GB" ]; then
    aviso "No se ha podido comprobar el espacio libre en $HOME"
elif LC_ALL=C awk "BEGIN{exit !($LIBRE_GB < 20)}"; then
    aviso "Quedan solo $LIBRE_GB GB libres (se recomiendan 20 GB)"
    if [ "$SIMULAR" -eq 1 ]; then
        simula "preguntaria: Continuar de todas formas? (s/n)"
    else
        preguntar "Continuar de todas formas?" sn n
        if [ "$PREGUNTA_RESP" != "s" ]; then
            printf '%sInstalacion cancelada por falta de espacio.%s\n' "$C_AMAR" "$C_RESET"; exit 1
        fi
    fi
else
    ok "Espacio libre en \$HOME: $LIBRE_GB GB"
fi

# --- Conectividad basica (avisa, no bloquea) ---
NET_HF=0; NET_OLLAMA=0
probar_puerto huggingface.co 443 && NET_HF=1
probar_puerto ollama.com 443 && NET_OLLAMA=1
if [ "$NET_HF" -eq 1 ]; then ok "Conectividad: huggingface.co accesible"
else aviso "No se puede acceder a huggingface.co (se intentara el mirror para el modelo de dictado)"; fi
if [ "$NET_OLLAMA" -eq 1 ]; then ok "Conectividad: ollama.com accesible"
else aviso "No se puede acceder a ollama.com (no se podran descargar los modelos del asistente)"; fi

NET_GITHUB=0
if [ "$SIN_LECTOR" -eq 0 ]; then
    probar_puerto github.com 443 && NET_GITHUB=1
    if [ "$NET_GITHUB" -eq 1 ]; then ok "Conectividad: github.com accesible"
    else aviso "No se puede acceder a github.com (no se podra descargar el modelo del lector de voz)"; fi
    if [ "$NET_HF" -eq 1 ]; then ok "Conectividad: huggingface.co accesible (voces Piper)"
    else aviso "No se puede acceder a huggingface.co (no se podra descargar la voz por defecto del panel)"; fi
fi

# --- Sin red: reintentar / seguir con lo local / salir ---
while [ "$SIMULAR" -eq 0 ]; do
    SIN_RED=""
    [ "$NET_HF" -eq 0 ] && SIN_RED+="huggingface.co, "
    [ "$NET_OLLAMA" -eq 0 ] && SIN_RED+="ollama.com, "
    [ "$SIN_LECTOR" -eq 0 ] && [ "$NET_GITHUB" -eq 0 ] && SIN_RED+="github.com, "
    [ -z "$SIN_RED" ] && break
    printf '%s  Sin conexion con: %s%s\n' "$C_AMAR" "${SIN_RED%, }" "$C_RESET"
    preguntar "Reintentar (r), seguir con lo que hay en local (c) o salir (s)?" rcs c
    case "$PREGUNTA_RESP" in
        s) printf '%sInstalacion cancelada.%s\n' "$C_AMAR" "$C_RESET"; exit 1 ;;
        c) break ;;
    esac
    NET_HF=0; NET_OLLAMA=0; NET_GITHUB=0
    probar_puerto huggingface.co 443 && NET_HF=1
    probar_puerto ollama.com 443 && NET_OLLAMA=1
    [ "$SIN_LECTOR" -eq 0 ] && probar_puerto github.com 443 && NET_GITHUB=1
done

# --- Handy NO en ejecucion ---
if handy_en_ejecucion; then
    printf '\n%sHandy esta ABIERTO.%s\n' "$C_ROJO" "$C_RESET"
    printf '%sHay que cerrarlo antes de instalar, porque Handy reescribe su configuracion al salir:%s\n' "$C_AMAR" "$C_RESET"
    printf '%s  icono de Handy en la bandeja -> clic derecho -> Salir%s\n' "$C_AMAR" "$C_RESET"
    printf '%sDespues, vuelve a ejecutar el instalador.%s\n' "$C_AMAR" "$C_RESET"
    if [ "$SIMULAR" -eq 1 ]; then
        simula "se detendria aqui (codigo 1) porque Handy esta abierto"
    else
        exit 1
    fi
else
    ok "Handy no esta en ejecucion"
fi

# =====================================================================
#  Eleccion del modelo del asistente
# =====================================================================

# Sin GPU NVIDIA (y sin --modelo) este PC no mueve un modelo de IA con soltura: solo dictado
VRAM=""
SIN_GPU_AUTO=0
if [ "$SOLO_DICTADO" -eq 0 ] && [ -z "$ASISTENTE_MODELO" ]; then
    if ! VRAM=$(obtener_vram_nvidia); then
        VRAM=""; SIN_GPU_AUTO=1; SOLO_DICTADO=1
    fi
fi

paso "Modelos (dictado + asistente)"
ORIGEN_MODELOS="opcion --modelos"
if [ -z "$MODELOS" ]; then
    if [ -n "$ASISTENTE_MODELO" ]; then
        # Compatibilidad: con --modelo y sin --modelos se mantiene la instalacion de siempre
        MODELOS="calidad"
        ORIGEN_MODELOS="--modelo sin --modelos: instalacion de siempre"
    elif [ "$SOLO_DICTADO" -eq 1 ]; then
        MODELOS="recomendado"
        ORIGEN_MODELOS="solo dictado: el ligero"
    else
        MODELOS="recomendado"
        ORIGEN_MODELOS="por defecto"
        printf '%s  Que modelos quieres instalar?%s\n' "$C_CYAN" "$C_RESET"
        printf '%s    1. Recomendado (ligero) - POR DEFECTO%s\n' "$C_CYAN" "$C_RESET"
        printf '       Dictado Whisper large-v3-turbo q8_0 (~0,9 GB) + asistente Gemma 4 E2B QAT, contexto 4096 (~3 GB).\n'
        printf '       Descarga total ~4 GB; unos 3,3 GB de VRAM con todo cargado siempre.\n'
        printf '%s    2. Calidad (pesado)%s\n' "$C_CYAN" "$C_RESET"
        printf '       Dictado Whisper large-v3-turbo (~1,5 GB) + gemma4:e4b (~7 GB) + qwen3:4b-instruct de respaldo (~2,5 GB).\n'
        printf '       Descarga total ~11 GB; pide una GPU con 8 GB de VRAM o mas.\n'
        RESPUESTA=""
        if [ -t 0 ] && [ "$SIMULAR" -eq 0 ]; then
            printf '%s  Escribe 1 o 2 y pulsa Intro (solo Intro o 15 s sin responder = 1): %s' "$C_CYAN" "$C_RESET"
            read -r -t 15 RESPUESTA || true
            printf '\n'
        else
            printf '%s  (sin teclado interactivo o simulacion: se usa la opcion 1)%s\n' "$C_CYAN" "$C_RESET"
        fi
        if [ "$(printf '%s' "$RESPUESTA" | tr -d '[:space:]')" = "2" ]; then
            MODELOS="calidad"; ORIGEN_MODELOS="elegido en la pregunta"
        else
            ORIGEN_MODELOS="elegido en la pregunta o por defecto"
        fi
    fi
fi
if [ "$MODELOS" = "calidad" ] && [ -z "$ASISTENTE_MODELO" ] && [ "$SOLO_DICTADO" -eq 0 ] && [ -n "$VRAM" ] && [ "$VRAM" -lt "$VRAM_MINIMA" ]; then
    printf '%s  AVISO: elegiste calidad pero la GPU tiene %s MiB de VRAM (se piden %s MiB).%s\n' "$C_AMAR" "$VRAM" "$VRAM_MINIMA" "$C_RESET"
    # Defecto "si" solo si lo eligio a mano en la pregunta; con parametros se mantiene lo de siempre (modelo ligero qwen3)
    DEF_GPU=n; [ "$ORIGEN_MODELOS" = "elegido en la pregunta" ] && DEF_GPU=s
    preguntar "Cambio a la opcion recomendada (ligera)?" sn "$DEF_GPU"
    if [ "$PREGUNTA_RESP" = "s" ]; then MODELOS="recomendado"; ORIGEN_MODELOS="cambiado por falta de GPU"; fi
fi
ES_RECOMENDADO=0
[ "$MODELOS" = "recomendado" ] && ES_RECOMENDADO=1
printf '%s  Opcion de modelos: %s (%s)%s\n' "$C_CYAN" "$MODELOS" "$ORIGEN_MODELOS" "$C_RESET"
elegir_dictado "$MODELOS"

paso "IA del asistente (resumen / redaccion)"
MOTIVO_MODELO=""
MODELOS_ASISTENTE=()
if [ "$SOLO_DICTADO" -eq 1 ]; then
    if [ "$SIN_GPU_AUTO" -eq 1 ]; then
        printf '%s  No se detecta GPU NVIDIA: se instala SOLO dictado (sin IA).%s\n' "$C_AMAR" "$C_RESET"
        printf '%s  Para forzar la IA en CPU igualmente, usa --modelo qwen3:4b-instruct.%s\n' "$C_AMAR" "$C_RESET"
    else
        printf '%s  Modo SOLO DICTADO (--solo-dictado): no se instala IA ni modelos.%s\n' "$C_CYAN" "$C_RESET"
    fi
elif [ -n "$ASISTENTE_MODELO" ]; then
    MOTIVO_MODELO="forzado con --modelo"
elif [ "$ES_RECOMENDADO" -eq 1 ]; then
    ASISTENTE_MODELO="$MODELO_RECOMENDADO"
    MOTIVO_MODELO="opcion recomendada"
elif [ "$VRAM" -lt "$VRAM_MINIMA" ]; then
    ASISTENTE_MODELO="$MODELO_LIGERO"
    MOTIVO_MODELO="GPU NVIDIA con $VRAM MiB de VRAM (menos de $VRAM_MINIMA MiB)"
else
    ASISTENTE_MODELO="$MODELO_ESTANDAR"
    MOTIVO_MODELO="GPU NVIDIA con $VRAM MiB de VRAM ($VRAM_MINIMA MiB o mas)"
fi
if [ "$SOLO_DICTADO" -eq 0 ]; then
    printf '%s  Modelo elegido: %s (%s)%s\n' "$C_CYAN" "$ASISTENTE_MODELO" "$MOTIVO_MODELO" "$C_RESET"
    MODELOS_ASISTENTE=("$ASISTENTE_MODELO")
    # El recomendado se crea con el Modelfile del repo y no lleva qwen de respaldo
    if [ "$ASISTENTE_MODELO" != "$MODELO_RECOMENDADO" ] && [ "$ASISTENTE_MODELO" != "$MODELO_LIGERO" ]; then
        MODELOS_ASISTENTE+=("$MODELO_LIGERO")
    fi
    # Los procesos de Ollama que lance este instalador heredan el keep-alive
    [ "$ES_RECOMENDADO" -eq 1 ] && export OLLAMA_KEEP_ALIVE=-1
fi

# =====================================================================
#  Fase 1: Handy
# =====================================================================

paso "[1/7] Handy (dictado por voz)"
HANDY_EXE=""
if HANDY_EXE=$(handy_ejecutable); then
    HANDY_VER="$(handy_version 2>/dev/null | head -1)"
    VER_TXT="${HANDY_VER:-desconocida}"
    if printf '%s' "$VER_TXT" | grep -qE '^[0-9]'; then
        ok "Handy ya instalado: $VER_TXT  ($HANDY_EXE)"
        if [ "$(printf '%s\n%s\n' "$VER_TXT" "0.9.8" | sort -V | head -1)" != "0.9.8" ]; then
            aviso "Version antigua ($VER_TXT). Se recomienda actualizar a 0.9.8 o superior"
            if [ "$SIMULAR" -eq 1 ]; then
                simula "preguntaria si actualizar Handy (metodo: $METODO)"
            else
                preguntar "Actualizo Handy?" sn s
                if [ "$PREGUNTA_RESP" = "s" ]; then instalar_handy || aviso "No se ha podido actualizar Handy"; fi
            fi
        fi
    else
        ok "Handy ya instalado ($HANDY_EXE)"
    fi
else
    aviso "Handy no esta instalado"
    if [ "$SIMULAR" -eq 1 ]; then
        simula "instalaria Handy (metodo: $METODO): .deb con 'sudo apt install' o AppImage en ~/.local/bin"
    else
        if instalar_handy; then
            ok "Handy instalado ($HANDY_EXE)"
        else
            fallo "Handy no se ha instalado correctamente (revisa los avisos)"
        fi
    fi
fi

# =====================================================================
#  Fase 2: Ollama (instalacion + servidor en marcha)
# =====================================================================

paso "[2/7] Ollama (IA local)"
SERVIDOR_OLLAMA=0
if [ "$SOLO_DICTADO" -eq 1 ]; then
    ok "Omitido: modo solo dictado (no se instala ni arranca Ollama)"
elif command -v ollama >/dev/null 2>&1; then
    ok "Ollama ya instalado ($(command -v ollama))"
else
    aviso "Ollama no esta instalado"
    if [ "$SIMULAR" -eq 1 ]; then
        simula "instalaria Ollama con: curl -fsSL https://ollama.com/install.sh | sh"
    else
        printf '  Instalando Ollama...\n'
        if curl -fsSL https://ollama.com/install.sh | sh; then
            ok "Ollama instalado"
        else
            fallo "Ollama no se ha instalado (se necesitan permisos de administrador)"
        fi
    fi
fi

# Servidor de Ollama escuchando en 127.0.0.1:11434
if [ "$SOLO_DICTADO" -eq 0 ]; then
    if probar_ollama; then
        SERVIDOR_OLLAMA=1
        ok "Servidor de Ollama respondiendo en http://127.0.0.1:11434"
    else
        aviso "El servidor de Ollama no responde"
        if [ "$SIMULAR" -eq 1 ]; then
            simula "arrancaria el servidor (systemctl start ollama o 'ollama serve') y esperaria hasta 60 s"
        else
            arrancar_ollama
            printf '  Esperando a que arranque el servidor (hasta 60 s)...\n'
            i=0
            while [ "$i" -lt 30 ]; do
                sleep 2
                if probar_ollama; then SERVIDOR_OLLAMA=1; break; fi
                i=$((i + 1))
            done
            if [ "$SERVIDOR_OLLAMA" -eq 1 ]; then ok "Servidor de Ollama en marcha"
            else aviso "El servidor de Ollama no arranca: abre Ollama y repite el instalador"; fi
        fi
    fi
fi

# =====================================================================
#  Fase 3: Modelos del asistente
# =====================================================================

paso "[3/7] Modelos del asistente (Ollama)"
MODELOS_PRESENTES=""
if [ "$SOLO_DICTADO" -eq 1 ]; then
    ok "Omitido: modo solo dictado (no se descargan modelos de IA)"
else
    MODELOS_PRESENTES="$(obtener_modelos_ollama 2>/dev/null || true)"
fi
for modelo in "${MODELOS_ASISTENTE[@]}"; do
    if tiene_modelo "$MODELOS_PRESENTES" "$modelo"; then
        ok "Modelo presente: $modelo"
    elif [ "$modelo" = "$MODELO_RECOMENDADO" ]; then
        aviso "Modelo ausente: $modelo (se crea con config/asistente-gemma4-e2b.Modelfile)"
        if [ "$SIMULAR" -eq 1 ]; then
            tiene_modelo "$MODELOS_PRESENTES" "$MODELO_RECOMENDADO_BASE" || simula "descargaria el modelo base: ollama pull $MODELO_RECOMENDADO_BASE"
            simula "crearia el modelo: ollama create $modelo -f $MODELFILE_RECOMENDADO"
        else
            OK_BASE=1
            if ! tiene_modelo "$MODELOS_PRESENTES" "$MODELO_RECOMENDADO_BASE"; then
                printf '  Descargando %s (~2 GB)...\n' "$MODELO_RECOMENDADO_BASE"
                if ! ollama pull "$MODELO_RECOMENDADO_BASE"; then
                    OK_BASE=0; fallo "No se ha podido descargar $MODELO_RECOMENDADO_BASE"
                fi
            fi
            if [ "$OK_BASE" -eq 1 ]; then
                if ollama create "$modelo" -f "$MODELFILE_RECOMENDADO"; then ok "Modelo creado: $modelo"
                else fallo "No se ha podido crear $modelo"; fi
            fi
        fi
    else
        aviso "Modelo ausente: $modelo"
        if [ "$SIMULAR" -eq 1 ]; then
            simula "descargaria el modelo: ollama pull $modelo"
        else
            printf '  Descargando %s (varios GB, puede tardar)...\n' "$modelo"
            if ollama pull "$modelo"; then
                ok "Modelo descargado: $modelo"
            else
                fallo "No se ha podido descargar $modelo"
            fi
        fi
    fi
done

# Modelos siempre cargados (solo opcion recomendada con IA): OLLAMA_KEEP_ALIVE=-1
if [ "$ES_RECOMENDADO" -eq 1 ] && [ "$SOLO_DICTADO" -eq 0 ]; then
    if keepalive_configurado; then
        ok "OLLAMA_KEEP_ALIVE=-1 ya configurado"
    elif [ "$SIMULAR" -eq 1 ]; then
        if ollama_es_servicio; then
            simula "pondria OLLAMA_KEEP_ALIVE=-1 en $KEEPALIVE_DROPIN (con sudo) y reiniciaria el servicio de Ollama"
        else
            simula "pondria OLLAMA_KEEP_ALIVE=-1 en $KEEPALIVE_ENV_FILE y en ~/.profile"
        fi
    elif configurar_keepalive; then
        ok "OLLAMA_KEEP_ALIVE=-1 configurado (si Ollama ya estaba abierto como usuario, reinicialo para que lo aplique)"
    else
        aviso "No se ha podido configurar OLLAMA_KEEP_ALIVE=-1 (los modelos se descargaran de la memoria a los 5 min)"
    fi
fi

# =====================================================================
#  Fase 4: Modelo de dictado (Whisper large-v3-turbo)
# =====================================================================

paso "[4/7] Modelo de dictado ($DICT_ID, $DICT_TAM)"
descargar_dictado || true

# =====================================================================
#  Fase 5: Configuracion de Handy
# =====================================================================

paso "[5/7] Configuracion de Handy"

if handy_en_ejecucion; then
    printf '  %sHandy esta en ejecucion.%s\n' "$C_ROJO" "$C_RESET"
    printf '  %sCierra Handy (bandeja -> Salir) y vuelve a ejecutar el instalador.%s\n' "$C_AMAR" "$C_RESET"
    if [ "$SIMULAR" -eq 1 ]; then
        simula "no se tocaria la configuracion (se detendria con codigo 1)"
    else
        exit 1
    fi
fi

CFG="$(handy_cfg_file)"
CFG_DIR="$(handy_cfg_dir)"
MERGE_OK=0
CAMINO=""

if [ -f "$CFG" ]; then
    CAMINO="merge"
    printf '  %sCamino: MERGE (habia configuracion previa: se conserva tu microfono, atajos y prompts)%s\n' "$C_CYAN" "$C_RESET"
else
    CAMINO="copia"
    printf '  %sCamino: COPIA completa de config/handy-settings.json (no habia configuracion previa)%s\n' "$C_CYAN" "$C_RESET"
fi
if [ "$SOLO_DICTADO" -eq 1 ]; then
    printf '  %sSolo dictado: se desactivara el post-procesado IA (post_process_enabled=false)%s\n' "$C_CYAN" "$C_RESET"
elif [ "$ASISTENTE_MODELO" != "$MODELO_ESTANDAR" ]; then
    printf '  %sPC ligero: se ajustara post_process_models.custom a %s%s\n' "$C_CYAN" "$ASISTENTE_MODELO" "$C_RESET"
fi
printf '  %sDictado: selected_model = %s%s\n' "$C_CYAN" "$DICT_ID" "$C_RESET"

if [ "$SIMULAR" -eq 1 ]; then
    if [ "$CAMINO" = "merge" ]; then
        simula "hararia copia de settings_store.json a settings_store.json.bak y mergearia selected_model, custom_words, extra_recording_buffer_ms y keyboard_implementation"
    else
        simula "crearia $CFG copiando config/handy-settings.json"
    fi
    simula "pondria selected_model a $DICT_ID"
    if [ "$SOLO_DICTADO" -eq 1 ]; then
        simula "desactivaria post_process_enabled (solo dictado)"
    elif [ "$ASISTENTE_MODELO" != "$MODELO_ESTANDAR" ]; then
        simula "ajustaria post_process_models.custom a $ASISTENTE_MODELO"
    fi
else
    mkdir -p "$CFG_DIR"
    ARGS=(merge --repo "$REPO_CONFIG" --live "$CFG" --dictation-model "$DICT_ID")
    [ "$SOLO_DICTADO" -eq 0 ] && [ "$ASISTENTE_MODELO" != "$MODELO_ESTANDAR" ] && ARGS+=(--assistant-model "$ASISTENTE_MODELO")
    [ "$SOLO_DICTADO" -eq 1 ] && ARGS+=(--solo-dictado)
    [ "$CAMINO" = "copia" ] && ARGS+=(--full-copy)
    if python3 "$SCRIPT_DIR/handy-config.py" "${ARGS[@]}"; then
        MERGE_OK=1
        ok "Configuracion aplicada en $CFG"
    else
        fallo "No se ha podido aplicar la configuracion de Handy"
    fi
fi

# =====================================================================
#  Fase 6: Lector de voz (Supertonic + Kokoro)
# =====================================================================

paso "[6/7] Lector de voz (Supertonic + Kokoro, ~1,1 GB entre modelos y entorno Python)"

LECTOR_PY="$LECTOR_DIR/.venv/bin/python"
LECTOR_DESKTOP="$HOME/.config/autostart/lector-voz.desktop"
# Modelos de spaCy (analisis gramatical del traductor): wheels de GitHub, no van en requirements.txt
SPACY_EN_URL="https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"
SPACY_ES_URL="https://github.com/explosion/spacy-models/releases/download/es_core_news_sm-3.8.0/es_core_news_sm-3.8.0-py3-none-any.whl"
# Modelo de traduccion por defecto (spec 24): lo baja el propio traductor.py del lector
TRADUCTOR_DIR="$BASE_DIR/traductor/nllb-600m"

if [ "$SIN_LECTOR" -eq 1 ]; then
    ok "Omitido: --sin-lector (no se instala el lector de voz ni el panel)"
elif [ "$SIMULAR" -eq 1 ]; then
    simula "pararia el lector si esta en marcha y copiaria lector/*.py y requirements.txt a $LECTOR_DIR"
    simula "copiaria config/lector.json solo si no existe ya en $LECTOR_DIR"
    if UV_SIM=$(buscar_uv); then ok "uv disponible ($UV_SIM)"
    else simula "instalaria uv: curl -LsSf https://astral.sh/uv/install.sh | sh"; fi
    if [ -x "$LECTOR_PY" ]; then ok "Entorno Python 3.12 ya creado"
    else simula "crearia el entorno: uv venv -p 3.12 $LECTOR_DIR/.venv"; fi
    simula "instalaria las dependencias: uv pip install -p <python del entorno> -r requirements.txt"
    simula "instalaria los modelos de spaCy en_core_web_sm y es_core_news_sm (~25 MB cada uno) con uv pip install y sus URLs de github.com"
    if [ -f "$TRADUCTOR_DIR/model.bin" ]; then
        ok "Modelo de traduccion NLLB 600M ya presente"
    else
        simula "descargaria el modelo de traduccion NLLB 600M (~630 MB) a $TRADUCTOR_DIR"
    fi
    simula "instalaria el lanzador de los modos del asistente: uv pip install -e $LECTOR_DIR -> $LECTOR_DIR/.venv/bin/asistente-modo"
    simula "copiaria config/modos.json y prompts/*.md a $BASE_DIR (si difieren, deja una copia .bak)"
    for entrada in "${LECTOR_ARCHIVOS[@]}"; do
        IFS=: read -r lnom lbytes lsha <<< "$entrada"
        if verificar_archivo "$LECTOR_DIR/modelo/$lnom" "$lbytes" "$lsha"; then
            ok "$lnom ya presente y verificado (sha256 y tamano)"
        else
            simula "descargaria $lnom ($lbytes bytes) de github.com; verifica sha256 y tamano"
        fi
    done
    simula "descargaria el modelo Supertonic 3 (~400 MB, sha256) a $LECTOR_DIR/modelo/supertonic"
    simula "crearia el autoarranque: $LECTOR_DESKTOP"
    simula "arrancaria el lector en segundo plano"
else
    # 2. Parar el lector si esta en marcha
    if lector_en_marcha; then
        pkill -f "$LECTOR_DIR/lector.py" 2>/dev/null
        sleep 1
        ok "Lector en marcha parado (se reiniciara al terminar)"
    fi

    # 3. Copiar archivos (la config solo si no existe: se conservan los cambios del usuario)
    LECTOR_COPIA_OK=0
    if mkdir -p "$LECTOR_DIR/modelo" \
        && cp -f "$REPO_ROOT"/lector/*.py "$REPO_ROOT/lector/requirements.txt" "$REPO_ROOT/lector/pyproject.toml" "$LECTOR_DIR/" \
        && copiar_modos "$BASE_DIR"; then
        LECTOR_COPIA_OK=1
        if [ ! -f "$LECTOR_DIR/lector.json" ]; then
            cp "$REPO_ROOT/config/lector.json" "$LECTOR_DIR/lector.json" && ok "Config del lector creada (lector.json)"
        else
            ok "Config del lector conservada (ya existia lector.json)"
        fi
        ok "Archivos del lector copiados a $LECTOR_DIR"
    else
        fallo "No se han podido copiar los archivos del lector a $LECTOR_DIR"
    fi

    # 4. uv + entorno Python 3.12 (kokoro-onnx exige Python < 3.14)
    LECTOR_VENV_OK=0
    if [ "$LECTOR_COPIA_OK" -eq 1 ]; then
        UV=""
        if ! UV=$(buscar_uv); then
            printf '  Instalando uv...\n'
            curl -LsSf https://astral.sh/uv/install.sh | sh
            UV=$(buscar_uv) || UV=""
        fi
        if [ -z "$UV" ]; then
            fallo "No se encuentra uv (instalalo con: curl -LsSf https://astral.sh/uv/install.sh | sh) y repite el instalador"
        else
            ok "uv disponible ($UV)"
            if [ ! -x "$LECTOR_PY" ]; then
                printf '  Creando el entorno Python 3.12 (puede descargar Python)...\n'
                "$UV" venv -p 3.12 "$LECTOR_DIR/.venv"
            fi
            if [ -x "$LECTOR_PY" ]; then
                printf '  Instalando dependencias del lector...\n'
                if "$UV" pip install -p "$LECTOR_PY" -r "$LECTOR_DIR/requirements.txt"; then
                    ok "Entorno Python del lector listo"
                    LECTOR_VENV_OK=1
                    # Modelos de spaCy (analisis gramatical del traductor): wheels de GitHub
                    printf '  Instalando los modelos de spaCy (analisis gramatical, ~25 MB cada uno)...\n'
                    if "$UV" pip install -p "$LECTOR_PY" "$SPACY_EN_URL" "$SPACY_ES_URL"; then
                        ok "Modelos de spaCy instalados (en_core_web_sm y es_core_news_sm)"
                    else
                        aviso "No se han podido instalar los modelos de spaCy: la traduccion funciona, pero el analisis de la frase no estara disponible hasta repetir el instalador"
                    fi
                    instalar_lanzador_modo
                else
                    fallo "No se han podido instalar las dependencias del lector"
                fi
            else
                fallo "No se ha podido crear el entorno Python 3.12 del lector"
            fi
        fi
    fi

    # 5. Modelo (2 archivos) con sha256 y tamano
    LECTOR_MODELO_OK=0
    if [ "$LECTOR_COPIA_OK" -eq 1 ]; then
        LECTOR_MODELO_OK=1
        for entrada in "${LECTOR_ARCHIVOS[@]}"; do
            IFS=: read -r lnom lbytes lsha <<< "$entrada"
            destino="$LECTOR_DIR/modelo/$lnom"
            if verificar_archivo "$destino" "$lbytes" "$lsha"; then
                ok "$lnom ya presente y verificado (sha256 y tamano)"
                continue
            fi
            if [ -f "$destino" ]; then
                aviso "$lnom no coincide (sha256 o tamano): se descarga de nuevo"
                rm -f "$destino"
            fi
            printf '  Descargando %s...\n' "$lnom"
            if curl -L --fail --retry 3 -o "$destino" "$LECTOR_URL_BASE/$lnom" && verificar_archivo "$destino" "$lbytes" "$lsha"; then
                ok "$lnom descargado y verificado"
            else
                rm -f "$destino"
                fallo "No se ha podido descargar $lnom (repite el instalador con conexion)"
                LECTOR_MODELO_OK=0
            fi
        done
    fi

    # 5b. Supertonic 3 (voz por defecto, CPU): modelo ~400 MB con sha256, lo hace el propio script del lector
    if [ "$LECTOR_VENV_OK" -eq 1 ]; then
        printf '  Descargando el modelo Supertonic 3 (~400 MB)...\n'
        if "$LECTOR_PY" -I "$LECTOR_DIR/tts_supertonic.py" --descargar "$LECTOR_DIR/modelo/supertonic"; then
            ok "Modelo Supertonic descargado y verificado"
        else
            fallo "No se ha podido descargar el modelo Supertonic (repite el instalador con conexion)"
            LECTOR_MODELO_OK=0
        fi
    fi

    # 5c. Modelo de traduccion NLLB 200 600M (~630 MB, CPU): lo baja el propio traductor.py
    if [ "$LECTOR_VENV_OK" -eq 1 ]; then
        if [ -f "$TRADUCTOR_DIR/model.bin" ]; then
            ok "Modelo de traduccion NLLB 600M ya presente"
        else
            printf '  Descargando el modelo de traduccion NLLB 600M (~630 MB)...\n'
            if "$LECTOR_PY" -I "$LECTOR_DIR/traductor.py" --descargar nllb-600m "$TRADUCTOR_DIR" \
                && [ -f "$TRADUCTOR_DIR/model.bin" ]; then
                ok "Modelo de traduccion NLLB 600M descargado"
            else
                aviso "No se ha podido descargar el modelo de traduccion NLLB 600M: el panel puede descargarlo despues desde la pestaña Traductor"
            fi
        fi
    fi

    # 6. Autoarranque
    LECTOR_AUTO_OK=0
    if [ "$LECTOR_VENV_OK" -eq 1 ]; then
        if mkdir -p "$HOME/.config/autostart" && cat > "$LECTOR_DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=Lector de voz
Comment=Lector de voz local (Supertonic)
Exec=$LECTOR_PY $LECTOR_DIR/lector.py
Path=$LECTOR_DIR
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
        then
            LECTOR_AUTO_OK=1
            ok "Autoarranque creado ($LECTOR_DESKTOP)"
        else
            fallo "No se ha podido crear el autoarranque del lector"
        fi
    fi

    # 8. Dependencias del sistema (aviso, no bloquea)
    if ! ldconfig -p 2>/dev/null | grep -q libportaudio; then
        aviso "Falta libportaudio2 (el lector no podra sonar). Instalala con: sudo apt install libportaudio2"
    fi
    if ! command -v xclip >/dev/null 2>&1 && ! command -v xsel >/dev/null 2>&1 && ! command -v wl-paste >/dev/null 2>&1; then
        aviso "Falta xclip, xsel o wl-paste (el lector no podra leer el portapapeles). Instala uno con: sudo apt install xclip"
    fi
    if [ "${XDG_SESSION_TYPE:-}" = "wayland" ]; then
        aviso "Sesion Wayland: los atajos globales del lector solo funcionan en X11. Entra con una sesion Xorg (o asigna un atajo del sistema que ejecute: $LECTOR_PY $LECTOR_DIR/lector.py --probar)"
    fi

    # 7. Arrancarlo en segundo plano
    if [ "$LECTOR_AUTO_OK" -eq 1 ] && [ "$LECTOR_MODELO_OK" -eq 1 ]; then
        LECTOR_REINICIADO=1
        nohup setsid "$LECTOR_PY" "$LECTOR_DIR/lector.py" >/dev/null 2>&1 &
        sleep 6
        if lector_en_marcha; then
            ok "Lector en marcha (atajo Ctrl+Alt+R)"
        else
            aviso "El lector no parece estar en marcha: mira $LECTOR_DIR/lector.log"
        fi
    fi
fi

# =====================================================================
#  Fase 7: Panel de voz (Piper + bandeja)
# =====================================================================

paso "[7/7] Panel de voz (Piper, voz es_ES-davefx-medium ~63 MB)"

PANEL_PY="$LECTOR_DIR/.venv/bin/python"
PANEL_DESKTOP="$HOME/.config/autostart/panel-voz.desktop"
PANEL_MENU="$HOME/.local/share/applications/panel-voz.desktop"
ESTADO_JSON="$BASE_DIR/estado.json"

if [ "$SIN_LECTOR" -eq 1 ]; then
    ok "Omitido: --sin-lector (no se instalan el lector ni el panel de voz)"
elif [ "$SIMULAR" -eq 1 ]; then
    simula "pararia el panel si esta en marcha y copiaria panel/*.py a $PANEL_DIR"
    simula "copiaria config/panel.json a $PANEL_CONFIG_DIR/panel.json solo si no existe"
    if [ -x "$PANEL_PY" ]; then
        simula "instalaria en el entorno del lector: piper-tts>=1.8,<2 y pystray>=0.19,<1"
    else
        aviso "No existe el entorno Python del lector ($LECTOR_DIR/.venv): la fase 6 debe ejecutarse antes"
    fi
    if voz_piper_instalada "$VOZ_PIPER_DEFECTO"; then
        ok "Voz $VOZ_PIPER_DEFECTO ya instalada"
    else
        simula "descargaria la voz $VOZ_PIPER_DEFECTO a $VOCES_PIPER_DIR (huggingface.co)"
    fi
    simula "crearia/reemplazaria el autoarranque: $PANEL_DESKTOP"
    simula "crearia/reemplazaria el lanzador del menu de aplicaciones: $PANEL_MENU"
    simula "borraria el autoarranque del lector: $LECTOR_DESKTOP"
    simula "arrancaria el panel en segundo plano"
else
    # 1. Parar el panel si esta en marcha
    if panel_en_marcha; then
        pkill -f "$PANEL_DIR/panel.py" 2>/dev/null
        sleep 1
        ok "Panel en marcha parado (se reiniciara al terminar)"
    fi

    # 2. Copiar panel/*.py y config/panel.json
    if mkdir -p "$PANEL_DIR" "$PANEL_CONFIG_DIR" \
        && cp -f "$REPO_ROOT"/panel/*.py "$PANEL_DIR/" \
        && { [ -f "$PANEL_CONFIG_DIR/panel.json" ] || cp "$REPO_ROOT/config/panel.json" "$PANEL_CONFIG_DIR/panel.json"; }; then
        ok "Archivos del panel copiados a $PANEL_DIR"
    else
        fallo "No se han podido copiar los archivos del panel a $PANEL_DIR"
    fi

    # 3. Dependencias en el entorno del lector (piper-tts ya venia en requirements.txt)
    PANEL_VENV_OK=0
    if [ ! -x "$PANEL_PY" ]; then
        fallo "No existe el entorno Python del lector ($LECTOR_DIR/.venv): ejecuta antes la fase 6 y repite"
    else
        UV_PANEL=""
        if ! UV_PANEL=$(buscar_uv); then
            printf '  Instalando uv...\n'
            curl -LsSf https://astral.sh/uv/install.sh | sh
            UV_PANEL=$(buscar_uv) || UV_PANEL=""
        fi
        if [ -z "$UV_PANEL" ]; then
            fallo "No se encuentra uv (instalalo con: curl -LsSf https://astral.sh/uv/install.sh | sh) y repite el instalador"
        else
            printf '  Instalando dependencias del panel (piper-tts y pystray)...\n'
            if "$UV_PANEL" pip install -p "$PANEL_PY" "piper-tts>=1.8,<2" "pystray>=0.19,<1"; then
                ok "Dependencias del panel instaladas en el entorno del lector"
                PANEL_VENV_OK=1
            else
                fallo "No se han podido instalar piper-tts y pystray en el entorno del lector"
            fi
        fi
    fi

    # 4. Voz por defecto: solo si falta el .onnx o el .onnx.json
    if voz_piper_instalada "$VOZ_PIPER_DEFECTO"; then
        ok "Voz $VOZ_PIPER_DEFECTO ya instalada"
    elif [ -x "$PANEL_PY" ]; then
        mkdir -p "$VOCES_PIPER_DIR"
        printf '  Descargando la voz %s (huggingface.co)...\n' "$VOZ_PIPER_DEFECTO"
        if "$PANEL_PY" -m piper.download_voices --download-dir "$VOCES_PIPER_DIR" "$VOZ_PIPER_DEFECTO" \
            && voz_piper_instalada "$VOZ_PIPER_DEFECTO"; then
            ok "Voz $VOZ_PIPER_DEFECTO instalada"
        else
            aviso "No se ha podido descargar la voz $VOZ_PIPER_DEFECTO (sin conexion a huggingface.co): el panel arrancara igualmente y podras instalarla desde 'Instalar voces...'"
        fi
    else
        aviso "No se ha podido descargar la voz $VOZ_PIPER_DEFECTO: falta el entorno del lector"
    fi

    # 5. estado.json inicial (plug and play: el lector arranca encendido con la voz basica)
    if [ ! -f "$ESTADO_JSON" ]; then
        if mkdir -p "$BASE_DIR" \
            && printf '{"lector": true, "actualizado": %s}\n' "$(date +%s)" > "$ESTADO_JSON"; then
            ok "Estado inicial creado (estado.json: lector encendido)"
        else
            aviso "No se ha podido crear estado.json"
        fi
    else
        ok "Estado del panel conservado (ya existia estado.json)"
    fi

    # 6. Autoarranque del panel + retirada del autoarranque del lector
    if [ "$PANEL_VENV_OK" -eq 1 ]; then
        if mkdir -p "$HOME/.config/autostart" && cat > "$PANEL_DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=Panel de voz
Comment=Panel de voz local (lector, idioma y voz)
Exec=$PANEL_PY $PANEL_DIR/panel.py
Path=$PANEL_DIR
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
        then
            ok "Autoarranque del panel creado ($PANEL_DESKTOP)"
            # Lanzador del menu de aplicaciones: para volver a abrir el panel si se cierra desde la bandeja
            if mkdir -p "$(dirname "$PANEL_MENU")" && grep -v '^X-GNOME-Autostart' "$PANEL_DESKTOP" > "$PANEL_MENU"; then
                ok "Lanzador creado: busca 'Panel de voz' en el menu de aplicaciones"
            else
                aviso "No se ha podido crear el lanzador del menu de aplicaciones"
            fi
            if [ -f "$LECTOR_DESKTOP" ]; then
                rm -f "$LECTOR_DESKTOP"
                ok "Autoarranque del lector retirado (ahora lo gestiona el panel)"
            fi
        else
            fallo "No se ha podido crear el autoarranque del panel"
        fi
    fi

    # 7. Arrancarlo en segundo plano (tkinter necesita sesion grafica)
    if [ "$PANEL_VENV_OK" -eq 1 ] && [ -f "$PANEL_DESKTOP" ]; then
        PANEL_REINICIADO=1
        nohup setsid "$PANEL_PY" "$PANEL_DIR/panel.py" >/dev/null 2>&1 &
        sleep 5
        if panel_en_marcha; then
            ok "Panel en marcha (Ctrl+Alt+P abre/cierra la ventana)"
        else
            aviso "El panel no parece estar en marcha: mira $PANEL_DIR/panel.log"
        fi
    fi
fi

# =====================================================================
#  Verificacion y resumen final
# =====================================================================

printf '\n%s========================= RESUMEN =========================%s\n' "$C_CYAN" "$C_RESET"
[ "$SIMULAR" -eq 1 ] && printf '%s (simulacion: este es el estado actual y lo que haria)%s\n' "$C_CYAN" "$C_RESET"

# Handy
if HANDY_EXE=$(handy_ejecutable); then
    VER_FIN="$(handy_version 2>/dev/null | head -1)"
    if [ -n "$VER_FIN" ]; then
        dato "Handy" "$VER_FIN  ($HANDY_EXE)"
    else
        dato "Handy" "instalado  ($HANDY_EXE)"
    fi
else
    dato "Handy" "no instalado"
fi

# Modelo de dictado
if verificar_dictado; then
    dato "Modelo de dictado" "$(basename "$DICT_FILE") presente ($DICT_BYTES bytes, sha256 correcto)"
elif [ -f "$DICT_FILE" ]; then
    dato "Modelo de dictado" "presente pero NO coincide"
else
    dato "Modelo de dictado" "no descargado ($(basename "$DICT_FILE"))"
fi

# Ollama / IA
if [ "$SOLO_DICTADO" -eq 1 ]; then
    dato "IA / Ollama" "solo dictado (no requerido)"
elif probar_ollama; then
    dato "Ollama" "servidor en marcha (http://127.0.0.1:11434)"
    MODELOS_FIN="$(obtener_modelos_ollama 2>/dev/null || true)"
    for modelo in "${MODELOS_ASISTENTE[@]}"; do
        if tiene_modelo "$MODELOS_FIN" "$modelo"; then dato "Modelo $modelo" "presente"
        else dato "Modelo $modelo" "AUSENTE"; fi
    done
else
    dato "Ollama" "instalado pero el servidor no responde"
fi

# Configuracion
if [ "$SIMULAR" -eq 1 ]; then
    dato "Settings" "sin tocar ($CFG)"
elif [ "$MERGE_OK" -eq 1 ]; then
    dato "Settings" "aplicado en $CFG"
    dato "Camino" "$CAMINO"
else
    dato "Settings" "NO aplicado"
fi

# Lector de voz
if [ "$SIN_LECTOR" -eq 1 ]; then
    dato "Lector de voz" "omitido (--sin-lector)"
else
    LECTOR_MODELO_FIN="no"
    LECTOR_ARCHIVOS_OK=1
    for entrada in "${LECTOR_ARCHIVOS[@]}"; do
        IFS=: read -r lnom lbytes lsha <<< "$entrada"
        verificar_archivo "$LECTOR_DIR/modelo/$lnom" "$lbytes" "$lsha" || LECTOR_ARCHIVOS_OK=0
    done
    [ "$LECTOR_ARCHIVOS_OK" -eq 1 ] && LECTOR_MODELO_FIN="si"
    LECTOR_AUTO_FIN="no"
    [ -f "$HOME/.config/autostart/lector-voz.desktop" ] && LECTOR_AUTO_FIN="si"
    dato "Lector de voz" "modelo verificado: $LECTOR_MODELO_FIN | autoarranque: $LECTOR_AUTO_FIN"
fi

# Panel de voz
if [ "$SIN_LECTOR" -eq 1 ]; then
    dato "Panel de voz" "omitido (--sin-lector)"
else
    PANEL_VOZ_FIN="no"
    voz_piper_instalada "$VOZ_PIPER_DEFECTO" && PANEL_VOZ_FIN="si"
    PANEL_AUTO_FIN="no"
    [ -f "$PANEL_DESKTOP" ] && PANEL_AUTO_FIN="si"
    PANEL_MARCHA_FIN="no"
    panel_en_marcha && PANEL_MARCHA_FIN="si"
    dato "Panel de voz" "panel en marcha: $PANEL_MARCHA_FIN | voz $VOZ_PIPER_DEFECTO instalada: $PANEL_VOZ_FIN | autoarranque: $PANEL_AUTO_FIN"
fi

dato "Fallos" "$FALLOS"
dato "Avisos" "$AVISOS"

printf '\n%sSiguientes pasos:%s\n' "$C_CYAN" "$C_RESET"
printf ' 1. Abre Handy y elige tu microfono en Ajustes.\n'
printf ' 2. El panel de voz arranca con la sesion: Ctrl+Alt+P abre/cierra su ventana (o usa el icono de la bandeja).\n'
printf ' 3. El lector se ENCIENDE desde el panel (interruptor Lector); al instalar queda apagado.\n'
printf ' 4. Prueba los atajos: Ctrl+Alt+Espacio (dictado), Ctrl+Shift+Espacio (asistente) y Ctrl+Alt+R (lee el portapapeles).\n'
printf ' 5. Para cambiar de modelo de dictado: Handy -> Ajustes -> Modelos. El resto: seccion Configuracion del README.\n'

# Lo que cerro el instalador se reabre al salir (trap EXIT); si no cerro Handy, ofrecer abrirlo (salvo --simular, --no-abrir o --si)
if [ "$SIMULAR" -eq 0 ] && [ "$NO_ABRIR" -eq 0 ] && [ "$SI" -eq 0 ] && [ "$HANDY_CERRADO_POR_MI" -eq 0 ]; then
    printf '\n%sPulsa INTRO para abrir Handy ahora (o Ctrl+C para terminar).%s\n' "$C_VERDE" "$C_RESET"
    read -r _ || true
    if HANDY_EXE=$(handy_ejecutable); then
        setsid "$HANDY_EXE" >/dev/null 2>&1 &
    else
        printf 'No se ha encontrado el ejecutable de Handy para abrirlo.\n'
    fi
fi

printf '\n'
if [ "$FALLOS" -gt 0 ] && [ "$SIMULAR" -eq 0 ] && [ "$REINTENTO" -eq 0 ] && [ "$SI" -eq 0 ] && es_interactivo; then
    preguntar "Ha habido $FALLOS fallo(s). Reintento solo lo que ha fallado?" sn s
    if [ "$PREGUNTA_RESP" = "s" ]; then
        ARGS_RE=(--accion actualizar --si --cerrar --reintento --no-abrir --modelos "$MODELOS")
        [ -n "$ASISTENTE_FORZADO" ] && ARGS_RE+=(--modelo "$ASISTENTE_FORZADO")
        [ "$SIN_LECTOR" -eq 1 ] && ARGS_RE+=(--sin-lector)
        [ "$SOLO_DICTADO" -eq 1 ] && ARGS_RE+=(--solo-dictado)
        # Sin exec: este proceso sigue vivo para reabrir al salir lo que cerro
        bash "$SCRIPT_DIR/install.sh" "${ARGS_RE[@]}"
        exit $?
    fi
fi
if [ "$FALLOS" -gt 0 ]; then
    printf '%sTerminado con %s fallo(s). Revisa los mensajes de arriba.%s\n' "$C_ROJO" "$FALLOS" "$C_RESET"
    exit 1
fi
if [ "$SIMULAR" -eq 1 ]; then
    printf '%sSimulacion terminada. No se ha modificado nada.%s\n' "$C_CYAN" "$C_RESET"
else
    printf '%sInstalacion terminada.%s\n' "$C_VERDE" "$C_RESET"
fi
exit 0
