# 安装 / 修复。可以反复运行。
#
# The tree self-locates: every script derives the install root from its own
# path, so "installing" is really just the handful of files that genuinely
# cannot do that, plus a pre-flight check of the machine.
#
# Run this again any time the folder is moved to another drive.
#
#   .\install.ps1                          交互式
#   .\install.ps1 -Library D:\图片 -Quiet   无人值守
param(
    [string]$Library,
    [switch]$Quiet          # 不提问、不等待按键
)

Import-Module (Join-Path $PSScriptRoot "tools\paths.psm1") -Force
$ErrorActionPreference = "Continue"
chcp 65001 > $null

$Root = Get-PsRoot
if (!(Test-Path (Get-FoPython)) -or !(Test-Path (Get-V4Python)) -or !(Test-Path (Join-Path $Root "qdrant\bin\qdrant.exe"))) { Write-Error "请按 README.md 先运行 bootstrap.ps1 准备依赖"; exit 1 }
$fail = 0
$warn = 0

function Ok   ($m) { Write-Host "  [OK] $m" -ForegroundColor Green }
function Warn ($m) { Write-Host "  [!!] $m" -ForegroundColor Yellow; $script:warn++ }
function Bad  ($m) { Write-Host "  [XX] $m" -ForegroundColor Red;    $script:fail++ }

Write-Host ""
Write-Host "===========================================" -ForegroundColor Cyan
Write-Host "   图片语义搜索  安装 / 修复" -ForegroundColor Cyan
Write-Host "===========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "安装位置: $Root"
Write-Host ""

# ------------------------------------------------------------------ 1 体检
Write-Host "--- 1/5 检查运行环境 ---" -ForegroundColor Cyan

# 显卡。模型常驻约 8.4 GB、峰值约 9.5 GB，12 GB 是实际下限。
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if (-not $smi) {
    Bad "没有检测到 NVIDIA 显卡驱动（找不到 nvidia-smi）"
    Bad "本系统需要 NVIDIA 显卡，且显存不低于 12 GB"
} else {
    $gpu = (& nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader) -split "`n" | Select-Object -First 1
    $parts = $gpu -split ","
    $name = $parts[0].Trim()
    $memMB = [int](($parts[1] -replace "[^0-9]", ""))
    $drv = $parts[2].Trim()
    Write-Host "  显卡: $name / $memMB MiB / 驱动 $drv"
    if ($memMB -ge 11000) { Ok "显存充足" }
    else { Bad "显存只有 $memMB MiB，模型峰值需要约 9.5 GB，装了也跑不起来" }

    $major = [int](($drv -split "\.")[0])
    if ($major -ge 528) { Ok "驱动版本满足 CUDA 12.8" }
    else { Bad "驱动 $drv 过旧，CUDA 12.8 需要 528 以上，请先升级显卡驱动" }
}

# VC++ 运行库。torch 的 DLL 依赖它，而 torch 的 wheel 并不自带 msvcp140.dll。
# 缺失时的报错是 "DLL load failed"，完全看不出根因，所以这里必须拦住。
$msvcp = Join-Path $env:SystemRoot "System32\msvcp140.dll"
if (Test-Path $msvcp) {
    Ok "VC++ 运行库已安装"
} else {
    $vendor = Join-Path $Root "vendor\vc_redist.x64.exe"
    if (Test-Path $vendor) {
        Write-Host "  正在安装 VC++ 运行库..." -ForegroundColor DarkGray
        Start-Process -FilePath $vendor -ArgumentList "/install", "/quiet", "/norestart" -Wait
        if (Test-Path $msvcp) { Ok "VC++ 运行库安装完成" }
        else { Bad "VC++ 运行库安装失败，请手动运行 vendor\vc_redist.x64.exe" }
    } else {
        Bad "缺少 VC++ 运行库（msvcp140.dll），torch 无法加载"
        Write-Host "     请安装 Microsoft Visual C++ 2015-2022 x64 运行库：" -ForegroundColor Yellow
        Write-Host "     https://aka.ms/vs/17/release/vc_redist.x64.exe" -ForegroundColor Yellow
        Write-Host "     装好后重新运行本程序。" -ForegroundColor Yellow
    }
}

# 磁盘空间：索引会随图片数量增长，向量比图片本身还占地方。
$drive = (Get-Item $Root).PSDrive
if ($drive.Free -gt 20GB) { Ok ("剩余空间 {0:N0} GB" -f ($drive.Free / 1GB)) }
else { Warn ("剩余空间只有 {0:N0} GB，建库时向量库会持续增长" -f ($drive.Free / 1GB)) }

# ------------------------------------------------------------------ 2 venv
Write-Host ""
Write-Host "--- 2/5 修正 Python 环境路径 ---" -ForegroundColor Cyan

# 两个 venv 的 pyvenv.cfg 里记着创建它们的那台机器的绝对路径。基础 Python 就在
# 包内，所以只要把这几行指回来，venv 不用重建就能用。
$basePython = Join-Path $Root "fiftyone\python"
foreach ($venv in @((Join-Path $Root "fiftyone\venv"), (Join-Path $Root "fiftyone-v4\venv"))) {
    $cfg = Join-Path $venv "pyvenv.cfg"
    if (-not (Test-Path $cfg)) { Bad "缺少 $cfg"; continue }
    if (-not (Test-Path (Join-Path $basePython "python.exe"))) { Ok "使用系统 Python 创建的虚拟环境：$venv"; continue }
    $content = @(
        "home = $basePython"
        "include-system-site-packages = false"
        "version = 3.11.9"
        "executable = $basePython\python.exe"
    ) -join "`r`n"
    [System.IO.File]::WriteAllText($cfg, $content + "`r`n",
        (New-Object System.Text.UTF8Encoding($false)))
    Ok ("已修正 " + (Split-Path (Split-Path $cfg) -Leaf) + "\pyvenv.cfg")
}

