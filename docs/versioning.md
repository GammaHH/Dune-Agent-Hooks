# Versions, Core order and duplicate installations

Four identities describe a Dune installation. `dune diagnose` reports all of them.

| Identity | Where | Answers |
|---|---|---|
| CLI version and Core SHA-256 | `versions`, `cli.running` | Which code is running, from which absolute path |
| Installed release | `agents`, `claudeProjects`, `update --check` scopes | Which pinned Core each hook runs |
| Published distribution | `cli.running.distribution` | Which npm or pip package owns the running files, or `source` |
| Commands on PATH | `cli.installations`, `cli.duplicates`, `cli.warnings` | What a shell starts when you type `dune` |

`cli.installations` lists every `dune` in PATH order. Dune reads the npm and pip folder layouts and the interpreter line
of each launcher. It starts none of them. A launcher it cannot trace to one Core is `unresolved` or `ambiguous`, for
example an editable install.

## Which Core is newer

A different SHA-256 says only that two Cores differ. Dune compares the version and the contracts (adapter schema, rules,
analyzers) that each Core declares in its source text, without importing it.

| Relation | Meaning | `updateAvailable` | `dune update`, `dune install` |
|---|---|---|---|
| `current` | Same Core bytes | false | Interpreter or definition changes still require native review |
| `upgrade` | Higher version, or same version with added contracts, and no contract lost | true for intact target | Check all prerequisites |
| `downgrade` | Lower version, or same version with only fewer or older contracts | false | Refused, with no override |
| `divergent` | Version is not lower, but a contract the installed Core has is missing | false | Refused unless named |
| `unordered` | Nothing declared separates the two, or one cannot be read | false | Consent applies only to verified bytes |

To accept a divergent or unordered Core after reviewing it, name its exact bytes: `--accept-core <sha256>`. To go back to
an earlier Core, use `dune restore` with a recorded backup.

## What this cannot fix

An older `dune` that is already installed keeps its own code. The 0.1.0 CLIs compare hashes only, so they can still
offer, and perform, a downgrade of a newer Core. This version detects such a command on PATH and warns about it. It does
not remove it, block it or change PATH. Until the old command is removed by hand, call the intended one by its full path.

A missing Core is reported as unordered. An authorized install or update can restore the exact
missing target registered for that scope from the same CLI bytes. A modified immutable target
remains an error. A new scope has no previous Core to compare, so an older CLI can create a mixed
installation. Check the running CLI and each scope before adding one.

## Reading a recovery refusal

Use `diagnose` and `update --check` with explicit scopes. Preserve installation.json, the
registered files and the last known-good backup before investigating. The new `coreStatus`
field separates integrity from the version comparison.

| Status | Interpretation and limit |
|---|---|
| verified | The bytes match the release directory. Versions and contracts still determine order. |
| missing | Only the exact registered missing target can be copied back by an authorized same-byte install or update. |
| modified | Preserve both copies. An immutable destination with changed bytes cannot be overwritten. |
| unavailable | A read failed. Resolve access and repeat the read-only checks. |
| invalid-registration | Inspect the manifest against a verified backup with the owner. Invalid entries block batch writes and removal. Read-only overviews name each invalid scope and retain healthy entries. Automatic recovery is unsupported. |
| null | No registered Core for this scope. |

Missing, unreadable or altered bytes cannot prove order. Known downgrades remain blocked.
From 0.3.0-rc.3 even the exact candidate digest cannot authorize replacing an unverified target.
Only the same-byte missing-copy repair remains available. New registrations must also respect
the order of the Cores in existing scopes. Resolve unknown order with the owner.
Use a reviewed backup and the original scope for a separately authorized restore. Verify the
manifest, hashes and native trust again. Never rewrite approvals to clear a warning.

## Version and release policy

Several different Cores were all called 0.1.0, which is why their order could not be told. From 0.2.0:

1. Any change to the bytes of `core.py` that reaches `main` needs a version that no earlier `main` revision used.
2. Patch: no contract changes. Minor: a contract is added or raised, or a report field changes meaning. Major: a contract
   or adapter schema is removed.
3. Unreleased builds use a pre-release such as `0.3.0-rc.1`. It sorts before `0.3.0`.
4. `pyproject.toml`, `dune_hooks.__version__`, `core.VERSION` and `npm/package.json` carry the same version. A permanent
   test checks this.
5. pip and npm packages of one version are built from one commit. A published version is never rebuilt from other bytes.
6. Release order: merge, tag the merge commit, build both packages from the tag, verify them, publish, then update each
   deployment explicitly. Publishing never updates a deployed hook.

The unreleased 0.2.0 and 0.2.1 sources used final-looking numbers. Those historical
identities are reserved. HARDENING-02 uses 0.2.2-rc.1 for a behavior correction within
the existing incomplete response and diagnostic contracts. Adapter, rule and analyzer
versions and proof inputs stay unchanged. A valid approval still requires the same
canonical worktree, agent and approved inputs. Native definition review remains separate.
The four source strings match. Python distribution tools normalize the prerelease to
0.2.2rc1 while npm retains the SemVer spelling. Never promote a test tarball to a release.

STOP-GATE-01 uses 0.3.0-rc.2 (Python distribution spelling 0.3.0rc2).
The first candidate 0.3.0-rc.1 remains reserved for its original bytes.
The new decision contract changes when a previously empty Stop response reports
incomplete identity. It preserves existing host fields and policy proof inputs.
This minor prerelease orders above the H02 patch and below 0.3.0. No version is
reused from main. A final release needs its own reviewed source and artifact hashes.

Rule 1 is a review rule. No automated check compares a pull request with the versions already on `main`.

The [decision evidence candidate](rc4.md) uses 0.3.0-rc.4 (pip 0.3.0rc4).
Installation schema 2 is separate from adapter schema 1 and recovery journal schema 1.

HARDENING-V3 uses 0.3.0-rc.3 (pip 0.3.0rc3). See [installation and validation](hardening-v3.md).
PATH resolution here means the executable search of this process. Shell aliases, functions and
native host environments require separate observation. A package version match alone cannot
certify unmodified files.
