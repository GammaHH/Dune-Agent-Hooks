#requires -Version 7.0
<# Read-only preparation only. The plan is data and is never evaluated as code. #>
[CmdletBinding()]
param(
    [ValidateSet('LAB-4050','HH-5060')] [string] $Machine,
    [ValidateSet('codex','claude')] [string] $Agent,
    [switch] $Inspect,
    [switch] $SubagentStop,
    [ValidatePattern('^[a-fA-F0-9]{64}$')] [string] $ExpectedMachineSha256
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$plan = Join-Path $root 'docs/rc4-windows-uat.md'
$prefix = if ($SubagentStop) { 'S' } else { 'U' }
$size = if ($SubagentStop) { 2 } else { 14 }
$event = if ($SubagentStop) { 'SubagentStop' } else { 'Stop' }
$matrix = @(foreach ($line in Get-Content -LiteralPath $plan -Encoding utf8) {
    if ($line -cnotmatch "^\| ${prefix}\d\d ") { continue }
    $v = $line.Trim('|').Split('|').Trim()
    if ($v.Count -ne 10 -or $v -contains '') { throw 'Incomplete plan row' }
    [ordered]@{ id=$v[0]; title=$v[1]; preconditions=$v[2]; actions=$v[3]; expected=$v[4]
        evidence=$v[5]; negativeControl=$v[6]; stopCondition=$v[7]; recovery=$v[8]; human=$v[9] }
})
if (($matrix.id -join ',') -cne ((1..$size | ForEach-Object { $prefix + ('{0:D2}' -f $_) }) -join ',')) {
    throw 'Unexpected plan IDs'
}
$inventory = $null
if ($Inspect) {
    if (!$IsWindows -or !$Machine -or !$ExpectedMachineSha256) {
        throw 'Inspection needs local Windows, a machine and an independent equipment fingerprint'
    }
    $uuid = (Get-CimInstance -ClassName Win32_ComputerSystemProduct -Property UUID).UUID
    if (!$uuid -or $uuid -match '^(0|-)+$|^(F|-)+$') { throw 'No machine identity' }
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes("$env:COMPUTERNAME|$uuid")
        $fingerprint = [BitConverter]::ToString($hash.ComputeHash($bytes)).Replace('-','').ToLowerInvariant()
    } finally { $hash.Dispose() }
    $gpu = @(Get-CimInstance -ClassName Win32_VideoController -Property Name | Select-Object -ExpandProperty Name)
    $model = if ($Machine -eq 'LAB-4050') { '\bRTX 4050 Laptop GPU\b' } else { '\bRTX 5060 Ti\b' }
    if ($fingerprint -ne $ExpectedMachineSha256 -or !($gpu -match $model)) { throw 'Machine mismatch' }
    $apps = @(foreach ($name in 'python.exe','codex','claude','dune','dune-hooks') {
        $order = 0
        foreach ($app in Get-Command -Name $name -CommandType Application,ExternalScript -All -ErrorAction SilentlyContinue) {
            $order++
            [ordered]@{ name=$name; pathOrder=$order; path=$app.Source; fileVersion=[string]$app.Version }
        }
    })
    $inventory = [ordered]@{
        machineMatch=$true; os=[Environment]::OSVersion.Version.ToString()
        powershell=$PSVersionTable.PSVersion.ToString(); hardware=$gpu
        staticCommandCandidates=$apps; versionsNeedOwnerVerification=$true
        processCounts=@(Get-Process -Name 'codex','claude','node','python','git','pwsh' -ErrorAction SilentlyContinue |
            Group-Object ProcessName | Select-Object Name,Count)
        quiescence='NOT VERIFIED'; trust='NOT VERIFIED'
    }
}
$rows = @(foreach ($m in 'LAB-4050','HH-5060') {
    if ($Machine -and $Machine -ne $m) { continue }
    foreach ($a in 'codex','claude') {
        if ($Agent -and $Agent -ne $a) { continue }
        foreach ($case in $matrix) {
            [ordered]@{ machine=$m; agent=$a; event=$event; case=$case; status='NOT RUN'
                humanAcceptance='INSUFFICIENT_EVIDENCE'; reviewer=$null; evidenceCompleteness=$null
                recordedDecision=$null; correlation=$null; hostOutcome=$null; coverage='UNKNOWN'
                nativeAcceptance='UNVERIFIED'; hostCompleted=$null; duneDecision=$null; evidenceRef=$null }
        }
    }
})
[ordered]@{
    schemaVersion=1; mode=if ($Inspect) {'READ_ONLY'} else {'PLAN'}
    cases=$rows; inventory=$inventory; authorizedToExecute=$false
    candidateCoreSha256=(Get-FileHash -LiteralPath (Join-Path $root 'src/dune_hooks/core.py') -Algorithm SHA256).Hash.ToLowerInvariant()
} | ConvertTo-Json -Depth 8 -EscapeHandling EscapeNonAscii
