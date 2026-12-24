#Requires -Version 7.0
<#
.SYNOPSIS
Weekly switch preflight: one read-only difference check, escalating to a deep inventory only on drift.

.DESCRIPTION
Runs Invoke-CrossMachineCheck.ps1. If the verdict is DRIFT (exit 2), it runs the same check again
with -Deep and prints the deep result. BLOCKED (exit 3) stops without escalation. It writes nothing.
Installation, PATH changes, Core replacement and lease changes are NOT performed here.
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path,
    [string]$DuneHome = (Join-Path $env:USERPROFILE '.dune-hooks'),
    [string]$Machine = $env:COMPUTERNAME,
    [string]$RemoteAlias = '',
    [string]$RemoteRepo = '~/Dune-Agent-Hooks',
    [string]$RemoteLeasePath = '~/.dune-hooks/deploy-lease.json',
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$check = Join-Path $PSScriptRoot 'Invoke-CrossMachineCheck.ps1'
$common = @{ RepoRoot = $RepoRoot; DuneHome = $DuneHome; Machine = $Machine
             RemoteRepo = $RemoteRepo; RemoteLeasePath = $RemoteLeasePath; Json = $true }
if ($RemoteAlias) { $common['RemoteAlias'] = $RemoteAlias }

$raw = & $check @common
$code = $LASTEXITCODE
$first = ($raw -join "`n") | ConvertFrom-Json
$escalated = $false
$result = $first
if ($code -eq 2) {
    $escalated = $true
    $raw = & $check @common -Deep
    $code = $LASTEXITCODE
    $result = ($raw -join "`n") | ConvertFrom-Json
}

$summary = [ordered]@{
    schema     = 'dune-weekly-switch/1'
    verdict    = $result.verdict
    exitCode   = $code
    escalated  = $escalated
    refs       = $result.refs
    lease      = $result.lease
    remote     = $result.remote
    drift      = @($result.drift)
    deep       = $result.deep
    writes     = 'none'
}

if ($Json) {
    $summary | ConvertTo-Json -Depth 8
} else {
    "Weekly switch preflight: verdict=$($summary.verdict) exit=$code escalated=$escalated writes=none"
    "  lease: $($result.lease.decision)   remote: $($result.remote.state)"
    if ($summary.drift.Count) { '  drift:'; $summary.drift | ForEach-Object { "    - $_" } }
}
exit $code
