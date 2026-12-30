<#
.SYNOPSIS
    Démarre l'API FastAPI « Traducteur Fidèle FR » avec l'environnement virtuel du projet.

.DESCRIPTION
    Utilise .venv\Scripts\python.exe (créé à la racine du dépôt) et lance Uvicorn.
    La configuration se fait via backend\.env (copier backend\.env.example) ou
    via les variables d'environnement du processus.

.EXAMPLE
    .\scripts\start-backend.ps1
    .\scripts\start-backend.ps1 -Port 8080 -Reload
#>
param(
    [string]$ListenHost = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$Reload
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root "backend"
$venvPython = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    Write-Host "Environnement Python introuvable : $venvPython" -ForegroundColor Red
    Write-Host "Créez-le à la racine du projet :"
    Write-Host "  python -m venv .venv"
    Write-Host "  .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt"
    exit 1
}

Set-Location $backend
$uvicornArgs = @("-m", "uvicorn", "app.main:app", "--host", $ListenHost, "--port", "$Port")
if ($Reload) { $uvicornArgs += "--reload" }

Write-Host ""
Write-Host "  Traducteur Fidele FR - API" -ForegroundColor Cyan
Write-Host "  URL    : http://${ListenHost}:$Port"
Write-Host "  Docs   : http://${ListenHost}:$Port/api/docs"
Write-Host "  Arret  : Ctrl+C"
Write-Host ""

& $venvPython @uvicornArgs
exit $LASTEXITCODE
