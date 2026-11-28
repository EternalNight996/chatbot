# Ensure a dedicated memory-eternal web/API server is running.
# The Chatbot control plane talks to it over HTTP; the vault is independent of ccp.db.
param(
  [int]$Port = 18792,
  [string]$Vault = 'D:\Chatbot\data\memory-eternal-chatbot',
  [string]$DbFile = 'chatbot-memory.db',
  [string]$Repo = 'F:\MyApp\eternal\memory-eternal'
)

$ErrorActionPreference = 'Stop'
$healthUrl = "http://127.0.0.1:$Port/api/health"

try {
  $h = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2
  if ($h.ok) {
    Write-Host "[memory-eternal] already running port=$Port version=$($h.version) db=$($h.db)"
    exit 0
  }
} catch { /* not up yet */ }

if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
  throw "port $Port is held by a non-memory-eternal process"
}

$node = (Get-Command node -ErrorAction SilentlyContinue).Source
if (-not $node) { $node = 'C:\Program Files\nodejs\node.exe' }
if (-not (Test-Path $node)) { throw "node not found: $node" }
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
