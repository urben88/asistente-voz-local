# Flujos del instalador (spec 23): estado previo, preguntas, cierre de programas, copia de seguridad,
# reinstalar limpio y desinstalar. Se carga con "." desde install.ps1 y desde scripts/pruebas-instalador.ps1.
# Estilo del repo: espanol sin tildes. Solo ASCII (PowerShell 5.1 lee el fichero como ANSI).
#
# Variables que lee del script que lo carga (si no existen valen $null = falso/vacio):
#   $Si (desatendido), $Simular, $Cerrar, $Accion, $fallos (lista de fallos), $avisos (contador)

# --- Salida: si el script que carga esto ya define Mostrar-*, se usan las suyas ---
if (-not (Get-Command Mostrar-Ok -ErrorAction SilentlyContinue)) {
    function Mostrar-Ok { param([string]$Texto) Write-Host ("  OK     " + $Texto) -ForegroundColor Green }
    function Mostrar-Aviso { param([string]$Texto) Write-Host ("  AVISO  " + $Texto) -ForegroundColor Yellow }
    function Mostrar-Fallo { param([string]$Texto) Write-Host ("  FALLO  " + $Texto) -ForegroundColor Red }
    function Mostrar-Simulacion { param([string]$Texto) Write-Host ("  SIMULA " + $Texto) -ForegroundColor Cyan }
    function Mostrar-Paso { param([string]$Texto) Write-Host ""; Write-Host $Texto -ForegroundColor Yellow }
    function Mostrar-Dato { param([string]$Etiqueta, [string]$Valor, [string]$Color = "Gray") Write-Host ("  " + $Etiqueta.PadRight(18) + ": " + $Valor) -ForegroundColor $Color }
}

# =====================================================================
#  Preguntas (una sola funcion para todo el instalador)
# =====================================================================

# Hay teclado interactivo? (con la entrada redirigida, KeyAvailable lanza excepcion)
function Probar-Interactivo {
    try { $null = [Console]::KeyAvailable; return $true } catch { return $false }
}

# Devuelve el caracter pulsado o $null si no hay tecla
function Leer-Tecla {
    if ([Console]::KeyAvailable) { return [Console]::ReadKey($true) }
    return $null
}

# Pregunta de una tecla. Devuelve la opcion elegida en minuscula.
#   -Opciones   teclas validas (por defecto s/n)
#   -Defecto    la que se usa con Intro, con -Si, sin teclado o al agotar el tiempo
#   -TimeoutSeg 20 s; 0 = sin limite. Las preguntas -Destructiva NO tienen limite y su defecto es siempre "n".
function Preguntar {
    param(
        [string]$Texto,
        [string[]]$Opciones = @("s", "n"),
        [string]$Defecto = "s",
        [int]$TimeoutSeg = 20,
        [switch]$Destructiva
    )
    if ($Destructiva) { $TimeoutSeg = 0; $Defecto = "n"; $Opciones = @("s", "n") }
    $Defecto = $Defecto.ToLower()
    $teclas = @()
    foreach ($o in $Opciones) {
        if ($o.ToLower() -eq $Defecto) { $teclas += $o.ToUpper() } else { $teclas += $o.ToLower() }
    }
    $listado = "[" + ($teclas -join "/") + "]"
    $sinTeclado = (-not (Probar-Interactivo))
    if ($Si -or $Simular -or $sinTeclado) {
        $motivo = "sin teclado"
        if ($Simular) { $motivo = "simulacion" }
        if ($Si) { $motivo = "-Si" }
        Write-Host ("  " + $Texto + " " + $listado + " -> " + $Defecto + " (" + $motivo + ")") -ForegroundColor Cyan
        return $Defecto
    }
    $limiteTxt = ""
    if ($TimeoutSeg -gt 0) { $limiteTxt = " (" + $TimeoutSeg + " s sin responder = " + $Defecto + ")" }
    Write-Host ("  " + $Texto + " " + $listado + $limiteTxt + ": ") -NoNewline -ForegroundColor Cyan
    $respuesta = ""
    $limite = $null
    if ($TimeoutSeg -gt 0) { $limite = (Get-Date).AddSeconds($TimeoutSeg) }
    while ($true) {
        if ($null -ne $limite -and (Get-Date) -ge $limite) { break }
        $tecla = Leer-Tecla
        if ($null -eq $tecla) { Start-Sleep -Milliseconds 100; continue }
        $c = ([string]$tecla.KeyChar).ToLower()
        if ($tecla.Key -eq "Enter") { break }
        if ($Opciones -contains $c) { $respuesta = $c; break }
    }
    if ($respuesta -eq "") { $respuesta = $Defecto }
    Write-Host $respuesta
    return $respuesta
}

