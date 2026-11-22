# 稳定版替换脚本：记录状态 → 停服 → 切 annotated tag → 起服 → 校验 → 失败自动回滚。
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\promote_stable.ps1 `
#       -Tag prod-stable-v1.0.4 -PreviousTag prod-stable-v1.0.3
#
# 只在 02:00–04:00 执行；P0 提前必须由小梦明确同意并加 -ForceWindow。
# 本脚本不 push、不改 groups、不把机器人置 paused；校验失败自动切回 PreviousTag。

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Tag,
    [string]$PreviousTag = '',
    [string]$App = 'D:\Chatbot\app',
    [string]$Root = 'D:\Chatbot',
    [string]$Gate = 'D:\Chatbot\ops\gate\deploy_gate.py',
    [switch]$ForceWindow,
    [switch]$SkipSmoke
)

$ErrorActionPreference = 'Stop'
$Py = Join-Path $App '.venv\Scripts\python.exe'
$State = Join-Path $Root 'run\deploy-state.json'
$PromoteState = Join-Path $Root 'run\promote-state.json'
$StartScript = Join-Path $Root 'scripts\start-chatbot.ps1'

function Get-Head { (& git -C $App rev-parse HEAD).Trim() }
function Resolve-Tag([string]$name) {
    $type = (& git -C $App cat-file -t $name 2>$null)
    if ($type -ne 'tag') { throw "annotated tag required: $name (type=$type)" }
    return (& git -C $App rev-parse "$name^{commit}").Trim()
}

$now = Get-Date
if (-not $ForceWindow -and -not ($now.Hour -ge 2 -and $now.Hour -lt 4)) {
    throw "outside deployment window 02:00-04:00 (now $($now.ToString('HH:mm'))); use -ForceWindow only with written approval"
}
if (-not (Test-Path $StartScript)) { throw "start script missing: $StartScript" }
if (-not (Test-Path $Gate)) { throw "pinned deploy gate missing: $Gate" }

$status = (& git -C $App status --porcelain)
if ($status) { throw "production working tree is not clean: $status" }

$target = Resolve-Tag $Tag
$current = Get-Head
$previous = if ($PreviousTag) { Resolve-Tag $PreviousTag } else { $current }
if ($target -eq $current) { throw "already at $Tag ($target); nothing to promote" }
if ($target -eq $previous) { throw "target and previous tag resolve to the same commit" }

New-Item -ItemType Directory -Force -Path (Split-Path $State) | Out-Null
$before = @{ tag = $Tag; target = $target; previous_tag = $PreviousTag; previous = $previous; started_at = $now.ToString('s') }
$before | ConvertTo-Json | Set-Content $PromoteState -Encoding utf8

# 1) 记录当前 work_state / groups（只读）
& $Py $Gate --state $State record
if ($LASTEXITCODE -ne 0) { throw "deploy_gate record failed: $LASTEXITCODE" }

function Stop-Ccp {
    $pidFile = Join-Path $Root 'run\ccp.pid'
    if (-not (Test-Path $pidFile)) { return }
    $procId = 0
    [int]::TryParse((Get-Content $pidFile -ErrorAction SilentlyContinue), [ref]$procId) | Out-Null
    if ($procId -gt 0) {
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        for ($i = 0; $i -lt 40; $i++) {
            if (-not (Get-NetTCPConnection -LocalPort 8787 -State Listen -ErrorAction SilentlyContinue)) { break }
            Start-Sleep -Milliseconds 250
        }
    }
}

function Start-Ccp { & $StartScript }

function Test-Ports {
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort 8787, 3000, 3001, 5099 -ErrorAction SilentlyContinue)
    $bad = @($listeners | Where-Object { $_.LocalAddress -ne '127.0.0.1' })
    return @{ ok = ($listeners.Count -ge 4 -and $bad.Count -eq 0); listeners = $listeners.Count; off_loopback = $bad.Count }
}

function Restore-Previous {
    Write-Host "[rollback] switching back to $previous" -ForegroundColor Yellow
    & git -C $App -c core.hooksPath= switch --detach $previous | Out-Null
    Stop-Ccp
    Start-Ccp
    & $Py $Gate --state $State verify
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        Write-Host "[rollback] verify still failing (exit=$code); manual intervention required" -ForegroundColor Red
    } else {
        Write-Host "[rollback] previous state restored" -ForegroundColor Yellow
    }
    return $code
}

$failed = $false
try {
    Stop-Ccp
    & git -C $App -c core.hooksPath= switch --detach $target | Out-Null
    if ((Get-Head) -ne $target) { throw "checkout mismatch: expected $target, got $(Get-Head)" }
    Start-Ccp
    Write-Host "[promote] waiting for gateway ready (up to 60s)..." -ForegroundColor Cyan
    $gwReady = $false
    for ($i = 0; $i -lt 60; $i++) {
        try {
            $gw = Invoke-RestMethod -Uri 'http://127.0.0.1:8787/api/gateway/status' -TimeoutSec 5
            if ($gw.ready) { $gwReady = $true; break }
        } catch {}
        Start-Sleep -Seconds 1
    }
    if (-not $gwReady) { throw "gateway not ready after 60s" }

    & $Py $Gate --state $State verify
    if ($LASTEXITCODE -ne 0) { throw "deploy_gate verify failed: $LASTEXITCODE" }

    $ports = Test-Ports
    if (-not $ports.ok) { throw "ports not loopback/complete: $($ports | ConvertTo-Json -Compress)" }

    if (-not $SkipSmoke) {
        & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $App 'scripts\smoke.ps1')
        if ($LASTEXITCODE -ne 0) { throw "read-only smoke failed: $LASTEXITCODE" }
    }
} catch {
    $failed = $true
    Write-Host "[fail] $($_.Exception.Message)" -ForegroundColor Red
    $rollbackCode = Restore-Previous
    $before | Add-Member -NotePropertyName failed_at -NotePropertyValue ((Get-Date).ToString('s')) -Force
    $before | Add-Member -NotePropertyName error -NotePropertyValue $_.Exception.Message -Force
    $before | Add-Member -NotePropertyName rollback_verify_exit -NotePropertyValue $rollbackCode -Force
    $before | ConvertTo-Json | Set-Content $PromoteState -Encoding utf8
    throw "promotion aborted and rolled back (verify exit=$rollbackCode)"
}

$after = @{
    tag = $Tag
    target = $target
    previous = $previous
    promoted_at = (Get-Date).ToString('s')
    gate = 'verify exit 0'
    head = Get-Head
}
$after | ConvertTo-Json | Set-Content $PromoteState -Encoding utf8
Write-Host "[ok] promoted $Tag ($target); previous=$previous" -ForegroundColor Green
