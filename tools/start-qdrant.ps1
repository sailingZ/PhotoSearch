Import-Module (Join-Path $PSScriptRoot "paths.psm1") -Force
$ErrorActionPreference = "Stop"

$Root = Get-QdrantRoot

New-Item -ItemType Directory -Force "$Root\storage", "$Root\snapshots", "$Root\temp", "$Root\logs" | Out-Null

try {
    Invoke-RestMethod -Uri "http://127.0.0.1:$QdrantPort/healthz" -TimeoutSec 3 | Out-Null
    Write-Host "Qdrant 已在运行 (http://127.0.0.1:$QdrantPort)"
    exit 0
} catch { }

# Every path is passed by environment rather than baked into config.yaml, so the
# install stays relocatable. config.yaml still carries the same values as a
# fallback; the installer rewrites it.
$env:QDRANT__STORAGE__STORAGE_PATH   = "$Root\storage"
$env:QDRANT__STORAGE__SNAPSHOTS_PATH = "$Root\snapshots"
$env:QDRANT__STORAGE__TEMP_PATH      = "$Root\temp"
$env:QDRANT__TELEMETRY_DISABLED      = "true"
$env:TMP  = "$Root\temp"
$env:TEMP = "$Root\temp"
$env:NO_PROXY = "127.0.0.1,localhost"

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$log = "$Root\logs\qdrant-$stamp.log"

$p = Start-Process -FilePath "$Root\bin\qdrant.exe" `
    -ArgumentList "--config-path", ('"{0}"' -f (Join-Path $Root "config\config.yaml")) `
    -WorkingDirectory $Root `
    -RedirectStandardOutput $log `
    -RedirectStandardError "$log.err" `
    -WindowStyle Hidden -PassThru

$p.Id | Set-Content "$Root\qdrant.pid"

for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        Invoke-RestMethod -Uri "http://127.0.0.1:$QdrantPort/healthz" -TimeoutSec 2 | Out-Null
        Write-Host "Qdrant 已启动 (pid $($p.Id))"
        exit 0
    } catch { }
}

Write-Host "Qdrant 30 秒内没有就绪。请查看日志：" -ForegroundColor Red
Write-Host "  $log"
Write-Host "  $log.err"
exit 1
