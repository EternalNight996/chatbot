$ErrorActionPreference = 'Stop'
if (-not $env:WECHAT_BRIDGE_TOKEN) { $env:WECHAT_BRIDGE_TOKEN = 'local-only' }
$env:WECHAT_BRIDGE_READONLY = '1'
$py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }
& $py (Join-Path $PSScriptRoot 'server.py')
