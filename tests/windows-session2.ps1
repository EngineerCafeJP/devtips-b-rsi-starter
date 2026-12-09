param([Parameter(Mandatory = $true)][string]$ExpectedPlatform)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$root = Split-Path -Parent $PSScriptRoot
$hostExe = (Get-Process -Id $PID).Path
$unicodeName = ([string][char]0x8B1B) + ([string][char]0x5EA7) + ' path with spaces'
$fixture = Join-Path ([System.IO.Path]::GetTempPath()) ($unicodeName + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
$oldPath = $env:Path
$oldProfile = $env:USERPROFILE
$oldHome = $env:HOME
$oldKey = $env:DEVTIPS_OPENROUTER_API_KEY
$oldConsoleEncoding = [Console]::OutputEncoding
$policyBefore = (Get-ExecutionPolicy -List | ConvertTo-Json -Compress)

function Invoke-Workshop([int]$Expected, [string]$Script, [string[]]$Arguments = @(), [string]$Evidence = '') {
    $oldPreference = $ErrorActionPreference
    try {
        # PS 5.1 converts native stderr to ErrorRecord. Expected nonzero cases
        # must be evaluated by exit code instead of terminating this test mid-read.
        $ErrorActionPreference = 'Continue'
        $output = @(& $hostExe -NoLogo -NoProfile -ExecutionPolicy RemoteSigned -File $Script @Arguments 2>&1)
        $actual = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $oldPreference
    }
    if ($actual -ne $Expected -or ($Evidence -and (($output -join "`n") -notmatch $Evidence))) {
        $output | ForEach-Object { Write-Host $_ }
        throw "Expected exit $Expected and /$Evidence/; got exit $actual for $Script $Arguments"
    }
    Write-Host "PASS exit=$actual $Script $Arguments"
}

try {
    $env:DEVTIPS_OPENROUTER_API_KEY = $null
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $env:USERPROFILE = Join-Path $fixture 'profile'
    $env:HOME = $env:USERPROFILE
    $sessionOne = Join-Path $env:USERPROFILE 'opencode-workshop'
    $checkout = Join-Path $sessionOne 'session two'
    New-Item -ItemType Directory -Path $sessionOne -Force | Out-Null
    # This models participants who work inside the previous class folder.
    $meeting = Join-Path $sessionOne 'meeting.txt'
    Set-Content -LiteralPath $meeting -Value 'session one, do not move'
    $meetingHash = (Get-FileHash -LiteralPath $meeting).Hash
    $globalConfig = Join-Path $env:USERPROFILE '.config/opencode'
    New-Item -ItemType Directory -Path $globalConfig -Force | Out-Null
    $marker = Join-Path $globalConfig 'preserve.txt'
    Set-Content -LiteralPath $marker -Value 'independent global configuration'
    $markerHash = (Get-FileHash -LiteralPath $marker).Hash
    & git clone --quiet --no-hardlinks $root $checkout
    if ($LASTEXITCODE -ne 0) { throw 'Disposable checkout could not be cloned.' }
    Push-Location -LiteralPath $checkout
    try {
        # Simulate the update command on a disposable, one-commit-behind checkout.
        $current = (& git rev-parse HEAD).Trim()
        & git switch --quiet --detach 'HEAD^'
        if ($LASTEXITCODE -ne 0) { throw 'Historical checkout fixture could not be prepared.' }
        & git pull --quiet --ff-only $root HEAD
        if ($LASTEXITCODE -ne 0 -or ((& git rev-parse HEAD).Trim() -ne $current)) {
            throw 'An unchanged old clone could not update by fast-forward.'
        }
        Write-Host 'PASS old clone updated by fast-forward with no reset'
        $fakeOne = Join-Path $fixture 'first launcher'
        $fakeTwo = Join-Path $fixture 'second launcher'
        foreach ($dir in @($fakeOne, $fakeTwo)) {
            New-Item -ItemType Directory -Path $dir | Out-Null
            Copy-Item -LiteralPath (Join-Path $env:SystemRoot 'System32/where.exe') -Destination (Join-Path $dir 'py.exe')
        }
        $env:Path = "$fakeOne;$fakeTwo;$oldPath"
        if (@(Get-Command py -CommandType Application -All).Count -lt 2) {
            throw 'Duplicate py.exe fixture is not on PATH.'
        }
        # Restricted is exercised only in one disposable process. Never touch GPO.
        $savedPreference = $ErrorActionPreference
        try {
            $ErrorActionPreference = 'Continue'
            $blocked = @(& $hostExe -NoLogo -NoProfile -ExecutionPolicy Restricted -File '.\scripts\setup.ps1' --skip-workshop 2>&1)
            $blockedCode = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $savedPreference
        }
        if ($blockedCode -eq 0 -or (Test-Path -LiteralPath '.local-env')) {
            throw 'Restricted unexpectedly ran the unsigned setup script.'
        }
        Write-Host 'PASS Process Restricted blocked the unsigned script before setup'
        # The next fresh process uses RemoteSigned on these local Git files.
        # Keep the previous workshop intact through initial and repeated setup.
        Invoke-Workshop 0 '.\scripts\setup.ps1'
        $receipt = Get-Content '.local-env/bin/opencode.json' -Raw | ConvertFrom-Json
        if ($receipt.platform -ne $ExpectedPlatform -or $receipt.version -ne '2.4.5') {
            throw "Unexpected OpenCode receipt: $($receipt.platform), $($receipt.version)"
        }
        $receiptHash = (Get-FileHash '.local-env/bin/opencode.json').Hash
        Invoke-Workshop 0 '.\scripts\setup.ps1' @('--skip-workshop')
        $held = [System.IO.File]::Open((Join-Path $checkout '.local-env/setup.lock'), 'Open', 'ReadWrite', 'None')
        try {
            Invoke-Workshop 1 '.\scripts\setup.ps1' @('--skip-workshop')
        } finally {
            $held.Dispose()
        }
        if ((Get-FileHash '.local-env/bin/opencode.json').Hash -ne $receiptHash) {
            throw 'Repeated setup changed the version receipt.'
        }
        if ((Get-FileHash -LiteralPath $meeting).Hash -ne $meetingHash -or
            (Get-FileHash -LiteralPath $marker).Hash -ne $markerHash) {
            throw 'Session 1 content or unrelated global configuration changed.'
        }
        Invoke-Workshop 0 '.\scripts\run-harness.ps1' @('opencode', '--version') '2\.4\.5'
        Invoke-Workshop 1 '.\eval\run_eval.ps1' @('--replay') 'Mode: replay'
        $hintJa = (-join (0x6539, 0x5584, 0x30D2, 0x30F3, 0x30C8 | ForEach-Object { [char]$_ }))
        Invoke-Workshop 0 '.\eval\show_eval.ps1' @() $hintJa
        Invoke-Workshop 0 '.\eval\run_eval.ps1' @('--demo', '--replay') 'Mode: replay'
        Copy-Item -LiteralPath 'demo/sample_logs/improved_AGENTS.md' -Destination 'workspace/AGENTS.md'
        Invoke-Workshop 0 '.\eval\run_eval.ps1' @('--replay') 'Mode: replay'
        # Runner setup issues must never be confused with rubric FAIL.
        Invoke-Workshop 2 '.\eval\run_eval.ps1' @('--invalid-option')
        Invoke-Workshop 2 '.\eval\run_openrouter.ps1' @('--replay')
        if (Get-ChildItem 'logs' -Filter 'summary.json' -Recurse | Where-Object {
            (Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json).mode -ne 'replay'
        }) { throw 'Offline preflight accidentally attempted real inference.' }
        $tracked = @(& git status --porcelain --untracked-files=all)
        if ($tracked.Count -ne 1 -or $tracked[0] -ne ' M workspace/AGENTS.md') {
            throw "Unintended tracked changes: $tracked"
        }
        if ($env:DEVTIPS_CI_WINDOWS_CONSOLE -eq '1') {
            & python -X utf8 (Join-Path $PSScriptRoot 'windows_tui_probe.py') $hostExe
            if ($LASTEXITCODE -ne 0) { throw 'Windows ConPTY probe failed.' }
        }
        Write-Host "PASS Windows PowerShell $($PSVersionTable.PSVersion) $ExpectedPlatform fixture"
    } finally {
        Pop-Location
    }
} finally {
    $env:Path = $oldPath
    $env:USERPROFILE = $oldProfile
    $env:HOME = $oldHome
    $env:DEVTIPS_OPENROUTER_API_KEY = $oldKey
    [Console]::OutputEncoding = $oldConsoleEncoding
    Remove-Item -LiteralPath $fixture -Recurse -Force -ErrorAction SilentlyContinue
}
if ((Get-ExecutionPolicy -List | ConvertTo-Json -Compress) -ne $policyBefore) {
    throw 'An execution policy changed outside the disposable process.'
}
Write-Host 'PASS execution policy scopes unchanged'
