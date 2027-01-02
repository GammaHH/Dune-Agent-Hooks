# Changelog

## Unreleased - CLI distribution

- Discover signed releases on request with `dune upgrade`, or verify one offline with `--bundle`.
- Add a per-user Windows x64 installer that carries its own Python and keeps hook interpreters in place.
- Prepare WinGet manifests from the same installer. Nothing has been submitted.
- Keep online upgrades closed until a production trust root is reviewed into `trust.py`.

## 0.3.0-rc.4 (unreleased) - Decision evidence and recovery

- Record private per-invocation decisions and correlate isolated event evidence offline.
- Promote installations to schema 2, report older registered Cores and surface native review requirements.
- Guard cached commands against a missing or modified release. Close both hosts before rollback.
- Cover competing recovery journals, interpreter drift and Git missing-object paths.

## 0.3.0-rc.3 (unreleased) - Installation integrity and Stop recovery

- Report incomplete previews by scope, blocked recovery, interpreter drift and competing definitions.
- Check distribution identity, new scope ordering and verified bytes before replacement.
- Verify writes and restores, record interrupted rollback and preserve independent edits.
- Return a terminal response on validation exceptions and report excessive Python nesting per file.
- Exercise submodules, directory aliases, Git 2.43 partial history and deployment tooling in regression.

## 0.3.0-rc.2 (unreleased) - Missing path diagnostics

- Preserve the existing missing-project errors in both CLI entry points. Missing event directories remain incomplete.
- Explicit project removal and release require an exact root. The CLI refuses a path through a junction or symlink.

## 0.3.0-rc.1 (unreleased) - Stop gate

- Report uncertain Git identity through the existing incomplete response. Verify bare repositories independently.
- Prevent parent substitution on project removal and release. Support explicit retirement of an orphaned approval.

## 0.2.2-rc.1 (unreleased) - Local Git object checks

- Preserve the Git dispatch name with a checked absolute executable.
- Explain missing objects without fetching. Retain other staged findings and distinguish incomplete policy history from invalid content.
- Verify negative control baselines, separate assertion and error evidence and add outward-link coverage.

## 0.2.1 (unreleased candidate) - Diagnostic and deployment hardening

- Restrict shared Git reads to local objects without invoking filesystem monitors. Report unavailable tracking separately from unrelated hook and CLI health.
- Both console entry points emit ASCII-safe redirected JSON. Recovery diagnostics distinguish missing and modified bytes from invalid registrations.
- Check tool origins in Windows deployment probes and the rollback rehearsal. Report required tool failures as BLOCKED JSON and require a quiet installation window.
- Core bytes changed without a rule, schema or analyzer contract change. Existing installations are not updated by this change.

## 0.2.0 (unreleased candidate) - Deployment readiness (D01-D04)

- **Changed meaning:** `policy review` sets `enforceable` to false when a selected analyzer has no parser, no Node, a wrong pin or an all-zero pin. The former meaning (a built-in rule contract exists) is now `ruleContractSupported`. The new `readiness` object separates contract, schema, analyzer availability, parser pin, approval and runtime readiness. Review still executes nothing.
- Verify installed Core bytes against the release directory. Suppress batch update advice for mixed unsafe orders and distinguish Git query failures from an untracked adapter.
- **Changed meaning:** `updateAvailable` is true only for a provably newer Core. Different bytes alone no longer count. `update` and `install` refuse a downgrade, and refuse a Core of unknown order unless it is named with `--accept-core`. See [versioning](docs/versioning.md).
- `diagnose` lists every `dune` on PATH with its Core identity and warns about duplicates and older commands. The approval text warns when a pinned analyzer cannot run.
- `init` and `diagnose` report whether Git tracks the adapter, which ignore rule matches it, and whether policy history and rollback are available.
- Redirected output is always UTF-8, and JSON is ASCII-only, whatever the host locale.
- The Core bytes and version change. No rule, adapter schema or analyzer contract changes, so existing approvals stay valid. Native hook review is needed after an update.

