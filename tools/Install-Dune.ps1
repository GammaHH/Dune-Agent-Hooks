# Installs the `dune` command for the current user from this checkout and diagnoses PATH.
# The checkout is only a pip source: hooks run from an immutable copy under ~/.dune-hooks.
# Nothing is registered, approved or trusted here. PATH is changed only with -AddToPath.
# -CheckOnly reports without installing. Requires PowerShell 7 and Python 3.11+.
#Requires -Version 7.0
[CmdletBinding()]
param([switch]$CheckOnly, [switch]$AddToPath, [string]$Source)
$ErrorActionPreference = 'Stop'
$Python = Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1 -ExpandProperty Source
$Version = (& $Python -c "import sys; print('%d.%d' % sys.version_info[:2])").Trim()
if ([version]$Version -lt [version]'3.11') { throw "Python 3.11+ is required; found $Version" }
$Scripts = (& $Python -c "import os, sysconfig; print(sysconfig.get_path('scripts', os.name + '_user'))").Trim()
if (-not $CheckOnly) {
    if (-not $Source) { $Source = Split-Path -Parent $PSScriptRoot }
    & $Python -m pip install --user --upgrade $Source
    if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
}
$Separator = [IO.Path]::PathSeparator
$InPath = @($env:PATH -split $Separator | Where-Object { $_ }) -contains $Scripts
$Command = Get-Command dune -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
$Fix = $null
if (-not $Command) {
    $Fix = if ($IsWindows) {
        "[Environment]::SetEnvironmentVariable('Path', [Environment]::GetEnvironmentVariable('Path','User') + ';$Scripts', 'User')"
    } else { "export PATH=`"$Scripts`:`$PATH`"" }
    if ($AddToPath -and $IsWindows -and -not $CheckOnly) {
        Invoke-Expression $Fix
        $Fix = 'PATH updated for new shells; open a new terminal'
    }
}
[ordered]@{
    python = $Python; pythonVersion = $Version; scriptsDirectory = $Scripts
    scriptsDirectoryOnPath = $InPath; dune = $Command.Source; fix = $Fix
} | ConvertTo-Json
