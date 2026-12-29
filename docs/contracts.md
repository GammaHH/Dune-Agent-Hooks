# Execution contract

Adapters contain `schemaVersion: 1`, a project-relative `checker` or built-in
`rules` (or both), optional
integer `timeout` (1–50 seconds, default 45), and optional unique project-relative
`guidance` filenames. Every named file must exist inside the current resolved
Git root. Absolute paths, Windows drive/root paths, traversal and resolved escapes
are rejected. See `examples/adapter.json`.

The core selects the current repository/worktree from the event's absolute `cwd`.
It reads no project Python imports itself. The approved checker is executed in
the project root, with `--agent codex` or `--agent claude`, without a shell.
Checkers may import their project libraries, as in the seed. No event JSON is
forwarded to the checker: this preserves the seed interface.

Checker stdout must contain exactly one object. Empty output, logs mixed with
JSON, duplicate keys, non-finite numbers, arrays, unknown fields, invalid types,
nonzero exit, timeout, or changing adapter/checker bytes are incomplete validation.
Stderr is diagnostic and does not imply failure by itself.

Allowed output fields:

| Field | Contract |
| --- | --- |
| `decision` | `"block"`, or omitted |
| `reason` | Nonempty string required with block; otherwise omitted |
| `continue` | Boolean; false stops the loop |
| `stopReason`, `systemMessage` | Strings |
| `suppressOutput` | Boolean |

`{}` is success. `{"decision":"block","reason":"fix diagnostics"}` requests a
continuation. If `stop_hook_active` is true and validation is still blocked, the
core returns `continue:false` with the unresolved reason. Infrastructure errors
and missing approval return `continue:false` with explicit incomplete acceptance;
this terminates processing and does **not** certify the project.

Only Stop/SubagentStop are installed. Interrupt payloads pass without executing
project code. A KeyboardInterrupt while running produces an incomplete/manual
interruption response. Unknown/malformed events fail closed at the core contract.

## Rule contracts: supported, selected and approved

Three different things share the word "contract"; only the first exists today.

| Term | Meaning | Where |
| --- | --- | --- |
| **supported** | The highest behaviour number this Core implements for a rule (`core.RULES[rule]['contract']`, shown by `dune rules`). | Core |
| **selected** | The behaviour the project asks for. Today a project can only select by writing an optional field (for example `comments.onUnchecked`); an absent field always means the legacy behaviour. | adapter bytes |
| **approved** | The exact adapter bytes (and, for a rule whose supported contract is above 1, `dune:rule-contracts`) a person approved. | `approvals.json` proof |

Rules for any later change:

1. **A global contract bump is not an opt-in.** Raising a supported number changes the approval proof of every
   adapter that uses the rule (`dune:rule-contracts`) and would change their verdicts at once. Reserve it for an
   incompatible semantic change that must be re-approved everywhere.
2. **Opt-in behaviour is a new optional field or a new rule.** Contract 1 adds nothing to the proof, so approvals made
   before this mechanism stay valid; an adapter that does not use the field keeps the same bytes, the same proof and
   the same verdict. Using the field changes the adapter bytes, so it is approved like any adapter edit.
3. **Old Cores fail closed.** An unknown rule or field is rejected (`validate_rules`) and the Stop hook reports
   incomplete; it is never ignored.
4. **Selected contract numbers are deferred.** If a verdict-changing behaviour ever needs per-project versions, a
   `rules.<name>.contract` field (absent = 1) would be the *selected* number, bound by the adapter hash, accepted only
   when it is not above the supported number, and added to the proof only when above 1. Stage 1 implements none of
   this and keeps one supported number per rule.

## Dependency boundaries contract 1

`dependencyBoundaries` is a new rule at contract 1 (see [boundaries](boundaries.md)). It adds no rule-contract
number to the approval proof by itself; selecting the `js-family` analyzer adds `analyzer:js-family` exactly as in
Stage 6. Adapter schema 1, every existing rule contract and proposal schemas 1 and 2 are unchanged, and an older Core
rejects the unknown rule name, so an adapter that uses it fails closed there. The `js-family` pack gains the
`imports` capability (pack version 1.1.0, analyzer contract 1, protocol 1): a request with capability `imports`
returns, per file, `{"id", "status": "ok", "imports": [{"specifier", "line", "kind", "literal"}]}` or a
`parse-error`; `kind` is one of `import`, `export`, `import-equals`, `import-type`, `require`, `dynamic-import`, `line` is a whole
number inside the file, and `literal` is true exactly when `specifier` is a string. Any other shape is
`invalid-output`.

