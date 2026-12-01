Import-Module (Join-Path $PSScriptRoot "paths.psm1") -Force

# Order matters. The indexer is asked to stop first and given time to flush its
# current batch, then the stateless services go, and mongod goes LAST and only
# through its own shutdown command.

Write-Host "=== 1/4 索引任务 ===" -ForegroundColor Cyan
$v4 = Get-V4Root
$indexPid = Join-Path $v4 "state\index.pid"
if ((Test-Path $indexPid) -and (Get-Process -Id (Get-Content $indexPid) -ErrorAction SilentlyContinue)) {
    & (Join-Path $PSScriptRoot "stop-index.ps1")
} else {
    Write-Host "未运行"
}

Write-Host "`n=== 2/4 检索服务 ===" -ForegroundColor Cyan
$webPid = Join-Path $v4 "state\webapp.pid"
if (Test-Path $webPid) {
    $wp = Get-Content $webPid
    $p = Get-Process -Id $wp -ErrorAction SilentlyContinue
    if ($p) {
        # Stateless: it holds the model and talks to Qdrant, owns no data.
        Stop-Process -Id $wp -Force
        Write-Host "已停止 (pid $wp)"
    } else { Write-Host "未运行" }
    Remove-Item $webPid -ErrorAction SilentlyContinue
} else { Write-Host "未运行" }

Write-Host "`n=== 3/4 图库 + mongod ===" -ForegroundColor Cyan
# mongod first, through the admin shutdown command -- see stop_mongod.py for why
# force-killing it is how samples get lost.
$py = Get-FoPython
if (Test-Path $py) {
    & $py (Join-Path $PSScriptRoot "stop_mongod.py")
}
$foPid = Join-Path (Get-FoRoot) "fiftyone.pid"
if (Test-Path $foPid) {
    $fp = Get-Content $foPid
    if (Get-Process -Id $fp -ErrorAction SilentlyContinue) {
        Stop-Process -Id $fp -Force
        Write-Host "图库进程已停止 (pid $fp)"
    }
    Remove-Item $foPid -ErrorAction SilentlyContinue
}

Write-Host "`n=== 4/4 Qdrant ===" -ForegroundColor Cyan
$qPid = Join-Path (Get-QdrantRoot) "qdrant.pid"
if (Test-Path $qPid) {
    $qp = Get-Content $qPid
    if (Get-Process -Id $qp -ErrorAction SilentlyContinue) {
        # Qdrant flushes on SIGTERM; Stop-Process is a hard kill on Windows, but
        # every write here used wait=true so nothing is left unflushed.
        Stop-Process -Id $qp -Force
        Write-Host "已停止 (pid $qp)"
    } else { Write-Host "未运行" }
    Remove-Item $qPid -ErrorAction SilentlyContinue
} else { Write-Host "未运行" }

Write-Host "`n全部服务已停止。" -ForegroundColor Green
