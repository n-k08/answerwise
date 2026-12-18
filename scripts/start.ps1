param()
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create Python environment' }
}
if (-not (Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
$requirementFile = 'backend/requirements.txt'
& '.venv/Scripts/python.exe' -m pip install -r $requirementFile
if ($LASTEXITCODE -ne 0) { throw 'Backend dependency installation failed' }
Push-Location -LiteralPath (Join-Path $projectRoot 'frontend')
try { npm ci; if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed' } } finally { Pop-Location }
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
$frontendPath = Join-Path $projectRoot 'frontend'
Start-Process -FilePath $pythonPath -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--app-dir', 'backend', '--host', '127.0.0.1', '--port', '8000') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $projectRoot 'backend.log') -RedirectStandardError (Join-Path $projectRoot 'backend-error.log')
Start-Process -FilePath 'npm.cmd' -ArgumentList @('run', 'dev', '--', '--port', '5173', '--strictPort') -WorkingDirectory $frontendPath -WindowStyle Hidden -RedirectStandardOutput (Join-Path $projectRoot 'frontend.log') -RedirectStandardError (Join-Path $projectRoot 'frontend-error.log')
Write-Host 'Answerwise: http://localhost:5173  |  API docs: http://localhost:8000/docs'
Write-Host 'Background process output: backend.log and frontend.log. Model setup: README.md.'
