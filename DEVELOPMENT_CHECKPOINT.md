# Development checkpoint

Status: **local fixture/contract acceptance passed; publication and CI pending**.
The candidate remains uncommitted because this agent's `.git` access is read-only.
The user will personally execute Commit, Push and PR through normal review.
No rejected Git write will be retried by this agent.

## Provenance and implementation

All four migration seed files matched `docs/source-provenance.json` before
migration. Source commit: `3acc5647bfb8993910ffb4aab498e19e18cad856`.
The ten seed regression tests remain in `tests/test_seed.py`; the unsafe legacy
ownership assertion was replaced by unconditional global checker ownership.

Candidate: Python 3.11+ package/CLI version 0.1.0, shared immutable core with full
hash pinning, per-root/per-agent Dune project-execution approval, native Codex
project trust, strict checker JSON, bounded continuation and manual interruption,
project-relative adapters/guidance, explicit selective migration, idempotent
installation/update/removal, diagnostics, write-ahead recovery and conservative
rollback. Unknown legacy handlers and unrelated hooks/trust records are preserved.
Disabled/untrusted legacy declarations never suppress the global checker.
Updating definitions and migrating legacy handlers in one operation is refused.

## Local acceptance verified from user-run evidence

The user ran the foreground suite under PowerShell 7 and manually fixed:

- `tools/Invoke-Regression.ps1`: select one Python executable from Get-Command.
- `tests/test_contract.py`: close the outer invalid-adapter fixture list.

No functionality was redeveloped and no tests were rerun during evidence review.
Current test names match all 61 recorded passing names.

| Procedure | Result | Completion / exit |
| --- | --- | --- |
| Permanent regression | 61/61 PASS, 19.956 seconds | completed=true, exit=0 |
| Negative controls | 5/5 detected; each intentional mutant exits 1 | completed=true, exit=0 |
| Mutation restoration | sourceRestored=true | current core hash matches |

Evidence directory: `.local/regression-20261204T0330003425934Z/`.
Negative-control evidence: `.local/negative-controls/20261204T033020477619Z/`.
Controls: legacy ownership skipping, missing project approval, full core hash,
strict output schema and rollback integrity. Original source is restored in finally.
These are fixture/contract/CLI/shell results, not native lifecycle observations.

Accepted local core SHA-256 (unchanged during review):
`3f33e9338f8d08f75e6f6ac41e0eca5f20a90b35819d9fdb0fbfeea155c9d965`.
The file has one CRLF ending. Existing `.gitattributes` normalizes Python to LF
when staged; source is not being edited to force a rerun. Expected committed
core SHA-256 after that line-ending filter:
`f9429d18227f08c3040c96f4d773045f968e3fb758ff83069b9213fd4de8e3bc`.
Expected Git blob object: `7e4530b8396d5874e514e49c080e250bea647e8d`.
CI must independently verify the resulting committed checkout.

## Submission review and publication blocker

Reviewed scope: 27 small source/document/config files, largest approximately 28 KB.
No credential patterns or private machine paths were found; `C:\escape.py` is a
fixed rejection fixture. `.migration`, `.local`, caches, logs, bytecode, build
outputs and virtual environments are ignored and excluded from the explicit
submission manifest. No snapshots, JARs, credentials or real settings are included.
A fresh ignored publication manifest pins the reviewed current file bytes.

Earlier staging attempt: completed=true, exit=128:

```text
git add -- README.md .gitattributes .github CHANGELOG.md DEVELOPMENT_CHECKPOINT.md docs examples pyproject.toml src tests tools
fatal: Unable to create '<checkout>/.git/index.lock': Permission denied
```

The active policy grants this agent read-only access to `.git`. No retry,
escalation or remote publication workaround was performed. Raw failure evidence:
`.local/git-add-20261203T2345289952591Z.stderr.log` and corresponding stdout;
structured record: `.local/publication-blocker.json`.
An older test_core.py patch did not execute because automatic review hit a usage
limit; no credits were purchased and no native review was bypassed.

Repository: `https://github.com/GammaHH/Dune-Agent-Hooks` (private per bootstrap).
Branch: `codex/portable-core`.
Current base: `653039d00f83458563bff431f830b80a97547c8a`.
Independent session: `01a23d6c-3092-7063-86cc-0df285f60bad`.
Candidate commit / PR / CI Run: pending user publication; no acceptance SHA yet.

## Remaining acceptance and handoff

1. User executes the reviewed publication commands, without bypasses or force
   push. Commit includes this checkpoint. PR targets main and must not be merged.
2. After PR creation, inspect its current Head SHA using GitHub CLI. Check the
   matching pull_request workflow, including the synthetic merge checkout and
   actual head association. Poll at intervals of at least 300 seconds.
3. Verify all four Windows/Linux x Python 3.11/3.12 jobs. Each must execute the
   61 permanent regressions and five negative controls. Record concise exact
   SHA/result/count/new-tests/Run URL summaries, not full successful CI logs.
   Preserve failure logs only when necessary. No CI result exists yet.
4. Native Codex/Claude loading, normal definition review, enabled/trusted state,
   Stop/SubagentStop, continuation and interruption remain independently unverified.
   Do not invoke Claude model runtime in this session or claim fixture proof is
   native lifecycle acceptance.
5. Parent owns real OB-SF isolated-home integration. No OB-SF worktree, deployed v1,
   real hook installation or vendor trust data was modified. No merge authorized.

Install/update/diagnose/remove/rollback and isolated parent integration commands:
`docs/usage.md`. Checker interface remains `--agent codex|claude`, one JSON object
on stdout. Native failure limitations and trust boundaries: `docs/contracts.md`.
Do not add self-referential checkpoint commits merely to record a successful CI
run: the final exact-SHA summary belongs in the final/parent evidence record.
