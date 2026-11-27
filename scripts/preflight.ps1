# Chatbot public-repo preflight.
#
# Blocks a commit/push that would publish local data, logs, databases,
# environment files, credentials, or personal data. Read-only: it never
# stages, commits, pushes, or prints a matched secret value.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\preflight.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\preflight.ps1 -All
#
# Exit codes: 0 = pass (warnings allowed), 1 = blocked, 2 = not a git repo.

[CmdletBinding()]
param(
    [switch]$All,
    [switch]$IncludeUntracked,
    [string]$ConfigFile = 'D:\Chatbot\config\ccp.env'
)

$ErrorActionPreference = 'Stop'

$StartDir = Split-Path -Parent $PSScriptRoot
$RepoRoot = (& git -C $StartDir rev-parse --show-toplevel 2>$null)
if ($LASTEXITCODE -ne 0 -or -not $RepoRoot) {
    Write-Host '[preflight] BLOCKED: not inside a git repository' -ForegroundColor Red
    exit 2
}
$RepoRoot = ($RepoRoot | Select-Object -First 1).Trim()

$blockers = New-Object System.Collections.ArrayList
$warnings = New-Object System.Collections.ArrayList
function Add-Blocker([string]$m) { [void]$blockers.Add($m) }
function Add-Warning([string]$m) { [void]$warnings.Add($m) }

function Test-Placeholder([string]$v) {
    if ([string]::IsNullOrWhiteSpace($v)) { return $true }
    $low = $v.ToLowerInvariant()
    $marks = @('<', '>', '${', '%', 'your', 'example', 'changeme', 'change-me',
               'xxx', '***', '...', 'todo', 'replace', 'placeholder', 'env:',
               'getenv', 'os.environ', 'redacted', 'none', 'null', 'bearer ')
    foreach ($m in $marks) { if ($low.Contains($m)) { return $true } }
    if ($v -match '^\$[A-Za-z_]') { return $true }
    if ($v -match '^[A-Za-z_][A-Za-z0-9_]*$' -and $v.Length -lt 12) { return $true }
    return $false
}

function Get-LineNumber([string]$text, [int]$index) {
    if ($index -le 0) { return 1 }
    return (($text.Substring(0, $index) -split "`n").Count)
}

# ---------------------------------------------------------------- git status
$branch = (& git -C $RepoRoot rev-parse --abbrev-ref HEAD 2>$null | Select-Object -First 1).Trim()
$statusLines = @(& git -C $RepoRoot status --porcelain=v1 2>$null | Where-Object { $_ })
$conflicts = @(& git -C $RepoRoot diff --name-only --diff-filter=U 2>$null | Where-Object { $_ })
if ($conflicts.Count -gt 0) {
    Add-Blocker ("unresolved merge conflicts: " + (($conflicts | Select-Object -First 5) -join ', '))
}
if ($branch -eq 'main') {
    Add-Warning 'current branch is main; main is release-only (fast-forward merge from fix/*)'
}

# ------------------------------------------------------------------ file list
$files = @()
if ($All) {
    $files = @(& git -C $RepoRoot -c core.quotepath=false ls-files 2>$null)
} else {
    $files = @(& git -C $RepoRoot -c core.quotepath=false diff --cached --name-only --diff-filter=ACMR 2>$null)
}
if ($IncludeUntracked) {
    $files += @(& git -C $RepoRoot -c core.quotepath=false ls-files --others --exclude-standard 2>$null)
}
$files = @($files | Where-Object { $_ } | Sort-Object -Unique)
$untracked = @(& git -C $RepoRoot -c core.quotepath=false ls-files --others --exclude-standard 2>$null | Where-Object { $_ })
if ($untracked.Count -gt 0) {
    Add-Warning ("untracked files present (not scanned unless -IncludeUntracked): " + $untracked.Count)
}

