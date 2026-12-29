#Requires -Version 7.0
<#
.SYNOPSIS
Read-only cross-machine Dune deployment check. See CROSS-MACHINE-DEPLOYMENT-SOP.md.

.DESCRIPTION
Measures, and never changes: the working tree, local main, origin/main (existing ref only, no fetch),
installation.json, installed Core files, PATH resolution, the local lease observation file, the peer over SSH
when -RemoteAlias is given, and (with -Deep) the policy compatibility of each registered Claude project.

Trust (Track A):
  * Code that runs comes from refs/heads/main, exported with `git archive` (no working tree, no cache).
    The export runs under `python -I -B` with the working directory outside the repository.
  * An installed Core is executed (smoke test) only when it lies under <DuneHome>\releases, its bytes match its
    folder name, and its bytes equal refs/heads/main:src/dune_hooks/core.py. Anything else is not executed.
  * A registered project is PASS only when the Core's own compatibility reports predictedApproval = current.

Read-only boundary (Track B): protected scopes are snapshotted by content hash before and after the check.
Any change is reported and blocks. Git runs with --no-optional-locks and core.fsmonitor=false; Python runs with -B.

Remote evidence (Track C): VALID or INVALID. The peer command runs under an overall time limit; the process
tree is terminated when that limit passes. Invalid evidence never counts as success.

Lease observation: no code in this repository or in the Dune Core maintains deploy-lease.json. Nothing writes it.
`lease.eligibleForWrite` is always false.

Exit codes: 0 OK, 2 DRIFT, 3 BLOCKED, 4 usage error. An unreadable Dune home ends the script with exit 1.
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = '',
    [string]$DuneHome = '',
    [string]$Machine = $env:COMPUTERNAME,
    [string]$RemoteAlias = '',
    [string]$RemoteRepo = '~/Dune-Agent-Hooks',
    [string]$RemoteLeasePath = '~/.dune-hooks/deploy-lease.json',
    [ValidateRange(1, 60)][int]$RemoteTimeoutSeconds = 8,
    [ValidateRange(1, 300)][int]$ProbeTimeoutSeconds = 30,
    [string]$SshExecutable = 'ssh',
    [string[]]$SshPrefixArguments = @(),
    [switch]$Deep,
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$script:Drift = [System.Collections.Generic.List[string]]::new()
$EndMarker = '---END---'
$LeaseMarker = '---LEASE---'

function Exit-Usage([string]$Message) {
    [Console]::Error.WriteLine("usage: $Message")
    exit 4
}

if (-not $IsWindows) { Exit-Usage 'supported on Windows PowerShell 7 only (SOP section 0)' }

