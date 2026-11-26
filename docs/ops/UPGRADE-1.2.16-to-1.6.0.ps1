#requires -Version 5.1
<#
Chatbot 1.2.16 -> 1.6.0 生产升级脚本（只写不执行）
默认/显式 -WhatIf 只演练并写日志；真实执行必须 -Execute 且管理员。
顺序：备份 data/client/注册表/菜单 -> 停 8787 -> 卸载 1.2.16 -> 静默安装 1.6.0 -> 启动 1.6.0 -> 12 接口 -> 失败回滚。
#>
param(
    [switch]$Execute,
    [switch]$WhatIf,
    [string]$PackagePath = "D:\Chatbot\worktrees\port-v160-ui\desktop\dist-v1.6.0\Chatbot_1.6.0_x64-setup.exe",
    [string]$InstallDir = "",
    [string]$DataDir = "D:\Chatbot\data",
    [string]$LegacyBackendExe = "D:\Chatbot\app\.venv\Scripts\chatbot-ccp.exe",
    [string]$LegacyBackendWorkingDir = "D:\Chatbot\app",
    [string]$Python = "D:\Chatbot\app\.venv\Scripts\python.exe",
    [string]$BackupRoot = "D:\Chatbot\backups\upgrade-1.6.0",
    [string]$DryRunLog = "D:\Chatbot\staging\docs\evidence\v1.6.0\logs\upgrade-dryrun.log",
    [int]$Port = 8787,
    [int]$HealthTimeoutSec = 120
)

$ErrorActionPreference = "Stop"
if ($Execute -and $WhatIf) { throw "-Execute and -WhatIf are mutually exclusive" }
$DryRun = -not $Execute
if ([string]::IsNullOrWhiteSpace($InstallDir)) { $InstallDir = Join-Path $env:LOCALAPPDATA "Chatbot" }
$InstallDir = [IO.Path]::GetFullPath($InstallDir).TrimEnd("\")
$DataDir = [IO.Path]::GetFullPath($DataDir).TrimEnd("\")
$PackagePath = [IO.Path]::GetFullPath($PackagePath)
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$LogDir = "D:\Chatbot\staging\docs\evidence\v1.6.0\logs"
if ($DryRun) { $LogPath = $DryRunLog } else { $LogPath = Join-Path $LogDir ("upgrade-execute-" + $stamp + ".log") }
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $LogPath) | Out-Null
$script:NewCcp = $null
$script:Checks = @()

function Write-Log {
    param([string]$Message)
    $line = "[" + (Get-Date -Format "yyyy-MM-dd HH:mm:ss") + "] " + $Message
    Add-Content -Path $LogPath -Value $line -Encoding UTF8
    Write-Host $line
}

function Get-PortPid {
    param([int]$P)
    $c = Get-NetTCPConnection -LocalPort $P -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $c) { return [int]$c.OwningProcess }
    return $null
}

function Get-Legacy {
    $key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Chatbot"
    if (-not (Test-Path $key)) { return $null }
    $p = Get-ItemProperty $key
    $uninstall = [string]$p.UninstallString
    $uninstall = $uninstall.Trim([char]34)
    $install = [string]$p.InstallLocation
    $install = $install.Trim([char]34)
    $startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Chatbot.lnk"
    $desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "Chatbot.lnk"
    return [pscustomobject]@{
        Key = $key
        Version = [string]$p.DisplayVersion
        InstallLocation = $install
        UninstallString = $uninstall
        StartMenu = $startMenu
        Desktop = $desktop
    }
}

function Invoke-Api {
    param([string]$Method, [string]$Path, [string]$Body = "")
    $uri = "http://127.0.0.1:" + $Port + $Path
    $req = @{ Uri = $uri; Method = $Method; UseBasicParsing = $true; TimeoutSec = 10 }
    if ($Body -ne "") { $req["Body"] = $Body; $req["ContentType"] = "application/json" }
    try {
        $r = Invoke-WebRequest @req
        return [pscustomobject]@{ Status = [int]$r.StatusCode; Body = [string]$r.Content; Headers = $r.Headers }
    } catch {
        $status = 0
        try { if ($null -ne $_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode } } catch {}
        return [pscustomobject]@{ Status = $status; Body = ""; Headers = @{} }
    }
}

