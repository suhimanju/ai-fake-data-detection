# Checks the Docker setup end to end (Windows PowerShell): build, start, health, sign-in, MongoDB, restart, and with -Scale two servers behind nginx.
# Needs Docker Desktop running and a .env file (run scripts\docker_setup.ps1 first). It does NOT delete your data.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\verify_docker.ps1 [-Scale]
param([switch]$Scale)
$ErrorActionPreference = "Continue"
Set-Location (Split-Path -Parent $PSScriptRoot)
$script:pass = 0; $script:fail = 0
function Ok($m)  { Write-Host "  [ok]   $m" -ForegroundColor Green; $script:pass++ }
function Bad($m) { Write-Host "  [FAIL] $m" -ForegroundColor Red; $script:fail++ }
function Chk($m, [scriptblock]$t) { $r = $false; try { $r = [bool](& $t) } catch { $r = $false }; if ($r) { Ok $m } else { Bad $m } }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Write-Host "[FAIL] Docker is not installed"; exit 2 }
docker info *> $null; if ($LASTEXITCODE -ne 0) { Write-Host "[FAIL] Docker is not running. Start Docker Desktop."; exit 2 }
if (-not (Test-Path .env)) { Write-Host "[FAIL] No .env file. Run scripts\docker_setup.ps1 first."; exit 2 }
$env_ = @{}; Get-Content .env | ForEach-Object { if ($_ -match '^\s*([A-Za-z0-9_]+)=(.*)$') { $env_[$Matches[1]] = $Matches[2].Trim() } }
$port = if ($env_.AIVD_PORT_HOST) { $env_.AIVD_PORT_HOST } else { "8000" }
$user = if ($env_.AIVD_ADMIN_USER) { $env_.AIVD_ADMIN_USER } else { "admin" }
$body = @{ username = $user; password = $env_.AIVD_ADMIN_PASSWORD } | ConvertTo-Json
$profiles = @(); if ($Scale) { $profiles = @("--profile", "scale", "--profile", "full") }
function Wait-Health($p, $n) { for ($i = 0; $i -lt $n; $i++) { try { Invoke-RestMethod "http://localhost:$p/api/v1/health" -TimeoutSec 3 | Out-Null; return } catch { Start-Sleep 2 } } }
Write-Host "STEP 1/6  Build and start (the first build takes 5-15 minutes)"
docker compose @profiles up -d --build; if ($LASTEXITCODE -ne 0) { Bad "docker compose up failed (see the messages above; company proxy or registry blocked?)"; exit 1 }
Write-Host "STEP 2/6  Wait for the app"
Wait-Health $port 90
Chk "health answers on port $port" { (Invoke-RestMethod "http://localhost:$port/api/v1/health").status -eq "ok" }
Chk "MongoDB container is healthy" { (docker compose ps mongodb --format "{{.Health}}") -eq "healthy" }
Write-Host "STEP 3/6  Sign in"
$tok = $null; try { $tok = (Invoke-RestMethod "http://localhost:$port/api/v1/auth/login" -Method Post -ContentType "application/json" -Body $body).access_token } catch {}
Chk "admin can sign in" { $tok }
Chk "datasets list works" { Invoke-RestMethod "http://localhost:$port/api/v1/datasets" -Headers @{ Authorization = "Bearer $tok" } | Out-Null; $true }
Write-Host "STEP 4/6  Database"
Chk "the app uses MongoDB" { docker compose exec -T app python -c "from server.db import get_db; import sys; sys.exit(0 if get_db().name=='mongodb' else 1)"; $LASTEXITCODE -eq 0 }
Write-Host "STEP 5/6  Restart: sign-in must survive"
docker compose restart app | Out-Null; Wait-Health $port 60
Chk "admin can sign in again after the restart" { (Invoke-RestMethod "http://localhost:$port/api/v1/auth/login" -Method Post -ContentType "application/json" -Body $body).access_token }
Write-Host "STEP 6/6  Several servers"
if ($Scale) {
  $p2 = if ($env_.AIVD_PROXY_PORT) { $env_.AIVD_PROXY_PORT } else { "8080" }
  Wait-Health $p2 60
  $t2 = $null; try { $t2 = (Invoke-RestMethod "http://localhost:$p2/api/v1/auth/login" -Method Post -ContentType "application/json" -Body $body).access_token } catch {}
  Chk "sign in through the nginx proxy (port $p2)" { $t2 }
  $good = 0; 1..30 | ForEach-Object { try { Invoke-RestMethod "http://localhost:$p2/api/v1/auth/me" -Headers @{ Authorization = "Bearer $t2" } | Out-Null; $good++ } catch {} }
  Chk "30 of 30 requests with ONE token succeed (the token works on both servers)" { $good -eq 30 }
  $a1 = @(docker compose logs app 2>$null | Select-String "auth/me").Count; $a2 = @(docker compose logs app2 2>$null | Select-String "auth/me").Count
  Write-Host "     requests seen by app: $a1, by app2: $a2"
  Chk "both servers received requests (nginx spreads the work)" { $a1 -gt 0 -and $a2 -gt 0 }
} else { Write-Host "  (skipped: add -Scale to test two servers behind nginx)" }
Write-Host ""; Write-Host "RESULT: $script:pass passed, $script:fail failed"
exit $(if ($script:fail -eq 0) { 0 } else { 1 })
