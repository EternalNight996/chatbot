# Chatbot 14-item read-only smoke gate (production side).
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\smoke.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\smoke.ps1 -SinceMinutes 120
#
# It never starts/stops a process, never sends a message, and never prints
# tokens, UINs, group ids, or message content. Exit 0 = 14/14 pass.
# It does NOT require the bot to be paused: production may stay working.
# State-preservation across restart is checked by scripts/deploy_gate.py;
# the send/receive path is checked by scripts/smoke_isolated.py.

[CmdletBinding()]
param(
    [string]$Root = 'D:\Chatbot',
    [int]$SinceMinutes = 60
)

$ErrorActionPreference = 'Continue'
$script:pass = 0
$script:fail = 0

function Add-Result([string]$id, [string]$title, [bool]$ok, [string]$detail) {
    if ($ok) { $script:pass++ } else { $script:fail++ }
    $tag = if ($ok) { 'PASS' } else { 'FAIL' }
    Write-Host ('{0} {1}  {2}  [{3}]' -f $id, $tag, $title, $detail)
}

$App = Join-Path $Root 'app'
$Py = Join-Path $App '.venv\Scripts\python.exe'
$CfgFile = Join-Path $Root 'config\ccp.env'
$ExpectedDb = Join-Path $Root 'data\ccp.db'

# ---------------------------------------------------------------- 1) 8787 port
$listen8787 = @(Get-NetTCPConnection -LocalPort 8787 -State Listen -ErrorAction SilentlyContinue)
Add-Result 'S01' 'control plane listens on 8787' ($listen8787.Count -ge 1) `
    ('listeners=' + $listen8787.Count)

# ------------------------------------------------------------ 2) loopback only
$bad8787 = @($listen8787 | Where-Object { $_.LocalAddress -ne '127.0.0.1' })
Add-Result 'S02' '8787 bound to 127.0.0.1 only' ($listen8787.Count -ge 1 -and $bad8787.Count -eq 0) `
    ('addresses=' + (($listen8787 | ForEach-Object { $_.LocalAddress }) -join ','))

# --------------------------------------------------------------- 3) openapi
$openapiOk = $false
try {
    $spec = Invoke-RestMethod -Uri 'http://127.0.0.1:8787/openapi.json' -TimeoutSec 8
    $openapiOk = [bool]$spec.openapi
} catch {}
Add-Result 'S03' 'GET /openapi.json returns a spec' $openapiOk 'http=127.0.0.1:8787/openapi.json'

# ----------------------------------------------------- 4) identity / db / version
$infoOk = $false
$infoDetail = 'unreachable'
$expectedVersion = ''
try {
    $pv = Select-String -Path (Join-Path $App 'pyproject.toml') -Pattern '^version\s*=\s*"([^"]+)"' |
        Select-Object -First 1
    if ($pv) { $expectedVersion = $pv.Matches[0].Groups[1].Value }
    $info = Invoke-RestMethod -Uri 'http://127.0.0.1:8787/api/system/info' -TimeoutSec 8
    $infoOk = ($info.mock -eq $false) -and ($info.db_path -ieq $ExpectedDb) -and
              ($info.version -eq $expectedVersion)
    $infoDetail = ('version=' + $info.version + ' expected=' + $expectedVersion +
                   ' mock=' + $info.mock + ' db=' + $info.db_path)
} catch {
    $infoDetail = 'probe failed'
}
Add-Result 'S04' 'system info matches production db and version' $infoOk $infoDetail

# ------------------------------------------------------------- 5-7) MCP + driver
$probe = $null
try {
    $probeRaw = & $Py (Join-Path $App 'scripts\smoke_probe.py') --since-minutes $SinceMinutes 2>$null
    $probe = ($probeRaw | Out-String).Trim() | ConvertFrom-Json
} catch {}
if ($null -eq $probe) { $probe = [PSCustomObject]@{} }

