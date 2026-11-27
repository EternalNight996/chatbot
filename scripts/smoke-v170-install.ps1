#requires -Version 5.1
<#
v1.7.0 install smoke: silent install -> read version -> start installed sidecar on an
isolated port/data dir -> GET /api/health 200 + version 1.7.0 -> uninstall -> dir removed.

It never touches 127.0.0.1:8787 and never launches the GUI (the GUI would attach to 8787).
Usage:
  powershell -NoProfile -ExecutionPolicy Bypass -File smoke-v170-install.ps1 `
    -PackagePath "F:\...\Chatbot_1.7.0_x64-setup.exe" -ExpectedVersion 1.7.0 `
    -WorkRoot "F:\...\Chatbot-v1.7.0"
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$PackagePath,
    [Parameter(Mandatory = $true)][string]$ExpectedVersion,
    [Parameter(Mandatory = $true)][string]$WorkRoot,
    [int]$Port = 8807,
    [string]$SourceDb = 'D:\Chatbot\data\ccp.db',
    [string]$DataRoot = '',
    [string]$Python = 'D:\Chatbot\app\.venv\Scripts\python.exe'
)

$ErrorActionPreference = 'Stop'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$WorkRoot = [System.IO.Path]::GetFullPath($WorkRoot).TrimEnd('\')
$InstallDir = Join-Path $WorkRoot 'install-test'
$TempDir = Join-Path $WorkRoot 'smoke-temp'
if ([string]::IsNullOrWhiteSpace($DataRoot)) { $DataDir = Join-Path $WorkRoot 'smoke-data' } else { $DataDir = [System.IO.Path]::GetFullPath($DataRoot) }
$LogDir = Join-Path $WorkRoot 'smoke-logs'
$ResultDir = Join-Path $WorkRoot 'smoke-result'
foreach ($d in @($TempDir, $DataDir, $LogDir, $ResultDir)) {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}
$ResultJson = Join-Path $ResultDir 'smoke-result.json'
$MainLog = Join-Path $LogDir "smoke-$stamp.log"

$script:Steps = @()
$script:Errors = @()
$swAll = [System.Diagnostics.Stopwatch]::StartNew()

function Log([string]$Message) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $Message
    Write-Host $line
    Add-Content -Path $MainLog -Value $line -Encoding UTF8
}
function Add-Step([string]$Name, [bool]$Ok, [hashtable]$Detail) {
    $script:Steps += [ordered]@{ name = $Name; pass = $Ok; detail = $Detail }
    if (-not $Ok) { $script:Errors += $Name }
    $level = if ($Ok) { 'PASS' } else { 'FAIL' }
    Log ("$level $Name " + ($Detail | ConvertTo-Json -Compress -Depth 5))
}
function Get-Health([int]$Port) {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/health" -UseBasicParsing -TimeoutSec 5
        return @{ status = [int]$r.StatusCode; body = $r.Content; json = ($r.Content | ConvertFrom-Json) }
    } catch {
        return @{ status = 0; body = $_.Exception.Message; json = $null }
    }
}

$ccpProc = $null
$result = [ordered]@{
    version          = $ExpectedVersion
    started_at       = (Get-Date -Format o)
    package          = $null
    install          = $null
    health           = $null
    system_info      = $null
    uninstall        = $null
    steps            = $null
    errors           = $null
    passed           = $false
}

