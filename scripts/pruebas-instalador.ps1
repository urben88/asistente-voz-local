# Pruebas de los flujos del instalador (spec 23) en Windows.
# Uso:  powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\pruebas-instalador.ps1
#
# Todo ocurre en una raiz FALSA (carpeta temporal): LOCALAPPDATA y APPDATA apuntan a ella.
# No toca la instalacion real, ni Handy, ni Ollama, ni procesos reales (solo uno propio de prueba).
# Salida: una linea PASA/FALLA por prueba y codigo 1 si falla alguna.

$ErrorActionPreference = "Continue"
$repoRoot = Split-Path -Parent $PSScriptRoot
$instalador = Join-Path $PSScriptRoot "install.ps1"

$raiz = Join-Path ([IO.Path]::GetTempPath()) ("pruebas-instalador-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Force -Path $raiz | Out-Null
$envOriginal = @{ LOCALAPPDATA = $env:LOCALAPPDATA; APPDATA = $env:APPDATA }
$env:LOCALAPPDATA = Join-Path $raiz "la"
$env:APPDATA = Join-Path $raiz "ap"
New-Item -ItemType Directory -Force -Path $env:LOCALAPPDATA, $env:APPDATA | Out-Null

$pasan = 0
$fallan = 0
function Comprobar {
    param([string]$Nombre, [bool]$Condicion, [string]$Detalle = "")
    if ($Condicion) { $script:pasan++; Write-Host ("PASA   " + $Nombre) -ForegroundColor Green }
    else { $script:fallan++; Write-Host ("FALLA  " + $Nombre + " " + $Detalle) -ForegroundColor Red }
}

# --- Stubs de lo que define install.ps1 (aqui no se carga entero) ---
$script:ollamaUp = $false
$script:ollamaModelos = @()
function Probar-Ollama { return $script:ollamaUp }
function Obtener-ModelosOllama { return @($script:ollamaModelos) }
function Tiene-Modelo {
    param([string[]]$Lista, [string]$Modelo)
    foreach ($m in @($Lista)) { if ($m -eq $Modelo -or $m -eq ($Modelo + ":latest")) { return $true } }
    return $false
}
$Si = $false
$Simular = $false
$Cerrar = $false
$Accion = ""
. (Join-Path $PSScriptRoot "flujos.ps1")

# --- Instalacion falsa con ajustes de usuario reconocibles ---
function Crear-InstalacionFalsa {
    $r = Obtener-Rutas
    foreach ($d in @($r.Lector, $r.ModeloDir, (Join-Path $r.Venv "Scripts"), $r.Panel, (Join-Path $r.Base "config"), $r.Prompts, $r.Inicio, $r.HandyCfg, (Join-Path $env:LOCALAPPDATA "otra-app"))) {
        New-Item -ItemType Directory -Force -Path $d | Out-Null
    }
    Set-Content (Join-Path $r.Lector "lector.py") "# codigo" -Encoding ASCII
    Set-Content $r.LectorJson '{"voz":"la-de-Ana"}' -Encoding ASCII
    Set-Content $r.Python "" -Encoding ASCII
    Set-Content $r.Lanzador "" -Encoding ASCII
    Set-Content (Join-Path $r.ModeloDir "kokoro.onnx") "modelo" -Encoding ASCII
    Set-Content (Join-Path $r.Panel "panel.py") "# panel" -Encoding ASCII
    Set-Content $r.EstadoJson '{"lector":true}' -Encoding ASCII
    Set-Content $r.PanelJson '{"atajo":"ctrl+alt+p"}' -Encoding ASCII
    Set-Content $r.ModosJson '{"modos":["mio"]}' -Encoding ASCII
    Set-Content (Join-Path $r.Prompts "explicar-codigo.md") "mi prompt editado" -Encoding ASCII
    Set-Content $r.LectorLnk "lnk" -Encoding ASCII
    Set-Content $r.PanelLnk "lnk" -Encoding ASCII
    Set-Content $r.MenuLnk "lnk" -Encoding ASCII
    Set-Content (Join-Path $r.HandyCfg "settings_store.json") '{"microfono":"Yeti"}' -Encoding ASCII
    Set-Content (Join-Path $env:LOCALAPPDATA "otra-app\dato.txt") "no tocar" -Encoding ASCII
}
function Vaciar-Raiz {
    foreach ($d in @($env:LOCALAPPDATA, $env:APPDATA)) {
        Get-ChildItem -LiteralPath $d -Force | Remove-Item -Recurse -Force
    }
}
function Foto {
    return ((Get-ChildItem -LiteralPath $raiz -Recurse -Force -File | Sort-Object FullName | ForEach-Object {
        $_.FullName + "|" + $_.Length + "|" + $_.LastWriteTimeUtc.Ticks
    }) -join "`n")
}
# Lanza install.ps1 como proceso aparte, sin teclado (entrada redirigida a un fichero vacio)
function Invocar-Instalador {
    param([string[]]$Argumentos, [string]$Script = $instalador)
    $vacio = Join-Path $raiz "vacio.txt"
    $o = Join-Path $raiz "out.txt"
    $e = Join-Path $raiz "err.txt"
    Set-Content $vacio "" -Encoding ASCII
    $lista = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ('"' + $Script + '"')) + $Argumentos
    $p = Start-Process powershell -ArgumentList $lista -Wait -PassThru -WindowStyle Hidden `
        -RedirectStandardInput $vacio -RedirectStandardOutput $o -RedirectStandardError $e
    $txt = (Get-Content $o -Raw -ErrorAction SilentlyContinue) + (Get-Content $e -Raw -ErrorAction SilentlyContinue)
    Remove-Item $vacio, $o, $e -Force -ErrorAction SilentlyContinue
    return @{ Codigo = $p.ExitCode; Salida = [string]$txt }
}

$procPrueba = $null
try {
    $r = Obtener-Rutas

    # ---------- 1. -Estado no cambia nada en disco ----------
    Crear-InstalacionFalsa
    $antes = Foto
    $res = Invocar-Instalador @("-Estado")
    $despues = Foto
    Comprobar "-Estado: codigo 0 y muestra el estado" (($res.Codigo -eq 0) -and ($res.Salida -match "Estado actual") -and ($res.Salida -match "Ajustes guardados")) ("codigo=" + $res.Codigo)
    Comprobar "-Estado: no cambia nada en disco" ($antes -eq $despues)
    Comprobar "-Estado: detecta los ajustes de la instalacion previa" ($res.Salida -match "lector.json")

    # ---------- 2. Menu con instalacion previa (simulado, sin teclado = defecto) ----------
    $antes = Foto
    $res = Invocar-Instalador @("-Simular", "-NoAbrir")
    $despues = Foto
    Comprobar "Menu: con instalacion previa ofrece actualizar/reparar/reinstalar/desinstalar/salir" (($res.Salida -match "Ya hay una instalacion") -and ($res.Salida -match "Reinstalar limpio") -and ($res.Salida -match "Desinstalar") -and ($res.Salida -match "Salir"))
    Comprobar "Menu: sin teclado elige Actualizar (defecto) y la simulacion no cambia el disco" (($res.Salida -match "Elige \[1/2/3/4/5\] -> 1") -and ($antes -eq $despues)) ("codigo=" + $res.Codigo)
    Vaciar-Raiz
    $res = Invocar-Instalador @("-Simular", "-NoAbrir")
    Comprobar "Menu: sin instalacion previa pregunta 'Instalar?' (defecto si)" (($res.Salida -match "Instalacion nueva") -and ($res.Salida -match "Instalar\? \[S/n\] -> s"))

    # ---------- 3. Desinstalar conserva ajustes y borra solo lo del proyecto ----------
    Crear-InstalacionFalsa
    $res = Invocar-Instalador @("-Accion", "desinstalar", "-Si", "-NoAbrir")
    Comprobar "Desinstalar: termina con codigo 0" ($res.Codigo -eq 0) ($res.Salida)
    Comprobar "Desinstalar: borra entorno Python, modelos y codigo del lector" (-not (Test-Path (Join-Path $r.Lector "lector.py")))
    Comprobar "Desinstalar: borra .venv y modelo del lector" ((-not (Test-Path $r.Venv)) -and (-not (Test-Path $r.ModeloDir)))
    Comprobar "Desinstalar: borra el panel y los dos autoarranques" ((-not (Test-Path $r.Panel)) -and (-not (Test-Path $r.PanelLnk)) -and (-not (Test-Path $r.LectorLnk)))
    Comprobar "Desinstalar: borra el lanzador del menu Inicio" (-not (Test-Path $r.MenuLnk))
    Comprobar "Desinstalar: conserva lector.json con su contenido" ((Test-Path $r.LectorJson) -and ((Get-Content $r.LectorJson -Raw) -match "la-de-Ana"))
    Comprobar "Desinstalar: conserva estado.json, panel.json, modos.json y prompts" ((Test-Path $r.EstadoJson) -and (Test-Path $r.PanelJson) -and (Test-Path $r.ModosJson) -and ((Get-Content (Join-Path $r.Prompts "explicar-codigo.md") -Raw) -match "mi prompt editado"))
    Comprobar "Desinstalar: no toca lo ajeno (otra app, ajustes de Handy)" ((Test-Path (Join-Path $env:LOCALAPPDATA "otra-app\dato.txt")) -and (Test-Path (Join-Path $r.HandyCfg "settings_store.json")))

    # Desinstalar con -BorrarAjustes si borra la carpeta de datos, pero nada fuera de ella
    $res = Invocar-Instalador @("-Accion", "desinstalar", "-Si", "-BorrarAjustes", "-NoAbrir")
    Comprobar "Desinstalar -BorrarAjustes: borra la carpeta de datos y solo esa" ((-not (Test-Path $r.Base)) -and (Test-Path (Join-Path $env:LOCALAPPDATA "otra-app\dato.txt")) -and (Test-Path (Join-Path $r.HandyCfg "settings_store.json")))

    # -Si sin -Accion explicita: lo destructivo no se hace
    Vaciar-Raiz
    Crear-InstalacionFalsa
    $Si = $true; $Accion = ""
    $antes = Foto
    $okDes = Hacer-Desinstalacion -Rutas (Obtener-Rutas)
    Comprobar "Desinstalar con -Si pero sin -Accion explicita: no borra nada" ((-not $okDes) -and ($antes -eq (Foto)))
    $Si = $false

    # ---------- 4. Borrado seguro ----------
    $fuera = Join-Path $env:LOCALAPPDATA "otra-app"
    $hermana = Join-Path $env:LOCALAPPDATA "asistente-voz-local-otro"
    New-Item -ItemType Directory -Force -Path $hermana | Out-Null
    Set-Content (Join-Path $hermana "x.txt") "x" -Encoding ASCII
    Comprobar "Borrado seguro: rechaza una ruta fuera del proyecto" ((-not (Borrar-RutaProyecto -Ruta $fuera -Rutas $r)) -and (Test-Path $fuera))
    Comprobar "Borrado seguro: rechaza una carpeta hermana con el mismo prefijo" ((-not (Borrar-RutaProyecto -Ruta $hermana -Rutas $r)) -and (Test-Path $hermana))
    Comprobar "Borrado seguro: rechaza ruta vacia" (-not (Borrar-RutaProyecto -Ruta "" -Rutas $r))
    Comprobar "Borrado seguro: rechaza la carpeta de datos sin -PermitirBase" (-not (Es-RutaProyecto -Ruta $r.Base -Rutas $r))
    Comprobar "Borrado seguro: rechaza '..' que se sale de la carpeta" (-not (Es-RutaProyecto -Ruta (Join-Path $r.Lector "..\..\otra-app") -Rutas $r))
    $rVacia = Obtener-Rutas
    $rVacia.LocalAppData = ""
    Comprobar "Borrado seguro: LOCALAPPDATA vacia no permite borrar nada" (-not (Es-RutaProyecto -Ruta $r.Lector -Rutas $rVacia))
    Set-Content (Join-Path $r.Inicio "otra.lnk") "ajeno" -Encoding ASCII
    Borrar-Acceso -Lnk (Join-Path $r.Inicio "otra.lnk") -Rutas $r
    Comprobar "Autoarranque: un .lnk ajeno no se borra" (Test-Path (Join-Path $r.Inicio "otra.lnk"))

    # ---------- 5. Reinstalar limpio: copia de seguridad y ajustes restaurados ----------
    Vaciar-Raiz
    Crear-InstalacionFalsa
    $copia = Preparar-Reinstalacion -Rutas (Obtener-Rutas)
    Comprobar "Reinstalar: crea copia de seguridad backup-<fecha> con los ajustes" (($copia -ne "") -and (Test-Path (Join-Path $copia "lector\lector.json")) -and (Test-Path (Join-Path $copia "prompts\explicar-codigo.md")))
    Comprobar "Reinstalar: borra codigo, entorno y panel antiguos" ((-not (Test-Path (Join-Path $r.Lector "lector.py"))) -and (-not (Test-Path $r.Venv)) -and (-not (Test-Path $r.Panel)) -and (-not (Test-Path $r.PanelLnk)) -and (-not (Test-Path $r.MenuLnk)))
    Comprobar "Reinstalar: restaura los ajustes del usuario" (((Get-Content $r.LectorJson -Raw) -match "la-de-Ana") -and ((Get-Content $r.PanelJson -Raw) -match "ctrl\+alt\+p") -and ((Get-Content $r.EstadoJson -Raw) -match "lector") -and ((Get-Content (Join-Path $r.Prompts "explicar-codigo.md") -Raw) -match "mi prompt editado"))
    Comprobar "Reinstalar: no toca lo ajeno" ((Test-Path (Join-Path $env:LOCALAPPDATA "otra-app\dato.txt")) -and (Test-Path (Join-Path $r.HandyCfg "settings_store.json")))

    # Copiar-ConBak: deja .bak si difiere y no si es igual
    $orig = Join-Path $raiz "orig.md"; $dest = Join-Path $raiz "dest.md"
    Set-Content $orig "nuevo" -Encoding ASCII; Set-Content $dest "viejo" -Encoding ASCII
    Copiar-ConBak -Origen $orig -Destino $dest
    Comprobar "Actualizar: si el instalado difiere, deja .bak y pone el nuevo" ((Test-Path ($dest + ".bak")) -and ((Get-Content ($dest + ".bak") -Raw) -match "viejo") -and ((Get-Content $dest -Raw) -match "nuevo"))
    Remove-Item ($dest + ".bak") -Force
    Copiar-ConBak -Origen $orig -Destino $dest
    Comprobar "Actualizar: si es igual no crea .bak" (-not (Test-Path ($dest + ".bak")))

    # ---------- 6. -Si: ninguna pregunta espera teclado ----------
    $script:llamadasTecla = 0
    function Probar-Interactivo { return $true }
    function Leer-Tecla { $script:llamadasTecla++; return $null }
    $Si = $true
    $t0 = Get-Date
    $rs = Preguntar -Texto "Prueba" -Defecto "s"
    $rmenu = Preguntar -Texto "Elige" -Opciones @("1", "2", "3") -Defecto "1"
    $rd = Preguntar -Texto "Borrar?" -Destructiva
    $seg = ((Get-Date) - $t0).TotalSeconds
    Comprobar "-Si: usa el defecto sin leer el teclado ni esperar" (($rs -eq "s") -and ($rmenu -eq "1") -and ($rd -eq "n") -and ($script:llamadasTecla -eq 0) -and ($seg -lt 2))
    $Si = $false

    # ---------- 7. Destructiva: sin timeout y defecto no; normal: timeout y defecto ----------
    $script:inicioFalso = Get-Date
    function Leer-Tecla {
        # Hasta los 3 s no hay tecla; despues llega una "s"
        if (((Get-Date) - $script:inicioFalso).TotalSeconds -lt 3) { return $null }
        return New-Object psobject -Property @{ KeyChar = [char]"s"; Key = "S" }
    }
    $t0 = Get-Date
    $rd = Preguntar -Texto "Borrar todo?" -Destructiva -TimeoutSeg 1
    $seg = ((Get-Date) - $t0).TotalSeconds
    Comprobar "Destructiva: espera sin limite (aunque se pida 1 s) y devuelve lo pulsado" (($rd -eq "s") -and ($seg -ge 2.5)) ("seg=" + $seg + " r=" + $rd)
    $script:inicioFalso = Get-Date
    $t0 = Get-Date
    $rn = Preguntar -Texto "Seguir?" -Defecto "n" -TimeoutSeg 1
    $seg = ((Get-Date) - $t0).TotalSeconds
    Comprobar "Normal: al agotar el tiempo devuelve el defecto" (($rn -eq "n") -and ($seg -lt 2.5)) ("seg=" + $seg + " r=" + $rn)
    function Leer-Tecla { return New-Object psobject -Property @{ KeyChar = [char]13; Key = "Enter" } }
    Comprobar "Destructiva: Intro = no" ((Preguntar -Texto "Borrar?" -Destructiva) -eq "n")
    function Probar-Interactivo { return $false }
    Comprobar "Destructiva: sin teclado = no" ((Preguntar -Texto "Borrar?" -Destructiva) -eq "n")
    Comprobar "Confirmar-Destructivo: sin teclado y sin -Si no confirma" (-not (Confirmar-Destructivo -Texto "Borrar?" -Explicito $true))

    # ---------- 8. Programas abiertos: se cierran solo con permiso ----------
    Vaciar-Raiz
    Crear-InstalacionFalsa
    $r = Obtener-Rutas
    $marca = "-NoProfile -Command Start-Sleep 120 # panel.py " + $r.Panel
    $procPrueba = Start-Process powershell -ArgumentList $marca -PassThru -WindowStyle Hidden
    Start-Sleep -Seconds 2
    $Si = $true; $Cerrar = $false
    $c1 = Cerrar-ProgramasAbiertos -Rutas $r -Cuales @("panel")
    $vive1 = -not $procPrueba.HasExited
    Comprobar "Cerrar: con -Si y sin -Cerrar no cierra el panel de prueba" ((-not $c1.Ok) -and $vive1)
    $Cerrar = $true
    $c2 = Cerrar-ProgramasAbiertos -Rutas $r -Cuales @("panel")
    Start-Sleep -Milliseconds 500
    Comprobar "Cerrar: con -Si -Cerrar lo cierra y lo anota para reabrirlo" ($c2.Ok -and ($c2.Cerrados -contains "panel") -and $procPrueba.HasExited)
    $Si = $false; $Cerrar = $false

    # ---------- 9. Enlaces (junction): nunca se borra a traves de ellos ----------
    Vaciar-Raiz
    $r = Obtener-Rutas
    $victima = Join-Path $raiz "victima"
    New-Item -ItemType Directory -Force -Path $victima, $r.Base | Out-Null
    Set-Content (Join-Path $victima "documento.txt") "importante" -Encoding ASCII
    Set-Content (Join-Path $victima "lector.json") '{"voz":"x"}' -Encoding ASCII
    $null = cmd /c mklink /J ('"' + $r.Lector + '"') ('"' + $victima + '"') 2>&1
    $esJunction = (Test-Path $r.Lector) -and ((Get-Item $r.Lector -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)
    Comprobar "Enlace: la prueba ha creado un junction real" ([bool]$esJunction)
    $doc = Join-Path $victima "documento.txt"
    Comprobar "Enlace: Es-RutaProyecto rechaza el junction y lo que cuelga de el" ((-not (Es-RutaProyecto -Ruta $r.Lector -Rutas $r)) -and (-not (Es-RutaProyecto -Ruta (Join-Path $r.Lector "documento.txt") -Rutas $r)))
    Comprobar "Enlace: Vaciar-CarpetaProyecto no entra en un junction (el destino queda intacto)" ((-not (Vaciar-CarpetaProyecto -Dir $r.Lector -Rutas $r)) -and (Test-Path $doc))
    Comprobar "Enlace: Borrar-RutaProyecto no borra a traves de un junction ancestro" ((-not (Borrar-RutaProyecto -Ruta (Join-Path $r.Lector "documento.txt") -Rutas $r)) -and (Test-Path $doc))
    $Si = $true; $Accion = "desinstalar"
    $okDes = Hacer-Desinstalacion -Rutas $r
    $Si = $false; $Accion = ""
    Comprobar "Enlace: desinstalar con lector como junction falla y deja el destino intacto" ((-not $okDes) -and (Test-Path $doc) -and (Test-Path (Join-Path $victima "lector.json")))
    $copia = Preparar-Reinstalacion -Rutas $r
    Comprobar "Enlace: reinstalar con lector como junction se detiene y deja el destino intacto" (($null -eq $copia) -and (Test-Path $doc))
    $null = cmd /c rmdir ('"' + $r.Lector + '"') 2>&1
    Comprobar "Enlace: la prueba retira el junction sin tocar el destino" ((-not (Test-Path $r.Lector)) -and (Test-Path $doc))
    Remove-Item -LiteralPath $victima -Recurse -Force -ErrorAction SilentlyContinue

    # ---------- 10. Reparar mira tambien los modelos de Ollama y Whisper ----------
    Vaciar-Raiz
    $r = Obtener-Rutas
    New-Item -ItemType Directory -Force -Path (Join-Path $raiz "bin") | Out-Null
    Copy-Item (Join-Path $env:SystemRoot "System32\cmd.exe") (Join-Path $raiz "bin\ollama.exe")
    $pathOriginal = $env:PATH
    $env:PATH = (Join-Path $raiz "bin") + ";" + $env:PATH
    $whisperFalso = @(@{ Nombre = "w-prueba.bin"; Bytes = 5 })
    $script:ollamaUp = $true
    $script:ollamaModelos = @()
    $e = Obtener-Estado -Rutas $r -ArchivosLector @() -Whisper $whisperFalso
    $rotos = (Obtener-Rotos -E $e -ConLector $false) -join "|"
    Comprobar "Reparar: sin modelo del asistente en Ollama lo marca como roto" (($e.AsistenteOk -eq $false) -and ($rotos -match "modelo del asistente en Ollama"))
    Comprobar "Reparar: sin modelo de dictado lo marca como roto" ($rotos -match "modelo de dictado")
    $script:ollamaModelos = @("asistente-gemma4-e2b:latest")
    New-Item -ItemType Directory -Force -Path (Join-Path $r.HandyCfg "models") | Out-Null
    [IO.File]::WriteAllBytes((Join-Path $r.HandyCfg "models\w-prueba.bin"), [byte[]](1, 2, 3, 4, 5))
    $e = Obtener-Estado -Rutas $r -ArchivosLector @() -Whisper $whisperFalso
    $rotos = (Obtener-Rotos -E $e -ConLector $false) -join "|"
    Comprobar "Reparar: con modelo del asistente y de dictado correctos no marca ninguno" (($e.AsistenteOk -eq $true) -and ($e.DictadoOk -eq $true) -and ($rotos -notmatch "modelo"))
    $script:ollamaModelos = @("gemma4:e4b")
    $e = Obtener-Estado -Rutas $r -ArchivosLector @() -Whisper $whisperFalso
    $rotos = (Obtener-Rotos -E $e -ConLector $false) -join "|"
    Comprobar "Reparar: calidad sin el modelo de respaldo ligero marca el que falta" ($rotos -match "qwen3:4b-instruct")
    [IO.File]::WriteAllBytes((Join-Path $r.HandyCfg "models\w-prueba.bin"), [byte[]](1, 2))
    $e = Obtener-Estado -Rutas $r -ArchivosLector @() -Whisper $whisperFalso
    Comprobar "Reparar: un modelo de dictado con tamano incorrecto cuenta como roto" (-not $e.DictadoOk)
    $script:ollamaUp = $false
    $e = Obtener-Estado -Rutas $r -ArchivosLector @() -Whisper $whisperFalso
    Comprobar "Reparar: con el servidor de Ollama apagado no inventa un modelo roto" (((Obtener-Rotos -E $e -ConLector $false) -join "|") -notmatch "asistente en Ollama")
    $env:PATH = $pathOriginal

    # ---------- 11. Reabrir lo cerrado (unidad, con Start-Process simulado) ----------
    Vaciar-Raiz
    Crear-InstalacionFalsa
    $r = Obtener-Rutas
    Set-Content (Join-Path $r.Venv "Scripts\pythonw.exe") "" -Encoding ASCII
    Remove-Item $r.PanelLnk -Force
    $script:lanzados = @()
    function Start-Process { param($FilePath, $ArgumentList, $WorkingDirectory) $script:lanzados += [string]$FilePath }
    function Handy-EnMarcha { return $false }
    $handyFalso = Join-Path $raiz "handy-falso.exe"
    Set-Content $handyFalso "" -Encoding ASCII
    Reabrir-Programas -Rutas $r -Cerrados @("handy", "lector", "panel") -HandyExe $handyFalso 6>$null
    $pyw = Join-Path $r.Venv "Scripts\pythonw.exe"
    Comprobar "Reabrir: vuelve a abrir Handy, el lector y el panel que cerro el instalador" (($script:lanzados.Count -eq 3) -and ($script:lanzados -contains $handyFalso) -and (@($script:lanzados | Where-Object { $_ -eq $pyw }).Count -eq 2))
    $script:lanzados = @()
    Reabrir-Programas -Rutas $r -Cerrados @("lector", "panel") -OmitirLector $true -OmitirPanel $true 6>$null
    Comprobar "Reabrir: no relanza lo que una fase del instalador ya reinicio" ($script:lanzados.Count -eq 0)
    Remove-Item function:\Start-Process
    function Handy-EnMarcha { return (@(Get-Process handy -ErrorAction SilentlyContinue).Count -gt 0) }

    # ---------- 12. Copia de seguridad que falla: reinstalar se detiene sin borrar y reabre lo cerrado ----------
    Vaciar-Raiz
    Crear-InstalacionFalsa
    $r = Obtener-Rutas
    Copy-Item (Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe") (Join-Path $r.Venv "Scripts\pythonw.exe")
    Remove-Item $r.PanelLnk -Force
    # Copia del repo con otro nombre de proceso para Handy: la prueba nunca ve (ni cierra) el Handy real
    $repoFalso = Join-Path $raiz "repo"
    New-Item -ItemType Directory -Force -Path (Join-Path $repoFalso "scripts"), (Join-Path $repoFalso "config") | Out-Null
    foreach ($f in @("install.ps1", "flujos.ps1", "settings-merge.ps1")) {
        $txt = [IO.File]::ReadAllText((Join-Path $PSScriptRoot $f))
        [IO.File]::WriteAllText((Join-Path $repoFalso ("scripts\" + $f)), $txt.Replace("Get-Process handy", "Get-Process handyfalso"))
    }
    Copy-Item (Join-Path $repoRoot "config\handy-settings.json") (Join-Path $repoFalso "config\handy-settings.json")
    $marca = "-NoProfile -Command Start-Sleep 120 # panel.py " + $r.Panel
    $procPrueba = Start-Process powershell -ArgumentList $marca -PassThru -WindowStyle Hidden
    Start-Sleep -Seconds 2
    # Bloquea lector.json: la copia de seguridad no puede leerlo
    $bloqueo = [IO.File]::Open($r.LectorJson, "Open", "Read", "None")
    $res = Invocar-Instalador @("-Accion", "reinstalar", "-Si", "-Cerrar", "-NoAbrir") -Script (Join-Path $repoFalso "scripts\install.ps1")
    $bloqueo.Close()
    $backups = @(Get-ChildItem -LiteralPath $r.Base -Directory -Filter "backup-*" -ErrorAction SilentlyContinue)
    Comprobar "Copia fallida: el instalador sale con error y avisa" (($res.Codigo -eq 1) -and ($res.Salida -match "copia de seguridad") -and ($res.Salida -match "no se ha borrado nada")) ("codigo=" + $res.Codigo + " " + $res.Salida)
    Comprobar "Copia fallida: no borra nada (codigo, entorno, panel y ajustes siguen)" ((Test-Path (Join-Path $r.Lector "lector.py")) -and (Test-Path $r.Venv) -and (Test-Path (Join-Path $r.Panel "panel.py")) -and (Test-Path $r.LectorJson) -and (Test-Path $r.EstadoJson))
    Comprobar "Salida anticipada: el panel que cerro el instalador se reabre" (($res.Salida -match "Panel de voz cerrado") -and ($res.Salida -match "Panel reabierto") -and $procPrueba.HasExited)
    Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path -like ($r.Venv + "*") } | Stop-Process -Force -ErrorAction SilentlyContinue
}
finally {
    if ($procPrueba -and -not $procPrueba.HasExited) { Stop-Process -Id $procPrueba.Id -Force -ErrorAction SilentlyContinue }
    $env:LOCALAPPDATA = $envOriginal.LOCALAPPDATA
    $env:APPDATA = $envOriginal.APPDATA
    # Solo se borra la carpeta temporal propia de esta prueba
    if ((Split-Path -Leaf $raiz) -like "pruebas-instalador-*" -and (Test-Path $raiz)) {
        Remove-Item -LiteralPath $raiz -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ""
Write-Host ("Resultado: " + $pasan + " PASAN, " + $fallan + " FALLAN") -ForegroundColor $(if ($fallan -eq 0) { "Green" } else { "Red" })
if ($fallan -gt 0) { exit 1 }
exit 0
