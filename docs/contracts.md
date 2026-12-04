# Execution contract

Adapters contain only `schemaVersion: 1`, a project-relative `checker`, optional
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

## Trust boundary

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

## Acceptance boundary

Tests execute the CLI, Git/worktrees, checker processes, POSIX shell on Linux,
PowerShell quoting, and Claude's exec-form argv. They prove fixture and contract
behavior, **not** real agent lifecycle behavior. Native loading, exact-definition
review, disabled/untrusted declarations, Stop/SubagentStop, continuation, and
manual interruption must still be observed in separately authorized isolated
native sessions. This development session never invokes Claude model runtime.
