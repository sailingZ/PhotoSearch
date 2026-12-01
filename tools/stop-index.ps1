Import-Module (Join-Path $PSScriptRoot "paths.psm1") -Force

# Cooperative stop: the indexer checks for this file between images and exits
# after flushing the current batch, so progress is never lost. Killing it
# instead would lose at most one batch, but this is cleaner and just as fast.
$V4 = Get-V4Root
$stop = Join-Path $V4 "state\STOP"
New-Item -ItemType File -Force $stop | Out-Null
Write-Host "已请求停止。索引器会写完当前批次再退出。"

$pidFile = Join-Path $V4 "state\index.pid"
if (Test-Path $pidFile) {
    $ip = Get-Content $pidFile
    for ($i = 0; $i -lt 60; $i++) {
        if (-not (Get-Process -Id $ip -ErrorAction SilentlyContinue)) {
            Write-Host "索引器已停止。" -ForegroundColor Green
            Remove-Item $stop, $pidFile -ErrorAction SilentlyContinue
            exit 0
        }
        Start-Sleep -Seconds 1
    }
    Write-Host "60 秒后仍在运行，可能正在处理一张大图。" -ForegroundColor Yellow
} else {
    Remove-Item $stop -ErrorAction SilentlyContinue
    Write-Host "索引器未在运行。"
}
