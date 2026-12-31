# Dune engineering roadmap

After #32, prepare RC4 UAT-00 on LAB-4050. Confirm independent review and owner acceptance of the [capture and human evidence rules](docs/rc4-evidence.md)
before starting [dual-machine Windows UAT](docs/rc4-windows-uat.md).
Track 56 Stop and eight SubagentStop cases separately. Keep old
checker provenance separate from local installation scope. Track file coverage
metadata, malformed input handling, deep parser diagnostics and generic checker
wording for a separately authorized runtime cycle. Never infer a governed PASS
from host completion or a receipt match.

1. [HARDENING-02](docs/hardening-02.md) addresses Git dispatch, local object availability,
   W1, diagnostic coverage and negative control integrity.
2. [STOP-GATE-01](docs/stop-gate-01.md) owns root identity, bounded recovery and the host response matrix.
3. Obtain independent review for each delta. Rebuild any release only from the approved tag.
4. Before deployment, validate Windows interactive approval, native trust, Stop and
   SubagentStop on both agents, interruption, continuation, recovery and each target machine.
5. Legacy CLI Migration owns the fourteen historical 0.1.0 downgrade risks. Inventory PATH
   and adapter ownership, preview and preserve custom rules, verify backups, require owner
   authorization and validate rollback without automatic approval.

6. [HARDENING-V3](docs/hardening-v3.md) covers scope isolation, version drift, recovery and
   the remaining inventory and historical Git coverage. Require exact candidate evidence for
   both native hosts and the independent decision before promotion. Keep performance work separate.


## Current priority — updates through the dune CLI

- RC4 UAT-00 is preparation only. Inventory the CLI on PATH, registered and unregistered
  hooks, pinned Core versions and rollback dependencies. Record unknown ownership as a
  blocker for changes. Prepare an isolated Windows Stop plan without changing live settings.
- Today the CLI is upgraded separately. `dune update --check --all` previews registered
  scopes and `dune update --all` applies the locally installed Core. Neither is a CLI
  self-upgrade. Preserve these commands and their existing scope semantics.
- Plan an explicit, user-invoked `dune` workflow to select and verify an approved release,
  upgrade the CLI and preview affected hooks before separately confirmed activation.
  Show current and target versions, scope, trust changes and recovery steps. No background
  updates, implicit legacy adoption or automatic trust or approval.
- Before rollout, demonstrate a no-write preview, rejection of unverified artifacts and
  ownership conflicts, interrupted-update recovery, idempotent retry and verified rollback
  of CLI and hook state in isolation. Preserve custom rules and report partial failures.

## Later — Marketplace Plugin (P-1)

Explore distribution for Claude Code and Codex after the CLI update path is validated.
Keep one Core and reuse the CLI for lifecycle management. Evaluate marketplace eligibility
per host, including manual distribution where bundled hooks are restricted. Prototype
detection of existing installations and duplicate hooks, native trust review and clean
uninstall without removing shared resources. Require owner approval before implementation
or publication. This track does not gate RC4 UAT.
