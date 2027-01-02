# Development checkpoint

## DUNE-WINGET-01 | Candidate package GammaHH.Dune

WinGet reuses the release installer. It owns the installer, bundled Python and
bootstrap. `dune upgrade` owns the slot inside one bootstrap. A newer slot or an
unfinished transaction keeps the current command. Candidate manifests accept only
a loopback URL. Public asset, submission and index checks are NOT RUN. See
[WinGet](docs/winget.md).

## DUNE-CLI-DISTRIBUTION-01 | Signed releases and Windows installer

Base 851f1ee. `core.py` is unchanged at SHA-256 0393b4bf. Online and bundle
upgrades verify an Ed25519 envelope with the system ssh-keygen, then reuse the
existing planner, transaction and lock. The installer adds one immutable folder
per version with its own Python and venv. See [distribution](docs/distribution.md).

Production trust roots, license, first version and publication are owner
decisions. Until then the client refuses online upgrades and the build tool
refuses an official purpose. Real GitHub publication and download are NOT RUN.

A Chinese profile name exposed leftover folders after uninstall: Inno Setup read
the result file as ANSI. The result now carries a byte order mark, with a
permanent control, and the UAT compares the exact remaining folders.

Repository visibility is public. AGENTS.md still says private. Recorded for the
owner, not changed here.

## DUNE-CLI-UAT-01-R2 | DOT-UAT35-N01 historical evidence

Base 037f084. Both platforms reproduced three false-clean inventory results
with the unchanged reviewer edge script. Inventory and recovery now share
read-only journal, member and preimage checks. Later writes can account for
changed files through a continuous journal chain. Core and the writer format
remain frozen. The two healthy controls and three restored files are required
alongside the failure cases. Keep PR #35 in draft pending CI and independent review.

Review of c63b613 identified the same risk before restoration. The isolated
complete and prepared truncations failed at one and two remaining entries.
Recovery now requires corroboration before recommending restore. A standalone
Core repair can still inform the history of other transactions.

Schema v1 cannot prove omission of a self-consistent subset without independent
evidence. Release-only repairs lacking corroborating records require review.
For CTO decision only, a future writer could bind the ordered targets, count
and before/after hashes in a separate immutable receipt at creation, excluding
the mutable phase. Keep v1 readable with limited assurance. This cycle adds
no new persistence, trust or authorization.

## DUNE-CLI-UAT-01-R1 | Windows rollback and inventory

Base d28a09e after PRs #33 and #34. Synthetic installed-entry fixtures cover
the five CLI and Hook stages, both preview scopes, history, blocked rollback
and launcher provenance. Inventory leaves directories untouched and excludes
only empty unreferenced releases with restored creation evidence. Restore
advice uses the affected registered profiles and falls back to both hosts.
The Core, native trust, approval and release checks remain unchanged.

Windows reproduced all five findings before remediation. Eight targeted negative
controls accompany the regression suite. Review of ee4f3ef identified four minor improvements.
The follow-up preserves emergency reads during pointer changes, scopes single-profile
warnings across two versions, avoids redundant PATH warnings, and tests a later
missing release after reinstallation. The first Linux mutation run classified two
nested assertions as errors. They now run directly in the test method. Keep the PR in draft pending review,
exact-head CI and independent acceptance. No existing UAT account, production
configuration or host session is required. N09 remains a separate evidence gate.

## DUNE-CLI-UPDATE-01-R2 | N02 concurrency

R1 base a58dc46. The installed bootstrap now holds a shared venv lock from
selection through dispatch. A forwarded interpreter independently reacquires
protection and verifies the selection before loading the slot. The first
upgrade uses the same lock before a pointer or state directory exists.
Read-only emergency commands remain available. Hook restore shares the CLI
lock and still uses the separate Hook transaction.

Installed regressions cover live writers, termination before the first pointer,
recovery and retry, writer/rollback interleavings, concurrent readers and
stale forwarding. The installed fixture isolates PYTHONPATH. The extended
expiry applies only to the bounded fault campaign. The product expiry gate
and expired-manifest test remain in place.

Windows and Linux reproduced the R1 races using local process barriers and
passed the targeted corrections. Original dot FINAL and addendum replay,
exact-head CI and independent acceptance remain separate evidence gates.
No change to N09 evidence limits or deferred release work.

CI run 53140460523 exposed a recursive call to the public CLI entry in
4130921. The bootstrap now dispatches locally under the existing shared
lock. Both Ubuntu jobs reported the same discovery failures. The isolated
Linux reproduction matched all three failures and seven errors. The corrected
discovery and installed-entry suites passed 54 tests each on Windows and
Linux. The early-unlock control now targets the internal dispatch call.
The two-round cross-review ended at 4130921, before this CI repair.

## DUNE-CLI-UPDATE-01-R1 | Delta review candidate

Reviewed baseline 33c71d3. N01–N07 cover journal publication, kernel writer locks,
history, custom checkers, first registration, launcher conflicts and targeted
negative controls. N08–N10 and N14 cover the bootstrap interface, observed
predecessor shape, interpreter disclosure and the [operator guide](docs/cli-update.md).
Windows installed-entry, forced termination and isolated exact-pin migration
checks ran locally. The private evidence matrix retains the initial disabled-hook
survivor and the independent unregistered-scope control. Original review, logs,
machine configuration and user approvals stay outside the repository.

Cross-review of 999d96a requested changes. Reproduced concurrent reader
exclusion, damaged phase handling and consent for pre-existing matching
guidance. Added shared inspection, terminal receipts, registration checks,
the observed command fixture and write-step fault coverage. The 17 new
permanent mutation controls passed with 12 clean local baselines. Preserve the
original 616 separately. Review and acceptance of the revised candidate remain open.

Before acceptance require exact-head Windows/Linux CI, packaging, private replay,
Claude review and independent dot/Duet disposition. No merge or deployment.
N11 release version remains a release gate. Track N12 launcher inventory/status,
N13 linked virtual environments and N15 npm standalone module completeness
separately. No release trust root, signing, Marketplace or native UAT in R1.

## DUNE-CLI-UPDATE-01 | offline candidate

Base f4dcd98e9afabd170c576f0338c8160c47825018. See [the update guide](docs/cli-update.md).
This patch was exercised in a private archive. No published candidate or exact-head CI.
Recheck the dedicated worktree, ownership, release identity and complete Windows/Linux
and npm regression before promotion. CLI slots require an independently approved offline
manifest. Production keys and distribution, broader historical provenance, host execution,
independent review and deployment remain open. The Core delta has no inherited UAT.
Keep the original archive, failed controls, new test results and handoff outside Git.

## rc.4 deployment readiness 02

Base cc0dc65a5f32545a548cd85b51bd9137acb59a00 is the #31 merge. Branch
codex/dune-rc4-deployment-readiness-02 covers DR-01 through DR-08.
See the [evidence rules](docs/rc4-evidence.md), [observer](docs/rc4-observer.md)
and [Windows plan](docs/rc4-windows-uat.md). Keep archived wire replay,
synthetic notifications, real host execution and HH decisions separate.
Retain the private frozen-input inventory, exact-head CI, reviewer report,
cleanup mapping and recovery records outside the repository.
No change to deployed code or trust. No native run, release or rollout authorized.

The review follow-up preserves partial notification streams for diagnostics,
checks Claude outcomes and visible Unicode reasons, and adds a one-turn stdio
client for operator-provided Codex pipes. Its exercise uses in-memory messages.
The documented operator procedure requires separate approval. Recheck the
actual event schema, identity links and timing before any behavioral decision.

## rc.4 deployment readiness · targeted review

Branch codex/dune-rc4-deployment-readiness starts at the #30 merge
e6b741973c6b71e4fb20b2e75ac5bfc9ac4184e6. Keep the Core, installation and trust
inputs frozen. The [observer](docs/rc4-observer.md) reports limited matches separately.
The [Windows kit](docs/rc4-windows-uat.md) produces a plan. Use the existing CLI in the
[deployment SOP](CROSS-MACHINE-DEPLOYMENT-SOP.md) only after separate authorization.
Treat native execution, file coverage, host trust and acceptance as distinct gates.
Retain private merge, freeze, mutation and exact candidate CI evidence outside Git.
No production change, T3 integration, Stage 9 or follow-up merge is authorized.

## rc.4 candidate

Branch codex/dune-hardening-rc4 starts at 5f8512421c1934809d6f1489a74b94f8f688925e
after #29. See [rc.4 review and recovery](docs/rc4.md) for scope and residual gates.
Use the PR head and its CI records for acceptance. Windows and Linux native lifecycle
evidence, independent acceptance and HH approval remain outstanding. No deployment,
publish, merge, trust change or project approval is part of this candidate.

## HARDENING-V3 · pre-release review

Branch codex/dune-hardening-v3 starts at ca7a7fd98faf2a82399ad4c710bf677ebb0ea17d
after #26, #27 and #28. The [release gates and finding matrix](docs/hardening-v3.md)
apply to this candidate. Track exact commit, tree, CI, cross-review, package identity and
private machine evidence separately. Recheck pins on any change. Native observations,
independent acceptance and owner approval are required before deployment. No live change,
T3 implementation, release or merge is part of this checkpoint.

## STOP-GATE-01 · isolated review

codex/stop-gate-01 layers a separate identity and recovery decision on HARDENING-02.
Contract a391405 and the [host matrix](docs/stop-gate-01.md) define the delta.
Only fixture acceptance is in scope. Cross-review, exact-head CI and independent
acceptance require separate evidence. Release and deployment remain blocked.

## HARDENING-02 · isolated review

Development on codex/dune-hardening-02 starts from the reviewed H01 source e5d836b.
See [the roadmap](ROADMAP.md) and [the coverage matrix](docs/hardening-02.md).
Use candidate-specific evidence for final CI and review. Previous approval does not
certify this delta. No production, release or merge action is part of this checkpoint.

## DUNE-HARDENING-01 · candidate review

Base cee6120daccfa0bbd7de1969e9efacda5694b375 includes the reviewed #23 tree and #24/#25.
Only the codex/dune-hardening-01 branch is in scope. This checkpoint supersedes historical
work instructions below. Codex writes, Claude reviews. Core 0.2.1 is an unreleased patch.
The draft review tracks exact candidate identity, CI and the independent acceptance gate.
Private execution records stay in the dedicated workspace under .local/Hardening01.

- A/B cover #23 N-01 to N-05, local Git reads, partial reports, console output, integrity and recovery.
- C covers #24 R2-N02. Inventory N11 through N24 define 14 distinct controls. Overlapping roots
  can expose a loose backup entry between visits (N23). Original tests caught 3, the historical
  union caught 13 and the new isolated inventory replay caught all 14. See the retained logs.
- D covers R2-N01 and N03 through N07. Tool resolution, blocked JSON, measurement quiescence,
  preflight ordering and rollback rehearsal are exercised only with isolated fixtures.

The first cross-review requested changes on ee0b3fb. H01-01 through H01-04 cover isolated
registration reporting, absolute Git selection, recovery advice and additional controls. H01-05
remains a limitation for malformed non-Git JSON. Tests close intentionally leaked pipes only
after the mutation has been measured. The installed Core reader lifecycle is unchanged.

Delta review of 912bd57 confirmed the first corrections and identified H01-06. An
unrelated non-repository parent must allow a Git installation in a child directory.
Tests exercise both installed Stop events and keep the repository exclusion. Batch
validation also has an independent project-only negative control. The full suite on
912bd57 exposed an in-process rehearsal leaking its Git selection to a later diagnostic.
The rehearsal now restores the previous selection on every exit from the scenario block.

Review of 2312a84 confirmed H01-06. The H01-07 follow-up checks both the supplied
path and its resolved ancestors when a directory link enters a checkout below its
Git metadata. The lookup regression never launches the fixture executables.

Full regression, exact-SHA CI and reviewer decisions must be read from the candidate evidence.
No deployment, PATH change, native approval, real peer test, release or merge is implied.

## Historical records

Status: **P1-P3 isolated functionality and cross-platform CI acceptance complete for the published SHA**.
Latest cycle: main synchronized; development-only native lab increment prepared.
See the final section for current incremental validation and pending native gates.
PR #1: `https://github.com/GammaHH/Dune-Agent-Hooks/pull/1`.
P1-P3 accepted published Head: `a291a5390c09b424ad6b8fade6c09c2195b4ba37`.
Receipt: `.local/publication-20261204T0506368628462Z/summary.json`.
Next stage: **main synchronization completed; isolated lab tooling increment prepared**.
The user has formally accepted P1-P3 and authorized the next scoped cycle in the
same repository/branch. Do not create a worktree/branch or redo accepted features.
On resume, the agent verified one worktree, the expected branch/HEAD and a clean
working tree. This checkpoint update is the only new tracked change; it has not
been committed. The prior `.git` write restriction is not being retried.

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
Final read-only verification directly hashed the committed core blob at the
published Head and confirmed its SHA-256 matches all four CI core summaries.
The Git-filtered working core also has the same blob ID. This accounts for the
local/committed newline difference without changing source or rerunning tests.
Evidence: `.local/final-acceptance-20261204T0942017302420Z/identity-and-core.json`.
Local HEAD and the recorded upstream ref still match the accepted SHA. Remote
PR identity/results rely on user-provided CLI evidence; no fresh remote query
was attempted after the earlier denied connection.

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
Initial repository base: `653039d00f83458563bff431f830b80a97547c8a`.
Independent session: `01a23d6c-3092-7063-86cc-0df285f60bad`.
Published commit: `a291a5390c09b424ad6b8fade6c09c2195b4ba37`; PR #1.
User-provided CLI evidence confirms remote Head
`a291a5390c09b424ad6b8fade6c09c2195b4ba37`, PR OPEN/MERGEABLE/CLEAN and
all four checks SUCCESS. Run:
`https://github.com/GammaHH/Dune-Agent-Hooks/actions/runs/47271429422`.

| Job | Result | Job ID |
| --- | --- | --- |
| Ubuntu / Python 3.11 | SUCCESS | 144834707122 |
| Ubuntu / Python 3.12 | SUCCESS | 144834706660 |
| Windows / Python 3.11 | SUCCESS | 144834706967 |
| Windows / Python 3.12 | SUCCESS | 144834706955 |

Check totals: 4 successful, 0 cancelled/failing/skipped/pending. Subsequent
user-provided filtered CI logs establish these actual execution counts:

| Job | Permanent tests | Seconds | Negative controls | sourceRestored |
| --- | --- | --- | --- | --- |
| Ubuntu / Python 3.11 | 61 | 9.773 | 5/5 detected | true |
| Ubuntu / Python 3.12 | 61 | 14.114 | 5/5 detected | true |
| Windows / Python 3.11 | 61 | 75.484 | 5/5 detected | true |
| Windows / Python 3.12 | 61 | 38.077 | 5/5 detected | true |

New permanent tests are visibly executed, including missing project approval,
disabled/untrusted legacy rejection, full hash checks, strict output rejection,
upgrade/re-review separation and rollback independent-edit protection. The
provided Windows 3.11 and Ubuntu 3.11 listings include all 51 added tests and ten
seed tests; the Windows 3.12 excerpt includes new installation/recovery tests and
the 61-test total. All four control summaries report the expected committed core
SHA-256 `f9429d18227f08c3040c96f4d773045f968e3fb758ff83069b9213fd4de8e3bc`.
Ubuntu 3.12 final evidence was supplied by the user for Run 47271429422,
Job 144834706660: success, 61/61 in 14.114 seconds, 5/5 controls detected and
sourceRestored=true. This closes the remaining CI evidence gap.
Total CI executions: 244 permanent tests and 20 negative controls across four
jobs. Suite composition: ten seed regressions plus 51 added permanent regressions;
actual added-test execution is supported by the supplied verbose CI listings.
Existing local evidence separately proves 61/61 and 5/5 controls. No full
successful logs were saved or tests rerun. Repair attempts remained 0/3.

## Agent polling history: stopped on network permission failure

User authorization explicitly covers this repository, `codex/portable-core`,
scoped implementation/repair, commit/push/own-PR updates and CI verification.
It excludes repeating denied Git writes, merging, live installation/trust changes,
other agent runtimes and OB-SF worktree writes. Updated global and project
AGENTS instructions were read on resume. No other writer or worktree was found.

Resolved executables: Git 2.51.0.windows.1, GitHub CLI 2.97.0. Local read-only Git
queries completed successfully. The first remote query was:

```text
gh pr view 1 --repo GammaHH/Dune-Agent-Hooks --json number,state,headRefOid,headRefName,baseRefName,url,statusCheckRollup
```

It completed with exit 1: connecting to `api.github.com:443` failed with socket
access forbidden by permissions. The PR query returned no JSON. No subsequent
run-list query, retry, escalation, alternate interface or watcher was started.
This is an environment/network blocker, not a confirmed CI failure. Repair
attempts used: **0 of 3**. No tests were rerun and no functional source changed.

Cycle first/last check: `2026-12-04T05:19:10.7579415Z`.
Original deadline: `2026-12-04T06:19:10.7579415Z`; minimum interval 300 seconds.
Agent polling state: `blocked-network-permission`. Subsequent user-provided CLI
evidence independently establishes PR OPEN at the stated Head and four CI passes.
Evidence: `.local/ci-acceptance-20261204T0519035175348Z/` (`poll-state.json`,
`pr.result.json`, `pr.stderr.log`, and local identity records).
Recovery requires normal outer network permission restoration or user-run GitHub
CLI evidence. The stopped cycle is not silently restarted or given a new deadline.
An expired wait needs renewed authorization; a corrective-commit cycle is distinct.

## Remaining native / real-project acceptance gaps

| Area | Existing valid evidence | Still required / authorization boundary |
| --- | --- | --- |
| Common core and both agent argv forms | Existing CLI, pwsh/POSIX and shared-core regressions | Native source loading and actual hook invocation remain unobserved |
| Project execution approval and legacy ownership | Existing unapproved/disabled/untrusted legacy rejection regressions | Observe vendor enabled/trusted state through normal native review; no trust writes here |
| Stop/SubagentStop, one continuation, interruption | Existing contract and mocked interruption regressions | Fresh native lifecycle and real user interruption; fixture responses are insufficient |
| Install/update/remove/rollback | Existing isolated-home regression and integrity controls | Actual agent consumption of changed definitions and re-review; no live install here |
| OB-SF checker compatibility | Backward-compatible `--agent codex|claude` plus JSON interface | Parent/user-run real checker with isolated homes and actual acceptance evidence; no OB-SF worktree writes |

