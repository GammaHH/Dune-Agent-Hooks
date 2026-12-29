# Dune engineering roadmap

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
