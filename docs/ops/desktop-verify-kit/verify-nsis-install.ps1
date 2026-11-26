param(
  [Parameter(Mandatory = $true)][string]$Installer,
  [string]$ExpectedVersion = '1.5.0',
  [string]$LogDir = 'D:\Chatbot\staging\docs\evidence\v1.5.0\RC2-PREFLIGHT'
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

trap {
  $err = [ordered]@{
    generated_at = (Get-Date -Format o)
    script       = 'verify-nsis-install.ps1'
    error        = $_.Exception.Message
    conclusion   = 'ERROR'
  }
  try { $err | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $LogDir 'nsis-verify-error.json') -Encoding UTF8 } catch {}
  exit 3
}

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$installDir = 'C:\Program Files\Chatbot'
$keyPath = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Chatbot'
$db = 'D:\Chatbot\data\ccp.db'

# NSIS 需要可写的 TEMP；不要继承 DSH 的按次临时目录。
# 不依赖 $env:SystemDrive：提权进程里该变量可能为空，Join-Path 会直接抛
# "Cannot bind argument to parameter 'Path' because it is null"（23:29 已实测）。
$temp = 'C:\ProgramData\ChatbotNsisVerify'
try {
  New-Item -ItemType Directory -Force -Path $temp | Out-Null
} catch {
  $temp = Join-Path $PSScriptRoot 'temp'
  New-Item -ItemType Directory -Force -Path $temp | Out-Null
}
$env:TEMP = $temp
$env:TMP = $temp

Get-Process chatbot-desktop -ErrorAction SilentlyContinue | Stop-Process -Force

$checks = New-Object System.Collections.ArrayList
function Add-Check($name, $ok, $detail) {
  [void]$checks.Add([ordered]@{ name = $name; pass = [bool]$ok; detail = [string]$detail })
}

$beforeHash = $null
if (Test-Path $db) { $beforeHash = (Get-FileHash $db -Algorithm SHA256).Hash }
Add-Check 'admin' $isAdmin ("IsAdmin=" + $isAdmin)
Add-Check 'installer_exists' (Test-Path $Installer) $Installer
if (-not $isAdmin -or -not (Test-Path $Installer)) {
  $out = [ordered]@{ generated_at = (Get-Date -Format o); checks = $checks; pass = 0; fail = $checks.Count; conclusion = 'BLOCKED' }
  $out | ConvertTo-Json -Depth 6 | Set-Content (Join-Path $LogDir 'nsis-verify-result.json') -Encoding UTF8
  exit 2
}

$sw = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process -FilePath $Installer -ArgumentList '/S' -Wait -PassThru
$sw.Stop()
$installSeconds = [Math]::Round($sw.Elapsed.TotalSeconds, 2)
Add-Check 'install_exit_0' ($p.ExitCode -eq 0) ("exit=" + $p.ExitCode + " seconds=" + $installSeconds)
Add-Check 'install_dir_exists' (Test-Path $installDir) $installDir

$exe = $null
foreach ($name in 'Chatbot.exe', 'chatbot-desktop.exe') {
  $candidate = Join-Path $installDir $name
  if (Test-Path $candidate) { $exe = $candidate; break }
}
Add-Check 'main_exe_exists' ([bool]$exe) ([string]$exe)

$fileVersion = $null
if ($exe) { $fileVersion = (Get-Item $exe).VersionInfo.FileVersion }
Add-Check 'exe_version' ($fileVersion -eq $ExpectedVersion) ([string]$fileVersion)

$key = Get-ItemProperty $keyPath -ErrorAction SilentlyContinue
Add-Check 'hklm_key_exists' ([bool]$key) $keyPath
Add-Check 'hklm_display_version' ($key -and $key.DisplayVersion -eq $ExpectedVersion) ([string]$key.DisplayVersion)
Add-Check 'hklm_install_location' ($key -and $key.InstallLocation -match 'Program Files\\Chatbot') ([string]$key.InstallLocation)

$uninstaller = Join-Path $installDir 'uninstall.exe'
Add-Check 'uninstaller_exists' (Test-Path $uninstaller) $uninstaller

$uninstallSeconds = $null
if (Test-Path $uninstaller) {
  $sw2 = [Diagnostics.Stopwatch]::StartNew()
  $p2 = Start-Process -FilePath $uninstaller -ArgumentList '/S' -Wait -PassThru
  $sw2.Stop()
  $uninstallSeconds = [Math]::Round($sw2.Elapsed.TotalSeconds, 2)
  Add-Check 'uninstall_exit_0' ($p2.ExitCode -eq 0) ("exit=" + $p2.ExitCode + " seconds=" + $uninstallSeconds)
} else {
  Add-Check 'uninstall_exit_0' $false 'uninstaller missing'
}
Start-Sleep -Seconds 2
Add-Check 'install_dir_removed' (-not (Test-Path $installDir)) $installDir
Add-Check 'hklm_key_removed' (-not (Test-Path $keyPath)) $keyPath

$afterHash = $null
if (Test-Path $db) { $afterHash = (Get-FileHash $db -Algorithm SHA256).Hash }
Add-Check 'data_db_unchanged' ($beforeHash -eq $afterHash) ("before=" + $beforeHash + " after=" + $afterHash)

$pass = ($checks | Where-Object { $_.pass }).Count
$fail = $checks.Count - $pass
$out = [ordered]@{
  generated_at     = (Get-Date -Format o)
  installer        = (Get-Item $Installer).FullName
  installer_sha256 = (Get-FileHash $Installer -Algorithm SHA256).Hash
  expected_version = $ExpectedVersion
  install_seconds  = $installSeconds
  uninstall_seconds = $uninstallSeconds
  checks           = $checks
  pass             = $pass
  fail             = $fail
  conclusion       = $(if ($fail -eq 0) { 'PASS' } else { 'FAIL' })
}
$out | ConvertTo-Json -Depth 6 | Set-Content (Join-Path $LogDir 'nsis-verify-result.json') -Encoding UTF8
$out | ConvertTo-Json -Depth 6
if ($fail -gt 0) { exit 1 }
