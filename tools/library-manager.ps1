Import-Module (Join-Path $PSScriptRoot "paths.psm1") -Force
$ErrorActionPreference = "Continue"
chcp 65001 > $null      # 中文输出需要 UTF-8 代码页

$FoPy = Get-FoPython
$V4Py = Get-V4Python
$V4    = Get-V4Root
$Tools = Get-ToolsDir

function Pause-Any {
    Write-Host ""
    Write-Host "按任意键返回菜单..." -ForegroundColor DarkGray
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
}

function Ensure-Services {
    <# Import needs a mongod, indexing needs Qdrant. Start what is missing. #>
    & (Join-Path $Tools "start-qdrant.ps1") | Out-Null
    if (-not (Get-NetTCPConnection -LocalPort $FiftyOnePort -State Listen -ErrorAction SilentlyContinue)) {
        Write-Host "启动图库服务（导入需要数据库）..." -ForegroundColor DarkGray
        & (Join-Path $Tools "start-fiftyone.ps1") | Out-Null
    }
}

function Stop-SearchForGpu {
    <#
      The model is ~8.4 GB resident and peaks near 9.5 GB. On a 12 GB card the
      indexer and the search service cannot both hold it, so indexing while
      search is up means an out-of-memory crash partway through. Returns whether
      the service was actually running, so it can be brought back afterwards.
    #>
    $wasUp = $false
    try {
        Invoke-RestMethod -Uri "http://127.0.0.1:$SearchPort/api/status" -TimeoutSec 3 | Out-Null
        $wasUp = $true
    } catch { }

    if ($wasUp) {
        Write-Host "暂停检索服务以释放显存..." -ForegroundColor DarkGray
        $pidFile = Join-Path $V4 "state\webapp.pid"
        if (Test-Path $pidFile) {
            $wp = Get-Content $pidFile
            Stop-Process -Id $wp -Force -ErrorAction SilentlyContinue
            Remove-Item $pidFile -ErrorAction SilentlyContinue
        }
        Start-Sleep -Seconds 3
    }
    return $wasUp
}

function Build-Index {
    Ensure-Services

    Write-Host ""
    Write-Host "=== 1/7 扫描并导入图片 ===" -ForegroundColor Cyan
    & $FoPy (Join-Path $Tools "import_images.py")
    if ($LASTEXITCODE -ne 0) { Write-Host "导入未完成。" -ForegroundColor Yellow; return }

    Write-Host ""
    Write-Host "=== 2/7 导出样本清单 ===" -ForegroundColor Cyan
    & $FoPy (Join-Path $V4 "scripts\export_samples.py")
    if ($LASTEXITCODE -ne 0) { Write-Host "导出失败。" -ForegroundColor Red; return }

    Write-Host ""
    Write-Host "=== 3/7 准备向量库 ===" -ForegroundColor Cyan
    & $V4Py (Join-Path $V4 "scripts\init_collection.py")

    $searchWasUp = Stop-SearchForGpu

    Write-Host ""
    Write-Host "=== 4/7 建立索引 ===" -ForegroundColor Cyan
    Write-Host "约 0.7 秒一张。可以随时按 Ctrl+C 中断，进度会保留，下次接着跑。" -ForegroundColor DarkGray
    Write-Host ""
    & $V4Py (Join-Path $V4 "scripts\index_images.py") --batch-size 4

    Write-Host ""
    Write-Host "=== 5/7 色调统计 ===" -ForegroundColor Cyan
    Write-Host "让检索页面可以按色彩浓淡/明暗筛选。" -ForegroundColor DarkGray
    & $V4Py (Join-Path $V4 "scripts\color_to_qdrant.py")

    Write-Host ""
    Write-Host "=== 6/7 目录分类 ===" -ForegroundColor Cyan
    Write-Host "把图片所在的文件夹变成可勾选的筛选项。" -ForegroundColor DarkGray
    & $V4Py (Join-Path $V4 "scripts\folders_to_qdrant.py") --root (Get-LibraryDir)
    & $FoPy (Join-Path $V4 "scripts\add_folder_fields.py") --root (Get-LibraryDir) --write-app-config

    Write-Host ""
    Write-Host "=== 7/7 文件名可检索性 ===" -ForegroundColor Cyan
    Write-Host "统计哪些图片的文件名带有效信息，哪些只有相机编号。" -ForegroundColor DarkGray
    & $FoPy (Join-Path $V4 "scripts\text_quality_to_fiftyone.py")

    if ($searchWasUp) {
        Write-Host ""
        Write-Host "恢复检索服务..." -ForegroundColor DarkGray
        & (Join-Path $Tools "start-search-ui.ps1") | Out-Null
    }

    Write-Host ""
    Write-Host "完成。" -ForegroundColor Green
}

