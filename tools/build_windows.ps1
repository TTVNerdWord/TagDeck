param([switch]$AppOnly)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Build environment missing. Run: py -3.12 -m venv .venv; .venv\Scripts\python.exe -m pip install -r requirements-dev.txt'
}
& $python -c 'import PyInstaller, imageio_ffmpeg' 2>$null
if ($LASTEXITCODE -ne 0) { throw 'Build dependencies missing. Run: .venv\Scripts\python.exe -m pip install -r requirements-dev.txt' }

# Copy the redistributable FFmpeg wheel binary into the app assets so the
# self-contained build does not depend on a system FFmpeg.
$ffmpeg = (& $python -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())").Trim()
if (-not (Test-Path -LiteralPath $ffmpeg)) { throw 'imageio-ffmpeg did not provide an executable.' }
$binDir = Join-Path $root 'assets\bin'
New-Item -ItemType Directory -Force -Path $binDir | Out-Null
Copy-Item -LiteralPath $ffmpeg -Destination (Join-Path $binDir 'ffmpeg.exe') -Force

& $python -m pytest -o addopts='' -q
if ($LASTEXITCODE -ne 0) { throw 'Tests failed; packaging stopped.' }

$dist = Join-Path $root 'dist'
$work = Join-Path $root 'build\pyinstaller'
$spec = Join-Path $root 'build'
$args = @(
    '--noconfirm', '--clean', '--onedir', '--windowed', '--name', 'TagDeck',
    '--icon', (Join-Path $root 'assets\tagdeck.ico'),
    '--version-file', (Join-Path $root 'packaging\version_info.txt'),
    '--add-data', "$root\tagdeck\ui;ui",
    '--add-data', "$root\assets;assets",
    '--add-data', "$root\config.toml;.",
    '--collect-all', 'webview',
    '--exclude-module', 'imageio_ffmpeg',
    '--distpath', $dist,
    '--workpath', $work,
    '--specpath', $spec,
    (Join-Path $root 'run.py')
)
& $python -m PyInstaller @args
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }
Copy-Item -LiteralPath (Join-Path $root 'README.md') -Destination (Join-Path $dist 'TagDeck\README.md') -Force

if ($AppOnly) {
    Write-Host ''
    Write-Host 'App-only build ready for local install (no packages rebuilt).'
    exit 0
}

$packages = Join-Path $root 'packages'
New-Item -ItemType Directory -Force -Path $packages | Out-Null
$zip = Join-Path $packages 'TagDeck-Windows-x64.zip'
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
Compress-Archive -Path (Join-Path $dist 'TagDeck\*') -DestinationPath $zip -CompressionLevel Optimal

$isccCandidates = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno\ISCC.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
    'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
    'C:\Program Files\Inno Setup 6\ISCC.exe'
)
$iscc = $isccCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup 6 (ISCC.exe) was not found. Install Inno Setup 6 first.' }
& $iscc (Join-Path $root 'packaging\TagDeck.iss')
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compile failed.' }

Write-Host ''
Write-Host 'Windows packages:'
Get-ChildItem -LiteralPath $packages -Filter 'TagDeck-*' |
    Select-Object Name, @{Name = 'SizeMB'; Expression = { [math]::Round($_.Length / 1MB, 1) } }, LastWriteTime |
    Format-Table -AutoSize
