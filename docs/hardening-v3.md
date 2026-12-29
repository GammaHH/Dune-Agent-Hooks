# HARDENING-V3 · release gates

This is a pre-release candidate. A deployment requires a new owner decision, an approved
tag, both packages from that tag, independent acceptance and a verified recovery window.
No step here approves a project or changes a live trust setting.

## Finding map

| Finding | Change | Permanent verification or remaining gate |
|---|---|---|
| SG-N01 / V3-03 | Keep healthy preview rows, mark incomplete scopes and preserve atomic writes | Updates.test_partial_preview_retains_healthy_projects_and_refuses_partial_batch |
| SG-N02 | Give separate recovery instructions for a misplaced marker | StopGate.test_misplaced_adapter_recovery_preserves_outer_governance |
| H02-N01 | Accept only the two missing-object reports, require no fetch and restored history | Diagnostics.test_partial_policy_history_missing_is_not_invalid on Git 2.43 and current Git |
| SG-N06 | Real absorbed gitlink and directory alias through both events | StopGate.test_absorbed_submodule_and_directory_alias_enforce_both_events on Windows and Linux |
| V3-01 | Terminal validation errors and per-file parse findings | StopGate.test_deep_json_and_unexpected_validator_failure_are_terminal and test_deep_comments_parse_error_is_a_finding |
| V3-02 | Verify every target before completing a journal. Leave interrupted restore prepared | Updates.test_occupied_file_recovery_and_interrupted_restore and test_lock_visibility_and_last_write_verification |
| V3-04 / V3-07 | Rebuild the expected commands, check Python, both events, groups and disabled settings | Updates.test_interpreter_drift_disabled_and_forged_pin_never_intact |
| V3-05 | Flag a recognizable unowned legacy hook and refuse competing installation | Updates.test_legacy_coexistence_requires_owner_review. Owner migration remains open |
| V3-06 | Never grant acceptance from an empty response or host completion | Native evidence gate below remains open |
| H01-05 | Return independent CLI evidence and failure status on damaged shared JSON in `diagnose --all` | Updates.test_shared_json_failure_keeps_cli_evidence_without_certifying_installations. Other commands may still reject invalid shared inputs |
| DH-04 | Remaining output, link, backup, traversal, relative and type cases plus old Git selection | InventoryWindowTests, RehearsalTests.test_historical_import_binds_git_calls_to_the_selected_executable and the historical rollback rehearsal |
| V3-08 | Use recursion fixtures that exercise both Windows and Ubuntu | Both deep StopGate tests on both platforms |
| V3-09 | Compare native home identity while retaining registered command spelling | Updates.test_home_identity_preserves_case_and_refuses_a_copied_home |
| V3-10 / V3-11 | Check legacy definitions in both overviews and identify a damaged settings file | Updates.test_legacy_coexistence_requires_owner_review and partial preview test |
| V3-12 | Owner recovery for a lost registered Core | See recovery notes below |
| V3-13 | Resume prepared transactions across equivalent home and backup spellings | Updates.test_occupied_file_recovery_and_interrupted_restore |
| V3-14 | Require the recorded long Windows path. Short 8.3 aliases remain unsupported | Use the original absolute long paths for home, scopes and backup |
| Package parity | Keep the installed definition view identical across launchers and report interpreter comparison separately | npm lifecycle checks mixed package refusal, matched upgrade and pip coexistence |
| Version drift | Refuse known downgrades, unverifiable replacements, package disagreement and older new scopes | CoreOrder, Installations and test_hardening_v3.Updates |

## Installation window for the owner

1. Close writers and agent sessions for the target. Verify lease, project roots and deployment
   authority. Record OS, Python, Git, Node, shell lookup, absolute launcher, CLI and Core hashes,
   source commit/tree and independently verified package digests. Check the npm bundle manifest
   and pip metadata. A PATH hint is static evidence only. A Windows pin cannot certify WSL.
2. Use the absolute approved launcher. Record `diagnose --all`, `diagnose --project ROOT` and
   `update --check --all` with the intended `--home`. Check configured agent homes separately.
   Compare both event definitions, interpreter, registered release path, `coreStatus`, policy
   proof, adapter, checker, rules, guidance and trust to the reviewed inventory. The installer
   does not migrate adapters. Preserve project-owned code and all approval and policy data.