# Confirmacion de una accion que borra o cambia cosas del usuario.
# Sin -Si pregunta (sin limite, defecto "n"). Con -Si solo sigue si se dio -Accion explicita (o el interruptor -Explicito).
function Confirmar-Destructivo {
    param([string]$Texto, [bool]$Explicito = $false)
    if ($Si) {
        if ($Explicito) {
            Write-Host ("  " + $Texto + " -> s (-Si con opcion explicita)") -ForegroundColor Cyan
            return $true
        }
        Write-Host ("  " + $Texto + " -> n (-Si sin opcion explicita: no se hace)") -ForegroundColor Cyan
        return $false
    }
    return ((Preguntar -Texto $Texto -Destructiva) -eq "s")
}

# =====================================================================
#  Rutas del proyecto (se leen del entorno en cada llamada)
# =====================================================================

function Obtener-Rutas {
    $la = [string]$env:LOCALAPPDATA
    $ap = [string]$env:APPDATA
    $base = Join-Path $la "asistente-voz-local"
    $lector = Join-Path $base "lector"
    $inicio = Join-Path $ap "Microsoft\Windows\Start Menu\Programs\Startup"
    return @{
        LocalAppData = $la
        Base         = $base
        Lector       = $lector
        Panel        = (Join-Path $base "panel")
        Venv         = (Join-Path $lector ".venv")
        Python       = (Join-Path $lector ".venv\Scripts\python.exe")
        Lanzador     = (Join-Path $lector ".venv\Scripts\asistente-modo.exe")
        ModeloDir    = (Join-Path $lector "modelo")
        VocesPiper   = (Join-Path $lector "voces\piper")
        LectorJson   = (Join-Path $lector "lector.json")
        EstadoJson   = (Join-Path $base "estado.json")
        PanelJson    = (Join-Path $base "config\panel.json")
        ModosJson    = (Join-Path $base "config\modos.json")
        Prompts      = (Join-Path $base "prompts")
        Inicio       = $inicio
        LectorLnk    = (Join-Path $inicio "Lector de voz.lnk")
        PanelLnk     = (Join-Path $inicio "Panel de voz.lnk")
        MenuLnk      = (Join-Path $ap "Microsoft\Windows\Start Menu\Programs\Panel de voz.lnk")
        HandyCfg     = (Join-Path $ap "com.pais.handy")
    }
}

# Los .py de lector y panel pueden estar en uso por pythonw: se buscan por linea de comandos
function Buscar-ProcesosProyecto {
    param([string]$Clave, [string]$Dir)
    if ([string]::IsNullOrEmpty($Dir)) { return @() }
    return @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.CommandLine -and $_.CommandLine.Contains($Clave) -and
        $_.CommandLine.IndexOf($Dir, [System.StringComparison]::OrdinalIgnoreCase) -ge 0
    })
}

# Comprueba un fichero del modelo del lector (tamano + sha256)
function Verificar-ArchivoLector {
    param([string]$Ruta, [long]$Bytes, [string]$Sha)
    if (-not (Test-Path $Ruta)) { return $false }
    if ((Get-Item $Ruta).Length -ne $Bytes) { return $false }
    return ((Get-FileHash $Ruta -Algorithm SHA256).Hash.ToLower() -eq $Sha)
}

# =====================================================================
#  Estado previo (S1)
# =====================================================================

