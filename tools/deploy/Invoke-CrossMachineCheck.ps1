#Requires -Version 7.0
<#
.SYNOPSIS
Read-only cross-machine Dune deployment check. See CROSS-MACHINE-DEPLOYMENT-SOP.md.

.DESCRIPTION
Writes nothing. It reads: the working tree, local main, origin/main (existing ref only, no fetch),
installation.json, installed Core files (hash-verified before any execution), PATH resolution,
the lease record on this machine, and, when -RemoteAlias is given, the peer over SSH.
Lease writes are out of scope for this script; they belong to a separate, authorized change.

Lease states:
  ABSENT          local record does not exist (never acquired here)
  RELEASED        record present and released
  HELD:<name>     record present and held
  UNREADABLE      record present but not parseable
  INCOMPLETE      peer answered but the response was truncated (never read as ABSENT)
  UNREACHABLE     peer did not answer (never read as released)
  NOT-CONFIGURED  no -RemoteAlias given

Decision (Get-LeaseDecision):
  HELD-BY-OTHER / UNREADABLE  -> BLOCKED (exit 3)
  HELD-BY-THIS                -> may continue
  FREE                        -> both sides readable and released/absent
  UNVERIFIED                  -> cannot prove state (peer offline, unset or incomplete); not blocking here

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

# Byte-exact SHA-256 of a Git object (text-mode capture would alter CRLF and encodings).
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
    $bytes = $ms.ToArray()
    [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes)).ToLowerInvariant()
}

# Pure decision over two lease states. Testable without SSH.
function Get-LeaseDecision([string]$Self, [string]$Local, [string]$Remote) {
    foreach ($s in @($Local, $Remote)) {
        if ($s -like 'HELD:*' -and $s.Substring(5) -ne $Self) { return 'HELD-BY-OTHER' }
    }
    foreach ($s in @($Local, $Remote)) {
        if ($s -eq 'UNREADABLE') { return 'UNREADABLE' }
    }
    if ($Local -eq "HELD:$Self" -or $Remote -eq "HELD:$Self") { return 'HELD-BY-THIS' }
    if ($Local -in @('ABSENT', 'RELEASED') -and $Remote -in @('ABSENT', 'RELEASED')) { return 'FREE' }
    return 'UNVERIFIED'
}

function ConvertTo-LeaseState([string]$Text) {
    try {
        $o = $Text | ConvertFrom-Json
        if ($o.released -eq $true) { return 'RELEASED' }
        if ($o.holder -is [string] -and $o.holder) { return "HELD:$($o.holder)" }
        return 'UNREADABLE'
    } catch { return 'UNREADABLE' }
}

function Read-LocalLease([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return 'ABSENT' }
    if (Test-Path -LiteralPath $Path -PathType Container) { return 'UNREADABLE' }
    try { return ConvertTo-LeaseState ((Get-Content -LiteralPath $Path -Raw)) } catch { return 'UNREADABLE' }
}

