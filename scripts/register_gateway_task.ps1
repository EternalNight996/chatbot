# 注册「SnowLuma 保活」计划任务（一次性）
# 作用：每 1 分钟检查 node index.mjs 是否在跑，没跑就拉起；
#       配合 ccp 的 watchdog（自动注入 hook），实现协议端掉线自愈。
$root = 'F:\MyApp\eternal\chatbot'
$ps = "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
$action = New-ScheduledTaskAction -Execute $ps -Argument ('-NoProfile -ExecutionPolicy Bypass -File "' + $root + '\scripts\gateway_keepalive.ps1"')
$t1 = New-ScheduledTaskTrigger -AtLogOn
$t2 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest
Unregister-ScheduledTask -TaskName 'CCP_SnowLuma' -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName 'CCP_SnowLuma' -Action $action -Trigger @($t1, $t2) -Principal $principal -Force | Out-Null
Write-Host 'CCP_SnowLuma registered (每分钟保活)' -ForegroundColor Green
Start-ScheduledTask -TaskName 'CCP_SnowLuma'