$mcpNoauth = $probe.mcp_noauth
Add-Result 'S05' 'MCP rejects request without token' ($mcpNoauth -eq 401) `
    ('status=' + $mcpNoauth)

$mcpTools = [int]($probe.mcp_tools)
Add-Result 'S06' 'MCP initialize 200 and tools >= 81' `
    (($probe.mcp_init -eq 200) -and ($mcpTools -ge 81)) `
    ('init=' + $probe.mcp_init + ' tools=' + $mcpTools)

Add-Result 'S07' 'embedded driver login probe succeeds' `
    (($probe.driver_retcode -eq 0) -and [bool]$probe.driver_login) `
    ('retcode=' + $probe.driver_retcode + ' logged_in=' + [bool]$probe.driver_login)

# ----------------------------------------------------- 8) 3000/3001 loopback
$driverPorts = @(3000, 3001)
$driverBad = @()
$driverSeen = 0
foreach ($p in $driverPorts) {
    $ls = @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue)
    $driverSeen += $ls.Count
    $driverBad += @($ls | Where-Object { $_.LocalAddress -ne '127.0.0.1' })
}
Add-Result 'S08' 'OneBot 3000/3001 bound to 127.0.0.1 only' `
    ($driverSeen -ge 2 -and $driverBad.Count -eq 0) `
    ('listeners=' + $driverSeen + ' off-loopback=' + $driverBad.Count)

# --------------------------------------------------------------- 9) 5099 loopback
$listen5099 = @(Get-NetTCPConnection -LocalPort 5099 -State Listen -ErrorAction SilentlyContinue)
$bad5099 = @($listen5099 | Where-Object { $_.LocalAddress -ne '127.0.0.1' })
Add-Result 'S09' 'SnowLuma WebUI 5099 bound to 127.0.0.1 only' `
    ($listen5099.Count -ge 1 -and $bad5099.Count -eq 0) `
    ('listeners=' + $listen5099.Count + ' off-loopback=' + $bad5099.Count)

# --------------------------------------------------- 10) bot state readable
# 注意：这里不再要求 paused。线上允许 working，闸门只校验“状态可读且合法”，
# 重启前后是否保持原状态由 scripts\deploy_gate.py 负责。
$bot = $null
$botOk = $false
$botDetail = 'unreachable'
try {
    $fleet = Invoke-RestMethod -Uri 'http://127.0.0.1:8787/api/fleet/bots' -TimeoutSec 8
    $items = @($fleet.items)
    if ($items.Count -ge 1) { $bot = $items[0] }
    $allowedStates = @('working', 'paused', 'stopped')
    $badStates = @($items | Where-Object { $_.work_state -notin $allowedStates })
    # 值班账号 = 至少绑定一个非空群号的白名单；空壳记录不参与门禁。
    $dutyBots = @()
    foreach ($it in $items) {
        $gs = @($it.config.groups | Where-Object { $_ -ne $null -and "$_" -ne '' })
        if ($gs.Count -gt 0) { $dutyBots += $it }
    }
    $accounts = @($dutyBots | ForEach-Object {
        if ($_.self_id) { [string]$_.self_id } elseif ($_.config.uin) { [string]$_.config.uin } else { '' }
    } | Where-Object { $_ })
    $dupAccounts = @($accounts | Group-Object | Where-Object { $_.Count -gt 1 })
    $botOk = ($items.Count -ge 1) -and ($badStates.Count -eq 0) -and ($dutyBots.Count -ge 1) -and ($dupAccounts.Count -eq 0)
    $botDetail = ('bots=' + $items.Count + ' duty=' + $dutyBots.Count + ' bad_state=' + $badStates.Count + ' dup_account=' + $dupAccounts.Count)
} catch {}
Add-Result 'S10' 'duty bot state valid and account unique' $botOk $botDetail

# --------------------------------------------------- 11) groups well-formed
$groups = @()
if ($bot -and $bot.config) { $groups = @($bot.config.groups) }
$groupsOk = ($null -ne $bot) -and (($groups | Where-Object { -not ("$_" -match '^-?\d+$') }).Count -eq 0)
Add-Result 'S11' 'group allow-list is a well-formed list' $groupsOk `
    ('groups=' + $groups.Count)

# ------------------------------------------------------- 12) announce disabled
$announceEnabled = $null
if ($bot -and $bot.config -and $bot.config.announce) {
    $announceEnabled = [bool]$bot.config.announce.enabled
}
Add-Result 'S12' 'scheduled announce stays disabled' ($announceEnabled -ne $true) `
    ('enabled=' + $announceEnabled)

# --------------------------------------------------------- 13) scheduled tasks
$taskNames = @('Chatbot-QD-Start', 'Chatbot-QD-Health', 'Chatbot-QD-Announce')
$missingTasks = @()
$disabledTasks = @()
foreach ($n in $taskNames) {
    $t = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
    if (-not $t) { $missingTasks += $n }
    elseif ($t.State -eq 'Disabled') { $disabledTasks += $n }
}
# S12 要求 announce 在配置层保持关闭；计划任务存在即可，允许其被禁用，
# 避免“任务必须 enabled”和“announce 必须 disabled”互相打架。
$disabledRequired = @($disabledTasks | Where-Object { $_ -ne 'Chatbot-QD-Announce' })
Add-Result 'S13' 'start/health tasks enabled; announce task registered (disabled allowed)' `
    ($missingTasks.Count -eq 0 -and $disabledRequired.Count -eq 0) `
    ('missing=' + ($missingTasks -join ',') + ' disabled=' + ($disabledTasks -join ',') +
     ' allowed_disabled=Chatbot-QD-Announce')

# ------------------------------------- 14) real group read-only (no messages)
# 真实群侧只做只读探测：拉一次群列表，证明链路可读；不统计静默窗口、不发消息。
# 功能链路的收发由 scripts\smoke_isolated.py 在隔离端口 + 假 OneBot 上验证。
$driverGroupsOk = [bool]$probe.driver_groups_ok
$driverGroups = $probe.driver_groups
Add-Result 'S14' 'real group side readable (get_group_list, read-only)' `
    $driverGroupsOk `
    ('driver_groups_ok=' + $driverGroupsOk + ' groups=' + $driverGroups + ' group_recent=' + $probe.group_recent)

# ---------------------------------------------------------------------- summary
Write-Host ''
Write-Host ('SMOKE ' + $script:pass + '/' + ($script:pass + $script:fail) + ' passed')
if ($script:fail -gt 0) {
    Write-Host 'Smoke gate failed. Do not deploy or merge.' -ForegroundColor Red
    exit 1
}
Write-Host 'Smoke gate passed.' -ForegroundColor Green
exit 0
