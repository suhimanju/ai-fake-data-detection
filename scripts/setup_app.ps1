<#
.SYNOPSIS
  ONE-TIME SETUP of the AI Fake Data Detection App (Windows). It checks what is already installed,
  installs only what is missing, creates the admin account and starts the app in your browser.
  Datasets, training and predictions are then done in the app (or with the API).
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\setup_app.ps1
  powershell -ExecutionPolicy Bypass -File .\scripts\setup_app.ps1 -DownloadModels   # also fetch CLIP, wav2vec 2.0 and GPT-2 (~1.5 GB) now
  powershell -ExecutionPolicy Bypass -File .\scripts\setup_app.ps1 -NoLaunch -Yes
#>
param(
    [switch]$DownloadModels,     # (default now) download the recommended free models during setup
    [switch]$SkipModels,         # do not download the models now (the app fetches them on first use)
    [switch]$Deploy,             # also install the MongoDB and S3 libraries (requirements-deploy.txt)
    [switch]$NoLaunch,           # set up only, do not start the app
    [switch]$Yes,                # answer yes to installation questions
    [string]$AdminUser = '',     # admin username (asked if empty)
    [int]$Port = 0               # port for the app (default: configs/server.json, 8000)
)
. (Join-Path $PSScriptRoot 'common.ps1')

function Find-Python {
    # Looks for any installed Python 3.10 or newer (3.14 included). Tested versions are tried first.
    $candidates = @(
        @{Exe = 'py'; Args = @('-3.11')}, @{Exe = 'py'; Args = @('-3.12')}, @{Exe = 'py'; Args = @('-3.13')},
        @{Exe = 'py'; Args = @('-3.14')}, @{Exe = 'py'; Args = @('-3.10')}, @{Exe = 'py'; Args = @('-3')},
        @{Exe = 'python'; Args = @()}, @{Exe = 'python3'; Args = @()}
    )
    foreach ($c in $candidates) {
        if (-not (Get-Command $c.Exe -ErrorAction SilentlyContinue)) { continue }
        $v = $null
        try { $v = & $c.Exe @($c.Args) -c "import sys; print('%d.%d.%d' % sys.version_info[:3])" 2>$null } catch { $v = $null }
        if ($LASTEXITCODE -eq 0 -and $v) {
            $parts = "$v".Trim().Split('.')
            if ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 10) {
                $c.Version = "$v".Trim()
                $c.Minor = [int]$parts[1]
                return $c
            }
        }
    }
    return $null
}

function Confirm-Action([string]$question) {
    if ($Yes) { return $true }
    $a = Read-Host "$question [Y/N]"
    return ($a -match '^[Yy]')
}

function Show-Item([string]$name, [bool]$present, [string]$detail) {
    $state = if ($present) { 'already installed' } else { 'not found' }
    $colour = if ($present) { 'Green' } else { 'Yellow' }
    Write-Host ('  {0,-30} {1,-18} {2}' -f $name, $state, $detail) -ForegroundColor $colour
}

function Test-Venv {
    if (-not (Test-Path $VenvPython)) { return $false }
    try { & $VenvPython -c "import sys" 2>$null; return ($LASTEXITCODE -eq 0) } catch { return $false }
}

# ---------------------------------------------------------------------------------------------
Write-Step 'STEP 1/7  Checking what is already on this computer'
$py = Find-Python
$haveWinget = [bool](Get-Command winget -ErrorAction SilentlyContinue)
$haveVenv = Test-Venv
$drive = (Get-Item $ProjectRoot).PSDrive
$freeGB = [math]::Round($drive.Free / 1GB, 1)
Show-Item 'Python 3.10 or newer' ([bool]$py) $(if ($py) { "version $($py.Version)" } else { 'needed' })
Show-Item 'winget (Windows installer)' $haveWinget 'used only if Python must be installed'
Show-Item 'Project environment (.venv)' $haveVenv ''
Write-Host ('  {0,-30} {1} GB free (about 8 GB needed, more for big datasets)' -f 'Disk space', $freeGB)
if ($freeGB -lt 8) { Write-Warn "Only $freeGB GB free on $($drive.Name): - free up space first." }
try {
    $sac = (Get-MpComputerStatus -ErrorAction Stop).SmartAppControlState
    Write-Host ('  {0,-30} {1}' -f 'Smart App Control', $sac)
    if ($sac -eq 'On') { Write-Warn 'Smart App Control is On: it may block Python library files. Step 6 checks this; see the runbook section "When Windows blocks a file".' }
} catch { }

Write-Step 'STEP 2/7  Python'
if ($py) {
    Write-Ok "Python $($py.Version) is already installed - skipping"
    if ($py.Minor -gt 14) { Write-Warn "Python $($py.Version) is newer than the tested versions (3.10 to 3.14). If a library fails to install, install Python 3.13 as well and run this again." }
} else {
    if ($haveWinget -and (Confirm-Action 'Python 3.12 is not installed. Install it for your user account with winget now?')) {
        winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
        $py = Find-Python
    }
    if (-not $py) {
        Write-Fail 'Install Python 3.12 from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), then run this script again.'
        exit 1
    }
    Write-Ok "Python $($py.Version) installed"
}

Write-Step 'STEP 3/7  Project environment (.venv)'
if ($haveVenv) {
    Write-Ok '.venv already exists and works - skipping'
} else {
    if (Test-Path (Join-Path $ProjectRoot '.venv')) {
        Write-Warn '.venv exists but is broken - recreating it'
        Remove-Item (Join-Path $ProjectRoot '.venv') -Recurse -Force
    }
    & $py.Exe @($py.Args) -m venv .venv
    if ($LASTEXITCODE -ne 0) { Write-Fail 'Could not create .venv'; exit 1 }
    Write-Ok '.venv created'
}

Write-Step 'STEP 4/7  Python libraries (only missing or outdated ones are installed)'
Invoke-Python tools/check_requirements.py --install
if ($Deploy) { Invoke-Python -m pip install -r requirements-deploy.txt }

Write-Step 'STEP 5/7  Folders'
$folders = @('data\raw', 'data\datasets',
             'data\manifests', 'secrets', 'models', 'model_store', 'outputs\reports', 'outputs\runs', 'workspace\projects', 'server_data')
$made = 0
foreach ($f in $folders) {
    $p = Join-Path $ProjectRoot $f
    if (-not (Test-Path $p)) { New-Item -ItemType Directory -Force -Path $p | Out-Null; $made++ }
}
if ($made) { Write-Ok "$made missing folders created" } else { Write-Ok 'All folders already exist' }

Write-Step 'STEP 6/7  Health check (libraries load, settings, models)'
if (-not $SkipModels) { Invoke-Python tools/check_setup.py --download-models } else { Invoke-Python tools/check_setup.py }

Write-Step 'STEP 7/7  Admin account'
& $VenvPython -m server.manage has-users
if ($LASTEXITCODE -eq 0) {
    Write-Ok 'An account already exists - skipping (add more users in the app: Users & system)'
} else {
    Write-Host 'Create the first admin account (you will use it to sign in to the app).'
    if ($AdminUser) { Invoke-Python -m server.manage create-admin --username $AdminUser } else { Invoke-Python -m server.manage create-admin }
}

Write-Host ''
Write-Ok 'Setup complete.'
if ($NoLaunch) {
    Write-Host '  Start the app any time with:  powershell -ExecutionPolicy Bypass -File .\scripts\start_app.ps1'
} else {
    if ($Port) { & (Join-Path $PSScriptRoot 'start_app.ps1') -Port $Port } else { & (Join-Path $PSScriptRoot 'start_app.ps1') }
}