function Wait-Ready {
    param([int]$Seconds)
    for ($i = 0; $i -lt $Seconds; $i++) {
        $r = Invoke-Api "GET" "/api/system/info"
        if ($r.Status -eq 200) {
            try { return ($r.Body | ConvertFrom-Json) } catch {}
        }
        Start-Sleep -Milliseconds 500
    }
    return $null
}

function Get-HealthChecks {
    $checks = @()
    $r = Invoke-Api "GET" "/api/system/info"
    $j = $null
    try { $j = $r.Body | ConvertFrom-Json } catch {}
    $ok = ($r.Status -eq 200 -and $null -ne $j -and $j.version -eq "1.6.0" -and $j.mock -eq $false)
    $checks += [pscustomobject]@{ Name = "system_info"; Ok = $ok }

    $r = Invoke-Api "GET" "/v160-admin"
    $checks += [pscustomobject]@{ Name = "admin_page"; Ok = ($r.Status -eq 200 -and $r.Body -match "Chatbot v1\.6\.0") }
    $r = Invoke-Api "GET" "/static/v160-admin.js"
    $checks += [pscustomobject]@{ Name = "admin_js"; Ok = ($r.Status -eq 200 -and $r.Body.Length -gt 1000) }

    $r = Invoke-Api "GET" "/api/groups"
    $g = $null
    try { $g = $r.Body | ConvertFrom-Json } catch {}
    $row = $null
    if ($null -ne $g) { $row = @($g.items | Where-Object { [string]$_.group_id -eq "984074316" }) | Select-Object -First 1 }
    $features = @()
    if ($null -ne $row) { $features = @($row.allowed_features) }
    $hasReply = $features -contains "reply"
    $policyOk = ($null -ne $row -and $null -ne $row.policy)
    $replyOk = ($null -ne $row -and $row.reply_allowed -eq $true)
    $checks += [pscustomobject]@{ Name = "groups_984074316_policy"; Ok = ($r.Status -eq 200 -and $hasReply -and $policyOk -and $replyOk) }

    $botId = ""
    if ($null -ne $row -and $null -ne $row.bot_id) { $botId = [string]$row.bot_id }
    $r = Invoke-Api "GET" "/api/fleet/bots"
    $bots = $null
    try { $bots = $r.Body | ConvertFrom-Json } catch {}
    if ($botId -eq "" -and $null -ne $bots -and @($bots.items).Count -gt 0) { $botId = [string]$bots.items[0].id }
    $checks += [pscustomobject]@{ Name = "fleet_bots"; Ok = ($r.Status -eq 200 -and $null -ne $bots -and @($bots.items).Count -ge 1) }

    $r = Invoke-Api "GET" "/api/billing/usage?days=30"
    $checks += [pscustomobject]@{ Name = "billing_usage"; Ok = ($r.Status -eq 200) }
    $r = Invoke-Api "GET" "/api/ai/local-models"
    $checks += [pscustomobject]@{ Name = "ai_local_models"; Ok = ($r.Status -eq 200) }
    $r = Invoke-Api "GET" "/api/accounts/preview?platform=onebot&endpoint=http%3A%2F%2F127.0.0.1%3A3011&uin=10001"
    $checks += [pscustomobject]@{ Name = "accounts_preview_get"; Ok = ($r.Status -eq 200) }

    if ($botId -ne "") {
        $encoded = [uri]::EscapeDataString($botId)
        $r = Invoke-Api "GET" ("/api/bots/" + $encoded + "/config")
        $checks += [pscustomobject]@{ Name = "bot_config"; Ok = ($r.Status -eq 200) }
        $r = Invoke-Api "GET" ("/api/bots/" + $encoded + "/persona")
        $checks += [pscustomobject]@{ Name = "bot_persona"; Ok = ($r.Status -eq 200) }
    } else {
        $checks += [pscustomobject]@{ Name = "bot_config"; Ok = $false }
        $checks += [pscustomobject]@{ Name = "bot_persona"; Ok = $false }
    }

    $r = Invoke-Api "GET" "/api/qr.svg?data=upgrade"
    $ct = ""
    try { if ($null -ne $r.Headers -and $null -ne $r.Headers["Content-Type"]) { $ct = [string]$r.Headers["Content-Type"] } } catch {}
    $checks += [pscustomobject]@{ Name = "qr_svg"; Ok = ($r.Status -eq 200 -and $ct -match "image/svg\+xml") }
    $r = Invoke-Api "GET" "/openapi.json"
    $checks += [pscustomobject]@{ Name = "openapi"; Ok = ($r.Status -eq 200) }
    return $checks
}

