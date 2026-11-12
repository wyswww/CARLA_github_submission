# Plan A: record the five scenario demonstrations with one operator.
# Each scenario starts its own CARLA server, opens a first-person window, and
# saves outputs/demonstrations/<scenario>_<timestamp>/.
param(
    [string]$Operator = 'driver01',
    [string[]]$Scenarios = @(
        'ped_cutin',
        'lead_brake',
        'signals_off',
        'oncoming_intrusion',
        'multi_vehicle_interaction'
    ),
    [int]$Port = 2000
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$start = Join-Path $PSScriptRoot 'start_manual_scenario.ps1'

foreach ($scenario in $Scenarios) {
    $waited = 0
    while ((Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) -and $waited -lt 20) {
        Write-Host "Waiting for port $Port to be released..." -ForegroundColor Yellow
        Start-Sleep -Seconds 1
        $waited++
    }
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        throw "Port $Port is still in use; close the previous CARLA window first."
    }
    Write-Host ""
    Write-Host "=== Recording $scenario for $Operator ===" -ForegroundColor Cyan
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $start `
        -ScenarioId $scenario -Operator $Operator -Port $Port
    if ($LASTEXITCODE -ne 0) {
        throw "Scenario recording failed: $scenario"
    }
    Start-Sleep -Seconds 3
}

Write-Host ""
Write-Host "All requested scenarios recorded." -ForegroundColor Green
Write-Host "Check outputs/demonstrations/ for the newest folders."
& (Join-Path $root 'runtime\python\python.exe') (Join-Path $root 'scripts\check_manual_data.py')