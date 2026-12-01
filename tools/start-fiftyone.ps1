Import-Module (Join-Path $PSScriptRoot "paths.psm1") -Force
$ErrorActionPreference = "Stop"

# Note there is no proxy set anywhere in here. The original single-machine build
# hardcoded http://127.0.0.1:10808; on a machine without that proxy it makes
# startup hang instead of failing visibly.
Set-FiftyOneEnv

$existing = Get-NetTCPConnection -LocalPort $FiftyOnePort -State Listen -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "图库已在运行 (http://127.0.0.1:$FiftyOnePort)"
    exit 0
}

$py = Get-FoPython
if (-not (Test-Path $py)) {
    Write-Host "找不到 Python：$py" -ForegroundColor Red
    Write-Host "安装可能不完整，请运行 检查状态.cmd" -ForegroundColor Red
    exit 1
}

$log = Join-Path (Get-FoRoot) ("logs\fiftyone-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null

# launch_app.py uses the Python API rather than the fiftyone.exe console script,
# which would still point at the machine this package was built on.
$proc = Start-Process -FilePath $py `
    -ArgumentList ('"{0}"' -f (Join-Path (Get-ToolsDir) "launch_app.py")) `
    -WorkingDirectory (Get-ToolsDir) `
    -RedirectStandardOutput $log `
    -RedirectStandardError "$log.err" `
    -WindowStyle Hidden -PassThru

$proc.Id | Set-Content (Join-Path (Get-FoRoot) "fiftyone.pid")

for ($i = 0; $i -lt 120; $i++) {
    Start-Sleep -Milliseconds 500
    if (Get-NetTCPConnection -LocalPort $FiftyOnePort -State Listen -ErrorAction SilentlyContinue) {
        Write-Host "图库已启动 (pid $($proc.Id)) -> http://127.0.0.1:$FiftyOnePort"
        exit 0
    }
    if ($proc.HasExited) {
        Write-Host "图库进程已退出。日志：" -ForegroundColor Red
        Get-Content "$log.err" -Tail 20 -ErrorAction SilentlyContinue
        exit 1
    }
}

Write-Host "图库 60 秒内没有就绪（首次启动要初始化数据库，可能偏慢）。" -ForegroundColor Yellow
Write-Host "日志：$log"
exit 1
