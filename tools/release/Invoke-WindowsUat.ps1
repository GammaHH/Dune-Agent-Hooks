# Installer acceptance as a new standard user. DISPOSABLE MACHINES ONLY: creates a local user and edits machine PATH.
# Refuses any machine that already has Dune state. Needs administrator rights, PowerShell 7 and the output of uat_prepare.py.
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
# Shared folders the new standard user can reach.
icacls $Site /grant '*S-1-5-32-545:(OI)(CI)M' /T /Q | Out-Null
icacls $Evidence /grant '*S-1-5-32-545:(OI)(CI)M' /T /Q | Out-Null
$Server = Start-Process $Python -ArgumentList '-X', 'utf8', "`"$Here\uat_site.py`"", "`"$Site`"", $Port -PassThru -NoNewWindow -RedirectStandardError "$Evidence\site.log"
$MachinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
try {
    $Reduced = ($MachinePath -split ';' | Where-Object { $_ -and -not (Test-Path (Join-Path $_ 'python.exe')) -and -not (Test-Path (Join-Path $_ 'pwsh.exe')) -and -not (Test-Path (Join-Path $_ 'py.exe')) }) -join ';'
    [Environment]::SetEnvironmentVariable('Path', $Reduced, 'Machine')
    $Name = "Dune $([char]0x6E2C)$([char]0x8A66)"
    $Secret = ConvertTo-SecureString ("Uat1!" + [guid]::NewGuid().ToString('N')) -AsPlainText -Force
    New-LocalUser -Name $Name -Password $Secret | Out-Null
    Add-LocalGroupMember -SID 'S-1-5-32-545' -Member $Name -ErrorAction SilentlyContinue
    Copy-Item "$Here\uat_user.ps1" "$Evidence\uat_user.ps1"
    $Shell = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    $User = Start-Process $Shell -Credential ([pscredential]::new($Name, $Secret)) -LoadUserProfile -WorkingDirectory $Evidence -PassThru -UseNewEnvironment -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$Evidence\uat_user.ps1`"", '-Site', "`"$Site`"", '-Evidence', "`"$Evidence`"")
    if (-not $User.WaitForExit(600000)) { $User.Kill($true); throw 'The standard-user session timed out' }
    $Report = Get-Content "$Evidence\user.json" -Raw | ConvertFrom-Json
    $Report.steps | ForEach-Object { Write-Host "$(if ($_.ok) {'ok  '} else {'FAIL'}) $($_.step)" }
    if ($Report.result -ne 'PASS') { throw $Report.result }

    Write-Host 'INSTALLER_UAT PASS'
} finally {
    [Environment]::SetEnvironmentVariable('Path', $MachinePath, 'Machine')
    Stop-Process $Server -ErrorAction SilentlyContinue
}
