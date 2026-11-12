# Start the scenario executor and drive one scenario manually from first person.
# Plan A data collection: human keyboard driving, no VR hardware.
param(
    [string]$ScenarioId = 'ped_cutin',
    [string]$Operator = 'unknown',
    [int]$Port = 2000
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$project = 'E:\CarlaSource\carla-0.10.0\Unreal\CarlaUnreal\CarlaUnreal.uproject'
$editor = 'D:\UnrealEngine5_carla\Engine\Binaries\Win64\UnrealEditor.exe'
$waited = 0
while ((Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) -and $waited -lt 20) {
    Write-Host "Waiting for port $Port to be released..." -ForegroundColor Yellow
    Start-Sleep -Seconds 1
    $waited++
}
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "CARLA port $Port is already in use; close the other session first."
}
$server = $null
try {
    $args = @($project, '/Game/Weigongcun/Maps/Weigongcun_ThreePhaseNoWalls',
              '-game', '-windowed', '-ResX=960', '-ResY=540', '-nosound',
              '-unattended', '-nop4', "-carla-rpc-port=$Port",
              "-abslog=E:\CarlaSource\weigongcun_manual_game.log")
    $server = Start-Process -FilePath $editor `
        -WorkingDirectory (Split-Path $project -Parent) `
        -ArgumentList $args -WindowStyle Normal -PassThru
    $deadline = (Get-Date).AddMinutes(10)
    do {
        if ($server.HasExited) { throw 'CARLA server exited before opening the port' }
        $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if (-not $listener) { Start-Sleep -Seconds 2 }
    } while (-not $listener -and (Get-Date) -lt $deadline)
    if (-not $listener) { throw 'CARLA did not open its RPC port' }
    Start-Sleep -Seconds 20

    & (Join-Path $root 'runtime\python\python.exe') `
        (Join-Path $root 'scripts\manual_scenario_drive.py') `
        --scenario-id $ScenarioId --operator $Operator --port $Port
    if ($LASTEXITCODE -ne 0) { throw 'Manual scenario session failed' }
}
finally {
    if ($server -and -not $server.HasExited) {
        Stop-Process -Id $server.Id -Force
    }
}