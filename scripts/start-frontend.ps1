<#
.SYNOPSIS
    Démarre l'interface Next.js du « Traducteur Fidèle FR ».

.DESCRIPTION
    -Mode dev  : serveur de développement (rechargement à chaud).
    -Mode prod : build de production puis « next start ».
    Installe les dépendances si frontend\node_modules est absent (ou avec -Install).

.EXAMPLE
    .\scripts\start-frontend.ps1
    .\scripts\start-frontend.ps1 -Mode prod -Install
#>
param(
    [ValidateSet("dev", "prod")]
    [string]$Mode = "dev",
    [int]$Port = 3000,
    [switch]$Install
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$frontend = Join-Path $root "frontend"

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Host "npm est introuvable. Installez Node.js 20.9 ou plus récent : https://nodejs.org" -ForegroundColor Red
    exit 1
}

Set-Location $frontend

if ($Install -or -not (Test-Path (Join-Path $frontend "node_modules"))) {
    Write-Host "Installation des dépendances npm..." -ForegroundColor Cyan
    npm install --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host ""
Write-Host "  Traducteur Fidele FR - Interface ($Mode)" -ForegroundColor Cyan
Write-Host "  URL    : http://127.0.0.1:$Port"
Write-Host "  Arret  : Ctrl+C"
Write-Host ""

if ($Mode -eq "prod") {
    if ($Install -or -not (Test-Path (Join-Path $frontend ".next\BUILD_ID"))) {
        Write-Host "Construction de la version de production..." -ForegroundColor Cyan
        npm run build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    npm run start -- -H 127.0.0.1 -p $Port
} else {
    npm run dev -- -H 127.0.0.1 -p $Port
}
exit $LASTEXITCODE
