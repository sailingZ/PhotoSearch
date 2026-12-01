Import-Module (Join-Path $PSScriptRoot "paths.psm1") -Force
$ErrorActionPreference = "Continue"
chcp 65001 > $null

Write-Host "=== 1/3 向量库 ===" -ForegroundColor Cyan
& (Join-Path $PSScriptRoot "start-qdrant.ps1")

Write-Host "`n=== 2/3 图库 ===" -ForegroundColor Cyan
& (Join-Path $PSScriptRoot "start-fiftyone.ps1")

Write-Host "`n=== 3/3 检索服务 ===" -ForegroundColor Cyan
Write-Host "首次启动要把模型读进显存（约 8 GB），可能要等一两分钟。" -ForegroundColor DarkGray
& (Join-Path $PSScriptRoot "start-search-ui.ps1")

Write-Host ""
Write-Host "图库  : http://127.0.0.1:$FiftyOnePort" -ForegroundColor Green
Write-Host "搜索  : http://127.0.0.1:$SearchPort" -ForegroundColor Green
Write-Host ""

# Only open a browser if there is actually something to look at; on a fresh
# install the sensible next stop is 图库管理.cmd, not an empty grid.
$empty = $true
try {
    $st = Invoke-RestMethod -Uri "http://127.0.0.1:$QdrantPort/collections/$Collection" -TimeoutSec 5
    $empty = $st.result.points_count -le 0
} catch { }

if ($empty) {
    Write-Host "图库还是空的。请运行 图库管理.cmd -> 添加图片并建立索引。" -ForegroundColor Yellow
} else {
    Start-Process "http://127.0.0.1:$SearchPort"
}
