<#
  Genera el paquete portable de Analizador Makina para Windows (.zip).

  Uso (desde la raíz del repositorio, con Python 3.13 instalado):
      powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1

  Pasos: descarga ffmpeg (build LGPL) y fpcalc (Chromaprint) a bin\, escribe la
  clave de AcoustID desde la variable de entorno ACOUSTID_API_KEY (secreto de
  GitHub; nunca en el código), ejecuta PyInstaller en modo carpeta, copia bin\,
  README y licencias, prueba el .exe con --selftest y crea el .zip.
#>
param(
    [switch]$SkipDownload,
    [switch]$SkipSelftest,
    [switch]$OnlyTools   # solo descarga ffmpeg y fpcalc a bin\ (para las pruebas)
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$FfmpegUrl = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-lgpl.zip"
$FpcalcUrl = "https://github.com/acoustid/chromaprint/releases/download/v1.5.1/chromaprint-fpcalc-1.5.1-windows-x86_64.zip"

function Get-Tools {
    New-Item -ItemType Directory -Force -Path "bin" | Out-Null
    $tmp = Join-Path $env:TEMP ("am_build_" + [guid]::NewGuid())
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    if (-not (Test-Path "bin\ffmpeg.exe")) {
        Write-Host "Descargando ffmpeg (LGPL)..."
        Invoke-WebRequest -Uri $FfmpegUrl -OutFile "$tmp\ffmpeg.zip"
        Expand-Archive "$tmp\ffmpeg.zip" -DestinationPath "$tmp\ffmpeg" -Force
        $dir = Get-ChildItem "$tmp\ffmpeg" -Directory | Select-Object -First 1
        Copy-Item "$($dir.FullName)\bin\ffmpeg.exe" "bin\" -Force
        Copy-Item "$($dir.FullName)\bin\ffprobe.exe" "bin\" -Force
        Copy-Item "$($dir.FullName)\LICENSE.txt" "bin\FFMPEG_LICENSE.txt" -Force
    }
    if (-not (Test-Path "bin\fpcalc.exe")) {
        Write-Host "Descargando fpcalc (Chromaprint 1.5.1)..."
        Invoke-WebRequest -Uri $FpcalcUrl -OutFile "$tmp\fpcalc.zip"
        Expand-Archive "$tmp\fpcalc.zip" -DestinationPath "$tmp\fpcalc" -Force
        $exe = Get-ChildItem "$tmp\fpcalc" -Recurse -Filter "fpcalc.exe" | Select-Object -First 1
        Copy-Item $exe.FullName "bin\" -Force
    }
    Remove-Item -Recurse -Force $tmp
    & .\bin\ffmpeg.exe -hide_banner -version | Select-Object -First 1
    & .\bin\fpcalc.exe -version
    Test-Licenses
}

# Comprueba que lo empaquetado sigue siendo LGPL: si un build trae --enable-gpl o
# --enable-nonfree, el paquete no se genera.
function Test-Licenses {
    foreach ($exe in @("bin\ffmpeg.exe", "bin\ffprobe.exe")) {
        $conf = (& ".\$exe" -hide_banner -buildconf 2>&1) -join " "
        if ($conf -match "--enable-gpl|--enable-nonfree") {
            throw "$exe se compiló con opciones GPL o nonfree: no se puede empaquetar."
        }
        $lic = (& ".\$exe" -hide_banner -L 2>&1) -join " "
        if ($lic -notmatch "Lesser General Public") { throw "$exe no declara licencia LGPL." }
    }
    $bytes = [System.IO.File]::ReadAllBytes("bin\fpcalc.exe")
    $text = [System.Text.Encoding]::ASCII.GetString($bytes)
    if ($text -match "--enable-gpl|--enable-nonfree") { throw "fpcalc.exe incluye FFmpeg GPL/nonfree." }
    if ($text -notmatch "libavcodec license: LGPL") { throw "fpcalc.exe no declara FFmpeg LGPL." }
    # Versión exacta y origen del código fuente, para cumplir la LGPL
    $ver = (& .\bin\ffmpeg.exe -hide_banner -version | Select-Object -First 1)
    $commit = if ($ver -match "-g([0-9a-f]{7,})") { $Matches[1] } else { "desconocido" }
    $conf = (& .\bin\ffmpeg.exe -hide_banner -buildconf 2>&1) -join "`n"
    @(
        "FFmpeg incluido en Analizador Makina",
        $ver,
        "Build: BtbN/FFmpeg-Builds, variante win64-lgpl (LGPL 3.0 o posterior).",
        "Codigo fuente de esta version: https://github.com/FFmpeg/FFmpeg/commit/$commit",
        "Scripts del build: https://github.com/BtbN/FFmpeg-Builds",
        "",
        "fpcalc 1.5.1: Chromaprint (MIT) enlazado estaticamente con FFmpeg 4.4.1 (LGPL 2.1 o posterior).",
        "Codigo fuente: https://github.com/acoustid/chromaprint/tree/v1.5.1 y https://ffmpeg.org/releases/ffmpeg-4.4.1.tar.xz",
        "",
        "Configuracion de ffmpeg:",
        $conf
    ) | Set-Content -Encoding UTF8 "bin\FUENTES_FFMPEG_FPCALC.txt"
    Write-Host "Licencias comprobadas: ffmpeg y ffprobe LGPL (sin GPL/nonfree), fpcalc con FFmpeg LGPL."
}

if (-not $SkipDownload) { Get-Tools } else { Test-Licenses }
if ($OnlyTools) { exit 0 }

# Clave de AcoustID: solo desde el entorno (secreto de GitHub)
$key = "$env:ACOUSTID_API_KEY".Trim()   # sin espacios ni saltos de línea pegados al crear el secreto
if (-not $key) { Write-Warning "ACOUSTID_API_KEY no definida: el paquete no llevará clave de AcoustID incluida."; $key = "" }
$buildInfo = "src\analizador_makina\_build_info.py"
"# Generado por build_exe.ps1. NO subir a git.`nACOUSTID_API_KEY = `"$key`"`n" | Set-Content -Encoding UTF8 $buildInfo

$version = (python -c "import sys; sys.path.insert(0,'src'); import analizador_makina as a; print(a.__version__)").Trim()
Write-Host "Versión $version"

if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
if (Test-Path "dist") { Remove-Item -Recurse -Force "dist" }
# B12: icono (solo si se ha puesto src\analizador_makina\assets\icono.png)
if (Test-Path "src\analizador_makina\assets\icono.png") {
    python scripts\make_icon.py "src\analizador_makina\assets\icono.png" "build\icono.ico"
    if ($LASTEXITCODE -ne 0) { throw "No se pudo generar el icono" }
} else { Write-Host "Sin icono propio (src\analizador_makina\assets\icono.png): se usa el de por defecto." }
python -m PyInstaller --noconfirm --clean scripts\AnalizadorMakina.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falló" }

$App = "dist\AnalizadorMakina"
New-Item -ItemType Directory -Force -Path "$App\bin" | Out-Null
Copy-Item "bin\ffmpeg.exe", "bin\ffprobe.exe", "bin\fpcalc.exe" "$App\bin\" -Force
if (Test-Path "bin\FFMPEG_LICENSE.txt") { Copy-Item "bin\FFMPEG_LICENSE.txt" "$App\bin\" -Force }
Copy-Item "bin\FUENTES_FFMPEG_FPCALC.txt" "$App\bin\" -Force
Copy-Item "LICENSE" "$App\LICENSE.txt" -Force
Copy-Item "README.md" "$App\LEEME.md" -Force
# Guía sencilla para quien no sabe de informática (se abre con el Bloc de notas)
Copy-Item "docs\Guia para amigos - LEEME.txt" "$App\" -Force
Copy-Item "THIRD_PARTY.md" "$App\" -Force
if (Test-Path "CHANGELOG.md") { Copy-Item "CHANGELOG.md" "$App\NOVEDADES.md" -Force }
# La versión instalada (la lee el actualizador para el informe de resultado)
[System.IO.File]::WriteAllText((Join-Path (Resolve-Path $App) "VERSION.txt"), $version)

# La clave no se queda en el árbol de trabajo
Remove-Item $buildInfo -Force

if (-not $SkipSelftest) {
    Write-Host "Prueba de humo: AnalizadorMakina.exe --selftest"
    $out = Join-Path $env:TEMP "am_selftest.json"
    $env:ANALIZADOR_DATA_DIR = Join-Path $env:TEMP "am_selftest_data"
    $p = Start-Process -FilePath "$App\AnalizadorMakina.exe" -ArgumentList "--selftest", "--selftest-out", "`"$out`"" -Wait -PassThru
    Remove-Item Env:\ANALIZADOR_DATA_DIR
    if (Test-Path $out) { Get-Content $out } else { Write-Host "(sin archivo de resultado)" }
    if ($p.ExitCode -ne 0) { throw "La autocomprobación del .exe falló (código $($p.ExitCode))" }
}

$zip = "dist\AnalizadorMakina-$version-windows.zip"
Compress-Archive -Path $App -DestinationPath $zip -Force
$size = [math]::Round((Get-Item $zip).Length / 1MB, 1)
# SHA-256 del paquete (formato de sha256sum: "huella  nombre"); el actualizador lo comprueba
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
$shaLine = "$hash  $(Split-Path $zip -Leaf)`n"
[System.IO.File]::WriteAllText((Join-Path (Resolve-Path "dist") "$(Split-Path $zip -Leaf).sha256"), $shaLine)
Write-Host "Paquete listo: $zip ($size MB) SHA-256 $hash"