## Unreleased - Stage 8B Type-1 duplication evaluator (evaluator only, PROVISIONAL)

- Stage 8B non-blocking remediation and evidence reconciliation (delta from the head aaf3673): true-limit boundary tests (files, windows, bytes), a corpus-level limit now names its side in `incomplete`, purity tests (static call-site scan plus dynamic sentinels), net-count and f-string-token characterization with PEP 701 limits, durable controls (42 duplication controls on 3.12). Unicode vector `39907252...` is NOT REPRODUCIBLE from the supplied evidence; local Python 3.11 NOT RUN; decisions on the f-string token model and net count are awaiting the CTO/HH. REMEDIATION CANDIDATE - awaiting independent delta review, not accepted.
- Stage 8B independent review remediation (delta from `3a6a7c7`): physical line endings (LF, CRLF, CR, mixed) no longer change items, fingerprints or ranges; the 1 MiB limit applies to actual bytes for text and bytes alike; `duplication_findings` now returns `status`/`complete` plus Base and Current per-file statuses and an `incomplete` list, and an incomplete result is never `ok`; lexically malformed input (including stray characters that 3.12 tokenizes as ordinary tokens) is `parse-error` on 3.11 and 3.12; an f-string is one literal token on both versions; region aggregates are named `maxCurrent`/`minBase` with every member's own counts.
- Add the deterministic Python Type-1 duplication evaluator to `core.py` (formatting-insensitive exact token fingerprints over logical-line windows, occurrence counting against the approved base, limits). Not wired to any rule, hook or approval proof; rule integration and other languages are conditional. See [duplication](docs/duplication.md).

## Unreleased - Track C cross-rule invariant tests (PROVISIONAL)

- Add `tests/test_invariants.py` (22 tests) and eight mutation controls covering invariants INV-01..INV-10 with `comments` and `dependencyBoundaries` selected together; see [invariants](docs/invariants.md). No source change: no new defect was found.

## Unreleased - Stage 8A complexity evaluator (evaluator only, PROVISIONAL)

- Add the deterministic Python complexity evaluator to `core.py` (cyclomatic, nesting, length, parameters, lexical function identity, explicit thresholds, opt-in base-relative ratchet, resource limits). It is not wired to any rule, hook or approval proof yet; rule integration and JavaScript are conditional. See [complexity](docs/complexity.md).

## Unreleased - Stage 7 dependency boundaries (stacked on Stage 6)

- DAH-B-05: the file-name prefilter of the asset recheck is removed. Adding a forbidden asset or removing a non-source file re-judges every JavaScript-family importer in scope, so an escape sequence in a specifier or an alias that names the file itself can no longer hide a new forbidden edge (HEAD, Index and Working Tree each judged on their own; failures, limits and an exhausted budget still block). Provisional until the final integration with the accepted main.
- Acceptance remediation wave 2 (Track B, provisional on Track A ec9ca6d merged as 010f760, analyzer contract 3): HEAD is re-judged as its own snapshot (an uncommitted deletion cannot hide an edge committed in HEAD), the recheck eligibility follows what the resolver can reach (assets by written name), an unchanged file with a NUL byte at the base is not blocked by an unrelated move while changed, unreadable and analyzer failures always are, and a Python absolute import of a project file outside the declared roots is unresolved instead of external. Residual risks of the static resolver are documented.

- Add the `dependencyBoundaries` rule (contract 1): directional import boundaries between project areas with
  an explicit `allow` interface, rule-local scope, an approved `base` and baseline tolerance for edges that already
  existed, Python source `roots`, JavaScript `aliases`, and `onUnresolved` (`report` by default). Python imports use
  the standard library parser; JavaScript-family imports use the new `imports` capability of the opt-in `js-family`
  analyzer (pack version 1.1.0, analyzer contract 3 after the Track A merge). Failure semantics match Stage 6: a selected, authorized analyzer
  that cannot run blocks; an unauthorized one leaves files unchecked. See [boundaries](docs/boundaries.md).
