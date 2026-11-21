# 保活：每 1 分钟由计划任务触发，发现 node 没跑就把它拉起来。
$ErrorActionPreference = 'SilentlyContinue'
$flag = 'F:\MyApp\eternal\chatbot\data\gateway.enabled'
if (-not (Test-Path $flag)) { exit 0 }
$root = 'F:\MyApp\eternal\chatbot\.tools\snowluma'
$running = Get-CimInstance Win32_Process -Filter "Name='node.exe'" | Where-Object { $_.CommandLine -match 'index\.mjs' }
if ($running) { exit 0 }
Start-Process -FilePath (Join-Path $root 'node.exe') -ArgumentList 'index.mjs' -WorkingDirectory $root -WindowStyle Hidden