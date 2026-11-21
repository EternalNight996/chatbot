# 一键启动 chatbot（内置 SnowLuma 驱动 / 外部协议端）
#   .\scripts\start.ps1                 # 内置：计划任务模式（推荐，能注入 QQ）
#   .\scripts\start.ps1 -External       # 外部：连已有的 Lagrange/LLBot/NapCat
param(
  [switch]$External,
  [string]$Url = "http://127.0.0.1:3000",
  [string]$Task = "CCP_SnowLuma",
  [string]$Token = $env:CCP_ONEBOT_TOKEN
)
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$env:CCP_MOCK = "0"
$env:CCP_ONEBOT_URL = $Url
if ($Token) { $env:CCP_ONEBOT_TOKEN = $Token }
if ($External) {
  $env:CCP_PROVIDER = "external"
  Write-Host "[start] 外部模式 OneBot = $Url" -ForegroundColor Cyan
} else {
  $env:CCP_PROVIDER = "embedded"
  $env:CCP_GATEWAY_TASK = $Task
  $env:CCP_GATEWAY_READY_URL = "$Url/get_login_info"
  Write-Host "[start] 内置模式（计划任务 $Task）" -ForegroundColor Cyan
}
Write-Host "[start] 面板 http://127.0.0.1:8787" -ForegroundColor Green
& "$root\.venv\Scripts\python.exe" -m ccp --host 127.0.0.1 --port 8787
