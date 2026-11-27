# Start the control plane on http://127.0.0.1:8787
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    python -m venv .venv
    .\.venv\Scripts\pip.exe install -q -e ".[dev]"
}
& .\.venv\Scripts\python.exe -m ccp --host 127.0.0.1 --port 8787
