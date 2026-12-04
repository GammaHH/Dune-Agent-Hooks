# Isolated installation and maintenance

Use Python 3.11+ and Git. All examples use a **new isolated directory**, never
the actual Codex/Claude user homes. Run foreground commands yourself under the
project's execution rules. Installation does not run project checkers.

```powershell
Set-Location '<checkout-root>'
$Core = Join-Path $PWD 'src/dune_hooks/core.py'
$Sandbox = Join-Path $PWD ('.local/isolated-' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ'))
if (Test-Path -LiteralPath $Sandbox) { throw 'Fresh sandbox already exists' }
New-Item -ItemType Directory -Path $Sandbox | Out-Null
$DuneHome = Join-Path $Sandbox 'dune'
$CodexHome = Join-Path $Sandbox 'codex'
$ClaudeHome = Join-Path $Sandbox 'claude'
python -X utf8 $Core install --home $DuneHome --codex-home $CodexHome --claude-home $ClaudeHome
```

The JSON result prints the **exact** backup directory, `changed`, and
`trustReviewRequired`. Backups live at `<dune-home>/backups/<fresh-UTC-stamp>/`.
No-op installs/updates return `changed:false, backup:null`. Both settings point
to `<dune-home>/releases/<full-sha256>/core.py`; no per-project copies are made.

In separately authorized native sessions, point the agents at the isolated homes
using their documented configuration mechanism, then inspect native `/hooks` and
review each new/changed definition. Do not import trust records or use bypass
flags. Dune approval below is an additional gate, not native hook trust.

## Approve an isolated project

Create a small Git fixture, put an adapter in `.dune-hook.json`, and review its
checker and project dependencies. An adapter remains project-owned. For the
parent's real-project integration, supply that project's exact Git/worktree root
while keeping **all homes isolated**. The core does not change project files
unless an explicit legacy migration is requested.

```powershell
$Project = '<reviewed-git-or-worktree-root>'
python -X utf8 $Core diagnose --home $DuneHome --codex-home $CodexHome --claude-home $ClaudeHome --project $Project
# Inspect the printed adapter/checker/guidance hashes and the corresponding source.
# Supply reviewed full hashes from that diagnostic; do not approve unread code.
$AdapterSha = '<reviewed-adapter-sha256>'
$CheckerSha = '<reviewed-checker-sha256>'
python -X utf8 $Core approve --home $DuneHome --agent codex --project $Project --adapter-sha $AdapterSha --checker-sha $CheckerSha
python -X utf8 $Core approve --home $DuneHome --agent claude --project $Project --adapter-sha $AdapterSha --checker-sha $CheckerSha
```

Codex also needs normal project trust in the isolated Codex home. Dune reads that
trust, never changes it. Each root/worktree and each agent needs its own approval.
Change adapter/checker/guidance bytes and approval becomes stale.

For direct parent contract integration, copy the installed core path and full
hash from `installation.json`, then pipe one payload:

```powershell
$Installation = Get-Content (Join-Path $DuneHome 'installation.json') -Raw | ConvertFrom-Json
$InstalledCore = $Installation.agents.codex.core
$CoreSha = Split-Path -Leaf (Split-Path -Parent $InstalledCore)
$Payload = @{ hook_event_name = 'Stop'; cwd = $Project; stop_hook_active = $false } | ConvertTo-Json -Compress
$Payload | python -I -X utf8 $InstalledCore run --home $DuneHome --codex-home $CodexHome --agent codex --core-sha $CoreSha
# For Claude use --agent claude with the same core and isolated Dune home.
```

Project checker compatibility remains `python <checker> --agent codex|claude`,
one JSON object on stdout. Do not interpret a direct contract test as an observed
native Stop/SubagentStop event.

## Update, diagnose, uninstall, rollback

```powershell
python -X utf8 $Core update --home $DuneHome --codex-home $CodexHome --claude-home $ClaudeHome
python -X utf8 $Core diagnose --home $DuneHome --codex-home $CodexHome --claude-home $ClaudeHome --project $Project
python -X utf8 $Core remove --home $DuneHome --codex-home $CodexHome --claude-home $ClaudeHome
# Use an EXACT backup path printed by a successful or interrupted operation.
$Backup = '<exact-dune-home>/backups/<UTC-stamp>'
python -X utf8 $Core restore --home $DuneHome --codex-home $CodexHome --claude-home $ClaudeHome --backup $Backup
```

