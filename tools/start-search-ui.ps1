Import-Module (Join-Path $PSScriptRoot "paths.psm1") -Force
$ErrorActionPreference = "Stop"

$Root = Get-V4Root
$py = Get-V4Python

& (Join-Path $PSScriptRoot "start-qdrant.ps1") | Out-Null

try {
    Invoke-RestMethod -Uri "http://127.0.0.1:$SearchPort/api/status" -TimeoutSec 3 | Out-Null
    Write-Host "检索服务已在运行 (http://127.0.0.1:$SearchPort)"
    exit 0
} catch { }

# The model sits at ~8.4 GB and peaks near 9.5 GB on a 12 GB card, so the
# indexer and the search service cannot both hold it. Warn rather than block --
# the user may genuinely want to stop the indexer next.
$indexPid = Join-Path $Root "state\index.pid"
if (Test-Path $indexPid) {
    $ip = Get-Content $indexPid
    if (Get-Process -Id $ip -ErrorAction SilentlyContinue) {
        Write-Warning "索引任务正在运行，占用约 9.5 GB 显存。"
        Write-Warning "现在搜索很可能显存不足。请先运行 tools\stop-index.ps1。"
    }
}

$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"
New-Item -ItemType Directory -Force (Join-Path $Root "logs") | Out-Null
$log = Join-Path $Root ("logs\search-ui-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")

$proc = Start-Process -FilePath $py `
    -ArgumentList ('"{0}"' -f (Join-Path $Root "scripts\webapp.py")), "--port", "$SearchPort" `
    -WorkingDirectory (Join-Path $Root "scripts") `
    -RedirectStandardOutput $log -RedirectStandardError "$log.err" `
    -WindowStyle Hidden -PassThru

$proc.Id | Set-Content (Join-Path $Root "state\webapp.pid")

# First start pays the model load (~8 GB off disk), so allow generous time.
for ($i = 0; $i -lt 240; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        Invoke-RestMethod -Uri "http://127.0.0.1:$SearchPort/api/status" -TimeoutSec 2 | Out-Null
        Write-Host "检索服务已启动 (pid $($proc.Id)) -> http://127.0.0.1:$SearchPort"
        exit 0
    } catch { }
    if ($proc.HasExited) {
        Write-Host "检索服务进程已退出。日志：" -ForegroundColor Red
        Get-Content "$log.err" -Tail 20 -ErrorAction SilentlyContinue
        exit 1
    }
}

Write-Host "检索服务 120 秒内没有就绪。日志：$log" -ForegroundColor Yellow
exit 1
