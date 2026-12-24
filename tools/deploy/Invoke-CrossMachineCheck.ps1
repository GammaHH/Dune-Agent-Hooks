#Requires -Version 7.0
<#
.SYNOPSIS
Cross-machine Dune deployment check and lease bookkeeping. See CROSS-MACHINE-DEPLOYMENT-SOP.md.

.DESCRIPTION
Default action 'Check' is read-only: it reads Git refs, the working tree, installation.json,
installed Core files, PATH resolution and (optionally) the peer host over SSH. It writes nothing.

'AcquireLease' and 'ReleaseLease' write ONLY the local lease file under -DuneHome. They never
touch live hook settings, installed Cores, the peer host or the repository.

Lease states (per host record, local and peer):
  ABSENT        no record (never acquired here)
  RELEASED      record present, released by its holder
  HELD:<name>   record present, held by <name>
  UNREADABLE    record present but not parseable (blocks)
  UNREACHABLE   peer did not answer (NEVER read as released)
  NOT-CONFIGURED no -RemoteAlias given

Exit codes: 0 OK (remote may be NOT RUN), 2 DRIFT, 3 BLOCKED (lease), 4 usage error.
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
    [ValidateSet('Check', 'AcquireLease', 'ReleaseLease')][string]$Action = 'Check',
    [switch]$Deep,
    [switch]$Override,
    [string]$AuthorizedBy = '',
    [string]$Purpose = 'weekly switch',
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$script:Drift = [System.Collections.Generic.List[string]]::new()
$LeasePath = Join-Path $DuneHome 'deploy-lease.json'

function Fail-Usage([string]$Message) {
    [Console]::Error.WriteLine("usage: $Message")
    exit 4
}

if ($Override -and -not $AuthorizedBy.Trim()) { Fail-Usage '-Override requires -AuthorizedBy (HH decision)' }
if ($AuthorizedBy -and -not $Override) { Fail-Usage '-AuthorizedBy is only meaningful with -Override' }
if ($Action -eq 'Check' -and ($Override -or $AuthorizedBy)) { Fail-Usage 'override switches apply to lease actions only' }

