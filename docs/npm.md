# npm distribution (packaging layer)

This is a candidate document for `docs/npm.md`. The npm package only distributes the existing Python `dune`
CLI. It never installs hooks, writes agent settings, deploys a Core or approves a project: those remain the
explicit `dune install`, `dune update` and `dune approve` steps.

## Build a package from a revision

```powershell
node npm/scripts/bundle.js --source . --rev <40-hex commit> --out build/dune-npm
node npm/scripts/verify-bundle.js build/dune-npm-tarball/gammahh-dune-<version>.tgz --source . --rev <40-hex commit>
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

## Verification contracts

Use a trusted checkout and verifier. Obtain the exact commit independently of the package.
Run the verifier before installing. Both source options are mandatory for SOURCE_VERIFIED.
For historical payload tests only, specify a second trusted commit with --template-rev
when the packaging templates come from a different commit. Otherwise both identities are --rev.

- Core identity of a candidate (`npm/scripts/accept.py`, `check_core`): the Core inside the package must equal, byte for
  byte, the Core of the exact candidate revision (a full lowercase commit id, never a ref or an abbreviation). A candidate
  may change Core (Stage 6 and later); it is never compared with a fixed older Core. The historical Stage 5 baseline stays
  verified: a payload that is that baseline must still carry the Stage 5 Core, pinned by its SHA-256 and its Git blob.
  Provenance, manifest, tree, per-file blob and launcher-template checks apply to every candidate unchanged.
- SOURCE_VERIFIED compares all members, Git blobs, generated metadata, bin mappings, manifests,
  launcher templates and entry point. Any missing input, unsupported option or incomplete comparison fails.
- LOCAL_INTEGRITY checks the local inventory and recorded hashes. The installed dune-npm verify
  command checks its own local manifest only. Anyone modifying the package could regenerate these records.
- Neither result verifies publisher identity. Retain a trusted SHA-256 for the compressed archive.
  Check the exact digest separately before installation.

The archive reader inspects gzip and a restricted npm USTAR profile in memory without extraction.
Limits are 2 MiB compressed, 8 MiB inflated, 1 MiB per member and 64 members. Only unique
case-insensitive ASCII names under package/ and regular 0644 files are accepted. Malformed
checksums, incomplete blocks, nonzero padding, aliases, links, extension headers, unexpected
members or unsupported sizes reject the package. Directory mode assumes a stable local directory.

## Interpreter and cancellation

Use a trusted Node executable, npm shim directory, environment, PATH directories, Git configuration
and Python installation. Discovery executes candidate code before it can check the version. A
version string proves neither authenticity nor isolation. Never run this as an OS sandbox.
An explicit DUNE_PYTHON must be an absolute executable file (a drive-qualified .exe on Windows).
An empty value fails. Automatic lookup ignores relative or empty PATH components and files under the
current Git or Dune project, or under the current directory if no such project is found. Use an
explicit path for a trusted project venv. Other absolute PATH entries and their contents are trusted.
Direct commands reuse the selected absolute path, including venv symlinks. For Windows py selectors
the launcher uses the absolute interpreter reported by the selector. Keep these paths stable.
No protection against concurrent replacement or a compromised interpreter is implied.

Normal direct-child exits propagate. On POSIX the launcher forwards SIGTERM, SIGINT and SIGHUP
to the Python child and waits for close. A signal exit or forwarded cancellation yields 128 plus
the signal number. An uncooperative child can delay cancellation. A terminal can signal both
processes independently. On Windows use Ctrl+C in the shared console. The launcher waits for
the child, but a shell interrupt can also stop the calling shell. Windows single-PID termination,
forced kills, other signals and descendant cleanup have no guarantee. This is direct-child handling only.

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

The mutation runner first checks each selected contract without changes. Only the selected assertion ID in that regression with matching baseline and failure receipts counts as detection. Missing tests, malformed reports, setup errors,
unrelated failures and abnormal exits block acceptance. The UTF-8 control checks the explicit interpreter option on all platforms.
POSIX terminal checks and Windows shim checks run on their respective operating systems. Python 3.11
launcher checks require the corresponding Windows interpreter. Windows PowerShell users should select
the .ps1 shim explicitly when shell resolution is ambiguous. Never pass arbitrary text via .cmd.

The distribution control runner compares the bytes of the default Claude settings and Codex hooks
files and the immediate entry names in the default Dune home before and after its run. Missing or
unreadable paths share an absent marker. It cannot prove continuous or recursive immutability.
The lifecycle guard separately hashes the default settings, Codex config and Dune tree recursively.
All fixture operations target temporary homes. These guards do not establish native trust or live deployment.