# ------------------------------------------------------- red-line ignore rules
$mustIgnore = @('data/ccp.db', 'logs/ccp.log', '.env', 'config/ccp.env', 'run/ccp.pid')
foreach ($p in $mustIgnore) {
    & git -C $RepoRoot check-ignore -q --no-index $p 2>$null
    if ($LASTEXITCODE -ne 0) {
        Add-Blocker ("red-line ignore rule missing: .gitignore must ignore " + $p)
    }
}

# ----------------------------------------------------- configured secret values
$secrets = @()
if (Test-Path -LiteralPath $ConfigFile -PathType Leaf) {
    foreach ($line in (Get-Content -LiteralPath $ConfigFile -Encoding UTF8)) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
            $key = $matches[1]
            $val = $matches[2].Trim().Trim([char]34).Trim([char]39)
            if ($key -match '(?i)(TOKEN|PASSWORD|PASSWD|SECRET|API_KEY|_KEY$)' -and
                $val.Length -ge 8 -and -not (Test-Placeholder $val)) {
                $secrets += [PSCustomObject]@{ Key = $key; Value = $val }
            }
        }
    }
} else {
    Add-Warning ("configured-secret check skipped: config file not found: " + $ConfigFile)
}

# ---------------------------------------------------------------- scan content
$rePrivateKey = '-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----'
$reBearer = "(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}"
$reAssign = "(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|authorization)\b\s*[:=]\s*['""]([^'""]{6,})['""]"
$reUrlCred = 'https?://[^/\s:@]+:[^/\s@]+@'
$rePhone = '(?<![0-9])1[3-9][0-9]{9}(?![0-9])'
$reIdCard = '(?<![0-9])[1-9][0-9]{5}(19|20)[0-9]{2}(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])[0-9]{3}[0-9Xx](?![0-9])'
$reEmail = '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
$reUin = "(?i)\b(uin|self_id|user_id)\b\s*[:=]\s*['""]?[0-9]{5,12}"

$scanned = 0
foreach ($f in $files) {
    $norm = ($f -replace '\\', '/')
    $lower = $norm.ToLowerInvariant()

    # The scanner itself contains the detection patterns; do not self-match.
    if ($lower -eq 'scripts/preflight.ps1') { continue }

    # 1) path / extension blocklist
    $pathBad = $false
    if ($lower -match '^(data|logs|run|config|backup|\.venv|node_modules)/') { $pathBad = $true }
    if ($lower -match '\.(db|db-wal|db-shm|sqlite|sqlite3|log|pem|key|pfx|p12)$') { $pathBad = $true }
    if ($lower -match '(^|/)\.env($|\.)' -and $lower -notmatch '\.env\.example$') { $pathBad = $true }
    if ($pathBad) {
        Add-Blocker ("forbidden path/extension: " + $norm)
        continue
    }

    $full = Join-Path $RepoRoot ($norm -replace '/', '\')
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
        Add-Warning ("tracked path missing on disk (skipped): " + $norm)
        continue
    }

    # 2) size guard
    $len = (Get-Item -LiteralPath $full).Length
    if ($len -gt 5MB) {
        Add-Blocker ("tracked file larger than 5 MB: " + $norm + " (" + $len + " bytes)")
        continue
    }

    # 3) binary guard
    $bytes = [System.IO.File]::ReadAllBytes($full)
    $probe = [Math]::Min($bytes.Length, 8000)
    $isBinary = $false
    for ($i = 0; $i -lt $probe; $i++) {
        if ($bytes[$i] -eq 0) { $isBinary = $true; break }
    }
    if ($isBinary) { continue }

    $text = [System.Text.Encoding]::UTF8.GetString($bytes)
    $scanned++

    # 4) private key / bearer token / url credential
    foreach ($m in [regex]::Matches($text, $rePrivateKey)) {
        Add-Blocker ("private key block: " + $norm + ":" + (Get-LineNumber $text $m.Index))
    }
    foreach ($m in [regex]::Matches($text, $reBearer)) {
        Add-Blocker ("literal Bearer token: " + $norm + ":" + (Get-LineNumber $text $m.Index))
    }
    foreach ($m in [regex]::Matches($text, $reUrlCred)) {
        Add-Blocker ("URL with embedded credentials: " + $norm + ":" + (Get-LineNumber $text $m.Index))
    }

    # 5) key = "literal"
    foreach ($m in [regex]::Matches($text, $reAssign)) {
        $val = $m.Groups[2].Value
        if (Test-Placeholder $val) { continue }
        if ($val -match '^Bearer\s*$') { continue }
        Add-Blocker ("hardcoded credential literal (" + $m.Groups[1].Value + "): " +
            $norm + ":" + (Get-LineNumber $text $m.Index))
    }

    # 6) legacy gateway password prefix (built at runtime, never printed)
    $legacy = 'Dsh' + 'Bot-'
    if ($text.Contains($legacy)) {
        Add-Blocker ("legacy gateway password prefix: " + $norm)
    }

    # 7) personal data
    foreach ($m in [regex]::Matches($text, $rePhone)) {
        Add-Blocker ("phone-number-like value: " + $norm + ":" + (Get-LineNumber $text $m.Index))
    }
    foreach ($m in [regex]::Matches($text, $reIdCard)) {
        Add-Blocker ("ID-card-like value: " + $norm + ":" + (Get-LineNumber $text $m.Index))
    }
    foreach ($m in [regex]::Matches($text, $reEmail)) {
        $email = $m.Value.ToLowerInvariant()
        if ($email -match '@(example\.(com|org|net)|test|localhost)$') { continue }
        Add-Blocker ("personal email: " + $norm + ":" + (Get-LineNumber $text $m.Index))
    }
    foreach ($m in [regex]::Matches($text, $reUin)) {
        Add-Warning ("QQ/account id in file (uin is not a blocker, review before publish): " +
            $norm + ":" + (Get-LineNumber $text $m.Index))
    }

    # 8) exact values from the local config
    foreach ($s in $secrets) {
        $idx = $text.IndexOf($s.Value)
        if ($idx -ge 0) {
            Add-Blocker ("configured secret " + $s.Key + " appears in " + $norm + ":" +
                (Get-LineNumber $text $idx))
        }
    }
}

