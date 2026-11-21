# 启动隔离 staging（8788 控制面 + 3013 假 OneBot）。不碰生产 8787/3000。
[CmdletBinding()]
param(
    [string]$Root = 'D:\Chatbot\staging',
    [int]$Port = 8788,
    [int]$OneBotPort = 3013,
    [switch]$Restart
)

$ErrorActionPreference = 'Stop'
$App = Join-Path $Root 'app'
$Py = 'D:\Chatbot\app\.venv\Scripts\python.exe'
$EnvFile = Join-Path $Root 'config\staging.env'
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

if (-not (Get-NetTCPConnection -LocalPort $OneBotPort -State Listen -ErrorAction SilentlyContinue)) {
    $fake = Start-Process -FilePath $Py -ArgumentList @(
        (Join-Path $App 'scripts\fake_onebot.py'), 'serve',
        '--port', "$OneBotPort", '--token', $env:CCP_ONEBOT_TOKEN,
        '--ccp', "http://127.0.0.1:$Port/api/onebot/event",
        '--ccp-token', $env:CCP_ONEBOT_TOKEN
    ) -WorkingDirectory $App -WindowStyle Hidden -PassThru `
      -RedirectStandardOutput (Join-Path $LogDir 'onebot.log') `
      -RedirectStandardError (Join-Path $LogDir 'onebot.err.log')
    $fake.Id | Set-Content (Join-Path $RunDir 'onebot.pid') -Encoding ascii
    Start-Sleep -Milliseconds 600
}

$ccp = Start-Process -FilePath $Py -ArgumentList @(
    '-m', 'ccp', '--host', '127.0.0.1', '--port', "$Port",
    '--db', (Join-Path $Root 'data\ccp.db'), '--no-mock'
) -WorkingDirectory $App -WindowStyle Hidden -PassThru `
  -RedirectStandardOutput (Join-Path $LogDir 'ccp.log') `
  -RedirectStandardError (Join-Path $LogDir 'ccp.err.log')
$ccp.Id | Set-Content (Join-Path $RunDir 'ccp.pid') -Encoding ascii

for ($i = 0; $i -lt 120; $i++) {
    Start-Sleep -Milliseconds 300
    if ($ccp.HasExited) { throw "staging ccp exited early: $($ccp.ExitCode)" }
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/openapi.json" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -eq 200) {
            $info = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/system/info" -TimeoutSec 3
            if ([string]$info.db_path -notlike "$Root*") { throw "wrong instance: db=$($info.db_path)" }
            Write-Host "[staging] ready port=$Port pid=$($ccp.Id) db=$($info.db_path)" -ForegroundColor Green
            exit 0
        }
    } catch {
        if ($_.Exception.Message -like 'wrong instance*') { throw }
    }
}
throw "staging ccp did not become ready"
