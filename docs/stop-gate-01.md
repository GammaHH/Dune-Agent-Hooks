# STOP-GATE-01 decision contract

This track owns DH-03. It uses the existing [execution contract](contracts.md),
local Git reads and the same canonical per-agent proof. The states below are
internal decisions. No new host field, authorization mechanism or bypass is added.

| Observation on Stop or SubagentStop | Decision | Existing host response and next step |
|---|---|---|
| Ordinary non-Git directory, no metadata, adapter, approval, guidance or redirected Git identity | SKIP_NOT_APPLICABLE | Empty object. No project program |
| Bare repository confirmed by Git, including a gitfile pointing to a bare store, no retained governance | SKIP_NOT_APPLICABLE | Empty object. A linked worktree is evaluated independently |
| Confirmed worktree, no adapter or retained governance | SKIP_NOT_APPLICABLE | Empty object |
| Valid adapter, current agent trust and proof, all required checks complete | PASS | Existing success or advisory response |
| Policy violation on first Stop | BLOCKED_POLICY | Block with reason. One continuation may fix the problem |
| Violation with stop_hook_active | BLOCKED_POLICY | continue false with unresolved reason. No further automatic continuation |
| Approval missing, stale or Codex trust missing | INCOMPLETE | continue false. Review project files, trust and approval manually |
| Known root missing metadata or adapter, including under another checkout | INCOMPLETE | continue false. Restore that worktree. Only the owner may end governance |
| Broken HEAD, config, linked worktree metadata, mismatched root or indeterminate identity | INFRASTRUCTURE_ERROR | continue false. Preserve work, verify Git metadata, then diagnose the exact root |
| Git not eligible, cannot start or exits unexpectedly | INFRASTRUCTURE_ERROR | continue false. Verify the trusted Git installation and PATH manually |
| Partial clone with required objects present | Evaluate normally | No implicit network operation |
| Required object unavailable | INCOMPLETE | continue false. Follow [local object recovery](cli.md#full-and-partial-git-clones) |
| Git or checker timeout | TIMEOUT | continue false. Inspect the timed-out operation and correct the cause |
| Checker or infrastructure failure | INFRASTRUCTURE_ERROR | continue false. Inspect diagnostics and repair dependencies |
| Keyboard interruption during a run | CANCELLED | continue false. Interrupt events themselves remain a no-op |

A handled incomplete response includes stopReason and systemMessage. Every new
event rechecks the current inputs. No retry loop, failure counter, cached pass or
persistent exemption exists. A transient failure can clear on the next invocation.
On repeated failure stop the agent and repair Git outside the hook. Preserve changes,
check the intended worktree with a trusted Git, run dune diagnose and dune check,
then retry the original event. Do not reset metadata, fetch, disable hooks, copy
approvals or approve a changed adapter automatically. A new root requires fresh review.

Check lexical and resolved tool boundaries before running Git. Require agreement
between the nearest actual metadata and Git's canonical top level. An inner retained
governance record cannot fall through to the outer repository. Governance hints do
not authorize checker execution. Keep normal worktrees, subdirectories and Git
worktree files valid. Stop does not claim to detect a process that never started or
was externally killed.

## Owner recovery

A warning before a normal outside-repository diagnostic does not imply failure.
A bare repository requires a separate successful bare-status check. Broken metadata,
unexpected exits and inaccessible roots stay incomplete. Inspect ownership if Git
refuses the checkout. Dune never sets safe.directory. Check approvals.json and
installation.json against the owner's backups if the Dune state itself is unreadable.

If an approved checkout loses its metadata, restore the original Git/worktree
metadata first. For intentional retirement, remove any registered guidance through
the normal owner command at the exact restored root, then use dune release --project
with that exact root. Never target an enclosing checkout. A detected different
root is refused. If no Git root remains, no adapter or guidance remains and only
a retained approval is left, the owner may explicitly name that exact path with
dune release --project to end that registration. This uses the same transaction,
backup and exact approval keys as normal release. No hook performs that action,
and an implicit current-directory release cannot select an orphan.

If an enclosing checkout would replace the lost project, refuse the operation.
The owner must first recover a verified inner root from a known-good backup or
separately re-establish that root before retiring it. Never change an enclosing
project to clear this error. Hosts with safe.bareRepository=explicit may refuse
bare discovery. Leave such cases incomplete and inspect the Git policy manually.

## Regression matrix

| Fixture | Evidence required |
|---|---|
| StopGate host matrix | JSON from the Core run entry for both agents and events. Success, policy, repeated Stop, missing approval and unconfigured directory |
| OwnerRecovery and StopGate | Bare, linked worktrees, orphan release, exact removal and parent preservation |
| StopGate identity and repair | Invalid HEAD/config and nested metadata, absent metadata with retained approval, ambiguous roots, no checker on uncertainty, restoration |
| StopGate infrastructure | Missing Git, unexpected failure, Git timeout, checker failure, cancellation, manual recovery |
| Diagnostics | Partial clone before and after restoring the necessary blob, read-only trace and lexical/physical tool exclusions |
| Contract | Existing checker timeout, stale approval, native trust and continuation bounds |
| Independent live UAT | NOT RUN. Observe each native host, loaded definition, user trust, interruption and repeated Stop only with separate authorization |

## Recovery clarification for 0.3.0-rc.3

If a marker is found between the working directory and the nearest Git root, check whether an
inner checkout lost metadata. Preserve the adapter, restore the original metadata if applicable
and check the exact root. Only after the owner has verified a misplaced file may they back it
up and relocate it. An orphan release cannot remove this marker. Run `dune diagnose` and retry
both events. A nested project must never silently fall through to the outer policy.

Excessive nesting during Python comment analysis is a per-file parse failure. Unexpected
validation exceptions in `run` must return a terminal incomplete response. A host completing,
exit zero, missing output and a bare `{}` are insufficient evidence for a governed PASS.