3. Reject an unresolved CLI, duplicate/disabled hook, missing interpreter, unverifiable Core,
   unexpected definition, unresolved ordering, lock or pending recovery. Old CLIs retain their
   previous behavior. Have the owner separately retire stale launchers and competing legacy
   definitions after backup and review. Never invoke an older updater to perform a rollback.
4. `previewComplete` describes inspection coverage. Exit zero can include project issues.
   Check `issues`, `cliWarnings`, `installationIssues`, per-scope actions and stale approvals.
   A complete preview alone grants no permission. A batch plans one transaction. A bad scope
   must never be silently skipped. To isolate a healthy target, review the explicit
   `--agent AGENT --global --agent-home DIR` or `--agent AGENT --project ROOT` scope first.
5. Take an external protected inventory and byte backups per the [deployment checklist](../CROSS-MACHINE-WEEKLY-CHECKLIST.md).
   Start with one approved target. Use `install` for first registration and `update` for the
   selected scope. Retain the returned backup and exact scope. Check the after-inventory,
   repeat diagnostics and confirm a second identical update has `changed=false`. A Python
   change alone may rewrite handlers and requires fresh native review. Preserve independent
   decisions and stop if a checker, pin, rule contract or trust record changed unexpectedly.
6. On failure preserve logs, lock and backup. Confirm writer shutdown with the owner before
   resolving a stale lock. Read `restore.json` and verify backup hashes and scope. Use the same
   reviewed launcher and `restore --home HOME --backup BACKUP` with original explicit targets.
   Use `--all` only if the current manifest still enumerates exactly the original batch.
   If it no longer does, reconstruct explicit scope arguments from owner records for the
   portable Core restore, never infer permission from the journal. Preserve independent edits
   and stop on mismatch. Repeat inventory, pin, trust, native and behavior checks after restore.

### Lost release recovery

When an exact missing-copy repair and a verified rollback are both unavailable, the owner
may separately authorize removal of the affected registration followed by a fresh install
during an offline maintenance window. First preserve settings, approvals, project documents,
manifest, release inventory and backups. Verify ownership of both native commands and every
scope sharing the missing bytes. Preserve the removal backup and the new installation backup.
Stop if any file has changed independently. Do not run governed sessions between those steps.
Recheck approval proofs, native trust and both events before reopening. No automatic recovery
or bulk removal is authorized.

## Native evidence for T3-EVAL-03-R1

Use [the isolated lab](usage.md#prepare-a-development-only-native-acceptance-lab) in separate
fresh directories on each machine. Freeze one SHA, tree, Core byte hash and adapter/checker/
guidance proof across hosts. Require owner-reviewed runtime launch, native project trust and
Dune approval for that exact root and agent. Preserve original native traces privately.
Do not change a real project, share a trusted profile, infer a vendor event from CLI output,
or ask an agent to bypass a blocked check.

| Case per agent and event | Input | Required Dune outcome |
|---|---|---|
| Authorized clean | allow, first event | PASS only with governed execution evidence |
| Violation | block, first event | REMEDIATE with reason |
| Continued violation | block, active continuation | STOP with terminal reason |
| Repaired | allow, fresh event after correction | PASS only with fresh governed execution evidence |
| Missing approval, broken metadata, checker error | independent negative fixtures | INCOMPLETE |
| Missing, duplicated, ambiguous, stale or wrong-scope receipt | any host status | INCOMPLETE |

For each case record the machine and runtime build, exact event (Stop or SubagentStop),
session, turn, unique invocation, root, source and settings digests, before/after fixture
inputs, trust observation, event active flag, start/end, exit, native hook trace, checker
execution and correlated Core response. Record host completion and Dune decision separately.
A zero exit, empty JSON, synthetic event, checker-only output, config file, approval or green
CI cannot establish a governed PASS. A host that does not expose a required event or trace
remains unverified. Require independent inspection of the raw evidence and matching pins
before using any row for T3. No absolute machine paths or private traces belong in a PR.