function Backup-Data {
    param([string]$BackupDir)
    $dest = Join-Path $BackupDir "data"
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    $sourceDb = Join-Path $DataDir "ccp.db"
    $destDb = Join-Path $dest "ccp.db"
    Get-ChildItem $DataDir -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -notmatch "^ccp\.db" } | ForEach-Object {
        Copy-Item $_.FullName (Join-Path $dest $_.Name) -Recurse -Force
    }
    if (-not (Test-Path $Python)) { throw ("python_missing:" + $Python) }
    $pyFile = Join-Path $BackupDir "backup-db.py"
    $pyCode = @'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
con = sqlite3.connect("file:" + src.replace("\\", "/") + "?mode=ro", uri=True)
out = sqlite3.connect(dst)
con.backup(out)
out.close()
con.close()
'@
    Set-Content -Path $pyFile -Value $pyCode -Encoding UTF8
    & $Python $pyFile $sourceDb $destDb
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $destDb)) { throw "db_online_backup_failed" }
    return (Get-FileHash $destDb -Algorithm SHA256).Hash
}

function Stop-NewCcp {
    if ($null -ne $script:NewCcp -and -not $script:NewCcp.HasExited) {
        Stop-Process -Id $script:NewCcp.Id -Force -ErrorAction SilentlyContinue
        try { $script:NewCcp.WaitForExit(10000) | Out-Null } catch {}
        Write-Log ("stopped new ccp pid=" + $script:NewCcp.Id)
    }
}

function Rollback {
    param([string]$BackupDir, [string]$OldDataHash)
    Write-Log "ROLLBACK started"
    try {
        Stop-NewCcp
        $newUninst = Join-Path $InstallDir "uninstall.exe"
        if (Test-Path $newUninst) { Start-Process -FilePath $newUninst -ArgumentList "/S" -WorkingDirectory (Split-Path $newUninst) -Wait -PassThru | Out-Null }
        if (Test-Path $InstallDir) { Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue }
        if (Test-Path (Join-Path $BackupDir "client")) { Copy-Item (Join-Path $BackupDir "client") $InstallDir -Recurse -Force }
        if (Test-Path (Join-Path $BackupDir "data")) {
            if (Test-Path $DataDir) { Remove-Item $DataDir -Recurse -Force -ErrorAction SilentlyContinue }
            Copy-Item (Join-Path $BackupDir "data") $DataDir -Recurse -Force
        }
        $regFile = Join-Path $BackupDir "Chatbot-uninstall.reg"
        if (Test-Path $regFile) { Start-Process -FilePath "reg.exe" -ArgumentList @("import",$regFile) -Wait -PassThru -WindowStyle Hidden | Out-Null }
        $menuFile = Join-Path $BackupDir "Chatbot.lnk"
        $deskFile = Join-Path $BackupDir "Chatbot-desktop.lnk"
        $menu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Chatbot.lnk"
        $desk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Chatbot.lnk"
        if (Test-Path $menuFile) { Copy-Item $menuFile $menu -Force }
        if (Test-Path $deskFile) { Copy-Item $deskFile $desk -Force }
        if (Test-Path $LegacyBackendExe) {
            $env:CCP_DATA_DIR = $DataDir
            $env:CCP_DB = Join-Path $DataDir "ccp.db"
            $env:CCP_MOCK = "0"
            $legacy = Start-Process -FilePath $LegacyBackendExe -ArgumentList @("-m","ccp","--host","127.0.0.1","--port","$Port") -WorkingDirectory $LegacyBackendWorkingDir -RedirectStandardOutput (Join-Path $BackupDir "legacy-ccp.out.log") -RedirectStandardError (Join-Path $BackupDir "legacy-ccp.err.log") -PassThru
            $info = Wait-Ready 60
            if ($null -eq $info) { throw "legacy_backend_not_ready" }
            Write-Log ("rollback ready version=" + $info.version + " pid=" + $legacy.Id)
        } else {
            throw ("legacy_backend_missing:" + $LegacyBackendExe)
        }
        $hash = ""
        $db = Join-Path $DataDir "ccp.db"
        if (Test-Path $db) { $hash = (Get-FileHash $db -Algorithm SHA256).Hash }
        if ($hash -ne $OldDataHash) { Write-Log ("WARN rollback db hash=" + $hash + " expected=" + $OldDataHash) }
        Write-Log "ROLLBACK completed"
        return $true
    } catch {
        Write-Log ("ROLLBACK FAILED: " + $_.Exception.Message)
        return $false
    }
}

