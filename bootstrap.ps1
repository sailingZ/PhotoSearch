# Prepare a source checkout on Windows using a system Python 3.11 x64.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

function Run($program, [string[]]$arguments) {
    & $program @arguments
    if ($LASTEXITCODE -ne 0) { throw "$program failed (exit $LASTEXITCODE)" }
}

Run py @('-3.11','-c',"import struct; assert struct.calcsize('P') == 8")
$fo = '.\fiftyone\venv\Scripts\python.exe'
$v4 = '.\fiftyone-v4\venv\Scripts\python.exe'
foreach ($dir in 'fiftyone','fiftyone-v4') {
    if (!(Test-Path "$dir\venv\Scripts\python.exe")) {
        Run py @('-3.11','-m','venv',"$dir\venv")
    }
}
Run $fo @('-m','pip','install','fiftyone==1.19.0')
Run $v4 @('-m','pip','install','--index-url','https://download.pytorch.org/whl/cu128','torch==2.10.0','torchvision==0.25.0')
Run $v4 @('-m','pip','install','transformers==4.57.1','peft==0.20.0','accelerate==1.14.0','bitsandbytes==0.50.0','qdrant-client==1.18.0','Flask==3.1.3','pymongo','sentencepiece','huggingface-hub==0.36.2')

$qbin = '.\qdrant\bin'
New-Item -ItemType Directory -Force $qbin | Out-Null
$archive = Join-Path $qbin 'qdrant.zip'
$url = 'https://github.com/qdrant/qdrant/releases/download/v1.18.3/qdrant-x86_64-pc-windows-msvc.zip'
Invoke-WebRequest -UseBasicParsing $url -OutFile $archive
if ((Get-FileHash $archive -Algorithm SHA256).Hash -ne '984619bbd4032ace578656174c465c5d6b71d1267ecad5b7b4c21cc6549ca833') {
    throw 'Qdrant download failed SHA-256 verification'
}
Expand-Archive $archive -DestinationPath $qbin -Force
Run "$qbin\qdrant.exe" @('--version')

Run $v4 @('-c', "from huggingface_hub import snapshot_download; snapshot_download('jinaai/jina-embeddings-v4', revision='853c867b65b749f3c3c72a06868140d842e04f06', local_dir='fiftyone/data/models/jina_embeddings_v4/jina-embeddings-v4')")
Run $v4 @('-c', 'import torch; assert torch.cuda.is_available()')
Write-Host 'Runtime prepared. Run install.ps1 to configure the library.'
