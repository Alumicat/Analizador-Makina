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
}

if (-not $SkipDownload) { Get-Tools }
if ($OnlyTools) { exit 0 }

# Clave de AcoustID: solo desde el entorno (secreto de GitHub)
$key = $env:ACOUSTID_API_KEY
if (-not $key) { Write-Warning "ACOUSTID_API_KEY no definida: el paquete no llevará clave de AcoustID incluida."; $key = "" }
$buildInfo = "src\analizador_makina\_build_info.py"
"# Generado por build_exe.ps1. NO subir a git.`nACOUSTID_API_KEY = `"$key`"`n" | Set-Content -Encoding UTF8 $buildInfo

$version = (python -c "import sys; sys.path.insert(0,'src'); import analizador_makina as a; print(a.__version__)").Trim()
Write-Host "Versión $version"

if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
if (Test-Path "dist") { Remove-Item -Recurse -Force "dist" }
python -m PyInstaller --noconfirm --clean scripts\AnalizadorMakina.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falló" }

$App = "dist\AnalizadorMakina"
New-Item -ItemType Directory -Force -Path "$App\bin" | Out-Null
Copy-Item "bin\ffmpeg.exe", "bin\ffprobe.exe", "bin\fpcalc.exe" "$App\bin\" -Force
if (Test-Path "bin\FFMPEG_LICENSE.txt") { Copy-Item "bin\FFMPEG_LICENSE.txt" "$App\bin\" -Force }
Copy-Item "README.md" "$App\LEEME.md" -Force
Copy-Item "THIRD_PARTY.md" "$App\" -Force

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
Write-Host "Paquete listo: $zip ($size MB)"
