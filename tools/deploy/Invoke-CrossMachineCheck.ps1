#Requires -Version 7.0
<#
.SYNOPSIS
Read-only cross-machine Dune deployment check. See CROSS-MACHINE-DEPLOYMENT-SOP.md.

.DESCRIPTION
Writes nothing. Reads: the working tree, local main, origin/main (existing ref only, no fetch),
installation.json, installed Core files (hash-verified before any execution), PATH resolution,
the local lease observation file, the peer over SSH when -RemoteAlias is given, and (with -Deep)
the read-only `policy compat` of each registered project.

Lease observation (F01): no code in this repository or in the Dune Core maintains
deploy-lease.json. Nothing writes it, so it is an observation only. It never grants eligibility:
`lease.eligibleForWrite` is always false.

Lease states, local and peer:
  ABSENT          no observation file
  RELEASED        file present and released
  HELD:<name>     file present and held by <name>
  INVALID-LEASE   file present but not a single valid object (blocks)
  NOT-REGULAR     directory, link or other non-regular entry (blocks)
  READ-FAILED     present but could not be read (blocks)
  UNCONFIGURED    no -RemoteAlias given
  UNREACHABLE     peer did not answer (never read as released)

Peer response evidence (F03): VALID or INVALID. An invalid response never counts as success.

Decision:
  INVALID-EVIDENCE  any invalid local or peer observation                  -> BLOCKED (exit 3)
  HELD-BY-OTHER     any observation held by another machine                 -> BLOCKED (exit 3)
  HELD-BY-THIS      held by this machine
  UNVERIFIED        peer unreachable and local shows no hold
  UNCONFIGURED      no peer configured and local shows no hold
  NO-OWNERSHIP-SOURCE  both observed released or absent; still not eligibility, because no writer exists

Compat statuses (F04, per registered project): NOT-RUN, EXIT-NONZERO, PARSE-FAILED,
CONTRACT-VIOLATION, CORE-NOT-LISTED, CORE-MISMATCH, PASS. A registered project counts as passing
only with PASS. The repository root is reported as UNREGISTERED when it has no installation entry.

Exit codes: 0 OK, 2 DRIFT, 3 BLOCKED, 4 usage error.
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
    [switch]$Deep,
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$script:Drift = [System.Collections.Generic.List[string]]::new()
$LeasePath = Join-Path $DuneHome 'deploy-lease.json'
$EndMarker = '---END---'
$LeaseMarker = '---LEASE---'

function Exit-Usage([string]$Message) {
    [Console]::Error.WriteLine("usage: $Message")
    exit 4
}

# Values reach a remote shell command, so only a conservative character set is accepted.
if ($RemoteAlias -and $RemoteAlias -notmatch '^[A-Za-z0-9._-]{1,64}$') { Exit-Usage '-RemoteAlias must match [A-Za-z0-9._-]' }
foreach ($p in @(@('RemoteRepo', $RemoteRepo), @('RemoteLeasePath', $RemoteLeasePath))) {
    if ($p[1] -notmatch '^~?/?[A-Za-z0-9._/-]+$' -or $p[1] -match '\.\.') {
        Exit-Usage "-$($p[0]) must be a simple path of [A-Za-z0-9._/-] (no spaces, no '..')"
    }
}

