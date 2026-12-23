# Isolated installation and maintenance

The examples below use the explicit `dune-hooks` interface. The shorter `dune` command
and `dune init`/`dune approve` are described in [cli.md](cli.md).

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

## Claude project-local scope, multiple projects and worktrees

`--claude-project` (repeatable) registers the hook in that root's
`.claude/settings.local.json`, the per-machine file, instead of a user home. One
Dune home tracks any number of projects and worktrees, alone or alongside
`--codex-home`/`--claude-home`.

```powershell
python -X utf8 $Core install  --home $DuneHome --claude-project $Project --claude-project $Worktree
python -X utf8 $Core diagnose --home $DuneHome --claude-project $Project --claude-project $Worktree
python -X utf8 $Core update   --home $DuneHome --claude-project $Project --claude-project $Worktree
python -X utf8 $Core remove   --home $DuneHome --claude-project $Worktree
```

- Each value must be the exact Git or worktree root, and Git must ignore its
  `.claude/settings.local.json`. Tracked or unignored files are refused; the
  installer never edits ignore rules.
- Only the listed roots change. `diagnose` lists every registered root under
  `registeredClaudeProjects`; pass those to `update`. `restore` needs every root
  that the backup touched.
- Where Claude Code reads the file depends on how a worktree session starts:
  desktop app worktree sessions read the main checkout, while a Windows CLI
  session reads the directory it starts in (see the Claude Code worktrees and
  settings documentation). Register the main checkout and each worktree you
  start sessions in.
- Approval stays per exact root and follows the hook's `cwd`, so approve every
  worktree separately.
- After deleting a worktree, `remove` with its former path drops the record.
- Native `/hooks` review still applies. A project whose own Stop hooks must keep
  control has the same conflict as with user scope: Dune's `continue:false`
  overrides their `block`.
- Codex has no per-machine project file here; it stays user scope.

### Daily operations

```powershell
python -X utf8 $Core diagnose --home $DuneHome              # everything, read-only
python -X utf8 $Core update   --home $DuneHome --registered # after upgrading the Core
```

`diagnose` with only `--home` reports every recorded scope: hook integrity,
`updateAvailable` (true only for a Core that is provably newer, see [versioning](versioning.md)), `coreRelation`, each Claude project's `adapter`/`approval` state
(`current`, `stale`, `missing`) and every recorded approval. A broken or deleted
scope is reported in its own entry and does not hide the others. It runs no
checker and writes nothing; native `/hooks` trust remains outside its view.

`--registered` applies only to `update` and takes no other targets. A deleted
worktree makes it refuse the whole update until `remove` drops that record.
Approval is never automated: review the files, then `approve` each root.

## Built-in rules (no project checker needed)

Use the optional [Dune Skill](skill.md) for natural-language proposals.
The proposal helper validates existing capabilities and keeps adapter edits,
human approval and native activation as separately reviewed steps.

`schemaVersion` stays 1. Add `rules`; `checker` then becomes optional, and when
both exist their violations are reported together. See `examples/rules.json`.

