#requires -Version 5.1
<#
V1.7.0 全量包一键构建（sidecar + NSIS + 便携 + MSI + SHA256 + PE 读回）

放行前不要执行；默认只做参数/门禁检查时加 -PreflightOnly。

用法：
  powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build-v170-package.ps1 `
    -Repo D:\Chatbot\worktrees\v170-release -ExpectedSha <release-head> -Version 1.7.0

  -PreflightOnly   只检查，不构建
  -RunVerify       构建后提权跑 F: 隔离安装验收（需管理员会话）
#>
[CmdletBinding()]
param(
    [string]$Repo = 'D:\Chatbot\worktrees\v170-release',
    [string]$ExpectedSha = '',
    [string]$BackendSha = 'dcbf01ed150658473281064be41d8b2ab5861257',
    [string]$Version = '1.7.0',
    [string]$Dist = '',
    [string]$VerifyKit = '',
    [string]$VerifyTarget = '',
    [switch]$PreflightOnly,
    [switch]$RunVerify,
    [switch]$SkipVersionCheck,
    [switch]$SkipStatusCheck,
    [switch]$SkipChannelsCheck
)

$ErrorActionPreference = 'Stop'

function Fail([string]$Message) {
    Write-Host "FAIL: $Message" -ForegroundColor Red
    exit 1
}
function Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}
function Get-Text([string]$Path) {
    if (-not (Test-Path $Path)) { Fail "missing: $Path" }
    return (Get-Content $Path -Raw -Encoding UTF8)
}
function Get-RegexVersion([string]$Path, [string]$Pattern) {
    $text = Get-Text $Path
    $m = [regex]::Match($text, $Pattern, [System.Text.RegularExpressions.RegexOptions]::Multiline)
    if (-not $m.Success) { Fail "version not found: $Path" }
    return $m.Groups[1].Value
}
function Get-PeSubsystem([string]$Path) {
    $fs = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
    try {
        $br = New-Object System.IO.BinaryReader($fs)
        $fs.Position = 0x3C
        $pe = $br.ReadInt32()
        if ($pe -le 0 -or $pe -gt ($fs.Length - 100)) { return -1 }
        $fs.Position = $pe + 4 + 20 + 68
        return [int]$br.ReadUInt16()
    } finally {
        $fs.Dispose()
    }
}

if (-not (Test-Path $Repo)) { Fail "repo not found: $Repo" }
$Repo = (Resolve-Path $Repo).Path
if (-not (Test-Path (Join-Path $Repo 'desktop\src-tauri\tauri.conf.json'))) {
    Fail "not a desktop release tree: $Repo"
}

Step "1/9 git 门禁"
$head = (& git -C $Repo rev-parse HEAD 2>$null)
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($head)) { Fail "git rev-parse failed: $Repo" }
$head = $head.Trim()
Write-Host "HEAD = $head"
if ($ExpectedSha -and $head -ne $ExpectedSha) { Fail "HEAD mismatch: expected $ExpectedSha, got $head" }
if (-not $SkipStatusCheck) {
    $status = @(& git -C $Repo status --porcelain 2>$null)
    if ($LASTEXITCODE -ne 0) { Fail "git status failed: $Repo" }
    if ($status.Count -gt 0) {
        $preview = ($status | Select-Object -First 8) -join "`n"
        Fail "worktree not clean:`n$preview"
    }
    Write-Host "worktree clean"
}

Step "2/9 版本一致性"
$pkgVersion = (ConvertFrom-Json (Get-Text (Join-Path $Repo 'desktop\package.json'))).version
$confPath = Join-Path $Repo 'desktop\src-tauri\tauri.conf.json'
$conf = ConvertFrom-Json (Get-Text $confPath)
$cargoVersion = Get-RegexVersion (Join-Path $Repo 'desktop\src-tauri\Cargo.toml') '^version\s*=\s*"([^"]+)"'
$pyVersion = Get-RegexVersion (Join-Path $Repo 'pyproject.toml') '^version\s*=\s*"([^"]+)"'
$ccpVersion = Get-RegexVersion (Join-Path $Repo 'src\ccp\__init__.py') '__version__\s*=\s*"([^"]+)"'
Write-Host "package=$pkgVersion tauri=$($conf.version) cargo=$cargoVersion pyproject=$pyVersion ccp=$ccpVersion"
if (-not $SkipVersionCheck) {
    foreach ($v in @($pkgVersion, $conf.version, $cargoVersion, $pyVersion, $ccpVersion)) {
        if ($v -ne $Version) { Fail "version mismatch: expected $Version, got $v" }
    }
}

