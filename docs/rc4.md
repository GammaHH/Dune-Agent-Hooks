# 0.3.0-rc.4 candidate review

No release or production use is authorized. The owner controls upgrades, rollback,
native trust and per-agent adapter approval. The [native gates](hardening-v3.md)
still require independent host observations. Stage 9 remains frozen.

## V3-06 decision evidence

The independent prototype identified the right correlation problem. A governed
pass and an ungoverned skip both return `{}`. Its reserialization could disagree
with the actual redirected bytes on Windows or with non-ASCII reasons. A
time-and-PID file name also cannot identify a unique invocation reliably.

The installed Core now writes a private JSON file with a random 128-bit name
beside the state directory, in `<home>-receipts`. This keeps evidence outside
the home measured by the weekly check. For example a state directory named
`.dune-hooks` has a sibling named `.dune-hooks-receipts`. The location follows
the reviewed home, never a project-supplied output path. The directory and
its ancestors must be private to the operator and free of links and junctions.
Use a private user directory with restricted inherited ACLs on Windows.

Each invocation reaching the Core records timing, event identifiers supplied by
the host, agent, project root when resolved, SHA-256 of Core bytes, input text
after Python universal newline conversion, and the exact ASCII JSON output
including LF. Governed decisions include a digest of the approved proof encoded
by the pinned Core. Receipts omit transcripts, prompts, reasons and source files.
Paths, host identifiers and hashes are sensitive. Collect only for the review,
archive required evidence privately, then remove obsolete receipts during an
owner-approved maintenance window. No automatic deletion occurs.

| Recorded value | Meaning |
|---|---|
| PASS | Approved checks finished without a blocking or terminal response |
| SKIP_NOT_APPLICABLE | No governed work, or an ignored interrupt |
| REMEDIATE | First violation with a reason |
| STOP | Repeated violation during an active continuation |
| INCOMPLETE | Approval, identity, execution or other terminal failure |

If the receipt cannot be persisted, the Core reports that on stderr and
preserves the host response. Missing evidence cannot certify a PASS.
A missing interpreter or a guard failure before Core entry cannot produce a
Core receipt. Treat either as incomplete.

### Offline inspection

Independently capture one host invocation. Collect the raw request JSON in
UTF-8, exact response bytes, and an isolated directory containing **all**
new receipt files between snapshots. Exclude concurrent sessions before
capture. Never select a favorable receipt from a batch or reuse an old delta.

Prepare a private observer JSON with `agent`, absolute `root`, integer `exit`,
offset-aware ISO 8601 `start` and `end` times spanning that process, approved
`coreSha256` and `proofSha256`. Obtain the latter from the reviewed policy and
pinned Core's `digest(encode(proof))` independently. Use null for an ungoverned
skip. Do not take expected values from the receipt.

```text
python tools/verify_decision.py observer.json request.json response.bin delta
```

Require one matching session and turn, prompt or subagent identifier. A missing
identifier, ambiguous or absent receipt, wrong hash, wrong scope or time outside
the invocation returns INCOMPLETE. Exit zero means correlation succeeded, even
for a block or skip. Read the decision. The tool always reports native acceptance
as unverified. A writer under the same account could fabricate local evidence.
Require the original trusted host trace, unique invocation, immutable review
pins and an independent review of the result. A synthetic event cannot close T3.

## Maintenance window

1. Close **all** Codex and Claude sessions before installation, upgrade or
   restore. Record registered scopes, the approved Core digest, interpreter,
   launchers and settings. Back up and verify the state and registered files.
2. Check every CLI on the actual process PATH and the next login PATH. Invoke
   the verified CLI by absolute path. Never run an old update command, even
   for a new project. A historical CLI can label a downgrade as an update.
3. The current writer accepts integer schema 1 and 2. An install or update with
   registered scopes promotes the manifest to 2 within the same transaction.
   Historical schema-1-only installers then refuse the manifest. This barrier
   does not cover an empty home, another home, a restored v1 backup, previous
   offline copies or all other kinds of historical writers. Retire old launchers
   separately. Do not edit the manifest by hand. Check all scopes with the
   current CLI and compare each hash to the owner-approved inventory. An older
   version is a warning, not proof of an unauthorized downgrade.
4. Before rollback, confirm again that all sessions are closed. Retain a private
   verified copy of the outgoing release and its evidence. Match the journal and
   targets to this operation. Stop on independent edits or competing transactions.
   Restore preserves exact prior state, so a newly added release may disappear.
   Cached rc.4 commands terminate with `continue:false` if the Core is missing
   or the bytes differ. Earlier commands may continue repeatedly in Codex or
   finish silently in Claude. A guard cannot fix a missing interpreter.
5. Recheck the manifest, interpreter, hashes and native definitions. Reopen a
   clean session for owner review. A changed command needs fresh native review.
   Inspect Codex Stop and SubagentStop separately. Do not infer execution from
   registration. Review any stale project approval separately, including PUB-tool.
   Keep deployment and T3 PASS gated until both hosts on the intended machines
   have independent native evidence.

## Regression scope

H02-N01 exercises both a failed Git batch and a missing individual policy blob.
V3-15 covers recovery exclusion across journals and interpreter drift per scope.
The fixture suite also exercises pending writers, restore reuse, last-write
verification, competing homes, lock visibility, package identity and unknown
approval keys. Run permanent discovery and the isolated mutation runner on
Windows and Linux. No test modifies a real profile.
