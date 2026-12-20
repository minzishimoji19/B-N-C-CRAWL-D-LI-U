$ErrorActionPreference = 'Stop'

# Resolve the backend from this script's location so the launcher works on any
# machine and does not overwrite credentials supplied through _api_ref/.env or
# the parent process environment.
$backendRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $backendRoot

python -m uvicorn app.main:app --app-dir src --host 127.0.0.1 --port 8000 --workers 1
