param(
    [string]$MapName = 'Weigongcun_ThreePhaseNoWalls',
    [string]$Scenarios = 'all',
    [int]$Repeat = 1,
    [switch]$Randomize,
    [int]$Seed = 2026,
    [int]$Port = 2010,
    [string]$Tag = 'scenarios',
    [switch]$Extreme,
    [switch]$RequireExecution,
    [switch]$Watch,
    [string]$Out = '',
    [string]$SpecDir = ''
)
# Start a headless server and run the scenario library against it.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$project = 'E:\CarlaSource\carla-0.10.0\Unreal\CarlaUnreal\CarlaUnreal.uproject'
$editor = 'D:\UnrealEngine5_carla\Engine\Binaries\Win64\UnrealEditor.exe'
$server = $null
try {
    if ($Watch -and ($Extreme -or $Scenarios -eq 'all' -or $Scenarios.Contains(',') -or $Repeat -ne 1)) {
        throw 'Watch mode requires one -Scenarios ID and -Repeat 1'
    }
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        throw "CARLA port $Port in use"
    }
    if ($Port -eq 2010) {
        $active = @(Get-CimInstance Win32_Process | Where-Object {
            $_.Name -match '^UnrealEditor(?:-Cmd)?\.exe$' -and $_.CommandLine -like ('*' + $project + '*')
        })
        if ($active.Count -gt 0) { throw 'CARLA editor active; refusing to run' }
    }

    $renderMode = if ($Watch) { '-RenderOffScreen' } else { '-nullrhi' }
    $args = @($project, "/Game/Weigongcun/Maps/$MapName", '-game', $renderMode,
              '-nosound', '-unattended', '-nop4', "-carla-rpc-port=$Port",
              "-abslog=E:\CarlaSource\weigongcun_$Tag`_game.log")
    $server = Start-Process -FilePath $editor -WorkingDirectory (Split-Path $project -Parent) `
        -ArgumentList $args -WindowStyle Hidden -PassThru

    $deadline = (Get-Date).AddMinutes(10)
    do {
        if ($server.HasExited) { throw 'Scenario server exited before opening the port' }
        $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($listener -and $listener.OwningProcess -ne $server.Id) {
            throw 'Another process acquired the port; no scenario client started'
        }
        if (-not $listener) { Start-Sleep -Seconds 2 }
    } while (-not $listener -and (Get-Date) -lt $deadline)
    if (-not $listener) { throw 'Scenario server did not open its port' }

    $cliArgs = @((Join-Path $root 'scripts\run_scenarios.py'))
    if ($Extreme) { $cliArgs += '--extreme' }
    elseif ($Scenarios -eq 'all') { $cliArgs += '--all' } else { $cliArgs += @('--scenarios', $Scenarios) }
    if ($RequireExecution) { $cliArgs += '--require-execution' }
    if ($Watch) { $cliArgs += '--watch' }
    if ($SpecDir) { $cliArgs += @('--spec-dir', $SpecDir) }
    $cliArgs += @('--repeat', $Repeat)
    if ($Randomize) { $cliArgs += @('--randomize', '--seed', $Seed) }
    $cliArgs += @('--port', $Port)
    if (-not $Out) {
        $Out = if ($Watch) { Join-Path $root 'outputs\scenarios\watch_latest.json' }
               else { Join-Path $root 'outputs\scenarios\latest.json' }
    }
    $cliArgs += @('--out', $Out)

    $ErrorActionPreference = 'Continue'
    & (Join-Path $root 'runtime\python\python.exe') @cliArgs *> (Join-Path $root ("outputs\{0}_run.log" -f $Tag))
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    Get-Content (Join-Path $root ("outputs\{0}_run.log" -f $Tag)) -Tail 25
    if ($code -ne 0) { throw "Scenario run reported failures (exit $code)" }
}
catch {
    $_ | Out-String | Set-Content -LiteralPath (Join-Path $root ("outputs\{0}_error.txt" -f $Tag)) -Encoding UTF8
    throw
}
finally {
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force }
}
