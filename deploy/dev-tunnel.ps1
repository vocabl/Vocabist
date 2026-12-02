<#
Expose a locally running Vocabist API over HTTPS for testing the preview APK on a
phone, until the Cloud Run deployment exists (docs/DEPLOYMENT.md).

  powershell -ExecutionPolicy Bypass -File deploy\dev-tunnel.ps1

What it does:
  1. starts the API (backend/.env, uvicorn on 127.0.0.1:8001) unless already running;
  2. downloads cloudflared (official GitHub release) to %LOCALAPPDATA% if missing;
  3. opens a Cloudflare quick tunnel and prints the https://<random>.trycloudflare.com
     address to enter in the app: Welcome screen -> Server settings.

The address changes every time the tunnel starts and works only while this window
is open. The API enforces its normal authentication; no secret leaves this PC.
Press Ctrl+C to stop the tunnel (the API keeps running until you close it).
#>
param([int]$Port = 8001, [string]$Python = "")
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..")
$Backend = Join-Path $Repo "backend"
if (-not $Python) {
  $venv = Join-Path $env:USERPROFILE ".venvs\vocabist\Scripts\python.exe"
  $Python = if (Test-Path $venv) { $venv } else { "python" }
}

function Test-Api {
  try { (Invoke-RestMethod "http://127.0.0.1:$Port/api/" -TimeoutSec 3).service -eq "vocabist" } catch { $false }
}

if (-not (Test-Api)) {
  Write-Host "Starting the Vocabist API on port $Port ..."
  Start-Process -FilePath $Python -ArgumentList "-m", "uvicorn", "server:app", "--host", "127.0.0.1", "--port", "$Port" `
    -WorkingDirectory $Backend -WindowStyle Minimized | Out-Null
  for ($i = 0; $i -lt 60 -and -not (Test-Api); $i++) { Start-Sleep 2 }
  if (-not (Test-Api)) { throw "The API did not start on port $Port (check backend/.env)." }
}
Write-Host "API is up on http://127.0.0.1:$Port"

$cf = Join-Path $env:LOCALAPPDATA "vocabist-build\cloudflared.exe"
if (-not (Test-Path $cf)) {
  New-Item -ItemType Directory -Force -Path (Split-Path $cf) | Out-Null
  Write-Host "Downloading cloudflared ..."
  Invoke-WebRequest "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile $cf -UseBasicParsing
}

Write-Host "Opening tunnel (the https address appears below in a few seconds) ..."
& $cf tunnel --no-autoupdate --url "http://127.0.0.1:$Port" 2>&1 | ForEach-Object {
  $line = "$_"
  if ($line -match "https://[a-z0-9-]+\.trycloudflare\.com") {
    Write-Host ""
    Write-Host "  Server address for the app:  $($Matches[0])" -ForegroundColor Green
    Write-Host "  (Vocabist -> Welcome -> Server settings -> paste -> Check and connect)"
    Write-Host ""
  }
}
