# 构建 Windows 桌面端（Tauri 2）
# 本轮定位：连接已有控制面的瘦客户端；不打包、不拉起 sidecar。
# 前置：Rust 工具链 + Node + WebView2
# -OfflineWebView：把 WebView2 离线安装器嵌进 NSIS/MSI（+约127MB），
# 目标机没有 WebView2 且不能联网时用这个变体。
param([switch]$OfflineWebView)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
  $cargoCandidates = @(Get-ChildItem (Join-Path $env:USERPROFILE '.rustup\toolchains\*\bin\cargo.exe') -ErrorAction SilentlyContinue)
  if ($cargoCandidates.Count -gt 0) {
    $env:PATH = $cargoCandidates[0].DirectoryName + ';' + $env:PATH
  } else {
    Write-Host '未检测到 cargo，请先安装 Rust: winget install Rustlang.Rustup' -ForegroundColor Red
    exit 1
  }
}

# 版本一致性：package.json / tauri.conf.json / Cargo.toml 必须同为 1.2.3
$pkgVersion = (Get-Content (Join-Path $root 'package.json') -Raw -Encoding UTF8 | ConvertFrom-Json).version
$confVersion = (Get-Content (Join-Path $root 'src-tauri\tauri.conf.json') -Raw -Encoding UTF8 | ConvertFrom-Json).version
$cargoVersion = (Select-String -Path (Join-Path $root 'src-tauri\Cargo.toml') -Pattern '^version\s*=\s*"([^"]+)"').Matches.Groups[1].Value
if ($pkgVersion -ne $confVersion -or $confVersion -ne $cargoVersion) {
  Write-Host "版本不一致: package=$pkgVersion conf=$confVersion cargo=$cargoVersion" -ForegroundColor Red
  exit 1
}

# 安装前端 CLI（首次）
if (-not (Test-Path 'node_modules')) { npm install --no-audit --no-fund }

# 只出 NSIS；MSI 在 Tauri 2 下是 perUser，会误导 Program Files 安装
$tauriArgs = @('tauri', 'build', '--bundles', 'nsis')
if ($OfflineWebView) {
  $tauriArgs += @('--config', 'tauri.offline.conf.json')
  Write-Host 'offline WebView2 变体：安装包会增大约 127MB' -ForegroundColor Yellow
}
& npx @tauriArgs
Write-Host "产物: desktop\src-tauri\target\release\bundle\nsis\Chatbot_${pkgVersion}_x64-setup.exe" -ForegroundColor Green
