# Adds the local Llama model ("brain") to Completionist. Run it yourself in PowerShell:
#   .\scripts\install-brain.ps1
# It downloads two things, each from a pinned version and checked against a SHA-256 hash:
#   1. llama-server.exe (llama.cpp b13595, CPU build for Windows x64, about 28 MB) from github.com/ggml-org/llama.cpp
#   2. the fine-tuned SmolLM2-360M model (Q4_K_M, about 271 MB) from huggingface.co/notnotnotnoone/completionist-brain
# and puts them where the engine looks, in %LOCALAPPDATA%\Completionist:
#   runtime\llama\bin\llama-server.exe   and   models\smollm2-360m.gguf (plus a small models\manifest.json)
# Nothing is registered and no admin rights are needed. Safe to run again: files that already match are kept.
# Without these files Completionist keeps working and ranks words from its dictionary alone.
# Options: -DataDir (use this folder instead of %LOCALAPPDATA%\Completionist, e.g. if you set [data] dir in config.toml).
param([string]$DataDir = (Join-Path $env:LOCALAPPDATA "Completionist"))
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # the progress bar makes Invoke-WebRequest much slower

$llamaTag = "b13595"
$llamaZip = "llama-$llamaTag-bin-win-cpu-x64.zip"
$llamaUrl = "https://github.com/ggml-org/llama.cpp/releases/download/$llamaTag/$llamaZip"
$llamaSha = "0694c67b00dde53f8db856474cae4b45ae7619bb25dbec16a10dabc540c98a7f"

$hfRevision = "3c72e86f3ced35013ed7940dd346f6923cadeb4f"
$modelFile = "smollm2-360m.gguf"
$modelUrl = "https://huggingface.co/notnotnotnoone/completionist-brain/resolve/$hfRevision/gguf/$modelFile"
$modelSha = "72d6902f06d3666b862ed756ce96d5248b6733a3aa2fce57cf9e3dccd22e6d4d"
$modelSize = 270595200

$llamaDir = Join-Path $DataDir "runtime\llama"
$serverExe = Join-Path $llamaDir "bin\llama-server.exe"
$modelsDir = Join-Path $DataDir "models"
$modelPath = Join-Path $modelsDir $modelFile
$stamp = Join-Path $llamaDir "bin\.llama-tag"

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }

function Get-Sha256($path) { (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() }

# Downloads to a .part file, checks the hash, and only then moves it into place.
function Download-Verified($url, $dest, $sha) {
    $part = "$dest.part"
    Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
    Invoke-WebRequest -Uri $url -OutFile $part -UseBasicParsing
    $actual = Get-Sha256 $part
    if ($actual -ne $sha) {
        Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
        throw "SHA-256 mismatch for $url`n  expected $sha`n  got      $actual`nNothing was installed."
    }
    Move-Item -LiteralPath $part -Destination $dest -Force
}

Step "Folders under $DataDir"
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $serverExe), $modelsDir | Out-Null

Step "llama-server.exe ($llamaTag, CPU)"
if ((Test-Path $serverExe) -and (Test-Path $stamp) -and ((Get-Content -Raw $stamp).Trim() -eq "$llamaTag $llamaSha")) {
    "Already installed."
} else {
    $work = Join-Path ([IO.Path]::GetTempPath()) ("completionist-llama-" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Force -Path $work | Out-Null
    try {
        $zip = Join-Path $work $llamaZip
        "Downloading $llamaUrl"
        Download-Verified $llamaUrl $zip $llamaSha
        $extracted = Join-Path $work "x"
        Expand-Archive -LiteralPath $zip -DestinationPath $extracted -Force
        $found = Get-ChildItem -LiteralPath $extracted -Recurse -Filter "llama-server.exe" | Select-Object -First 1
        if (-not $found) { throw "llama-server.exe is not in $llamaZip" }
        Copy-Item -Path (Join-Path $found.DirectoryName "*") -Destination (Split-Path -Parent $serverExe) -Recurse -Force
        Set-Content -LiteralPath $stamp -Value "$llamaTag $llamaSha" -Encoding ascii
    } finally {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
    "Installed to $serverExe"
}

Step "SmolLM2-360M model (about 271 MB)"
if ((Test-Path $modelPath) -and ((Get-Item $modelPath).Length -eq $modelSize) -and ((Get-Sha256 $modelPath) -eq $modelSha)) {
    "Already installed."
} else {
    "Downloading $modelUrl"
    Download-Verified $modelUrl $modelPath $modelSha
    "Installed to $modelPath"
}

# The engine only needs the .gguf; the manifest adds the model's name and its tuned confidence threshold (tau).
$manifest = [ordered]@{
    schema = 1
    llama_tag = $llamaTag
    models = @([ordered]@{
        slug = "smollm2-360m"
        name = "SmolLM2-360M (FT)"
        base = "HuggingFaceTB/SmolLM2-360M"
        params_m = 362
        tau = 0.48
        quant = "Q4_K_M"
        file = $modelFile
        size_bytes = $modelSize
        bench_top1_k2 = 68.4
        bench_top3_k2 = 84.0
        bench_gate65_saved = 184.5
    })
}
# No BOM: the engine reads this file as plain UTF-8 JSON.
[IO.File]::WriteAllText((Join-Path $modelsDir "manifest.json"), ($manifest | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))

Write-Host @"

The local model is installed.
  - The engine finds it by itself. Restart it (tray icon > Quit Completionist, then start it again, or sign out and in) so it picks the files up.
  - If either file is ever missing, Completionist quietly falls back to dictionary ranking.
  - Turn it off any time with  [brain] enabled = false  in config.toml.
"@