Step "3/9 sidecar 资源门禁"
$res = $conf.bundle.resources
$resNames = @()
if ($res) { $resNames = @($res.PSObject.Properties | ForEach-Object { $_.Name }) }
$hasCcp = ($resNames -contains 'resources/ccp') -or ($resNames -contains 'ccp')
$hasDriver = ($resNames -contains 'resources/driver') -or ($resNames -contains 'driver')
if (-not $hasCcp -or -not $hasDriver) {
    Fail ("bundle.resources 缺少 sidecar/driver，构建会退化成 UI-only 2MB 包。`n" +
          "先在 release 树恢复冻结树配置再构建：`n" +
          "  git checkout $BackendSha -- desktop/src-tauri/tauri.conf.json`n" +
          "然后重新 bump 1.7.0 并提交。")
}
foreach ($rel in @('desktop\launcher.py','schema','config')) {
    if (-not (Test-Path (Join-Path $Repo $rel))) { Fail "sidecar input missing: $rel" }
}
Write-Host "bundle.resources ok: $($resNames -join ', ')"

Step "4/9 构建工具与 Python sidecar 环境"
$python = $null
foreach ($candidate in @((Join-Path $Repo 'venv\Scripts\python.exe'), (Join-Path $Repo '.venv\Scripts\python.exe'))) {
    if (Test-Path $candidate) { $python = $candidate; break }
}
if (-not $python) { Fail "python venv not found: venv\Scripts\python.exe or .venv\Scripts\python.exe" }
Write-Host "python = $python"
foreach ($tool in @('cargo.exe','node.exe','npx.cmd')) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { Fail "tool not found: $tool" }
}
if (-not $SkipChannelsCheck) {
    # PS 5.1 在 Stop 模式下会把原生命令的 stderr 当异常；这里临时降级并用退出码判定
    $ErrorActionPreference = 'Continue'
    & $python -c "import lark_channel, discord; print('channels-ok', getattr(lark_channel,'__name__','?'), getattr(discord,'__version__','?'))"
    $channelsExit = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($channelsExit -ne 0) {
        Fail "构建 venv 缺少 channels extra（lark-channel-sdk / discord.py）；先 pip install -e '.[channels]'"
    }
}

if (-not $Dist) { $Dist = Join-Path $Repo ("desktop\dist-v" + $Version) }
$nsis = Join-Path $Repo ("desktop\src-tauri\target\release\bundle\nsis\Chatbot_" + $Version + "_x64-setup.exe")
$msi = Join-Path $Repo ("desktop\src-tauri\target\release\bundle\msi\Chatbot_" + $Version + "_x64_en-US.msi")
$portableSrc = Join-Path $Repo 'desktop\src-tauri\target\release\chatbot-desktop.exe'
$plan = [ordered]@{
    repo = $Repo
    head = $head
    version = $Version
    python = $python
    resources = $resNames
    dist = $Dist
    artifacts = @($nsis, $msi, (Join-Path $Dist ("chatbot-desktop-" + $Version + ".exe")))
    estimated_minutes = '9-10（冷启 15）'
}
Write-Host ($plan | ConvertTo-Json -Depth 4)

if ($PreflightOnly) {
    Write-Host ""
    Write-Host "PREFLIGHT OK（未构建）" -ForegroundColor Green
    exit 0
}

Step "5/9 PyInstaller sidecar"
$logDir = Join-Path $Repo 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$buildLog = Join-Path $logDir ("build-v" + $Version + "-" + $stamp + ".log")
$env:PYTHONPATH = Join-Path $Repo 'src'
Push-Location $Repo
try {
    $ErrorActionPreference = 'Continue'
    & $python -m PyInstaller --noconfirm --clean --onedir `
        --name ccp `
        --paths (Join-Path $Repo 'src') `
        --collect-submodules uvicorn --collect-submodules websockets --collect-submodules mcp.server `
        --collect-submodules lark_channel --collect-submodules discord `
        --collect-data ccp `
        --add-data ((Join-Path $Repo 'schema') + ';schema') `
        --add-data ((Join-Path $Repo 'docs\design\v1.5.0-channel') + ';docs\design\v1.5.0-channel') `
        --add-data ((Join-Path $Repo 'config') + ';config') `
        --distpath (Join-Path $Repo 'desktop\dist') `
        --workpath (Join-Path $Repo 'desktop\build') `
        --specpath (Join-Path $Repo 'desktop') `
        (Join-Path $Repo 'desktop\launcher.py') 2>&1 | Tee-Object -FilePath $buildLog -Append
    $pyiExit = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($pyiExit -ne 0) { Fail "PyInstaller failed; log=$buildLog" }
} finally {
    Pop-Location
}
$sidecarDst = Join-Path $Repo 'desktop\src-tauri\resources\ccp'
if (Test-Path $sidecarDst) { Remove-Item $sidecarDst -Recurse -Force }
New-Item -ItemType Directory -Force -Path (Split-Path $sidecarDst) | Out-Null
Copy-Item (Join-Path $Repo 'desktop\dist\ccp') $sidecarDst -Recurse