function Build-Tags {
    <#
      Optional pass: Qwen3-VL writes Chinese keywords onto every image, which is
      what makes the tag rail on the search page useful and what covers the images
      whose filename is a camera code. Kept out of Build-Index because the weights
      are a separate 17 GB download and the run costs about a second per image.
    #>
    $model = Join-Path (Get-FoRoot) "data\models\qwen3_vl_8b"
    if (-not (Test-Path (Join-Path $model ".download-complete"))) {
        Write-Host ""
        Write-Host "还没有 AI 打标模型。" -ForegroundColor Yellow
        Write-Host "需要下载 Qwen3-VL-8B（约 17 GB，需要能访问 huggingface.co）。"
        Write-Host ""
        if ((Read-Host "现在下载吗？(y/N)") -notmatch '^[yY]') { return }
        & $V4Py (Join-Path $V4 "scripts\download_qwen3vl.py")
        if ($LASTEXITCODE -ne 0) {
            Write-Host "下载未完成，可以稍后重试（会断点续传）。" -ForegroundColor Yellow
            return
        }
    }

    Ensure-Services
    $searchWasUp = Stop-SearchForGpu

    Write-Host ""
    Write-Host "=== 1/2 生成关键词 ===" -ForegroundColor Cyan
    Write-Host "约 1 秒一张。可以随时 Ctrl+C 中断，已完成的会保留，下次接着跑。" -ForegroundColor DarkGray
    Write-Host ""
    & $V4Py (Join-Path $V4 "scripts\keywords_from_images.py")

    Write-Host ""
    Write-Host "=== 2/2 同步到图库 ===" -ForegroundColor Cyan
    & $FoPy (Join-Path $V4 "scripts\keywords_to_fiftyone.py")

    if ($searchWasUp) {
        Write-Host ""
        Write-Host "恢复检索服务..." -ForegroundColor DarkGray
        & (Join-Path $Tools "start-search-ui.ps1") | Out-Null
    }
    Write-Host ""
    Write-Host "完成。检索页面左侧的风格标签现在有内容了。" -ForegroundColor Green
}

function Change-Library {
    Write-Host ""
    Write-Host "当前图库位置: $(Get-LibraryDir)" -ForegroundColor DarkGray
    Write-Host ""
    Write-Host "如果这是第一次设置，直接填图片所在的文件夹。"
    Write-Host "如果图库已经建过索引、现在要换位置，请先把图片整个复制到新位置，"
    Write-Host "本工具会同步更新图库记录和向量库记录（不需要重新索引）。"
    Write-Host ""
    $newPath = Read-Host "新的图库文件夹（留空取消）"
    if (-not $newPath) { return }
    $newPath = $newPath.Trim('"').Trim()

    if (-not (Test-Path $newPath -PathType Container)) {
        Write-Host "文件夹不存在: $newPath" -ForegroundColor Red
        return
    }

    # An empty dataset means nothing has been indexed yet, so there is nothing
    # to remap -- just record the location.
    $hasData = $false
    try {
        $st = Invoke-RestMethod -Uri "http://127.0.0.1:$QdrantPort/collections/$Collection" -TimeoutSec 5
        $hasData = $st.result.points_count -gt 0
    } catch { }

    if (-not $hasData) {
        Set-LibraryDir $newPath | Out-Null
        Write-Host "图库位置已设置为: $newPath" -ForegroundColor Green
        Write-Host "接下来请选择「添加图片并建立索引」。"
        return
    }

    Ensure-Services
    & $FoPy (Join-Path $Tools "relocate_library.py") $newPath
}

function Show-Status {
    Write-Host ""
    & $FoPy (Join-Path $Tools "health_check.py")
}

while ($true) {
    Clear-Host
    Write-Host "===============================" -ForegroundColor Cyan
    Write-Host "        图 库 管 理" -ForegroundColor Cyan
    Write-Host "===============================" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "  图库位置: $(Get-LibraryDir)"
    Write-Host ""
    Write-Host "  1  添加图片并建立索引"
    Write-Host "  2  生成 AI 标签（可选，让检索更准）"
    Write-Host "  3  设置 / 更换图库位置"
    Write-Host "  4  查看状态"
    Write-Host "  0  退出"
    Write-Host ""
    $choice = Read-Host "请选择"

    switch ($choice) {
        "1" { Build-Index;    Pause-Any }
        "2" { Build-Tags;     Pause-Any }
        "3" { Change-Library; Pause-Any }
        "4" { Show-Status;    Pause-Any }
        "0" { exit 0 }
        default { }
    }
}
