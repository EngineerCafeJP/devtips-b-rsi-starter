$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$helper = Join-Path $PSScriptRoot '_setup.py'
$setupArgs = @(
    foreach ($argument in $args) {
        if ($argument -is [array]) { $argument -join ',' } else { [string]$argument }
    }
)
$launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($launcher) {
    & $launcher.Source -3 -E -S -B -X utf8 $helper @setupArgs
} else {
    $python = Get-Command python3, python.exe -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $python) { throw 'Python 3.9 or later is required for setup.' }
    & $python.Source -E -S -B -X utf8 $helper @setupArgs
}
exit $LASTEXITCODE
