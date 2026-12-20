param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^https://[^/]+$')]
    [string]$FrontendOrigin
)

$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$demoPath = Join-Path $projectRoot 'tmp\demo'
$codePath = Join-Path $demoPath 'access-code.txt'

if (Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue) {
    throw 'Port 8001 is already in use. Stop the previous demo server first.'
}

@'
import secrets, sys
from pathlib import Path
path = Path(sys.argv[1])
path.parent.mkdir(parents=True, exist_ok=True)
if not path.exists():
    path.write_text(secrets.token_urlsafe(24), encoding='utf-8')
'@ | & $python - $codePath
if ($LASTEXITCODE -ne 0) { throw 'Could not prepare the demo access code.' }

$token = (Get-Content -LiteralPath $codePath -Raw).Trim()
if ($token.Length -lt 24) { throw 'The demo access code must contain at least 24 characters.' }

$previous = @{}
foreach ($name in @('DATA_DIR', 'DEMO_ACCESS_TOKEN', 'FRONTEND_ORIGIN')) {
    $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

try {
    $env:DATA_DIR = Join-Path $demoPath 'data'
    $env:DEMO_ACCESS_TOKEN = $token
    $env:FRONTEND_ORIGIN = $FrontendOrigin
    Write-Output "Access code is saved locally at $codePath"
    Write-Output 'Demo documents are isolated under tmp/demo/data. Stop with Ctrl+C.'
    Push-Location $projectRoot
    try { & $python -m uvicorn backend.main:app --host 127.0.0.1 --port 8001 --no-access-log }
    finally { Pop-Location }
} finally {
    foreach ($name in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process')
    }
}
