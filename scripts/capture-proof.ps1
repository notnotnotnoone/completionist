# Collects existing proof shots WITHOUT stealing focus, changing settings, or needing UAC.
# Never runs the TSF harness (it needs foreground + taps real Ctrl -- run that only when away).
# Usage: .\scripts\capture-proof.ps1
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$shots = Join-Path $repo "tip\out\shots"
$dest = Join-Path $repo "assets\readme\proof"
New-Item -ItemType Directory -Force -Path $dest | Out-Null
Write-Host "==> Read-only checks (no system changes)"
$task = Get-ScheduledTask -TaskName "Completionist engine" -ErrorAction SilentlyContinue
if ($task) { Write-Host ("logon task: " + $task.State) } else { Write-Host "logon task: not found (engine never installed here)" }
$proc = Get-Process "completionist-engine" -ErrorAction SilentlyContinue
if ($proc) { Write-Host "engine process: running" } else { Write-Host "engine process: not running" }
if (Test-Path $shots) {
  $files = Get-ChildItem $shots -File -ErrorAction SilentlyContinue
  if ($files) {
    Copy-Item $files.FullName -Destination $dest -Force
    Write-Host ("copied " + $files.Count + " file(s) to assets\readme\proof")
  } else {
    Write-Host "tip\out\shots exists but is empty -- run tip\tests\tsf_e2e.ps1 while away to fill it"
  }
} else {
  Write-Host "no tip\out\shots yet -- manual 20-sec captures go in assets\readme\proof (see its README.md)"
}
Write-Host "done. README.md unchanged. No focus stolen, no UAC, no settings touched."