function Obtener-Estado {
    param(
        $Rutas, $ArchivosLector, [string]$VozPiper = "es_ES-davefx-medium",
        # recomendado, calidad (estandar) y ligero: los mismos nombres que install.ps1
        [string[]]$ModelosIA = @("asistente-gemma4-e2b", "gemma4:e4b", "qwen3:4b-instruct"),
        # variantes del modelo de dictado que instala la fase 4 (nombre y tamano; mantener igual que alli)
        $Whisper = @(@{ Nombre = "ggml-large-v3-turbo-q8_0.bin"; Bytes = 874188075 }, @{ Nombre = "ggml-large-v3-turbo.bin"; Bytes = 1624555275 })
    )
    $e = [ordered]@{}
    $handyExe = ""
    foreach ($c in @((Join-Path $Rutas.LocalAppData "Handy\handy.exe"), (Join-Path $env:ProgramFiles "Handy\handy.exe"))) {
        if ($c -and (Test-Path $c)) { $handyExe = $c; break }
    }
    if ($handyExe -eq "") {
        $cmd = Get-Command handy -ErrorAction SilentlyContinue
        if ($cmd) { $handyExe = $cmd.Source }
    }
    $e.HandyExe = $handyExe
    $e.HandyVer = ""
    if ($handyExe -ne "") { try { $e.HandyVer = [string](Get-Item $handyExe).VersionInfo.ProductVersion } catch { $e.HandyVer = "" } }
    $oc = Get-Command ollama -ErrorAction SilentlyContinue
    $e.Ollama = ""
    if ($oc) { $e.Ollama = $oc.Source }
    $e.OllamaServidor = $false
    $e.Modelos = @()
    if ($e.Ollama -ne "") {
        $e.OllamaServidor = [bool](Probar-Ollama)
        if ($e.OllamaServidor) { $e.Modelos = @(Obtener-ModelosOllama) }
    }
    # Modelo del asistente: recomendado, o calidad (estandar + ligero), o solo ligero. $null = no se sabe (servidor apagado)
    $e.AsistenteOk = $null
    $e.AsistenteFalta = ""
    if ($e.OllamaServidor) {
        $rec = Tiene-Modelo -Lista $e.Modelos -Modelo $ModelosIA[0]
        $est = Tiene-Modelo -Lista $e.Modelos -Modelo $ModelosIA[1]
        $lig = Tiene-Modelo -Lista $e.Modelos -Modelo $ModelosIA[2]
        $e.AsistenteOk = ($rec -or ($est -and $lig) -or ($lig -and -not $est))
        if (-not $e.AsistenteOk) {
            if ($est -and -not $lig) { $e.AsistenteFalta = $ModelosIA[2] } else { $e.AsistenteFalta = $ModelosIA[0] }
        }
    }
    # Modelo de dictado (Whisper) en la carpeta de Handy: vale cualquiera de las dos variantes con su tamano
    $e.DictadoOk = $false
    $dirWhisper = Join-Path $Rutas.HandyCfg "models"
    foreach ($w in @($Whisper)) {
        $f = Join-Path $dirWhisper $w.Nombre
        if ((Test-Path -LiteralPath $f) -and ((Get-Item -LiteralPath $f).Length -eq $w.Bytes)) { $e.DictadoOk = $true }
    }
    $e.CodigoLector = (Test-Path (Join-Path $Rutas.Lector "lector.py"))
    $e.CodigoPanel = (Test-Path (Join-Path $Rutas.Panel "panel.py"))
    $e.Venv = (Test-Path $Rutas.Python)
    $e.Lanzador = (Test-Path $Rutas.Lanzador)
    $modeloOk = $true
    foreach ($a in @($ArchivosLector)) {
        if (-not (Verificar-ArchivoLector -Ruta (Join-Path $Rutas.ModeloDir $a.Nombre) -Bytes $a.Bytes -Sha $a.Sha)) { $modeloOk = $false }
    }
    $e.ModeloLector = $modeloOk
    $e.VozPiper = ((Test-Path (Join-Path $Rutas.VocesPiper ($VozPiper + ".onnx"))) -and (Test-Path (Join-Path $Rutas.VocesPiper ($VozPiper + ".onnx.json"))))
    $e.AutoPanel = (Test-Path $Rutas.PanelLnk)
    $e.AutoLector = (Test-Path $Rutas.LectorLnk)
    $ajustes = @()
    foreach ($par in @(@("lector.json", $Rutas.LectorJson), @("estado.json", $Rutas.EstadoJson), @("panel.json", $Rutas.PanelJson), @("modos.json", $Rutas.ModosJson))) {
        if (Test-Path $par[1]) { $ajustes += $par[0] }
    }
    if ((Test-Path $Rutas.Prompts) -and @(Get-ChildItem -Path $Rutas.Prompts -Filter "*.md" -File -ErrorAction SilentlyContinue).Count -gt 0) { $ajustes += "prompts" }
    $e.Ajustes = $ajustes
    $e.EnMarchaHandy = @(Get-Process handy -ErrorAction SilentlyContinue).Count
    $e.EnMarchaLector = @(Buscar-ProcesosProyecto -Clave "lector.py" -Dir $Rutas.Lector).Count
    $e.EnMarchaPanel = @(Buscar-ProcesosProyecto -Clave "panel.py" -Dir $Rutas.Panel).Count
    # Proyecto instalado = hay algo del lector o del panel en la carpeta de datos
    $e.ProyectoInstalado = ($e.CodigoLector -or $e.CodigoPanel -or $e.Venv -or $e.Lanzador)
    return $e
}

