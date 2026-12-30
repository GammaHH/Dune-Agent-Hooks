# Dune Agent Hooks

English | [講中文](README.zh-TW.md)

Dune makes Claude Code and Codex check their own work before they stop. When an agent
finishes a turn, Dune runs your project's rules; if one fails, the agent gets the
violations once to fix, and a repeated failure ends the loop with an "incomplete
acceptance" message instead of looping forever. Project-controlled checks require **your** approval.

[rc.4 review and recovery](docs/rc4.md) covers private decision receipts, legacy
writer protection and native review. Close both hosts before rollback.

One Dune install serves every project. Rules live in a small `.dune-hook.json` in each
repository, and the hook runs from an immutable, SHA-256-pinned copy of Dune's core, so a
project can never change the code that judges it.

## Three rules proposed by dune init

The [canonical Dune Skill](docs/skill.md) prepares natural-language proposals using
live capability discovery. It supports add, modify and remove proposals for the
six rules and explains unsupported requests. Generated Codex and Claude copies
require explicit installation and invocation. Native Skill acceptance and
interpretation quality remain manual. The read-only commands `dune policy discover`
and `dune policy review --proposal <file>` never activate rules or grant approval.

| Rule | What it enforces |
| --- | --- |
| **comments** | No new comments or docstrings in lines changed since an approved base commit. |
| **sha256** | Protected files (governance docs, tests, build config, acceptance scripts) must keep their approved SHA-256. |
| **evidence** | After changing covered files, an approved command (tests, build) must have a current, successful, locally recorded run. |

`dune init` drafts all three from your project; you review and approve them. Projects that
need more can still provide their own checker (see [docs/contracts.md](docs/contracts.md)).

### Optional Python restricted APIs

Add `restrictedApis` under `rules` to check new calls to Python `eval` and `exec`.
Set `base` to the full approved commit ID. Optionally select one API with
`"apis": ["eval"]` or narrow the rule with `include` and `exclude` path patterns.
Run `dune check --mode inventory` to see existing calls. Review the adapter and
approve the edit for each agent before relying on Stop enforcement.

