# Pass each argument literally to the repository's runner.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$runner = Join-Path $PSScriptRoot '_harness.py'
$launcher = Get-Command py -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($env:OS -eq 'Windows_NT' -and $launcher) {
    & $launcher.Source -3 -X utf8 -I -B $runner @args
    exit $LASTEXITCODE
}
$names = if ($env:OS -eq 'Windows_NT') { @('python', 'python3') } else { @('python3', 'python') }
$python = Get-Command $names -CommandType Application -ErrorAction SilentlyContinue |
    Where-Object { $_.Source -notlike '*\Microsoft\WindowsApps\*' } |
    Select-Object -First 1
if (-not $python) {
    if ($launcher) {
        & $launcher.Source -3 -X utf8 -I -B $runner @args
        exit $LASTEXITCODE
    }
    [Console]::Error.WriteLine('Python 3.9 or newer is required.')
    exit 1
}
& $python.Source -X utf8 -I -B $runner @args
exit $LASTEXITCODE