$mode = "EXECUTE"
if ($DryRun) { $mode = "WHATIF" }
Write-Log ("mode=" + $mode)
Write-Log ("package=" + $PackagePath)
Write-Log ("install_dir=" + $InstallDir)
Write-Log ("data_dir=" + $DataDir)
Write-Log ("port=" + $Port)
if (-not (Test-Path $PackagePath)) { Write-Log "package_missing"; exit 2 }
if (-not (Test-Path $DataDir)) { Write-Log "data_dir_missing"; exit 2 }
$pkg = Get-Item $PackagePath
$pkgHash = (Get-FileHash $PackagePath -Algorithm SHA256).Hash
Write-Log ("package_bytes=" + $pkg.Length)
Write-Log ("package_sha256=" + $pkgHash)
if ($pkg.Length -ne 24103624 -or $pkgHash -ne "71C4CD60631818080DB002885634FFB7344B5F5642802238F94D6B3D44A2DFD3") { Write-Log "package_hash_mismatch"; exit 2 }

$legacy = Get-Legacy
if ($null -eq $legacy) { Write-Log "legacy_uninstall_key_missing"; exit 2 }
if ($legacy.Version -ne "1.2.16") { Write-Log ("legacy_version=" + $legacy.Version); exit 2 }
$oldPid = Get-PortPid $Port
Write-Log ("legacy_version=" + $legacy.Version)
Write-Log ("legacy_install=" + $legacy.InstallLocation)
Write-Log ("legacy_uninstall=" + $legacy.UninstallString)
Write-Log ("port_pid=" + $oldPid)
if (-not (Test-Path $legacy.UninstallString)) { Write-Log "legacy_uninstall_missing"; exit 2 }
$dbPath = Join-Path $DataDir "ccp.db"
if (-not (Test-Path $dbPath)) { Write-Log "db_missing"; exit 2 }
Write-Log "legacy_db=live; hash deferred to SQLite online backup before stop"

if ($DryRun) {
    $backupPlan = Join-Path $BackupRoot $stamp
    Write-Log "WHATIF 1/7 backup data/client/HKCU uninstall/startmenu"
    Write-Log ("  backup=" + $backupPlan)
    Write-Log ("  data=" + $DataDir + " -> " + $backupPlan + "\data")
    Write-Log ("  client=" + $InstallDir + " -> " + $backupPlan + "\client")
    Write-Log ("  reg=" + $backupPlan + "\Chatbot-uninstall.reg")
    Write-Log ("WHATIF 2/7 stop 8787 pid=" + $oldPid)
    Write-Log ("WHATIF 3/7 uninstall 1.2.16: " + $legacy.UninstallString + " /S")
    Write-Log ("WHATIF 4/7 install 1.6.0: " + $PackagePath + " /S /D=" + $InstallDir)
    Write-Log ("WHATIF 5/7 start: " + $InstallDir + "\ccp\ccp.exe --host 127.0.0.1 --port " + $Port + " --db " + $dbPath + " --no-mock")
    Write-Log "WHATIF 6/7 checks: system_info admin_page admin_js groups_984074316_policy fleet_bots billing_usage ai_local_models accounts_preview_get bot_config bot_persona qr_svg openapi"
    Write-Log "WHATIF 7/7 rollback: stop new ccp, uninstall 1.6.0, restore data/client/reg/menu, start 1.2.16"
    Write-Log ("WHATIF log=" + $LogPath)
    exit 0
}

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Log "ADMIN_REQUIRED"; exit 2 }