Step "6/9 Tauri NSIS + MSI"
Push-Location (Join-Path $Repo 'desktop')
try {
    $ErrorActionPreference = 'Continue'
    & npx tauri build --bundles nsis msi 2>&1 | Tee-Object -FilePath $buildLog -Append
    $tauriExit = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($tauriExit -ne 0) { Fail "tauri build failed; log=$buildLog" }
} finally {
    Pop-Location
}
foreach ($p in @($nsis, $msi, $portableSrc)) {
    if (-not (Test-Path $p)) { Fail "artifact missing: $p" }
}

Step "7/9 组装交付目录 + 便携 + 校验和"
New-Item -ItemType Directory -Force -Path $Dist | Out-Null
Copy-Item $nsis $Dist -Force
Copy-Item $msi $Dist -Force
$portable = Join-Path $Dist ("chatbot-desktop-" + $Version + ".exe")
Copy-Item $portableSrc $portable -Force
if (-not $VerifyKit) {
    foreach ($candidate in @(
        (Join-Path $Repo 'desktop\dist-v1.6.0'),
        'D:\Chatbot\worktrees\port-v160-ui\desktop\dist-v1.6.0'
    )) {
        if (Test-Path (Join-Path $candidate 'run-verify-admin.ps1')) { $VerifyKit = $candidate; break }
    }
}
if ($VerifyKit -and (Test-Path $VerifyKit)) {
    foreach ($name in @('README-验证说明.md','run-verify-admin.ps1','run-verify-admin.cmd','verify-nsis-install.ps1')) {
        $src = Join-Path $VerifyKit $name
        if (Test-Path $src) { Copy-Item $src $Dist -Force }
    }
} else {
    Write-Host "WARN: verify kit not found; F: 验收脚本需手工补" -ForegroundColor Yellow
}
$rows = @()
foreach ($f in @(Get-ChildItem $Dist -File | Where-Object { $_.Name -match '\.(exe|msi)$' })) {
    $hash = (Get-FileHash $f.FullName -Algorithm SHA256).Hash
    $pe = if ($f.Extension -eq '.exe') { Get-PeSubsystem $f.FullName } else { $null }
    $rows += [pscustomobject]@{ name = $f.Name; bytes = $f.Length; sha256 = $hash; pe_subsystem = $pe }
}
$rows | ForEach-Object { "{0} {1} {2}" -f $_.sha256, $_.bytes, $_.name } |
    Set-Content (Join-Path $Dist 'SHA256SUMS.txt') -Encoding UTF8
$rows | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $Dist ("PACKAGE-HASHES-v" + $Version + ".json")) -Encoding UTF8
foreach ($row in $rows) {
    Write-Host ("{0,-42} {1,12} B  PE={2}  {3}" -f $row.name, $row.bytes, $row.pe_subsystem, $row.sha256)
}

Step "8/9 产物版本/子系统读回"
$pkg = Get-Item $portable
if ((Get-PeSubsystem $pkg.FullName) -ne 2) { Fail "portable PE subsystem != 2: $($pkg.FullName)" }
if ((Get-PeSubsystem $nsis) -ne 2) { Fail "NSIS PE subsystem != 2: $nsis" }
Write-Host "portable/NSIS PE subsystem = 2"

Step "9/9 完成"
Write-Host "交付目录: $Dist" -ForegroundColor Green
Write-Host "构建日志: $buildLog" -ForegroundColor Green
Write-Host "下一步 F: 验收（管理员）:"
Write-Host ("  powershell -NoProfile -ExecutionPolicy Bypass -File `"" + (Join-Path $Dist 'run-verify-admin.ps1') + "`" -Version $Version -SourceDir `"$Dist`"")

if ($RunVerify) {
    if (-not $VerifyTarget) { $VerifyTarget = "F:\Desktop\验证\Chatbot-v$Version" }
    $verify = Join-Path $Dist 'run-verify-admin.ps1'
    if (-not (Test-Path $verify)) { Fail "verify script missing: $verify" }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $verify -Version $Version -SourceDir $Dist -TargetRoot $VerifyTarget
    if ($LASTEXITCODE -ne 0) { Fail "F: verification failed; see $VerifyTarget\result.json" }
    Write-Host "F: verification passed: $VerifyTarget\result.json" -ForegroundColor Green
}

exit 0

