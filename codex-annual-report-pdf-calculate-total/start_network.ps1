$ErrorActionPreference = "Stop"

$Python = "C:\Users\24141665\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$App = Join-Path $PSScriptRoot "app.py"

if (-not (Test-Path $Python)) {
  Write-Host "Bundled Python was not found. Update the Python path in start_network.ps1."
  exit 1
}

$env:HOST = "0.0.0.0"
$env:PORT = "8765"

Write-Host "Starting the app for network access..."
Write-Host "For devices on the same WiFi, open this computer's IPv4 address with port 8765."
Write-Host "Example: http://192.168.1.20:8765"
Write-Host "For friends on a different WiFi, deploy this app to a public host or tunnel this port to get a public URL."

& $Python $App
