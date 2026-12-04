param(
    [string]$MapName = 'Weigongcun_ThreePhaseNoWalls',
    [int]$Port = 2010
)
# Start the CARLA server used by the clip recorder and keep it in the foreground.
# Rendering is required (-RenderOffScreen, not -nullrhi) because the recorder
# reads RGB camera images.  Ctrl+C or closing this window stops the server.
$ErrorActionPreference = 'Stop'
$project = 'E:\CarlaSource\carla-0.10.0\Unreal\CarlaUnreal\CarlaUnreal.uproject'
$editor = 'D:\UnrealEngine5_carla\Engine\Binaries\Win64\UnrealEditor.exe'

if (-not (Test-Path -LiteralPath $project)) { throw "CARLA project not found: $project" }
if (-not (Test-Path -LiteralPath $editor)) { throw "Unreal editor not found: $editor" }
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "port $Port already in use"
}
$active = @(Get-CimInstance Win32_Process | Where-Object {
    $_.Name -match '^UnrealEditor(?:-Cmd)?\.exe$' -and $_.CommandLine -like ('*' + $project + '*')
})
if ($active.Count -gt 0) { throw 'a CARLA editor for this project is already running' }

$log = Join-Path (Split-Path $project -Parent) "weigongcun_eval_$Port.log"
$args = @($project, "/Game/Weigongcun/Maps/$MapName", '-game', '-RenderOffScreen',
          '-nosound', '-unattended', '-nop4', "-carla-rpc-port=$Port", "-abslog=$log")
$server = Start-Process -FilePath $editor -WorkingDirectory (Split-Path $project -Parent) `
    -ArgumentList $args -WindowStyle Hidden -PassThru

$deadline = (Get-Date).AddMinutes(10)
do {
    if ($server.HasExited) { throw "server exited before opening port $Port; see $log" }
    $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $listener) { Start-Sleep -Seconds 2 }
} while (-not $listener -and (Get-Date) -lt $deadline)
if (-not $listener) { throw "server did not open port $Port within 10 minutes; see $log" }

Write-Host "CARLA ready on port $Port (map $MapName, log $log)"
Write-Host 'Keep this window open. Stop with Ctrl+C or by closing it.'
try {
    Wait-Process -Id $server.Id
} finally {
    if (-not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
}