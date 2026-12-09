$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
. (Join-Path (Split-Path -Parent $PSScriptRoot) 'scripts/_python-windows.ps1')

$python = Get-WorkshopPython
if (-not $python) {
    [Console]::Error.WriteLine('Python 3.9+ not found. Install Python from python.org, reopen PowerShell, and retry.')
    exit 2
}
$prefix = $python.Prefix
$entry = Join-Path $PSScriptRoot 'evaluate.py'
$powershell = (Get-Process -Id $PID).Path
& $python.Path @prefix -I -B -X utf8 $entry --powershell-path $powershell @args
exit $LASTEXITCODE
