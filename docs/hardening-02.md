# HARDENING-02 release conditions

This delta follows the reviewed H01 source e5d836b. No native host installation,
production change, release, rollback of user data or renewed trust is implied.

| Finding | Change | Regression target |
|---|---|---|
| DH-01 | Resolve the executable once. Supply the fixed dispatch name git to that image. Preserve PATH and both project boundary checks. | Diagnostics dispatch name, real POSIX alias, denied selection and failed launch |
| DH-02 | Keep object access local. Report the failed object read and manual recovery. Report configuration as a hint. | Diagnostics partial clone with and without required blob, missing tree, failed classification |
| DH-03 | Independent STOP-GATE-01 requirement | Separate host decision matrix |
| DH-04 | Add coverage to the directly affected Git and diagnostic paths | Eight rows below, W1 counted once |
| DH-05 | Validate the exact unmodified test in the same isolated copy before each distinct target | Integrity baseline, dependency, timeout, wrong target, setup, mixed outcomes |
| W1 | Preserve the checkout on the written side of an outward directory link | W1 alongside the inward directory control |

## Interpreting negative controls

Use the locked test parser and run the permanent suite before tests/negative_controls.py.
Pass --evidence with a fresh private directory to retain the baseline and mutant logs.
Each row references the full target name, baseline log and source digest. Baselines
are reused only within one invocation after byte restoration, with the same copied
inputs, interpreter and environment. Each trial starts a fresh process.
A kill requires a successful baseline, one named target, exit 1 and a recorded
AssertionError from execution of its test method. Inspect the frame, case and detail
to confirm the intended contract. Subtest errors are separate events. Missing modules,
syntax errors, skips, errors alone and text that only resembles a failure never qualify.
SURVIVED means a clean mutant pass. INVALID_BASELINE and ENVIRONMENT_MISSING prevent
mutation. ERROR, TIMEOUT and NOT_RUN do not count as kills. A missing mutation anchor
is NOT_RUN. Every non-kill fails the run.

Historical N11 through N24 remain a separate fourteen-control set. N23 is observable
when a backup directory changes between overlapping visits. H01's 498 detections
include nine mixed results with actual assertion failures. W1 survived that suite.
Keep its subsequent detection separate from both historical totals.

## DH-04 coverage backlog

All sixteen items are testing gaps. The original audit observed correct behavior
for fifteen. The historical binding case was inferred for Windows.

| Priority | Original IDs | Disposition |
|---|---|---|
| P0 | W1, D-cwd-written-only, D-explicit-git-unchecked | Permanent lookup regressions |
| P1 | D-malformed-ignore, D-track-except-narrow, D-shallow-except | Permanent diagnostics regressions |
| P1 | D-reg-no-path-core, D-unavailable-as-missing | Permanent registration and recovery regressions |
| P1 | I-output-is-protected-file, I-protected-link, I-backup-outside-tree | Next inventory change. Exercise output protection, link and ownership boundaries |
| P1 | R-old-core-git | Next rehearsal change. Verify historical binding directly on Windows |
| P2 | I-backup-name, I-dotdot, I-relative, I-odd-type | Inventory path and file-type fixtures before deployment tooling release |

H01-05 remains a known invalid-JSON limitation. Migration of old CLIs and adapters,
interactive approval, native host UAT, real machine deployment and release remain separate.