## Stage 2B rule contracts

Stage 2B adds independent exceptionHandlers and restrictedDelays contract 1.
Schema 1 and all existing contracts stay unchanged. Adapters omitting these rules
retain their proofs and verdicts. Adding, editing or removing a rule changes the
adapter digest and requires explicit review and approval. Contract 1 adds no
separate proof entry. Older Cores reject the unknown rules. Restore a compatible
policy and verify approval when rolling back.

## Restricted APIs contract 1

`rules.restrictedApis` is opt-in. It uses the existing source snapshot and
one-to-one rename semantics with its own base and scope. See the
[Python rule](cli.md#python-restricted-apis). Adding, removing or editing it
changes the adapter digest. Contract 1 adds no separate proof entry.
Existing adapters retain their verdicts and proofs. Earlier Cores reject the
unknown rule. Before rollback, restore a compatible policy and verify approval.
No change to comments contract 2 or the native response format is required.
During pre-release review, contract 1 gained separate non-gating `advisories`
for ambiguous calls. Only confirmed calls enter the restricted-call violation
list. Stop uses the existing `systemMessage` field for advisories, including
when a separate violation blocks acceptance.

## Comments contract 2

Stage 1.1 changes the supported `comments` contract globally. The adapter schema stays at 1.
On Core upgrade the proof gains `dune:rule-contracts` for comments. Every earlier approval
using comments becomes stale, even for projects without affected files. Stop requires renewed
human approval per root and agent. Updates never grant approval. Adapters without comments
keep their proofs. Rolling back the Core also requires a matching proof.

| Finding | Previous comments verdict | Corrected verdict | Modes | Contract and proof |
|---|---|---|---|---|
| F1 | Any matching base blob could exempt copies and unrelated suffixes | Only eligible removals exempt one matching destination each | normal, staged | 2, reapprove |
| F2 | Mixed case could miss Python comments or flag Go directives | Lowercase extension dispatch matches reported capabilities | normal, staged, inventory | 2, reapprove |
| F3 | Lexical scans could accept NUL | Explicit parse finding for NUL in governed text | normal, staged, inventory | 2, reapprove |
| F4 | Same-line occurrences collapsed | Report each occurrence, still advisory | inventory only | No independent proof change, ships with 2 |

Each of HEAD, working tree and index has its own removal counts. Within the configured scope,
group removed regular base files by lowercase suffix and exact bytes after CRLF-to-LF conversion.
For each new destination in Python string path order, consume one available match. Multiple
identical sources are interchangeable. Git cannot establish intent here, so an unrelated
deletion of identical content can count as a move. A retained source contributes nothing.
Any excess, edited or differently classified destination is new. No similarity threshold applies.
Unchanged base content retains the normal baseline exemption. Java and Go use lexical scanning.

## Lifecycle state model

Stage 5 distinguishes six states without adding any: supported rules (the Core's `RULES`), selected
rules (the working-tree adapter), approved policy (the recorded proof), installed Core (release copies
in the Dune home), rule contract versions and historical configurations (Git commits of the adapter).
Git history never grants approval: a restored or modified adapter is authorized only when its current
proof equals the recorded proof. Proposal schema 2 (adds `history`; actions `disable`, `restore`,
`rollback`) lives outside adapter schema 1 and the approval proof. Adapter bytes, rule contracts and
Core bytes are unchanged. See [rule lifecycle](lifecycle.md).

## Analyzer protocol 1

Stage 6 adds an opt-in analyzer protocol outside adapter schema 1 and every rule contract. Selecting
`rules.comments.analyzers` (analyzer, parser and the SHA-256 of one parser file) adds `analyzer:<id>` to the
`dune:rule-contracts` proof digest. A Core without the analyzer table rejects such an adapter; adapters that do not
select analyzers keep their exact proofs. Availability (Node and a parser package exist), selection (the adapter) and
authorization (an approved current proof) are separate, and only three entries ever start one, each on an approved
adapter snapshot: the Stop hook, `dune check --analyzers` and `dune policy syntax`. The proof binds the adapter bytes
(with the pin), checker and guidance files and the contract numbers, not Core bytes or Node. A selected analyzer that
cannot run is a blocking finding, never a pass (`inventory` never gates because of findings and exits 0 when the check
completed; an authorized analyzer that did not finish, like any operational error, exits 1 and keeps the partial report). The loader refuses every module but the one pinned parser file; that is not
an operating-system sandbox. The analyzer contract is 3 (analyzer contract 3: `analyzer:js-family` = 3 in the proof);
protocol 1 and every rule contract are unchanged. The pack is a prerelease, so no published approval exists, but a
proof recorded against contract 1 or 2 is no longer current and needs explicit re-approval; adapters without analyzers are
unaffected. See [analyzers](analyzers.md).

### Approval snapshot lifecycle

`dune approve` takes one validated snapshot of the adapter, checker and guidance. The review text, the semantic
validation, the analyzer pins and rule contracts shown, and the proof all derive from that one snapshot. After the
human confirms, the files are verified against the snapshot again (adapter bytes, checker and guidance hashes, the
reviewed proof); on any difference the result is `nothing approved`: no project code ran, and the approval store is not
touched. Otherwise the reviewed proof is stored, never a proof recomputed from later bytes. `dune record` and the
analyzer entries use the same rule (one snapshot, re-verified before each command or analyzer starts). Verification
narrows the window; it does not make a hostile concurrent writer safe, and neither the loader restriction nor any
operating-system sandbox replaces it.

## Trust boundary

Stage 3 adds proposal schema 1 outside adapter schema 1. Proposals have no
approval authority. Their adapter/capability digests reject stale review inputs.
Only the named rule can change, with explicit reasons for policy scope,
baseline or removal edits. Structural validation does not establish intent,
acceptance or native execution. All existing rule contracts and approval
proofs remain unchanged. New CLI code does not automatically update pinned
deployed Cores. See [the Skill workflow](skill.md).

Dune approval is an explicit **project-execution** authorization, separate from
vendor hook trust. It is scoped to canonical root and agent, records hashes of
adapter, checker and guidance, and must be renewed when they change. It does not
sandbox the checker, approve its dependencies individually, or prevent a hostile
writer racing execution. Review the project and its dependencies before approval;
do not approve an adversarial concurrently changing worktree. Unapproved checkers
are never executed, including under Claude's globally installed hook.

Codex native project trust is additionally read from the explicitly selected
Codex home's `config.toml`. Dune never writes that file or synthesizes a
`trusted_hash`. Native review/enabled state must be inspected using native `/hooks`.
`diagnose` reports declaration counts, pinned-core integrity, known global disable
flags and Dune approval, and explicitly cannot attest native trust/execution.

Codex definitions use POSIX `shlex` quoting and a PowerShell `commandWindows`
override. Claude uses executable `command` plus an `args` vector and
`onFailure:"block"`. See the official [Codex hooks reference](https://learn.chatgpt.com/docs/hooks)
and [Claude hooks reference](https://code.claude.com/docs/en/hooks).
Claude's failure policy is documented as having no effect on Stop/SubagentStop;
Dune therefore returns structured incomplete JSON on handled infrastructure
failures. A missing Python executable or killed process cannot provide that JSON.
No claim of fail-closed native behavior is made for such startup/process failures.

The [Stop gate decision table](stop-gate-01.md) defines root discovery,
uncertain identities, cancellation and manual recovery for both agents.

## Acceptance boundary

Tests execute the CLI, Git/worktrees, checker processes, POSIX shell on Linux,
PowerShell quoting, and Claude's exec-form argv. They prove fixture and contract
behavior, **not** real agent lifecycle behavior. Native loading, exact-definition
review, disabled/untrusted declarations, Stop/SubagentStop, continuation, and
manual interruption must still be observed in separately authorized isolated
native sessions. This development session never invokes Claude model runtime.
