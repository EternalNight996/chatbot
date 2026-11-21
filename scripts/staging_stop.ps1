# 停止隔离 staging；只按 staging 目录里的 pid 文件杀，不碰生产。
[CmdletBinding()]
param([string]$Root = 'D:\Chatbot\staging')

$ErrorActionPreference = 'Continue'
$RunDir = Join-Path $Root 'run'
foreach ($name in @('ccp', 'onebot')) {
    $pidFile = Join-Path $RunDir "$name.pid"
    if (-not (Test-Path $pidFile)) { continue }
    $procId = 0
    [int]::TryParse((Get-Content $pidFile -ErrorAction SilentlyContinue), [ref]$procId) | Out-Null
    if ($procId -gt 0) {
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        Write-Host "[staging] stopped $name pid=$procId"
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}
