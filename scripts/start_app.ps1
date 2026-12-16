<#
.SYNOPSIS
  Starts the AI Fake Data Detection App: the API server and the web app at http://localhost:8000
  (opens in your browser). Keep this window open while you use the app; press Ctrl+C to stop it.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\start_app.ps1
  powershell -ExecutionPolicy Bypass -File .\scripts\start_app.ps1 -Port 8080 -NoBrowser
#>
param([int]$Port = 0, [string]$BindHost = '', [switch]$NoBrowser)
. (Join-Path $PSScriptRoot 'common.ps1')
Assert-Venv
$pyArgs = @('-m', 'server')
if ($Port) { $pyArgs += @('--port', $Port) }
if ($BindHost) { $pyArgs += @('--host', $BindHost) }
if ($NoBrowser) { $pyArgs += '--no-browser' }
Write-Step 'Starting the app (press Ctrl+C in this window to stop it)'
Invoke-Python @pyArgs
