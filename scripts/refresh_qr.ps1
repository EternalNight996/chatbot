param([int]$Interval = 95)
$root = 'F:\MyApp\eternal\chatbot'
Set-Location $root
while ($true) {
  try {
    $h = (Invoke-WebRequest 'http://127.0.0.1:3000/health' -UseBasicParsing -TimeoutSec 3).Content | ConvertFrom-Json
    if ($h.connected -and $h.self_id) { "LOGIN_OK self_id=$($h.self_id)"; break }
  } catch { }
  docker rm -f lgr 2>&1 | Out-Null
  docker run -d --name lgr --add-host=host.docker.internal:host-gateway -v "$root\.tools\lagrange-linux:/app" -w /app mcr.microsoft.com/dotnet/runtime:9.0 bash -lc "chmod +x ./Lagrange.OneBot && ./Lagrange.OneBot" 2>&1 | Out-Null
  Start-Sleep -Seconds 15
  cmd /c "docker logs lgr > $root\data\lagrange.log 2>&1"
  .\.venv\Scripts\python.exe scripts\qr_render.py data\lagrange.log docs\qq-qr.png 2>&1 | Select-Object -Last 1
  "refreshed $(Get-Date -Format HH:mm:ss)"
  Start-Sleep -Seconds $Interval
}
