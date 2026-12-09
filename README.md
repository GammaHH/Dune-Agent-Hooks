# Dune Agent Hooks

Private Python 3.11+ package for shared user-level Codex and Claude Code lifecycle
hooks. Version **0.1.0**. Migrated from the hash-verified Dune seed; project
checkers stay in their own repositories. This candidate requires native lifecycle
validation before deployment. See [development status](DEVELOPMENT_CHECKPOINT.md).

Stop/SubagentStop dispatch from the current Git or worktree root to
`.dune-hook.json`. Unconfigured repositories pass. Configured projects require
explicit, agent-specific Dune approval; Codex additionally requires native project
trust. A checker runs as `python checker.py --agent codex|claude` and writes one
JSON object. A blocking result gets one continuation; a repeated block stops the
loop and retains an incomplete-acceptance diagnostic. Interrupt remains manual.

Both agents refer to one immutable core under `<dune-home>/releases/<full-sha>/`.
Changing core bytes invalidates the pinned full hash. Update changes the hook
definition, requiring normal native review. Dune never creates native trust
records. Legacy declarations cannot suppress the global checker.

From this checkout, use `python -X utf8 src/dune_hooks/core.py --version`, or
install the package with `python -m pip install .` and use `dune-hooks`.
The shorter `dune` command wraps the same Core with defaults (`~/.dune-hooks`, the current
Git/worktree root): `dune init` drafts a project adapter, `dune approve` shows and confirms
what is approved, and `dune install|update|remove|record|diagnose|release|restore` cover
daily use and new-machine deployment; `dune rules` and `dune update --check` show rule
contracts and a read-only update preview. Windows: `& '.\tools\Install-Dune.ps1'`. See
[the `dune` command](docs/cli.md).
Runtime dependencies are Python's standard library and Git; shell-contract tests
also require `pwsh`. No model runtime is used by tests.

- [`dune` command: init, approval UX, new-machine deployment](docs/cli.md)
- [Isolated installation, approval, update, diagnose, uninstall and rollback](docs/usage.md)
- [Adapter and JSON contract; native lifecycle limitations](docs/contracts.md)
- [Source provenance and migration policy](docs/migration.md)
- [Changelog](CHANGELOG.md)

Run permanent tests explicitly with
`python -X utf8 -m unittest discover -s tests -p "test_*.py" -v`, then
`python -X utf8 tests/negative_controls.py --evidence .local/negative-controls`.
Windows users can run `& '.\tools\Invoke-Regression.ps1'` in PowerShell 7 for
foreground execution and fresh stdout/stderr/completion/exit-code records.
The PR workflow runs the same suite on Windows/Linux, Python 3.11/3.12.
