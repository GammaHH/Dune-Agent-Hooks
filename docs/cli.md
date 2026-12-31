# `dune` command

The [isolated update guide](cli-update.md) covers first installation, independently pinned
offline CLI slots, inventory, adoption and recovery. The bootstrap owns CLI slot state in
its virtual environment. Deployed hooks still use the Core's existing installation,
recovery and approval stores. `dune --version` names the selected package's Core.
The older `dune-hooks` interface remains separate. Use `dune` for the planned update path.

## Install (Windows PowerShell 7)

```powershell
& '.\tools\Install-Dune.ps1'               # pip install --user from this checkout, then PATH report
& '.\tools\Install-Dune.ps1' -CheckOnly    # report only; installs nothing
& '.\tools\Install-Dune.ps1' -AddToPath    # explicit opt-in to add the user Scripts folder to PATH
```

The report names the Python, the user Scripts directory, whether it is on PATH and the
exact fix. The checkout is only a pip source: hooks run from the immutable copy
`<home>/releases/<full-sha>/core.py`, so the checkout may move or be deleted. On other
systems use `python -m pip install --user .`. `dune diagnose` also reports `cli.onPath`.

## Defaults and scope

- State home: `~/.dune-hooks` (`--home` overrides). Agent homes: `$CODEX_HOME` / `~/.codex`
  and `$CLAUDE_CONFIG_DIR` / `~/.claude` (`--agent-home` overrides).
- Project commands (`init`, `approve`, `record`, `release`, `diagnose`) act on the Git or
  worktree root containing the working directory, or on `--project PATH`. They never touch
  another project.
