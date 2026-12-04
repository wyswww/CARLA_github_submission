param(
    [string]$Scenarios = 'multi_vehicle_interaction,signals_off,lead_brake,oncoming_intrusion',
    [string]$Seeds = '11,12,13,14,15,16',
    [int]$Port = 2010,
    [string]$MapName = 'Weigongcun_ThreePhaseNoWalls',
    [string]$Out = ''
)
# One-shot recorder for the view-comparison pilot study.
#
# Starts the CARLA server, waits for it, records every scenario x seed in both
# views, stops the server, then prints how many defective and clean clips were
# captured.  Run it from your own desktop terminal: the editor needs a real
# rendering device, which a non-interactive session does not provide.
#
#   powershell -ExecutionPolicy Bypass -File .\scripts\efficiency\run_recording.ps1
#
# Add -Seeds 11,12,13,14,15,16,17,18 if a scenario did not produce both a
# defective and a clean clip.
$ErrorActionPreference = 'Stop'

$scriptsDir = $PSScriptRoot                                  # ...\CARLA_github_submission\scripts\efficiency
$submissionRoot = Split-Path (Split-Path $scriptsDir -Parent) -Parent   # ...\CARLA_github_submission
$repo = Split-Path $submissionRoot -Parent                   # workspace root, holds runtime\ and outputs\
$project = 'E:\CarlaSource\carla-0.10.0\Unreal\CarlaUnreal\CarlaUnreal.uproject'
$editor = 'D:\UnrealEngine5_carla\Engine\Binaries\Win64\UnrealEditor.exe'
$python = Join-Path $repo 'runtime\python\python.exe'
$record = Join-Path $scriptsDir 'record_clips.py'
if (-not $Out) { $Out = Join-Path $repo 'outputs\efficiency\clips_raw' }

foreach ($p in @($project, $editor, $python, $record)) {
    if (-not (Test-Path -LiteralPath $p)) { throw "missing: $p" }
}
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "port $Port already in use; close the running CARLA first"
}
$active = @(Get-CimInstance Win32_Process | Where-Object {
    $_.Name -match '^UnrealEditor(?:-Cmd)?\.exe$' -and $_.CommandLine -like ('*' + $project + '*')
})
if ($active.Count -gt 0) { throw 'a CARLA editor for this project is already running; close it first' }

$logDir = Join-Path $repo 'outputs\efficiency'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$ueLog = Join-Path $logDir 'server_eval.log'

Write-Host "starting CARLA (port $Port, map $MapName) ..."
$args = @($project, "/Game/Weigongcun/Maps/$MapName", '-game', '-RenderOffScreen',
          '-nosound', '-unattended', '-nop4', "-carla-rpc-port=$Port", "-abslog=$ueLog")
$server = Start-Process -FilePath $editor -WorkingDirectory (Split-Path $project -Parent) `
    -ArgumentList $args -WindowStyle Hidden -PassThru
$serverStartedAt = $server.StartTime

try {
    $deadline = (Get-Date).AddMinutes(10)
    do {
        if ($server.HasExited) { throw "server exited before opening port $Port; see $ueLog" }
        $listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
        if (-not $listening) { Start-Sleep -Seconds 3 }
    } while (-not $listening -and (Get-Date) -lt $deadline)
    if (-not $listening) { throw "server did not open port $Port within 10 minutes; see $ueLog" }

    Write-Host 'server ready, recording ...'
    $env:PYTHONIOENCODING = 'utf-8'
    & $python $record --scenario $Scenarios --seeds $Seeds --out $Out
    if ($LASTEXITCODE -ne 0) { throw "record_clips.py exited with $LASTEXITCODE" }
}
finally {
    if ($server -and -not $server.HasExited) {
        Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
        Write-Host 'server stopped'
    }
    Get-Process UnrealEditor -ErrorAction SilentlyContinue |
        Where-Object { $_.StartTime -ge $serverStartedAt } |
        Stop-Process -Force -ErrorAction SilentlyContinue
}

$index = Join-Path $Out 'index.json'
if (Test-Path $index) {
    $clips = Get-Content $index -Raw | ConvertFrom-Json
    Write-Host ''
    Write-Host ('recorded {0} clips -> {1}' -f $clips.Count, $Out)
    $clips | Group-Object scenario | ForEach-Object {
        $def = @($_.Group | Where-Object { $_.defective }).Count
        $clean = $_.Count - $def
        Write-Host ('  {0,-30} defective={1}  clean={2}' -f $_.Name, $def, $clean)
    }
    Write-Host ''
    Write-Host 'next: python .\scripts\efficiency\build_trials.py --participants 5'
    Write-Host 'a scenario needs at least one defective and one clean clip to form a pair.'
}