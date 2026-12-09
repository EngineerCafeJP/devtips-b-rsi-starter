# Pass each argument literally to the repository's runner.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
. (Join-Path $PSScriptRoot '_python-windows.ps1')

$python = Get-WorkshopPython
if (-not $python) {
    [Console]::Error.WriteLine('Python 3.9+ not found. Install Python from python.org, reopen PowerShell, and retry.')
    exit 2
}
$prefix = $python.Prefix
$runner = Join-Path $PSScriptRoot '_harness.py'
& $python.Path @prefix -I -B -X utf8 $runner @args
exit $LASTEXITCODE