function Mostrar-Estado {
    param($E)
    function Linea { param([string]$Nombre, [bool]$Bien, [string]$Detalle = "")
        if ($Bien) { Mostrar-Dato $Nombre ("si " + $Detalle) "Green" } else { Mostrar-Dato $Nombre "no" "Yellow" }
    }
    Linea "Handy" ($E.HandyExe -ne "") ($E.HandyVer + " " + $E.HandyExe)
    Linea "Ollama" ($E.Ollama -ne "") ($E.Ollama)
    if ($E.Ollama -ne "") {
        if ($E.OllamaServidor) { Mostrar-Dato "  Servidor" ("en marcha, " + @($E.Modelos).Count + " modelo(s)") "Green" }
        else { Mostrar-Dato "  Servidor" "apagado (no se pueden listar los modelos)" "Yellow" }
    }
    if ($E.Ollama -ne "" -and $E.OllamaServidor) {
        Linea "Modelo asistente" ([bool]$E.AsistenteOk) "(Ollama)"
    }
    Linea "Modelo dictado" $E.DictadoOk "(Whisper, tamano correcto)"
    Linea "Lector (codigo)" $E.CodigoLector
    Linea "Entorno Python" $E.Venv
    Linea "Lanzador modos" $E.Lanzador
    Linea "Modelo del lector" $E.ModeloLector "(sha256 correcto)"
    Linea "Panel (codigo)" $E.CodigoPanel
    Linea "Voz Piper" $E.VozPiper
    Linea "Autoarranque panel" $E.AutoPanel
    if ($E.Ajustes.Count -gt 0) { Mostrar-Dato "Ajustes guardados" ($E.Ajustes -join ", ") "Green" } else { Mostrar-Dato "Ajustes guardados" "ninguno" "Gray" }
    $abiertos = @()
    if ($E.EnMarchaHandy -gt 0) { $abiertos += "Handy" }
    if ($E.EnMarchaLector -gt 0) { $abiertos += "lector" }
    if ($E.EnMarchaPanel -gt 0) { $abiertos += "panel" }
    if ($abiertos.Count -gt 0) { Mostrar-Dato "Abiertos ahora" ($abiertos -join ", ") "Yellow" } else { Mostrar-Dato "Abiertos ahora" "nada" "Gray" }
}

# Piezas que faltan o estan rotas (para reparar y para "Falta X. Lo instalo?")
function Obtener-Rotos {
    param($E, [bool]$ConLector = $true)
    $r = @()
    if ($E.HandyExe -eq "") { $r += "Handy" }
    if ($E.Ollama -eq "") { $r += "Ollama" }
    if ($E.Contains("AsistenteOk") -and $E.OllamaServidor -and -not $E.AsistenteOk) { $r += ("modelo del asistente en Ollama (" + $E.AsistenteFalta + ")") }
    if ($E.Contains("DictadoOk") -and -not $E.DictadoOk) { $r += "modelo de dictado (Whisper)" }
    if ($ConLector) {
        if (-not $E.CodigoLector) { $r += "codigo del lector" }
        if (-not $E.Venv) { $r += "entorno Python del lector" }
        if (-not $E.Lanzador) { $r += "lanzador de los modos del asistente" }
        if (-not $E.ModeloLector) { $r += "modelo del lector (falta o sha256 incorrecto)" }
        if (-not $E.CodigoPanel) { $r += "codigo del panel" }
        if (-not $E.VozPiper) { $r += "voz Piper del panel" }
        if (-not $E.AutoPanel) { $r += "autoarranque del panel" }
    }
    return $r
}

# =====================================================================
#  Programas abiertos (S7)
# =====================================================================

# Cierra con cortesia (ventana), espera y fuerza si hace falta. Pid = lista de ids.
function Cerrar-Procesos {
    param([int[]]$Ids, [int]$EsperaSeg = 5)
    foreach ($id in $Ids) {
        $p = Get-Process -Id $id -ErrorAction SilentlyContinue
        if ($p) { try { $null = $p.CloseMainWindow() } catch { } }
    }
    $limite = (Get-Date).AddSeconds($EsperaSeg)
    while ((Get-Date) -lt $limite) {
        $quedan = @($Ids | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
        if ($quedan.Count -eq 0) { return }
        Start-Sleep -Milliseconds 200
    }
    foreach ($id in $Ids) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }
}

