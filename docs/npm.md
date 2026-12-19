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

## Integration acceptance

Use a clean checkout with full history. The CI target is Node 24.19.0 with its bundled npm,
Python 3.11 or 3.12 and Git on Windows, Ubuntu and macOS. The package limits Node to 24.x.
These are test targets. Treat each OS as pending until the corresponding exact-head job passes.
Windows interactive approval also needs the [owner checklist](../npm/acceptance/manual-windows.md).
Only run lifecycle fixtures with synthetic homes and disposable prefixes.

From the repository root, supply a new output path for each invocation:

```powershell
python -X utf8 npm/scripts/accept.py .local/npm-current
python -X utf8 npm/scripts/accept.py .local/npm-main --accepted
```

The first command builds the current commit in two separate clean clones and runs the suites.
The second packages accepted Stage 5 commit 1533db21281fa97ee6bdf9cf4f64d515dfad7d55
with the current templates and runs the installed candidate policy checks. Historical Stage 2A
and Stage 3 builds have their own regression tests. Allow network access for pip build requirements.
The output identity.json binds Git revisions, tarball SHA-256 and all file hashes. Compare it
against trusted CI output before manual acceptance. Local manifests do not establish publisher identity.

The mutation runner first checks each selected contract without changes. Only a test-code assertion
in that specific regression counts as detection. Missing tests, malformed reports, setup errors,
unrelated failures and abnormal exits block acceptance. The UTF-8 control checks the explicit interpreter option on all platforms.
POSIX terminal checks and Windows shim checks run on their respective operating systems. Python 3.11
launcher checks require the corresponding Windows interpreter. Windows PowerShell users should select
the .ps1 shim explicitly when shell resolution is ambiguous. Never pass arbitrary text via .cmd.