The already accepted 61 regressions cover the in-scope isolated core/CLI proof;
repeating them adds no evidence while source/environment/criteria are unchanged.
Additional native lifecycle work requires its separate runtime/trust boundary.

## Remaining acceptance and handoff

1. User publication is complete; do not rerun the original publication script.
   Do not create another PR or merge PR #1. This metadata-only checkpoint update
   remains local because Git writes are blocked for this agent.
2. The supplied PR Head and four CI results are now recorded. Do not restart
   status polling or rerun successful tests. A changed Head needs new evidence.
3. All four CI counts, negative controls, source restoration and core hashes are
   now documented. P1-P3 isolated core/package/CLI, installation/recovery and
   cross-platform regression acceptance is complete for the published SHA.
   No additional run or corrective commit is required by this evidence.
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

## Final publication recommendation

Retain `a291a5390c09b424ad6b8fade6c09c2195b4ba37` as the accepted P1-P3
portable-core candidate for human PR review/merge decision. Do not infer native
production readiness or deploy real hooks from this isolated/CI acceptance.
Native Hook Lifecycle and OB-SF real-checker integration are the next independent
acceptance stage. No merge or live installation was performed.

Only `DEVELOPMENT_CHECKPOINT.md` is modified among tracked files; nothing is
staged. `.migration/final-report.md` and concise `.local` evidence are ignored
handoff records. The checkpoint update remains uncommitted due to the known Git
write restriction, which was not retried. Preserve it locally/with the parent.
If the user chooses to publish this metadata update, use the existing scoped
manual commands in the handoff report; the resulting new Head needs its own CI
evidence. It is unnecessary to create a new SHA solely for this success summary.

## Next-stage Native Lifecycle / real-project integration preflight

Latest scope: reuse this repository and `codex/portable-core` after the user merges
PR #1; safely integrate current main while preserving this uncommitted checkpoint.
Then prepare independently verifiable native lifecycle and real-checker integration
increments, with a subsequent PR and exact-Head CI. No agent merge is authorized.

Preflight verified repository root, one worktree, branch, accepted Head and no
staged changes. The sole tracked edit remains this checkpoint, owned by this
session. No Git write or network-permission failure was retried. Main has not
been fetched or integrated; PR #1 merge has not been asserted or observed.
The earlier native network query remains stopped; local refs alone cannot prove
the current remote PR state or latest main.

The project AGENTS.md was reread. The global file was absent during the initial
preflight, but the user has since restored `<user-profile>/.codex/AGENTS.md`.
The restored global file and project instructions have now both been read.
The existing scoped autonomous development/acceptance authorization includes
ordinary engineering tests, builds, compilation, syntax checks and fixture
acceptance without per-command user confirmation, subject to normal tool review.
Reserved reverse-engineering analysis remains user-run. This rule refresh does
not grant live deployment/shared-setting/other-worktree authority or remove the
specific native Runtime, trust-confirmation and OB-SF-write gates.

The uncommitted checkpoint was copied and its SHA-256 verified before this
preflight update. Backup and identity evidence:
`.local/next-stage-preflight-20261204T1015502648102Z/`.
No source/test changes, test execution, runtime launch, live hook/trust changes,
OB-SF accesses/writes or SF5 Runtime Probe work were performed.

Safe main synchronization, after merge evidence and normal Git access:

1. Keep this worktree and branch; confirm actual remote merge/main identity.
2. Preserve a fresh hash-verified copy of the checkpoint and record its old base.
   Do not reset/clean, discard local changes, force push or reuse the consumed
   initial publication script. Existing `.git` write denial is not retried here.
3. Use normally authorized fetch/integration, or user-run manual commands if
   this agent's Git write restriction persists. Reconcile the checkpoint's local
   content with main semantically; do not blindly copy one side over the other.
   Stop for ambiguous or out-of-scope conflicts and preserve the original backup.
4. Record the integrated Head and keep previous P1-P3 acceptance tied to a291a539;
   later incremental acceptance belongs to the new Head and subsequent PR.

Next-stage evidence and separate gates:

| Increment | Preparation / reused evidence | Gate before actual execution |
| --- | --- | --- |
| Codex native load and normal trust | Installed package metadata reports Codex 0.173.0; command shim found; no runtime launched | Explicit isolated Runtime and native trust-confirmation authorization; never fabricate vendor trust |
| Claude native load and exec form | Existing argv/contract proof retained; no Claude application found on current PATH (not proof it is absent elsewhere) | Identify intended installation/version, then separately authorize its Runtime and normal native review |
| Actual Stop/SubagentStop, pass/block/continuation/interruption | Existing contract proof remains valid; actual event receipt must identify source/version and event | Fresh isolated native sessions; SubagentStop also needs explicit permission for agent delegation, currently prohibited by project instructions |
| OB-SF checker/Portable Core binding | Existing agent JSON contract and full core hash; no real project checker executed in this preflight | After merge, inspect approved source/dependencies and pin their versions in an ignored isolated snapshot; actual checker procedures follow applicable execution rules |
| Settings/project preservation after install/update/remove/rollback | Reuse existing isolated integrity tests and five guard controls | For new native evidence, compare isolated baseline/final settings and project state; real global installation, native trust changes and OB-SF writes require separate authorization |

The other SF5 Parser Runtime Probe development is outside this writer's scope.
Do not edit its files, switch its worktree or delegate model work. No separate
agent or external LLM was started. Existing 61 regressions/five controls are not
rerun unless a relevant incremental change requires the authorized acceptance.

Latest resume identity and instruction-hash evidence:
`.local/next-stage-resume-20261204T1021265863131Z/summary.json`.
Local and recorded origin main still point to the initial commit
`653039d00f83458563bff431f830b80a97547c8a`; those stale local refs do not prove
whether the remote PR has merged. No fetch/merge/network retry was performed.
The checkpoint was backed up again before refreshing the rule record.

Remaining recovery condition: user supplies PR #1 merged evidence/merge SHA, or
normal remote-verification access is independently restored/authorized without
retrying the earlier denied query. Global instruction availability is resolved.
Runtime/trust/live-install/OB-SF-write gates remain separate after main sync.

## Current increment: native acceptance lab preparation

The user supplied merge commit `e8c01d1fb7be42956e32935a786974d5cc25ca74`.
A new fetch and fast-forward were separately approved through normal tool review;
neither retried the old denied staging operation. The fetched commit is the
PR #1 merge, contains the accepted a291a539 Head, and has an identical file tree.
The same development branch was fast-forwarded, with no new branch/worktree.
Checkpoint bytes before/after synchronization matched exactly; backup, fetch,
ancestry/tree verification and fast-forward evidence:
`.local/main-sync-20261204T1030599852457Z/`.

Scope: `tools/native_acceptance_lab.py` prepares only a fresh isolated directory,
using the existing portable installer for both homes and one common pinned core.
It pins checker/adapter/guidance/core, records settings hashes/absence before/after
install, and reports independent settings changes without repairing them. Existing
destinations are refused; partial failure evidence is retained. `inspect` never
attests native execution, even if a manifest claims success or an unrelated
approval database exists. Core/package behavior and bytes remain unchanged.

Ten new permanent tests cover preparation, refusal boundaries, input pinning,
settings preservation, forged native/approval claims, timeout/failure evidence,
both checker agent arguments and actual CLI subprocesses. Two new mutation
controls target the lab input pin and fabricated native-execution claims; the
original 61 tests and five controls remain intact. The existing workflow discovers
all 71 tests and runs all seven controls on Windows/Linux Python 3.11/3.12.

Incremental local evidence:

- Initial targeted run: ten tests reported OK, but UTF-8 stderr reader exceptions
  invalidated that clean-pass claim. Preserved at
  `.local/lab-targeted-20261204T1038009553052Z/`.
- One evidence-driven repair explicitly uses UTF-8 for the fixture subprocess
  and asserts its actual invalid-verdict diagnostic; no assertion was weakened.
- Full suite: 71 executed, 70 passed; the sole error is the original pwsh test's
  Windows App Alias launch failing with WinError 1920 (access unavailable).
  All ten new tests passed cleanly. Local suite is **blocked, not PASS**.
  Evidence: `.local/lab-increment-validation-20261204T1038440037251Z/`.
  The denied local pwsh launch is not retried, substituted or skipped.
- Negative controls: seven of seven detected, sourceRestored=true, completed=true,
  exit=0. `.local/lab-controls-20261204T1039558065728Z/`; mutation failures are
  retained under the matching `.local/negative-controls/<UTC>/` directory.
- A concrete lab was prepared successfully (no runtime launch) at
  `.local/native-lab-20261204T1040300703159Z/`. Its preparation receipt confirms
  intact pins, zero settings changes, both native definitions registered,
  no Dune approvals and `nativeLifecycle=unverified`.

Current repair count: 1/3 (fixture encoding). Native sandbox restriction is an
environment blocker, not a reason to change accepted tests. Final incremental
acceptance requires all 71 tests and seven controls in the standard CI matrix
for the increment's exact final commit. The previous P1-P3 success stays tied to
its own SHA; do not present the new local full suite as a pass.

Commit scope includes the new lab tool/tests, negative-control harness extension,
usage/changelog, regression-runner authority comment and this preserved checkpoint.
No real settings/trust, OB-SF checker/worktree or SF5 Runtime Probe was accessed
or changed. No additional agent, model Runtime, merge, credit purchase, force push
or test skip was performed. The earlier consumed publication scripts are unused.
Next PR is a preparation-tooling increment only. Native lifecycle, actual vendor
review, isolated Runtime launches/delegation and real-project execution remain
subject to the user's independent authorization boundaries.

## Codex Native Lifecycle cycle: merged baseline and manual review handoff

PR #2 was formally accepted by the user. Supplied merge
`3cc8cee0383658e50350f8fc3907c6400a526941` was fetched and verified as PR #2's
merge, with parents e8c01d1 and 61ee2ad. Its tree equals the accepted increment.
The same branch/worktree was fast-forwarded; checkpoint bytes were preserved.
No regression was repeated and no product/preparation-tool feature was added.
Evidence: `.local/codex-native-20261204T1232435456567Z/`.

The user separately authorizes real **Codex only** Runtime execution within the
existing isolated lab, including actual Stop/SubagentStop, block/allow,
continuation, manual interruption and final restoration/residual checks. Native
trust confirmation is explicitly reserved to the user through normal UI. Claude
Runtime remains deferred. Live installation, OB-SF writes and SF5 interference
remain out of scope. The specific native SubagentStop experiment does not grant
unrelated agent delegation or additional development agents.

The installed native executable was resolved through the installed package's
own vendor layout and queried successfully: codex-cli 0.173.0. Its actual help and
feature outputs were saved. hooks=true; deprecated multi_agent=true;
multi_agent_v2=false. No feature flags, native trust values or production settings
were changed. Capability queries used child-only CODEX_HOME, USERPROFILE, HOME,
APPDATA and LOCALAPPDATA under the existing lab. No shared daemon is requested.
The Windows system hooks file was absent at preflight.

Existing lab reused: `.local/native-lab-20261204T1040300703159Z/`.
Installed core byte pin remains 3f33e933 (the documented local newline variant);
canonical committed core remains f9429d18. Checker, adapter and guidance match
their preparation pins. Dune's separate project-execution approval was recorded
for the reviewed fixture and Codex only; its exact prior-state backup is retained.
No native project/hook trust was written: codex/config.toml and auth.json were
absent after the queries. Native `login status` completed with exit 1,
`Not logged in`; this is an expected prerequisite state, not acceptance success.
No model request or actual Stop/SubagentStop event has been generated yet.

Mandatory next user step: run the one-off ignored
`Review-IsolatedHooks.ps1` in the evidence directory from PowerShell 7. It inherits
the user's console for native login/project review and `/hooks` review of the
two unchanged Dune definitions. It does not copy credentials, write trusted_hash,
use --trust/bypass/approve-for-me, submit a prompt, change parent environment or
attest that native trust occurred. The user confirms review through the actual
UI, exits, and returns the receipt/observed state. Runtime receipt/logs stay in
the isolated home/evidence directory. Only after normal login and trust can the
agent continue the actual event experiments under the existing authorization.

This cycle is **waiting for required user-native review**, not complete. Actual
native event evidence, continuation/interruption and final cleanup are pending.
No new PR or completion claim is justified merely by this handoff preparation.

## Governance Integrity phase 1: independent diagnostic increment

Scope is one standalone standard-library checker, `tools/governance_check.py`,
with external baseline proposals and read-only inspection. Proposals are always
unapproved. Inspection requires a full external digest, binds checker bytes and
version, identifies raw working bytes separately from HEAD blobs and reports the
candidate HEAD/tree/raw state. Added/modified/deleted and unregistered governance
files have explicit findings; malformed data, unsafe paths or incomplete reads
are errors. Usage, discovery/exclusion boundaries and fixture commands are in
`docs/usage.md`; no production baseline was generated or approved.

Sixteen new permanent tests use temporary Git/policy fixtures and real isolated
CLI subprocesses. Three mutation controls require the precise incorrect MATCH
after a guard is disabled, then require the original checker to identify the
intended violation. An arbitrary exception/nonzero cannot satisfy these controls.
Mutants are isolated copies; source bytes are checked unchanged. Final targeted
run: 16/16 PASS, 22.463 seconds, completed/exit 0, evidence
`.local/governance-tests-20261204T1712179034882Z/`. Initial preflight/owned-note
backup: `.local/governance-phase1-20261204T1647409879285Z/`.

Existing 71 regressions, seven controls, portable core, native lab, hook behavior,
workflow and acceptance contract remain unchanged. Do not retry the previously
restricted local pwsh launch. The unchanged PR matrix must run all 87 permanent
tests (including these 16), the three embedded governance controls and the seven
existing controls on the exact published head. Publication/terminal CI receipts
belong in ignored local evidence and the handoff, avoiding a status-only commit.

Review caught Git's `ls-files --stage` invoking a configured filesystem monitor;
the regression failed for that exact helper attempt before the fix. Evidence:
`.local/governance-tests-20261204T1702495740835Z/` (15 PASS, one FAIL). The checker
now uses child-only `core.fsmonitor=false` and prevents lazy fetching/prompts;
no repository/native-hook setting is modified. The new regression verifies no
monitor attempt and the explicit lazy-fetch/prompt environment. Missing objects
must remain inspection errors. This is a security correction within this phase.

PR #3 first run 47382243245 at 26741e1 passed Linux but failed Windows: all 15
new fixtures were rejected at the display-path root round trip (INVALID_SCOPE),
while the original 71 tests passed. Failed Windows 3.12 job 145213165911 logs
are retained under `.local/governance-publication-20261204T1659012991699Z/`.
Root validation now uses Git's inside-worktree and empty-prefix predicates;
nested-root rejection and the space/Unicode/worktree fixtures remain permanent.
No assertion was relaxed. The corrected exact head needs a fresh four-job CI.

Second run 47383842344 at 42f29fb passed Linux but Windows exposed two containment
failures: RUNNER~1 aliases were not normalized before comparing scope paths with
resolved verifier/Git paths. Failed job 145218787606 logs are in that same local
publication directory. Paths now resolve physical names after rejecting link/
reparse ancestors, including direct file reads. Existing exact error assertions
are retained; permanent regression adds real Windows GetShortPathNameW and a
deterministic normalization check. This is CI repair attempt 2 of the maximum 3.

This is **diagnostic-only byte integrity**. Approval claims are unverified; test
semantics are not assessed. Same-account writes are not isolated, concurrent
race/restore attacks are not prevented, and supplied pins are not independently
authenticated. Formal external root approval/deployment, ACLs and GitHub policy
changes need separate authorization. Native Lifecycle remains waiting for user
login/trust review as above; Claude Runtime and OB-SF integration remain pending.
Stop after this increment's acceptance; do not begin another phase automatically.

### Terminal acceptance receipt (owned deferred L0 note)

Governance phase 1 accepted by actual regression/CI evidence at PR #3 head
`5d88dc69701898dfdf76b036cf9c71a22734b36c`, branch `codex/portable-core`.
PR remains open: https://github.com/GammaHH/Dune-Agent-Hooks/pull/3 . No merge.
Run: https://github.com/GammaHH/Dune-Agent-Hooks/actions/runs/47384729955 .
All four Ubuntu/Windows Python 3.11/3.12 jobs passed **87 tests each**, with
all 16 new test names confirmed executed, three governance controls detected
(source unchanged), and all seven existing controls detected/source restored.
Core SHA-256 in all CI summaries remains f9429d18227f08c3040c96f4d773045f968e3fb758ff83069b9213fd4de8e3bc.
Exact-SHA results/counts/test names/control summaries only:
`.local/governance-publication-20261204T1659012991699Z/final-ci-summary.json`.
Full successful logs were not saved. Earlier failed evidence is retained.
Polling checks were at least 300 seconds apart, within the original deadline.

This terminal receipt is an owned, uncommitted L0 checkpoint update after the
accepted substantive head; retain it for the next authorized publication. Do not
publish another head solely for this receipt. Work is stopped at phase 1; no
production baseline approval/root deployment, semantic-integrity attestation or
enforcement is claimed. Native Lifecycle/Claude/OB-SF remain pending as above.

## Claude Native Lifecycle: observed (2026-12-07)

Unchanged core `f9429d18…` (exported from the committed blob) was installed project-scoped
into an isolated fixture (`--claude-home <fixture>/.claude`, separate Dune home). A real
Claude Code 2.1.335 desktop session ran in the fixture; evidence is the native transcript
(`stop_hook_summary`, `hook_*` attachments) under
`.local/claude-native-20261207T090214677Z/evidence/native/` with hashes.

| Case | Native observation |
| --- | --- |
| N1 unapproved | pinned core ran; `continue:false`, approval-required stop reason; `preventedContinuation:true` |
| N2 approved, block | `Stop hook feedback: fixture violation`; one continuation; then `continue:false` "remains blocked after continuation" |
| N3 allow | stdout `{}`; turn ended normally |
| N4 stale (checker bytes changed) | approval-required `continue:false` |
| N5 out of scope | stop with only the app's two callbacks; no Dune hook |
| SubagentStop | subagent transcript: `hook_blocking_error/SubagentStop` from the exact pinned command, reason `fixture violation`. The background subagent had already handed back its result, so no subagent continuation was observed |

Live `~/.claude/settings.json`, legacy Codex hooks/core, OB-SF hook/adapter: hashes unchanged.
Not observed: manual interruption; native `/hooks` review UI (CLI not on PATH).
Side finding: a Git checkout with CRLF conversion changes checker bytes and stales approval.

