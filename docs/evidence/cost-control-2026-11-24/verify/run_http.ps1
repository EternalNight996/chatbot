$ErrorActionPreference = 'Stop'
$dir = 'D:\Chatbot\staging\docs\evidence\cost-control-2026-11-24\verify'
Set-Location $dir
$ledger = Join-Path $dir '.tmp-ledgers\http'
Remove-Item -Recurse -Force $ledger -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $ledger | Out-Null
$env:PYTHONPATH = 'D:\Chatbot\worktrees\cost-control\src'
$env:PYTHONIOENCODING = 'utf-8'
$env:CCP_COST_LEDGER_DIR = $ledger
$env:CCP_COST_PORT = '18791'
$py = 'D:\Chatbot\staging\.venv\Scripts\python.exe'
$out = Join-Path $dir 'sidecar.out.txt'
$err = Join-Path $dir 'sidecar.err.txt'
$proc = Start-Process -FilePath $py -ArgumentList '-m', 'ccp.api.cost_app' `
    -WorkingDirectory 'D:\Chatbot\worktrees\cost-control' `
    -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
try {
    $ready = $false
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $r = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:18791/health' -TimeoutSec 2
            if ($r.StatusCode -eq 200) { $ready = $true; break }
        } catch { }
    }
    if (-not $ready) {
        Write-Output 'SIDECAR_NOT_READY'
        Get-Content $err -Tail 20
        exit 2
    }
    Write-Output "SIDECAR_PID=$($proc.Id)"
    cmd /c "`"$py`" -X utf8 http_probe.py http://127.0.0.1:18791 http_probe_result.json > http.txt 2>&1"
    Write-Output "PROBE_EXIT=$LASTEXITCODE"
}
finally {
    if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
}
