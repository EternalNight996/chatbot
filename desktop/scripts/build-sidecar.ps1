# 打包 ccp sidecar（PyInstaller），供 Tauri 桌面端调用
# 产物：desktop/dist/ccp/ccp.exe
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location (Join-Path $root '..')
$schema = Join-Path (Get-Location) 'schema'
$config = Join-Path (Get-Location) 'config'

.\venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir ^
  --name ccp ^
  --paths src ^
  --collect-submodules uvicorn --collect-submodules websockets --collect-submodules mcp.server ^
  --collect-data ccp ^
  --add-data "$schema;schema" ^
  --add-data "$config;config" ^
  --distpath desktop\dist --workpath desktop\build --specpath desktop ^
  desktop\launcher.py

Write-Host '产物: desktop\dist\ccp\ccp.exe' -ForegroundColor Green