# ------------------------------------------------------------------ 3 配置
Write-Host ""
Write-Host "--- 3/5 生成配置文件 ---" -ForegroundColor Cyan

$foRoot = Get-FoRoot
$foData = Join-Path $foRoot "data"
$cfg = [ordered]@{
    database_dir        = (Join-Path $foData "database")
    dataset_zoo_dir     = (Join-Path $foData "datasets")
    default_dataset_dir = (Join-Path $foData "datasets")
    model_zoo_dir       = (Join-Path $foData "models")
    plugins_dir         = (Join-Path $foData "plugins")
    default_app_address = "127.0.0.1"
    default_app_port    = $FiftyOnePort
}
$json = $cfg | ConvertTo-Json
[System.IO.File]::WriteAllText((Join-Path $foRoot "config.json"), $json,
    (New-Object System.Text.UTF8Encoding($false)))
Ok "fiftyone\config.json"

$qRoot = Get-QdrantRoot
New-Item -ItemType Directory -Force (Join-Path $qRoot "config") | Out-Null
$yaml = @"
log_level: INFO

storage:
  storage_path: $qRoot\storage
  snapshots_path: $qRoot\snapshots
  temp_path: $qRoot\temp
  on_disk_payload: true

service:
  host: 127.0.0.1
  http_port: $QdrantPort
  grpc_port: 6334
  enable_cors: true

telemetry_disabled: true
"@
[System.IO.File]::WriteAllText((Join-Path $qRoot "config\config.yaml"), $yaml,
    (New-Object System.Text.UTF8Encoding($false)))
Ok "qdrant\config\config.yaml"

foreach ($d in @("fiftyone\temp", "fiftyone\logs", "fiftyone\data\database",
                 "fiftyone-v4\temp", "fiftyone-v4\logs", "fiftyone-v4\state",
                 "qdrant\storage", "qdrant\snapshots", "qdrant\temp", "qdrant\logs")) {
    New-Item -ItemType Directory -Force (Join-Path $Root $d) | Out-Null
}
Ok "工作目录"

# ------------------------------------------------------------------ 4 图库
Write-Host ""
Write-Host "--- 4/5 图库位置 ---" -ForegroundColor Cyan
$current = Get-LibraryDir
Write-Host "  当前设置: $current"
if ($Library) {
    $lib = $Library
} elseif ($Quiet) {
    $lib = ""
} else {
    Write-Host ""
    Write-Host "  图片放在哪个文件夹？（直接回车 = 保持不变）"
    $lib = Read-Host "  路径"
}
if ($lib) {
    $lib = $lib.Trim().Trim('"')
    if (Test-Path $lib -PathType Container) {
        Set-LibraryDir $lib | Out-Null
        Ok "图库位置已设置为 $lib"
    } else {
        Warn "文件夹不存在，保持原设置：$lib"
    }
} else {
    if (-not (Test-Path $current -PathType Container)) {
        New-Item -ItemType Directory -Force $current | Out-Null
    }
    Ok "图库位置: $(Get-LibraryDir)"
}

# ------------------------------------------------------------------ 5 快捷方式
Write-Host ""
Write-Host "--- 5/5 桌面快捷方式 ---" -ForegroundColor Cyan
$desktop = [Environment]::GetFolderPath("Desktop")
$shell = New-Object -ComObject WScript.Shell
foreach ($item in @(
    @{ Name = "图片搜索";     Target = "启动.cmd" }
    @{ Name = "图片搜索-图库管理"; Target = "图库管理.cmd" }
)) {
    try {
        $lnk = $shell.CreateShortcut((Join-Path $desktop ($item.Name + ".lnk")))
        $lnk.TargetPath = Join-Path $Root $item.Target
        $lnk.WorkingDirectory = $Root
        $lnk.Save()
        Ok $item.Name
    } catch {
        Warn ("快捷方式创建失败: " + $item.Name)
    }
}

# ------------------------------------------------------------------ 结果
Write-Host ""
Write-Host "===========================================" -ForegroundColor Cyan
if ($fail -gt 0) {
    Write-Host "  安装未完成：$fail 项需要处理" -ForegroundColor Red
    Write-Host "  请按上面红色提示处理后重新运行本程序。" -ForegroundColor Red
} else {
    Write-Host "  安装完成" -ForegroundColor Green
    Write-Host ""
    Write-Host "  下一步：" -ForegroundColor Green
    Write-Host "    1. 双击「图库管理.cmd」-> 添加图片并建立索引"
    Write-Host "       （约 0.7 秒一张，3000 张大概 35 分钟，可以中断续跑）"
    Write-Host "    2. 建好后双击「启动.cmd」开始使用"
}
Write-Host "===========================================" -ForegroundColor Cyan
if (-not $Quiet) {
    Write-Host ""
    Write-Host "按任意键关闭..." -ForegroundColor DarkGray
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
}
exit $(if ($fail -gt 0) { 1 } else { 0 })
