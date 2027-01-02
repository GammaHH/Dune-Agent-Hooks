# Runs inside a new standard user's first session on a disposable machine. Windows PowerShell 5.1 compatible.
# Installs, updates, rolls back and removes Dune through the real installer, registry and command line.
param([Parameter(Mandatory)][string]$Site, [Parameter(Mandatory)][string]$Evidence)
$ErrorActionPreference = 'Stop'
$Uninstalls = 0
$Steps = New-Object System.Collections.ArrayList
$App = Join-Path $env:LOCALAPPDATA 'Programs\Dune'
$Arp = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{7B0E3C55-6E0D-4C3B-9B0A-D15713A2C0DE}_is1'

function Confirm-Step([string]$Name, [bool]$Ok, [string]$Detail = '') {
    [void]$Steps.Add([pscustomobject]@{ step = $Name; ok = $Ok; detail = $Detail })
    if (-not $Ok) { throw "$Name failed. $Detail" }
}
function Update-SessionPath {
    # What a newly opened terminal would receive.
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}
function Invoke-Dune([string[]]$Arguments, [int]$Expected = 0, [string]$Command = 'dune') {
    $ErrorActionPreference = 'Continue'
    $Text = & $Command @Arguments 2>"$Evidence\stderr.txt" | Out-String
    $Code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($Code -ne $Expected) { throw "dune $Arguments exited $Code. $Text $(Get-Content "$Evidence\stderr.txt" -Raw)" }
    $Text.Trim()
}
function Invoke-Setup([string]$Version) {
    $File = Get-ChildItem "$Site\v$Version\*-setup.exe" | Select-Object -First 1 -ExpandProperty FullName
    $Process = Start-Process $File -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$Evidence\setup-$Version.log`"" -Wait -PassThru
    Update-SessionPath
    $Process.ExitCode
}
function Get-Leftover { (Get-ChildItem $App -Recurse -File -ErrorAction SilentlyContinue | Group-Object { $_.FullName.Substring($App.Length).Split('\')[2] } |
    ForEach-Object { "$($_.Name): $($_.Count) files, first $($_.Group[0].FullName)" }) -join '; ' }
function Invoke-Uninstall {
    $script:Uninstalls++
    $Command = (Get-ItemProperty $Arp).UninstallString.Trim('"')
    $Process = Start-Process $Command -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$Evidence\uninstall-$Uninstalls.log`"" -Wait -PassThru
    foreach ($Attempt in 1..30) { if (-not (Test-Path $Arp)) { break }; Start-Sleep -Milliseconds 500 }
    Update-SessionPath
    $Process.ExitCode
}
function Set-Published([int]$Count) { Copy-Item "$Site\releases-$Count.json" "$Site\releases.json" -Force }
function Get-PathCount { @([Environment]::GetEnvironmentVariable('Path', 'User') -split ';' | Where-Object { $_ -eq "$App\bin" }).Count }