- `install`, `update`, `remove` and `restore` have no default scope. Pass `--agent codex|claude`
  and exactly one of `--global` (that agent's user hook) or `--project [PATH]`
  (Claude: `.claude/settings.local.json`; Codex: the `AGENTS.md` guidance block, which
  needs the Codex user hook first). One agent per command; nothing registers both, and
  nothing migrates legacy hooks.
- `update --all` / `diagnose --all` act on every scope already recorded in the Dune home.

## Commands

| Command | Effect |
| --- | --- |
| `dune init` | Preview a `.dune-hook.json` draft; write it after a typed `write` (or `--write`). Never overwrites an adapter. |
| `dune install / update / remove` | Register, refresh or unregister the hook for one explicit scope. Never approves. |
| `dune approve --agent A` | Show what is being approved, then call the Core's approval after a typed `approve`. |
| `dune record --agent A` | Run the approved evidence commands (Core `record`). |
| `dune check [--mode M]` | Read-only source checks (`normal`, `inventory`, `staged`). |
| `dune diagnose [--all]` | Core diagnostics plus a `deployment` section for this project. |
| `dune release`, `dune restore --backup DIR` | Core `release`; Core rollback for the same explicit scope. |

## Versions, rules and updating

The optional [canonical Skill workflow](skill.md) uses `dune policy discover`
to capture the five existing read-only discovery commands. Use
`dune policy review --proposal <file.json> --project <root>` for structural
validation, a policy diff and prospective normal-mode built-in checks.
Neither command applies configuration, executes project programs or grants
approval. A valid proposal may still contain findings requiring review.

[Rule lifecycle](lifecycle.md) adds five more read-only `dune policy` operations: `inspect`
(supported, selected, committed, approved and installed state), `history [--rule R] [--max-count N]`,
`compare --from REV [--to REV]`, `compat` (static installed-Core check and upgrade plan) and
`rollback --rule R --from REV` (a restore or rollback proposal skeleton). Each option belongs to one
operation and is refused elsewhere. Revisions that look like options or do not resolve to a commit are
refused. None writes policy, the Dune home or an approval, and none runs a project program or an
installed Core. Review also accepts proposal schema 2 with `disable`, `restore` and `rollback`.

- `dune rules` lists the built-in rules, what each enforces (`comments`: enforced languages and
  reported-only languages), and the versions: CLI, Core (version and pinned SHA-256), adapter
  schema and per-rule contract. `dune diagnose` repeats the versions.
- Each rule has a contract number in `core.RULES` (the whole rule interface; no plugin loading).
  A rule whose semantics change incompatibly gets a higher number. The number enters the
  approval proof of every adapter that uses that rule, so such a Core update makes the existing
  approval stale and Dune asks for re-approval (`dune approve`). Contract 1 adds nothing to the
  proof for rules still at 1. [Comments contract 2](contracts.md#comments-contract-2) requires
  reapproval for every adapter using comments. `dune rules` reports `extensionCaseSensitive: false`.
- Redirected output is UTF-8 on every host. JSON is additionally ASCII-only (`\uXXXX` escapes), so readers that decode
  with a host code page, such as a PowerShell pipeline on cp950, still parse it. For redirected plain text with
  non-ASCII characters in PowerShell, set `[Console]::OutputEncoding = [Text.Encoding]::UTF8` first.
  On Linux and macOS, Python needs UTF-8 file names, which it uses by default even with `LC_ALL=C`. With both
  `PYTHONUTF8=0` and `PYTHONCOERCECLOCALE=0` in the C locale, non-ASCII project paths fail with an error.
- `dune init` (preview and `--write`) and `dune diagnose` report whether Git tracks `.dune-hook.json`, the ignore rule that
  matches it with its source and line, and whether `policy history` and `policy rollback` have a committed version to
  read. Dune never edits an ignore rule for the adapter.
- `dune policy review` separates `ruleContractSupported`, `proposalSchemaValid`, `analyzerCapabilityAvailable`,
  `parserPinValid`, `approvalValid` and `runtimeEnforcementReady` under `readiness`. It hashes the parser file and runs
  nothing. `null` means not applicable or not verifiable. `enforceable` is false when a selected analyzer could not start
  here or its pin does not match.
- Core replacements use the installed version and contract order; see [versions and Core order](versioning.md).
- `dune update --check (--all | --agent A --global|--project)` is a read-only preview (no lock, backup or
  write): per scope the installed and available Core, whether native review will be needed, each affected
  project's adapter compatibility (`compatible` / `incompatible: <why>`) and its approval state with
  `reapprovalRequired` and the reason (`rule contract changed` vs `adapter, checker or guidance changed`).
- `dune update --all` is one transaction with one backup and prints `rollback`:
  `dune restore --all --backup <dir>` returns every registered scope to its previous bytes.
  Updates never approve; the changed hook definition still needs native review.

## `dune check`: normal, inventory and staged scopes

The `comments`, `restrictedApis`, `exceptionHandlers`, `restrictedDelays` and `dependencyBoundaries` rules support these scopes.
`check` reads the adapter as data and Git objects. It never runs the
custom `checker`, evidence commands or any other project program, needs no approval, and writes nothing (not
even the Dune home). It exits 1 on violations in `normal` and `staged`. `inventory` never gates because of findings:
it exits 0 when the check completed normally, however many occurrences or unparsable files it lists. If a selected
analyzer that `--analyzers` was authorized to run did not finish, the analysis did not complete: the report is still
printed (with `analysisIncomplete`), stderr says `the analysis did not complete`, and the exit code is 1 like every other
CLI error. A selected but unauthorized analyzer (`not-run`, files listed as unchecked) and an adapter without
analyzers still exit 0. An operational error (an invalid adapter, `--analyzers` without an approved proof, an
unreadable repository) is not a completed check: it exits 1 with an error and is not an inventory result.

| Scope | Reads | Counts |
| --- | --- | --- |
| `normal` | working tree and `HEAD` against each rule's `base` (Stop scope) | new comment lines and new or changed restricted calls |
| `staged` | exact Git index source blobs, working-tree adapter | same comparison against the base. Governed conflicts fail. Eligible one-to-one renames pass. NUL or parse failures produce `cannot parse`. Unknown suffixes are ignored. |
| `inventory` | working-tree files (tracked and untracked, not ignored), base-independent | every detected occurrence, advisory only |

`rules.comments.onUnchecked` is `report` (default: unchecked languages pass with a note) or `block` (each changed
unchecked-language file is a violation; `inventory` still only lists them). The field is part of the adapter bytes, so
changing it needs re-approval, and a Core that predates it rejects the adapter instead of ignoring the field.

### Analyzers: `check --analyzers`, `policy analyzers`, `policy syntax`

A `comments` rule may select the built-in `js-family` analyzer (see [analyzers](analyzers.md)). Selecting it does not
run it. Plain `dune check` stays read-only and executes no project program: the selected analyzer reports `not-run`
and changed JavaScript-family files are listed as unchecked. Three entries can run it, always on one adapter snapshot
that must be approved: the Stop hook, `dune check --analyzers` and `dune policy syntax`. `dune check --analyzers`
refuses unless the current adapter is already approved for an agent (exit 1, nothing executed), and so does
`dune policy syntax`; if the adapter changes after the snapshot is read, no analyzer starts and the command exits 1.
Reports then carry `rules.comments.analyzers` (status, parser name/version/sha256, file count) and `executed` names
the pinned analyzer. In `inventory`, findings never change the exit code, but an authorized analyzer that did not
finish exits 1 and keeps the partial report (see above). The JavaScript-family pack is at analyzer contract 3: an approval recorded
against the unreleased contract 1 or 2 reads `stale: rule contract changed` until the adapter is approved again. Files that
need no analysis (unchanged, out of scope, or covered by the rename exemption) are never sent to the analyzer, and an
analyzer failure is never hidden by a rename or the baseline.

`dune policy analyzers --project <root>` is a read-only availability report: the catalog, whether `node` is on `PATH`,
the installed parser's version, file and SHA-256 (the value a pin needs), whether each selected pin matches, and the
current approval status per agent. It reads package metadata only and executes nothing.

`dune policy syntax --project <root> --file <path> [--from <rev>]` compares the normalized syntax tree of the working
tree file with the same file at a revision (default `HEAD`). It runs the pinned analyzer, so it needs an approved
adapter. Equal syntax is not evidence of equal behaviour.

## Python restricted APIs

This optional schema 1 example enables both calls. Replace the placeholder with
the full commit ID you reviewed. Merge the rule into any existing `rules` object.

```json
{
  "schemaVersion": 1,
  "rules": {
    "restrictedApis": {
      "base": "<full commit ID>",
      "apis": ["eval", "exec"],
      "include": ["src/*"],
      "exclude": ["src/reviewed_wrapper/*"]
    }
  }
}
```

Only `base` is required. Omit `apis` for both calls or supply a nonempty list of
unique supported names. Omit both patterns to inspect every in-scope Python file.
Patterns use case-sensitive repository-relative paths with forward slashes.
`*` can cross directories. Exclusion wins and applies only to this rule.
Each excluded path creates a review exception. Remove the sample exclusion unless
you intend to approve it. The `.py` suffix itself ignores case.

1. Check `dune rules` for contract 1 support before changing the adapter.
2. Run `dune check --mode inventory` for existing calls, then `dune check` and
   `dune check --mode staged` to review what would fail. Violations cause exit 1
   in these last two modes. Advisories alone exit 0. Inventory remains advisory.
3. Review the base, API selection and exceptions in the agent-specific approval
   preview. Each adapter edit requires renewed human approval for Stop.

The scanner parses UTF-8 source (including BOM) without importing it. It recognizes
`eval(x)`, `exec(x)`, `builtins.eval(x)`, `builtins.exec(x)`, `import builtins as b`
and explicit imports such as `from builtins import eval as read`. It tracks simple
shadowing and reassignment in source order. Each changed call span counts, even
when only an argument line changed. An unchanged call also counts if its import
now resolves to a restricted API. Matching unchanged calls stay grandfathered.
If an old file cannot be parsed, no call in the new version receives that exemption.

### How Python names are resolved

| Static outcome | CLI and Stop behavior |
|---|---|
| A selected builtin is the only resolved target | Report in `rules.restrictedApis.violations`. New calls block normal and staged checks. |
| A parameter, capture or other unrelated binding shadows the builtin | No restricted-call finding. |
| A selected builtin is one of several possible targets | Report the possible API in `rules.restrictedApis.advisories`. Stop includes the count and up to five examples in `systemMessage`. These entries never request continuation or change a pass into a block. |

The same scope and API filters apply to both lists. Each category is compared
independently with the base. A call that becomes confirmed after a binding edit
can block even if it was advisory at the base. Existing parse and snapshot
errors remain violations.

The scanner evaluates exception types before binding their targets. Cleanup
deletes the target. At module scope this can expose a builtin, in a class it can
expose a module binding, and in a function a cleared local stays unbound.
For comprehensions, the first iterable uses the enclosing scope. The remaining
expressions skip class locals. Match captures shadow names in guards and bodies.

The scanner joins alternatives from if/else, conditional expressions, short-circuit
operands, zero or one loop iteration, match cases and ordinary try/handler paths.
It keeps at most four meanings per name (eval, exec, builtins module, other).
It deliberately does not evaluate conditions. Even `if False: eval = str` followed
by `eval(x)` produces an advisory. A later unconditional binding can settle the name.

This bounded analysis does not model general reachability, early exits, repeated
iterations, exact exception paths, exception-group sequencing, nonlocal effects,
late bindings, wildcard imports, assignment aliases or dynamic lookup. Unsupported
patterns may produce missed or spurious results without an advisory. Other objects'
methods, `ast.literal_eval`, `compile` and subprocess calls are outside this rule.
It does not inspect shell activity.

## Stage 2B Python rules

Merge either or both rules into the adapter. Replace the placeholder with a
full reviewed Git commit ID. Each rule is independent and contract 1.

```json
{
  "schemaVersion": 1,
  "rules": {
    "exceptionHandlers": {
      "base": "<approved commit>",
      "include": ["src/*"],
      "exclude": ["src/approved_handlers/*"]
    },
    "restrictedDelays": {
      "base": "<approved commit>",
      "include": ["src/*"],
      "exclude": ["src/retry/*"]
    }
  }
}
```

Only base is required. Scope lists must be nonempty string lists. Omitted include
means all paths. Exclude wins and belongs only to that rule. A directory named
retry or test has no special meaning. The example exclusions grant broad path
exceptions, so review or remove them. Approval previews show both scopes.
Unknown fields are rejected. These rules are never drafted by init.

| Rule | Blocking | Advisory | Outside the detected patterns |
|---|---|---|---|
| exceptionHandlers | Handler body consists entirely of pass and standalone ellipsis | Exactly one continue, return, or return None | Raising, propagation, recovery, cleanup and substantive fallback |
| restrictedDelays | Confirmed time.sleep, module alias or explicitly imported sleep alias | A time.sleep target is one possibility of an ambiguous binding | asyncio.sleep, joins, condition waits, process waits, event waits and Agent commands |

Exception matching uses AST nodes for bare, typed and Python 3.11/3.12 except-star
handlers. Comments and formatting do not conceal a placeholder. It examines each
nested handler independently. Logging-only detection is deferred because a method
spelling alone cannot establish logging semantics. A substantive handler is not
proof of correct recovery, and a matched placeholder is not proof of a runtime bug.

The delay rule reuses the restricted API binding visitor with a separate target.
An unimported bare sleep or an unrelated method is not a confirmed time.sleep
call. It inherits the documented bounded branch joins and dynamic/late-binding
limitations. It never runs source or infers that a delay is unnecessary.

Normal inspects disk and HEAD independently. Staged reads index source blobs.
Both compare to the rule's approved base, which commits never move. Inventory
reports all occurrences on disk and remains advisory. Adapter data still comes
from the working tree, even in staged mode. Pre-commit policy selection and
unknown extension disclosure remain deferred.

Occurrence identity is start line, UTF-8 AST column, ending line and pattern kind.
A handler spans its except header through its entire body. A delay spans its
entire call expression. Unchanged spans map one-to-one through matching raw
lines in the base and retain an exemption only when their category and kind
also match. Editing a handler body from recovery to pass is therefore detected.
An import-only edit can introduce a confirmed sleep call on an unchanged line.
An advisory baseline cannot exempt a newly confirmed violation. Edits inside a
span, including formatting, may make it newly reportable. Equal normalized
CRLF/LF renames use the existing one-to-one exemption, within the same scope and
language classification. Parse failure in the old version grants no occurrence
exemption to the new version.

Violations and advisories appear in separate lists under each rule. Advisories
use Stop systemMessage and never independently block or request continuation.
Review actual recovery or synchronization needs and explicit exceptions. Do not
substitute another meaningless operation to evade the pattern.

## `dune init`

Deterministic, read-only until confirmed; nothing is approved or executed, and no LLM is used.

- **comments**: base is the current `HEAD` (never refreshed later). Enabled only for supported
  languages (`.py .java .go`); `.ts`, `.js`, `.sh` and other unsupported languages are listed
  as reported-but-not-enforced. No supported language or no commit yet: left pending.
- **sha256**: proposes governance documents (`CONTRIBUTING`, `GOVERNANCE`, `SECURITY`,
  `CODEOWNERS`, workflows), acceptance scripts, build configuration and test files
  (first 100) with their SHA-256. `AGENTS.md`, `CLAUDE.md`, `.gitignore` and the adapter
  are never pinned: Dune writes them, so pinning would be circular. Files with CRLF are
  warned about. Adjust with `--pin GLOB`, `--unpin GLOB`, `--skip comments|sha256|evidence`,
  `--comments-exclude GLOB`.
- **evidence**: reuses existing mechanisms only: `unittest` or `pytest` tests, `package.json`
  `test`/`build` scripts (root: `npm test`, `npm run build`; nested such as `frontend/`:
  `npm --prefix frontend test`, `npm --prefix frontend run build`), and `*accept*.py` scripts,
  with `covers` from the source and test directories. At most 6 commands are proposed and
  the rest are listed. Ambiguous runners and shell acceptance scripts are listed as pending,
  not enabled. A command beginning with a path (for example `.venv/bin/tool`) is resolved
  against the project root, never the caller's directory. Records live in
  `.dune-evidence/`, appended to `.gitignore` when not already ignored (shown in the
  preview). Commands run only through `dune record` after approval.

Rules that are not ready are never written, so they are never reported as active.

## Approval

`dune approve` prints the full adapter/checker/guidance hashes, the rule contracts, the rules,
each pinned file and its hash, the evidence commands and the current approval status. After the
confirmation the Core reads the files again and refuses (`changed after the review; nothing approved`) unless
every byte equals the previewed approval snapshot, so an edit to the adapter, checker or any guidance file during the
prompt cannot be approved unseen. The review text, the analyzer pins and contracts it shows, the semantic validation
and the stored proof all come from that one snapshot, and the proof stored is the one the human confirmed. A refusal
runs no project code and leaves the approval store untouched. Approval needs an
interactive terminal and the typed word `approve`; there is no `--yes`, so an unattended
caller cannot approve. Install, update and init never approve. Native Codex/Claude trust
is separate and never granted by Dune.

## Deploying a project on a new machine

```powershell
git clone <repo> ; cd <repo>
dune install --agent claude --global      # or --project; once per machine/agent
dune diagnose                              # what is missing and the next command
dune approve --agent claude
dune record --agent claude
```

The committed adapter carries the governance baseline (comments base, pins, commands).
Approval, evidence records and native trust stay on each machine; nothing is copied.
The installed command is verified by a test that pip-installs into an isolated venv, deletes the
source tree and runs `dune` from another directory.
`diagnose` names: the comments base missing from history (shallow clone: `git fetch --unshallow`),
pinned files that differ only by line endings (fix checkout `eol`/`autocrlf`; do not re-pin),
changed or missing pins, missing executables and `node_modules`, and stale or absent evidence.
Evidence commands resolve like a shell would (`npm` finds `npm.cmd` on Windows).

## Local Git queries in read-only commands

Dune resolves Git to an absolute executable before invoking it. Empty and relative PATH entries,
the current directory and the detected project tree are excluded, including resolved link
targets. A deployment probe can supply its selected absolute Git path. Use trusted tool
directories outside the project. Without a repository marker, Git may live below a
non-repository working directory, but never directly in it. If a home directory is
itself a checkout, its entire tree is excluded. Put a trusted Git outside that
checkout or the hook will report an incomplete check. Local queries disable the filesystem
monitor, optional locks, replacement objects, signature display, prompting, lazy fetch and
transport protocols in the child only. They do not run a project checker or request a refresh
to fill missing history. Use a trusted Git installation and environment. This is not a sandbox
for an untrusted Git binary, host configuration, filesystem driver or concurrent writer.

A completed `diagnose` report exits 0 even if a project fact is unavailable. Inspect
`deployment.issues`. The tracking flags are null when Git cannot establish them. Missing
history, a damaged index, and a failed query are not proof of an untracked file. When repository
metadata prevents identification of the root, the adapter and approvals are unavailable.
An ordinary non-repository or a fatal command error still exits 1 with a diagnostic on stderr.
The field `invalidRegistrations` names broken entries even outside the selected project. The
overview and batch update preview report `invalid-registration` on the affected scopes. A
single-scope update preview rejects an invalid entry with a named error. Malformed JSON or
invalid container types can still prevent the report. No write uses partial enumeration.
Policy discovery treats unknown tracking as an incomplete report. Preview may refuse a draft
if its inputs cannot be read safely. Fetch or repair history separately with authorization.

### Full and partial Git clones

Stop, SubagentStop and the CLI use the same local Git reads. A normal clone and a
partial clone with the required commits, trees and blobs available locally can both
complete. A promisor or filter setting is a hint. It never proves an object is absent
or present. An unreadable configuration leaves the clone type unknown.

Use `dune diagnose --project <root>` and then `dune check --project <root>` for
the actual rules. Also check staged mode before relying on the index. Diagnosis
alone does not verify all historical blobs. An unavailable required object leaves
the check incomplete. Staged checks retain other findings alongside an unreadable index blob.
Policy history cannot classify an unavailable historical tree or blob as invalid policy.
Dune does not fetch or change Git metadata to recover it.
Preserve uncommitted work and ask the owner to check the remote and history, then
restore the required objects separately from a trusted source or prepare a full
clone. Repeat diagnosis and the intended checks. A new checkout requires its own
trust and approval review. Never copy approvals or treat an incomplete check as success.

### Worktree recovery

Use the [Stop gate table](stop-gate-01.md#owner-recovery) for a missing Git root.
Name the exact project root for project removal and explicit release. A parent
checkout is never an implicit substitute for lost project metadata. Restore
metadata before removing guidance. Stop never releases or approves a project.

### Redirected output

Both Python console entry points (`dune` and `dune-hooks`) emit UTF-8 on redirected streams.
JSON escapes non-ASCII characters and preserves the decoded path. Usage errors go to stderr
with exit 2. For diagnostic failures the front end uses stderr with exit 1 and the lower-level
entry point emits its incomplete JSON on stdout with exit 1. Hook responses retain their
existing exit and payload rules. See [recovery status](versioning.md#reading-a-recovery-refusal).
