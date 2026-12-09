$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
. (Join-Path $PSScriptRoot '_python-windows.ps1')

$python = Get-WorkshopPython
if (-not $python) {
    [Console]::Error.WriteLine('Python 3.9+ not found. Install Python from python.org, reopen PowerShell, and retry.')
    exit 2
}
$prefix = $python.Prefix
$helper = Join-Path $PSScriptRoot '_setup.py'
$setupArgs = @(
    foreach ($argument in $args) {
        if ($argument -is [array]) { $argument -join ',' } else { [string]$argument }
    }
)
& $python.Path @prefix -E -S -B -X utf8 $helper @setupArgs
exit $LASTEXITCODE
