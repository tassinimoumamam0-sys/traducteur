<#
.SYNOPSIS
    Lance l'API et l'interface du « Traducteur Fidèle FR » dans deux fenêtres,
    puis ouvre le navigateur quand l'interface répond.

.EXAMPLE
    .\scripts\dev.ps1
    .\scripts\dev.ps1 -Prod          # build + serveur de production
    .\scripts\dev.ps1 -NoBrowser
#>
param(
    [switch]$Prod,
    [switch]$NoBrowser,
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 3000
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$backendScript = Join-Path $PSScriptRoot "start-backend.ps1"
$frontendScript = Join-Path $PSScriptRoot "start-frontend.ps1"
$mode = if ($Prod) { "prod" } else { "dev" }

# Le shell courant (Windows PowerShell 5.1 ou PowerShell 7).
$shell = (Get-Process -Id $PID).Path

Write-Host "Lancement de l'API dans une nouvelle fenetre..." -ForegroundColor Cyan
Start-Process -FilePath $shell `
    -ArgumentList @("-NoExit", "-ExecutionPolicy", "Bypass", "-File", "`"$backendScript`"", "-Port", "$BackendPort") `
    -WorkingDirectory $root

Write-Host "Lancement de l'interface ($mode) dans une nouvelle fenetre..." -ForegroundColor Cyan
Start-Process -FilePath $shell `
    -ArgumentList @("-NoExit", "-ExecutionPolicy", "Bypass", "-File", "`"$frontendScript`"", "-Mode", $mode, "-Port", "$FrontendPort") `
    -WorkingDirectory $root

$url = "http://127.0.0.1:$FrontendPort"
if (-not $NoBrowser) {
    Write-Host "Attente du serveur d'interface (jusqu'a 2 minutes)..."
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 2
        try {
            $response = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
            if ($response.StatusCode -eq 200) { $ready = $true; break }
        } catch {
            # le serveur n'écoute pas encore
        }
    }
    if ($ready) {
        Write-Host "Interface prete : $url" -ForegroundColor Green
        Start-Process $url
    } else {
        Write-Host "L'interface n'a pas repondu a temps. Consultez la fenetre ouverte pour les journaux." -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "  Interface : $url"
Write-Host "  API       : http://127.0.0.1:$BackendPort/api/docs"
Write-Host "  Pour tout arreter : fermez les deux fenetres ouvertes (ou Ctrl+C dans chacune)."
