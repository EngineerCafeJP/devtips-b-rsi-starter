$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $root 'scripts/_python-windows.ps1')

$python = Get-WorkshopPython
if (-not $python) {
    [Console]::Error.WriteLine('Python 3.9+ not found. Install Python from python.org, reopen PowerShell, and retry.')
    exit 2
}
$prefix = $python.Prefix
$entry = Join-Path $root 'show-eval'
& $python.Path @prefix -I -B -X utf8 $entry
exit $LASTEXITCODE
