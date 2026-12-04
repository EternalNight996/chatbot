# 打包 ccp sidecar（PyInstaller），供 Tauri 桌面端调用
# 产物：desktop/dist/ccp/ccp.exe
$ErrorActionPreference = 'Stop'
$desktop = Split-Path -Parent $PSScriptRoot
$app = Split-Path -Parent $desktop
$py = Join-Path $app 'venv\Scripts\python.exe'
$schema = Join-Path $app 'schema'
$config = Join-Path $app 'config'

if (-not (Test-Path $py)) { throw "venv python not found: $py" }
Set-Location $app
$args = @(
  '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir',
  '--name', 'ccp',
  '--paths', (Join-Path $app 'src'),
  '--collect-submodules', 'ccp',
  '--collect-submodules', 'uvicorn',
  '--collect-submodules', 'websockets',
  '--collect-submodules', 'mcp.server',
  '--collect-submodules', 'qrcode',
  '--collect-submodules', 'PIL',
  '--collect-submodules', 'cryptography',
  '--collect-data', 'ccp',
  '--add-data', "$schema;schema",
  '--add-data', "$config;config",
  '--add-data', ((Join-Path $app 'docs\design\v1.5.0-channel') + ';docs\design\v1.5.0-channel'),
  '--distpath', (Join-Path $desktop 'dist'),
  '--workpath', (Join-Path $desktop 'build'),
  '--specpath', $desktop,
  (Join-Path $desktop 'launcher.py')
)
& $py @args
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed: $LASTEXITCODE" }
Write-Host "产物: desktop\dist\ccp\ccp.exe" -ForegroundColor Green
