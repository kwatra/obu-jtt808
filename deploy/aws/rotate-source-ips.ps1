[CmdletBinding()]
param(
    [ValidateRange(1, 15)]
    [int]$WindowMinutes = 5,
    [ValidateRange(1, 3650)]
    [int]$StaleDays = 5,
    [string]$Settings = (Join-Path $PSScriptRoot '.state\source-rotation\settings.json'),
    [string[]]$TerminalId = @(),
    [switch]$AllowUnknownTerminals,
    [switch]$Execute,
    [switch]$Yes,
    [string]$Recover
)
$ErrorActionPreference = 'Stop'
$arguments = @(
    (Join-Path $PSScriptRoot 'source_rotation\controller.py'),
    '--settings', $Settings, '--window-minutes', "$WindowMinutes", '--stale-days', "$StaleDays"
)
foreach ($terminal in $TerminalId) { $arguments += @('--terminal-id', $terminal) }
if ($AllowUnknownTerminals) { $arguments += '--allow-unknown-terminals' }
if ($Execute) { $arguments += '--execute' }
if ($Yes) { $arguments += '--yes' }
if ($Recover) { $arguments += @('--recover', $Recover) }
& python @arguments
exit $LASTEXITCODE