function Get-Sha256Hex([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Invoke-GitText([string]$Repo, [string[]]$GitArgs) {
    $out = & git -C $Repo @GitArgs 2>$null
    [pscustomobject]@{ Code = $LASTEXITCODE; Text = (@($out) -join "`n").Trim() }
}

# Byte-exact SHA-256 of a Git object (text capture would alter CRLF and encodings).
function Get-GitObjectSha256([string]$Repo, [string]$Spec) {
    $psi = [System.Diagnostics.ProcessStartInfo]::new('git')
    foreach ($a in @('-C', $Repo, 'show', $Spec)) { $psi.ArgumentList.Add($a) }
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.UseShellExecute = $false
    $proc = [System.Diagnostics.Process]::Start($psi)
    $ms = [System.IO.MemoryStream]::new()
    $proc.StandardOutput.BaseStream.CopyTo($ms)
    $proc.StandardError.ReadToEnd() | Out-Null
    $proc.WaitForExit()
    if ($proc.ExitCode -ne 0) { return $null }
    [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($ms.ToArray())).ToLowerInvariant()
}

# Interprets one observation text. Only a single JSON object with exactly one of holder/released is valid.
function ConvertTo-LeaseState([string]$Text) {
    try { $o = $Text | ConvertFrom-Json } catch { return 'INVALID-LEASE' }
    if ($o -isnot [System.Management.Automation.PSCustomObject]) { return 'INVALID-LEASE' }
    $names = @($o.PSObject.Properties.Name)
    $hasHolder = $names -contains 'holder'
    $hasReleased = $names -contains 'released'
    if ($hasHolder -eq $hasReleased) { return 'INVALID-LEASE' }
    if ($hasReleased) { return $(if ($o.released -eq $true) { 'RELEASED' } else { 'INVALID-LEASE' }) }
    if ($o.holder -is [string] -and $o.holder -match '^[A-Za-z0-9._-]{1,64}$') { return "HELD:$($o.holder)" }
    'INVALID-LEASE'
}

function Read-LocalLease([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return 'ABSENT' }
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer -or $item.LinkType -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return 'NOT-REGULAR' }
    try { return ConvertTo-LeaseState (Get-Content -LiteralPath $Path -Raw -ErrorAction Stop) } catch { return 'READ-FAILED' }
}

# Peer response contract: exactly one HEAD line, one lease marker, one end marker, in that order.
# Body lines between the lease marker and the end marker are one of: __ABSENT__, __NOT-REGULAR__,
# __READ-FAILED__, or one JSON object. Anything else is INVALID.
function Read-RemoteState {
    if (-not $RemoteAlias) {
        return [pscustomobject]@{ State = 'UNCONFIGURED'; Evidence = 'NOT-RUN'; Head = $null; Lease = 'UNCONFIGURED'; Problems = @() }
    }
    $remoteCmd = "git -C $RemoteRepo rev-parse HEAD 2>/dev/null || echo __HEAD-FAILED__; echo '$LeaseMarker'; " +
        "if [ -L $RemoteLeasePath ]; then echo __NOT-REGULAR__; elif [ -f $RemoteLeasePath ]; then " +
        "cat $RemoteLeasePath 2>/dev/null || echo __READ-FAILED__; elif [ -e $RemoteLeasePath ]; then echo __NOT-REGULAR__; " +
        "else echo __ABSENT__; fi; echo '$EndMarker'"
    try {
        $raw = @(& ssh -o BatchMode=yes -o "ConnectTimeout=$RemoteTimeoutSeconds" -- $RemoteAlias $remoteCmd 2>$null)
        $sshExit = $LASTEXITCODE
    } catch { $sshExit = -1; $raw = @() }
    if ($sshExit -ne 0) {
        return [pscustomobject]@{ State = 'UNREACHABLE'; Evidence = 'NOT-RUN'; Head = $null; Lease = 'UNREACHABLE'; Problems = @() }
    }
    $lines = @($raw | ForEach-Object { "$_".TrimEnd() })
    $problems = [System.Collections.Generic.List[string]]::new()
    $leaseAt = @($lines | Where-Object { $_ -eq $LeaseMarker }).Count
    $endAt = @($lines | Where-Object { $_ -eq $EndMarker }).Count
    if ($leaseAt -ne 1) { $problems.Add("lease marker count $leaseAt") }
    if ($endAt -ne 1) { $problems.Add("end marker count $endAt") }
    $li = [array]::IndexOf($lines, $LeaseMarker)
    $ei = [array]::LastIndexOf($lines, $EndMarker)
    if ($li -lt 0 -or $ei -lt 0 -or $ei -le $li) { $problems.Add('markers out of order or missing') }
    elseif ($ei + 1 -lt $lines.Count -and @($lines[($ei + 1)..($lines.Count - 1)] | Where-Object { $_ -ne '' }).Count -gt 0) {
        $problems.Add('content after end marker')
    }
    $pre = @()
    if ($li -gt 0) { $pre = @($lines[0..($li - 1)]) }
    if ($pre.Count -ne 1) { $problems.Add("expected one HEAD line, got $($pre.Count)") }
    $head = if ($pre.Count -eq 1) { $pre[0].Trim() } else { $null }
    if ($head -and $head -cnotmatch '^[0-9a-f]{40}$') { $problems.Add('HEAD is not a 40-character lowercase SHA'); $head = $null }
    $body = @()
    if ($li -ge 0 -and $ei -gt ($li + 1)) { $body = @($lines[($li + 1)..($ei - 1)]) }
    $bodyText = ($body -join "`n").Trim()
    $lease = 'INVALID-LEASE'
    if ($body.Count -eq 0 -or $bodyText -eq '') { $problems.Add('lease body empty') }
    elseif ($body.Count -eq 1 -and $bodyText -eq '__ABSENT__') { $lease = 'ABSENT' }
    elseif ($body.Count -eq 1 -and $bodyText -eq '__NOT-REGULAR__') { $lease = 'NOT-REGULAR' }
    elseif ($body.Count -eq 1 -and $bodyText -eq '__READ-FAILED__') { $lease = 'READ-FAILED' }
    elseif ($bodyText -match '__') { $problems.Add('unexpected marker inside lease body') }
    else { $lease = ConvertTo-LeaseState $bodyText }
    if ($lines -contains '__HEAD-FAILED__') { $problems.Add('peer git rev-parse failed') }
    if ($lease -in @('INVALID-LEASE', 'READ-FAILED', 'NOT-REGULAR')) { $problems.Add("peer lease observation unusable: $lease") }
    $evidence = if ($problems.Count -eq 0) { 'VALID' } else { 'INVALID' }
    # An invalid response never reports a valid-looking lease state (e.g. ABSENT) from a broken payload.
    $leaseOut = if ($evidence -eq 'VALID') { $lease }
                elseif ($lease -in @('INVALID-LEASE', 'READ-FAILED', 'NOT-REGULAR')) { $lease }
                else { 'INVALID-RESPONSE' }
    [pscustomobject]@{
        State    = if ($evidence -eq 'VALID') { 'OK' } else { 'INVALID-RESPONSE' }
        Evidence = $evidence
        Head     = $head
        Lease    = $leaseOut
        Problems = @($problems)
    }
}

function Get-OwnershipDecision([string]$Self, [string]$Local, [string]$Remote, [string]$RemoteEvidence) {
    $observed = @($Local, $Remote)
    if ($Local -in @('INVALID-LEASE', 'NOT-REGULAR', 'READ-FAILED')) { return 'INVALID-EVIDENCE' }
    if ($RemoteEvidence -eq 'INVALID' -or $Remote -in @('INVALID-LEASE', 'NOT-REGULAR', 'READ-FAILED', 'INVALID-RESPONSE')) { return 'INVALID-EVIDENCE' }
    if ($observed | Where-Object { $_ -like 'HELD:*' -and $_ -ne "HELD:$Self" }) { return 'HELD-BY-OTHER' }
    if ($observed -contains "HELD:$Self") { return 'HELD-BY-THIS' }
    if ($Remote -eq 'UNREACHABLE') { return 'UNVERIFIED' }
    if ($Remote -eq 'UNCONFIGURED') { return 'UNCONFIGURED' }
    'NO-OWNERSHIP-SOURCE'
}

# ---------- read-only facts: each ref reported on its own ----------
$head = (Invoke-GitText $RepoRoot @('rev-parse', 'HEAD')).Text
$branch = (Invoke-GitText $RepoRoot @('rev-parse', '--abbrev-ref', 'HEAD')).Text
$localMain = (Invoke-GitText $RepoRoot @('rev-parse', '--verify', '-q', 'refs/heads/main')).Text
$originMain = (Invoke-GitText $RepoRoot @('rev-parse', '--verify', '-q', 'refs/remotes/origin/main')).Text
$dirtyLines = @((Invoke-GitText $RepoRoot @('status', '--porcelain')).Text -split "`n" | Where-Object { $_ })
$worktreeCoreSha = Get-Sha256Hex (Join-Path $RepoRoot 'src\dune_hooks\core.py')
$mainCoreSha = if ($localMain) { Get-GitObjectSha256 $RepoRoot 'refs/heads/main:src/dune_hooks/core.py' } else { $null }

$python = (Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
$duneCommands = @(Get-Command dune -All -CommandType Application -ErrorAction SilentlyContinue | ForEach-Object Source)
$scriptsDir = if ($python) {
    (& $python -c "import os, sysconfig; print(sysconfig.get_path('scripts', os.name + '_user'))" 2>$null).Trim()
}
$scriptsOnPath = [bool]($scriptsDir -and (@($env:PATH -split ';') -contains $scriptsDir))

# installation.json: Core entries and the projects they were registered for.
$installed = [System.Collections.Generic.List[object]]::new()
$registered = [ordered]@{}   # project path -> expected Core folder sha
$installationJson = Join-Path $DuneHome 'installation.json'
if (Test-Path -LiteralPath $installationJson -PathType Leaf) {
    $manifest = $null
    try { $manifest = Get-Content -LiteralPath $installationJson -Raw | ConvertFrom-Json } catch { $script:Drift.Add('installation.json unparseable') }
    if ($manifest) {
        $entries = [System.Collections.Generic.List[object]]::new()
        if ($manifest.agents) { foreach ($v in $manifest.agents.PSObject.Properties.Value) { $entries.Add($v) } }
        if ($manifest.claudeProjects) {
            foreach ($prop in $manifest.claudeProjects.PSObject.Properties) {
                $entries.Add($prop.Value)
                if ($prop.Value.core) { $registered[$prop.Name] = (Split-Path -Parent ([string]$prop.Value.core) | Split-Path -Leaf).ToLowerInvariant() }
            }
        }
        foreach ($entry in $entries) {
            if (-not $entry.core) { continue }
            $corePath = [string]$entry.core
            $folderSha = (Split-Path -Parent $corePath | Split-Path -Leaf).ToLowerInvariant()
            $fileSha = Get-Sha256Hex $corePath
            $installed.Add([pscustomobject]@{
                core            = $corePath
                folderSha       = $folderSha
                fileSha         = $fileSha
                intact          = ($null -ne $fileSha -and $fileSha -eq $folderSha)
                matchesMainCore = ($null -ne $fileSha -and $fileSha -eq $mainCoreSha)
            })
        }
    }
} else {
    $script:Drift.Add('no installation.json under DuneHome')
}

# Smoke executes only Cores whose bytes match their release folder name (F06 / hash gate).
$installedSmoke = $null
$verified = @($installed | Where-Object { $_.intact })
if ($verified.Count -gt 0 -and $python) {
    $smokeOut = & $python -I -X utf8 $verified[0].core --version 2>$null
    $installedSmoke = [pscustomobject]@{ exit = $LASTEXITCODE; version = (@($smokeOut) -join '').Trim(); folderSha = $verified[0].folderSha }
}

$remote = Read-RemoteState
$localLease = Read-LocalLease $LeasePath
$ownership = Get-OwnershipDecision $Machine $localLease $remote.Lease $remote.Evidence

# ---------- drift: one line per distinct reason ----------
if ($dirtyLines.Count -gt 0) { $script:Drift.Add("worktree dirty: $($dirtyLines.Count) path(s)") }
if (-not $localMain) { $script:Drift.Add('local main ref not found') }
elseif ($head -ne $localMain) { $script:Drift.Add("HEAD $head differs from local main") }
if ($localMain -and $originMain -and $localMain -ne $originMain) { $script:Drift.Add('local main differs from origin/main') }
if ($worktreeCoreSha -and $mainCoreSha -and $worktreeCoreSha -ne $mainCoreSha) { $script:Drift.Add('worktree core.py differs from local main core.py') }
foreach ($i in $installed) {
    if (-not $i.intact) { $script:Drift.Add("installed Core failed hash verification: folder $($i.folderSha)") }
    elseif (-not $i.matchesMainCore) { $script:Drift.Add("installed Core $($i.folderSha.Substring(0,12)) differs from local main core") }
}
if ($duneCommands.Count -eq 0 -and (Test-Path -LiteralPath $DuneHome)) { $script:Drift.Add('dune command not resolvable on PATH') }
if ($duneCommands.Count -gt 1) { $script:Drift.Add("PATH resolves $($duneCommands.Count) dune commands") }
if ($scriptsDir -and -not $scriptsOnPath) { $script:Drift.Add('user Scripts directory is not on PATH') }
if ($installedSmoke -and $installedSmoke.exit -ne 0) { $script:Drift.Add('installed Core smoke test failed') }
if ($remote.Evidence -eq 'VALID' -and $remote.Head -and $localMain -and $remote.Head -ne $localMain) {
    $script:Drift.Add('peer HEAD differs from local main')
}
if ($remote.Evidence -eq 'INVALID') { $script:Drift.Add("peer response invalid: $($remote.Problems -join '; ')") }

# ---------- deep: policy compat per registered project, read-only, validated ----------
$deepInfo = $null
if ($Deep) {
    $deepInfo = [System.Collections.Generic.List[object]]::new()
    $savedPath = $env:PYTHONPATH
    try {
        $env:PYTHONPATH = Join-Path $RepoRoot 'src'
        foreach ($proj in $registered.Keys) {
            $expectedSha = $registered[$proj]
            $row = [ordered]@{ project = $proj; registered = $true; status = $null; reason = $null; exit = $null
                               writes = $null; approvalGranted = $null; expectedCoreSha = $expectedSha; listedCore = $null }
            if (-not $python) { $row.status = 'NOT-RUN'; $row.reason = 'python not found'; $deepInfo.Add([pscustomobject]$row); continue }
            if (-not (Test-Path -LiteralPath $proj -PathType Container)) { $row.status = 'NOT-RUN'; $row.reason = 'project folder missing'; $deepInfo.Add([pscustomobject]$row); continue }
            $raw = & $python -X utf8 -m dune_hooks.cli policy compat --home $DuneHome --project $proj 2>$null
            $row.exit = $LASTEXITCODE
            if ($row.exit -ne 0) { $row.status = 'EXIT-NONZERO'; $row.reason = "policy compat exit $($row.exit)"; $deepInfo.Add([pscustomobject]$row); continue }
            try { $parsed = (@($raw) -join "`n") | ConvertFrom-Json } catch { $parsed = $null }
            if ($null -eq $parsed -or $parsed -isnot [System.Management.Automation.PSCustomObject]) {
                $row.status = 'PARSE-FAILED'; $row.reason = 'output is not a JSON object'; $deepInfo.Add([pscustomobject]$row); continue
            }
            $row.writes = $parsed.writes
            $row.approvalGranted = $parsed.approvalGranted
            $cores = @($parsed.installedCores)
            if ($parsed.writes -ne 'none' -or $parsed.approvalGranted -ne $false -or $parsed.PSObject.Properties.Name -notcontains 'installedCores') {
                $row.status = 'CONTRACT-VIOLATION'; $row.reason = 'writes/approvalGranted/installedCores not as required'
                $deepInfo.Add([pscustomobject]$row); continue
            }
            $match = $cores | Where-Object { $_.sha256 -eq $expectedSha } | Select-Object -First 1
            if (-not $match) { $row.status = 'CORE-NOT-LISTED'; $row.reason = 'registered Core not listed by compat'; $deepInfo.Add([pscustomobject]$row); continue }
            $row.listedCore = [pscustomobject]@{ integrity = $match.integrity; predictedApproval = $match.predictedApproval; sha256 = $match.sha256 }
            if ($match.integrity -ne 'verified') { $row.status = 'CORE-MISMATCH'; $row.reason = "integrity $($match.integrity)"; $deepInfo.Add([pscustomobject]$row); continue }
            $row.status = 'PASS'; $row.reason = 'exit 0, JSON valid, writes=none, approvalGranted=false, registered Core verified'
            $deepInfo.Add([pscustomobject]$row)
        }
        if (-not ($registered.Keys | Where-Object { $_ -ieq $RepoRoot })) {
            $deepInfo.Add([pscustomobject][ordered]@{ project = $RepoRoot; registered = $false; status = 'UNREGISTERED'
                reason = 'repository root has no installation entry (informational)' })
        }
    } finally { $env:PYTHONPATH = $savedPath }
    foreach ($row in $deepInfo) {
        if ($row.registered -and $row.status -ne 'PASS') { $script:Drift.Add("policy compat $($row.status) for $($row.project)") }
    }
}

$verdict = if ($ownership -in @('INVALID-EVIDENCE', 'HELD-BY-OTHER')) { 'BLOCKED' }
           elseif ($script:Drift.Count -gt 0) { 'DRIFT' }
           else { 'OK' }
$exit = switch ($verdict) { 'BLOCKED' { 3 } 'DRIFT' { 2 } default { 0 } }

$result = [ordered]@{
    schema    = 'dune-cross-machine-check/3'
    machine   = $Machine
    refs      = [ordered]@{
        branch        = $branch
        head          = $head
        localMain     = $localMain
        originMain    = if ($originMain) { $originMain } else { 'NOT FOUND (no fetch performed)' }
        worktreeDirty = $dirtyLines.Count
        worktreeCore  = $worktreeCoreSha
        mainCore      = $mainCoreSha
    }
    installed = @($installed)
    smoke     = $installedSmoke
    path      = [ordered]@{ python = $python; duneCommands = $duneCommands; userScripts = $scriptsDir; scriptsOnPath = $scriptsOnPath }
    lease     = [ordered]@{
        decision        = $ownership
        local           = $localLease
        remote          = $remote.Lease
        remoteEvidence  = $remote.Evidence
        eligibleForWrite = $false
        source          = 'observation only: no code maintains deploy-lease.json; it never grants eligibility'
    }
    remote    = [ordered]@{ state = $remote.State; evidence = $remote.Evidence; head = $remote.Head; problems = @($remote.Problems) }
    deep      = if ($deepInfo) { @($deepInfo) } else { $null }
    drift     = @($script:Drift)
    verdict   = $verdict
    exitCode  = $exit
}

if ($Json) {
    $result | ConvertTo-Json -Depth 8
} else {
    $short = { param($s) if ($s) { $s.Substring(0, [Math]::Min(12, $s.Length)) } else { 'none' } }
    "Dune cross-machine check [$Machine] verdict=$verdict exit=$exit"
    "  refs: branch=$branch head=$(& $short $head) localMain=$(& $short $localMain) originMain=$(& $short $originMain) dirty=$($dirtyLines.Count)"
    "  path: dune on PATH=$($duneCommands.Count)  scripts on PATH=$scriptsOnPath"
    "  lease (observation, not eligibility): $ownership (local=$localLease, remote=$($remote.Lease))"
    "  remote: $($remote.State) evidence=$($remote.Evidence)"
    if ($script:Drift.Count) { '  drift:'; $script:Drift | ForEach-Object { "    - $_" } }
}
exit $exit
