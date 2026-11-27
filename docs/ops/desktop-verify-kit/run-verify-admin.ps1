$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if (-not $isAdmin) {
    Write-Host '需要管理员权限，正在请求 UAC 提升……'
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"'))
    $p = Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $argList -Wait -PassThru
    $code = $p.ExitCode
} else {
    $verify = Join-Path $here 'verify-nsis-install.ps1'
    $installer = Join-Path $here 'Chatbot_1.5.0_x64-setup.exe'
    $out = Join-Path $here 'result'
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    Write-Host "验证脚本: $verify"
    Write-Host "安装包:   $installer"
    Write-Host "结果目录: $out"
    Write-Host ''
    Start-Transcript -Path (Join-Path $out 'transcript.txt') -Force | Out-Null
    try {
        & $verify -Installer $installer -ExpectedVersion '1.5.0' -LogDir $out
        $code = $LASTEXITCODE
    } finally {
        try { Stop-Transcript | Out-Null } catch {}
    }
}

$json = Join-Path $here 'result\nsis-verify-result.json'
$errJson = Join-Path $here 'result\nsis-verify-error.json'
Write-Host ''
if (Test-Path $json) {
    $r = Get-Content $json -Raw | ConvertFrom-Json
    Write-Host ("结果: {0}   pass={1}  fail={2}" -f $r.conclusion, $r.pass, $r.fail)
    $r.checks | ForEach-Object { Write-Host ("  {0,-24} {1}  {2}" -f $_.name, $(if ($_.pass) { 'PASS' } else { 'FAIL' }), $_.detail) }
} elseif (Test-Path $errJson) {
    $e = Get-Content $errJson -Raw | ConvertFrom-Json
    Write-Host ("结果: ERROR   {0}" -f $e.error)
    Write-Host "错误文件: $errJson"
} else {
    Write-Host '没有找到结果文件；请把本窗口内容截图发回。'
}
Write-Host ''
Write-Host "退出码: $code"
exit $code
