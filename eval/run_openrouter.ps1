$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'run_eval.ps1') --openrouter @args
exit $LASTEXITCODE
