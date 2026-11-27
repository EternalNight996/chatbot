# Stop isolated staging only (8788 + 13002); never touches production 8787.
[CmdletBinding()]
param([string]$Root = 'D:\Chatbot\staging', [int]$Port = 8788, [int]$OneBotPort = 13002)

$ErrorActionPreference = 'Continue'
$RunDir = Join-Path $Root 'run'
$ids = @()
foreach ($name in @('ccp', 'onebot')) {
    $pidFile = Join-Path $RunDir "$name.pid"
    if (Test-Path $pidFile) {
        $procId = 0
        [int]::TryParse((Get-Content $pidFile -ErrorAction SilentlyContinue), [ref]$procId) | Out-Null
        if ($procId -gt 0) { $ids += $procId }
    }
}
foreach ($port in @($Port, $OneBotPort)) {
    $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($listener -and $listener.OwningProcess) { $ids += [int]$listener.OwningProcess }
}
$ids = $ids | Sort-Object -Unique
foreach ($procId in $ids) {
    if ($procId -eq $PID) { continue }
    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    Write-Host "[staging] stopped pid=$procId"
}
foreach ($name in @('ccp', 'onebot')) {
    Remove-Item (Join-Path $RunDir "$name.pid") -Force -ErrorAction SilentlyContinue
}