$backupDir = Join-Path $BackupRoot $stamp
New-Item -ItemType Directory -Force -Path $backupDir, (Join-Path $backupDir "temp") | Out-Null
Write-Log ("backup_dir=" + $backupDir)
$oldDataHash = Backup-Data $backupDir
Write-Log ("backup_data_sha256=" + $oldDataHash)
Copy-Item $InstallDir (Join-Path $backupDir "client") -Recurse -Force
Start-Process -FilePath "reg.exe" -ArgumentList @("export","HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Chatbot",(Join-Path $backupDir "Chatbot-uninstall.reg"),"/y") -Wait -PassThru -WindowStyle Hidden | Out-Null
if (Test-Path $legacy.StartMenu) { Copy-Item $legacy.StartMenu (Join-Path $backupDir "Chatbot.lnk") -Force }
if (Test-Path $legacy.Desktop) { Copy-Item $legacy.Desktop (Join-Path $backupDir "Chatbot-desktop.lnk") -Force }

try {
    if ($null -ne $oldPid) {
        $oldProc = Get-Process -Id $oldPid -ErrorAction Stop
        Stop-Process -Id $oldPid -Force
        try { $oldProc.WaitForExit(10000) | Out-Null } catch {}
        Write-Log ("stopped 8787 pid=" + $oldPid)
        Start-Sleep -Seconds 1
    }
    $oldTemp = $env:TEMP
    $oldTmp = $env:TMP
    $env:TEMP = Join-Path $backupDir "temp"
    $env:TMP = $env:TEMP
    $u = Start-Process -FilePath $legacy.UninstallString -ArgumentList "/S" -WorkingDirectory $env:TEMP -Wait -PassThru
    $env:TEMP = $oldTemp
    $env:TMP = $oldTmp
    Write-Log ("uninstall_1.2.16 exit=" + $u.ExitCode)
    if (Test-Path $InstallDir) { throw "legacy_uninstall_left_dir" }

    $env:TEMP = Join-Path $backupDir "temp"
    $env:TMP = $env:TEMP
    $i = Start-Process -FilePath $PackagePath -ArgumentList "/S", ("/D=" + $InstallDir) -Wait -PassThru
    $env:TEMP = $oldTemp
    $env:TMP = $oldTmp
    $newExe = Join-Path $InstallDir "chatbot-desktop.exe"
    Write-Log ("install_1.6.0 exit=" + $i.ExitCode + " exe=" + (Test-Path $newExe))
    if ($i.ExitCode -ne 0 -or -not (Test-Path $newExe)) { throw "install_1.6.0_failed" }
    $v = (Get-Item $newExe).VersionInfo
    Write-Log ("installed_product_version=" + $v.ProductVersion)
    if ($v.ProductVersion -ne "1.6.0") { throw ("version_mismatch:" + $v.ProductVersion) }

    $ccp = Join-Path $InstallDir "ccp\ccp.exe"
    if (-not (Test-Path $ccp)) { throw ("ccp_missing:" + $ccp) }
    $env:CCP_DATA_DIR = $DataDir
    $env:CCP_DB = $dbPath
    $env:CCP_MOCK = "0"
    $script:NewCcp = Start-Process -FilePath $ccp -ArgumentList @("--host","127.0.0.1","--port","$Port","--db",$dbPath,"--no-mock") -WorkingDirectory (Split-Path $ccp) -RedirectStandardOutput (Join-Path $backupDir "ccp.out.log") -RedirectStandardError (Join-Path $backupDir "ccp.err.log") -PassThru
    $info = Wait-Ready $HealthTimeoutSec
    if ($null -eq $info) { throw "ccp_not_ready" }
    Write-Log ("started ccp pid=" + $script:NewCcp.Id + " version=" + $info.version)
    if ($info.version -ne "1.6.0") { throw ("runtime_version_mismatch:" + $info.version) }

    $script:Checks = @(Get-HealthChecks)
    $failed = @()
    foreach ($c in $script:Checks) {
        Write-Log ("CHECK " + $c.Name + "=" + $c.Ok)
        if (-not $c.Ok) { $failed += $c.Name }
    }
    if ($failed.Count -gt 0) { $failedText = $failed -join ","; throw ("health_failed:" + $failedText) }
    Write-Log "UPGRADE SUCCESS 12/12"
    exit 0
} catch {
    Write-Log ("UPGRADE FAILED: " + $_.Exception.Message)
    $ok = Rollback $backupDir $oldDataHash
    if ($ok) { exit 1 } else { exit 3 }
}
