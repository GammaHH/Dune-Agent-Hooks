# Foreground native processes; fresh logs and exit/completion records.
# May be agent-run within an explicitly authorized development/acceptance cycle.
# No agent runtimes or real settings are used by the suite.
# Requires PowerShell 7 and Python 3.11+ on PATH.
# Execute from repository root: & '.\tools\Invoke-Regression.ps1'
# The repository is derived from this script, never from an ambient working dir.
#Requires -Version 7.0
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$Python = Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1 -ExpandProperty Source
$Stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ')
$Evidence = Join-Path $Repo ".local/regression-$Stamp"
New-Item -ItemType Directory -Path $Evidence -ErrorAction Stop | Out-Null
# The analyzer integration tests need the pinned parser (tests/parsers/package-lock.json). BAT/CMD launchers such as
# npm.cmd run in an isolated cmd.exe child; a failed provision is preserved evidence, not a skipped test.
if ($IsWindows) {
    $Npm = @{ File = (Get-Command cmd.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1 -ExpandProperty Source)
              Arguments = @('/d', '/c', 'npm', 'ci', '--ignore-scripts', '--no-audit', '--no-fund', '--prefer-offline') }
} else {
    $Npm = @{ File = (Get-Command npm -CommandType Application -ErrorAction Stop | Select-Object -First 1 -ExpandProperty Source)
              Arguments = @('ci', '--ignore-scripts', '--no-audit', '--no-fund', '--prefer-offline') }
}
$Runs = @(
    @{ Name = 'parsers'; File = $Npm.File; Arguments = $Npm.Arguments; Directory = (Join-Path $Repo 'tests/parsers') },
    @{ Name = 'permanent'; Arguments = @('-X', 'utf8', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py', '-v') },
    @{ Name = 'negative-controls'; Arguments = @('-X', 'utf8', 'tests/negative_controls.py', '--evidence', '.local/negative-controls') }
)
foreach ($Run in $Runs) {
    $RunExitCode = $null
    $RunCompleted = $false
    $Stdout = Join-Path $Evidence ($Run.Name + '.stdout.log')
    $Stderr = Join-Path $Evidence ($Run.Name + '.stderr.log')
    if ((Test-Path -LiteralPath $Stdout) -or (Test-Path -LiteralPath $Stderr)) {
        throw 'Fresh output paths already exist; nothing was deleted.'
    }
    try {
        $Program = if ($Run.File) { $Run.File } else { $Python }
        $Directory = if ($Run.Directory) { $Run.Directory } else { $Repo }
        $Process = Start-Process -FilePath $Program -ArgumentList $Run.Arguments `
            -WorkingDirectory $Directory -Wait -PassThru -NoNewWindow `
            -RedirectStandardOutput $Stdout -RedirectStandardError $Stderr
        $RunCompleted = $Process.HasExited
        if ($RunCompleted) { $RunExitCode = $Process.ExitCode }
    }
    finally {
        [ordered]@{ name = $Run.Name; completed = $RunCompleted; exitCode = $RunExitCode;
            stdout = $Stdout; stderr = $Stderr } | ConvertTo-Json |
            Set-Content -LiteralPath (Join-Path $Evidence ($Run.Name + '.result.json')) -Encoding utf8
    }
    Write-Output "$($Run.Name): completed=$RunCompleted exit=$RunExitCode"
    Write-Output "stdout: $Stdout"
    Write-Output "stderr: $Stderr"
    if (-not $RunCompleted -or $RunExitCode -ne 0) { throw 'Inspect saved evidence before continuing.' }
}
Write-Output "Evidence: $Evidence"