| Rule | Configuration | Violation |
| --- | --- | --- |
| `comments` | `base` (required), `include`/`exclude` patterns, optional `onUnchecked` | New comment or Python docstring relative to `base`, in the working tree or in `HEAD`. Python, Java and Go only |
| [`restrictedApis`](cli.md#python-restricted-apis) | `base` (required), optional `apis`, `include`, `exclude` | New or changed Python builtin eval/exec calls |
| [`exceptionHandlers`](cli.md#stage-2b-python-rules) | Required base, optional include/exclude | New placeholder handlers, with continue/return-None advisories |
| [`restrictedDelays`](cli.md#stage-2b-python-rules) | Required base, optional include/exclude | Confirmed synchronous time.sleep calls, with ambiguity advisories |
| [`dependencyBoundaries`](boundaries.md) | `base` and `boundaries` (required), optional `include`/`exclude`, `roots`, `aliases`, `onUnresolved`, `analyzers` | A new forbidden import edge relative to `base` (static literal imports); unresolved imports are advisory unless `onUnresolved` is `block` |
| `sha256` | `{"file": "<full sha256>"}` | Pinned file changed or missing (raw bytes, so line-ending conversion counts) |
| `evidence` | `record`, `covers`, `command` | Record missing, incomplete, failed, or not matching the current covered files |

Patterns are `fnmatch` on `/`-separated project paths; `*` also crosses `/`.
Passing stops print `{}`. Violations are one line each (first 20 source/hash
findings), with the usual single continuation. Approve a rules-only adapter
with `--adapter-sha` and no `--checker-sha`.

`comments.base` is the full commit id from `git rev-parse HEAD` at adoption.
It is part of the approved adapter, so Dune never moves it: committing does not
hide a comment. Move it only by editing the adapter and approving again. File
blobs are compared directly (index flags, replace refs and diff attributes have
no effect). A [matching removal](contracts.md#comments-contract-2) exempts one pure rename.
Copies and renamed files with edits count as new. A
shallow clone without the base reports a violation.

**Not checked by default: JavaScript, TypeScript, JSX, TSX, PowerShell and every other
language.** Changed files of known unchecked types pass with a `systemMessage`
naming them. JavaScript and TypeScript comments can be checked with a real parser by opting in to the
[`js-family` analyzer](analyzers.md) (`rules.comments.analyzers`): it runs only for an approved adapter that pins the
exact CommonJS `@babel/parser` file, and a missing, changed or failing parser blocks instead of passing. It starts only
from the Stop hook, `dune check --analyzers` and `dune policy syntax`, each on one approved adapter snapshot, and the
loader restriction it applies is not an operating-system sandbox. The pack is at analyzer contract 3: an approval
made for the unreleased contract 1 or 2 is stale and the adapter must be approved again. Other languages still need a
project `checker`.

`comments.onUnchecked` chooses what a changed file of such a language means: `"report"` (the default and the
behaviour of every existing adapter) passes with the note above; `"block"` makes each such file a violation. It
is an explicit field of the approved adapter, so setting it needs re-approval, and Dune never adds it for you.

### Read-only inspection: `dune check`

`dune check --mode normal|inventory|staged` evaluates configured source rules without a hook, an approval, a write or
any project program (the custom `checker` and evidence commands are never run). `staged` reads the exact Git
index source blobs with the working-tree adapter and flags governed conflicts. `inventory` lists every
detected occurrence regardless of the base and never gates on findings. `sha256`, `evidence` and custom checkers are
reported as not checked in every mode: they have no inventory or staged semantics. See [cli.md](cli.md).

`record --home $DuneHome --agent claude --project $Project` runs the approved
evidence commands and writes `{completed, exitCode, adapterSha256, command,
files}`. A record is rejected after any adapter change, even with identical
sources. Project files named as command arguments are hashed too; list other
test inputs in `covers`. The record path must be Git-ignored, untracked, and
either absent or an earlier record. This proves consistency, not authenticity:
anyone who can write the project can write a record.

## Agent guidance block

With an adapter present, `install`/`update --claude-project` writes a short
marked block into `CLAUDE.md`; `--codex-project` (repeatable, needs the Codex
user hook) writes it into `AGENTS.md`. The text is generated from
`.dune-hook.json`. Other content is preserved; `remove` takes the block out and
`restore` needs the same project flags. An edited block is refused, and
`diagnose --home` reports each as `current`, `outdated`, `modified` or `missing`.

If the document is listed in `guidance`, or the adapter changed, the result
lists `approvalRequired`. Review and `approve` again; Dune never does it for you.
Removing a user hook does not remove project blocks: pass the project flags.

## Missing adapter and release

A root with a recorded approval (either agent) or a written guidance block is
governed. If its `.dune-hook.json` disappears, Stop reports acceptance
incomplete, `diagnose` shows `missing`, and `update` keeps the block
(`adapterMissing`). Never-governed projects still pass silently. Dune neither
recreates the file nor approves anything.

`remove` unregisters hooks and blocks but keeps approvals for rollback, so it is
not a release by itself. To end governance, remove the project registration if
it has a block, then run `release --home $DuneHome --project $Project`. It drops
both agents' approvals for that exact root; `restore --backup` undoes it.

A worktree that was never approved or given a block is not governed.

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

## Governance byte-integrity diagnostics (phase 1)

`tools/governance_check.py` is a standalone standard-library checker. It never
imports or executes candidate Python, hooks, tests or Git filters. Git plumbing
reads HEAD/tree/index and blob bytes; no checkout, diff driver or status hook is
invoked. Use a separately reviewed byte-for-byte copy outside inspected roots,
with trusted Python 3.11+ and installed Git outside those roots. `inspect` refuses
a verifier or baseline inside a scope. This location check alone provides no
permission isolation against another process running as the same account.
Git children use `core.fsmonitor=false` without changing repository settings:
`ls-files --stage` otherwise invokes candidate-configured monitor programs.
Lazy fetch and terminal prompts are also disabled in those children, so missing
partial-clone objects fail rather than starting remote helpers. Native security
hooks and trust configuration are untouched.

Fixture-only example (paths are placeholders; no production trust is established):

```powershell
$Verifier = '<external-reviewed-copy>/governance_check.py'
$Project = '<isolated-fixture-git-root>'
$Policy = '<isolated-fixture-policy-directory>'
$Proposal = '<external-fixture-directory>/unapproved-baseline.json'
python -I -S -X utf8 $Verifier propose --root $Project --policy-root $Policy --baseline-id fixture --baseline-version 1 --contract acceptance-v1 --protect project/required.rules |
    Set-Content -Encoding utf8 $Proposal
# Fixture binding only. A production pin must come from an independent owner.
$Pin = (Get-FileHash -Algorithm SHA256 $Proposal).Hash.ToLowerInvariant()
python -I -S -X utf8 $Verifier inspect --root $Project --policy-root $Policy --baseline $Proposal --baseline-sha256 $Pin
```

`propose` only emits an **unapproved** proposal. Baseline schema 1 records ID and
version, required contract IDs, exact checker version/byte hash, Git HEAD/tree,
discovery policy, scope names, and each protected file's raw SHA-256 and Git blob
OID/SHA-256 (null for unavailable blobs or an explicit expected absence). Contract
IDs are labels, not verified test semantics. The baseline's `owner-approved`
status/reference is an unverified claim; the checker never approves it. The full
external digest binds baseline bytes, not the identity or authority of the caller.

Project discovery covers AGENTS.md at any depth, `*.rules`, `tests/`, `tools/`,
`.github/workflows/`, `agent-sops/`, `.dune-hook.json`, known Codex/Claude hook
settings, `docs/contracts.md`, `pyproject.toml`, `.gitattributes` and `.gitignore`.
Policy discovery is deliberately limited to `AGENTS.md` and `agent-sops/`;
credentials and runtime homes are not recursively inspected. Use repeatable
`--protect scope/relative/path` for other contracts or expected absences.
Discovery excludes `.git`, `.local`, `.migration`, `.venv`, `__pycache__`,
`node_modules`, `build`, `dist` directories and untracked `.pyc` files. Tracked
and explicitly protected paths remain measured even in excluded directories.
Unknown governance naming schemes require explicit protection; there is no
claim to discover arbitrary policy semantics. Scope omissions remain an owner
review responsibility. Symlink/reparse paths, hard-linked files, case collisions, Git links,
submodules and unmerged indexes are rejected instead of followed or accepted.
Windows short-name aliases are canonicalized before containment comparisons.

Exit 0 / `MATCH` means protected bytes match and no additional governance files
were discovered. Exit 2 / `CHANGED` includes precise added/modified/deleted or
unregistered-governance findings. Exit 3 / `ERROR` includes a diagnostic code;
it is incomplete inspection. JSON binds the baseline digest/version and verifier
to candidate HEAD/tree, scope paths, raw-state digest, staged, untracked and
raw-versus-index paths. Raw CRLF bytes intentionally differ from an LF Git blob.
The raw-state digest includes ordinary nonexcluded files; their changes can
alter that digest without changing the protected-file verdict. This is not
Git's filter-normalized clean/dirty result. Inspection is a best-effort snapshot:
some concurrent file/HEAD changes are rejected, but there is no transactional
filesystem snapshot or defense against adversarial race/restore attacks.

File integrity does not prove assertion strength, semantic correctness, execution
of CI, or native lifecycle behavior. `diagnosticOnly: true`, `approvalVerified:
false`, `enforcement: false` always apply. A same-account writer can replace this
script, its launcher, the baseline and a supplied digest. A future independently
controlled launcher must pin checker/baseline bytes and own approval and write
permissions; a manifest hashing itself is not a root of trust. Such deployment,
ACLs, GitHub policy changes and baseline approval are outside phase 1.
