param([string]$Path = ".")
# 隐私清理自检：真实群号 / 个人 QQ / 二维码资产
$ErrorActionPreference = "Stop"
$resolved = (Resolve-Path $Path).Path
$ids = @("984074316", "2472674814")
$textExt = @(".md", ".py", ".js", ".html", ".json", ".ps1", ".bat", ".toml", ".sql", ".yml", ".css", ".txt", ".rs")
$hits = @()
$files = Get-ChildItem -Path $resolved -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $textExt -contains $_.Extension -and $_.FullName -notmatch "\\\.git\\" }
foreach ($f in $files) {
    $content = Get-Content -LiteralPath $f.FullName -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
    if ($null -eq $content) { continue }
    foreach ($id in $ids) {
        $n = ([regex]::Matches($content, [regex]::Escape($id))).Count
        if ($n -gt 0) { $hits += [pscustomobject]@{ Id = $id; Count = $n; File = $f.FullName.Substring($resolved.Length) } }
    }
}
$qr = Get-ChildItem -Path $resolved -Recurse -File -Filter "qq-qr.png" -ErrorAction SilentlyContinue
"SCAN_ROOT=$resolved"
if ($hits.Count -eq 0) { "ID_HITS=0" } else {
    "ID_HITS=" + ($hits | Measure-Object Count -Sum).Sum
    $hits | Format-Table -AutoSize | Out-String -Width 160
}
if ($qr) { "QR_FOUND=" + ($qr.FullName -join "; ") } else { "QR_FOUND=none" }
if ($hits.Count -gt 0 -or $qr) { exit 1 } else { "RESULT=PASS"; exit 0 }
