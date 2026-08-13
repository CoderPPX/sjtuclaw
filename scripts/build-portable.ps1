param(
  [string]$Version = "0.1.0",
  [switch]$Clean
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$release = Join-Path $root "release\TJUclaw-$Version-windows-portable"
$dist = Join-Path $root "dist\TJUclaw"

if ($Clean) {
  Remove-Item -LiteralPath $release -Recurse -Force -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath (Join-Path $root "build\TJUclaw") -Recurse -Force -ErrorAction SilentlyContinue
}

Push-Location $root
try {
  python -m PyInstaller --noconfirm --clean --windowed --onedir --name TJUclaw `
    --add-data "app/webgui;app/webgui" `
    --add-data "data/tongji;data/tongji" `
    --collect-all PyQt6 `
    --collect-submodules app --collect-submodules agent --collect-submodules gateway `
    app/webgui/__main__.py

  New-Item -ItemType Directory -Force -Path $release | Out-Null
  Copy-Item -Path (Join-Path $dist "*") -Destination $release -Recurse -Force
  New-Item -ItemType Directory -Force -Path (Join-Path $release "data\tongji") | Out-Null
  Copy-Item data\tongji\wlc.offline.json -Destination (Join-Path $release "data\tongji") -Force
  New-Item -ItemType Directory -Force -Path (Join-Path $release "config") | Out-Null
  Copy-Item config\*.example.json -Destination (Join-Path $release "config") -Force
  Copy-Item config\*.example.md -Destination (Join-Path $release "config") -Force
  Copy-Item config\models.example.json (Join-Path $release "config\models.json") -Force
  Copy-Item config\runtime.example.json (Join-Path $release "config\runtime.json") -Force
  Copy-Item config\documents.example.json (Join-Path $release "config\documents.json") -Force
  Copy-Item config\system_prompt.example.md (Join-Path $release "config\system_prompt.md") -Force
  Copy-Item config\soul.example.md (Join-Path $release "config\soul.md") -Force
  if (Test-Path config\workflows\shuiyuan-deepsearch.example.json) {
    New-Item -ItemType Directory -Force -Path (Join-Path $release "config\workflows") | Out-Null
    Copy-Item config\workflows\shuiyuan-deepsearch.example.json -Destination (Join-Path $release "config\workflows") -Force
  }
  Copy-Item TJUCLAW.md -Destination (Join-Path $release "README.md") -Force
  $firstRun = "TJUclaw $Version Windows portable release`r`n`r`n1. Open config\models.json and enter your API key.`r`n2. Double-click TJUclaw.exe to start.`r`n`r`nNever upload config\models.json, config\canvas.json, or data\ to GitHub."
  $firstRun | Set-Content -Encoding utf8 (Join-Path $release "FIRST_RUN.txt")
  Compress-Archive -Path (Join-Path $release "*") -DestinationPath (Join-Path $root "release\TJUclaw-$Version-windows-portable.zip") -Force
  Write-Host "Portable release created: $release"
} finally { Pop-Location }
