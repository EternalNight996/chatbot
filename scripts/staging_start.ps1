# Start isolated staging (8788 control plane + 13002 fake OneBot). Never touches production 8787/3000.
[CmdletBinding()]
param(
    [string]$Root = 'D:\Chatbot\staging',
    [int]$Port = 8788,
    [int]$OneBotPort = 13002,
    [switch]$Restart
)

$ErrorActionPreference = 'Stop'
$App = $Root
$Py = Join-Path $Root '.venv\Scripts\python.exe'
$EnvFile = Join-Path $Root 'config\ccp.env'
$LogDir = Join-Path $Root 'logs'
$RunDir = Join-Path $Root 'run'
New-Item -ItemType Directory -Force -Path $LogDir, $RunDir | Out-Null

if ($Restart) { & (Join-Path $PSScriptRoot 'staging_stop.ps1') -Root $Root }

try {
    $info = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/system/info" -TimeoutSec 2
    if ([string]$info.db_path -like "$Root*") {
        Write-Host "[staging] already running on $Port (db=$($info.db_path))" -ForegroundColor Cyan
        exit 0
    }
    throw "port $Port is held by another instance: db=$($info.db_path)"
} catch {
    if ($_.Exception.Message -like 'port * is held*') { throw }
}

if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "port $Port is busy by an unknown process"
}

Get-Content $EnvFile -Encoding utf8 | ForEach-Object {
    if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
        [Environment]::SetEnvironmentVariable($matches[1], $matches[2].Trim(), 'Process')
    }
}
$env:CCP_PORT = "$Port"
$env:CCP_ONEBOT_URL = "http://127.0.0.1:$OneBotPort"
$env:PYTHONPATH = (Join-Path $App 'src')

# memory-eternal：内嵌记忆引擎（专用端口/专用 DB），控制面只走 HTTP。
$memVault = 'D:\Chatbot\data\memory-eternal-chatbot'
$memScript = Join-Path $PSScriptRoot 'start_memory_eternal.ps1'
if (Test-Path $memScript) { & powershell -NoProfile -ExecutionPolicy Bypass -File $memScript -Port 18792 -Vault $memVault -DbFile chatbot-memory.db }
$env:CCP_MEMORY_ETERNAL = '1'
$env:CCP_MEMORY_ETERNAL_URL = 'http://127.0.0.1:18792'
$env:CCP_MEMORY_ETERNAL_VAULT = $memVault
$env:CCP_MEMORY_ETERNAL_DB = 'chatbot-memory.db'

if (-not (Get-NetTCPConnection -LocalPort $OneBotPort -State Listen -ErrorAction SilentlyContinue)) {
    $fake = Start-Process -FilePath $Py -ArgumentList @(
        (Join-Path $App 'scripts\fake_onebot.py'), 'serve',
        '--port', "$OneBotPort", '--token', $env:CCP_ONEBOT_TOKEN,
        '--ccp', "http://127.0.0.1:$Port/api/onebot/event",
        '--ccp-token', $env:CCP_ONEBOT_TOKEN
    ) -WorkingDirectory $App -WindowStyle Hidden -PassThru `
      -RedirectStandardOutput (Join-Path $LogDir 'onebot.log') `
      -RedirectStandardError (Join-Path $LogDir 'onebot.err.log')
    Start-Sleep -Milliseconds 800
    $obOwner = (Get-NetTCPConnection -LocalPort $OneBotPort -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1).OwningProcess
    if ($obOwner) { $obOwner | Set-Content (Join-Path $RunDir 'onebot.pid') -Encoding ascii }
}

$ccp = Start-Process -FilePath $Py -ArgumentList @(
    '-m', 'ccp', '--host', '127.0.0.1', '--port', "$Port",
    '--db', (Join-Path $Root 'data\ccp.db'), '--no-mock'
) -WorkingDirectory $App -WindowStyle Hidden -PassThru `
  -RedirectStandardOutput (Join-Path $LogDir 'ccp.log') `
  -RedirectStandardError (Join-Path $LogDir 'ccp.err.log')
for ($i = 0; $i -lt 120; $i++) {
    Start-Sleep -Milliseconds 300
    if ($ccp.HasExited) { throw "staging ccp exited early: $($ccp.ExitCode)" }
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/openapi.json" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -eq 200) {
            $info = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/system/info" -TimeoutSec 3
            if ([string]$info.db_path -notlike "$Root*") { throw "wrong instance: db=$($info.db_path)" }
            $owner = (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1).OwningProcess
            if ($owner) { $owner | Set-Content (Join-Path $RunDir 'ccp.pid') -Encoding ascii }
            Write-Host "[staging] ready port=$Port pid=$($ccp.Id) db=$($info.db_path)" -ForegroundColor Green
            exit 0
        }
    } catch {
        if ($_.Exception.Message -like 'wrong instance*') { throw }
    }
}
throw "staging ccp did not become ready"