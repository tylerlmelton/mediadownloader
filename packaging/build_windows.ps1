# Optional native Windows 11 PyInstaller builder (produces dist\MediaDownloader\MediaDownloader.exe)
# Run in PowerShell on Windows 11 if you prefer a compiled .exe instead of the portable ZIP.
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

python -m venv .venv-win
.\.venv-win\Scripts\python.exe -m pip install --upgrade pip
.\.venv-win\Scripts\python.exe -m pip install PySide6-Essentials pyinstaller yt-dlp

# Download ffmpeg/ffprobe/deno if not already cached
python packaging\fetch_win64_deps.py

$BinDir = Join-Path $Root "build\win_exe_bin"
$EngDir = Join-Path $Root "build\win_exe_engine"
New-Item -ItemType Directory -Force -Path $BinDir, $EngDir | Out-Null

Expand-Archive -Force "build\win64_cache\deno-win64.zip" -DestinationPath $BinDir
$FfTmp = Join-Path $Root "build\ff_tmp"
Expand-Archive -Force "build\win64_cache\ffmpeg-win64.zip" -DestinationPath $FfTmp
Get-ChildItem -Path $FfTmp -Recurse -Include ffmpeg.exe,ffprobe.exe | Copy-Item -Destination $BinDir -Force
Copy-Item "build\win64_cache\yt-dlp" (Join-Path $EngDir "yt-dlp") -Force

.\.venv-win\Scripts\pyinstaller.exe `
    --noconfirm `
    --windowed `
    --name MediaDownloader `
    --icon assets\icons\mediadownloader.ico `
    --add-data "assets\chime.wav;assets" `
    --add-data "assets\icons\mediadownloader.ico;assets\icons" `
    --add-data "build\win_exe_bin\ffmpeg.exe;bin" `
    --add-data "build\win_exe_bin\ffprobe.exe;bin" `
    --add-data "build\win_exe_bin\deno.exe;bin" `
    --add-data "build\win_exe_engine\yt-dlp;engine" `
    mediadownloader\win_main.py

Write-Host "Built dist\MediaDownloader\MediaDownloader.exe successfully."
