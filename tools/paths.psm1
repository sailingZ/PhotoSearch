# Single source of truth for every path in the stack (PowerShell side).
#
# Mirrors tools\paths.py. The install root is derived from this module's own
# location, so the tree can be moved anywhere and still work -- only the four
# files listed in fix-paths.ps1 cannot self-locate.
#
# Usage in any script:
#     Import-Module (Join-Path $PSScriptRoot "..\tools\paths.psm1") -Force

$script:ToolsDir = $PSScriptRoot
$script:Root     = Split-Path -Parent $PSScriptRoot

function Get-PsRoot        { $script:Root }
function Get-FoRoot        { Join-Path $script:Root "fiftyone" }
function Get-V4Root        { Join-Path $script:Root "fiftyone-v4" }
function Get-QdrantRoot    { Join-Path $script:Root "qdrant" }
function Get-ToolsDir      { $script:ToolsDir }

function Get-FoPython      { Join-Path (Get-FoRoot) "venv\Scripts\python.exe" }
function Get-V4Python      { Join-Path (Get-V4Root) "venv\Scripts\python.exe" }

# The library location lives in a plain text file so that moving the images
# never requires editing code. library-manager.ps1 rewrites it and then repairs
# FiftyOne + Qdrant to match.
function Get-LibraryDir {
    $f = Join-Path $script:Root "library.txt"
    if (Test-Path $f) {
        # ReadAllText honours a BOM if present and strips it; Get-Content -Raw
        # on PS 5.1 would hand back the BOM as a leading character.
        $p = [System.IO.File]::ReadAllText($f).Trim().Trim('"')
        if ($p) { return $p }
    }
    return (Join-Path $script:Root "library")
}

function Set-LibraryDir {
    param([Parameter(Mandatory)][string]$Path)
    $full = [System.IO.Path]::GetFullPath($Path)
    # NOT Set-Content -Encoding UTF8: on PS 5.1 that always emits a BOM, which
    # then becomes part of the path string on the Python side.
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText((Join-Path $script:Root "library.txt"), $full, $utf8NoBom)
    return $full
}

# ------------------------------------------------------------------ constants
$FiftyOnePort = 5151
$SearchPort   = 5152
$QdrantPort   = 6333
$FoDataset    = "product-photography"
$Collection   = "product_photography_jina_v4_mv"

# ------------------------------------------------------------------ env
function Set-FiftyOneEnv {
    <#
      Environment for the FiftyOne (V2 venv) process. Caches and temp all stay
      inside the install tree so nothing lands on C:.

      Note there is deliberately NO proxy set here. The original single-machine
      build hardcoded http://127.0.0.1:10808; colleagues have no such proxy and
      it would hang startup.
    #>
    $fo = Get-FoRoot
    $env:FIFTYONE_CONFIG_PATH       = Join-Path $fo "config.json"
    $env:FIFTYONE_APP_CONFIG_PATH   = Join-Path $fo "app-config.json"
    $env:FIFTYONE_BRAIN_CONFIG_PATH = Join-Path $fo "brain-config.json"
    $env:PYTHONPATH                 = (Join-Path $fo "brain_backends") + ";" + $env:PYTHONPATH
    $env:PYTHONUTF8                 = "1"
    $env:PYTHONIOENCODING           = "utf-8"
    $env:HF_HOME                    = Join-Path $fo "cache\huggingface"
    $env:HF_HUB_CACHE               = Join-Path $fo "cache\huggingface\hub"
    $env:HUGGINGFACE_HUB_CACHE      = Join-Path $fo "cache\huggingface\hub"
    $env:TORCH_HOME                 = Join-Path $fo "cache\torch"
    $env:PYTORCH_CUDA_ALLOC_CONF    = "expandable_segments:True"
    $env:TMP                        = Join-Path $fo "temp"
    $env:TEMP                       = Join-Path $fo "temp"
    $env:NO_PROXY                   = "127.0.0.1,localhost"
    foreach ($p in "HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy") {
        Remove-Item "env:$p" -ErrorAction SilentlyContinue
    }
    New-Item -ItemType Directory -Force (Join-Path $fo "temp") | Out-Null
}

Export-ModuleMember -Function * -Variable FiftyOnePort,SearchPort,QdrantPort,FoDataset,Collection