Select only one agent home to update/remove that agent. Unrelated handlers,
events, metadata and vendor trust fields are preserved. Edited/missing owned
definitions are refused for manual review. Uninstall removes registrations and
retains immutable releases, backups and approvals for safe rollback/other agents;
it does not delete the common home. Roll back dependent operations in reverse
order. Rollback itself may require native hook review again.

Each write uses atomic replacement. A write-ahead `restore.json` and original
bytes are saved before any target changes. A prepared transaction blocks further
mutations until restored. Restore validates all paths, backup hashes and current
file contents before writing. If an independent edit is found, it refuses the
entire rollback; reconcile those edits manually rather than overwriting them.
Explicit agent homes and migrated `--project` roots must be supplied again.

A hard process termination may leave `operation.lock`. Inspect the matching
prepared journal and confirm no Dune writer is running before manually removing
that **one** lock. Then invoke `restore` for the printed journal directory. Never
delete old artifacts to make an operation appear fresh. Filesystem crash
durability depends on the OS/filesystem; this is recoverable multi-file updating,
not a filesystem-wide atomic transaction.

## Selective legacy migration

Global execution never yields to a legacy declaration. Unknown legacy handlers
are preserved. Until explicit migration both may run, so checkers should be
read-only/idempotent. First install, approve the project, and complete native
review of both Stop/SubagentStop global definitions. Confirm they are enabled.
Then explicitly attest that review and provide full SHA-256 of each exact known
legacy handler encoded with `dune_hooks.core.encode(handler)` (UTF-8, indent 2,
trailing newline). This is a user attestation, not automatic native trust proof.
Updating core definitions and migrating legacy handlers in the same operation is
refused: finish the update and renewed native review first. Migration requires
the explicit Codex home and rejects a known global disable flag.

```powershell
python -X utf8 $Core update --home $DuneHome --codex-home $CodexHome --project $Project --native-review-confirmed --legacy-handler-sha '<reviewed-exact-handler-sha256>'
# To restore that migration, also pass --project $Project to the restore command.
```

No legacy cleanup occurs merely from installing or diagnosing. Disabled/untrusted
legacy declarations never suppress the global checker. Native trust or a disabled
global hook can still prevent vendor execution: diagnostics require native
inspection, and acceptance remains incomplete until observed.

## Prepare a development-only native acceptance lab

`tools/native_acceptance_lab.py` prepares a fresh lab with a common pinned core,
both agent homes and a tiny Git fixture project. It reuses the portable installer
and never launches Codex/Claude, sets native trust, approves project execution or
writes to an existing home. Existing directories are refused. It is acceptance
tooling, not native lifecycle proof. Runtime/trust authorization stays separate.

```powershell
Set-Location '<checkout-root>'
$Lab = Join-Path $PWD ('.local/native-lab-' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ'))
python -I -X utf8 tools/native_acceptance_lab.py prepare --directory $Lab
python -I -X utf8 tools/native_acceptance_lab.py inspect --directory $Lab
```

`lab.json` binds the exact core/checker/adapter/guidance bytes and records settings
hashes/absence before and after installation. Partial failures retain diagnostics;
do not retry in that directory or delete failed evidence. `inspect` rejects
changed pinned inputs and reports settings changes without repairing them. An
unrelated approvals file does not count as project approval. Its result always
says `nativeLifecycle: unverified`, even if someone edits the manifest to claim
success. This is an integrity check, not adversarial-writer attestation or proof
of a vendor event.

The read-only fixture checker reads `project/verdict.json` (`"block"` or
`"allow"`). Direct invocation proves only the checker contract. After separate
runtime authorization, native sessions may use it to observe real events. Do not
synthesize SubagentStop receipts or bypass the no-delegation rule. Preserve event,
UI or native log evidence with runtime version, exact hook source, project root
and core hash; report pending cases honestly.

Later real-project integration needs a reviewed, version-pinned checker/dependency
snapshot in an ignored isolated directory. Do not run a checker against a live
worktree as a shortcut. This tool bundles or accesses no OB-SF sources.