# ----------------------------------------------------------------------- report
Write-Host ''
Write-Host '=== preflight ==='
Write-Host ('repo      : ' + $RepoRoot)
Write-Host ('branch    : ' + $branch)
if ($All) { Write-Host 'mode      : all tracked files' }
else { Write-Host 'mode      : staged files (use -All for the whole tree)' }
Write-Host ('files     : ' + $files.Count + ' listed, ' + $scanned + ' text scanned')
Write-Host ('git status: ' + $statusLines.Count + ' changed/untracked entr(ies)')
if ($statusLines.Count -gt 0) {
    $statusLines | Select-Object -First 20 | ForEach-Object { Write-Host ('  ' + $_) }
    if ($statusLines.Count -gt 20) { Write-Host ('  ... ' + ($statusLines.Count - 20) + ' more') }
}
Write-Host ('secrets   : ' + $secrets.Count + ' configured value(s) checked by exact match')

if ($warnings.Count -gt 0) {
    Write-Host ''
    Write-Host ('WARN ' + $warnings.Count) -ForegroundColor Yellow
    foreach ($w in $warnings) { Write-Host ('  [warn] ' + $w) -ForegroundColor Yellow }
}

if ($blockers.Count -gt 0) {
    Write-Host ''
    Write-Host ('BLOCKED ' + $blockers.Count) -ForegroundColor Red
    foreach ($b in $blockers) { Write-Host ('  [block] ' + $b) -ForegroundColor Red }
    Write-Host ''
    Write-Host 'Preflight failed. Nothing was pushed. Fix the items above and retry.' -ForegroundColor Red
    exit 1
}

Write-Host ''
Write-Host ('PASS: no red-line item found (' + $warnings.Count + ' warning(s)).') -ForegroundColor Green
Write-Host 'Reminder: this only checks the selected file set; pushing still needs a human decision.'
exit 0
