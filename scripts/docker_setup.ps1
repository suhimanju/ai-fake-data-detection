<#
.SYNOPSIS
  Sets up and starts the app with Docker (Windows): checks Docker, writes .env (asks for the admin
  password), builds the image, starts the containers and opens the app.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\docker_setup.ps1
  powershell -ExecutionPolicy Bypass -File .\scripts\docker_setup.ps1 -Full          # + MongoDB + MinIO (S3)
  powershell -ExecutionPolicy Bypass -File .\scripts\docker_setup.ps1 -DownloadModels
#>
param([switch]$Full, [switch]$DownloadModels, [int]$Port = 8000)
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot
function Step($t) { Write-Host ''; Write-Host $t -ForegroundColor Cyan }

Step 'STEP 1/4  Docker'
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host '[error] Docker is not installed. Install Docker Desktop from https://www.docker.com/products/docker-desktop/ , start it, then run this again.' -ForegroundColor Red
    exit 1
}
docker info *> $null
if ($LASTEXITCODE -ne 0) { Write-Host '[error] Docker is installed but not running. Start Docker Desktop and wait until it says "running".' -ForegroundColor Red; exit 1 }
Write-Host '[ok] Docker is running' -ForegroundColor Green

Step 'STEP 2/4  Settings (.env)'
if (Test-Path .env) {
    Write-Host '[ok] .env already exists - keeping it (edit it to change settings)' -ForegroundColor Green
} else {
    $pw = Read-Host 'Choose the admin password (8+ characters, letters and numbers)' -AsSecureString
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($pw))
    $envText = (Get-Content .env.example -Raw) -replace 'AIVD_ADMIN_PASSWORD=.*', "AIVD_ADMIN_PASSWORD=$plain" `
                                               -replace 'AIVD_PORT_HOST=.*', "AIVD_PORT_HOST=$Port"
    if ($DownloadModels) { $envText = $envText -replace 'AIVD_DOWNLOAD_MODELS=.*', 'AIVD_DOWNLOAD_MODELS=1' }
    if ($Full) {
        $envText = $envText -replace '# (AIVD_DB_BACKEND|AIVD_MONGODB_URL|AIVD_STORAGE_BACKEND|AIVD_S3_BUCKET|AIVD_S3_ENDPOINT_URL|AIVD_S3_REGION|AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY)=', '$1='
    }
    Set-Content -Path .env -Value $envText -Encoding UTF8
    Write-Host '[ok] .env written' -ForegroundColor Green
}
if (-not (Test-Path imports)) { New-Item -ItemType Directory imports | Out-Null }

Step 'STEP 3/4  Building the image and starting the containers (the first build takes 5-15 minutes)'
if ($Full) { docker compose --profile full up -d --build } else { docker compose up -d --build }
if ($LASTEXITCODE -ne 0) { Write-Host '[error] docker compose failed - read the messages above.' -ForegroundColor Red; exit 1 }

Step 'STEP 4/4  Waiting for the app'
$url = "http://localhost:$Port"
for ($i = 0; $i -lt 90; $i++) {
    try { $r = Invoke-WebRequest "$url/api/v1/health" -UseBasicParsing -TimeoutSec 3; if ($r.StatusCode -eq 200) { break } } catch { }
    Start-Sleep -Seconds 2
}
Write-Host "[ok] The app is running at $url  (API docs: $url/docs)" -ForegroundColor Green
Write-Host '     Stop: docker compose stop     Start again: docker compose start     Logs: docker compose logs -f app'
Start-Process $url
