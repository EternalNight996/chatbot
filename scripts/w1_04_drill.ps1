param(
    [Parameter(Mandatory = $true)][ValidateSet('setup', 'start-ccp', 'start-release', 'status', 'kill', 'restart', 'second', 'wait-done', 'stop')]
    [string]$Step
)
$ErrorActionPreference = 'Stop'
$Root = 'D:\Chatbot\staging'
$Run = Join-Path $Root 'run\w1-04'
$Py = Join-Path $Root '.venv\Scripts\python.exe'
$AppDir = Join-Path $Run 'app'
$DataDir = Join-Path $Run 'data'
$LogDir = Join-Path $Run 'logs'
$Base = 'http://127.0.0.1:8788'
$PidFile = Join-Path $Run 'ccp.pid'

function Write-Json([string]$path, $value) {
    $dir = Split-Path -Parent $path
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $value | ConvertTo-Json -Depth 10 | Set-Content -Path $path -Encoding utf8
}
function Set-Env {
    $env:CCP_DATA_DIR = $DataDir
    $env:CCP_DB = Join-Path $DataDir 'ccp.db'
    $env:CCP_SCHEMA_DIR = Join-Path $Root 'schema'
    $env:CCP_PORT = '8788'
    $env:CCP_HOST = '127.0.0.1'
    $env:CCP_MOCK = '0'
    $env:CCP_DRIVER_AUTO_START = '0'
    $env:CCP_GATEWAY_FORCE_START = '0'
    $env:CCP_AI_ENABLED = '0'
    $env:CCP_MEMORY = '0'
    $env:CCP_ONEBOT_URL = ''
    $env:CCP_OPS_RUN_DIR = $Run
    $env:CCP_RELEASE_APP_DIR = $AppDir
    $env:CCP_RELEASE_SCRIPT = Join-Path $Root 'scripts\release_drill_90s.ps1'
    $env:CCP_RELEASE_SPAWN_MODE = 'cmd-start'
    $env:CCP_RELEASE_LOCK_TIMEOUT = '8'
}
function Start-Ccp {
    Set-Env
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    $stamp = Get-Date -Format 'HHmmss'
    $out = Join-Path $LogDir ("ccp-" + $stamp + ".out.log")
    $err = Join-Path $LogDir ("ccp-" + $stamp + ".err.log")
    $p = Start-Process -FilePath $Py -ArgumentList @(
        '-m', 'ccp', '--host', '127.0.0.1', '--port', '8788',
        '--db', (Join-Path $DataDir 'ccp.db'), '--no-mock'
    ) -WorkingDirectory $Root -WindowStyle Hidden -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
    for ($i = 0; $i -lt 240; $i++) {
        Start-Sleep -Milliseconds 250
        if ($p.HasExited) { throw ("ccp exited early: " + $p.ExitCode + " see " + $err) }
        try {
            $info = Invoke-RestMethod -Uri ($Base + '/api/system/info') -TimeoutSec 2
            if ($info.db_path -like "$DataDir*") {
                $p.Id | Set-Content -Path $PidFile -Encoding ascii
                Write-Host ("ccp ready pid=" + $p.Id + " db=" + $info.db_path)
                return $p.Id
            }
        } catch {}
    }
    throw 'ccp did not become ready'
}
function Get-Tree([int]$rootPid) {
    $all = Get-CimInstance Win32_Process
    $ids = @($rootPid)
    $changed = $true
    while ($changed) {
        $changed = $false
        foreach ($proc in $all) {
            if ($ids -contains [int]$proc.ParentProcessId -and -not ($ids -contains [int]$proc.ProcessId)) {
                $ids += [int]$proc.ProcessId
                $changed = $true
            }
        }
    }
    $rows = @()
    foreach ($id in $ids) {
        $proc = $all | Where-Object { [int]$_.ProcessId -eq $id } | Select-Object -First 1
        if ($proc) {
            $rows += [ordered]@{
                pid = [int]$proc.ProcessId
                ppid = [int]$proc.ParentProcessId
                name = $proc.Name
                command_line = $proc.CommandLine
                creation_date = if ($proc.CreationDate) { $proc.CreationDate.ToString('s') } else { '' }
            }
        }
    }
    return $rows
}

