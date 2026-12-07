$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$python = Get-Command py, python3, python -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
if (-not $python) {
    [Console]::Error.WriteLine('Evaluation requires Python 3.9 or later.')
    exit 2
}

$entry = Join-Path $PSScriptRoot 'evaluate.py'
$powershell = (Get-Process -Id $PID).Path
if ($python.Name -in @('py.exe', 'py')) {
    & $python.Source -3 -I -B -X utf8 $entry --powershell-path $powershell @args
} else {
    & $python.Source -I -B -X utf8 $entry --powershell-path $powershell @args
}
exit $LASTEXITCODE
