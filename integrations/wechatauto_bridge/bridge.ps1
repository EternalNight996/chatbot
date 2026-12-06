$ErrorActionPreference = 'Stop'
if (-not $env:WECHAT_BRIDGE_TOKEN) { $env:WECHAT_BRIDGE_TOKEN = 'local-only' }
$env:WECHAT_BRIDGE_READONLY = '1'
python .\server.py