# Mira Handy, lector y panel. Pregunta por cada uno abierto. Devuelve @{ Ok = bool; Cerrados = @("handy",...) }.
# Ok = $false si algo sigue abierto porque el usuario dijo que no (o -Si sin -Cerrar).
function Cerrar-ProgramasAbiertos {
    param($Rutas, [string[]]$Cuales = @("handy", "lector", "panel"))
    $res = @{ Ok = $true; Cerrados = @() }
    $mapa = @(
        @{ Clave = "handy"; Nombre = "Handy" },
        @{ Clave = "lector"; Nombre = "El lector de voz" },
        @{ Clave = "panel"; Nombre = "El panel de voz" }
    )
    foreach ($m in $mapa) {
        if ($Cuales -notcontains $m.Clave) { continue }
        $ids = @()
        if ($m.Clave -eq "handy") { $ids = @(Get-Process handy -ErrorAction SilentlyContinue | ForEach-Object { $_.Id }) }
        elseif ($m.Clave -eq "lector") { $ids = @(Buscar-ProcesosProyecto -Clave "lector.py" -Dir $Rutas.Lector | ForEach-Object { [int]$_.ProcessId }) }
        else { $ids = @(Buscar-ProcesosProyecto -Clave "panel.py" -Dir $Rutas.Panel | ForEach-Object { [int]$_.ProcessId }) }
        if ($ids.Count -eq 0) { continue }
        if ($Simular) {
            Mostrar-Simulacion ("preguntaria: " + $m.Nombre + " esta abierto. Lo cierro? (defecto: si)")
            continue
        }
        $cierra = $false
        if ($Si) {
            $cierra = [bool]$Cerrar
            if (-not $cierra) { Mostrar-Aviso ($m.Nombre + " esta abierto y no se cierra sin -Cerrar") }
        } else {
            $cierra = ((Preguntar -Texto ($m.Nombre + " esta abierto. Lo cierro?") -Defecto "s") -eq "s")
        }
        if ($cierra) {
            Cerrar-Procesos -Ids $ids
            Mostrar-Ok ($m.Nombre + " cerrado")
            $res.Cerrados += $m.Clave
        } else {
            $res.Ok = $false
        }
    }
    return $res
}

function Handy-EnMarcha { return (@(Get-Process handy -ErrorAction SilentlyContinue).Count -gt 0) }

# Vuelve a abrir lo que cerro el instalador (Handy, lector, panel). -Omitir*: ya lo reinicio una fase del instalador.
function Reabrir-Programas {
    param($Rutas, [string[]]$Cerrados, [string]$HandyExe = "", [bool]$OmitirLector = $false, [bool]$OmitirPanel = $false)
    $pyw = Join-Path $Rutas.Venv "Scripts\pythonw.exe"
    foreach ($c in @($Cerrados)) {
        try {
            if ($c -eq "handy") {
                if ($HandyExe -ne "" -and (Test-Path $HandyExe) -and -not (Handy-EnMarcha)) {
                    Start-Process $HandyExe -ErrorAction Stop
                    Write-Host "Handy reabierto (lo cerro el instalador)." -ForegroundColor Green
                }
            } elseif ($c -eq "lector" -and -not $OmitirLector) {
                $py = Join-Path $Rutas.Lector "lector.py"
                if ((Test-Path $pyw) -and (Test-Path $py) -and @(Buscar-ProcesosProyecto -Clave "lector.py" -Dir $Rutas.Lector).Count -eq 0) {
                    Start-Process $pyw -ArgumentList ('"' + $py + '"') -WorkingDirectory $Rutas.Lector -ErrorAction Stop
                    Write-Host "Lector reabierto (lo cerro el instalador)." -ForegroundColor Green
                }
            } elseif ($c -eq "panel" -and -not $OmitirPanel) {
                $py = Join-Path $Rutas.Panel "panel.py"
                if (@(Buscar-ProcesosProyecto -Clave "panel.py" -Dir $Rutas.Panel).Count -eq 0) {
                    if (Test-Path $Rutas.PanelLnk) {
                        Start-Process explorer.exe -ArgumentList ('"' + $Rutas.PanelLnk + '"') -ErrorAction Stop
                        Write-Host "Panel reabierto (lo cerro el instalador)." -ForegroundColor Green
                    } elseif ((Test-Path $pyw) -and (Test-Path $py)) {
                        Start-Process $pyw -ArgumentList ('"' + $py + '"') -WorkingDirectory $Rutas.Panel -ErrorAction Stop
                        Write-Host "Panel reabierto (lo cerro el instalador)." -ForegroundColor Green
                    }
                }
            }
        } catch {
            Write-Host ("  No se ha podido reabrir " + $c + ": " + $_.Exception.Message) -ForegroundColor Yellow
        }
    }
}

# =====================================================================
#  Borrado seguro (S5, S6)
# =====================================================================

