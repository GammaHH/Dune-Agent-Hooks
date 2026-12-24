#Requires -Version 7.0
<#
.SYNOPSIS
Weekly switch preflight: one read-only difference check, escalating to the deep inventory only on drift.

.DESCRIPTION
Runs Invoke-CrossMachineCheck.ps1 and returns its full contract (refs, installed, smoke, path, lease,
remote, deep, drift, verdict, exitCode) unchanged, plus three wrapper fields:
  escalated  true when DRIFT (exit 2) caused a second run with -Deep
  writes     always 'none'
  wrapper    'dune-weekly-switch/2'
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
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$check = Join-Path $PSScriptRoot 'Invoke-CrossMachineCheck.ps1'
$common = @{ RepoRoot = $RepoRoot; DuneHome = $DuneHome; Machine = $Machine
             RemoteRepo = $RemoteRepo; RemoteLeasePath = $RemoteLeasePath; Json = $true }
if ($RemoteAlias) { $common['RemoteAlias'] = $RemoteAlias }

function Invoke-CheckJson([hashtable]$Params) {
    $raw = & $check @Params
    [pscustomobject]@{ Code = $LASTEXITCODE; Text = (@($raw) -join "`n") }
}

$first = Invoke-CheckJson $common
$code = $first.Code
$text = $first.Text
$escalated = $false
if ($code -eq 2) {
    $escalated = $true
    $deep = Invoke-CheckJson ($common + @{ Deep = $true })
    $code = $deep.Code
    $text = $deep.Text
}

# Parse without piping so that one-item arrays keep their shape.
$result = ConvertFrom-Json -InputObject $text
$out = [ordered]@{}
foreach ($p in $result.PSObject.Properties) { $out[$p.Name] = $p.Value }
$out['escalated'] = $escalated
$out['writes'] = 'none'
$out['wrapper'] = 'dune-weekly-switch/2'

if ($Json) {
    $out | ConvertTo-Json -Depth 8
} else {
    "Weekly switch preflight: verdict=$($result.verdict) exit=$code escalated=$escalated writes=none"
    "  lease: $($result.lease.decision) (eligibleForWrite=$($result.lease.eligibleForWrite))   remote: $($result.remote.state) evidence=$($result.remote.evidence)"
    if (@($result.drift).Count) { '  drift:'; @($result.drift) | ForEach-Object { "    - $_" } }
}
exit $code