try {
    Log "==== v$ExpectedVersion install smoke start ===="
    Log "package=$PackagePath work_root=$WorkRoot port=$Port"

    # 1. package
    if (-not (Test-Path $PackagePath)) { throw "package_missing:$PackagePath" }
    $pkg = Get-Item $PackagePath
    $result.package = [ordered]@{
        path   = $pkg.FullName
        bytes  = $pkg.Length
        sha256 = (Get-FileHash $pkg.FullName -Algorithm SHA256).Hash
    }
    Add-Step 'package_present' ($pkg.Length -gt 20000000) @{ bytes = $pkg.Length; sha256 = $result.package.sha256 }

    # 2. silent install
    if (Test-Path $InstallDir) { Remove-Item $InstallDir -Recurse -Force }
    $env:TEMP = $TempDir; $env:TMP = $TempDir
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $inst = Start-Process -FilePath $PackagePath -ArgumentList '/S', "/D=$InstallDir" -Wait -PassThru
    $sw.Stop()
    $exe = Join-Path $InstallDir 'chatbot-desktop.exe'
    $instOk = ($inst.ExitCode -eq 0 -and (Test-Path $exe))
    $vi = $null
    $files = @()
    if ($instOk) {
        $vi = (Get-Item $exe).VersionInfo
        $files = @(Get-ChildItem $InstallDir -Recurse -File)
        $ccpExe = Join-Path $InstallDir 'ccp\ccp.exe'
        $sidecarOk = (Test-Path $ccpExe) -and ((Get-Item $ccpExe).Length -gt 1000000)
        $ccpBytes = if (Test-Path $ccpExe) { (Get-Item $ccpExe).Length } else { 0 }
        $result.install = [ordered]@{
            exit_code       = $inst.ExitCode
            elapsed_s       = [math]::Round($sw.Elapsed.TotalSeconds, 2)
            dir             = $InstallDir
            files           = $files.Count
            bytes           = ($files | Measure-Object Length -Sum).Sum
            file_version    = $vi.FileVersion
            product_version = $vi.ProductVersion
            sidecar_present = $sidecarOk
            sidecar_bytes   = $ccpBytes
        }
        Add-Step 'silent_install' $true $result.install
        Add-Step 'installed_sidecar_present' $sidecarOk @{ path = $ccpExe; bytes = $ccpBytes }
        Add-Step 'installed_version_readback' ($vi.ProductVersion -eq $ExpectedVersion) @{ product_version = $vi.ProductVersion; file_version = $vi.FileVersion }
    } else {
        $result.install = [ordered]@{ exit_code = $inst.ExitCode; elapsed_s = [math]::Round($sw.Elapsed.TotalSeconds, 2); dir = $InstallDir }
        Add-Step 'silent_install' $false $result.install
        throw 'install_failed'
    }

    # 3. isolated DB copy (read-only backup of production DB)
    $dbPath = Join-Path $DataDir 'ccp.db'
    foreach ($suffix in @('', '-wal', '-shm')) { if (Test-Path "$dbPath$suffix") { Remove-Item "$dbPath$suffix" -Force } }
    $copyPy = Join-Path $TempDir 'copy-db.py'
    @'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
con = sqlite3.connect('file:' + src.replace('\\', '/') + '?mode=ro', uri=True)
out = sqlite3.connect(dst)
con.backup(out)
out.close(); con.close()
'@ | Set-Content -Path $copyPy -Encoding UTF8
    & $Python $copyPy $SourceDb $dbPath
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $dbPath)) { throw 'db_copy_failed' }
    Add-Step 'db_copy' $true @{ src = $SourceDb; dst = $dbPath; bytes = (Get-Item $dbPath).Length }

    # 4. start installed sidecar on isolated port
    $busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($busy) { throw "port_in_use:$Port pid=$($busy.OwningProcess)" }
    $ccpExe = Join-Path $InstallDir 'ccp\ccp.exe'
    $env:CCP_DATA_DIR = $DataDir
    $env:CCP_DB = $dbPath
    $env:CCP_MOCK = '0'
    $env:CCP_PROVIDER = 'external'
    $env:CCP_AI_ENABLED = '0'
    $env:CCP_DRIVER_AUTO_START = '0'
    $env:CCP_ONEBOT_URL = ''
    $env:CCP_ONEBOT_TOKEN = ''
    $env:CCP_PORT = "$Port"
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $ccpProc = Start-Process -FilePath $ccpExe -ArgumentList '--host', '127.0.0.1', '--port', "$Port", '--db', $dbPath, '--no-mock', '--log-level', 'info' -WorkingDirectory (Join-Path $InstallDir 'ccp') -RedirectStandardOutput (Join-Path $LogDir 'ccp.out.log') -RedirectStandardError (Join-Path $LogDir 'ccp.err.log') -PassThru
    $health = $null
    $deadline = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $deadline) {
        $health = Get-Health -Port $Port
        if ($health.status -eq 200) { break }
        if ($ccpProc.HasExited) { break }
        Start-Sleep -Milliseconds 500
    }
    $sw.Stop()
    $healthOk = ($health.status -eq 200 -and $null -ne $health.json -and $health.json.ok -eq $true)
    $healthVersion = if ($null -ne $health.json) { [string]$health.json.version } else { '' }
    $result.health = [ordered]@{
        status        = $health.status
        body          = $health.body
        version       = $healthVersion
        elapsed_s     = [math]::Round($sw.Elapsed.TotalSeconds, 2)
        pid           = $ccpProc.Id
        process_alive = (-not $ccpProc.HasExited)
    }
    Add-Step 'start_installed_sidecar' (-not $ccpProc.HasExited) @{ pid = $ccpProc.Id; log = (Join-Path $LogDir 'ccp.err.log') }
    Add-Step 'health_200' $healthOk @{ status = $health.status; body = $health.body }
    Add-Step 'health_version_1_7_0' ($healthVersion -eq $ExpectedVersion) @{ version = $healthVersion; expected = $ExpectedVersion }

    # 5. /api/system/info version readback
    try {
        $si = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/system/info" -UseBasicParsing -TimeoutSec 10
        $sij = $si.Content | ConvertFrom-Json
        $result.system_info = [ordered]@{ status = [int]$si.StatusCode; version = $sij.version; mock = $sij.mock }
        Add-Step 'system_info_version_1_7_0' ($si.StatusCode -eq 200 -and [string]$sij.version -eq $ExpectedVersion) $result.system_info
    } catch {
        Add-Step 'system_info_version_1_7_0' $false @{ error = $_.Exception.Message }
    }

    # 6. stop sidecar
    if ($ccpProc -and -not $ccpProc.HasExited) {
        Stop-Process -Id $ccpProc.Id -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
    }
    Add-Step 'sidecar_stopped' ($ccpProc.HasExited) @{ pid = $ccpProc.Id }

    # 7. uninstall
    $uninst = Join-Path $InstallDir 'uninstall.exe'
    if (-not (Test-Path $uninst)) { throw 'uninstaller_missing' }
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $u = Start-Process -FilePath $uninst -ArgumentList '/S' -WorkingDirectory $TempDir -Wait -PassThru
    $sw.Stop()
    $removed = $false
    $deadline = (Get-Date).AddSeconds(60)
    while ((Get-Date) -lt $deadline) {
        if (-not (Test-Path $InstallDir)) { $removed = $true; break }
        Start-Sleep -Milliseconds 500
    }
    if (-not $removed -and (Test-Path $InstallDir)) {
        $left = @(Get-ChildItem $InstallDir -Recurse -File -ErrorAction SilentlyContinue)
        if ($left.Count -eq 0) { $removed = $true }
    }
    $result.uninstall = [ordered]@{
        exit_code   = $u.ExitCode
        elapsed_s   = [math]::Round($sw.Elapsed.TotalSeconds, 2)
        dir_removed = $removed
    }
    Add-Step 'silent_uninstall' ($u.ExitCode -eq 0) @{ exit_code = $u.ExitCode; elapsed_s = $result.uninstall.elapsed_s }
    Add-Step 'uninstall_dir_removed' $removed @{ dir = $InstallDir }
} catch {
    Log ("ABORT: " + $_.Exception.Message)
    $script:Errors += ("abort:" + $_.Exception.Message)
} finally {
    if ($ccpProc -and -not $ccpProc.HasExited) {
        Stop-Process -Id $ccpProc.Id -Force -ErrorAction SilentlyContinue
    }
    $env:CCP_ONEBOT_URL = $null
    $env:CCP_ONEBOT_TOKEN = $null
    $swAll.Stop()
    $result.timed_out = $false
    $result.steps = $script:Steps
    $result.errors = $script:Errors
    $result.passed = ($script:Errors.Count -eq 0)
    $result.elapsed_s = [math]::Round($swAll.Elapsed.TotalSeconds, 2)
    $result.finished_at = (Get-Date -Format o)
    $result | ConvertTo-Json -Depth 8 | Set-Content -Path $ResultJson -Encoding UTF8
    Log "result=$ResultJson passed=$($result.passed) errors=$($script:Errors -join ';')"
}

if ($result.passed) { exit 0 } else { exit 1 }
