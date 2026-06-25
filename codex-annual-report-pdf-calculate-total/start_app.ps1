$ErrorActionPreference = "Stop"

$Python = "C:\Users\24141665\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$App = Join-Path $PSScriptRoot "app.py"

if (-not (Test-Path $Python)) {
  Write-Host "Bundled Python was not found. Update the Python path in start_app.ps1."
  exit 1
}

& $Python $App
