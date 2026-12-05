# ACS one-command setup for Windows:   powershell -ExecutionPolicy Bypass -File setup.ps1
# Creates .venv, installs everything, downloads the browsers, creates .env and checks every layer.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py) { throw "Python 3.11+ not found. Install it from https://www.python.org/downloads/ (tick 'Add to PATH') and run this again." }
& $py -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if ($LASTEXITCODE -ne 0) { throw "Python 3.11 or newer is needed (found: $(& $py --version))." }

if (-not (Test-Path .venv)) { & $py -m venv .venv }
$venv = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
& $venv -m pip install --upgrade pip
& $venv -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed (see the error above)." }
& $venv -m acs.install @args

Write-Host ""
Write-Host "Done. Start ACS:  .venv\Scripts\python.exe start.py      then open http://127.0.0.1:8900/app/"
Write-Host "Add to Claude Code:  claude mcp add --transport http -s user acs http://127.0.0.1:8900/mcp"
