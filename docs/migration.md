# Source provenance and migration policy

Verified source: `GammaHH/OB-SF`, commit
`3acc5647bfb8993910ffb4aab498e19e18cad856`. Original relative filenames and
SHA-256 values are in [source-provenance.json](source-provenance.json).
All four local seed artifacts matched those values before migration. The ignored
`.migration/seed` is development evidence, never a CI dependency.

Reused mechanisms: `project_root` Git resolution; `trusted` Codex project trust;
`dispatch` Stop/SubagentStop and checker argv/JSON interface; project-relative
guidance; continuation limit; manual interruption; `remove_handlers` preserving
unrelated group metadata; content pinning; timestamped backup/restore CLI.
The ten seed tests remain permanent in `tests/test_seed.py`.

Strengthened mechanisms: common user state shared by agents, immutable core
releases, full SHA pin, explicit homes, POSIX/PowerShell quoting, Claude exec form,
explicit Dune project-execution approval, stricter input/output schemas,
write-ahead recovery with current/backup hashes, lock and concurrent edit checks,
conservative ownership and explicit selective legacy migration.

Intentional seed changes:

- A legacy declaration no longer takes ownership or skips global validation.
  The baseline test now asserts global blocking. Declaration presence cannot
  prove native trust, enabled status or actual execution.
- Untrusted/unapproved configured projects return incomplete validation rather
  than a pass-shaped informational warning.
- Install CLI requires a common `--home` plus selected `--codex-home` and/or
  `--claude-home`. Approval is a separate, hash-confirmed action.
- Migration is a second explicit operation after native review; unknown handlers
  survive. Automatic fuzzy deletion from the seed is removed.
- Rollback refuses independent edits; uninstall retains shared release bytes.
- The seed usage guidance is adapted in [usage.md](usage.md) with isolated homes,
  both agents, exact rollback scopes and current trust/ownership rules.

Project-specific checker code and installed OB-SF v1 remain outside this repo and
unchanged. No snapshots, third-party JARs, machine settings or credentials are
needed by permanent tests. Fixture programs are tiny source literals in tests.
