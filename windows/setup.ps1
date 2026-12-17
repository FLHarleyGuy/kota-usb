# One-time setup: creates a Python virtual environment in the repo and installs pyserial.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { throw 'Python 3.10+ is required: https://www.python.org/downloads/' }
& $python.Source -m venv (Join-Path $root '.venv')
& (Join-Path $root '.venv\Scripts\python.exe') -m pip install -q -r (Join-Path $root 'requirements.txt')
Write-Host 'Ready. Run windows\Start Kota USB.cmd, or windows\install-startup.ps1 to start at sign-in.'
