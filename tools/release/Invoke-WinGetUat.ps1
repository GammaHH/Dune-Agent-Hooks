# WinGet acceptance with local candidate manifests. DISPOSABLE MACHINES ONLY: enables LocalManifestFiles machine-wide.
# Runs in the current session because App Installer is registered per user. Needs administrator rights for that setting.
#Requires -Version 7.0
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Site, [Parameter(Mandatory)][int]$Port, [Parameter(Mandatory)][string]$Evidence,
      [switch]$DisposableMachine)
$ErrorActionPreference = 'Stop'
if (-not $DisposableMachine) { throw 'Pass -DisposableMachine only inside a VM or runner that will be discarded.' }
foreach ($Path in "$HOME\.dune-hooks", "$env:LOCALAPPDATA\Dune", "$env:LOCALAPPDATA\Programs\Dune") {
    if (Test-Path $Path) { throw "Existing Dune state at $Path. This is not a disposable machine." }
}
$Here = $PSScriptRoot
$Python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
New-Item -ItemType Directory $Evidence -Force | Out-Null
$Evidence = (Resolve-Path $Evidence).Path
$Site = (Resolve-Path $Site).Path
$Server = Start-Process $Python -ArgumentList '-X', 'utf8', "`"$Here\uat_site.py`"", "`"$Site`"", $Port -PassThru -NoNewWindow -RedirectStandardError "$Evidence\site-winget.log"
try {
    $Log = "$Evidence\winget.log"
    function Invoke-WinGet([string[]]$Arguments, [int[]]$Expected = 0) {
        "> winget $Arguments" | Tee-Object $Log -Append
        & winget @Arguments 2>&1 | Tee-Object $Log -Append
        if ($LASTEXITCODE -notin $Expected) { throw "winget $($Arguments[0]) exited $LASTEXITCODE" }
    }
    function Assert-Dune([string]$Version) {
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
        $Actual = (& dune --version)
        if ($Actual -ne $Version) { throw "Expected dune $Version, found $Actual" }
        Write-Host "ok   winget dune $Version"
    }
    winget --version | Tee-Object $Log -Append
    Invoke-WinGet 'settings', '--enable', 'LocalManifestFiles'
    foreach ($Version in '0.90.0', '0.91.0') {
        $File = Get-ChildItem "$Site\v$Version\*-setup.exe" | Select-Object -First 1
        & $Python -X utf8 "$Here\winget_manifest.py" "$Site\v$Version" --out "$Evidence\manifest-$Version" --candidate-url "http://127.0.0.1:$Port/v$Version/$($File.Name)"
        if ($LASTEXITCODE) { throw 'Manifest generation failed' }
        Invoke-WinGet 'validate', '--manifest', "$Evidence\manifest-$Version"
    }
    $Quiet = '--silent', '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity'
    Invoke-WinGet (@('install', '--manifest', "$Evidence\manifest-0.90.0") + $Quiet)
    Assert-Dune '0.90.0'
    Invoke-WinGet (@('install', '--manifest', "$Evidence\manifest-0.90.0", '--force') + $Quiet)
    Assert-Dune '0.90.0'
    Invoke-WinGet (@('upgrade', '--manifest', "$Evidence\manifest-0.91.0") + $Quiet)
    Assert-Dune '0.91.0'
    Invoke-WinGet 'list', '--name', 'Dune', '--disable-interactivity', '--accept-source-agreements'
    Invoke-WinGet 'uninstall', '--manifest', "$Evidence\manifest-0.91.0", '--silent', '--disable-interactivity', '--accept-source-agreements'
    foreach ($Attempt in 1..30) { if (-not (Test-Path "$env:LOCALAPPDATA\Programs\Dune")) { break }; Start-Sleep 1 }
    if (Test-Path "$env:LOCALAPPDATA\Programs\Dune") { throw 'Files remain after winget uninstall' }
    if ([Environment]::GetEnvironmentVariable('Path', 'User') -like '*Programs\Dune*') { throw 'PATH remains after winget uninstall' }
    Invoke-WinGet (@('install', '--manifest', "$Evidence\manifest-0.91.0") + $Quiet)
    Assert-Dune '0.91.0'
    Invoke-WinGet 'uninstall', '--manifest', "$Evidence\manifest-0.91.0", '--silent', '--disable-interactivity', '--accept-source-agreements'
    Write-Host 'WINGET_UAT PASS'
} finally {
    Stop-Process $Server -ErrorAction SilentlyContinue
}
