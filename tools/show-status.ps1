Import-Module (Join-Path $PSScriptRoot "paths.psm1") -Force
chcp 65001 > $null

$py = Get-FoPython
if (-not (Test-Path $py)) {
    Write-Host "找不到 Python: $py" -ForegroundColor Red
    Write-Host "安装可能不完整。" -ForegroundColor Red
    exit 1
}

& $py (Join-Path $PSScriptRoot "health_check.py")

Write-Host ""
Write-Host "按任意键关闭..." -ForegroundColor DarkGray
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