### Legacy Hook Compatibility (global deployment deferred, not abandoned)

A user-scope Claude install conflicts with legacy project hooks such as OB-SF's: hooks from
all settings levels run in parallel, and Core's `continue:false` (unapproved, stale, or after
one continuation) overrides the project hook's `block`. OB-SF's regression requires its own
project hook, so it cannot simply be removed. Global deployment stays the goal; it needs a
compatibility path for projects with legacy hooks, for example a migration of the project's
hook or a Core rule for roots that already enforce the same checker.

### Project-scoped installation status

`--claude-home <project>/.claude` reuses the installer unchanged but writes `settings.json`,
the shared, committable file, with machine-absolute paths. Claude's `.claude/settings.local.json`
is the documented per-machine, uncommitted scope and is the better home for these paths.
Formal support would need the installer to (a) target `settings.local.json` and (b) track more
than one Claude registration per Dune home, since worktrees do not receive untracked local
files. Until then the `--claude-home` path is a fixture/acceptance technique only. PUB-tool
deployment waits for its project-owned checker.

## Claude project-local scope (2026-12-07, scheduled session)

`--claude-project` now registers `.claude/settings.local.json` for any number of
projects/worktrees from one Dune home (`installation.json` key `claudeProjects`),
superseding the "Project-scoped installation status" gap above. Local regression:
93 tests pass, 8 negative controls detected
(`.local/regression-20261207T*/`; the first run's fixture failure, an invalid
auto-derived branch name from `git worktree add`, is retained). The Core hash
changed from f9429d18, so earlier native observations apply to the old Core;
native observation of local-scope registration is not yet done. Legacy Hook
Compatibility and OB-SF integration remain deferred. Merge is the user's.

## Claude project-local Native Acceptance and installation overview (2026-12-07)

Code: `7e86947` adds `diagnose --home` overview and `update --registered`.
Local: 96/96 tests, 8/8 negative controls (`.local/regression-20261207T1244434511487Z/`).

Native: headless Claude Code 2.1.337 (`-p`, haiku, `--setting-sources project,local`,
no tools), isolated Dune home, two repositories plus one worktree, one shared Core.
Merged Core `3f5c53e3` updated to `0020d1ea`. 16/16 cases PASS: unapproved stop;
block, one continuation, stop; allow; approval independent per worktree and project;
stale approval confined to its root; update; single-scope remove; restore of remove
and of update; remove all (no hook fires). CLI worktree sessions read their own
`settings.local.json`. Live Claude settings and Codex hooks hashes unchanged.
Evidence and driver: `.local/claude-local-20261207/`.

Not covered: native `/hooks`/trust UI (`-p` shows no trust dialog), manual
interruption, desktop-app worktree sessions, SubagentStop on this Core (earlier
observation is on f9429d18). Codex Native and Legacy Migration remain deferred.

Daily operations: per new root `install --claude-project`, `diagnose --project`,
review, `approve`, native review; after a Core upgrade `update --registered`;
status `diagnose --home`. Approval stays manual. No ignore step on this machine
(global Git ignore already covers the local settings file).

## Universal rules and agent guidance (2026-12-07)

PR #5 merged. Added optional schema 1 `rules` (comments, sha256, evidence),
`record`, and the generated CLAUDE.md/AGENTS.md block; custom checkers unchanged.
Comment rule is ported from the OB-SF checker (read-only inventory) for Python,
plus a Java/Go lexer; JS/TS and PowerShell stay with project checkers.
`governance_check.py` stays standalone. Local: 108/108, 10/10 controls
(`.local/regression-20261207T1313439101713Z/`). Failed earlier run retained:
`.local/regression-20261207T1312214627664Z/` (a control raised KeyError instead
of an assertion). No native run for this Core; no live settings or projects changed.

### PR #6 follow-up

Approved comment base (working tree and HEAD compared by blob), evidence bound to
adapter hash and command, record target safety. JS/TS evaluated, not supported:
needs an unpinned Node parser; disclosed instead. Local: 116/116, 13/13 controls
(`.local/regression-20261207T1329158511577Z/`); the preceding failed run (editing
mistake, SyntaxError) is retained. Open: deleting `.dune-hook.json` still passes
silently (pre-existing dispatch behaviour).

### Deleted-adapter gap and native acceptance (final PR #6 Core)

Governed (approval or guidance record) roots without an adapter report incomplete;
`release` ends governance. `update` no longer drops the block of a deleted
adapter. Two older "unconfigured passes" tests now clear the setUp approval first;
their assertions are unchanged. Local: 120/120, 14/14 controls
(`.local/regression-20261207T1352141625279Z/`; the failed precondition run is
retained). Native Claude Code 2.1.337 headless, Core `e3b04178`: 8/8
(`.local/claude-pr6-20261207/`): never-governed silent, rules pass silent,
committed comment blocked with one continuation, deleted adapter incomplete,
still governed after remove/reinstall, release silent, release restored,
adapter restored passes. Live settings unchanged. Not covered natively: trust UI,
interruption, SubagentStop, evidence rule, Codex.


## Stage 1: structured violations, inventory and staged scopes (2026-12-13)

Authorised by the Phase 1 review (D-1..D-8 resolved; only Stage 1). Baseline main
`8093010`: 167 tests, 27 controls. Stage 1: 191 tests, 36 controls, all green locally
(`.local/regression-20261213T0311456033517Z/`). Rules emit structured records
(hook text unchanged); `dune check --mode normal|inventory|staged` is read-only, runs
no project program and needs no approval; `staged` reads exact index blobs;
`comments.onUnchecked` is optional, default `report`. No rule contract number changed;
supported/selected/approved semantics are documented in `docs/contracts.md`.
Limits: modes cover `comments` only; `sha256`, `evidence` and custom checkers are
reported as not checked; no native lifecycle run for this Core; Linux/Windows CI result
for the PR head is recorded in the PR. Not implemented: restricted APIs, analyzer packs,
linters, pre-commit, new hook events, cleanup.
## Stage 1.1 corrective review handoff (2026-12-16)

