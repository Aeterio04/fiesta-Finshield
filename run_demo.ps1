$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

if (-not (Test-Path "frontend\dist\index.html")) {
    Write-Host "Building frontend bundle..."
    Push-Location frontend
    npm install --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    npm run build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Pop-Location
}

$env:FINSHIELD_API_MODE = "demo"
$env:FINSHIELD_API_HOST = "127.0.0.1"
if (-not $env:FINSHIELD_API_PORT) { $env:FINSHIELD_API_PORT = "8000" }

Write-Host "Starting FinShield demo at http://$($env:FINSHIELD_API_HOST):$($env:FINSHIELD_API_PORT)"
py -3.11 -m uvicorn backend.api.main:app --host $env:FINSHIELD_API_HOST --port $env:FINSHIELD_API_PORT