function Get-Sha256Hex([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Invoke-GitText([string]$Repo, [string[]]$GitArgs) {
    $out = & git -C $Repo @GitArgs 2>$null
    [pscustomobject]@{ Code = $LASTEXITCODE; Text = (@($out) -join "`n").Trim() }
}

# Pure decision over two lease states. Testable without SSH.
function Get-LeaseDecision([string]$Self, [string]$Local, [string]$Remote) {
    foreach ($s in @($Local, $Remote)) {
        if ($s -like 'HELD:*' -and $s.Substring(5) -ne $Self) { return 'HELD-BY-OTHER' }
    }
    if ($Local -eq "HELD:$Self" -or $Remote -eq "HELD:$Self") { return 'HELD-BY-THIS' }
    foreach ($s in @($Local, $Remote)) {
        if ($s -eq 'UNREADABLE') { return 'UNREADABLE' }
    }
    if ($Remote -eq 'UNREACHABLE' -or $Remote -eq 'NOT-CONFIGURED') { return 'UNVERIFIED' }
    if ($Local -in @('ABSENT', 'RELEASED') -and $Remote -in @('ABSENT', 'RELEASED')) { return 'FREE' }
    return 'UNVERIFIED'
}

function Read-LocalLease([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return 'ABSENT' }
    try {
        $o = Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json
        if ($o.released -eq $true) { return 'RELEASED' }
        if ($o.holder) { return "HELD:$($o.holder)" }
        return 'UNREADABLE'
    } catch { return 'UNREADABLE' }
}

function Read-RemoteState {
    if (-not $RemoteAlias) { return [pscustomobject]@{ State = 'NOT-CONFIGURED'; Head = $null; Lease = 'NOT-CONFIGURED' } }
    $remoteCmd = "git -C $RemoteRepo rev-parse HEAD 2>/dev/null; echo '---LEASE---'; " +
        "if [ -f $RemoteLeasePath ]; then cat $RemoteLeasePath; else echo '__ABSENT__'; fi"
    try {
        $lines = @(& ssh -o BatchMode=yes -o "ConnectTimeout=$RemoteTimeoutSeconds" $RemoteAlias $remoteCmd 2>$null)
        if ($LASTEXITCODE -ne 0) { throw 'ssh failed' }
    } catch {
        return [pscustomobject]@{ State = 'UNREACHABLE'; Head = $null; Lease = 'UNREACHABLE' }
    }
    $sep = [array]::IndexOf($lines, '---LEASE---')
    $head = if ($sep -gt 0) { $lines[0].Trim() } else { $null }
    $body = if ($sep -ge 0 -and $sep + 1 -lt $lines.Count) { ($lines[($sep + 1)..($lines.Count - 1)] -join "`n").Trim() } else { '' }
    $lease = if ($body -eq '__ABSENT__' -or $body -eq '') { 'ABSENT' } else {
        try {
            $o = $body | ConvertFrom-Json
            if ($o.released -eq $true) { 'RELEASED' } elseif ($o.holder) { "HELD:$($o.holder)" } else { 'UNREADABLE' }
        } catch { 'UNREADABLE' }
    }
    [pscustomobject]@{ State = 'OK'; Head = $head; Lease = $lease }
}

function Write-LeaseRecord([hashtable]$Record) {
    New-Item -ItemType Directory -Force -Path $DuneHome | Out-Null
    $Record | ConvertTo-Json | Set-Content -LiteralPath $LeasePath -Encoding utf8NoBOM
}

# ---------- read-only facts ----------
$branch = (Invoke-GitText $RepoRoot @('rev-parse', '--abbrev-ref', 'HEAD')).Text
$head = (Invoke-GitText $RepoRoot @('rev-parse', 'HEAD')).Text
$mainHead = (Invoke-GitText $RepoRoot @('rev-parse', '--verify', '-q', 'main')).Text
$dirtyLines = @((Invoke-GitText $RepoRoot @('status', '--porcelain')).Text -split "`n" | Where-Object { $_ })
$coreRepoPath = Join-Path $RepoRoot 'src\dune_hooks\core.py'
$coreRepoSha = Get-Sha256Hex $coreRepoPath

$python = (Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
$duneCommands = @(Get-Command dune -All -CommandType Application -ErrorAction SilentlyContinue | ForEach-Object Source)
$scriptsDir = if ($python) {
    (& $python -c "import os, sysconfig; print(sysconfig.get_path('scripts', os.name + '_user'))" 2>$null).Trim()
}
$scriptsOnPath = [bool]($scriptsDir -and (@($env:PATH -split ';') -contains $scriptsDir))

$installed = [System.Collections.Generic.List[object]]::new()
$installationJson = Join-Path $DuneHome 'installation.json'
if (Test-Path -LiteralPath $installationJson -PathType Leaf) {
    $raw = (Get-Content -LiteralPath $installationJson -Raw) -replace '\\\\', '\'
    foreach ($m in [regex]::Matches($raw, '"core"\s*:\s*"([^"]+)"')) {
        $corePath = $m.Groups[1].Value
        $folderSha = (Split-Path -Parent $corePath | Split-Path -Leaf).ToLowerInvariant()
        $fileSha = Get-Sha256Hex $corePath
        $installed.Add([pscustomobject]@{
            core            = $corePath
            folderSha       = $folderSha
            fileSha         = $fileSha
            intact          = ($fileSha -eq $folderSha)
            matchesRepoCore = ($fileSha -eq $coreRepoSha)
        })
    }
}

$installedSmoke = $null
if ($installed.Count -gt 0 -and $python) {
    $c = $installed[0].core
    $smokeOut = & $python -I -X utf8 $c --version 2>$null
    $installedSmoke = [pscustomobject]@{ exit = $LASTEXITCODE; version = (@($smokeOut) -join '').Trim() }
}

$remote = Read-RemoteState
$localLease = Read-LocalLease $LeasePath
$decision = Get-LeaseDecision $Machine $localLease $remote.Lease

# ---------- drift ----------
if ($dirtyLines.Count -gt 0) { $script:Drift.Add("working tree dirty: $($dirtyLines.Count) path(s)") }
if ($mainHead -and $head -ne $mainHead) { $script:Drift.Add("HEAD $head differs from main $mainHead") }
if (-not $mainHead) { $script:Drift.Add('local main ref not found') }
if (-not (Test-Path -LiteralPath $installationJson)) { $script:Drift.Add('no installation.json under DuneHome') }
foreach ($i in $installed) {
    if (-not $i.intact) { $script:Drift.Add("installed Core folder/hash mismatch: $($i.folderSha)") }
    elseif (-not $i.matchesRepoCore) { $script:Drift.Add("installed Core $($i.folderSha.Substring(0,12)) differs from repo main core") }
}
if ($duneCommands.Count -eq 0 -and (Test-Path -LiteralPath $DuneHome)) { $script:Drift.Add('dune command not resolvable on PATH') }
if ($duneCommands.Count -gt 1) { $script:Drift.Add("PATH resolves $($duneCommands.Count) dune commands") }
if ($scriptsDir -and -not $scriptsOnPath) { $script:Drift.Add('user Scripts directory is not on PATH') }
if ($installedSmoke -and $installedSmoke.exit -ne 0) { $script:Drift.Add('installed Core smoke test failed') }
if ($remote.State -eq 'OK' -and $remote.Head -and $mainHead -and $remote.Head -ne $mainHead) {
    $script:Drift.Add("peer HEAD $($remote.Head.Substring(0,[Math]::Min(12,$remote.Head.Length))) differs from local main")
}

$deepInfo = $null
if ($Deep -and $python) {
    # Deep uses the CLI from the checked-out source (dune_hooks.cli), read-only; PYTHONPATH is restored afterwards.
    $savedPath = $env:PYTHONPATH
    try {
        $env:PYTHONPATH = Join-Path $RepoRoot 'src'
        $compat = & $python -X utf8 -m dune_hooks.cli policy compat --home $DuneHome 2>&1
        $compatExit = $LASTEXITCODE
    } finally { $env:PYTHONPATH = $savedPath }
    $deepInfo = [pscustomobject]@{ policyCompatExit = $compatExit; policyCompatHead = ((@($compat) | Select-Object -First 3) -join ' | ') }
}

# ---------- lease actions ----------
$actionResult = $null
if ($Action -in @('AcquireLease', 'ReleaseLease')) {
    if ($Action -eq 'AcquireLease') {
        $blocked = $decision -in @('HELD-BY-OTHER', 'UNREADABLE', 'UNVERIFIED')
        if ($blocked -and -not $Override) {
            $actionResult = "refused: lease $decision (use -Override -AuthorizedBy only after HH decision)"
            $script:ExitCode = 3
        } elseif ($decision -eq 'HELD-BY-THIS') {
            $actionResult = 'already held by this machine'
        } else {
            Write-LeaseRecord @{ holder = $Machine; acquiredUtc = [DateTime]::UtcNow.ToString('o'); purpose = $Purpose
                                 overrideBy = ($(if ($Override) { $AuthorizedBy } else { $null })) }
            $actionResult = "acquired (previous state: $decision)"
            $script:ExitCode = 0
        }
    } else {
        if (($localLease -eq ('HELD:' + $Machine)) -or ($Override -and $localLease -like 'HELD:*')) {
            Write-LeaseRecord @{ released = $true; releasedUtc = [DateTime]::UtcNow.ToString('o'); releasedBy = $Machine
                                 overrideBy = ($(if ($Override) { $AuthorizedBy } else { $null })) }
            $actionResult = 'released'
            $script:ExitCode = 0
        } else {
            $actionResult = "refused: local lease state is $localLease"
            $script:ExitCode = 3
        }
    }
}

# ---------- verdict ----------
$verdict = if ($decision -in @('HELD-BY-OTHER', 'UNREADABLE')) { 'BLOCKED' }
           elseif ($script:Drift.Count -gt 0) { 'DRIFT' }
           else { 'OK' }
$exit = switch ($verdict) { 'BLOCKED' { 3 } 'DRIFT' { 2 } default { 0 } }
if ($Action -ne 'Check' -and $null -ne $script:ExitCode) { $exit = $script:ExitCode }

$result = [ordered]@{
    schema       = 'dune-cross-machine-check/1'
    machine      = $Machine
    action       = $Action
    repo         = [ordered]@{ branch = $branch; head = $head; mainHead = $mainHead; dirtyPaths = $dirtyLines.Count; coreSha256 = $coreRepoSha }
    installed    = @($installed)
    smoke        = $installedSmoke
    path         = [ordered]@{ python = $python; duneCommands = $duneCommands; userScripts = $scriptsDir; scriptsOnPath = $scriptsOnPath }
    lease        = [ordered]@{ decision = $decision; local = $localLease; remote = $remote.Lease; remoteState = $remote.State; actionResult = $actionResult }
    remote       = [ordered]@{ state = $remote.State; head = $remote.Head }
    deep         = $deepInfo
    drift        = @($script:Drift)
    verdict      = $verdict
    exitCode     = $exit
}

if ($Json) {
    $result | ConvertTo-Json -Depth 6
} else {
    "Dune cross-machine check [$Machine] verdict=$verdict exit=$exit"
    "  repo: $branch @ $($head.Substring(0, [Math]::Min(12, $head.Length)))  main=$($mainHead.Substring(0, [Math]::Min(12, $mainHead.Length)))  dirty=$($dirtyLines.Count)"
    "  path: dune on PATH=$($duneCommands.Count)  scripts on PATH=$scriptsOnPath"
    "  lease: $decision (local=$localLease, remote=$($remote.Lease))"
    "  remote: $($remote.State)  (NOT RUN when NOT-CONFIGURED or UNREACHABLE)"
    if ($script:Drift.Count) { '  drift:'; $script:Drift | ForEach-Object { "    - $_" } }
    if ($actionResult) { "  action: $actionResult" }
}
exit $exit