switch ($Step) {
    'setup' {
        New-Item -ItemType Directory -Force -Path $Run, $DataDir, $LogDir | Out-Null
        Copy-Item (Join-Path $Root '.pytest_tmp\v130-prod-copy\ccp.db') (Join-Path $DataDir 'ccp.db') -Force
        if (-not (Test-Path (Join-Path $AppDir '.git'))) {
            New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
            git -C $AppDir init -q
            git -C $AppDir config user.email 'drill@example.com'
            git -C $AppDir config user.name 'Drill'
            'drill' | Set-Content -Path (Join-Path $AppDir 'version.txt') -Encoding utf8
            git -C $AppDir add version.txt
            git -C $AppDir commit -q -m 'drill base'
            git -C $AppDir tag -a prod-stable-v1.2.2 -m 'drill target'
        }
        Remove-Item (Join-Path $Run 'release-status.json'), (Join-Path $Run 'release.lock'), (Join-Path $Run 'release-launch.json') -Force -ErrorAction SilentlyContinue
        Write-Output ("setup ok run=" + $Run)
    }
    'start-ccp' {
        $id = Start-Ccp
        $info = Invoke-RestMethod -Uri ($Base + '/api/system/info')
        Write-Json (Join-Path $Run 'ccp-before.json') $info
        Get-Tree $id | ConvertTo-Json -Depth 6 | Set-Content -Path (Join-Path $Run 'process-tree-before-start.json') -Encoding utf8
    }
    'start-release' {
        $body = @{ tag = 'prod-stable-v1.2.2'; confirm = 'RELEASE prod-stable-v1.2.2'; dry_run = $false } | ConvertTo-Json
        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        $resp = Invoke-RestMethod -Uri ($Base + '/api/ops/releases') -Method Post -ContentType 'application/json' -Body $body
        $sw.Stop()
        $resp | Add-Member -NotePropertyName elapsed_ms -NotePropertyValue $sw.ElapsedMilliseconds -Force
        Write-Json (Join-Path $Run 'release-start-response.json') $resp
        Write-Output ($resp | ConvertTo-Json -Compress)
    }
    'status' {
        $status = Invoke-RestMethod -Uri ($Base + '/api/ops/releases/status')
        $snap = Invoke-RestMethod -Uri ($Base + '/api/ops/releases')
        Write-Json (Join-Path $Run 'release-status-api.json') $status
        Write-Json (Join-Path $Run 'release-snapshot-api.json') $snap
        $status | ConvertTo-Json -Compress
    }
    'kill' {
        $ccpPid = [int](Get-Content $PidFile)
        Get-Tree $ccpPid | ConvertTo-Json -Depth 6 | Set-Content -Path (Join-Path $Run 'process-tree-before-kill.json') -Encoding utf8
        $launch = Get-Content (Join-Path $Run 'release-launch.json') -Raw | ConvertFrom-Json
        $execPid = [int]$launch.pid
        $before = Get-CimInstance Win32_Process -Filter "ProcessId=$execPid" | Select-Object ProcessId, ParentProcessId, Name, CommandLine
        $before | ConvertTo-Json -Depth 4 | Set-Content -Path (Join-Path $Run 'executor-before-kill.json') -Encoding utf8
        $killOut = & taskkill /F /T /PID $ccpPid 2>&1
        $killOut | Set-Content -Path (Join-Path $Run 'taskkill-tree.txt') -Encoding utf8
        Start-Sleep -Seconds 3
        $ccpAlive = [bool](Get-Process -Id $ccpPid -ErrorAction SilentlyContinue)
        $execAlive = [bool](Get-Process -Id $execPid -ErrorAction SilentlyContinue)
        $after = Get-CimInstance Win32_Process -Filter "ProcessId=$execPid" | Select-Object ProcessId, ParentProcessId, Name, CommandLine
        $after | ConvertTo-Json -Depth 4 | Set-Content -Path (Join-Path $Run 'executor-after-kill.json') -Encoding utf8
        $status = Get-Content (Join-Path $Run 'release-status.json') -Raw | ConvertFrom-Json
        Write-Json (Join-Path $Run 'kill-result.json') ([ordered]@{
            ccp_pid = $ccpPid
            executor_pid = $execPid
            ccp_alive_after_taskkill = $ccpAlive
            executor_alive_after_taskkill = $execAlive
            release_id = $status.id
            release_state = $status.state
            killed_at = (Get-Date).ToString('s')
        })
        Write-Output ("ccp_alive=" + $ccpAlive + " executor_alive=" + $execAlive + " executor_pid=" + $execPid)
    }
    'restart' {
        $id = Start-Ccp
        $snap = Invoke-RestMethod -Uri ($Base + '/api/ops/releases')
        Write-Json (Join-Path $Run 'release-snapshot-after-restart.json') $snap
        $status = Invoke-RestMethod -Uri ($Base + '/api/ops/releases/status')
        Write-Json (Join-Path $Run 'release-status-after-restart.json') $status
        Get-Tree $id | ConvertTo-Json -Depth 6 | Set-Content -Path (Join-Path $Run 'process-tree-after-restart.json') -Encoding utf8
        Write-Output (([ordered]@{
            ccp_pid = $id
            active = $snap.active
            status_id = $snap.status.id
            launch_id = $snap.launch.id
            executor_pid = $snap.status.pid
            state = $snap.status.state
        }) | ConvertTo-Json -Compress)
    }
    'second' {
        $body = @{ tag = 'prod-stable-v1.2.2'; confirm = 'RELEASE prod-stable-v1.2.2'; dry_run = $false } | ConvertTo-Json
        try {
            $resp = Invoke-WebRequest -Uri ($Base + '/api/ops/releases') -Method Post -ContentType 'application/json' -Body $body -UseBasicParsing
            $code = $resp.StatusCode
            $text = $resp.Content
        } catch {
            $code = [int]$_.Exception.Response.StatusCode
            $text = $_.ErrorDetails.Message
            if (-not $text) {
                try {
                    $reader = New-Object System.IO.StreamReader($_.Exception.Response.GetResponseStream())
                    $text = $reader.ReadToEnd()
                    $reader.Close()
                } catch {}
            }
        }
        Write-Json (Join-Path $Run 'second-start-result.json') ([ordered]@{
            http_status = $code
            body = $text
            at = (Get-Date).ToString('s')
        })
        Write-Output ("second_start_http=" + $code + " body=" + $text)
    }
    'wait-done' {
        $deadline = (Get-Date).AddSeconds(120)
        do {
            Start-Sleep -Seconds 3
            try { $status = Invoke-RestMethod -Uri ($Base + '/api/ops/releases/status') } catch { $status = $null }
        } while ($status -and $status.state -notin @('done', 'rolled_back', 'failed') -and (Get-Date) -lt $deadline)
        $snap = Invoke-RestMethod -Uri ($Base + '/api/ops/releases')
        Write-Json (Join-Path $Run 'release-status-done.json') $status
        Write-Json (Join-Path $Run 'release-snapshot-done.json') $snap
        Write-Output (([ordered]@{ state = $status.state; id = $status.id; pid = $status.pid; active = $snap.active }) | ConvertTo-Json -Compress)
    }
    'stop' {
        if (Test-Path $PidFile) {
            $ccpPid = [int](Get-Content $PidFile)
            Stop-Process -Id $ccpPid -Force -ErrorAction SilentlyContinue
            Write-Output ("stopped " + $ccpPid)
        }
    }
}
