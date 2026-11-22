# W1-04 drill executor: 90 seconds, writes the same release.lock / release-status.json
# contract as D:\Chatbot\ops\release.ps1. Survives the control plane being killed.
param(
    [string]$Tag = 'prod-stable-v1.2.2',
    [switch]$DryRun,
    [switch]$ForceWindow,
    [int]$Seconds = 90
)
$ErrorActionPreference = 'Stop'
$Run = 'D:\Chatbot\staging\run\w1-04'
New-Item -ItemType Directory -Force -Path $Run | Out-Null
$Id = Get-Date -Format 'yyyyMMdd-HHmmss'
$Log = Join-Path $Run ("release-" + $Id + ".log")
$StatusPath = Join-Path $Run 'release-status.json'
$LockPath = Join-Path $Run 'release.lock'
$StartedAt = (Get-Date).ToString('s')
$script:steps = @()

@{ id = $Id; pid = $PID; started_at = $StartedAt; tag = $Tag } | ConvertTo-Json |
    Set-Content -Path $LockPath -Encoding utf8

function Save-Status([string]$state, [string]$step) {
    $obj = [ordered]@{
        id          = $Id
        pid         = $PID
        tag         = $Tag
        previous    = ''
        dry_run     = [bool]$DryRun
        state       = $state
        step        = $step
        steps       = $script:steps
        started_at  = $StartedAt
        updated_at  = (Get-Date).ToString('s')
        finished_at = $script:finishedAt
        exit_code   = $script:exitCode
        error       = ''
        log         = $Log
        drill       = $true
    }
    $tmp = "$StatusPath.tmp"
    $obj | ConvertTo-Json -Depth 6 | Set-Content -Path $tmp -Encoding utf8
    Move-Item -Path $tmp -Destination $StatusPath -Force
}
function Say([string]$line) {
    Add-Content -Path $Log -Value ((Get-Date).ToString('yyyy-MM-dd HH:mm:ss') + ' ' + $line) -Encoding utf8
}
function Step([string]$name) {
    $script:steps += [ordered]@{ at = (Get-Date).ToString('s'); name = $name; ok = $true; detail = 'drill' }
    Say ("step " + $name)
}

$script:finishedAt = $null
$script:exitCode = $null
Say ("=== drill release " + $Tag + " id=" + $Id + " pid=" + $PID + " ===")
Step 'validate'
Save-Status 'starting' 'validate'
Start-Sleep -Seconds 2

Step 'promote'
$script:state = 'promoting'
Save-Status 'promoting' 'promote'
Say 'state=promoting'

$elapsed = 2
while ($elapsed -lt $Seconds) {
    Start-Sleep -Seconds 1
    $elapsed += 1
    if ($elapsed -eq 30) { Step 'smoke'; $script:state = 'smoke'; Save-Status 'smoke' 'smoke'; Say 'state=smoke' }
    elseif ($elapsed -eq 50) { Step 'verify'; $script:state = 'verifying'; Save-Status 'verifying' 'verify'; Say 'state=verifying' }
    elseif (($elapsed % 5) -eq 0) { Save-Status $script:state 'heartbeat'; Say ("heartbeat elapsed=" + $elapsed) }
}

$script:finishedAt = (Get-Date).ToString('s')
$script:exitCode = 0
Step 'done'
Save-Status 'done' 'done'
Say ("=== drill done id=" + $Id + " elapsed=" + $elapsed + " ===")
Remove-Item -Path $LockPath -Force -ErrorAction SilentlyContinue
exit 0
