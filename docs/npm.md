# npm distribution (packaging layer)

This is a candidate document for `docs/npm.md`. The npm package only distributes the existing Python `dune`
CLI. It never installs hooks, writes agent settings, deploys a Core or approves a project: those remain the
explicit `dune install`, `dune update` and `dune approve` steps.

## Build a package from a revision

```powershell
node npm/scripts/bundle.js --source . --rev <40-hex commit> --out build/dune-npm
node npm/scripts/verify-bundle.js build/dune-npm-tarball/gammahh-dune-<version>.tgz --source .
```

`bundle.js` reads the official repository through git plumbing only. It accepts a full commit id, copies every
`src/dune_hooks/*.py` blob of that commit (and stops on any other file type, nested path or private-looking name),
checks each copy against its git blob id, requires `core.VERSION` to equal the `pyproject.toml` version, writes
`BUNDLE.json` (revision, tree, SHA-256 and blob id per file) and `MANIFEST.json`, then runs `npm pack`.

## Install and use

```powershell
npm install -g .\build\dune-npm-tarball\gammahh-dune-<version>.tgz
dune --version; dune rules; dune diagnose
dune-npm info; dune-npm verify
```

`DUNE_PYTHON=<full path to python>` selects the interpreter exactly (no fallback). Otherwise Python 3.11+ is
discovered (`py -3.x`, `python`, `python3` on Windows; `python3`, `python` elsewhere); failure exits 127.

## Supported invocation on Windows

The launcher preserves every argument literally. The layers around it do not:

| Method | Status |
| --- | --- |
| `dune` / `dune.ps1` from PowerShell 7, one argument per word | supported (note: PowerShell itself expands a bare `~`) |
| `node <prefix>\node_modules\@gammahh\dune\bin\dune.js ...` | supported, fully literal |
| `dune.cmd` from `cmd.exe` with each argument in double quotes | supported for ordinary arguments; `%NAME%` is expanded by cmd.exe and cannot be escaped |
| `dune.cmd` called from PowerShell, or with unquoted arguments | not supported: `^ & \| < >`, quotes and spaces are re-parsed by cmd.exe |

No workaround re-interprets arguments in a shell. For arbitrary text use `--project`/`--home` paths from a
PowerShell variable or the `node ... dune.js` form.

## Integrity is not authenticity

`MANIFEST.json` and `BUNDLE.json` travel inside the package. They detect accidental damage, partial edits and
extra files (`dune-npm verify`, `verify-bundle.js`), but whoever can change a file can also regenerate them.
Authenticity needs something outside the package: `verify-bundle.js --source <checkout>` re-reads the recorded
revision's git blobs, and a future signed release (npm provenance or a detached signature) would bind the tarball
to a publisher. Neither is claimed by the manifest alone.