# Environment-dependent values are resolved only after the platform gate. Off Windows $env:USERPROFILE and
# $env:COMPUTERNAME are null, and Join-Path / Resolve-Path would fail first (exit 1 instead of the usage exit 4).
if (-not $RepoRoot) { $RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
if (-not $DuneHome) { $DuneHome = Join-Path $env:USERPROFILE '.dune-hooks' }
$DuneHome = $DuneHome.TrimEnd('\')
$LeasePath = Join-Path $DuneHome 'deploy-lease.json'

# Values reach a remote shell command, so only a conservative character set is accepted. \z, not $: $ also matches
# before a trailing newline in .NET (R-06).
if ($RemoteAlias -and $RemoteAlias -cnotmatch '^[A-Za-z0-9._-]{1,64}\z') { Exit-Usage '-RemoteAlias must match [A-Za-z0-9._-]' }
foreach ($p in @(@('RemoteRepo', $RemoteRepo), @('RemoteLeasePath', $RemoteLeasePath))) {
    if ($p[1] -cnotmatch '^~?/?[A-Za-z0-9._/-]+\z' -or $p[1] -match '\.\.') {
        Exit-Usage "-$($p[0]) must be a simple path of [A-Za-z0-9._/-] (no spaces, no '..')"
    }
}

function Get-Sha256Hex([string]$Path) {
    if (-not $Path -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

# Resolve once. Never pass a bare executable name to CreateProcess on Windows.
function Resolve-CheckTool([string]$Name, [switch]$Optional, [switch]$ExplicitPath) {
    $repo = [IO.Path]::GetFullPath($RepoRoot).TrimEnd('\') + '\'
    $roots = @($PWD.Path, [Environment]::CurrentDirectory)
    $fallback = $null
    # Inspect absolute PATH entries only. No implicit current-directory or PATHEXT lookup.
    $paths = if ($ExplicitPath) { $Name } else {
        foreach ($item in ($env:PATH -split ';')) {
            $dir = $item.Trim('"')
            if ([IO.Path]::IsPathFullyQualified($dir)) { [IO.Path]::Combine($dir, $Name) }
        }
    }
    foreach ($candidate in $paths) {
        if (-not [IO.Path]::IsPathFullyQualified($candidate) -or [IO.Path]::GetExtension($candidate) -ne '.exe') { continue }
        try {
            $path = [IO.Path]::GetFullPath($candidate)
            if ([IO.Path]::GetDirectoryName($path) -in $roots -or
                $path.StartsWith($repo, [StringComparison]::OrdinalIgnoreCase)) { continue }
            if (-not [IO.File]::Exists($path)) { continue }
            # Do not accept an alias that could lead back into the measured tree.
            $part = $path
            while ($part -and -not ([IO.File]::GetAttributes($part) -band [IO.FileAttributes]::ReparsePoint)) {
                $part = [IO.Path]::GetDirectoryName($part)
            }
            if ($part) { continue }
            if ($Name -ne 'tar.exe' -or $path -eq [IO.Path]::Combine([Environment]::SystemDirectory, 'tar.exe')) {
                return $path
            }
            if (-not $fallback) { $fallback = $path }
        } catch { continue }
    }
    if ($fallback) { return $fallback }
    if (-not $Optional) { throw "Required application $Name not found outside the repository and current directory" }
}

try {
    $gitExe = Resolve-CheckTool 'git.exe'
    $tarExe = if ($Deep) { Resolve-CheckTool 'tar.exe' }
} catch {
    $problem = $_.Exception.Message
    [Console]::Error.WriteLine($problem)
    if ($Json) {
        [ordered]@{
            schema = 'dune-cross-machine-check/4'
            machine = $Machine
            verdict = 'BLOCKED'
            exitCode = 3
            toolError = $problem
            drift = @($problem)
            remote = @{ state = 'NOT-RUN'; evidence = 'NOT-RUN' }
            lease = @{ decision = 'UNVERIFIED'; eligibleForWrite = $false }
            readOnlyBoundary = @{ unchanged = $null; filesMeasured = 0 }
            deep = @()
        } | ConvertTo-Json -Depth 4
    }
    exit 3
}

function Set-LocalGitEnvironment($ProcessInfo) {
    $ProcessInfo.Environment['GIT_NO_LAZY_FETCH'] = '1'
    $ProcessInfo.Environment['GIT_ALLOW_PROTOCOL'] = ''
    $ProcessInfo.Environment['GIT_TERMINAL_PROMPT'] = '0'
}

# One external process with an overall limit. On timeout the whole process tree is terminated (R-02). Arguments are
# passed as an argument list, never through a shell.
function Invoke-Bounded {
    param(
        [Parameter(Mandatory)][string]$FilePath,
        [string[]]$Arguments = @(),
        [int]$TimeoutSeconds = 30,
        [string]$StandardInput = $null,
        [string]$WorkingDirectory = ''
    )
    $psi = [System.Diagnostics.ProcessStartInfo]::new($FilePath)
    if ($FilePath -eq $gitExe) { Set-LocalGitEnvironment $psi }
    foreach ($a in @($Arguments)) { $psi.ArgumentList.Add([string]$a) }
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.RedirectStandardInput = ($null -ne $StandardInput)
    if ($WorkingDirectory) { $psi.WorkingDirectory = $WorkingDirectory }
    $proc = [System.Diagnostics.Process]::Start($psi)
    $outTask = $proc.StandardOutput.ReadToEndAsync()
    $errTask = $proc.StandardError.ReadToEndAsync()
    if ($null -ne $StandardInput) {
        try { $proc.StandardInput.Write($StandardInput); $proc.StandardInput.Close() } catch { }
    }
    $timedOut = -not $proc.WaitForExit($TimeoutSeconds * 1000)
    if ($timedOut) {
        try { $proc.Kill($true) } catch { }
        [void]$proc.WaitForExit(5000)
    }
    $stdout = if ($outTask.Wait(5000)) { $outTask.Result } else { '' }
    $stderr = if ($errTask.Wait(5000)) { $errTask.Result } else { '' }
    [pscustomobject]@{
        ExitCode = $(if ($timedOut) { -1 } else { $proc.ExitCode })
        TimedOut = $timedOut
        Stdout   = $stdout
        Stderr   = $stderr
    }
}

# Git runs read-only: no optional index or stat locks, and no repository fsmonitor program (B-05, RO-02).
function Invoke-Git([string[]]$GitArguments) {
    $all = @('--no-optional-locks', '--no-replace-objects', '-c', 'core.fsmonitor=false', '-C', $RepoRoot) + $GitArguments
    try { $r = Invoke-Bounded -FilePath $gitExe -Arguments $all -TimeoutSeconds $ProbeTimeoutSeconds }
    catch { return [pscustomobject]@{ Code = -2; Text = ''; TimedOut = $false } }
    [pscustomobject]@{ Code = $r.ExitCode; Text = $r.Stdout.Trim(); TimedOut = $r.TimedOut }
}

# Byte-exact SHA-256 of a Git blob (text capture would alter CRLF and encodings).
function Get-GitBlobSha256([string]$Spec) {
    $psi = [System.Diagnostics.ProcessStartInfo]::new($gitExe)
    Set-LocalGitEnvironment $psi
    foreach ($a in @('--no-optional-locks', '--no-replace-objects', '-c', 'core.fsmonitor=false', '-C', $RepoRoot, 'show', $Spec)) { $psi.ArgumentList.Add($a) }
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $proc = [System.Diagnostics.Process]::Start($psi)
    $errTask = $proc.StandardError.ReadToEndAsync()
    $ms = [System.IO.MemoryStream]::new()
    $copy = $proc.StandardOutput.BaseStream.CopyToAsync($ms)
    if (-not $proc.WaitForExit($ProbeTimeoutSeconds * 1000)) {
        try { $proc.Kill($true) } catch { }
        return $null
    }
    [void]$copy.Wait(5000)
    [void]$errTask.Wait(5000)
    if ($proc.ExitCode -ne 0) { return $null }
    [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($ms.ToArray())).ToLowerInvariant()
}

# Exports refs/heads/main:src into a temporary folder. Nothing from the working tree is used.
function Export-TrustedSource([string]$WorkRoot) {
    $tar = Join-Path $WorkRoot 'src.tar'
    $archive = Invoke-Git @('archive', '--format=tar', '-o', $tar, 'refs/heads/main', 'src')
    if ($archive.Code -ne 0 -or -not (Test-Path -LiteralPath $tar -PathType Leaf)) { return $null }
    try { $extract = Invoke-Bounded -FilePath $tarExe -Arguments @('-xf', $tar, '-C', $WorkRoot) -TimeoutSeconds $ProbeTimeoutSeconds }
    catch { return $null }
    if ($extract.ExitCode -ne 0) { return $null }
    $src = Join-Path $WorkRoot 'src'
    if (Test-Path -LiteralPath (Join-Path $src 'dune_hooks\cli.py') -PathType Leaf) { return $src }
    $null
}

# One lease observation: a single JSON object with exactly one of holder (a valid name) or released (the boolean true).
function ConvertTo-LeaseState([string]$Text) {
    # A JSON array is never a lease: PowerShell would unroll a one-element array into its element (L-01).
    if ($Text.TrimStart().StartsWith('[')) { return 'INVALID-LEASE' }
    try { $o = ConvertFrom-Json -InputObject $Text -ErrorAction Stop } catch { return 'INVALID-LEASE' }
    if ($o -isnot [System.Management.Automation.PSCustomObject]) { return 'INVALID-LEASE' }
    $names = @($o.PSObject.Properties.Name)
    $hasHolder = $names -contains 'holder'
    $hasReleased = $names -contains 'released'
    if ($hasHolder -eq $hasReleased) { return 'INVALID-LEASE' }
    if ($hasReleased) { return $(if ($o.released -is [bool] -and $o.released) { 'RELEASED' } else { 'INVALID-LEASE' }) }
    if ($o.holder -is [string] -and $o.holder -cmatch '^[A-Za-z0-9._-]{1,64}\z') { return "HELD:$($o.holder)" }
    'INVALID-LEASE'
}

function Read-LocalLease([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return 'ABSENT' }
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer -or $item.LinkType -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { return 'NOT-REGULAR' }
    try { return ConvertTo-LeaseState (Get-Content -LiteralPath $Path -Raw -ErrorAction Stop) } catch { return 'READ-FAILED' }
}

# Peer command. Every branch prints a marker or the lease content. `cat` is followed by an echo only on success, so a
# lease without a trailing newline stays one valid line (R-05). The lease directory is checked before the file (R-03).
$RemoteCommandTemplate = 'git -C __REPO__ rev-parse HEAD 2>/dev/null || echo __HEAD-FAILED__; echo ''---LEASE---''; ' +
    'p=__LEASE__; d=$(dirname -- "$p"); ' +
    'if [ ! -d "$d" ] || [ ! -x "$d" ]; then echo __DIR-UNAVAILABLE__; ' +
    'elif [ -L "$p" ]; then echo __NOT-REGULAR__; ' +
    'elif [ -f "$p" ]; then if cat "$p" 2>/dev/null; then echo; else echo __READ-FAILED__; fi; ' +
    'elif [ -e "$p" ]; then echo __NOT-REGULAR__; ' +
    'else echo __ABSENT__; fi; echo ''---END---'''

function New-PeerResult([string]$State, [string]$Evidence, [string]$Lease, [string[]]$Problems = @(), $Head = $null) {
    [pscustomobject]@{ State = $State; Evidence = $Evidence; Head = $Head; Lease = $Lease; Problems = @($Problems) }
}

function Read-RemoteState {
    if (-not $RemoteAlias) { return New-PeerResult 'UNCONFIGURED' 'NOT-RUN' 'UNCONFIGURED' }
    $sshPath = if ($SshExecutable -in @('ssh', 'ssh.exe')) {
        Resolve-CheckTool 'ssh.exe' -Optional
    } else {
        Resolve-CheckTool $SshExecutable -ExplicitPath -Optional
    }
    if (-not $sshPath) { return New-PeerResult 'SSH-UNAVAILABLE' 'NOT-RUN' 'UNVERIFIED' @('no eligible ssh.exe') }
    $remoteCmd = $RemoteCommandTemplate.Replace('__REPO__', $RemoteRepo).Replace('__LEASE__', $RemoteLeasePath)
    $sshArgs = @($SshPrefixArguments) + @(
        '-o', 'BatchMode=yes', '-o', "ConnectTimeout=$RemoteTimeoutSeconds", '-o', 'StrictHostKeyChecking=yes',
        '-o', 'UpdateHostKeys=no', '-o', 'ControlMaster=no', '-o', 'ControlPath=none',
        '-o', 'PermitLocalCommand=no', '-o', 'ForwardAgent=no',
        '-o', 'ServerAliveInterval=2', '-o', 'ServerAliveCountMax=2',
        '--', $RemoteAlias, $remoteCmd)
    try { $r = Invoke-Bounded -FilePath $sshPath -Arguments $sshArgs -TimeoutSeconds $RemoteTimeoutSeconds }
    catch { return New-PeerResult 'SSH-UNAVAILABLE' 'NOT-RUN' 'UNVERIFIED' @("ssh could not be started: $($_.Exception.Message)") }
    if ($r.TimedOut) { return New-PeerResult 'TIMED-OUT' 'NOT-RUN' 'UNREACHABLE' @("no complete reply within $RemoteTimeoutSeconds s; process tree terminated") }
    $stdoutText = $r.Stdout.TrimEnd()
    if ($r.ExitCode -ne 0) {
        if ($stdoutText -ne '') { return New-PeerResult 'INVALID-RESPONSE' 'INVALID' 'INVALID-RESPONSE' @("ssh exited $($r.ExitCode) after output") }
        if ($r.ExitCode -eq 255 -and $r.Stderr -notmatch 'Permission denied|Host key verification failed|REMOTE HOST IDENTIFICATION HAS CHANGED') {
            return New-PeerResult 'UNREACHABLE' 'NOT-RUN' 'UNREACHABLE'
        }
        return New-PeerResult 'SSH-REFUSED' 'INVALID' 'INVALID-RESPONSE' @("ssh exited $($r.ExitCode): $(($r.Stderr -split "`n")[0].Trim())")
    }
    if ($stdoutText -eq '') { return New-PeerResult 'INVALID-RESPONSE' 'INVALID' 'INVALID-RESPONSE' @('empty reply') }
    $lines = @($stdoutText -split "`r?`n" | ForEach-Object { $_.TrimEnd() })
    $problems = [System.Collections.Generic.List[string]]::new()
    $leaseAt = @($lines | Where-Object { $_ -ceq $LeaseMarker }).Count
    $endAt = @($lines | Where-Object { $_ -ceq $EndMarker }).Count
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
    # R-01: the HEAD is checked whether or not it is blank.
    $head = $null
    if ($pre.Count -eq 1) {
        $candidate = $pre[0].Trim()
        if ($candidate -cmatch '^[0-9a-f]{40}\z') { $head = $candidate } else { $problems.Add('HEAD is not a 40-character lowercase SHA') }
    }
    if ($lines -contains '__HEAD-FAILED__') { $problems.Add('peer git rev-parse failed') }
    $body = @()
    if ($li -ge 0 -and $ei -gt ($li + 1)) { $body = @($lines[($li + 1)..($ei - 1)]) }
    $bodyText = ($body -join "`n").Trim()
    $lease = 'INVALID-LEASE'
    if ($body.Count -eq 0 -or $bodyText -eq '') { $problems.Add('lease body empty') }
    elseif ($body.Count -eq 1 -and $bodyText -ceq '__ABSENT__') { $lease = 'ABSENT' }
    elseif ($body.Count -eq 1 -and $bodyText -ceq '__NOT-REGULAR__') { $lease = 'NOT-REGULAR' }
    elseif ($body.Count -eq 1 -and $bodyText -ceq '__READ-FAILED__') { $lease = 'READ-FAILED' }
    elseif ($body.Count -eq 1 -and $bodyText -ceq '__DIR-UNAVAILABLE__') { $lease = 'DIR-UNAVAILABLE' }
    elseif ($bodyText -match '__') { $problems.Add('unexpected marker inside lease body') }
    else { $lease = ConvertTo-LeaseState $bodyText }
    if ($lease -in @('INVALID-LEASE', 'READ-FAILED', 'NOT-REGULAR', 'DIR-UNAVAILABLE')) { $problems.Add("peer lease observation unusable: $lease") }
    $evidence = if ($problems.Count -eq 0) { 'VALID' } else { 'INVALID' }
    $leaseOut = if ($evidence -eq 'VALID') { $lease }
                elseif ($lease -in @('INVALID-LEASE', 'READ-FAILED', 'NOT-REGULAR', 'DIR-UNAVAILABLE')) { $lease }
                else { 'INVALID-RESPONSE' }
    New-PeerResult ($(if ($evidence -eq 'VALID') { 'OK' } else { 'INVALID-RESPONSE' })) $evidence $leaseOut @($problems) $head
}

function Get-OwnershipDecision([string]$Self, [string]$Local, [string]$Remote, [string]$RemoteEvidence) {
    $observed = @($Local, $Remote)
    $unusable = @('INVALID-LEASE', 'NOT-REGULAR', 'READ-FAILED', 'DIR-UNAVAILABLE', 'INVALID-RESPONSE')
    if ($Local -in $unusable) { return 'INVALID-EVIDENCE' }
    if ($RemoteEvidence -eq 'INVALID' -or $Remote -in $unusable) { return 'INVALID-EVIDENCE' }
    if ($observed | Where-Object { $_ -like 'HELD:*' -and $_ -ne "HELD:$Self" }) { return 'HELD-BY-OTHER' }
    if ($observed -contains "HELD:$Self") { return 'HELD-BY-THIS' }
    if ($Remote -in @('UNREACHABLE', 'UNVERIFIED')) { return 'UNVERIFIED' }
    if ($Remote -eq 'UNCONFIGURED') { return 'UNCONFIGURED' }
    'NO-OWNERSHIP-SOURCE'
}

# installation.json is validated before anything is taken from it (C-03, IN-01, IN-02).
function Read-Manifest([string]$Path) {
    $out = [pscustomobject]@{ State = 'ABSENT'; Problems = [System.Collections.Generic.List[string]]::new()
                              Entries = [System.Collections.Generic.List[object]]::new() }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { $out.Problems.Add('no installation.json under DuneHome'); return $out }
    $text = $null
    try { $text = Get-Content -LiteralPath $Path -Raw -ErrorAction Stop } catch { $out.State = 'READ-FAILED'; $out.Problems.Add('installation.json could not be read'); return $out }
    $out.State = 'INVALID'
    if ($null -eq $text -or $text.Trim() -eq '') { $out.Problems.Add('installation.json is empty'); return $out }
    try { $o = ConvertFrom-Json -InputObject $text -ErrorAction Stop } catch { $out.Problems.Add('installation.json is not valid JSON'); return $out }
    if ($o -isnot [System.Management.Automation.PSCustomObject]) { $out.Problems.Add('installation.json top level is not an object'); return $out }
    $names = @($o.PSObject.Properties.Name)
    # ConvertFrom-Json returns JSON integers as Int64 in PowerShell 7; both integer types are accepted, nothing else.
    $isInteger = ($o.schemaVersion -is [int]) -or ($o.schemaVersion -is [long])
    if ($names -notcontains 'schemaVersion' -or -not $isInteger -or $o.schemaVersion -notin @(1, 2)) {
        $out.Problems.Add('schemaVersion must be the integer 1 or 2'); return $out
    }
    if ($names -notcontains 'agents' -or $o.agents -isnot [System.Management.Automation.PSCustomObject]) {
        $out.Problems.Add('agents must be an object'); return $out
    }
    if ($names -contains 'claudeProjects' -and $o.claudeProjects -isnot [System.Management.Automation.PSCustomObject]) {
        $out.Problems.Add('claudeProjects must be an object'); return $out
    }
    # Codex projects are recorded under guidance (AGENTS.md paths). -Deep does not check them (C-06): they are listed.
    if ($names -contains 'guidance' -and $o.guidance -isnot [System.Management.Automation.PSCustomObject]) {
        $out.Problems.Add('guidance must be an object'); return $out
    }
    $codexRoots = [System.Collections.Generic.List[string]]::new()
    if ($names -contains 'guidance') {
        foreach ($g in $o.guidance.PSObject.Properties.Name) {
            if ([System.IO.Path]::GetFileName($g) -ceq 'AGENTS.md') { $codexRoots.Add([System.IO.Path]::GetDirectoryName($g)) }
        }
    }
    $out | Add-Member -NotePropertyName CodexRoots -NotePropertyValue @($codexRoots) -Force
    foreach ($p in $o.agents.PSObject.Properties) {
        if ($p.Value -isnot [System.Management.Automation.PSCustomObject] -or $p.Value.core -isnot [string] -or $p.Value.core -eq '') {
            $out.Problems.Add("agent '$($p.Name)' has no string core"); continue
        }
        $out.Entries.Add([pscustomobject]@{ Scope = "global $($p.Name)"; Agent = $p.Name; Project = $null; Core = [string]$p.Value.core })
    }
    if ($names -contains 'claudeProjects') {
        foreach ($p in $o.claudeProjects.PSObject.Properties) {
            if ($p.Value -isnot [System.Management.Automation.PSCustomObject] -or $p.Value.core -isnot [string] -or $p.Value.core -eq '') {
                $out.Problems.Add("project '$($p.Name)' has no string core"); continue
            }
            $out.Entries.Add([pscustomobject]@{ Scope = "claude project $($p.Name)"; Agent = 'claude'; Project = $p.Name; Core = [string]$p.Value.core })
        }
    }
    if ($out.Problems.Count -gt 0) { return $out }
    $out.State = if ($out.Entries.Count -eq 0) { 'EMPTY' } else { 'VALID' }
    $out
}

# Protected content snapshot for the read-only boundary (B-01 to B-06). Only files are recorded.
function Get-TreeDigest([string]$Root, [string[]]$SkipPrefixes = @(), [string[]]$SkipSegments = @()) {
    $map = @{}
    if (-not $Root -or -not (Test-Path -LiteralPath $Root -PathType Container)) { return $map }
    $base = $Root.TrimEnd('\')
    foreach ($f in [System.IO.Directory]::EnumerateFiles($base, '*', [System.IO.SearchOption]::AllDirectories)) {
        $rel = $f.Substring($base.Length).TrimStart('\')
        $skip = $false
        foreach ($s in $SkipPrefixes) { if ($rel -eq $s -or $rel.StartsWith($s + '\', [StringComparison]::OrdinalIgnoreCase)) { $skip = $true; break } }
        if (-not $skip) {
            foreach ($seg in $SkipSegments) { if ($rel.Split('\') -contains $seg) { $skip = $true; break } }
        }
        if (-not $skip) { $map[$rel] = Get-Sha256Hex $f }
    }
    $map
}

function Get-FileDigest([string[]]$Paths) {
    $map = @{}
    foreach ($p in $Paths) { if (Test-Path -LiteralPath $p -PathType Leaf) { $map[$p] = Get-Sha256Hex $p } else { $map[$p] = 'absent' } }
    $map
}

function Get-ProtectedSnapshot([string[]]$ProjectRoots) {
    $snap = @{}
    foreach ($kv in (Get-TreeDigest $DuneHome).GetEnumerator()) { $snap["dune-home\$($kv.Key)"] = $kv.Value }
    # .agent-bridge is the local agent-bridge runtime database: untracked, listed in .git/info/exclude, and written by
    # the bridge process while sessions run. It is reported as an excluded runtime artifact, not measured.
    foreach ($kv in (Get-TreeDigest $RepoRoot @('.git\objects', '.agent-bridge') @('node_modules')).GetEnumerator()) { $snap["repo\$($kv.Key)"] = $kv.Value }
    foreach ($proj in $ProjectRoots) {
        foreach ($rel in @('.claude\settings.local.json', '.claude\settings.json', '.codex\hooks.json', '.dune-hook.json', 'CLAUDE.md', '.git\index', '.git\HEAD')) {
            $snap["project[$proj]\$rel"] = Get-Sha256Hex (Join-Path $proj $rel)
        }
    }
    foreach ($rel in @('.claude\settings.json', '.claude\settings.local.json', '.codex\hooks.json')) {
        $snap["profile\$rel"] = Get-Sha256Hex (Join-Path $env:USERPROFILE $rel)
    }
    $knownHosts = Join-Path $env:USERPROFILE '.ssh\known_hosts'
    $snap['ssh\known_hosts'] = Get-Sha256Hex $knownHosts
    $snap
}

function Compare-Snapshot($Before, $After) {
    $changed = [System.Collections.Generic.List[string]]::new()
    foreach ($k in (@($Before.Keys) + @($After.Keys) | Sort-Object -Unique)) {
        if ($Before[$k] -ne $After[$k]) { $changed.Add($k) }
    }
    ,@($changed)
}

# ---------------------------------------------------------------- main
$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ('dune-check-' + [guid]::NewGuid().ToString('N'))
$result = $null
$deepValue = $null
try {
    New-Item -ItemType Directory -Path $tempRoot | Out-Null

    # Manifest first: its project list defines what the read-only boundary covers.
    $manifest = Read-Manifest (Join-Path $DuneHome 'installation.json')
    if ($manifest.State -eq 'READ-FAILED') { $script:Drift.Add('installation.json could not be read') }
    $projects = @($manifest.Entries | Where-Object { $_.Project } | ForEach-Object { $_.Project })
    $before = Get-ProtectedSnapshot $projects

    # ---- read-only facts: each ref reported on its own
    $headResult = Invoke-Git @('rev-parse', 'HEAD')
    $head = if ($headResult.Code -eq 0) { $headResult.Text } else { $null }
    if (-not $head) { $script:Drift.Add("git rev-parse HEAD failed (exit $($headResult.Code))") }
    $branchResult = Invoke-Git @('rev-parse', '--abbrev-ref', 'HEAD')
    $branch = if ($branchResult.Code -eq 0) { $branchResult.Text } else { $null }
    $localMainResult = Invoke-Git @('rev-parse', '--verify', '-q', 'refs/heads/main')
    $localMain = if ($localMainResult.Code -eq 0) { $localMainResult.Text } else { $null }
    $originResult = Invoke-Git @('rev-parse', '--verify', '-q', 'refs/remotes/origin/main')
    $originMain = if ($originResult.Code -eq 0) { $originResult.Text } else { $null }
    $statusResult = Invoke-Git @('status', '--porcelain')
    $worktreeDirty = $null
    if ($statusResult.Code -eq 0) {
        $worktreeDirty = @($statusResult.Text -split "`n" | Where-Object { $_ }).Count
        if ($worktreeDirty -gt 0) { $script:Drift.Add("worktree dirty: $worktreeDirty path(s)") }
    } else {
        $script:Drift.Add("git status failed (exit $($statusResult.Code)); worktree state unknown")
    }
    $worktreeCoreSha = Get-Sha256Hex (Join-Path $RepoRoot 'src\dune_hooks\core.py')
    $mainCoreSha = if ($localMain) { Get-GitBlobSha256 'refs/heads/main:src/dune_hooks/core.py' } else { $null }

    $python = Resolve-CheckTool 'python.exe' -Optional
    if (-not $python) { $script:Drift.Add('python not found on PATH: smoke and compatibility cannot run') }
    $scriptsDir = $null
    if ($python) {
        try {
            $sd = Invoke-Bounded -FilePath $python -Arguments @('-I', '-B', '-X', 'utf8', '-c', "import os, sysconfig; print(sysconfig.get_path('scripts', os.name + '_user'))") -TimeoutSeconds $ProbeTimeoutSeconds
            if ($sd.ExitCode -eq 0) { $scriptsDir = $sd.Stdout.Trim() }
        } catch { }
    }
    $duneCommands = @(Get-Command dune -All -CommandType Application -ErrorAction SilentlyContinue | ForEach-Object Source)
    $pathEntries = @($env:PATH -split ';' | Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') })
    $scriptsOnPath = [bool]($scriptsDir -and ($pathEntries -contains $scriptsDir.TrimEnd('\')))

    # ---- installed Cores: trusted only when proven against refs/heads/main and the Dune releases folder
    $installed = [System.Collections.Generic.List[object]]::new()
    $releasesDir = Join-Path $DuneHome 'releases'
    foreach ($e in $manifest.Entries) {
        $corePath = $e.Core
        $folderSha = (Split-Path -Parent $corePath | Split-Path -Leaf).ToLowerInvariant()
        $fileSha = Get-Sha256Hex $corePath
        $underReleases = (Split-Path -Parent (Split-Path -Parent $corePath)) -ieq $releasesDir
        $intact = ($null -ne $fileSha -and $fileSha -eq $folderSha)
        $matches = ($null -ne $fileSha -and $fileSha -eq $mainCoreSha)
        $reason = if (-not $underReleases) { 'outside DuneHome releases; not executed' }
                  elseif (-not $intact) { 'bytes do not match release folder; not executed' }
                  elseif (-not $matches) { 'bytes differ from refs/heads/main; not executed (UNVERIFIED source)' }
                  else { 'proven against refs/heads/main' }
        $installed.Add([pscustomobject]@{
            scope           = $e.Scope
            agent           = $e.Agent
            project         = $e.Project
            core            = $corePath
            folderSha       = $folderSha
            fileSha         = $fileSha
            intact          = $intact
            matchesMainCore = $matches
            trustedToExecute = ($underReleases -and $intact -and $matches)
            trustReason     = $reason
            smoke           = $null
        })
    }
    if ($manifest.State -eq 'EMPTY') { $script:Drift.Add('installation.json records no installed Core') }
    if ($manifest.State -eq 'ABSENT') { $script:Drift.Add('no installation.json under DuneHome') }

    # ---- smoke: each trusted Core only, run from outside the repository with -I -B
    $smokeResults = [System.Collections.Generic.List[object]]::new()
    foreach ($i in $installed) {
        if (-not $i.trustedToExecute -or -not $python) { continue }
        try {
            $s = Invoke-Bounded -FilePath $python -Arguments @('-I', '-B', '-X', 'utf8', $i.core, '--version') -TimeoutSeconds $ProbeTimeoutSeconds -WorkingDirectory $tempRoot
            $version = $s.Stdout.Trim()
            $smoke = [pscustomobject]@{ exit = $s.ExitCode; version = $version; folderSha = $i.folderSha }
        } catch {
            $smoke = [pscustomobject]@{ exit = -2; version = ''; folderSha = $i.folderSha }
        }
        if ($smoke.exit -ne 0) { $script:Drift.Add("installed Core smoke failed: folder $($i.folderSha.Substring(0,12))") }
        elseif (-not $smoke.version) { $script:Drift.Add("installed Core smoke printed no version: folder $($i.folderSha.Substring(0,12))") }
        $i.smoke = $smoke
        $smokeResults.Add($smoke)
    }

    # ---- peer and lease observation
    $remote = Read-RemoteState
    $localLease = Read-LocalLease $LeasePath
    $ownership = Get-OwnershipDecision $Machine $localLease $remote.Lease $remote.Evidence

    # ---- drift: one line per distinct reason
    if ($localMain -and $head -and $head -ne $localMain) { $script:Drift.Add("HEAD $head differs from local main") }
    if (-not $localMain) { $script:Drift.Add('local main ref not found') }
    if (-not $originMain) { $script:Drift.Add('origin/main ref not found: comparison not run (no fetch performed)') }
    elseif ($localMain -and $localMain -ne $originMain) { $script:Drift.Add('local main differs from origin/main') }
    if ($worktreeCoreSha -and $mainCoreSha -and $worktreeCoreSha -ne $mainCoreSha) { $script:Drift.Add('worktree core.py differs from local main core.py') }
    foreach ($i in $installed) {
        if (-not $i.intact) { $script:Drift.Add("installed Core failed hash verification: folder $($i.folderSha)") }
        elseif (-not $i.matchesMainCore) { $script:Drift.Add("installed Core $($i.folderSha.Substring(0,12)) differs from local main core (pre-upgrade state; not executed)") }
    }
    if ($duneCommands.Count -eq 0 -and (Test-Path -LiteralPath $DuneHome)) { $script:Drift.Add('dune command not resolvable on PATH') }
    if ($duneCommands.Count -gt 1) { $script:Drift.Add("PATH resolves $($duneCommands.Count) dune commands") }
    foreach ($d in $duneCommands) {
        if (-not $scriptsDir -or -not $d.StartsWith($scriptsDir, [StringComparison]::OrdinalIgnoreCase)) {
            $script:Drift.Add("dune on PATH is not from the user Scripts directory: $d")
        }
    }
    if ($scriptsDir -and -not $scriptsOnPath) { $script:Drift.Add('user Scripts directory is not on PATH') }
    if ($remote.Evidence -eq 'VALID' -and $remote.Head -and $localMain -and $remote.Head -ne $localMain) {
        $script:Drift.Add('peer HEAD differs from local main')
    }
    if ($remote.Evidence -eq 'INVALID') { $script:Drift.Add("peer response invalid: $($remote.Problems -join '; ')") }
    elseif ($remote.State -in @('TIMED-OUT', 'UNREACHABLE', 'SSH-UNAVAILABLE')) { $script:Drift.Add("peer not verified: $($remote.State)") }
    if ($ownership -eq 'HELD-BY-THIS') { $script:Drift.Add('deploy lease observation names this machine: HH must confirm before any write') }

    # ---- deep: policy compatibility of each registered Claude project, from the exported trusted source
    # An if-expression would unroll a one-row array into an object (W-03), so the array is assigned explicitly.
    $deepRows = [System.Collections.Generic.List[object]]::new()
    $exported = $null
    $incompatible = $false
    if ($Deep) {
        $exported = Export-TrustedSource $tempRoot
        if (-not $exported) { $script:Drift.Add('trusted source export from refs/heads/main failed: compatibility not run') }
        $registeredProjects = @($manifest.Entries | Where-Object { $_.Project } | ForEach-Object { $_.Project })
        foreach ($proj in $registeredProjects) {
            $entry = $manifest.Entries | Where-Object { $_.Project -ceq $proj } | Select-Object -First 1
            $expectedSha = (Split-Path -Parent $entry.Core | Split-Path -Leaf).ToLowerInvariant()
            $row = [ordered]@{ project = $proj; registered = $true; status = $null; reason = $null; exit = $null
                               approvalGranted = $null; predictedApproval = $null; expectedCoreSha = $expectedSha }
            if (-not $python -or -not $exported) { $row.status = 'NOT-RUN'; $row.reason = 'trusted source or python unavailable'; $deepRows.Add([pscustomobject]$row); continue }
            if (-not (Test-Path -LiteralPath $proj -PathType Container)) { $row.status = 'NOT-RUN'; $row.reason = 'project folder missing'; $deepRows.Add([pscustomobject]$row); continue }
            $bootstrap = 'import sys; sys.path.insert(0, sys.argv[1]); from dune_hooks import cli, core; core.GIT_EXECUTABLE = sys.argv[2]; sys.argv = ["dune"] + sys.argv[3:]; sys.exit(cli.main(sys.argv[1:]))'
            try {
                $c = Invoke-Bounded -FilePath $python -Arguments @('-I', '-B', '-X', 'utf8', '-c', $bootstrap, $exported, $gitExe, 'policy', 'compat', '--home', $DuneHome, '--project', $proj) -TimeoutSeconds $ProbeTimeoutSeconds -WorkingDirectory $tempRoot
            } catch { $row.status = 'NOT-RUN'; $row.reason = 'python could not be started'; $deepRows.Add([pscustomobject]$row); continue }
            $row.exit = $c.ExitCode
            if ($c.TimedOut) { $row.status = 'NOT-RUN'; $row.reason = 'policy compat timed out'; $deepRows.Add([pscustomobject]$row); continue }
            if ($c.ExitCode -ne 0) { $row.status = 'EXIT-NONZERO'; $row.reason = "policy compat exit $($c.ExitCode)"; $deepRows.Add([pscustomobject]$row); continue }
            $parsed = $null
            try { $parsed = ConvertFrom-Json -InputObject $c.Stdout -ErrorAction Stop } catch { $parsed = $null }
            if ($parsed -isnot [System.Management.Automation.PSCustomObject]) {
                $row.status = 'PARSE-FAILED'; $row.reason = 'output is not a JSON object'; $deepRows.Add([pscustomobject]$row); continue
            }
            $names = @($parsed.PSObject.Properties.Name)
            $row.approvalGranted = $parsed.approvalGranted
            if ($parsed.writes -cne 'none' -or $parsed.approvalGranted -isnot [bool] -or $parsed.approvalGranted -ne $false -or
                $names -notcontains 'installedCores' -or $parsed.installedCores -isnot [System.Array]) {
                $row.status = 'CONTRACT-VIOLATION'; $row.reason = 'writes, approvalGranted or installedCores not as required'
                $deepRows.Add([pscustomobject]$row); continue
            }
            $match = @($parsed.installedCores) | Where-Object { $_.scope -ceq "claude project $proj" -and $_.sha256 -ceq $expectedSha } | Select-Object -First 1
            if (-not $match) { $row.status = 'CORE-NOT-LISTED'; $row.reason = 'registered Core not listed for this project'; $deepRows.Add([pscustomobject]$row); continue }
            $row.predictedApproval = $match.predictedApproval
            if ($match.integrity -cne 'verified') { $row.status = 'CORE-MISMATCH'; $row.reason = "integrity $($match.integrity)"; $deepRows.Add([pscustomobject]$row); continue }
            $pred = [string]$match.predictedApproval
            if ($pred -ceq 'current') {
                $row.status = 'PASS'; $row.reason = 'exit 0, JSON valid, writes=none, approvalGranted=false, registered Core verified, approval current'
            } elseif ($pred -cin @('missing', 'stale')) {
                $row.status = 'REAPPROVAL-REQUIRED'; $row.reason = "predictedApproval ${pred}: a human approval is needed after the Core changes"
            } elseif ($pred.StartsWith('incompatible', [StringComparison]::Ordinal)) {
                $row.status = 'INCOMPATIBLE'; $row.reason = $pred; $incompatible = $true
            } else {
                $row.status = 'UNVERIFIED'; $row.reason = "predictedApproval $pred"
            }
            $deepRows.Add([pscustomobject]$row)
        }
        foreach ($codexRoot in @($manifest.CodexRoots)) {
            $deepRows.Add([pscustomobject][ordered]@{ project = $codexRoot; registered = $true; agent = 'codex'; status = 'NOT-COVERED'
                reason = 'Codex projects are outside -Deep coverage (Claude-only); check with dune policy inspect' })
        }
        if (-not ($registeredProjects | Where-Object { $_ -ieq $RepoRoot })) {
            $deepRows.Add([pscustomobject][ordered]@{ project = $RepoRoot; registered = $false; status = 'UNREGISTERED'
                reason = 'repository root has no installation entry (informational)' })
        }
        foreach ($row in $deepRows) {
            if ($row.registered -and $row.status -ne 'PASS') { $script:Drift.Add("policy compat $($row.status) for $($row.project): $($row.reason)") }
        }
    }

    if ($Deep) { $deepValue = [object[]]$deepRows.ToArray() }
    $after = Get-ProtectedSnapshot $projects
    $changed = Compare-Snapshot $before $after
    if ($changed.Count -gt 0) { $script:Drift.Add("read-only boundary changed: $($changed.Count) protected path(s)") }

    $blocked = ($ownership -in @('INVALID-EVIDENCE', 'HELD-BY-OTHER')) -or
               ($manifest.State -in @('INVALID', 'READ-FAILED')) -or ($changed.Count -gt 0) -or $incompatible
    $verdict = if ($blocked) { 'BLOCKED' } elseif ($script:Drift.Count -gt 0) { 'DRIFT' } else { 'OK' }
    $exitCode = switch ($verdict) { 'BLOCKED' { 3 } 'DRIFT' { 2 } default { 0 } }

    $result = [ordered]@{
        schema    = 'dune-cross-machine-check/4'
        machine   = $Machine
        refs      = [ordered]@{
            branch        = $branch
            head          = $head
            localMain     = $localMain
            originMain    = if ($originMain) { $originMain } else { 'NOT FOUND (no fetch performed)' }
            worktreeDirty = $worktreeDirty
            worktreeCore  = $worktreeCoreSha
            mainCore      = $mainCoreSha
        }
        trustSource = [ordered]@{
            executes     = 'refs/heads/main code only, exported by git archive; installed Cores only when proven against main'
            mainCoreSha  = $mainCoreSha
            exported     = [bool]$exported
        }
        manifest  = [ordered]@{ state = $manifest.State; problems = @($manifest.Problems) }
        installed = [object[]]$installed.ToArray()
        smoke     = [object[]]$smokeResults.ToArray()
        path      = [ordered]@{ python = $python; duneCommands = [string[]]$duneCommands; userScripts = $scriptsDir; scriptsOnPath = $scriptsOnPath }
        lease     = [ordered]@{
            decision         = $ownership
            local            = $localLease
            remote           = $remote.Lease
            remoteEvidence   = $remote.Evidence
            eligibleForWrite = $false
            source           = 'observation only: no code maintains deploy-lease.json; it never grants eligibility'
        }
        remote    = [ordered]@{ state = $remote.State; evidence = $remote.Evidence; head = $remote.Head; problems = [string[]]$remote.Problems }
        readOnlyBoundary = [ordered]@{
            scope            = @('DuneHome (all files)', 'repository (all files except .git\objects, node_modules and .agent-bridge)',
                                 'registered project settings, hook files, .git\index and .git\HEAD', 'project CLAUDE.md, default global hook files and user known_hosts')
            excludedRuntimeArtifacts = @('.agent-bridge\ (agent-bridge runtime database; untracked; git-excluded; written by the bridge process)')
            filesMeasured    = $before.Count
            changed          = [object[]]@($changed | Select-Object -First 50)
            unchanged        = ($changed.Count -eq 0)
            processArtifacts = @('PowerShell startup cache (outside every protected scope)',
                                 'temporary trusted-source export under %TEMP% (removed before exit)')
            unmeasured       = @('ssh control sockets and state on the peer side', 'OS and shell caches outside the protected scopes')
        }
        coverage  = [ordered]@{ claude = 'policy compat via -Deep (PASS requires predictedApproval=current)'
                                codex  = 'NOT-COVERED by -Deep (Claude-only coverage): listed in deep[] with status NOT-COVERED (drift)' }
        deep      = $deepValue
        drift     = [string[]]$script:Drift.ToArray()
        verdict   = $verdict
        exitCode  = $exitCode
    }
} finally {
    Remove-Item -LiteralPath $tempRoot -Recurse -Force -ErrorAction SilentlyContinue
}

if ($Json) {
    $result | ConvertTo-Json -Depth 8
} else {
    $short = { param($s) if ($s) { $s.Substring(0, [Math]::Min(12, $s.Length)) } else { 'none' } }
    "Dune cross-machine check [$Machine] verdict=$verdict exit=$exitCode"
    "  refs: branch=$branch head=$(& $short $head) localMain=$(& $short $localMain) originMain=$(& $short $originMain) dirty=$worktreeDirty"
    "  manifest: $($manifest.State)   path: dune on PATH=$($duneCommands.Count)  scripts on PATH=$scriptsOnPath"
    "  lease (observation, not eligibility): $ownership (local=$localLease, remote=$($remote.Lease))"
    "  remote: $($remote.State) evidence=$($remote.Evidence)"
    "  read-only boundary: $(if ($changed.Count -eq 0) { 'unchanged' } else { 'CHANGED' }) ($($before.Count) files measured)"
    if ($Deep) { foreach ($row in $deepRows) { "  compat: $($row.project) -> $($row.status)" } }
    if ($script:Drift.Count) { '  drift:'; $script:Drift | ForEach-Object { "    - $_" } }
}
exit $exitCode
