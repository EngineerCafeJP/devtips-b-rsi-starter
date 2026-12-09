# Keep setup, the interactive UI, and evaluation on the same interpreter.
# Use only applications, not PowerShell aliases/functions or Store stubs.
function Get-WorkshopPython {
    $names = @('py', 'python.exe', 'python3.exe')
    if ($env:OS -ne 'Windows_NT') { $names = @('python3', 'python', 'py') }
    $seen = @{}
    # The Microsoft Python install manager can install a runtime on first use.
    # Discovery must not install software; restore the caller's setting.
    $automaticInstall = $env:PYTHON_MANAGER_AUTOMATIC_INSTALL
    $env:PYTHON_MANAGER_AUTOMATIC_INSTALL = 'false'
    try {
        foreach ($name in $names) {
            $commands = @(Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue)
            foreach ($command in $commands) {
                $application = $command.Source
                if (-not $application -or $seen.ContainsKey($application)) { continue }
                $seen[$application] = $true
                $launcher = $command.Name -in @('py.exe', 'py')
                if (-not $launcher -and $application -like '*\Microsoft\WindowsApps\*') { continue }
                $prefix = @()
                if ($launcher) { $prefix += '-3' }
                # An incomplete py install or Python 2/old Python must not block another candidate.
                $savedPreference = $ErrorActionPreference
                try {
                    $ErrorActionPreference = 'Continue'
                    $probe = @(& $application @prefix -I -B -X utf8 -c "import sys; print('DEVTIPS_PYTHON_OK') if sys.version_info >= (3, 9) else sys.exit(2)" 2>$null)
                    if ($LASTEXITCODE -eq 0 -and $probe -contains 'DEVTIPS_PYTHON_OK') {
                        return @{ Path = $application; Prefix = $prefix }
                    }
                } catch {
                    # The application can vanish or be unusable (e.g. old launcher).
                } finally {
                    $ErrorActionPreference = $savedPreference
                }
            }
        }
        return $null
    } finally {
        $env:PYTHON_MANAGER_AUTOMATIC_INSTALL = $automaticInstall
    }
}