try {
    Update-SessionPath
    $Admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
    Confirm-Step 'standard user' (-not $Admin) $env:USERPROFILE
    foreach ($Name in 'python', 'py', 'pwsh', 'dune') {
        $Found = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike '*\WindowsApps\*' }
        Confirm-Step "no $Name beforehand" (-not $Found) "$($Found.Source)"
    }

    Confirm-Step 'first install' ((Invoke-Setup '0.90.0') -eq 0) (Get-Content "$App\install-report.json" -Raw -ErrorAction SilentlyContinue)
    Confirm-Step 'new terminal' ((Invoke-Dune '--version') -eq '0.90.0') (Get-Command dune).Source
    Confirm-Step 'installed record' ((Get-ItemProperty $Arp).DisplayVersion -eq '0.90.0')
    Confirm-Step 'bundled interpreter only' ((Invoke-Dune 'inventory' | ConvertFrom-Json).cli.running.interpreter -like "$App\versions\*")

    [void](Invoke-Dune 'install', '--agent', 'codex', '--global')
    $Hooks = "$env:USERPROFILE\.codex\hooks.json", "$env:USERPROFILE\.dune-hooks\installation.json"
    $Before = ($Hooks | ForEach-Object { (Get-FileHash $_).Hash }) -join ' '
    $Same = { (($Hooks | ForEach-Object { (Get-FileHash $_).Hash }) -join ' ') -eq $Before }

    Confirm-Step 'no release' ((Invoke-Dune 'upgrade', '--check' | ConvertFrom-Json).decision -eq 'NO_RELEASE')
    Set-Published 2
    $Plan = Invoke-Dune 'upgrade', '--check' | ConvertFrom-Json
    Confirm-Step 'preview' ($Plan.target -eq '0.90.1' -and (Invoke-Dune '--version') -eq '0.90.0') $Plan.planId
    [void](Invoke-Dune @('upgrade') 1)
    Confirm-Step 'consent required' ((Invoke-Dune '--version') -eq '0.90.0')
    $Switch = Invoke-Dune 'upgrade', '--plan-id', $Plan.planId | ConvertFrom-Json
    Confirm-Step 'upgrade' ((Invoke-Dune '--version') -eq '0.90.1') $Switch.transaction
    Confirm-Step 'hooks unchanged by upgrade' (& $Same)
    [void](Invoke-Dune 'upgrade', '--rollback', $Switch.transaction)
    Confirm-Step 'rollback' ((Invoke-Dune '--version') -eq '0.90.0')
    $Plan = Invoke-Dune 'upgrade', '--check' | ConvertFrom-Json
    [void](Invoke-Dune 'upgrade', '--plan-id', $Plan.planId)
    Confirm-Step 'retry after rollback' ((Invoke-Dune '--version') -eq '0.90.1')

    Confirm-Step 'installer upgrade' ((Invoke-Setup '0.91.0') -eq 0 -and (Invoke-Dune '--version') -eq '0.91.0')
    Confirm-Step 'PATH entry is unique' ((Get-PathCount) -eq 1)
    Confirm-Step 'older installer keeps the newer CLI' ((Invoke-Setup '0.90.0') -eq 0 -and (Invoke-Dune '--version') -eq '0.91.0')
    Confirm-Step 'reinstall' ((Invoke-Setup '0.91.0') -eq 0 -and (Invoke-Dune '--version') -eq '0.91.0')
    Confirm-Step 'hooks unchanged by installers' (& $Same)

    $Kept = Get-ChildItem "$App\versions" -Filter '0.90.0-*' | Select-Object -ExpandProperty FullName
    Confirm-Step 'uninstall' ((Invoke-Uninstall) -eq 0 -and -not (Test-Path $Arp))
    Confirm-Step 'command and PATH removed' ((Get-PathCount) -eq 0 -and -not (Get-Command dune -ErrorAction SilentlyContinue))
    Confirm-Step 'hook runtime retained' ((@(Get-ChildItem "$App\versions").FullName -join '|') -eq $Kept -and (& $Same)) "$(Get-Leftover) $(Get-Content "$App\RETAINED.txt" -Raw -ErrorAction SilentlyContinue)"
    Confirm-Step 'retained interpreter starts' ((Invoke-Dune '--version' 0 "$Kept\cli\Scripts\dune.exe") -eq '0.90.1')
    [void](Invoke-Dune @('remove', '--agent', 'codex', '--global') 0 "$Kept\cli\Scripts\dune.exe")
    Confirm-Step 'reinstall after uninstall' ((Invoke-Setup '0.91.0') -eq 0 -and (Invoke-Dune '--version') -eq '0.91.0')
    Confirm-Step 'uninstall without hooks' ((Invoke-Uninstall) -eq 0 -and (Get-PathCount) -eq 0)
    foreach ($Attempt in 1..30) { if (-not (Test-Path $App)) { break }; Start-Sleep -Milliseconds 500 }
    Confirm-Step 'complete removal' (-not (Test-Path $App)) (Get-Leftover)
    Confirm-Step 'user state kept' (Test-Path "$env:USERPROFILE\.dune-hooks")
    $Result = 'PASS'
} catch {
    $Result = "FAIL: $_"
}
[pscustomobject]@{ result = $Result; user = $env:USERNAME; os = [Environment]::OSVersion.Version.ToString(); steps = $Steps } |
    ConvertTo-Json -Depth 4 | Set-Content "$Evidence\user.json" -Encoding UTF8