Base main 3660ae3 has the reviewed PR #10 tree (191 tests, 35 Linux / 36 Windows
controls per environment, [run 49060516909](https://github.com/GammaHH/Dune-Agent-Hooks/actions/runs/49060516909)).
The independent review is preserved locally in .local/review-10/checkpoint.md.
[Comments contract 2](docs/contracts.md#comments-contract-2) records F1–F4, mode boundaries,
ambiguous moves and the global reapproval requirement. No deployment or native lifecycle run.

Seven of eight initial Git fixtures failed on the base (copy, duplicate destinations,
reverse line endings, language change, case dispatch, NUL and same-line inventory).
The modified move already passed. Added isolated settings, case-only move and independent
HEAD allocation coverage. Windows Python 3.12.10 passed 202 tests and detected 49/49
controls with source restored and monitored settings unchanged. Local evidence under
.local/s11-before-20261216225813310, .local/s11-final-20261216230531865 and
.local/stage11-controls. Initial suite failure retained in .local/s11-suite-20261216225934544.
Windows environment restoration lost an empty injected Git value. Only test children
excluded the injected Sites configuration after checking its keys. No hook changes.

Acceptance requires exact-head four-job CI logs and independent technical review.
See the corrective PR for CI evidence. No merge authorized. Before pre-commit work,
decide which adapter snapshot governs divergent index and worktree versions and
how to disclose unrecognized extensions. Today the adapter is read from disk and
unknown extensions are ignored.

Roadmap in order: Stage 1.1 closure, Python Restricted API Governance, exception
handlers and configurable sleep, canonical Dune Skill and natural-language proposals,
npm distribution PoC, rule lifecycle, analyzer and linter integration, complexity and
redundancy, agent operation governance, optional Lean formal verification. Stage 2
has not started.

## Phase 1 and Stage 1.1 closed for source acceptance (2026-12-16)

Owner accepted the refreshed audit and manually merged PR #11 at
`404a74a5df85d2d1833a54673fb2c62745388b3b`. Its tree
`bcec162241a04332bb3bb4d4f363a39276bc0fea` matches reviewed head
`8770404d7a78694bff0897b04fc61a2809879a73`. [CI on that head](https://github.com/GammaHH/Dune-Agent-Hooks/actions/runs/49828823442)
passed 202 tests per job including 11 new tests, 48 Linux and 49 Windows
mutations per job, on Python 3.11 and 3.12. Source closure supersedes the
pending review above. Native lifecycle and deployment acceptance remain open.
Require separate authorization, native review and isolated observations of loading,
trust, Stop/SubagentStop, continuation and interruption for the exact deployed
release. No deployment or approval follows from source acceptance.

The refreshed audit at `.local/dune-v2-phase1-gap-audit-20261216/` compares
GammaHH/OB-SF `3acc5647bfb8993910ffb4aab498e19e18cad856` against
GammaHH/Dune-Agent-Hooks `3660ae3b9e13e17c38e583a7b8fabfa5756f0acf`.
Keep that historical endpoint unchanged. The earlier 54-capability matrix and
refreshed 34-capability matrix group findings differently. Neither count measures
migration progress. The original JS parser, Babel cleanup, Git gate and six
response formats had executable code. Only two agents had installer routes.
The API, discarded-error, delay, import-boundary and natural-language lint
requirements came from Skill or policy guidance. Stage 2A implements new
enforcement for refreshed finding 10, Python only.

## Stage 2A independent review boundary

Optional `rules.restrictedApis` contract 1, schema 1, covers Python eval/exec
and explicit import aliases. See [scope and limits](docs/cli.md#python-restricted-apis).
Existing approvals remain compatible until policy changes. No automatic enablement.
Windows Python 3.12 passed all 219 tests including 17 new cases. All 61 mutation
controls were detected, with source restored and monitored settings unchanged.
Local evidence under `.local/s2a-full-20261216234118785/` and
`.local/stage2a-controls/`. The first targeted fixture used a reserved Windows
filename. Its failed log is retained in `.local/s2a-target-20261216233901732/`.
The corrected fixture keeps the same binary bytes and all three mode assertions.
Exact-head CI and independent review are required for this PR.

## PR #12 targeted review corrections resumed (2026-12-17)

Uncommitted corrections address exception target cleanup, exception type ordering,
class comprehensions, match captures and advisory ambiguity. The prior full log
records 236 passing tests (219 retained and 17 new); 72 Windows mutation controls
were detected with restored source and unchanged monitored settings. The saved
mutation Core hash matches current bytes. Full process completion evidence is
incomplete. No new CI certifies these uncommitted inputs.

The latest user instruction reserves full regression for manual execution and
forbids publication. No commit or push was performed during this resumption.
Preserve all existing changes and the untracked tests/test_bindings.py. Durable
Traditional Chinese handoff and foreground manual commands are under
.local/pr12-resume-20261217/HANDOFF.md. Native lifecycle and deployment acceptance
remain open. Test Execution Gate is a later independent feature only.

## PR #12 manual Windows acceptance verified (2026-12-17)

The owner completed acceptance under .local/pr12-manual-20261217T133613832.
Both regression and negative-controls completion records show completed=true
and exitCode=0. The regression log records 236 passing tests, including all 17
test_bindings tests and the retained 219 tests. The mutation summary records
72/72 detected, sourceRestored=true and liveSettingsUnchanged=true. Its Core
digest also matches current bytes. This supersedes the missing completion
evidence noted above.

All four SHA-256 entries in input-hashes.csv match the current core.py, cli.py,
tests/test_bindings.py and tests/negative_controls.py. The current branch is
codex/portable-core at 7a67984108c40815c94b8b5ecd32d187bf3c9a85. The ten-file
delivery comprises CHANGELOG.md, this checkpoint, README.md, README.zh-TW.md,
docs/cli.md, docs/contracts.md, src/dune_hooks/cli.py, src/dune_hooks/core.py,
tests/negative_controls.py and the still-untracked tests/test_bindings.py.
Include that new permanent test explicitly in any future commit.

Reviewed the complete tracked diff and new test file. F1–F5 corrections,
non-blocking advisory reporting, category-specific baseline comparison, source
snapshot behavior and compatibility disclosures are covered by the reviewed
changes and manual evidence. No implementation edits were made during this
verification. No full regression or mutation controls were rerun.

Commit text, PR #12 replacement summary, ten-file review inventory and current
file hashes are prepared locally under .local/pr12-publication-prep-20261217/.
No staging, commit, push or remote PR update has been performed. Await explicit
manual publication authorization. The four CI environments must still certify
the eventual final PR HEAD before renewed source acceptance. Older CI on
7a67984 does not certify these corrections. Independent re-review, native
lifecycle and deployment acceptance remain outstanding. Test Execution Gate
remains a separate deferred feature.

## Stage 2A accepted and Stage 2B development (2026-12-17)

The owner accepted Stage 2A and reported PR #12 manually merged as
e7e3739aede374cf6a5ad2b26a115593d213b7f1, whose tree matches accepted head
205361ec11ff42792dc6947f440d1ad1ceea8936. The supplied
[CI run](https://github.com/GammaHH/Dune-Agent-Hooks/actions/runs/49987554008)
verified 236 tests and 72 Windows / 71 Linux mutation controls per environment.
Remote main and the authorized development branch were verified at this merge
before implementation. Native lifecycle and deployment acceptance remain open.

Stage 2B adds exceptionHandlers and restrictedDelays, independently opt-in at
contract 1 with schema 1. Existing comments contract 2 and restrictedApis
contract 1 stay unchanged. Existing adapters retain proofs and verdicts.
Policy edits require human approval. Logging-only handlers are explicitly
deferred. The rules use the existing source snapshots and baseline identity,
with handler spans compared independently by confirmed/advisory category.
Delay calls reuse the bounded binding visitor with an independent target.

Static before/after reproduction evidence is saved under
.local/stage2b-reproductions/results.json. The accepted Core rejects these
unavailable rule names; the new Core classifies placeholder and synchronous
delay violations, plus return-None and ambiguous-delay advisories.
Fixture source was never executed.

Permanent tests live in tests/test_stage2b.py. The first focused failure used a
Windows case alias to an existing fixture path and is preserved under
.local/s2b-focused-20261217T142144469/. The distinct candidate path retains the
original assertions. The first controls run stopped at a duplicate CLI anchor.
The second retained 83/84 detections, with the remaining mutation producing
KeyError instead of an assertion. The test now asserts a missing decision
without indexing it. The final Windows run detected 84/84, with source restored
and monitored settings unchanged. Prior controls remain active. Evidence is
under .local/stage2b-controls/ and .local/s2b-controls3-20261217T142532263/.

Windows Python 3.12.10 passed all 263 permanent tests, including the retained
236 and 27 Stage 2B cases. The process completed with exitCode=0. Evidence is
under .local/s2b-full-20261217T142631417/. The final mutation process also
completed with exitCode=0. Exact-head four-environment CI and independent review
must complete before acceptance. See the dedicated Stage 2B PR for final SHA
evidence. No native deployment, automatic approval or new events are part
of this milestone. The working-tree adapter versus staged source limitation
and unknown-extension disclosure remain pre-commit prerequisites. Dune Skill,
npm, Test Execution Gate, Agent Operation Governance and Lean remain deferred.

## Stage 3 canonical Skill development (2026-12-17)

Verified PR #13 merged at 443e1279852ba43d80203ebe3bdc1941c7c1a844, with
accepted head f6cc0d1827544cb13bb11bd93bf9e89967757629 and identical source
tree. Its accepted baseline is 263 tests, 84 Windows / 83 Linux controls and
six optional built-ins. The existing clean codex/stage3 branch was preserved
at its original head. Work follows this repository's AGENTS.md branch
codex/portable-core, fast-forwarded to remote main before implementation.
No separate npm workspace was inspected or modified.

Canonical instructions and proposal reference live under skills/dune/.
tools/build_dune_skill.py generates committed staging artifacts for Codex and
Claude Code. Official discovery paths and explicit-invocation metadata were
verified from native documentation, cited in docs/skill.md. Artifacts remain
outside active native skill directories. No live installation was performed.

Read-only dune policy discover invokes the five actual CLI discovery entry
points. Schema 1 proposal review validates add/modify/remove or unsupported
requests, stale adapter/capability bindings, a single-rule diff and explicit
reasons for scope, baseline, configuration or removal changes. Prospective
checks reuse existing normal-mode source/hash checks. It never writes policy,
executes project programs or grants approval. Current Core bytes, adapter
schema and existing rule contracts are unchanged.

34 new permanent tests distinguish deterministic contracts from manual
interpretation evaluation. The initial 30 and expanded 34 focused tests passed.
The initial controls run detected 92/94; two guard mutations produced KeyError
while reporting absent change reasons. Safe output lookup now preserves the
guards and lets their tests detect the actual missing rejection. The next
run detected 94/94, with restored source and unchanged monitored settings.
Evidence is retained under .local/stage3-controls/ and .local/s3-controls2-20261217T145608885/.
The final discovery identity check was placed after policy data reads to bind
the returned policy to the captured digest. Windows Python 3.12.10 passed the
complete 297-test suite (263 retained and 34 new), exitCode=0, under
.local/s3-full-20261217T145755242/. The final controls run detected 94/94,
exitCode=0, with restored source and unchanged monitored settings, under
.local/s3-controls3-20261217T150150827/ and the final stage3-controls summary.

Pending acceptance is exact-head four-environment CI and independent source
review. Native Skill discovery/invocation and LLM interpretation quality require
separate manual evaluation, as do lifecycle and deployment acceptance. A
structurally valid proposal is never evidence of correct user-intent translation.
All previously deferred analyzers, distribution, operation governance and formal
verification remain separate milestones.

## PR #14 targeted correctness review (2026-12-17)

The reviewed starting point was 80a85a6f55e921f90c97a80f69d2241d20add077.
F1 compares sorted JSON for previous, proposed and unsupported policies and
rule configurations. F2 classifies each discovery result and gates both review
paths on complete inspection. Inventory findings and normal/staged violations
remain reviewable. Core, adapter schema and rule contracts are unchanged.

Local Python 3.12 passed all 313 tests (297 retained, 16 added) and detected
103 Windows controls (94 retained, 9 added). Source restoration and unchanged
monitored settings were confirmed. Evidence under .local/ includes
pr14-full-20261217T2231562165576 and pr14-mutations/20261217T143513953260Z.
Earlier fixture setup failures are retained under pr14-oldskill-*.
Local offline tests isolated inherited Sites Git environment entries after
Windows environment restoration lost their empty values.

Require four passing environments on this PR head and independent re-review.
Native discovery, invocation and interpretation quality remain separate manual
gates. No deployment, approval, npm workspace work or merge is part of this cycle.

Remaining sequence after review and separate authorization

1. Stage 2B exception handlers and configurable source delays (11–13).
2. Canonical Dune Skill and proposal workflow (17), npm distribution PoC, then reversible rule lifecycle.
3. Go/Java hardening, provider contracts, JS-family parser recovery, existing linters and dependency boundaries (09, 14–16, 18–20, 34).
4. Complexity and redundancy, followed by operation governance (31–32). Keep tool-event enforcement distinct from source checks.
5. Optional Git integration (24) after resolving adapter snapshot divergence and unknown extensions.
6. Optional Lean verification, separately reviewed AST cleanup (21–23), then additional native providers (25–30).

## Stage 5 rule lifecycle development (2026-12-17)

Verified remote main and the worktree HEAD at the PR #14 merge
c0e48501eef69f29b417d5ff42177847d19fdb33 before implementation (clean tree).
Work is on claude/stage5-lifecycle, authorized by the owner for Stages 5-7 as
separate PRs. Stage 6 and 7 are not started. No npm workspace, live setting,
approval or OB-SF worktree was touched.

Decision (owner confirmed): Git history of the adapter is the only history. No
database, service, adapter field or rule contract is added; Core bytes and every
approval proof are unchanged. Proposal schema 2 adds `history.commit` and the
actions disable, restore and rollback; schema 1 is accepted unchanged. Disable is
a removal allowed only when the exact configuration is committed at HEAD. Restore
and rollback must equal the rule at a named full ancestor commit, and every field
that differs from the latest committed configuration needs a stated reason.
Historical approval never applies; review reports historicalApprovalApplies=false.
Read-only `dune policy inspect|history|compare|compat|rollback` are new. Installed
Cores are parsed statically and never run. Details and limits: docs/lifecycle.md.

Local Windows Python 3.12.10 via tools/Invoke-Regression.ps1: 360 tests passed
(313 retained, 47 new in tests/test_lifecycle.py), 124/124 mutation controls
detected (103 retained, 21 new), sourceRestored=true, liveSettingsUnchanged=true,
both runs completed=true exitCode=0. Evidence: .local/regression-20261217T1528473577947Z/.
An earlier identical run was stopped on purpose after self-review found that a
commit where the adapter path is a directory aborted the history walk; the source
was fixed (now listed as invalid), a test and control were added, and the run was
restarted. Its aborted evidence directory is retained. Before that, 46 new tests
and 20 new controls had passed in focused runs.

Not claimed: CI for the final PR head, independent review, native Skill discovery,
natural-language interpretation quality, native hook lifecycle or deployment.
Limits: history follows one path with default Git simplification; restore reasons
compare against the newest 500 adapter commits; compat predictions cover rule
names, contract numbers and schema, not field syntax of an older Core. Stage 5
stops at independent technical review; no merge is performed.

### PR #15 independent review corrections (2026-12-18)

Reviewed head 4090ed16883f81b74751338fbc794a28ef44a6ae passed CI; the review required
two targeted fixes, both made without touching Core bytes, adapter schema 1, rule
contracts, proposal schema 1 or approval behaviour.

F1: historical adapters are now checked against every JSON-level rule of the Core
adapter validator (checker or rules, checker and guidance declarations, timeout,
unique project-relative names) and labelled structurally-valid with
validation=structure-only. Declared checker and guidance files are not required to
exist. A differential test compares the Core validator with the structural check.
F2: history reads the exact root tree entry and its Git mode; symbolic links,
gitlinks, directories and look-alike names are never parsed as adapter JSON. The
index view accepts only the exact entry, and the working tree refuses links and
reparse points. Installed Core paths are resolved, so a linked release folder is
reported as outside-releases. Fixtures build Git objects directly; Windows uses a
junction when symlink privilege is missing, and no test is skipped.

The new tests failed on the reviewed sources (27 failures, retained in
.local/pr15-review-fixes/new-tests-against-4090ed1.txt). Local Windows Python 3.12.10
via tools/Invoke-Regression.ps1: 375 tests passed (360 retained, 15 new), 136/136
mutation controls detected (124 retained, 12 new), sourceRestored=true,
liveSettingsUnchanged=true, both runs completed=true exitCode=0; core SHA-256
cd13cf1cf487d5a51e35ec288451e8cc39e1380027d1b5d554c2a55e7eb1bc31 unchanged.
Evidence: .local/regression-20261217T1612197096114Z/. An empty stray file created by
a failed edit command was removed before the run's results were used; it was outside
every test and mutation directory.

Still not claimed: CI for the corrected head, independent re-review, native Skill
invocation, interpretation quality, native lifecycle or deployment. No merge; Stage 6
does not start before re-review and owner merge.

## Stage 6 analyzer protocol and JavaScript-family pack (2026-12-18)

Branch claude/stage6-analyzers, cut from main 1533db21281fa97ee6bdf9cf4f64d515dfad7d55 (PR #15 merged). Decision record:
docs/analyzers.md. Stage 7 is a separate dependent branch and is not part of this PR.

Decisions: analyzers are opt-in (rules.comments.analyzers); availability, selection and authorization are separate; the
adapter pins the SHA-256 of one CommonJS @babel/parser file and the approval proof binds it; the parser bytes that are
hashed are the bytes loaded; read-only check, discovery and proposal review never run an analyzer; a selected, authorized
analyzer that is unavailable, incompatible, failed, timed out or invalid blocks; Babel 8 (ES module, multiple packages)
is reported incompatible rather than loaded. Adapter schema 1, every rule contract and proposal schemas 1 and 2 are
unchanged. Core bytes changed: SHA-256 e65a93602f741afa6bbc8bbf428e9f5d29cd2db0c8fb148a199ef1bd62f960db (was
cd13cf1cf487d5a51e35ec288451e8cc39e1380027d1b5d554c2a55e7eb1bc31).

Evidence (local Windows, Python 3.12.10, Node 24.19.0, tools/Invoke-Regression.ps1): 432 permanent tests passed
(375 retained, 57 new in tests/test_analyzers.py), 178/178 mutation controls detected (136 retained, 42 new),
sourceRestored=true, liveSettingsUnchanged=true, all three runs completed=true exitCode=0.
Evidence: .local/regression-20261217T1730251312465Z/.

Preserved failed evidence: .local/regression-20261217T1715157130335Z/ and .local/regression-20261217T1722538270407Z/.
Both permanent suites passed; the control run aborted on "Mutation anchor changed" because my edits had rewritten text
that older controls anchor on (cli-check-runs-checker, then binary-source). The code was restructured so the original
anchored text is intact; no control or assertion was weakened. Two new controls were first not detected because the
tests raised KeyError instead of failing an assertion; the tests were hardened and the controls re-run.

Not claimed: CI for this head, independent review, native Skill invocation, interpretation quality, native hook
lifecycle, deployment. TypeScript compiler API, Flow and JSX in .js are not supported. Node is not pinned.

## Stage 6 independent review remediation (2026-12-18)

Reviewed head a0d63978eee12d1180b1cc8120865485de810fa6 (verdict REQUEST_CHANGES). The full review report was not
available in the PR or the local checkout; the six findings were taken from the remediation task statement.

Dispositions: (1) adapter snapshot: one read of .dune-hook.json (core.adapter_snapshot) serves parsing, validation,
proof, rules and pins for the Stop hook, check --analyzers and policy syntax, and the bytes are re-verified before every
analyzer starts; a changed adapter starts nothing. (2) single-file parser: the parser buffer runs in a bare vm context whose
require refuses every module during initialization and while parsing (also when the parser swallows the error); documented
as a loader restriction, not an OS sandbox; the single-file pin contract is unchanged, so nothing was escalated. (3)
deletion-only: analyzer failure is decided before the added-lines filter (normal, staged, parse-error, unavailable; a
valid deletion passes). (4) extensions: .mjs/.mts module, .cjs commonjs, .cts and the rest unambiguous; .mts/.cts reserve
angle-bracket assertions, .mts rejects export = and import = require, .cts rejects import.meta; all eight suffixes
are covered. (5) limits: one file_limit for comments and syntax, serialized request size (10 MiB, batches by serialized
bytes), bounded stdout/stderr, defined timeout and kill of the process Dune started on Windows and Linux; descendants are
not tracked or isolated and no isolation is claimed. (6) docs: analyzers, cli, contracts, lifecycle and usage agree on
the three entries, the proof contents, inventory exit 0 and the analyzers field in restore/rollback reasons.

Analyzer contract: unchanged (analyzer:js-family 1, pack 1.0.0). The pack has never been merged or released, so no
approval can rely on earlier behaviour, and the proof covers adapter bytes and contract numbers, not the analyzer script.

Test adaptation, disclosed: test_contract.test_concurrent_source_change_is_incomplete patched core.adapter; the end-of-
validation recheck now uses adapter_snapshot, so the same scenario (proof changes between the two reads must raise)
patches adapter_snapshot. The assertion is unchanged.

Evidence (local Windows, Python 3.12.10, Node 24.19.0): 462 permanent tests passed (432 retained, 30 new); 206/206
mutation controls detected (178 retained with anchors updated for moved text, 28 new), sourceRestored=true,
liveSettingsUnchanged=true. Run against the reviewed source a0d6397 the new analyzer tests give 36 failures and 5 errors,
so they detect the defects. Control anchors changed text only; no control or assertion was weakened. Two new controls were
first not detected because tests raised KeyError instead of failing an assertion; the tests were hardened and re-run.
Core SHA-256: b14609835a2370abf41afb65d6ddcfdf90cf47727cb72a48a3506a5f01ca37b1.

Not claimed: CI for this head until recorded on the PR, independent delta review, OS-level isolation, process-tree
cleanup, native Skill invocation, deployment. No merge. Stage 7 / PR #17 and OB-SF worktrees untouched.

## Stage 6 remediation round 2 (2026-12-19)

Reviewed head db56cbd9e6c7a45546d6afdd59c664b8840f7e22 (delta review REQUEST_CHANGES). Worktree D:\Dune-Stage6-Remediation,
branch claude/stage6-analyzers, PR #16 open. Stage 7 / PR #17 and OB-SF worktrees untouched; no merge; no live settings
or approval store touched.

Dispositions: (1) Rename x analyzer failure: scan_source now builds one queue of per-version decisions (check, nul,
exempt) after snapshot selection, scope classification and the rename exemption; the analyzer plan is derived from the
queue, so a file that needs no analysis is never sent, and the outcome loop reports a selected, authorized analyzer's
failure for every planned file before the added-lines filter. The rename exemption contract is unchanged (one removed
file exempts one new file; copies, edited renames and renames out of an excluded path are analyzed). (2) Approval
snapshot: dune approve, describe, core.approve, record and analyzer_report use one adapter_snapshot; after the human
confirms, the files are verified against the reviewed snapshot (before the lock, to create no home on refusal, and again
under the lock) and only the confirmed proof is stored; a mismatch is "changed after the review; nothing approved" with
no project code run and the approval store untouched; record_evidence guards each command. (3) Analyzer contract:
analyzer:js-family 1 -> 2 (pack 1.0.0, protocol 1); a contract-1 proof reads stale: rule contract changed and needs
explicit re-approval; adapters without analyzers keep identical proofs; no other contract or schema changed. (4)
exchange(): timeout, overflow and any BaseException (KeyboardInterrupt) kill and reap the direct child, release the
pipes under one shared grace deadline, and re-raise the original; process trees are not isolated (external boundary).
(5) .cts: top-level await and top-level for await are cannot parse (AST function-depth check over the pinned Babel
parser, source type unchanged); await inside functions, import = require, export = and .mts top-level await work.
(6) Docs: analyzers, contracts, cli, lifecycle, usage, CHANGELOG and this checkpoint state analyzer contract 2,
prerelease proof invalidation, the Approval snapshot lifecycle, inventory exit semantics (never gates because of
findings; an operational error exits 1) and that the loader restriction is not an operating-system sandbox.

Inventory exit contract (CTO decision after the first full regression): normal completion with findings exits 0; an
authorized selected analyzer that did not finish (unavailable, incompatible, failed, timeout, invalid-output, per-file
limit) exits 1 with the existing CLI error code, prints the whole partial report with analysisIncomplete and a stderr
line; unauthorized/unselected analysis stays unchecked with exit 0. The first full run (512 permanent tests passed; 230
of 231 controls detected; the one miss, analyzer-failure-masked-for-new-files, raised KeyError instead of an assertion,
log kept under .local/regression-20261218T1659118474723Z and .local/negative-controls) was kept as evidence and that
control was rewritten to drop the finding silently.

Evidence (local Windows, Python 3.12, Node 24): final full regression .local/regression-20261218T1720486602695Z:
520 permanent tests passed (462 retained, 58 new in tests/test_remediation.py); 238/238 mutation controls detected
(206 retained, of which 7 re-anchored for moved text with the same defect model and the same test, plus 32 new),
sourceRestored=true, liveSettingsUnchanged=true. Core SHA-256 f871c5beac7ef7efde442bd351096022b0be1ce7d92a79abde9e6371c94b981f.
Before-fix evidence against db56cbd9: .local/round2-before-fix (48 failures and 3 errors for the first 50 new tests;
the two core.approve confirmed-keyword errors are API-missing and not counted as verified defects; the inventory-exit
tests fail 5 of 8 with the 3 unchanged-behavior tests passing). Adjusted existing assertions: contract 1 -> 2 values in
test_analyzers (digest, catalog, report, parse_analyzers, compat report; the compat predicted-state test swaps which
installed-Core contract is stale, same defect model), and the real-parser table for .cts top-level await. Re-anchored
controls: analyzer-base-skip, analyzer-timeout-kill, analyzer-descendant-grace, staged-reads-working-tree, index-hunks,
api-index, approve-expected-proof (same defect, new code location). Not claimed: CI for the pushed head until recorded,
independent delta review, OS-level or process-tree isolation, native acceptance. No merge.

## Stage 7 dependency boundaries (2026-12-18)

Branch claude/stage7-boundaries, cut from the exact Stage 6 commit a0d63978eee12d1180b1cc8120865485de810fa6 (PR #16).
Dependency: acceptance of this stage is CONDITIONAL on acceptance of Stage 6. If Stage 6 changes during review, every
analyzer-related item here (imports capability, analyzer failure behaviour, proof, controls) must be revalidated and
this evidence regenerated. Decision record: docs/boundaries.md.

Decisions: a small built-in rule rather than wrapping Ruff, ESLint or dependency-cruiser (project-configured programs,
whole-tree rather than change-since-base, no approved baseline, no pinning); existing linter configuration is never
read, edited or weakened. Python imports use the standard library parser; JavaScript-family imports use a new `imports`
capability of the Stage 6 pack (version 1.1.0, contract and protocol unchanged). Contract 1 rule; adapter schema 1,
existing rule contracts and proposal schemas unchanged. Baseline = forbidden edges the file already had at the base are
tolerated; moved files are rechecked; unresolved imports are advisory unless onUnresolved is block.

Evidence (local Windows, Python 3.12, Node 24, tools/Invoke-Regression.ps1): 498 permanent tests passed (432 from Stage 6
plus 66 new in tests/test_boundaries.py), 224/224 mutation controls detected (178 + 46 new), sourceRestored=true,
liveSettingsUnchanged=true. Core SHA-256 dc1454908053ad804085442f5e4169e3abf450b8bfc159395f5ce127b23eea34.
Evidence: .local/regression-20261217T1818048531397Z/.

Preserved development evidence: the first control pass left 5 controls undetected (4 weak tests, 1 equivalent mutation
on a redundant guard that was removed with its control); tests were strengthened, none weakened. Existing exact
rule-set assertions (test_dune_cli, test_skill, test_analyzers) were updated to include the seventh rule.

Not claimed: CI for this head, independent review, native Skill invocation, interpretation quality, deployment.
Unsupported: dynamic/computed imports, TypeScript paths beyond declared roots and aliases, workspace resolution, cycles,
layers, transitive and runtime coupling.

## Stage 7 integration with Stage 6 round 2 (PROVISIONAL, 2026-12-19)

Branch claude/stage7-integration, cut from PR #17 head 50145c3940d096d968bc404af64b7eecb7224c96 and merged with PR #16
head 2dcdf40415e123b2cd974621be1f88c9551db27a (no history rewrite, no force-push; PR #17's branch is untouched).
PROVISIONAL: PR #16 is not accepted or merged, so every statement here is conditional on it. Integration decisions:
the analyzer script is Stage 6's vm single-file loader with Stage 7's imports capability added (and the .cts/.mts
format check applied to every capability); the pack is analyzer contract 2 here, contract 3 after the wave 2 merge below, version 1.1.0, capabilities comments,
syntax, imports; scan_source uses Stage 6's decision queue, extended with the boundary scope (rule applicability is
decided before reading any file) and with the base version of each changed boundary file in the analyzer plan; the
boundary scan receives the approval snapshot guard; check --analyzers reports an incomplete analysis for either rule's
analyzers. Stage 7 findings F1 to F5 are not yet remediated on this branch.

## Stage 7 remediation F1–F5 (PROVISIONAL, 2026-12-19)

Branch `claude/stage7-integration` (PR #17's branch and worktree untouched). Dispositions:

- **F1 snapshot isolation — IMPLEMENTED.** Approved base, index/HEAD and working tree each resolve imports against their own
  file list (`base_universe`, `current_universes`). An importer unchanged since the base gets decision `recheck` when a
  resolvable project file was removed or moved, or a file matching a `forbid` pattern appeared; unrelated additions do not
  re-send importers. No dependency graph.
- **F2 occurrence identity — IMPLEMENTED.** `tolerated`/`quiet` are `Counter`s keyed `(boundary, target)` and
  `(kind, specifier)` (specifier `None` for non-literal). Excess occurrences are reported; an unreadable or failed base
  version tolerates nothing. Two existing tests encoded the old set semantics and were corrected to the occurrence semantics
  (`test_a_pre_existing_edge_is_baseline_a_new_edge_or_new_file_is_not`,
  `test_a_baseline_unresolved_import_is_not_reported_again_but_a_new_one_is`,
  `test_a_pre_existing_javascript_edge_is_baseline_a_new_one_is_not`): each now asserts the second occurrence is reported.
- **F3 canonical paths — IMPLEMENTED.** `project_pattern` rejects empty, `.` and `..` segments, trailing slash and
  surrounding whitespace; roots and alias directories use the same check (`.` stays the one root spelling).
- **F4 scope isolation — VERIFIED.** The queue's scope check precedes every read; new tests cover NUL/unreadable files
  outside `from` in normal, staged and inventory modes. (On Windows `nul.py` is a reserved name, so fixtures use `blob.py`.)
- **F5 analyzer ownership — IMPLEMENTED.** `validate_rules` rejects different pins for one analyzer across `comments` and
  `dependencyBoundaries`; `describe()` lists analyzer contracts of both rules.

Evidence: `tests/test_stage7_remediation.py` (30 tests) fails 23/30 on PR #17's head `50145c3`
(`.local/stage7-before-fix/before-fix.log`) and passes 30/30 on the fix. 15 new controls (`RS` prefix) plus 6 re-anchored.
Full regression (`.local/regression-20261218T1830500392818Z`): **616 tests OK, 298/298 controls detected, sourceRestored=true, liveSettingsUnchanged=true**, Core SHA-256 `b790affd8f59df9103323edad4293635d2c278608caf0a55de796b37c22ef3d9`. CI for this branch has not run yet (no PR opened); not accepted.

## Acceptance remediation wave 2 (Track A) (2026-12-19)

Authority: CTO Decision "Dune V2 Acceptance Remediation Wave 2" after the independent review of PR #16 head
2dcdf40415e123b2cd974621be1f88c9551db27a (verdict REQUEST_CHANGES). This work is a new commit on
claude/stage6-analyzers; the reviewed SHA is untouched. Nothing is merged and no acceptance is claimed.

Dispositions: (DAH-A-04) closed as not a defect: the control counts are platform-specific (PR #16 Windows 238,
Linux 237; the difference is the Windows-only control evidence-command-resolution); reports now name the platform and
read the JSON summary, never a textual count. (DAH-A-01, P0) trusted_node replaces shutil.which: PATH is walked by hand;
empty, relative and drive-less rooted entries are never searched; the working directory is never searched; an entry as
written, its real folder and the real executable are all refused when inside the project (links and junctions
included); only node.exe qualifies on Windows (no node.cmd/.bat), an executable bit is required on POSIX; the resolved
real path is what runs; discovery (dune check --analyzers report) starts no candidate; with no trusted node the analyzer
is unavailable (fail closed). Reproduced first on 2dcdf40 with harmless fixtures and the NoDefaultCurrentDirectoryInExePath
variable removed: shutil.which returned the project-local node.CMD (denial of service; the marker file was not written
because the child runs in a temporary working directory, so code execution was not demonstrated and is not claimed).
Node trust is documented as an external deployment assumption; this is not an operating-system sandbox; the bare-name
git resolution in git_output is recorded as separate technical debt and was not rewritten. (DAH-A-02) a top-level
`await using` declaration in a .cts file is cannot parse (direct, in a block, nested, in a for-of head), valid inside
async functions and in .mts, checked against the real pinned @babel/parser. (DAH-A-03) the analyzer script is written as
analyzer.cjs, so a package.json "type": "module" in the temporary directory or any ancestor cannot change how it loads.

Approval compatibility decision: analyzer contract 3 (analyzer:js-family 2 -> 3; pack version stays 1.0.0, protocol
stays 1, comments contract stays 2, no other contract or schema changes). The contract digest of an adapter that selects
the analyzer changes, so every contract 1 or 2 prerelease approval reads stale: rule contract changed and needs explicit
re-approval; an adapter without analyzers keeps a byte-identical proof; approvals.json is never cleared or edited.
Exact proof evidence: .local/a01/proof-compatibility-before-after.log (plain adapter .dune-hook.json 7f86bc98...2d and
dune:rule-contracts 9816f75d...fd identical before and after; selected adapter contract digest
1c4038fb083844d91a86a41a496629e7698f5183279bf994d9b7a521407cb861 -> 70aaecf16ece641d0733c1a6863e8570405f7996011f4150758b5b07277ec260).

Evidence (local Windows 11, Python 3.12.10, node v24.19.0; Python 3.11 is not installed locally and is NOT RUN here,
CI only): .local/a01/before-2dcdf40-*.log (defect reproductions), after-*.log (corrected behavior),
new-suite-on-2dcdf40.log (the new tests against the unmodified reviewed source: 13 failures, 18 errors, 5 passes),
controls-wave2-subset*.log (isolated mutation runs). New permanent tests: tests/test_executable_trust.py, 35 tests.
New mutation controls: 17 common, 2 Windows-only, 1 POSIX-only; the POSIX-only control runs only in Linux CI.
The first full regression of this wave (.local/regression-20261219T0424147144069Z) is kept as failed evidence: 555 tests,
1 failure (this checkpoint did not yet contain the phrase analyzer contract 3) and 1 error (a test patched the whole
PATH, which also removed git; it now patches only the Node search). Final full regression (.local/regression-20261219T0437186946328Z, Windows, Python 3.12.10): 555 permanent tests passed (520 retained plus 35 new); 257/257 mutation controls detected on Windows (238 retained plus 19 new: 17 common and 2 Windows-only); Linux expects 255 (237 retained plus 17 common plus the 1 POSIX-only control), to be confirmed from CI; sourceRestored=true, liveSettingsUnchanged=true; Core SHA-256 1357cfa7af9c711668588efe1272ab185318597dfebfbf8095afa9a48d8fb1c2. Changed existing assertions are expected-value changes only (contract 2 -> 3, trusted_node-based node checks); no test was weakened or skipped. CI for the pushed head is recorded in PR #16.

## Acceptance remediation wave 2 (Track B) (2026-12-19)

Authority: CTO Decision "Dune V2 Acceptance Remediation Wave 2" after the independent review of PR #18 head
f6e521f72bc4b8d4a9a5b2a35bc1c80faa26639d (verdict REQUEST_CHANGES). New commits on claude/stage7-integration; the
reviewed SHA is an ancestor. Nothing is merged, no acceptance is claimed, PR #17 is untouched.

Integration (PROVISIONAL until Track A is independently accepted): Track A's corrected head ec9ca6dbf83e98265c82bcc170a31677627c315f
(PR #16, CI green on all four jobs) was merged into this branch with a merge commit 010f760facd65ecf9c4ef08c2a20435a74150594
(no rebase, no force-push). Four conflicts, resolved without changing either side's behavior: the analyzer table is pack
1.1.0 with the imports capability at analyzer contract 3; both sets of mutation controls and both checkpoint sections are
kept; expectations that named contract 2 now name 3 (test_boundaries, test_stage7_remediation) and Track A's contract
table test lists the dependencyBoundaries rule. After the merge the retained comments, syntax, imports, approval proof,
analyzer selection, snapshot identity, failure semantics and rule ownership suites all pass unchanged.

Dispositions. Duet N1-N4 and J1 were reproduced on the reviewed head first (.local/wave2/before-reviewer-trackB-f6e521f.log:
4 failures) and pass after the fix (.local/wave2/after-reviewer-trackB-fixed.log). Reviewer assertions are unmodified;
test_indep_trackB_js J2 (case mismatch is only an advisory by default) still fails by design: it is the documented
residual risk, not a defect to patch.
* DAH-B-01 (P0) HEAD is a snapshot of its own. A HEAD file equal to the base is now re-judged against HEAD's own universe
  when files of HEAD changed, so an uncommitted deletion cannot hide a forbidden edge committed in HEAD (N1), also when the
  importer is edited only in the working tree (N2); Approved Base, HEAD, Index and Working Tree stay separate; a finding
  only HEAD has is labeled "(committed in HEAD)"; the same occurrence in two snapshots is one finding.
* DAH-B-02 One eligibility contract: changes_for(snapshot) computes what differs from the base; an importable suffix
  concerns every importer, any other file (css, svg, a data file, no extension) concerns the JavaScript-family importers
  whose source contains its basename, because javascript_target reaches such files only by their exact written name.
  Resource budgets are unchanged (no importer is sent unless it names the file).
* DAH-B-03 Identical bytes with a NUL byte at the approved base are a pre-existing parse failure and are not reported when
  an unrelated file moved (decision "baseline"); changed bytes with a NUL byte, a newly introduced syntax error, a read
  failure and any analyzer failure (nonzero exit etc.) are always reported; tolerance is not generalized.
* DAH-B-04 A Python absolute import that leads to a project file outside the declared roots is explicitly unresolved
  ("it names a project file outside the configured roots"): advisory by default, blocking with onUnresolved block, never
  silently external; declared roots are not widened; third-party and standard-library names stay external and silent.
* J2 residual risks are written in docs/boundaries.md (case-sensitive static resolution, case-insensitive file systems,
  onUnresolved report versus block, unsupported runtime import mechanisms, assets by written name only); no runtime
  resolver was added.

Evidence (local Windows 11, Python 3.12.10, node v24.19.0; Python 3.11 not installed locally: NOT RUN, CI only):
before-fix run of the new suite on the merge head: .local/wave2/before-new-suite-on-merge-010f760.log (33 failures and 1
error); after: 29 tests OK. Full regression .local/regression-20261219T0508450264357Z: 680 permanent tests passed (616
retained, 35 from Track A, 29 new in tests/test_wave2_boundaries.py); 331/331 mutation controls detected on Windows
(298 retained, 19 from Track A, 14 new); Linux expects 329 (297 + 17 + 1 + 14), to be confirmed from CI;
sourceRestored=true, liveSettingsUnchanged=true; Core SHA-256 bc81874ffa1f6a40907078308c813efcd72b2c3c362d064766372305524b9b80.
Six existing controls were re-anchored (binary-source, analyzer-nul-bytes, boundary-recheck-unchanged/-removal/-addition/
-noise) because the anchored statements moved; same defect model, same test, still detected. One new mutant
(removing only the pre-filter in front of the HEAD re-judgement) is equivalent by construction (universe_affects repeats
the check) and was deleted rather than weakened. A first run of the new tests used the file name nul.ts, a reserved device
name on Windows; it was renamed. CI for the pushed head is recorded in PR #18.

## DAH-B-05 minimal remediation (2026-12-19)

Authority: "Dune V2 - Track A/B Final Integration Closure", Phase 2, after the independent Final Delta Review of
47e8fa15102ef12e351fb0a4957599072ddf3489 (Track B verdict REQUEST_CHANGES, one Low finding). New commit on
claude/stage7-integration; the reviewed head is its ancestor, no rebase, no force-push. Final integration with the accepted main
(Track A and Stage 4) is Phase 3 and waits for PR #16 to be merged by the owner; this section is therefore PROVISIONAL.

Finding. The asset recheck of DAH-B-02 re-judged only the JavaScript-family importers whose raw bytes contained the added or
removed asset's file name. The resolver works on the decoded specifier and on aliases, so the byte search was neither
necessary nor reliable. Duet reproduced two false negatives with the real Babel 7.29: an escape sequence in the specifier
(`'../data/secret\u002ecss'`, test_B02_prefilter_unicode_escape_in_specifier) and an alias that names the file itself
(`{"#styles": "data/secret.css"}`, test_B02_prefilter_alias_that_names_the_file_exactly). Both were reproduced here on the
unmodified 47e8fa1 first (.local/b05/before-duet-wave2-trackB-47e8fa1.log: 2 failures, `0 != 1 : found []`).

Fix (the CTO's preferred option). The byte prefilter is removed. When a file that is not a Python or JavaScript-family source is
removed, or one that matches a forbid pattern is added, in the snapshot being judged, every JavaScript-family importer in a
`from` scope is re-judged, conservatively; Python importers are not re-sent. changes_for() now returns (sources, assets) as two
booleans, universe_affects(where, suffix) lost its data argument and the HEAD branch no longer reads a blob it does not judge.
Failure semantics are the existing ones: a failing analyzer, a limit or an exhausted budget is a blocking finding for every
re-judged importer, never a pass. docs/boundaries.md states the rule, the cost and the residual limit (assets are found by the
decoded, statically written specifier only). Duet's B-04 observation (a project folder named like a third-party package) is
documented as well.

Evidence. Before the fix, the new suite tests/test_dah_b05.py (21 tests) fails 19 on 47e8fa1, all AssertionError, no import
or attribute errors (.local/b05/before-new-suite-on-47e8fa1.log); after: 21 OK (.local/b05/after-new-suite-fixed.log). It
covers six escape forms and three statement forms against the real parser, an exact-file alias, a directory alias, the
Working Tree, HEAD (asset committed then deleted in the working tree), Index (staged only) and one-finding deduplication,
tolerated baseline edges, asset addition and deletion, unchanged importers, bounded batches, identical bytes analyzed once,
analyzer failure and budget exhaustion fail closed, and no recheck when nothing changed. The reviewer's whole Track B set passes
after the fix (36 tests; only J2, the documented case-sensitivity residual risk, still fails by design;
.local/b05/after-duet-trackB-b05.log). Two older tests that encoded the removed prefilter were updated to the new semantics
(test_an_unrelated_asset_never_sends_an_importer_that_does_not_name_it became test_an_asset_that_cannot_create_a_hit_never_sends_an_importer,
and the documentation phrase list). Controls: boundary-asset-rechecks-every-importer was replaced (its mutation is now the
behavior) by boundary-asset-recheck-python-importers, boundary-asset-only-some-extensions was added, and
boundary-recheck-unchanged, boundary-head-snapshot-ignored, boundary-head-judged-by-working-tree-changes,
boundary-asset-never-rechecks and boundary-asset-removal-ignored were re-anchored with the same defect model and test; all
detected.

Full regression (.local/regression-20261219T1157189368493Z, Windows 11, Python 3.12.10, Node v24.19.0; Python 3.11 NOT RUN
locally): 701 permanent tests passed (680 retained plus 21 new), 332/332 mutation controls detected on Windows (331 retained
plus 1 net), sourceRestored=true, liveSettingsUnchanged=true; Linux expects 330. Core SHA-256
879e517eac63ca13c7ed9705c89bccea193dd9786f705407bebcf588efd6ff81. CI for the pushed head is recorded in PR #18.

## Track A integration closure (2026-12-19)

Authority: "Dune V2 - Track A/B Final Integration Closure", Phase 1, after the independent Final Delta Review of
ec9ca6dbf83e98265c82bcc170a31677627c315f (verdict APPROVE). Latest main: c56a684d5b107398912b0419496a483ef6b29db3 (PR #22,
Stage 4 npm distribution). Nothing is merged by this work and PR #16 is not merged by the implementer.

Integration: main was absorbed with a merge commit (c6092b23d6cdb8f177c6c6f27d8de5890fcf8e57, tree
9a69dee3c3f7b6bae819f409bcc20979bd800b00; parents ec9ca6d and c56a684). No conflicts, nothing edited by hand, no rebase and no
force-push; src/ and tests/ are byte-identical to the reviewed ec9ca6d (Core SHA-256 1357cfa7...b981 unchanged, the merge only
adds the npm distribution files, .github/workflows/npm.yml and docs/npm*.md). DAH-A-05 (macOS case-insensitive project-path
comparison, Low, non-blocking) is recorded as technical debt and is not changed in this round.

Verification on the merged head (local Windows 11, Python 3.12.10, Node v24.19.0; Python 3.11 and
macOS NOT RUN locally):
* Full regression .local/regression-20261219T1135083090507Z: 555 permanent tests passed, 257/257 mutation controls detected on
  Windows, sourceRestored=true, liveSettingsUnchanged=true.
* npm distribution: bundle.js and verify-bundle.js on the merged revision give SOURCE_VERIFIED (provenance ok, 6 Python
  modules, 15 package files); the node suites (bundle, candidate, interactive, launcher, lifecycle, package, shim, detection,
  remediation) ran 62 tests: 54 passed, 0 failed, 8 skipped (POSIX-only end-to-end cases on Windows); the npm mutation
  controls detected 35/35 with live settings unchanged (.local/npm-suites-1.log).
* Packaged CLI against the source CLI of the same revision (.local/packaged_cli.py, .local/packaged-cli-differential.json),
  same sandboxed home over a temporary repository: 14 read-only operations (--version, rules, policy discover, inspect,
  history, analyzers, compare, compat, rollback draft, check, check --mode inventory, diagnose, and review of a schema 2
  and of a schema 1 proposal) are byte-identical in stdout, stderr and exit code. The packaged CLI reports analyzer
  js-family contract 3, version 1.0.0, protocol 1, comments contract 2, the trusted Node path (node.exe from Program Files)
  and no project-local node; the schema 2 rollback draft and the schema 1 proposal are both parsed and rejected for empty
  human text; no approvals.json and no Dune home content was created.

Integration difference (needs a CTO/HH ruling; not changed by the implementer): the Stage 4 acceptance script
npm/scripts/accept.py requires the bundled Core to equal the Stage 5 base (BASE 1533db2) for every candidate
(`require(core.py == git show BASE:src/dune_hooks/core.py, 'Core changed')`, line 57), so the official npm distribution
gate fails with "Core changed" for any branch that changes Core, including PR #16 (reproduced at c6092b2,
.local/npm-accept-1.log; the build, verification and every later step of that script succeed when run separately as above).
The payload itself is already compared with its own git blob in the loop before that line. Proposed minimal change: apply the
base equality only when the payload revision is the base (`if rev == BASE:`). An attempt to make that edit in this session was
not permitted, so accept.py is unchanged and the npm distribution CI job of PR #16 is expected to fail on that line until the
rule for Core-changing branches is decided.

## Track A npm acceptance guard revision (2026-12-19)

Authority: "CTO Decision" after the Track A/B Final Integration Closure: Stage 6 is authorized to change Governance Core; the
fixed Stage 5 Core equality guard of the Stage 4 acceptance must not be applied unconditionally to later candidates.

Failed evidence (preserved, not edited): `npm distribution` run 50484369531 on 2d4dabf failed on all six jobs with
`ValueError: Core changed` (npm/scripts/accept.py compared the bundled Core with the Stage 5 base for every candidate);
local copies `.local/npm-accept-1.log`, `.local/npm-accept-2.log`, `.local/ci-evidence/npm-distribution-50484369531-before-guard-fix.log`.
The first attempt to scope the guard was declined by the permission layer and was not retried; the change was made only after
the CTO decision above.

Change (commit ed2b9db235c5cdbb0097db840e1c3564098e203c, tree 62d05160ba06d8ae6241245051ac490ef51b5b45): accept.py gained
`check_core(core, rev, base, base_sha256, cwd)`. The bundled Core must equal the Core of the exact candidate revision
(`rev` must be a full lowercase 40-hex commit id, never a ref or an abbreviation). A payload that IS the Stage 5 baseline must
still carry the Stage 5 Core, pinned by its SHA-256 (cd13cf1c...c31) and its Git blob. The baseline Core is not accepted for a
candidate that changed Core. Provenance (revision, tree), manifest, per-file blob, launcher-template and bundle checks are
untouched. docs/npm.md states the rule.

Tests and controls: tests/test_npm_acceptance_guard.py (13 tests; small temporary Git repositories, no Node, no ignored
fixtures): accepted candidate Core, six one-byte/format variants rejected, baseline Core rejected for a changed candidate,
another commit's Core rejected, full-commit-id boundary (ref, branch, short, empty, uppercase, 41 chars, None, range), missing
revision, baseline payload accepted/rejected/pinned, real pin value, wiring of audit() and the other integrity checks and the
documentation. 12 mutation controls (the harness now copies npm/ and routes `npm-` controls to npm/scripts/accept.py):
npm-guard-candidate-core-unchecked, -compares-the-fixed-base, -historical-baseline-dropped, -baseline-pin-dropped,
-abbreviated-revision, -uppercase-revision, -not-applied, -applied-to-the-fixed-base, npm-manifest-check-dropped,
npm-tree-check-dropped, npm-blob-check-dropped, docs-npm-core-identity. One mutant first reported NOT DETECTED
(`npm-guard-compares-the-fixed-base`: a success-path test let the refusal surface as an unrelated error); the test now asserts
acceptance explicitly and the mutant is detected (.local/controls-npm-guard-windows-py312.log keeps the first run).

Results on ed2b9db: Windows 3.12 full regression 568 tests OK, 269/269 controls, sourceRestored=true, liveSettingsUnchanged=true,
Core SHA-256 1357cfa7...1c2 unchanged (.local/regression-20261219T1227579586299Z). Official `python npm/scripts/accept.py`
unchanged invocation: exit 0, both clones SOURCE_VERIFIED, reproduced 14ad0fde..., node suites 62 tests / 54 pass / 0 fail /
8 skipped (POSIX-only), npm negative controls 35/35 (.local/npm-accept-3.log). Packaged CLI vs source CLI: 14 operations
identical; the bundled adapter proof (including `dune:rule-contracts` for analyzer js-family contract 3) is identical to the
source proof and matches an independently computed digest; the bundled Core is the bundled file; no approvals.json or home
content was created (.local/packaged-cli-differential-ed2b9db.json). CI: `npm distribution` run 50486861053 success on all six
jobs (ubuntu/windows/macos x 3.11/3.12; 62 tests, 61 pass on the Linux job, 36 controls there), `Portable regression` run
50486861065 success on all four jobs. Not merged; PR #16 awaits the owner's ruling.

## Track B final integration and DAH-B-05 hand-off (2026-12-19)

Authority: "Dune V2 - Track A/B Final Integration Closure", Phase 3, after PR #16 was formally merged by the owner (merge commit
fef8d8b3c823f023afaf8817f287c640b5814582 on main). PR #18 stays a Draft: not merged, nothing published or deployed, no
acceptance is claimed, PR #17 is untouched.

Integration. `git merge --no-ff origin/main` into claude/stage7-integration (merge commit
5f5e3ff1778ecd4739944b80a9d8353ed2cd4daf; parents 9a69c44 = DAH-B-05 head and fef8d8b = main). No rebase, no force-push; every
reviewed commit is an ancestor. Two textual conflicts, both resolved by keeping both sides and nothing else:
tests/negative_controls.py (the DOCUMENTS key sets were united; Track B's boundary controls kept their list and gained the
closing bracket in front of main's npm acceptance-guard controls) and DEVELOPMENT_CHECKPOINT.md (Track B sections, then main's
Track A sections). Everything else merged without conflict. Against main the tree differs only by Stage 7 and DAH-B-05
(docs, skills, src/dune_hooks/{cli,core,lifecycle,proposals}.py and their tests); `npm/`, `.github/`, docs/npm*.md and
tests/test_npm_acceptance_guard.py are byte-identical to main, so the accepted Stage 4 distribution and the Stage 6 analyzer
and approval contracts are preserved. Core SHA-256 879e517eac63ca13c7ed9705c89bccea193dd9786f705407bebcf588efd6ff81.

Local results on 5f5e3ff (Windows 11, Python 3.12.10, Node v24.19.0; Python 3.11 and Linux/macOS are covered by CI only):
- Full regression `.local/regression-20261219T1358462715388Z`: 714 permanent tests OK (701 before the merge plus the 13 guard
  tests from main); 344/344 mutation controls detected (332 Track B plus 12 npm guard controls), sourceRestored=true,
  liveSettingsUnchanged=true; the anchor check reported 0 bad anchors.
- The official `python npm/scripts/accept.py` ran unchanged and exited 0: both clones SOURCE_VERIFIED, reproduced
  520d3c48bf415548d750e358407bf9dbae0264f1d2b6913aafe19d23ebbe7a1d, node suites 62 tests (54 pass, 0 fail, 8 POSIX-only skipped), npm negative controls 35/35 detected,
  live settings unchanged (`.local/npm-accept-final.log`). The revised Core guard accepts this Core-changing candidate.
- Packaged CLI vs source CLI of the same revision: 14 operations identical; the bundled adapter proof (including
  `dune:rule-contracts`, analyzer js-family contract 3, pack 1.1.0 with the `imports` capability) equals the source proof
  and an independently computed digest; no approvals.json or Dune home content was created
  (`.local/packaged-cli-differential-5f5e3ff.json`).

Evidence for the Duet focused DAH-B-05 delta review (all under `.local/b05/` of the Track B worktree, which is not committed):
before-duet-wave2-trackB-47e8fa1.log (Duet's two tests fail on 47e8fa1: `0 != 1`), after-duet-trackB-b05.log (36 tests; only J2
fails, by design), before-new-suite-on-47e8fa1.log (19 of the 21 tests of tests/test_dah_b05.py fail before the fix, all
AssertionError), after-new-suite-fixed.log, controls-b05-subset-windows-py312.log. The fix itself is the commit 9a69c44
(section "DAH-B-05 minimal remediation" above): the byte prefilter is removed and every in-scope JavaScript-family importer is
re-judged when a forbidden asset appears or a non-source file disappears. Suggested review focus: src/dune_hooks/core.py
`scan_source` (`changes_for`, `universe_affects`, the HEAD branch), tests/test_dah_b05.py, the re-anchored boundary controls,
and docs/boundaries.md. Known residual risks are unchanged and documented (case-sensitive resolution, J2; assets are found by
the decoded static specifier only).

CI for the pushed head is recorded in PR #18. The work stops here until the independent review.

## Track C cross-rule invariant tests (PROVISIONAL, 2026-12-19)

Branch `claude/trackc-invariants` (worktree `D:\Dune-TrackC`), cut from `claude/stage7-integration` @ `f6e521f`.
`tests/test_invariants.py` (22 tests, INV-01..INV-10 with `comments` and `dependencyBoundaries` selected together) and
eight controls (`inv-*`, `cli-inv-*`, all detected in an isolated run); `docs/invariants.md` maps each invariant to its
tests and states which have no dedicated control (INV-07, INV-09, INV-10). No source change: no new defect found.
Full regression (`.local/regression-20261218T1944418655760Z`): **638 tests OK, 306/306 controls detected, sourceRestored=true, liveSettingsUnchanged=true**, Core SHA-256 `b790affd8f59df9103323edad4293635d2c278608caf0a55de796b37c22ef3d9` (identical to `f6e521f`: no source change). CI pending until the PR runs; not accepted.

## Track C final integration (2026-12-20)

Authority: "Dune V2 - Track C / Stage 8A / Stage 8B Final Closure", Phase A. Starting identities were verified before any work:
origin/main ef0f9a04e89ef8f4980bcf4619d01cc0c05ad784 (Stages 4-7 accepted and merged), PR #21 head
55cdaa54a15160c2f37adaa0f61f392c2889ebe4, worktree D:\Dune-TrackC clean. Track C stays test-only. Nothing is merged by this
work, no acceptance is claimed, no Governance Core file is touched.

Integration. `git merge --no-ff origin/main` (merge commit f9b33167a2608209147eae101bfa2bcdcdb000c1, tree
069b7cf67976af439ffc3d4058315167eeda9381; parents 55cdaa5 and ef0f9a0). No rebase, no force-push. One textual conflict,
DEVELOPMENT_CHECKPOINT.md, resolved by keeping both histories (main's sections, then Track C's); tests/negative_controls.py and
CHANGELOG.md merged without conflict. Against main the tree differs only by the five Track C files (CHANGELOG.md,
DEVELOPMENT_CHECKPOINT.md, docs/invariants.md, tests/negative_controls.py, tests/test_invariants.py); `git diff origin/main
HEAD -- src npm .github` is empty. The invariants therefore run against the final accepted Stage 6/7 Core (analyzer js-family
contract 3, pack 1.1.0 with `imports`, `dependencyBoundaries` including the DAH-B-05 recheck) and the accepted Stage 4 npm tree.

Finding disposition. No product defect found: all 22 invariant tests (INV-01..INV-10, comments and dependencyBoundaries selected
together) pass unchanged on the final Core; no test or control was edited, skipped or weakened for the integration. Nothing to
report to the CTO.

Results (Windows 11, Python 3.12.10, Node v24.19.0; Python 3.11, Linux and macOS are covered by CI only):
- Targeted: `test_invariants` 22 tests OK; the 8 invariant controls (`inv-*`, `cli-inv-*`) all detected in an isolated run
  (`.local/controls-inv-windows-py312.log`); anchor check 352 controls, 0 bad anchors.
- Final-candidate full regression `.local/regression-20261220T0906385128492Z`: 736 permanent tests OK (714 on main plus 22),
  352/352 mutation controls detected (344 plus 8), sourceRestored=true, liveSettingsUnchanged=true, Core SHA-256
  879e517eac63ca13c7ed9705c89bccea193dd9786f705407bebcf588efd6ff81 (identical to main's).
- Stage 4 npm compatibility: the npm tree and the acceptance guard are byte-identical to main and the Core is unchanged, so the
  npm distribution workflow is the gate (recorded in PR #21).

Residual risks (unchanged, from docs/invariants.md): INV-07, INV-09 and INV-10 have no dedicated mutation control; the
invariants are tests of the shipped behavior, not proofs. The work stops here for the independent review.

## Stage 8A complexity evaluator (PROVISIONAL, 2026-12-19)

Branch `claude/stage8a-complexity` (worktree `D:\Dune-Stage8A`), cut from `claude/stage7-integration` @ `f6e521f`.
Evaluator only: `function_metrics`, `complexity_thresholds`, `complexity_findings` in `core.py`; `docs/complexity.md`;
`tests/test_complexity.py` (18 tests) with hand-derived golden fixtures `tests/golden/complexity.json` (7 cases); 16
controls `complexity-*` (all detected in an isolated run). IMPLEMENTED/VERIFIED locally for the evaluator.
CONDITIONAL: rule integration, adapter schema, approval contract, JavaScript capability. Full regression (`.local/regression-20261218T1902559602151Z`): **634 tests OK, 314/314 controls detected, sourceRestored=true, liveSettingsUnchanged=true**, Core SHA-256 `8b05fcab266852fb3fcf5a61c007fb8f68ac4016e21b87b224afac94a1bcd66c`. CI is pending until a PR exists; not accepted.

## Stage 8A final integration (2026-12-20)

Authority: "Dune V2 - Track C / Stage 8A / Stage 8B Final Closure", Phase B. Starting identities verified before work: origin/main
ef0f9a04e89ef8f4980bcf4619d01cc0c05ad784, PR #19 head 52bea214bee6deb71c1d293207747a2e10503682, worktree D:\Dune-Stage8A clean.
The original evaluator specification (docs/complexity.md) is unchanged in meaning; Stage 8A stays evaluator-only: it is not
a catalog rule, not in the adapter, the approval proof, the hooks or the CLI. Nothing is merged and no acceptance is claimed.

Integration. `git merge --no-ff origin/main` (merge commit 8c3b235f6ecf4c41d1deb2b1d2876ecdb1d2c71c, tree
8988005248c1db0e548696b3cf583d4b37880faa; parents 52bea21 and ef0f9a0). One textual conflict, DEVELOPMENT_CHECKPOINT.md, resolved by
keeping both histories; src/dune_hooks/core.py, tests/negative_controls.py and CHANGELOG.md merged without conflict. Against main
the tree differed only by the seven Stage 8A files. Core bytes change (the evaluator lives in the hash-pinned core.py), so the
Stage 4 acceptance guard (revised in PR #16: Core is verified against the exact candidate revision) is the relevant gate.

Verification against the Phase B list (what was run, not assumed):
- Complexity calculation, threshold boundary, baseline/candidate (ratchet), determinism, failure semantics: the existing 18
  tests of tests/test_complexity.py and 16 hand-derived golden/limit mutation controls pass unchanged on the merged Core.
- New permanent tests/test_complexity_closure.py (20 tests): the shipped limits at and one past their boundary (exactly 1 MiB
  and 5000 functions measured, one more is a limit; bytes counted as UTF-8 bytes), unmeasurable sources return no functions and
  a message, output identical across processes with different hash seeds, findings order independent of function order, one
  source's metrics independent of other sources, inputs never mutated, malformed thresholds rejected before comparison, no
  project code executed and no file created, and the evaluator-only claim (not in RULES, ANALYZERS or validate_rules; not
  referenced from any Core function outside the evaluator nor from cli/proposals/lifecycle; not in the adapter approval
  proof; documentation states what is not claimed). 9 new controls (all detected).
- Scope isolation: the evaluator takes one source at a time and reads nothing else; there is no scope, snapshot or Git handling
  to isolate until an integration exists (see gap G3).
- Existing Analyzer and Dependency Boundary: unchanged by this work; the full regression and CI include their suites.

Finding (found by this closure, fixed): FINDING-8A-1. An `elif` chain of about a thousand branches raised an uncaught
RecursionError out of `function_metrics` (nesting_depth recurses once per nested block), which violates the documented rule
that an unmeasurable source is a `limit` status and never a pass. Reproduced first: `.local/deep/before-fix-deep-sources.log`
(three genuine RecursionError failures plus one wrong expectation of mine, 200 branches have cyclomatic 201) and
`.local/deep/before-fix-deep-sources-2.log` (after correcting my expectation: 2 failures and 2 errors, all the RecursionError).
Fix (commit db04fdfa34289270bbdba0973b8ab020e8faa833): `function_record` is guarded in `function_metrics` and returns status
`limit`, message `too deeply nested to measure`; metrics of every source that measured before are unchanged. Tests
`DeepSources` (3) and controls `complexity-recursion-uncaught`, `docs-complexity-measure-limit`; docs/complexity.md names the
limit. The other deep inputs probed (99 nested ifs, 20000-operand BoolOp, 3000-term chains, 90 nested functions) already
returned ok, parse-error or limit.

Integration gaps for CTO ruling (nothing below is built; each is a decision, not a defect of the evaluator):
- G1 Rule and adapter: no rule name, configuration schema (thresholds, include/exclude, base, ratchet, modes, onUnchecked), proposal
  schema, lifecycle inspect/compare signals or skill documentation exist.
- G2 Approval: the rule would need a contract number in the `dune:rule-contracts` proof; the Core bytes already change with this PR, so
  every installation needs the normal re-approval after the merge, independent of integration.
- G3 Scope, snapshot and base: the evaluator receives one source; which files, which snapshot (working tree, index, HEAD) and which
  approved base are measured, and how renames and moves (a renamed function is a new function) are treated, are undefined.
- G4 Failure mapping: `parse-error` and `limit` are data. `complexity_findings` returns no findings for a source without
  functions, so an integration that forgets to read the status would pass an unmeasurable file. A blocking mapping, as the other
  rules have, must be specified; an alternative is to make the findings function itself report the status.
- G5 Input type: the byte limit is exact for bytes; for `str` input it counts characters (the 8B evaluator encodes text first).
  The integration must pass bytes or the evaluator should normalise like 8B.
- G6 Language scope: Python only; JavaScript-family complexity needs an analyzer capability and a contract decision.
- G7 No time budget: the work is bounded by the byte and function limits, not by seconds.

Results on db04fdfa34289270bbdba0973b8ab020e8faa833 (Windows 11, Python 3.12.10, Node v24.19.0; Python 3.11, Linux and macOS are
covered by CI only):
- Full regression `.local/regression-20261220T1017275907235Z`: 752 permanent tests OK (714 on main + 18 existing complexity + 20 new);
  369/369 mutation controls detected (344 + 16 existing + 9 new), sourceRestored=true, liveSettingsUnchanged=true; anchor check 0 bad
  anchors. Core SHA-256 daa770e81dcc61f6df9dc71fadf7a4acde285ca6eb2d06b38c3984e96f4a10c1 (Core changes: the evaluator plus the fix).
- Official `python npm/scripts/accept.py` (unchanged invocation) on this Core-changing candidate: exit 0, both clones SOURCE_VERIFIED,
  reproduced 26fa5e8a...cf42, node suites 62 tests (54 pass, 0 fail, 8 POSIX-only skipped), npm controls 35/35, live settings unchanged
  (`.local/npm-accept-final2.log`). The same acceptance on d9b699f (before the fix) also exited 0.
- Packaged CLI vs source CLI: 14 operations identical; the bundled adapter proof (analyzer js-family contract 3) equals the source
  proof and an independently computed digest; the packaged rule catalog does not list a complexity rule; no approvals.json or home
  content was created (`.local/packaged-cli-differential-final.json`).
- Isolated control runs: `.local/controls-complexity-windows-py312.log`, `.local/controls-complexity-recursion-windows-py312.log`.

Residual risks: G1-G7 above are open decisions; FINDING-8A-1 is the only defect found and is fixed; deeper adversarial shapes beyond
those probed may exist. CI for the pushed head is recorded in PR #19. The work stops here for the independent targeted review.

## Stage 8A final integration closure (2026-12-20)

Authority: "Dune V2 - Stage 8A Final Integration Closure" (Integration Only). CTO disposition: Duet independent review of PR #21
APPROVE and of PR #19 (head e51e807ab240bf9c0455ce4bfb54e44280d8acc2) APPROVE, evaluator-only, no blocking findings; review ZIP
SHA-256 84c870376b8646b737d19af34357ab0b93aa0b9ab0d76847adaa1abbb2647f8a (not available in this session; its findings are cited
here only by the identifiers the CTO disposition names). PR #21 was verified MERGED (merge commit
1862c91bc84c42d30c7e36353d6fdfaec7540f1b) before any step. No feature was added and the Complexity rule is not enabled.

Integration. `git merge --no-ff origin/main` into claude/stage8a-complexity: merge commit
5685a1402623d8aa6888f51e6ff44aa88194504f, tree 5bbe2b8f5d66f597531ad1d676c258082aa3ab61, parents e51e807 (the reviewed head) and
1862c91 (main). No rebase, no force-push; the reviewed head is a parent.

Reviewed source identity. `src/` of the merge commit is byte-identical to the reviewed head: core.py blob
5f0cc46fca7ebe066ca98783bacc0453cdfe7d7d in both; `git diff e51e807 HEAD -- src` is empty. The Stage 8A tests
(tests/test_complexity.py, tests/test_complexity_closure.py), tests/golden/complexity.json and docs/complexity.md are also
byte-identical to the reviewed head. Main's Core (blob 8f113791...) lacks the evaluator; the merge adds nothing to Core beyond the reviewed
evaluator, and Track C added only tests and documentation. Governance, the Approval Contract and Hook behavior are unchanged.

Conflict resolution matrix (the three textual conflicts Duet predicted; both sides kept whole, nothing dropped):
| File | Side from main (PR #21 Track C) | Side from PR #19 (Stage 8A) | Resolution |
|---|---|---|---|
| CHANGELOG.md | "Unreleased - Track C cross-rule invariant tests" section | "Unreleased - Stage 8A complexity evaluator" section | Track C section first, then Stage 8A |
| DEVELOPMENT_CHECKPOINT.md | Track C final integration section | Stage 8A final integration section and the earlier Stage 8A section | main's sections first, then Stage 8A's |
| tests/negative_controls.py | `IV` list: 8 invariant controls (`inv-*`, `cli-inv-*`) | `CX` list (16) and `CC` list (9) complexity controls | complexity lists, closing bracket, then the invariant list; 377 controls, 0 bad anchors |

Targeted results (Windows 11, Python 3.12.10; no full local regression by instruction, the exact-head CI is the gate):
- tests/test_complexity.py + tests/test_complexity_closure.py + tests/test_invariants.py: 60 tests OK (18 + 20 + 22).
- Controls run in isolation (`.local/controls-merge-targeted-windows-py312.log`): 33/33 detected (25 complexity including the docs
  control, 8 invariant). Anchor check: 377 controls, 0 bad anchors (369 on the reviewed head plus the 8 Track C controls).
- Expected totals the full CI run must show: 774 permanent tests (752 + 22) and 377 Windows controls (Linux two fewer); the PR
  comment records the CI run IDs and the observed counts.

Non-blocking debt register (carried unchanged; nothing is fixed or extended in this closure):
- TC-01 (Track C) and 8A-T1 (Stage 8A): non-blocking findings of the independent review; details are in Duet's review package.
- G1-G9: integration conditions for any future Complexity Hook Rule. Known from this checkpoint (gaps recorded in "Stage 8A final
  integration (2026-12-20)"): G1 rule/adapter/proposal schema; G2 approval contract number; G3 scope, snapshot, base and rename
  handling; G4 failure mapping (`complexity_findings` yields nothing for an unmeasurable source, so the caller must read the status);
  G5 byte limit exact for bytes, character count for `str`; G6 JavaScript-family; G7 no time budget. G8 and G9 were added by the
  review and are not reproduced in this session.
- Core bytes of this PR differ from main's, so an installed approval needs the normal re-approval after the merge.
- Track C residual risks (INV-07, INV-09, INV-10 have no dedicated control) are unchanged.

Status: READY_FOR_TARGETED_DELTA_REVIEW. PR #19 stays a Draft; nothing is merged, published or deployed; Stage 8B is not
integrated; Stage 9 stays frozen.

## Stage 8B Type-1 duplication evaluator (PROVISIONAL, 2026-12-19)

Branch `claude/stage8b-duplication` (worktree `D:\Dune-Stage8B`), stacked on `claude/stage8a-complexity` @ `52bea21`.
Evaluator only: `duplication_items`, `duplication_parameters`, `duplication_index`, `duplication_findings` in `core.py`;
`docs/duplication.md`; `tests/test_duplication.py` (23 tests) with hand-derived golden fixtures
`tests/golden/duplication.json` (5 cases); 15 controls `duplication-*` (all detected in an isolated run).
CONDITIONAL: rule integration, adapter schema, approval contract, JavaScript and cross-language duplication.
Full regression (`.local/regression-20261218T1924594699678Z`): **657 tests OK, 329/329 controls detected, sourceRestored=true, liveSettingsUnchanged=true**, Core SHA-256 `ce980586460cdb72a89a5975e02ba28310973ba5b0f0a6b392f443a9b7455cb2`. CI pending until the PR runs; not accepted.

### Stage 8B independent review remediation (2026-12-19)

Reviewed head `3a6a7c7` (REQUEST_CHANGES by dot, report `Dune-Stage-8B-Independent-Review-3a6a7c7.md`). Remediation on the
same branch, no rebase. H-1 line endings, H-2 byte limit and result completeness (`status`/`complete`, `baseFiles`,
`incomplete`), H-3 lexical errors (including 3.12 OP/NAME tokens for stray characters), M-1 f-string as one literal token,
L-1 region aggregates (`maxCurrent`/`minBase`, `members`): IMPLEMENTED and VERIFIED on Python 3.12 locally.
Before evidence: `.local/stage8b-remediation/` (probe log, new suite on the reviewed head: 63 failures + 14 errors,
the three original survivors reproduced on the reviewed head). Python 3.11 locally: NOT RUN (not installed); verified
by CI only. Full regression (`.local/regression-20261219T0341470382568Z`, Python 3.12.10, Windows): **688 tests OK,
347/347 controls detected, sourceRestored=true, liveSettingsUnchanged=true**, Core SHA-256
`971e847f2a82894517a40be67dca85c49fe63b90ac5325ec7e08fb4f7a660246`. CI and the new head SHA are recorded in PR #20.
Awaiting Delta Review; not accepted.

### Stage 8B non-blocking remediation and evidence reconciliation (2026-12-19)

Authority: "Stage 8B Non-blocking Remediation / Evidence Reconciliation" addendum; scope PR #20 / claude/stage8b-duplication only.
Starting point verified: remote head aaf3673d7285e69ebfff778896c9bc0b9ada43ff, reviewed head 3a6a7c7 is its ancestor, worktree clean,
PR #20 draft. CI of aaf3673 (run 50440960033): ubuntu 3.11, ubuntu 3.12, windows 3.11, windows 3.12 all success. New commit on
the same branch, no rebase, no force-push. Label: **REMEDIATION CANDIDATE - AWAITING INDEPENDENT DELTA REVIEW** (not accepted).

Finding audit (status at aaf3673 -> action in this commit):
* H-1 line endings: FIX_ALREADY_PRESENT; no change.
* H-2 byte limit and completeness: FIX_ALREADY_PRESENT; NEEDS_FIX in evidence only: added the true-limit boundary tests (2,000 and
  2,001 files per side; 500,000 and 500,001 qualifying windows unpatched, windows below the token minimum do not count; 1 MiB - 1,
  1 MiB and 1 MiB + 1 bytes for ASCII text, multibyte text and bytes, on both sides). One real defect found while writing them:
  a corpus-level limit lost which side hit it; the result now carries corpus-level `incomplete` entries
  (`side`, `file: null`, `status: limit`) and a side-prefixed message.
* H-3 lexical errors: FIX_ALREADY_PRESENT; no change (3.12 OP/NAME stray characters via `malformed_token`).
* M-1 f-string as one exact-source literal token: FIX_ALREADY_PRESENT; added both-version evidence: token threshold at 3, 4 and 5
  tokens for every spacing, a nested f-string with a different quote is one literal, and the PEP 701 same-quote nesting limitation
  is characterized per interpreter version (>= 3.12 one literal, < 3.12 not). BLOCKED_DECISION: whether the literal-token model
  or a normalization of f-string internals is wanted is a reversible candidate decision for the CTO/HH.
* L-1 region aggregates (`maxCurrent`, `minBase`, `members`): FIX_ALREADY_PRESENT; no change.
* Six dot mutants: durable (controls in tests/negative_controls.py, detected).
* Purity: new static call-site scan of the eight evaluator functions for forbidden callees plus dynamic sentinels on eval, exec,
  compile, open, io.open, os.system, popen, exec*, subprocess Popen/run, tempfile.mkdtemp, Path.open/read_text/read_bytes with a
  hostile source.
* E3 net-count behavior: characterized by tests (moved copy and remove-plus-add of equal multiplicity are not reported; the second
  and third copies are; existing duplicates, comment edits and renamed identifiers are not findings; a malformed base tolerates
  nothing and the result is incomplete). BLOCKED_DECISION: net count versus occurrence identity is recorded in docs/duplication.md
  as a decision awaiting the CTO/HH; it is not changed here.
* Resource risk: 500,000 qualifying windows is bounded by count, not by CPU or memory time; documented, not changed.
* dot's Unicode vector 39907252c0ae094c27da29815641fa2f718eb68ddde8690a2d00206b20e80edf: **NOT REPRODUCIBLE from the supplied
  evidence** (the input text is not in the evidence; 212 candidate constructions were tried, none hashed to it). Hand-written
  vectors remain the oracle. Needs the original input from dot.
* Local Python 3.11: **NOT RUN** (not installed locally); 3.11 evidence comes from CI only.

Evidence (local Windows 11, Python 3.12.10): tests/test_duplication.py 68 tests OK; 42 duplication controls detected on 3.12 (33
earlier + 9 new; 41 are expected on 3.11, where three f-string/operator controls do not exist and two lexical-error controls do).
Full regression .local/regression-20261219T0534435949198Z: 702 permanent tests passed (688 retained + 14 new), 356/356 mutation
controls detected on Windows with Python 3.12 (347 retained + 9 new), sourceRestored=true, liveSettingsUnchanged=true, Core
SHA-256 7ae1cde4c37255f9d05652939e5a6f102e942a3e11c97918b87d7bb874da9e40. Counts differ per platform and interpreter; the CI of the
pushed head is recorded in PR #20. Earlier evidence kept: .local/stage8b-remediation/ (before-reviewed-head, survivors, new suite
on 3a6a7c7: 63 failures + 14 errors; controls-subset-py312-reconcile.log). Decisions awaiting the CTO/HH: f-string token model,
net count versus occurrence identity. No scope leakage: no other branch, no rule/CLI/Stop/adapter/approval integration, no
Type-2/3/4, no live settings, approval store, OB-SF or npm use.

## Stage 8B final integration and closure (2026-12-20)

Authority: "Dune V2 - Stage 8B Final Integration & Closure". Identity gate (Phase 0) passed before any change: PR #19 verified MERGED
(merge commit af97662d59857e07075e2d2a2a667acc676cc1b1; the approved Stage 8A head 0a50e2efbb719db6e52026742e4873ce9c908bb5 is an
ancestor of main); origin/main af97662d59857e07075e2d2a2a667acc676cc1b1; PR #20 head 2a0bd71841075e68c06c584cecd9755ba1648adf, tree
a81ac8356fc7a14343d0da4768f5b6fb4fc669de, worktree clean, PR a Draft. Stage 8B stays evaluator-only: no Complexity or Duplication
Hook Rule is enabled and no Governance or Approval Contract behavior is changed. Nothing is merged and no acceptance is claimed.

Integration (Phase 1). `git merge --no-ff origin/main`: merge commit 21b4bb327d720230e28c994e52c199d74c2f8985, tree
f835670781734e72c6d63bb7b659038881e68089, parents 2a0bd71 (the reviewed Stage 8B head) and af97662 (main). No rebase, no force-push.
Two textual conflicts, both resolved by keeping both sides whole (nothing dropped); src/dune_hooks/core.py and
tests/negative_controls.py merged without conflict.
| File | Side from main | Side from PR #20 (Stage 8B) | Resolution |
|---|---|---|---|
| CHANGELOG.md | Track C section and Stage 8A section | Stage 8B section | Stage 8B, Track C, Stage 8A, Stage 7 (main's order kept) |
| DEVELOPMENT_CHECKPOINT.md | Stage 8A final integration and closure sections | Stage 8B sections | main's sections first, then the Stage 8B sections |
| src/dune_hooks/core.py, tests/negative_controls.py | Track C (tests), Stage 6/7, 8A fix | Stage 8B evaluator and controls | automatic, no conflict; 419 controls, 0 bad anchors |
Against main the tree of the merge commit differs only by the seven Stage 8B files (CHANGELOG.md, DEVELOPMENT_CHECKPOINT.md,
docs/duplication.md, src/dune_hooks/core.py (+187 lines), tests/golden/duplication.json, tests/negative_controls.py,
tests/test_duplication.py). Reviewed source identity: the duplication section of core.py (from `DUPLICATION_LIMITS` to
`JS_RESOLVE`, 11383 characters) is byte-identical to the reviewed head; tests/test_duplication.py, tests/golden/duplication.json and
docs/duplication.md are byte-identical to the reviewed head. The accepted Stage 8A evaluator is present with its recursion fix
(`too deeply nested to measure`), and Stage 4, 6, 7, Track C and 8A implementations, tests and controls come from main unchanged.

Documentation debt closure (Phase 2, Duet D-01), commit d51e8dfcaf6e31d62032d9ca432a432d1a06e6b9: docs/complexity.md section "Known
limits and technical debt" records 8A-R1 (the depth limit depends on the caller's stack), 8A-R2 (SyntaxWarning and `-W error` change
parsing), 8A-R3 (Python version syntax differences), 8A-R4 (default values and decorators of nested definitions are counted for
neither the parent nor the nested function), G8 (warning handling) and G9 (Python version syntax compatibility), and keeps G4 as the
item that blocks enabling the Complexity rule. Each statement was measured first (R2: `-W error` turns an invalid escape sequence into
`parse-error`; R4: `def g(x=(1 if a else 2))` and `@d(1 if a else 2)` leave both functions at cyclomatic 1, a lambda default counts for
the parent) and is pinned by tests/test_complexity_limits_documented.py (14 tests; R3 asserts both interpreter versions, never
skips); four controls (`complexity-nested-defaults-counted`, `complexity-warnings-silenced`, `docs-complexity-limits-g4`,
`docs-complexity-limits-warnings`), all detected. R3 on Python 3.11 is asserted by the test but was not run locally (3.11 is not
installed); CI covers it. No evaluator code changed, TC-01, 8A-T1 and the other non-blocking items stay in the register.

Finding disposition matrix (Stage 8B, all carried unchanged from the reviewed head and re-verified by the retained tests/controls):
| Item | Disposition on this integration | Evidence |
|---|---|---|
| H-1 line endings | preserved | tests LineEndings, Normalization |
| H-2 byte limit and completeness | preserved | tests Limits, TrueLimits, Completeness |
| H-3 lexical errors | preserved | tests LexicalErrors |
| M-1 f-string as one literal token | preserved; DECISION still pending with the CTO/HH, contract unchanged | tests FormattedStrings |
| L-1 region aggregates | preserved | tests OverlapsAndRegions |
| True-limit boundary, purity, net-count, f-string threshold, corpus diagnostics | preserved | tests TrueLimits, Purity, NetCountCharacterization, FormattedStrings, Completeness |
| E3 net count vs occurrence identity | DECISION still pending with the CTO/HH, behavior unchanged | docs/duplication.md |
| dot's Unicode vector 39907252c0ae094c27da29815641fa2f718eb68ddde8690a2d00206b20e80edf | EVIDENCE GAP, unchanged: the original input is not in the evidence; no new guessing | previous reconciliation |
| Duet D-01 (8A-R1..R4, G8, G9) | CLOSED as documentation, pinned by tests | Phase 2 above |

Results (Windows 11, Python 3.12.10; Python 3.11 not installed locally; no full local regression, by instruction):
- Targeted: tests test_duplication + test_complexity + test_complexity_closure + test_complexity_limits_documented + test_invariants: 142
  tests OK. The 42 Stage 8B duplication controls: 42/42 detected in isolation (`.local/controls-8b-targeted-windows-py312.log`); the four
  new D-01 controls detected; anchor check 423 controls, 0 bad anchors (377 on main, 42 from Stage 8B, 4 new). The control set is
  complete: no control of main or of Stage 8B was removed or changed.
- npm compatibility: the npm tree and the acceptance guard are byte-identical to main; the Core changes (the duplication evaluator),
  which the revised guard (Core verified against the exact candidate revision) accepts; the `npm distribution` workflow on the exact
  head is the gate and its run is recorded in PR #20.
- The full-suite counts per platform and interpreter come from the exact-head CI run and are recorded in the PR comment, not predicted here.

Consolidated technical debt register (nothing below is fixed or extended in this closure):
- Stage 8B: M-1 f-string token model and E3 net-count decision (CTO/HH); dot's Unicode vector EVIDENCE GAP; the 500,000-window limit is
  bounded by count, not by time or memory; no JavaScript or cross-language duplication; rule integration conditional.
- Stage 8A: G1 rule/adapter/proposal schema; G2 approval contract number; G3 scope, snapshot, base and rename handling; **G4 failure
  mapping (blocking for enabling the Complexity rule)**; G5 byte versus `str` limit; G6 JavaScript family; G7 no time budget; G8 warning
  handling; G9 Python version syntax compatibility; 8A-R1..R4 (documented, D-01); TC-01 and 8A-T1 (cited by identifier, Duet's package not
  available in this session).
- Track C: INV-07, INV-09 and INV-10 have no dedicated mutation control.
- Core bytes of this PR differ from main's, so an installed approval needs the normal re-approval after the merge.
- Stage 9 stays frozen; PUB-tool, deployment and npm publication are outside this work.

Status: READY_FOR_STAGE8B_FINAL_DELTA_REVIEW. PR #20 stays a Draft. The work stops here.

## Stage 8B CI correction on the final integration head (2026-12-20)

The exact-head CI of d9d6fb066f65c2a3874a871907739423315401a8 is preserved as failed evidence: `Portable regression` run 50638956080
failed on both Python 3.11 jobs (ubuntu and windows) and passed on both 3.12 jobs; `npm distribution` run 50638956032 passed 6/6.
Each failing job ran 856 tests with exactly one failure and nothing else (`.local/ci-evidence/portable-50638956080-ubuntu-3.11-failed.log`,
`.local/ci-evidence/portable-50638956080-windows-3.11-failed.log`): `test_complexity_limits_documented.Warnings.
test_the_evaluator_does_not_install_a_warning_filter_of_its_own`, a test added in this closure. It assumed the warning raised by an
invalid escape sequence is a `SyntaxWarning`; before Python 3.12 it is a `DeprecationWarning`, so the assertion was wrong on 3.11
(the local interpreter is 3.12 and 3.11 is not installed, which is why only CI could show it). It is a defect of the new test, not of
the evaluator, the merge or any reviewed code. Fix in a new commit (no rebase, no force-push): the test accepts either category,
and docs/complexity.md 8A-R2 now states the category difference and that the default filters ignore it on 3.11; the documentation
test pins that sentence. The R2 behavior itself is unchanged and was already correct on 3.11 (warnings-as-errors still gives
`parse-error`; that test passed on both 3.11 jobs). The final head and its CI run IDs are recorded in PR #20.

## Stage 8B final targeted remediation: H-1 encoding with universal newlines, H-3 Unicode identifiers (2026-12-21)

Request: independent reviewer dot, REQUEST_CHANGES (Evaluator-only) on `9efa10f8ab6707086301cbc9e8a83f0f750668fc`; CTO scope is exactly two
confirmed evaluator correctness defects. No new Stage, no refactor of the Governance Core, no Complexity or Duplication Hook Rule enabled, no
Approval Contract change, Stage 9 stays frozen. Accepted scope is untouched: M-1 (one exact-source literal token per f-string), E3 (corpus-wide
net-count baseline), H-2, L-1 and D-01 closed; the historical Unicode vector `39907252...0edf` stays NOT REPRODUCIBLE FROM ORIGINAL EVIDENCE.

Evidence gap, stated plainly: dot's original reproduction inputs were not available in this session (not in the repository, the checkpoint
or the Downloads folder). The reproductions below are built from the two defect classes as reported and judged by Python's own parser; they
are not dot's bytes and are not claimed to be. Python 3.11 is not installed locally (3.12.10 only), so H-3 cannot show on the real 3.11
tokenizer here: the 3.11 token shape is rebuilt from the real stream in the tests (`legacy_tokens`) and applied on every interpreter, and the
real 3.11 behavior is confirmed only by the exact-head CI jobs.

### H-1 root cause and fix
`source_lines()` called `tokenize.detect_encoding(io.BytesIO(data).readline)`. `BytesIO.readline` ends a line at LF only, so with CR-only or
mixed endings the "first two lines" were the whole file (or a line that began long after the declaration), and any non-ASCII byte in them
made the declaration invalid. Fix (core.py, `source_lines`): detection reads a copy whose endings are universal newlines
(`data.replace(b'\r\n', b'\n').replace(b'\r', b'\n')`); the ORIGINAL bytes are still what is decoded, the byte limit still counts the original
bytes, the UTF-8 BOM and a PEP 263 cookie behave as before, string contents and explicit escape sequences are untouched, and an unknown or
contradictory cookie or bytes invalid for the declared encoding are still `parse-error`.
Before (`9efa10f`, probe `.local/dot-final/before-fix-probe-9efa10f.log`): parser accepts, evaluator `parse-error` for Latin-1 cookie on line 1
with CR-only, cookie on line 2 with CR-only, cp1252 cookie with CR-only. After (`.local/dot-final/after-fix-probe.log`): zero rows where the
parser accepts and the evaluator does not; zero rows where the parser rejects and the evaluator accepts.

### H-3 root cause and fix
The 3.11 tokenizer matches a name with `\w+` and reports every other character, including valid identifier characters such as a combining
mark (Mn/Mc) or U+00B7, as its own ERRORTOKEN, so a legal identifier arrived as NAME + ERRORTOKEN pieces and `malformed_token` rejected it.
Fix: new `identifier_character()` and `lexical_tokens()` in core.py. Directly adjacent NAME and ERRORTOKEN pieces whose characters can begin or
continue an identifier are joined into one NAME holding the exact source spelling (no NFKC; fingerprint contract unchanged); the joined text
must itself pass `str.isidentifier()` in `malformed_token`, unchanged. Every other ERRORTOKEN, any gap between pieces, a mark that begins an
identifier, and a joined text that is not an identifier remain `parse-error`. `malformed_token` itself is NOT modified, so the original
illegal-character checks are not loosened. Lexical only and pure (no execution, import, compile, `ast` or `unicodedata` in the new code).
Exhaustive check (`.local/dot-final/exhaustive-codepoints-after-fix.log`): every code point U+0080..U+10FFFF (surrogates excluded) in the
middle and at the start of an identifier, on the real tokenizer and on the rebuilt 3.11 shape: 4,447,744 decisions, 551,340 accepted by the
parser, 2 mismatches, both U+FEFF at the start of a `str` (a BOM once the `str` is treated as its UTF-8 bytes, documented, not an identifier
rule, not changed). Defense in depth: the character filter in `lexical_tokens` is redundant with the final `isidentifier()` check for the
verdict (a non-identifier error token would be rejected either way); it is pinned directly by a unit test on the token types so it is not
dead, and it keeps a stray error token an error token.

### New permanent tests and mutation controls
`tests/test_duplication_final.py`: 23 tests (CookieWithUniversalNewlines 9, UnicodeIdentifiers 8, Contract 5, Documentation 1).
Against the reviewed source (`9efa10f` src + the new file, `.local/dot-final/before-fix-new-suite-9efa10f.log`): 13 of the 23 tests fail (62 assertion
failures, plus 6 AttributeError because lexical_tokens and identifier_character do not exist there); the other 10 pass on both sides because they pin what
must not change (illegal sources stay parse-error, string contents, byte limit, fingerprints). After the fix: 23/23 OK. Existing `test_duplication.py` (68 tests) is byte-identical and passes; with the complexity-limits
tests 105 targeted tests pass. Controls: 11 new, all detected on Windows 3.12 (`.local/dot-final/controls-h1-h3-windows-py312.log`):
`duplication-cookie-read-from-raw-bytes`, `-cookie-cr-not-a-line-end`, `-cookie-crlf-not-a-line-end`, `-identifier-pieces-not-joined`,
`-identifier-join-across-a-gap`, `-identifier-any-error-token`, `-identifier-spelling-altered`, `-joined-name-must-be-identifier`,
`-identifier-character-always`, `docs-duplication-cookie-newlines`, `docs-duplication-identifier-join`. All 51 `duplication-*` controls
(the original 42 plus 9) detected, none weakened (`controls-all-duplication-windows-py312.log`). Anchor check: 434 controls, 0 bad anchors.
First run of the new controls had three NOT DETECTED (two pointed at a test that could not see the redundancy above, one needed an
upper-case joined identifier); fixed by adding the direct `lexical_tokens` test and the identifier `A\u0301B\u00b7C`, not by weakening anything.

### Finding disposition
| Finding | Disposition |
|---|---|
| H-1 encoding / universal newlines | fixed, tests + controls, docs |
| H-3 Unicode identifiers (3.11 ERRORTOKEN) | fixed, tests + controls, docs; real-3.11 confirmation by CI only |
| M-1 f-string token model | accepted scope, unchanged |
| E3 net-count baseline | accepted scope, unchanged |
| H-2, L-1, D-01 | closed, unchanged |
| Historical Unicode vector | NOT REPRODUCIBLE FROM ORIGINAL EVIDENCE, not guessed |
| Windows 3.11 ResourceWarning flake (`test_remediation` CLI subprocess stderr) | technical debt, not in this round |

Changed files: `src/dune_hooks/core.py`, `docs/duplication.md`, `tests/test_duplication_final.py` (new), `tests/negative_controls.py`,
`DEVELOPMENT_CHECKPOINT.md`. Full regression was deliberately not run locally; the exact-head CI is the gate and is recorded in PR #20.
Core bytes changed again, so an installed approval needs the normal re-approval after the merge (unchanged consequence of this PR).

Status: READY_FOR_TARGETED_FINAL_REVIEW once the exact-head CI is 10/10. PR #20 stays a Draft. The work stops here.

## Stage 8B final targeted remediation: CI correction on 26dbbc0 (2026-12-21)

The exact-head CI of `26dbbc0096e1be86b3c9e7bed8633187ab6f4c8c` is preserved as failed evidence: `npm distribution` run 50659214208 passed 6/6;
`Portable regression` run 50659214080 failed on both Python 3.11 jobs (ubuntu and windows; 879 tests, 2 failures each, nothing else) and the
3.12 jobs passed (`.local/ci-evidence/portable-50659214080-failed.log`). The failing test was my own new
`UnicodeIdentifiers.test_every_valid_identifier_is_accepted_and_spelled_exactly_by_both_tokenizer_shapes`, subtests `Other_ID_Start` and
`Other_ID_Start alone` (`\u2118x`, `\u2118`) on the REAL 3.11 tokenizer: status `parse-error`.

Root cause (a defect of the H-3 fix, not of the reviewed code, and the exact risk stated above that the 3.11 shape was rebuilt, not observed):
CPython 3.11's tokenizer matches `Whitespace + group(..., Name)`. When the regex fails at a character that is not `\w`, the one character it
reports as ERRORTOKEN is the first WHITESPACE character before it, so `x = \u2118y` gives an ERRORTOKEN `' '` (one per whitespace character),
then an ERRORTOKEN `\u2118`, then NAME `y`. My `lexical_tokens` joined only the identifier pieces, so the whitespace error token still
reached `malformed_token` and the legal identifier was rejected. It only affects an identifier whose FIRST character is not `\w` (Other_ID_Start
such as U+2118, U+212E, U+309B) after whitespace; identifiers that start with a `\w` character and combining marks inside a name were
correct. I read the 3.11 `Lib/tokenize.py` source (text only) to confirm this; I did not run a 3.11 interpreter (one was fetched to the
scratchpad and its run was denied by the permission classifier; it was not retried, and nothing from it is evidence here).

Fix (new commit, no rebase): `lexical_tokens` drops a whitespace-only ERRORTOKEN (` `, tab, form feed) only when the token directly after
it is an adjacent ERRORTOKEN (the character that failed, judged on its own, so a stray `$` or `\u00d7` still rejects the source); a whitespace
error token anywhere else is passed on and rejected. A "first character" is now "not adjacent to a pending piece". The test shape
`legacy_tokens` now reproduces the whitespace tokens. Reproduced before the fix, locally on 3.12: the same 2 failures as CI
(`.local/ci-evidence/local-legacy-shape-with-whitespace-before-fix-26dbbc0.log`); after: 27/27.
New tests (4): whitespace before a non-`\w` identifier start (space, tab, form feed, runs; parser-checked and identical on both shapes), the
same whitespace before a character that is NOT an identifier stays `parse-error`, two names in a row stay lexically fine, and a unit test of
the drop rule with its negatives (non-adjacent, not followed by an error token, alone). New controls (4, all detected):
`duplication-whitespace-error-token-kept`, `-dropped-anywhere`, `-drop-needs-adjacency`, `-kinds`. Three earlier controls were re-anchored
to the new code (`-identifier-pieces-not-joined`, `-join-across-a-gap`, `-any-error-token`); their detection was re-run, not assumed. One
candidate control ("treat every error token as whitespace") was removed because it is an equivalent mutant (the stray character is rejected
either way); an unkillable mutation is not claimed as a control.
Exhaustive re-check, now also with `x = <ch>b` and `x =<TAB><ch>` forms, on the real tokenizer and the rebuilt 3.11 shape: 8,895,488
decisions, 1,096,420 accepted by the parser, 2 mismatches, the same two U+FEFF at the start of a `str` (documented, unchanged)
(`.local/dot-final/exhaustive-codepoints-after-fix.log`). Totals now: `tests/test_duplication_final.py` 27 tests; 55 `duplication-*` controls
(42 + 13 new) and 2 `docs-duplication-*` on Windows 3.12, all 57 detected (`.local/dot-final/controls-all-duplication-windows-py312.log`); anchor
check 438 controls, 0 bad anchors. The counts in the previous section (23 tests, 11 controls) describe `26dbbc0` and are superseded here.
Lesson recorded: a shape reproduced from reading a tokenizer is a hypothesis; only the real 3.11 CI job is the oracle, and it caught what the
reconstruction missed. The final head and its CI run IDs are recorded in PR #20.

## Desktop H3-B final boundary remediation (2026-12-22)

HH accepted the Desktop migration and explicitly assigned Desktop as the sole
Stage 8B development node; Laptop stopped writing and retains historical evidence.
Receipt verification remains 1111 package files / 1117 mappings / 1117 restored
files PASS. Independent migration records are D:/Dune8B-Acceptance-A73F95.
Manual ownership handoff is not an OS-enforced cross-machine lock.

Base HEAD 6b4115d2a55a49050464f9e4f06341bb499c2c7e, tree
09504e0b3e58e086ab6e0c32c05fb0b988902067, branch claude/stage8b-duplication,
accepted main af97662d59857e07075e2d2a2a667acc676cc1b1 were verified clean
against GitHub. HH's Dune-Stage8B-H3B-Final-Boundary-Remediation.md is the CTO
reconstructed scope, not dot's original Markdown. Dot's evidence ZIP with digest
2ce2db33491ddf3a5a974948c6898fada968af3173039a1ecde51c4c4c5b7c90 was not
received or verified. These are independent Desktop reproductions.

Before evidence uses real CPython 3.11.9 and 3.12.10, including raw token types,
spelling and positions, ast.parse oracle, items and complete findings at thresholds
3/4. The six new tests fail with 9 assertions on original 3.11; original 3.12
passes. The seven identifier examples and exponent-sign boundary reproduce the
reviewed defect. Existing exploratory cp950 output failure was retained; UTF-8
invocations use fresh files and do not change system settings.

The minimal evaluator fix joins an adjacent NUMBER/OP's longest valid identifier
prefix only when the whole resulting identifier is valid. Any unconsumed suffix
is lexically retokenized at original source columns. Thus ℘1e+2 becomes ℘1e,+,2
instead of swallowing a numeric exponent. Spelling, gaps, normal numbers, literals
and illegal characters retain their treatment. No AST, source execution, file,
network or subprocess access is added to evaluation. M-1/E3 and Approval/Governance
contracts are unchanged. H-1/H-2/L-1/D-01 remain closed.

Native 3.11 and 3.12 each passed all 102 duplication tests (95 existing plus seven
new). After matrices have identical items and full threshold/findings results.
Five new controls cover numeric splitting, Unicode digit OP, operator suffix,
discarded suffix and gaps. All 443 permanent mutation anchors are valid.
The first 3.11 control run exposed a test indexing an empty result on mutation;
an explicit status assertion now catches that defect. Failure evidence retained.
The 3.12 control run also established that native complete NAME tokens do not exercise the legacy repair branch; an explicit legacy-fragment unit stream now supplements the native evidence on both runtimes. Final native control totals and exact-head ten-job CI are recorded in the
independent delta package after verification. No full local regression requested;
formal CI executes full regression and npm acceptance.

Final targeted native runs both completed with exitCode=0: 102/102 tests each,
61/61 duplication/docs controls on Python 3.11 and 62/62 on Python 3.12,
sourceRestored=true and liveSettingsUnchanged=true. All controls use disposable
copies. Full baseline CI will include the five new controls and seven tests.
The supplied global AGENTS.md and Desktop global file have identical SHA-256
F4AE97D03A5514FBE5530D6385504E0320889763FFE0DE24197886EE2EF0C067; although
the supplied timestamp is newer, no content replacement was necessary.

Evidence is under .local/h3b-desktop/. Native acceptance/adoption remain on their
separate historical baseline and are not certified by this evaluator work.
H1-B non-UTF-8 comment probing and Windows ResourceWarning remain nonblocking debt.
Historical Unicode vector 39907252...0edf remains NOT REPRODUCIBLE FROM ORIGINAL
EVIDENCE. H3-B awaits independent closure review. Stage 9 stays frozen.

## Stage 8B numeric token reconstruction — PR #20

Reviewed base 74ae000f6224aa2d04b78f2198c981e544ddcf10. Independent review
closed the seven H3-B identifiers. The remaining evaluator defect was the
artificial end of input after a split NUMBER. Rebuild the contiguous source
from the identifier boundary, stopping at gaps and nonnumeric barriers.
No hook, approval, CI matrix or Stage 9 changes.

Native Windows 3.11.9 improved from 48/208 to 208/208 on dot's generated
expressions. 3.12.10 stayed at 208/208. Both passed all 254 reviewer rows
and matched the prior seven identifiers and one operator example. All 208
spaced pairs agree after repair, including two findings at three tokens and
none at four. Duplication tests passed 105/105 on each interpreter. Isolated
controls detected 64/64 and 65/65 respectively, including suffix truncation,
gap crossing and replay. Local evidence lives in .local/numeric-20261222T190457/.

Previous runs 51008580010 (4/4) and 51008580016 (4/6, both macOS cancelled)
are historical only. Exact candidate CI is pending at commit time. Consult
the independent review receipt in that evidence directory for final SHA, tree,
runs and gate. Require all ten jobs and verified execution of new tests.
Keep Stage 9 frozen and leave merge to the user.

## Deployment readiness remediation (D01-D04), branch claude/deployment-remediation

Base main af97662. Independent of Stage 8B (PR #20) and Stage 9; neither is included. The earlier local commit 533b054
(guidance wording) was checked: it touches only `guidance_block` and one test, overlaps none of D01-D04, and has the open
review condition IV-01. It is preserved as the local branch claude/guidance-analyzer-scope and is not part of this branch.

- D01 `enforceable` is false for an unusable analyzer; `readiness` separates the six questions. Only repository tests read
  `enforceable`; three of them had recorded an all-zero pin as enforceable and now assert the opposite.
- D02 Core order comes from declared versions and contracts, downgrades are refused, duplicate commands are diagnosed. An
  installed 0.1.0 CLI is not changed by this and can still downgrade.
- D03 `init` and `diagnose` report Git tracking and the matching ignore rule.
- D04 redirected output is UTF-8 and JSON is ASCII-only.

No deployment, live hook, approval, PATH entry or other project was changed. Test and CI results are recorded in the pull
request for its exact HEAD, not here. Status: awaiting independent review; not merged and not published.

## PR #23 R1 integration

The historical D01-D04 entry above describes 35e991e. This integration includes main 6a185e3
(Stage 8B, #25 pipe lifecycle, #24 read-only checks and inventory). Both histories are preserved.
Stage 9, guidance commit 533b054 and IV-01 remain separate. No release, deployment or approval.
Acceptance requires fresh regression evidence, cross-review and independent review of the final revision.
