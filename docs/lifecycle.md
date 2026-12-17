# Rule lifecycle (Stage 5)

Decision record and reference. Stage 5 adds read-only inspection, history and comparison of rule
configuration, and three reviewed proposal actions (`disable`, `restore`, `rollback`). It adds no
database, service, adapter field or rule contract. Core bytes are unchanged, so no existing approval
proof changes.

## Decision

| Question | Decision | Why |
| --- | --- | --- |
| Where is history kept? | Git commits of `.dune-hook.json` | Already authoritative, reviewable and offline. No second store to drift from it. |
| Where is a disabled rule kept? | Nowhere in the adapter. A disable is a removal whose exact configuration is committed at HEAD | An adapter field would be rejected by every older Core and would add a schema element. |
| How does a proposal name a past state? | Proposal schema 2 adds `history: {"commit": "<full id>"}` | Review can verify the claim instead of trusting prose. Older CLIs reject schema 2. |
| Who writes policy? | Nobody here. Every operation is read-only or a review of a proposal | The existing flow (authorized edit, then `dune approve`) is unchanged. |

Rejected: a persistent lifecycle service, a `disabled` adapter field, and a per-project selected
contract number. Contract bumps stay global and rare ([contracts](contracts.md)).

## Six different things

| Thing | Authority | Shown by |
| --- | --- | --- |
| Supported rules | `core.RULES` of the running CLI | `dune rules`, `dune policy inspect` |
| Selected rules | the working-tree `.dune-hook.json` (HEAD and index are reported separately) | `dune policy inspect` |
| Approved policy | the proof recorded per root and agent in `approvals.json` | `dune policy inspect`, `dune diagnose` |
| Installed Core | `installation.json` entries, each under `releases/<sha256>/core.py` | `dune policy compat` |
| Rule contract versions | supported number per rule; part of the proof once above 1 | `dune policy compat` |
| Historical configurations | commits that touched the adapter path | `dune policy history` / `compare` |

## Commands (all read-only)

| Command | Result |
| --- | --- |
| `dune policy inspect` | Supported, selected, committed and last-historical state per rule; approval status per agent; installed Cores. |
| `dune policy history [--rule R] [--max-count N]` | Commits that touched the adapter, newest first, with validity, digest and per-rule digests. `--max-count` is 1 to 500 (default 50). With `--rule`, only commits that changed that rule. Deleted and invalid versions are listed. |
| `dune policy compare --from REV [--to REV]` | Per-rule added, removed or modified with type-exact field differences, other adapter fields, informational review signals and a unified diff. `--to` defaults to the working tree. |
| `dune policy compat` | Static integrity and contract check of each installed Core, predicted approval under it, and an upgrade plan. |
| `dune policy rollback --rule R --from REV` | A schema 2 restore or rollback proposal with empty human text. |

A revision that begins with `-`, contains a newline or does not resolve to a commit is refused before
Git sees it. Output always states `writes: none` and `approvalGranted: false`.

## Proposal actions (schema 2)

`history.commit` must be a full lowercase commit ID, name a commit exactly (not a tag object or tree),
be an ancestor of HEAD and contain a valid adapter. Everything else in the proposal is checked as for
schema 1, including stale-input digests, "only the named rule may change", baseline availability and
scope metadata.

| Action | Requires | Reason keys |
| --- | --- | --- |
| `disable` | rule selected; configuration equal to HEAD's; `history.commit` is HEAD; `proposedConfiguration` null; not the last rules-only rule | `disable` |
| `restore` | rule unselected; configuration exactly equal to the rule at `history.commit` | `restore` + each field that differs from the rule's latest committed configuration |
| `rollback` | configuration exactly equal to the rule at `history.commit`, or null when that commit did not select it; must change something | `rollback` + changed fields (+ `remove` when removing) |

The fields compared are `base`, `include`, `exclude`, `apis` and `onUnchecked` for source rules, and the
whole value for `sha256` and `evidence`. Dune does not infer glob containment: any difference needs a
stated reason, so an older and weaker configuration cannot return silently. A baseline is never moved
by these actions.

## Approval

Approval stays the Core's exact proof comparison (adapter, checker, guidance and rule contracts per root
and agent). Git history never grants it. Restoring bytes that equal the currently recorded proof passes
only because the Core compares the current files with that record; restoring after a different state was
approved is stale. `dune policy inspect` labels a history commit whose adapter digest matches the record
as `adapterDigestMatchesHistoryCommit`. That is evidence about bytes, not authorization.
Review output carries `historicalApprovalApplies: false`.

## Installed Core compatibility

Each installed Core is read as text and its `RULES` contract literals and `ADAPTER_SCHEMA` are parsed
with `ast`. The Core is never imported or run. Integrity values: `verified` (SHA-256 equals its release
folder), `tampered`, `missing`, `outside-releases`, `invalid-manifest-entry` and `unparseable: <why>`.
Only a verified, parsed Core produces a prediction: `current`, `stale`, `missing`, or
`incompatible: installed Core does not support <rules>`. Anything else is `unknown`, never compatible.

The upgrade plan lists `dune update --check --all`, `dune update --all` and `dune approve` for a human
to run. Nothing is executed, installed or approved.

## Limitations

- History is Git's view of one path with default simplification. Renames of the adapter, shallow
  clones and rewritten history limit what is visible. `mayBeTruncated` reports a full window.
- The "most recent committed configuration" used for restore reasons is found within the newest 500
  adapter commits. A rule not selected in that window is compared against nothing.
- A removal cannot be told from a disable afterwards. Only the recorded commit identifies a restore point.
- Compat predictions cover rule names, contract numbers and schema. Field syntax accepted by an older
  Core is not evaluated; use `dune update --check --all`.
- Inspection reads the working tree, index and HEAD at one moment. Repeat it after edits.
- Native Skill invocation, interpretation quality, native hook lifecycle and deployment are not
  established by these deterministic checks.