# The remote command prints: HEAD line, '---LEASE---', lease body or '__ABSENT__', then '---END---'.
# Anything missing that end marker is INCOMPLETE, never ABSENT.
function Read-RemoteState {
    if (-not $RemoteAlias) {
        return [pscustomobject]@{ State = 'NOT-CONFIGURED'; Head = $null; Lease = 'NOT-CONFIGURED' }
    }
    $remoteCmd = "git -C $RemoteRepo rev-parse HEAD 2>/dev/null; echo '---LEASE---'; " +
        "if [ -f $RemoteLeasePath ]; then cat $RemoteLeasePath; else echo '__ABSENT__'; fi; echo '$EndMarker'"
    try {
        $lines = @(& ssh -o BatchMode=yes -o "ConnectTimeout=$RemoteTimeoutSeconds" -- $RemoteAlias $remoteCmd 2>$null)
        if ($LASTEXITCODE -ne 0) { throw 'ssh failed' }
    } catch {
        return [pscustomobject]@{ State = 'UNREACHABLE'; Head = $null; Lease = 'UNREACHABLE' }
    }
    $lines = @($lines | ForEach-Object { "$_".TrimEnd() })
    $endAt = [array]::LastIndexOf($lines, $EndMarker)
    $sepAt = [array]::IndexOf($lines, '---LEASE---')
    if ($endAt -lt 0 -or $sepAt -lt 1) {
        return [pscustomobject]@{ State = 'INCOMPLETE'; Head = $null; Lease = 'INCOMPLETE' }
    }
    $head = $lines[0].Trim()
    if ($head -notmatch '^[0-9a-f]{40}$') { $head = $null }
    $body = if ($endAt -gt ($sepAt + 1)) { (@($lines[($sepAt + 1)..($endAt - 1)]) -join "`n").Trim() } else { '' }
    $lease = if ($body -eq '__ABSENT__') { 'ABSENT' } elseif ($body -eq '') { 'INCOMPLETE' } else { ConvertTo-LeaseState $body }
    [pscustomobject]@{ State = 'OK'; Head = $head; Lease = $lease }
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
$projects = [System.Collections.Generic.List[string]]::new()
$installationJson = Join-Path $DuneHome 'installation.json'
if (Test-Path -LiteralPath $installationJson -PathType Leaf) {
    try {
        $manifest = Get-Content -LiteralPath $installationJson -Raw | ConvertFrom-Json
    } catch { $manifest = $null; $script:Drift.Add('installation.json unparseable') }
    if ($manifest) {
        $entries = @()
        if ($manifest.agents) { $entries += @($manifest.agents.PSObject.Properties.Value) }
        if ($manifest.claudeProjects) {
            foreach ($prop in $manifest.claudeProjects.PSObject.Properties) {
                $projects.Add($prop.Name); $entries += $prop.Value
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

# Smoke only executes Cores whose bytes match their release folder name.
$installedSmoke = $null
$verified = @($installed | Where-Object { $_.intact })
if ($verified.Count -gt 0 -and $python) {
    $smokeOut = & $python -I -X utf8 $verified[0].core --version 2>$null
    $installedSmoke = [pscustomobject]@{ exit = $LASTEXITCODE; version = (@($smokeOut) -join '').Trim(); core = $verified[0].folderSha }
}

$remote = Read-RemoteState
$localLease = Read-LocalLease $LeasePath
$decision = Get-LeaseDecision $Machine $localLease $remote.Lease

# ---------- drift: one line per distinct reason ----------
if ($dirtyLines.Count -gt 0) { $script:Drift.Add("worktree dirty: $($dirtyLines.Count) path(s)") }
if (-not $localMain) { $script:Drift.Add('local main ref not found') }
elseif ($head -ne $localMain) { $script:Drift.Add("HEAD ${head} differs from local main") }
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
if ($remote.State -eq 'OK' -and $remote.Head -and $localMain -and $remote.Head -ne $localMain) {
    $script:Drift.Add('peer HEAD differs from local main')
}
if ($remote.State -eq 'INCOMPLETE') { $script:Drift.Add('peer response incomplete (not read as ABSENT)') }

# ---------- deep: compat per registered project (the CLI reports only the project it is given) ----------
$deepInfo = $null
if ($Deep -and $python) {
    $savedPath = $env:PYTHONPATH
    $perProject = [System.Collections.Generic.List[object]]::new()
    try {
        $env:PYTHONPATH = Join-Path $RepoRoot 'src'
        foreach ($proj in $projects) {
            if (-not (Test-Path -LiteralPath $proj -PathType Container)) {
                $perProject.Add([pscustomobject]@{ project = $proj; status = 'project folder missing' }); continue
            }
            $raw = & $python -X utf8 -m dune_hooks.cli policy compat --home $DuneHome --project $proj 2>$null
            $exit = $LASTEXITCODE
            try { $parsed = (@($raw) -join "`n") | ConvertFrom-Json } catch { $parsed = $null }
            # Assign collections to variables first: an if-expression would unroll a one-item array.
            $cores = [System.Collections.Generic.List[object]]::new()
            if ($parsed) {
                foreach ($c in @($parsed.installedCores)) {
                    $cores.Add([pscustomobject]@{ integrity = $c.integrity; predictedApproval = $c.predictedApproval })
                }
            }
            $perProject.Add([pscustomobject]@{
                project         = $proj
                exit            = $exit
                writes          = $(if ($parsed) { $parsed.writes } else { $null })
                approvalGranted = $(if ($parsed) { $parsed.approvalGranted } else { $null })
                installedCores  = $cores.ToArray()
            })
        }
    } finally { $env:PYTHONPATH = $savedPath }
    $deepInfo = @($perProject)
    $bad = @($perProject | Where-Object { $_.exit -ne 0 })
    if ($bad.Count -gt 0) { $script:Drift.Add("policy compat failed for $($bad.Count) project(s)") }
}

$verdict = if ($decision -in @('HELD-BY-OTHER', 'UNREADABLE')) { 'BLOCKED' }
           elseif ($script:Drift.Count -gt 0) { 'DRIFT' }
           else { 'OK' }
$exit = switch ($verdict) { 'BLOCKED' { 3 } 'DRIFT' { 2 } default { 0 } }

$result = [ordered]@{
    schema    = 'dune-cross-machine-check/2'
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
    lease     = [ordered]@{ decision = $decision; local = $localLease; remote = $remote.Lease; remoteState = $remote.State }
    remote    = [ordered]@{ state = $remote.State; head = $remote.Head }
    deep      = $deepInfo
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
    "  lease (read-only): $decision (local=$localLease, remote=$($remote.Lease))"
    "  remote: $($remote.State)"
    if ($script:Drift.Count) { '  drift:'; $script:Drift | ForEach-Object { "    - $_" } }
}
exit $exit