# Una ruta es borrable solo si esta DENTRO de <LOCALAPPDATA>\asistente-voz-local (o es esa carpeta con -PermitirBase)
function Es-RutaProyecto {
    param([string]$Ruta, $Rutas, [switch]$PermitirBase)
    if ([string]::IsNullOrWhiteSpace($Ruta) -or [string]::IsNullOrWhiteSpace($Rutas.LocalAppData)) { return $false }
    try {
        $full = [IO.Path]::GetFullPath($Ruta).TrimEnd('\')
        $base = [IO.Path]::GetFullPath($Rutas.Base).TrimEnd('\')
        $la = [IO.Path]::GetFullPath($Rutas.LocalAppData).TrimEnd('\')
    } catch { return $false }
    if ((Split-Path -Leaf $base) -ne "asistente-voz-local") { return $false }
    if ((Split-Path -Parent $base).TrimEnd('\') -ne $la) { return $false }
    if ($la.Length -le 3) { return $false }
    if ($full -ne $base -and -not $full.StartsWith($base + "\", [System.StringComparison]::OrdinalIgnoreCase)) { return $false }
    # Ningun tramo existente entre la carpeta de datos y la ruta (ambos incluidos) puede ser un enlace (junction/symlink)
    if (Tiene-Enlace -Ruta $full -Base $base) { return $false }
    if ($full -eq $base) { return [bool]$PermitirBase }
    return $true
}

# $true si la carpeta base o algun tramo existente de Ruta hasta ella es un enlace (ReparsePoint)
function Tiene-Enlace {
    param([string]$Ruta, [string]$Base)
    $actual = $Base
    $tramos = @()
    if ($Ruta.Length -gt $Base.Length) { $tramos = @($Ruta.Substring($Base.Length).Trim('\').Split('\') | Where-Object { $_ -ne "" }) }
    while ($true) {
        if (Test-Path -LiteralPath $actual) {
            $it = Get-Item -LiteralPath $actual -Force -ErrorAction SilentlyContinue
            if ($it -and ($it.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $true }
        }
        if ($tramos.Count -eq 0) { break }
        $actual = Join-Path $actual $tramos[0]
        $tramos = @($tramos | Select-Object -Skip 1)
    }
    return $false
}

# Borra una carpeta/archivo del proyecto. Devuelve $true si ya no existe.
function Borrar-RutaProyecto {
    param([string]$Ruta, $Rutas, [switch]$PermitirBase)
    if (-not (Es-RutaProyecto -Ruta $Ruta -Rutas $Rutas -PermitirBase:$PermitirBase)) {
        Mostrar-Fallo ("Ruta fuera del proyecto o con un enlace (junction/symlink), no se borra: " + $Ruta)
        return $false
    }
    if (-not (Test-Path -LiteralPath $Ruta)) { return $true }
    $item = Get-Item -LiteralPath $Ruta -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        Mostrar-Fallo ("Es un enlace (junction/symlink), no se borra: " + $Ruta)
        return $false
    }
    try {
        Remove-Item -LiteralPath $Ruta -Recurse -Force -ErrorAction Stop
        return $true
    } catch {
        Mostrar-Fallo ("No se ha podido borrar " + $Ruta + ": " + $_.Exception.Message)
        return $false
    }
}

# Borra el contenido de una carpeta del proyecto salvo los nombres indicados
function Vaciar-CarpetaProyecto {
    param([string]$Dir, $Rutas, [string[]]$Conservar = @())
    if (-not (Es-RutaProyecto -Ruta $Dir -Rutas $Rutas)) { Mostrar-Fallo ("Ruta fuera del proyecto o con un enlace (junction/symlink), no se vacia: " + $Dir); return $false }
    if (-not (Test-Path -LiteralPath $Dir)) { return $true }
    $todo = $true
    foreach ($h in @(Get-ChildItem -LiteralPath $Dir -Force)) {
        if ($Conservar -contains $h.Name) { continue }
        if (-not (Borrar-RutaProyecto -Ruta $h.FullName -Rutas $Rutas)) { $todo = $false }
    }
    return $todo
}

# Accesos: solo los tres .lnk del proyecto (dos autoarranques y el lanzador del menu Inicio)
function Borrar-Acceso {
    param([string]$Lnk, $Rutas)
    if ([string]$Rutas.Inicio -eq "") { return }
    $propios = @([string]$Rutas.LectorLnk, [string]$Rutas.PanelLnk, [string]$Rutas.MenuLnk)
    if ($propios -notcontains $Lnk) { return }
    if (Test-Path -LiteralPath $Lnk) { Remove-Item -LiteralPath $Lnk -Force -ErrorAction SilentlyContinue }
}

# =====================================================================
#  Copia de seguridad de los ajustes (S5)
# =====================================================================

# Ajustes del usuario, con su ruta relativa dentro de la carpeta de datos
function Obtener-ListaAjustes {
    param($Rutas)
    $lista = @()
    foreach ($rel in @("lector\lector.json", "estado.json", "config\panel.json", "config\modos.json")) {
        if (Test-Path (Join-Path $Rutas.Base $rel)) { $lista += $rel }
    }
    if (Test-Path $Rutas.Prompts) {
        foreach ($f in @(Get-ChildItem -Path $Rutas.Prompts -Filter "*.md" -File)) { $lista += ("prompts\" + $f.Name) }
    }
    return $lista
}

# Copia los ajustes a <Base>\backup-<fecha>\. Devuelve la ruta de la copia, "" si no habia nada o $null si la copia FALLA.
function Respaldar-Ajustes {
    param($Rutas)
    $lista = @(Obtener-ListaAjustes -Rutas $Rutas)
    if ($lista.Count -eq 0) { return "" }
    $dest = Join-Path $Rutas.Base ("backup-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
    $n = 1
    while (Test-Path $dest) { $dest = Join-Path $Rutas.Base ("backup-" + (Get-Date -Format "yyyyMMdd-HHmmss") + "-" + $n); $n++ }
    if (-not (Es-RutaProyecto -Ruta $dest -Rutas $Rutas)) { return $null }
    try {
        foreach ($rel in $lista) {
            $d = Join-Path $dest $rel
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $d) -ErrorAction Stop | Out-Null
            Copy-Item (Join-Path $Rutas.Base $rel) $d -Force -ErrorAction Stop
            if (-not (Test-Path -LiteralPath $d)) { throw ("no se ha creado " + $d) }
        }
    } catch {
        Mostrar-Fallo ("La copia de seguridad de los ajustes ha fallado: " + $_.Exception.Message)
        return $null
    }
    return $dest
}

# Devuelve los ajustes de una copia a su sitio (sobrescribe)
function Restaurar-Ajustes {
    param($Rutas, [string]$Origen)
    if ([string]::IsNullOrEmpty($Origen) -or -not (Test-Path $Origen)) { return 0 }
    $n = 0
    $raiz = (Resolve-Path $Origen).Path.TrimEnd('\')
    foreach ($f in @(Get-ChildItem -Path $Origen -Recurse -File)) {
        $rel = $f.FullName.Substring($raiz.Length + 1)
        $d = Join-Path $Rutas.Base $rel
        if (-not (Es-RutaProyecto -Ruta $d -Rutas $Rutas)) { continue }
        try {
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $d) -ErrorAction Stop | Out-Null
            Copy-Item $f.FullName $d -Force -ErrorAction Stop
            $n++
        } catch {
            Mostrar-Fallo ("No se ha podido restaurar " + $rel + " (sigue en la copia " + $Origen + "): " + $_.Exception.Message)
        }
    }
    return $n
}

# Copia un fichero del repo al destino; si ya existe y es distinto deja <destino>.bak
function Copiar-ConBak {
    param([string]$Origen, [string]$Destino)
    if (Test-Path $Destino) {
        $h1 = (Get-FileHash $Origen -Algorithm SHA256).Hash
        $h2 = (Get-FileHash $Destino -Algorithm SHA256).Hash
        if ($h1 -eq $h2) { return }
        Copy-Item $Destino ($Destino + ".bak") -Force -ErrorAction Stop
    }
    Copy-Item $Origen $Destino -Force -ErrorAction Stop
}

# =====================================================================
#  Reinstalar limpio (S5)
# =====================================================================

# Copia de seguridad, borra lector y panel (con sus accesos) y deja los ajustes en su sitio otra vez.
# Devuelve la ruta de la copia ("" si no habia ajustes) o $null si no se hizo nada.
function Preparar-Reinstalacion {
    param($Rutas)
    if ($Simular) {
        Mostrar-Simulacion ("copiaria los ajustes a " + (Join-Path $Rutas.Base "backup-<fecha>"))
        Mostrar-Simulacion ("borraria " + $Rutas.Lector + " y " + $Rutas.Panel + " y los autoarranques; luego restauraria los ajustes")
        return ""
    }
    $copia = Respaldar-Ajustes -Rutas $Rutas
    if ($null -eq $copia) {
        Mostrar-Fallo "Reinstalar se detiene: no se ha borrado nada porque la copia de seguridad no se pudo hacer"
        return $null
    }
    if ($copia -ne "") { Mostrar-Ok ("Ajustes guardados en " + $copia) } else { Mostrar-Ok "No habia ajustes que guardar" }
    Borrar-Acceso -Lnk $Rutas.LectorLnk -Rutas $Rutas
    Borrar-Acceso -Lnk $Rutas.PanelLnk -Rutas $Rutas
    Borrar-Acceso -Lnk $Rutas.MenuLnk -Rutas $Rutas
    $b1 = Borrar-RutaProyecto -Ruta $Rutas.Lector -Rutas $Rutas
    $b2 = Borrar-RutaProyecto -Ruta $Rutas.Panel -Rutas $Rutas
    if (-not ($b1 -and $b2)) { return $null }
    Mostrar-Ok "Lector y panel borrados; se instalan de cero"
    if ($copia -ne "") {
        $n = Restaurar-Ajustes -Rutas $Rutas -Origen $copia
        Mostrar-Ok ("Ajustes restaurados (" + $n + " fichero(s))")
    }
    return $copia
}

# =====================================================================
#  Desinstalar (S6): solo lo del proyecto
# =====================================================================

function Hacer-Desinstalacion {
    param(
        $Rutas,
        [bool]$BorrarAjustes = $false,
        [bool]$BorrarModelos = $false,
        [bool]$QuitarHandy = $false,
        [bool]$QuitarOllama = $false,
        [string[]]$ModelosAsistente = @()
    )
    Write-Host ""
    Write-Host "  Se BORRARA: el lector y el panel de voz (codigo, entorno Python, modelos y voces) y sus autoarranques." -ForegroundColor Yellow
    Write-Host "  Se CONSERVA: tus ajustes, Handy, Ollama y sus modelos (te pregunto aparte por cada uno)." -ForegroundColor Yellow
    $explicito = ($Accion -eq "desinstalar")
    if (-not $Simular) {
        if (-not (Confirmar-Destructivo -Texto "Desinstalar lo del proyecto?" -Explicito $explicito)) {
            Write-Host "  No se ha borrado nada." -ForegroundColor Cyan
            return $false
        }
    }
    # Preguntas aparte, todas con defecto "no"; con -Si solo valen los interruptores
    if (-not $Si -and -not $Simular) {
        if (-not $BorrarAjustes) { $BorrarAjustes = (Confirmar-Destructivo -Texto "Borrar tambien tus ajustes (lector.json, estado, panel, modos, prompts, copias de seguridad)?") }
        if (-not $BorrarModelos) { $BorrarModelos = (Confirmar-Destructivo -Texto "Borrar tambien los modelos del asistente de Ollama?") }
        if (-not $QuitarHandy) { $QuitarHandy = (Confirmar-Destructivo -Texto "Desinstalar tambien Handy?") }
        if (-not $QuitarOllama) { $QuitarOllama = (Confirmar-Destructivo -Texto "Desinstalar tambien Ollama?") }
    }
    if ($Simular) {
        Mostrar-Simulacion ("cerraria el lector y el panel si estan abiertos (preguntando)")
        Mostrar-Simulacion ("borraria los autoarranques, " + $Rutas.Panel + " y el contenido de " + $Rutas.Lector + " salvo lector.json")
        if ($BorrarAjustes) { Mostrar-Simulacion ("borraria tambien toda la carpeta " + $Rutas.Base) }
        if ($BorrarModelos) { Mostrar-Simulacion ("ollama rm " + ($ModelosAsistente -join ", ")) }
        if ($QuitarHandy) { Mostrar-Simulacion "winget uninstall --id cjpais.Handy -e" }
        if ($QuitarOllama) { Mostrar-Simulacion "winget uninstall --id Ollama.Ollama -e" }
        return $true
    }
    $cuales = @("lector", "panel")
    if ($QuitarHandy) { $cuales += "handy" }
    $cierre = Cerrar-ProgramasAbiertos -Rutas $Rutas -Cuales $cuales
    if (-not $cierre.Ok) {
        Mostrar-Fallo "Hay programas abiertos que no se han cerrado: no se desinstala. Cierralos y repite."
        return $false
    }
    Borrar-Acceso -Lnk $Rutas.LectorLnk -Rutas $Rutas
    Borrar-Acceso -Lnk $Rutas.PanelLnk -Rutas $Rutas
    Borrar-Acceso -Lnk $Rutas.MenuLnk -Rutas $Rutas
    Mostrar-Ok "Autoarranques borrados"
    $okPanel = Borrar-RutaProyecto -Ruta $Rutas.Panel -Rutas $Rutas
    $okLector = Vaciar-CarpetaProyecto -Dir $Rutas.Lector -Rutas $Rutas -Conservar @("lector.json")
    $todoBien = ($okPanel -and $okLector)
    if ($todoBien) { Mostrar-Ok "Lector y panel borrados (se conserva lector.json)" }
    if ($BorrarAjustes) {
        if (Borrar-RutaProyecto -Ruta $Rutas.Base -Rutas $Rutas -PermitirBase) { Mostrar-Ok "Ajustes y carpeta de datos borrados" } else { $todoBien = $false }
    } else {
        Mostrar-Ok ("Ajustes conservados en " + $Rutas.Base)
    }
    if ($BorrarModelos) {
        if (Get-Command ollama -ErrorAction SilentlyContinue) {
            foreach ($m in $ModelosAsistente) {
                if (Tiene-Modelo -Lista (Obtener-ModelosOllama) -Modelo $m) { ollama rm $m }
            }
            Mostrar-Ok "Modelos del asistente borrados de Ollama (los que existian)"
        } else { Mostrar-Aviso "Ollama no esta instalado: no hay modelos que borrar" }
    }
    if ($QuitarHandy) {
        winget uninstall --id cjpais.Handy -e
        Mostrar-Ok "Handy desinstalado (sus ajustes en com.pais.handy se conservan)"
    }
    if ($QuitarOllama) {
        Get-Process "ollama*" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        winget uninstall --id Ollama.Ollama -e
        Mostrar-Ok "Ollama desinstalado"
    }
    return $todoBien
}
