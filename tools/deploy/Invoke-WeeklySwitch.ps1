#Requires -Version 7.0
<#
.SYNOPSIS
Weekly switch preflight: one read-only difference check, escalating to the deep inventory only on drift.

.DESCRIPTION
Runs Invoke-CrossMachineCheck.ps1. On DRIFT (exit 2) it runs the check once more with -Deep. The first check is never
discarded (W-01, W-02):
  * firstCheck keeps the first result: exit code, verdict, drift, peer state and read-only boundary.
  * drift is the union of both checks, and the final exit code is the worst of the checks that ran (3 > 2 > 0).
  * if the peer evidence the first check saw is not seen again, that loss is itself drift.
  * a second check whose output cannot be parsed is BLOCKED, never success.
Returns the contract of the final check plus: escalated, firstCheck, finalBasis, transitions, wrapper.
BLOCKED (exit 3) and usage errors (exit 4) are not escalated. Nothing is installed, changed or written.
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path,
    [string]$DuneHome = (Join-Path $env:USERPROFILE '.dune-hooks'),
    [string]$Machine = $env:COMPUTERNAME,
    [string]$RemoteAlias = '',
    [string]$RemoteRepo = '~/Dune-Agent-Hooks',
    [string]$RemoteLeasePath = '~/.dune-hooks/deploy-lease.json',
    [ValidateRange(1, 60)][int]$RemoteTimeoutSeconds = 8,
    [ValidateRange(1, 300)][int]$ProbeTimeoutSeconds = 30,
    [string]$SshExecutable = 'ssh',
    [string[]]$SshPrefixArguments = @(),
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$check = Join-Path $PSScriptRoot 'Invoke-CrossMachineCheck.ps1'
$common = @{
    RepoRoot = $RepoRoot; DuneHome = $DuneHome; Machine = $Machine
    RemoteRepo = $RemoteRepo; RemoteLeasePath = $RemoteLeasePath
    RemoteTimeoutSeconds = $RemoteTimeoutSeconds; ProbeTimeoutSeconds = $ProbeTimeoutSeconds
    SshExecutable = $SshExecutable; SshPrefixArguments = [string[]]$SshPrefixArguments
    Json = $true
}
if ($RemoteAlias) { $common['RemoteAlias'] = $RemoteAlias }

function Invoke-CheckJson([hashtable]$Params) {
    $raw = & $check @Params
    $code = $LASTEXITCODE
    $text = (@($raw) -join "`n")
    $parsed = $null
    if ($text.Trim() -ne '') {
        try { $parsed = ConvertFrom-Json -InputObject $text -ErrorAction Stop } catch { $parsed = $null }
    }
    [pscustomobject]@{ Code = $code; Parsed = $parsed }
}

function Get-DriftList($Result) {
    if ($null -eq $Result -or $null -eq $Result.Parsed) { return @() }
    @($Result.Parsed.drift | Where-Object { $_ })
}

$first = Invoke-CheckJson $common
$transitions = [System.Collections.Generic.List[string]]::new()
$transitions.Add("first check: exit=$($first.Code)")
if ($null -eq $first.Parsed) {
    $code = if ($first.Code -eq 4) { 4 } else { 3 }
    $out = [ordered]@{ verdict = $(if ($code -eq 4) { 'USAGE-ERROR' } else { 'BLOCKED' }); exitCode = $code
        drift = @("first check produced no parseable result (exit $($first.Code))"); escalated = $false
        firstCheck = $null; finalBasis = 'first-check'; transitions = @($transitions); wrapper = 'dune-weekly-switch/3' }
    if ($Json) { $out | ConvertTo-Json -Depth 8 } else { "Weekly switch preflight: $($out.verdict) exit=$code" }
    exit $code
}

$escalated = $false
$second = $null
if ($first.Code -eq 2) {
    $escalated = $true
    $second = Invoke-CheckJson ($common + @{ Deep = $true })
    $transitions.Add("second check (-Deep): exit=$($second.Code)")
}

$final = if ($second) { $second } else { $first }
$exits = @($first.Code)
$drift = [System.Collections.Generic.List[string]]::new()
foreach ($d in (Get-DriftList $first)) { if (-not $drift.Contains($d)) { $drift.Add($d) } }
if ($second) {
    if ($null -eq $second.Parsed) {
        $exits += 3
        $drift.Add("second check produced no parseable result (exit $($second.Code))")
    } else {
        $exits += $second.Code
        foreach ($d in (Get-DriftList $second)) { if (-not $drift.Contains($d)) { $drift.Add($d) } }
        $firstPeer = $first.Parsed.remote.evidence
        $secondPeer = $second.Parsed.remote.evidence
        if ($firstPeer -eq 'VALID' -and $secondPeer -ne 'VALID') {
            $drift.Add("peer evidence lost between checks: first VALID, second $($second.Parsed.remote.state)")
        }
    }
}
$exitCode = [int](($exits | Measure-Object -Maximum).Maximum)
if ($exitCode -eq 0 -and $drift.Count -gt 0) { $exitCode = 2 }
$verdict = switch ($exitCode) { 3 { 'BLOCKED' } 2 { 'DRIFT' } 0 { 'OK' } default { 'ERROR' } }

# Final contract: the final check's fields, with the wrapper's own verdict, drift and exit code.
$out = [ordered]@{}
if ($null -ne $final.Parsed) {
    foreach ($p in $final.Parsed.PSObject.Properties) { if ($p.Name -notin @('verdict', 'exitCode', 'drift')) { $out[$p.Name] = $p.Value } }
}
$out['verdict'] = $verdict
$out['exitCode'] = $exitCode
$out['drift'] = [string[]]$drift.ToArray()
$out['escalated'] = $escalated
$out['finalBasis'] = if ($second) { 'second-check' } else { 'first-check' }
$out['firstCheck'] = if ($null -ne $first.Parsed) {
    [ordered]@{
        exitCode  = $first.Code
        verdict   = $first.Parsed.verdict
        drift     = [string[]]@(Get-DriftList $first)
        remote    = [ordered]@{ state = $first.Parsed.remote.state; evidence = $first.Parsed.remote.evidence }
        readOnlyUnchanged = $first.Parsed.readOnlyBoundary.unchanged
    }
} else { $null }
$out['transitions'] = [string[]]$transitions.ToArray()
$out['wrapper'] = 'dune-weekly-switch/3'

if ($Json) {
    $out | ConvertTo-Json -Depth 8
} else {
    "Weekly switch preflight: verdict=$verdict exit=$exitCode escalated=$escalated finalBasis=$($out.finalBasis)"
    "  lease: $($out['lease'].decision) (eligibleForWrite=$($out['lease'].eligibleForWrite))   remote: $($out['remote'].state) evidence=$($out['remote'].evidence)"
    "  read-only boundary: $(if ($out['readOnlyBoundary'].unchanged) { 'unchanged' } else { 'CHANGED' })"
    if ($drift.Count) { '  drift:'; $drift | ForEach-Object { "    - $_" } }
}
exit $exitCode
