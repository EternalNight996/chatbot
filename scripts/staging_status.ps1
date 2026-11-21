# Read-only staging status; prints no tokens, no group numbers, no message contents.
[CmdletBinding()]
param([string]$Root = 'D:\Chatbot\staging', [int]$Port = 8788, [int]$OneBotPort = 13002)

$ErrorActionPreference = 'Continue'
Write-Host "staging root: $Root"
try {
    $info = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/system/info" -TimeoutSec 3
    Write-Host ("ccp: version={0} mock={1} db={2}" -f $info.version, $info.mock, $info.db_path)
} catch {
    Write-Host "ccp: unreachable on $Port"
}
try {
    $bots = (Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/fleet/bots" -TimeoutSec 3).items
    foreach ($bot in $bots) {
        Write-Host ("bot: state={0} groups={1}" -f $bot.work_state, @($bot.config.groups).Count)
    }
} catch {}
$ports = @(Get-NetTCPConnection -State Listen -LocalPort $Port, $OneBotPort -ErrorAction SilentlyContinue)
foreach ($p in $ports) { Write-Host ("listen: {0}:{1} pid={2}" -f $p.LocalAddress, $p.LocalPort, $p.OwningProcess) }
if (-not $ports) { Write-Host "listen: none" }