The scanner handles direct calls, `builtins.eval`, `builtins.exec` and explicit import
aliases in `.py` files. It leaves `ast.literal_eval`, `compile` and subprocess calls
alone. Confirmed restricted calls can block. When branches disagree about a
binding, `dune check` lists possible calls in `advisories` and Stop shows a
non-blocking message. Clearly unrelated bindings produce no finding.
Dynamic lookup and complex rebinding can evade or confuse static analysis.
See the [configuration example and limitations](docs/cli.md#python-restricted-apis).

### Optional exception handlers and synchronous delays

Two additional opt-in rules, `exceptionHandlers` and `restrictedDelays`, each take
their own approved `base`, `include` and `exclude` patterns. Neither is enabled
by `dune init`. Review and approve adapter edits for each agent.

- `exceptionHandlers` blocks handlers containing only `pass` and standalone
  ellipsis. Continue-only and return-None-only handlers produce advisories.
  Substantive recovery, cleanup and raises do not match these patterns.
- `restrictedDelays` blocks confirmed `time.sleep` calls, including explicit
  import aliases. Ambiguous bindings produce advisories. An approved path
  exception permits legitimate delays without claiming they are always necessary.

Both rules inspect Python source without running it. Logging-only analysis is
deferred. Async waits, joins and agent commands are outside these rules.
See [configuration and baseline semantics](docs/cli.md#stage-2b-python-rules).

### Optional dependency boundaries

`dependencyBoundaries` is an opt-in rule that says one area of the project must not import another, except through
an approved interface. Each boundary names `from` files, the `forbid`den targets and an optional `allow` list;
`base`, `include`, `exclude`, `roots` (Python source directories), `aliases` (JavaScript specifier prefixes) and
`onUnresolved` complete the rule. Only static, literal imports are judged, only files changed since the approved base
are checked, and an import edge that already existed at the base is tolerated, so a new violation cannot hide behind
an old one. Imports that cannot be resolved (non-literal `import()`, dynamic `import_module`, a missing relative
target) are advisory unless `onUnresolved` is `"block"`. Python is checked with the standard library. JavaScript and
TypeScript need the opt-in `js-family` analyzer above, with its separate availability, selection and authorization;
without it those files are reported unchecked, and a selected analyzer that fails blocks. Existing ESLint, Ruff or
dependency-cruiser configuration is never read, edited or weakened. See [dependency boundaries](docs/boundaries.md).

## Requirements

- Python 3.11 or newer and Git. Dune uses only Python's standard library; no model or
  network service is involved.
- Claude Code and/or Codex CLI.
- Windows: PowerShell 7 for the installer script. Tested on Windows and Linux.
- Optional: Node.js/npm if your evidence commands use `npm`.

## Install the `dune` command (Windows)

From a checkout of this repository, in PowerShell 7:

```powershell
& '.\tools\Install-Dune.ps1'              # pip install --user, then a PATH report
dune --version
```

If `dune` is not found, the report names the user Scripts folder and the exact fix. Either
run the installer again with `-AddToPath` (it edits your *user* PATH only when you pass
that switch) or add the folder yourself, then open a new terminal:

```powershell
& '.\tools\Install-Dune.ps1' -CheckOnly   # report only, installs nothing
& '.\tools\Install-Dune.ps1' -AddToPath
```

Other systems: `python -m pip install --user .` and make sure the printed Scripts folder is
on `PATH`. `dune diagnose --all` reports `cli.onPath` at any time.

Dune keeps its state in `~/.dune-hooks` (override with `--home`). Agent homes default to
`$CODEX_HOME` or `~/.codex`, and `$CLAUDE_CONFIG_DIR` or `~/.claude` (override with
`--agent-home`). The checkout is only a pip source; you can move or delete it afterwards.

## Quick start

In the project's Git root (a worktree root works too):

```powershell
dune init                     # preview the three rules; type "write" to create .dune-hook.json
git add .dune-hook.json .gitignore
git commit -m "Add Dune governance"
```

Then register the hook for your agent and approve (next two sections). `dune init` never
overwrites an existing adapter, never runs a command and never approves anything. Rules it
cannot configure reliably are listed as *pending* and left out, not silently enabled.

What the draft contains:

- **comments**: base is the current `HEAD`; Python, Java and Go are enforced, and other
  languages found in the project are listed as reported-only.
- **sha256**: governance docs, workflows, acceptance scripts, build configuration and test
  files, with their hashes. `AGENTS.md`, `CLAUDE.md` and `.gitignore` are never pinned
  because Dune writes them. Adjust with `--pin GLOB`, `--unpin GLOB`, `--skip RULE`.
- **evidence**: existing `unittest`/`pytest` tests, `npm test` / `npm run build` (nested
  folders become `npm --prefix frontend test` / `run build`) and `*accept*.py` scripts.
  Records go to `.dune-evidence/`, which `init` adds to `.gitignore`.

## Claude Code: project-local install

Registers the hook only for this project, in `.claude/settings.local.json` (per machine,
never committed):

```powershell
Add-Content .gitignore '.claude/settings.local.json'   # required: the file must be git-ignored
dune install --agent claude --project                  # also writes the CLAUDE.md guidance block
dune approve --agent claude                            # shows hashes, rules and commands; type "approve"
dune record --agent claude                             # runs the approved evidence commands
dune diagnose                                          # confirm everything is current
```

Then review the new hook in Claude Code with `/hooks`; Dune never grants native trust. For
every project at once use `dune install --agent claude --global` instead (user-level
`settings.json`).

## Codex: global hook and project guidance

Codex needs the user-level hook first, then a per-project guidance block in `AGENTS.md`:

```powershell
dune install --agent codex --global     # user hook in $CODEX_HOME/hooks.json
dune install --agent codex --project    # AGENTS.md guidance block for this project
dune approve --agent codex
dune record --agent codex
```

Codex also requires the project to be trusted natively (`trust_level = "trusted"` for the
project in its `config.toml`) and the new hook to be reviewed in Codex's `/hooks`. Until
then the Stop hook reports the project as incomplete rather than skipping it.

## Deploy an existing project on another computer

The committed `.dune-hook.json` carries the governance baseline (comments base, pins,
commands). Approval, evidence records and native trust are local to each machine and are
never copied.

```powershell
git clone <repo-url>; cd <repo>
dune install --agent claude --project    # or: --agent codex --global, then --agent codex --project
dune diagnose                            # lists what is missing and the next command
dune approve --agent claude
dune record --agent claude
```

`dune diagnose` names the usual problems: the comments base missing from a shallow clone
(`git fetch --unshallow`), files that differ only by CRLF/LF line endings (fix the checkout's
line-ending settings; do not re-pin), changed or missing pinned files, missing executables or
`node_modules` (for example `npm ci`), and stale evidence. Executables written as paths
(`.venv/Scripts/python`) are resolved from the project root.

## Everyday commands

Project commands act on the Git root containing the current directory, or on `--project PATH`.

| Command | What it does |
| --- | --- |
| `dune init` | Preview and create `.dune-hook.json` (`--write` skips the prompt; `--skip`, `--pin`, `--unpin`, `--comments-exclude` adjust it). |
| `dune install --agent A (--global \| --project)` | Register the hook (or project guidance) for one explicit agent and scope. `A` is `claude` or `codex`. |
| `dune approve --agent A` | Review and approve the adapter, checker and guidance; needs a terminal and the word `approve`. |
| `dune record --agent A` | Run the approved evidence commands and store local records. |
| `dune diagnose` | Project state, approval, deployment problems and next commands. `--all` shows every registered scope. |
| `dune rules` | Built-in rules, enforced languages, supported check modes and unchecked policies, and Core, adapter-schema and rule-contract versions. |
| `dune check [--mode normal\|inventory\|staged]` | Read-only source checks. `staged` inspects the exact Git index blobs, `inventory` lists every finding in the working tree. Runs no project program and needs no approval. |
| `dune policy inspect \| history \| compare \| compat` | Read-only rule lifecycle views: supported, selected, approved, installed and historical state; adapter history; configuration comparison; installed-Core compatibility. See [rule lifecycle](docs/lifecycle.md). |
| `dune policy rollback --rule R --from REV` | Prepare a restore or rollback proposal from Git history. Applies nothing and approves nothing. |
| `dune update --check` | Read-only update preview (scope flags or `--all`). |
| `dune update` | Refresh the registered hook to the installed Core (scope flags, or `--all`). |
| `dune remove --agent A (--global \| --project)` | Unregister the hook or remove the guidance block. |
| `dune release` | End governance of this project (removes its approvals). |
| `dune restore --backup DIR` | Roll back one operation (same scope flags as the original, or `--all`). |
| `dune --version` | Print the version. |

Install, update and remove always need `--agent` plus exactly one of `--global` or
`--project [PATH]`; nothing registers both agents or changes another project by default.

## Rule lifecycle

Git is the history. `dune policy history` and `dune policy compare` read committed versions of
`.dune-hook.json`; `dune policy inspect` shows which rules are supported by this Core, selected in the
working tree, approved for each agent and present in installed Cores. Reviewed proposals (schema 2)
can `disable`, `restore` or `rollback` one rule to a state named by a full commit ID. All of it is
read-only: you apply the edit, then run `dune approve` again. A past approval never authorizes a
restored policy, and no baseline, exclusion or enforcement level changes without a stated reason.
Details and limits: [docs/lifecycle.md](docs/lifecycle.md).

## Updating

There are two separate things to update.

**The `dune` command.** Pull a newer checkout and run `& '.\tools\Install-Dune.ps1'` again
(`pip install --user --upgrade`). This changes only the command you type. Hooks that are
already deployed keep running their own pinned Core copy under `~/.dune-hooks/releases/`.

**The deployed Core.** The hooks only move to the new Core when you update them:

```powershell
dune diagnose --all           # lists every dune on PATH and warns when another one runs first
dune update --check --all     # read-only: installed vs available Core, adapter compatibility,
                              # which projects need re-approval and why
dune update --all             # one transaction; prints a "rollback" command
```

Then review the changed hook definition natively (`/hooks`) as with a first install. If
a rule's contract changed incompatibly, affected projects show `reapprovalRequired` and
are reported as incomplete by the Stop hook until you run `dune approve --agent A` again; updating never approves. Rules
whose contract did not change keep their existing approval.

**Stage 1.1 upgrades.** Every adapter using `comments` moves to contract 2 when its Core
is upgraded. Preview with `dune update --check --all`. Review and reapprove each affected
project for each agent after upgrading. Until then Stop reports incomplete acceptance.
Schema 1 adapters need no rewrite. Existing pinned installations stay unchanged.

**Roll back.** Every write has a backup. Use the printed command, for example
`dune restore --all --backup <dir>`, or the explicit scope form
`dune restore --agent claude --project --backup <dir>`. A rollback refuses to run if the
files were edited since.

**Stop governing.**

```powershell
dune remove --agent claude --project     # unregister and remove the guidance block (A=codex: --project, then --global)
dune release                             # end governance: delete this project's approvals
```

Removing the adapter file alone is reported as incomplete, not as a release.

## Supported languages and known limits

Extension matching ignores case, including Python parsing and Go directives. Changed
Python, Java and Go sources containing NUL report a parse failure. Java and Go checks
are lexical. Inventory counts separate comments on one line. Stop keeps one comment
message per line. A rename needs an eligible removed source with the same extension
and content after CRLF normalization. Sorted destinations consume one match each.
Copies and edited moves are scanned as new files. Staged source comes from the index,
but the adapter comes from the working tree. See [matching details](docs/contracts.md#comments-contract-2).

- **comments** is enforced for Python (`.py`), Java (`.java`) and Go (`.go`). PowerShell, shell,
  C/C++, C#, Rust, Ruby, PHP, Kotlin, Swift, Lua, SQL and batch files are only reported as unchecked;
  other languages are not examined. JavaScript, TypeScript, JSX and TSX (`.js .cjs .mjs .jsx .ts .cts .mts .tsx`)
  are unchecked unless you opt in to the parser-based [`js-family` analyzer](docs/analyzers.md): it needs Node,
  a project-installed CommonJS `@babel/parser` pinned by the SHA-256 of one file in the adapter, and an approved
  adapter. Availability, selection and authorization are separate; a missing, changed or failing parser blocks.
  `dune policy analyzers` reports availability and the pin to use.
- `comments.onUnchecked` is `report` unless you set it. `report` keeps today's behaviour: changed files of languages Dune cannot check pass with a note. `block` (explicit, part of the approved adapter) turns each such changed file into a violation. Existing adapters are unaffected.
- `dune check` covers configured `comments`, `restrictedApis`, `exceptionHandlers`, `restrictedDelays` and `dependencyBoundaries`. It lists `sha256`, `evidence` and custom checkers as unchecked and never runs them.
- The comments base is fixed when you approve it; commits never move it. Refreshing it means
  editing the adapter and approving again, which also needs the base commit in your clone.
- sha256 compares exact bytes, so line-ending conversion changes a hash.
- Only Stop and SubagentStop are governed; interrupting an agent stays manual.
- Dune cannot see native trust. Codex project trust and the `/hooks` review of both agents
  are yours to confirm.
- `dune` has no GUI, background service, remote auto-update or session-start hook. Legacy
  hook migration is available only through the explicit `dune-hooks` interface
  ([docs/usage.md](docs/usage.md)).
- This is a private 0.2.0 candidate. A clean native lifecycle run is still part of
  [development status](DEVELOPMENT_CHECKPOINT.md).

## More documentation

- [`dune` command reference](docs/cli.md): init, approval, versions, deployment details
- [Rule lifecycle](docs/lifecycle.md): history, comparison, disable, restore, rollback, compatibility
- [Analyzers](docs/analyzers.md): analyzer protocol 1 and the parser-based JavaScript-family pack
- [Dependency boundaries](docs/boundaries.md): the `dependencyBoundaries` rule, resolution, baseline and limits
- [Isolated installation, legacy migration, rollback](docs/usage.md)
- [Adapter and JSON contract; native lifecycle limitations](docs/contracts.md)
- [Source provenance and migration policy](docs/migration.md)
- [Changelog](CHANGELOG.md)

## Development

Run the permanent tests and negative controls from the repository root:

```powershell
python -X utf8 -m unittest discover -s tests -p "test_*.py" -v
python -X utf8 tests/negative_controls.py --evidence .local/negative-controls
& '.\tools\Invoke-Regression.ps1'     # both, in foreground with fresh evidence records (PowerShell 7)
```

CI runs the same suite on Windows and Linux with Python 3.11 and 3.12.
