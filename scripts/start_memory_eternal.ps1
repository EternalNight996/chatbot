# Ensure a dedicated memory-eternal web/API server is running.
# The Chatbot control plane talks to it over HTTP; the vault is independent of ccp.db.
param(
  [int]$Port = 7999,
  [string]$Vault = (Join-Path $HOME '.dsh\memory-vault'),
  [string]$DbFile = 'memory-eternal.db',
  [string]$Repo = ''
)

$ErrorActionPreference = 'Stop'
$healthUrl = "http://127.0.0.1:$Port/api/health"

try {
  $h = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2
  if ($h.ok) {
    Write-Host "[memory-eternal] already running port=$Port version=$($h.version) db=$($h.db)"
    exit 0
  }
} catch { }

if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
  throw "port $Port is held by a non-memory-eternal process"
}

if (-not $Repo) {
  $base = Join-Path $env:LOCALAPPDATA 'memory-eternal\runtime'
  $Repo = Get-ChildItem $base -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $Repo) { throw "memory-eternal shared runtime not found; install it once under $env:LOCALAPPDATA\memory-eternal\runtime" }
$node = Join-Path $Repo 'node.exe'
if (-not (Test-Path $node)) { $node = (Get-Command node -ErrorAction SilentlyContinue).Source }
if (-not $node -or -not (Test-Path $node)) { throw "node not found; shared runtime should contain node.exe" }
$entry = Join-Path $Repo 'lib\web.js'
if (-not (Test-Path $entry)) { throw "memory-eternal entry not found: $entry" }

New-Item -ItemType Directory -Force -Path $Vault, (Join-Path $Vault 'logs') | Out-Null
$out = Join-Path $Vault 'logs\web-out.log'
$err = Join-Path $Vault 'logs\web-err.log'
$oldDbFile = $env:MEMORY_DB_FILE
$env:MEMORY_DB_FILE = $DbFile
Start-Process -FilePath $node `
  -ArgumentList @($entry, '--port', "$Port", '--vault', $Vault) `
  -WorkingDirectory $Repo -WindowStyle Hidden `
  -RedirectStandardOutput $out -RedirectStandardError $err
if ($null -eq $oldDbFile) { Remove-Item Env:MEMORY_DB_FILE -ErrorAction SilentlyContinue } else { $env:MEMORY_DB_FILE = $oldDbFile }

for ($i = 0; $i -lt 40; $i++) {
  Start-Sleep -Milliseconds 500
  try {
    $h = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2
    if ($h.ok) {
      Write-Host "[memory-eternal] started port=$Port version=$($h.version) db=$($h.db)"
      exit 0
    }
  } catch { }
}
throw "memory-eternal did not become ready; see $err"