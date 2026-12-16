# Shared helpers for the PowerShell scripts. Do not run this file directly.
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot
$VenvPython = Join-Path $ProjectRoot '.venv\Scripts\python.exe'

function Write-Step([string]$text) {
    Write-Host ''
    Write-Host ('=' * 70) -ForegroundColor DarkCyan
    Write-Host $text -ForegroundColor Cyan
    Write-Host ('=' * 70) -ForegroundColor DarkCyan
}

function Write-Ok([string]$text)   { Write-Host "[ok] $text" -ForegroundColor Green }
function Write-Warn([string]$text) { Write-Host "[warning] $text" -ForegroundColor Yellow }
function Write-Fail([string]$text) { Write-Host "[error] $text" -ForegroundColor Red }

function Assert-Venv {
    if (-not (Test-Path $VenvPython)) {
        Write-Fail 'The Python environment (.venv) is missing. Run scripts\setup_app.ps1 first.'
        exit 1
    }
}

function Invoke-Python {
    # Runs the project's Python with the given arguments and stops if it fails.
    # (Plain function using $args so options such as -m are passed straight to Python.)
    Assert-Venv
    & $VenvPython @args
    if ($LASTEXITCODE -eq 3) {
        Write-Warn "Stopped: python $($args -join ' ') needs data that is not there yet. Follow the [next step] note above."
        exit 3
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Fail "python $($args -join ' ') failed (exit code $LASTEXITCODE). Read the messages above."
        exit $LASTEXITCODE
    }
}
