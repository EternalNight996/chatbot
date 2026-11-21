# 构建 Windows 桌面端（Tauri 2）
# 前置：Rust 工具链 + Node（已安装）+ WebView2
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
  Write-Host '未检测到 cargo，请先安装 Rust: winget install Rustlang.Rustup' -ForegroundColor Red
  exit 1
}

# 1) 构建 Python sidecar（PyInstaller onedir）
& "$root\scripts\build-sidecar.ps1"

# 2) 拷贝 sidecar 到 Tauri resources
$dst = Join-Path $root 'src-tauri\resources\ccp'
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
New-Item -ItemType Directory -Force (Split-Path $dst) | Out-Null
Copy-Item (Join-Path $root 'dist\ccp') $dst -Recurse

# 3) 安装前端 CLI（首次）
Set-Location $root
if (-not (Test-Path 'node_modules')) { npm install --no-audit --no-fund }

# 4) 构建安装包（NSIS；MSI 需要英文字节集，暂不启用）
npx tauri build --bundles nsis
Write-Host '产物: desktop\src-tauri\target\release\bundle\nsis\' -ForegroundColor Green
