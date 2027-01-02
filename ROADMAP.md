# Dune engineering roadmap

## Product vision

Dune is a standalone, cross-platform CLI for managing quality checks in Codex and
Claude Code. A developer should be able to install Dune once, inspect what each
project runs, preview changes and recover from an interrupted update through the
`dune` command. The CLI must work without a marketplace account or plugin.
Project approvals and native hook trust remain explicit user decisions.

## CLI delivery

- **Merged in [#34](https://github.com/GammaHH/Dune-Agent-Hooks/pull/34).**
  The CLI supports inventory, update planning, scoped legacy migration and recovery.
  `dune upgrade` uses an offline wheel and an independently approved manifest digest.
  It changes the CLI separately from deployed hooks. Preview registered scopes with
  `dune update --check --all` before applying the installed Core with `dune update --all`.
  Neither operation grants trust or approval.
- **Next — isolated Windows validation.** Follow the
  [CLI guide](https://github.com/GammaHH/Dune-Agent-Hooks/blob/79a5c148a4318e9894b0b9cfe58e00099ccc08af/docs/cli-update.md)
  in a disposable account. Check first install, version selection, preview versus
  actual writes, interrupted upgrades and rollback. Verify legacy ownership and
  preserve custom rules before considering a live migration. Keep the CLI and hook
  recovery records separate.
- **Candidate — release delivery.** [Distribution](docs/distribution.md) describes signed
  release discovery, the per-user Windows installer and their reproducible build. The
  production trust root is empty, so online upgrades stay closed. The owner still decides
  the first release version, its one-line Core version change, the public license, the
  signer and every publication. [WinGet](docs/winget.md) reuses the same installer and
  has candidate manifests only. Activation stays separate, with no background updates
  or implicit adoption of existing hooks.

## Native acceptance and rollout

RC4 UAT-00 covered offline preparation only. Confirm independent review and owner
acceptance of the [capture and human evidence rules](docs/rc4-evidence.md)
before starting [dual-machine Windows UAT](docs/rc4-windows-uat.md).
Track 56 Stop and eight SubagentStop cases separately. Keep SubagentStop on hold
pending separate authorization and verified child-event evidence. CLI tests do not
establish native host acceptance. Never infer a governed PASS from host completion
or a receipt match.

## Engineering follow-up

Keep old checker provenance separate from local installation scope. Track file coverage
metadata, malformed input handling, deep parser diagnostics and generic checker
wording for a separately authorized runtime cycle.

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

## Optional Marketplace plugins (P-1)

Explore distribution for Claude Code and Codex after the CLI update path is validated.
Keep one Core and reuse the CLI for lifecycle management. Check each host's listing
rules and consider manual installation where bundled hooks are restricted. Evaluate
duplicate-hook detection, native trust review and uninstall without removing shared
resources. Obtain owner approval before implementation or publication. Marketplace
availability does not gate CLI releases or RC4 UAT.