- Core bytes change again. Adapter schema 1, existing rule contracts and proposal schemas are unchanged; an older Core
  rejects an adapter that selects the new rule. Acceptance is conditional on Stage 6 (PR #16).
- Existing ESLint, Ruff and dependency-cruiser configuration is never read, edited or weakened.
- Stage 7 remediation (provisional integration): the approved base and each current snapshot resolve imports against
  their own file lists; an importer unchanged since the base is judged again when a project file it could resolve to
  was removed, moved or (matching a forbid pattern) added; baseline tolerance counts occurrences, so a second import of a
  tolerated target or a second non-literal dynamic import is new; every path in the rule must be canonical (no `./`,
  trailing `/`, `..`, empty segments or surrounding whitespace) or the adapter is rejected; a file outside every
  `from` scope is never read as a finding; two different pins for one analyzer in one adapter are rejected, and the
  approval text lists the analyzer contracts of both rules.
## Unreleased - Stage 6 analyzer protocol and JavaScript-family pack

- Add analyzer protocol 1 and the opt-in `js-family` pack: parser-based comment inspection for
  `.js .cjs .mjs .jsx .ts .cts .mts .tsx` through `rules.comments.analyzers` (see [analyzers](docs/analyzers.md)).
  The Core still works without Node or any parser; adapters that do not opt in behave exactly as before.
- Availability, selection and authorization are separate: the adapter pins the SHA-256 of one CommonJS `@babel/parser`
  file, the approval proof binds it, and only the approved Stop hook, `dune check --analyzers` or `dune policy syntax`
  runs it, each on one adapter snapshot whose bytes are re-verified before every analyzer starts. A missing, changed,
  incompatible, failing, timed-out or invalid analyzer blocks, also for deletion-only changes; it is never a pass.
- Review remediation: the parser file is the only module the analyzer loads (a loader restriction, not an OS sandbox);
  each of the eight extensions has an explicit module format and `.mts`/`.cts` TypeScript rules; comment scans and
  syntax comparison share one input limit; requests are limited by serialized size; stdout and stderr are read with
  bounds; timeout and cancellation are defined for Windows and Linux.
- Acceptance remediation wave 2, Track A (analyzer contract 3, protocol 1): the Node executable is found by a trusted
  `PATH` walk that never searches the working directory, ignores empty and relative entries and refuses any executable
  inside the project (links and junctions followed), `node.exe` only on Windows (DAH-A-01); `.cts` top-level
  `await using` is `cannot parse` (DAH-A-02); the generated analyzer script is `analyzer.cjs`, independent of any
  surrounding `package.json` `type` (DAH-A-03). The contract bump deliberately makes approvals recorded under contract 1
  or 2 stale (re-approval needed); adapters without analyzers keep their exact proofs and nothing clears `approvals.json`.
  Node trust remains an external deployment assumption; the bare-name Git lookup is recorded as separate technical debt.
- Round 2 remediation (analyzer contract 2, protocol 1): files that need no analysis (rename exemption, unchanged,
  out of scope) are no longer sent to the analyzer, and an analyzer failure is never masked by a rename or the
  baseline; `dune approve` uses one validated approval snapshot and stores only the proof the human confirmed (a change
  during review refuses with nothing approved); an interrupted or timed-out exchange kills and reaps the direct child
  and shares one grace deadline between its reader threads; `.cts` top-level await is `cannot parse`. The pack's
  analyzer contract is now 2: this is a prerelease, so no published approval exists, but approvals recorded against
  contract 1 are stale and need explicit re-approval. Adapters without analyzers, every rule contract and every schema
  are unchanged. Inventory never gates because of findings (exit 0 when the check completed); an authorized analyzer
  that did not finish (or any operational error) exits 1 with the partial report kept (`analysisIncomplete`); unchecked
  or unauthorized analysis still exits 0.
- Add `dune policy analyzers` (read-only availability and pin) and `dune policy syntax` (normalized syntax comparison,
  which is not behavioural equivalence). Read-only `check`, discovery and proposal review execute nothing.
- Core bytes change; adapter schema 1, every rule contract and proposal schemas 1 and 2 are unchanged, so existing
  approvals of adapters without analyzers stay current. `policy compat` knows the analyzer table of installed Cores.
- Tests: synthetic protocol analyzers plus a real `@babel/parser` integration (pinned in `tests/parsers`, provisioned by
  `npm ci --ignore-scripts` in CI and `tools/Invoke-Regression.ps1`), and mutation controls for each behaviour.
## Unreleased - Stage 5 rule lifecycle

- Add read-only `dune policy inspect`, `history`, `compare`, `compat` and `rollback`
  (see [lifecycle](docs/lifecycle.md)). Git history of the adapter is the only history.
- Add proposal schema 2 with `history.commit` and the reviewed actions disable, restore and
  rollback. Schema 1 proposals are unchanged. Older CLIs reject schema 2.
- Historical approval never authorizes a restored policy; the current Core proof decides.
- Core bytes, adapter schema 1 and every rule contract are unchanged, so no approval is invalidated.
- Historical adapters are classified structurally-valid only after every JSON-level check of the Core,
  including checker, guidance and the checker-or-rules rule, and are labelled structure-only.
- Adapters are read by exact path and Git mode: symbolic links, gitlinks, directories and look-alike names are never parsed.
  Installed Core paths are resolved, so a linked release folder is reported as outside the releases folder.

## Unreleased - Stage 3 canonical Skill

- Add one canonical explicit-invocation Skill and generated Codex/Claude staging artifacts.
- Add read-only policy discovery and schema 1 proposal review with diffs,
  stale-input checks, explicit change reasons and prospective built-in diagnostics.
- Preserve existing approval, source rule contracts and model-independent Core.
- Keep native Skill acceptance and natural-language quality evaluation manual.

## Unreleased - Stage 2B Python handlers and delays

- Add independent opt-in exceptionHandlers and restrictedDelays rules at contract 1.
- Block pass/ellipsis-only handlers and confirmed time.sleep calls, with
  non-blocking continue/return-None and ambiguous binding advisories.
- Reuse source snapshots, approved baselines, human approval and native responses.
- Defer logging-only semantics and Agent operation governance.

## Unreleased - Stage 2A Python restricted APIs

- Correct exception target lifetimes, exception type evaluation, class
  comprehensions and pattern captures. Report ambiguous bindings separately
  without blocking or triggering continuation.

- Add optional `rules.restrictedApis` contract 1 for Python eval and exec,
  including explicit builtins and statically resolved import aliases.
- Support normal, inventory and staged checks, Stop, approval previews,
  diagnostics and generated guidance. Keep existing adapter defaults and proofs.

## Unreleased - Stage 1.1 comments contract 2

- **Reapproval required** for every adapter using comments after Core upgrade. Schema 1 remains valid.
  This supersedes the Stage 1 approval notes below. Other rule contracts stay at 1.
- Match removed sources once per snapshot and extension, treating CRLF and LF alike.
  Scan copies, excess destinations and edited moves as new files.
- Apply extension rules regardless of case, preserve Go directives and report NUL as a parse failure.
- List every inventory occurrence while preserving Stop message deduplication.

## Unreleased - structured violations, inventory and staged scopes (Stage 1)

- Rules now produce structured violation records (`rule`, `file`, `line`, `message`, `fix`, `scope`); the hook
  text is the unchanged rendering of them. The Stop hook scope (`normal`) is untouched.
- `dune check --mode normal|inventory|staged`: read-only evaluation of the `comments` rule. `staged` reads exact
  Git index blobs (never the working tree; unmerged entries are violations), `inventory` is a base-independent report.
  It runs no project program, needs no approval and writes nothing. `sha256`, `evidence` and custom checkers are
  reported as not checked.
- Optional `rules.comments.onUnchecked` (`"report"` default, `"block"`): explicit, part of the approved adapter.
  Existing adapters keep their bytes, approval proof and verdicts.
- `dune rules` lists supported modes and policies. `docs/contracts.md` defines supported, selected and approved
  rule contracts. No contract number changed. Core hash changes: update and re-review existing installs.

## Unreleased - `dune` CLI and project initialization

- Add the `dune` command (`dune_hooks.cli`, `tools/Install-Dune.ps1`): default home
  `~/.dune-hooks`, automatic Git/worktree root, explicit `--agent` plus `--global` or
  `--project` for install/update/remove/restore, `update --all`, `diagnose --all`.
  `dune-hooks` is unchanged.
- `dune init` drafts comments/sha256/evidence rules deterministically, previews first,
  never overwrites an adapter, discloses unsupported languages and leaves unreliable
  rules pending. `dune approve` shows hashes, rules and commands and needs a typed
  confirmation on a terminal.
- `dune diagnose` adds a deployment section: missing Git history, CRLF-only pin
  mismatches, missing executables/`node_modules`, stale evidence, next commands.
- `dune rules`, `dune update --check`, `dune restore --all`, version reporting, and
  nested `package.json` drafts (`npm --prefix frontend ...`).
- Core changes (hash changes; update and re-review existing installs): evidence commands
  resolve through `PATH` (`npm` -> `npm.cmd`) and path-like programs against the project
  root; `RULES`/`ADAPTER_SCHEMA` registry whose contract numbers above 1 enter the
  approval proof; `approve(expected=...)` rejects a proof that differs from the review.
- Tests and negative controls run with `HOME`, `USERPROFILE`, `CODEX_HOME` and
  `CLAUDE_CONFIG_DIR` pointed at a sandbox. (A mutated control had previously been able
  to register hooks in the real `~/.claude` through the default agent home.)

## Unreleased - built-in rules and agent guidance

- Add optional `rules` (`comments`, `sha256`, `evidence`) to schema 1 adapters,
  the `record` action, and a generated `CLAUDE.md`/`AGENTS.md` block
  (`--claude-project`, `--codex-project`). Core hash changes; update and
  re-review existing installs. Installing on a project with an adapter now
  writes that document.
- `comments` requires an approved `base` commit; evidence records bind the
  adapter hash and command and must be Git-ignored local files. JS/TS are
  disclosed as unchecked.
- A deleted adapter in a governed root reports incomplete; add `release` to end
  governance explicitly.

## Unreleased - installation overview

- `diagnose --home` alone reports every registered scope, hook integrity, pending
  Core updates, per-root adapter/approval state and recorded approvals.
- `update --registered` updates every recorded scope. Core hash changes; update
  and re-review existing installs.

## Unreleased - Claude project-local scope

- Add `--claude-project`: per-machine `.claude/settings.local.json` registration
  for multiple projects and worktrees from one Dune home, refusing tracked or
  unignored files. Core hash changes; update and re-review existing installs.

## Unreleased - governance diagnostics

- Add one read-only standalone byte-integrity checker with external unapproved
  baseline proposals, exact digest binding and reasoned change/error reports.
- Distinguish working bytes, Git blobs, candidate state and unverified approval
  claims. No production trust root, enforcement or semantic-proof claim.
- Add isolated Git/policy fixtures and guard mutation controls without changing
  the existing portable core, hook behavior or CI acceptance entry points.

## Unreleased - native acceptance preparation

- Add a development-only fresh lab preparer that reuses the portable installer,
  pins core/checker/adapter/guidance and records settings baselines.
- Inspect input integrity and settings changes without launching model runtimes,
  approving native trust or claiming native lifecycle proof.
- Add ten regressions and two guard mutation controls; retain the original
  61 regressions and five controls. Portable core bytes remain unchanged.

## 0.1.0 — candidate

- Migrate the verified generic Dune seed and ten baseline regressions.
- Share one hash-pinned user-level core between Codex and Claude Code.
- Add explicit project-execution approval and native-compatible definitions.
- Remove unsafe legacy ownership skipping; require explicit selective migration.
- Strengthen adapter/output validation, safe updates, recovery and rollback.
- Add isolated CLI/shell/ownership/trust regressions and guard negative controls.
- Add one Windows/Linux PR regression workflow (Python 3.11/3.12).

Native agent lifecycle acceptance remains separate from automated contract tests.
