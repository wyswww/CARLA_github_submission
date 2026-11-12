$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$examples = @(Get-ChildItem -LiteralPath (Join-Path $root 'runtime\carla') -Filter 'manual_control.py' -Recurse)
if ($examples.Count -eq 0) { throw 'manual_control.py is missing from the CARLA package.' }
& (Join-Path $root 'runtime\python\python.exe') $examples[0].FullName --res 960x540
if ($LASTEXITCODE -ne 0) { throw 'Manual driving client exited with an error.' }
