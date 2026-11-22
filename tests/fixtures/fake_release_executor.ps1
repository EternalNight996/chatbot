param(
    [string]$Tag = 'prod-stable-v1.0.0',
    [switch]$DryRun,
    [switch]$ForceWindow,
    [int]$Seconds = 2
)
$ErrorActionPreference = 'Stop'
$Run = $env:CCP_TEST_RUN_DIR
if (-not $Run) { throw 'CCP_TEST_RUN_DIR is required' }
New-Item -ItemType Directory -Force -Path $Run | Out-Null
$Id = Get-Date -Format 'yyyyMMdd-HHmmss'
$Log = Join-Path $Run ("release-" + $Id + ".log")
$StatusPath = Join-Path $Run 'release-status.json'
$LockPath = Join-Path $Run 'release.lock'
$StartedAt = (Get-Date).ToString('s')
@{ id = $Id; pid = $PID; started_at = $StartedAt } | ConvertTo-Json | Set-Content -Path $LockPath -Encoding utf8

function Save-Status([string]$state) {
    $obj = [ordered]@{
        id         = $Id
        pid        = $PID
        tag        = $Tag
        state      = $state
        dry_run    = [bool]$DryRun
        started_at = $StartedAt
        updated_at = (Get-Date).ToString('s')
        log        = $Log
    }
    $tmp = "$StatusPath.tmp"
    $obj | ConvertTo-Json | Set-Content -Path $tmp -Encoding utf8
    Move-Item -Path $tmp -Destination $StatusPath -Force
}
function Say([string]$line) {
    Add-Content -Path $Log -Value ((Get-Date).ToString('yyyy-MM-dd HH:mm:ss') + ' ' + $line) -Encoding utf8
}
Save-Status 'starting'
Say ("start id=" + $Id + " pid=" + $PID + " tag=" + $Tag)
Start-Sleep -Seconds 1
Save-Status 'promoting'
Say 'promoting'
Start-Sleep -Seconds 1
Save-Status 'smoke'
Say 'smoke'
Start-Sleep -Seconds $Seconds
Save-Status 'done'
Say 'done'
Remove-Item -Path $LockPath -Force -ErrorAction SilentlyContinue
