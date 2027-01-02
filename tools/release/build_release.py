"""Build a release folder from one exact commit. It never signs, tags, uploads or publishes.

python tools/release/build_release.py --commit HEAD --out DIR [--cache DIR] [--purpose candidate]
                                      [--runtime FILE.nupkg --innosetup FILE.nupkg]

--test-version and --test-trust build disposable UAT packages from a modified copy of the source.
They carry the purpose "test", which a normal build refuses to install.

The installer step needs Windows. Without --innosetup only the wheel and its envelope are built.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[2]
ENVELOPE = 'dune-release.json'
SIGNATURE = ENVELOPE + '.sig'
# Every platform and Python version here is exercised by CI.
PLATFORMS = (('win32', 'AMD64'), ('linux', 'x86_64'), ('darwin', 'arm64'))
PYTHONS = ((3, 11), (3, 12), (3, 13), (3, 14))
SETUPTOOLS = '84.0.0'
# Development files of the Python package that the CLI never loads.
OMIT = ('include/', 'libs/')
PRIVATE = re.compile(rb'PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30}|github_pat_[A-Za-z0-9_]{30}')


def require(ok, reason):
    if not ok:
        raise SystemExit('build_release: ' + reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    """Must equal dune_hooks.core.encode: the client compares canonical bytes."""
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')


def git(*args):
    return subprocess.run(['git', '-C', str(ROOT), '-c', 'core.autocrlf=false', '-c', 'core.eol=lf', *args],
                          check=True, capture_output=True).stdout


def constants(source):
    names = {}
    exec(compile(source, 'trust.py', 'exec'), names)
    return names


def identity(tree):
    version = re.search(r'^version = "([^"]+)"', (tree / 'pyproject.toml').read_text(encoding='utf-8'), re.M)[1]
    require(re.fullmatch(r'\d+\.\d+\.\d+(-rc\.\d+)?', version), 'unsupported version ' + version)
    for file, line in (('core.py', f"VERSION = '{version}'"), ('__init__.py', f"__version__ = '{version}'")):
        require(line in (tree / 'src/dune_hooks' / file).read_text(encoding='utf-8').splitlines(),
                f'{file} does not carry version {version}')
    return version


def official(version, trust, tree):
    """Refuse anything that must never carry the official purpose."""
    require(trust['PURPOSE'] == 'official', 'trust.py belongs to a test build')
    require(version not in trust['RESERVED'], f'{version} is reserved: its bytes already exist or it is synthetic')
    require(trust['ROOTS'], 'trust.py has no production trust root. This is an owner decision')
    require(not any('test' in name for name, _ in trust['ROOTS']), 'trust.py contains a test signer')
    require((tree / 'LICENSE').is_file(), 'no LICENSE. The public license is an owner decision')


def synthesize(tree, version, trust_file):
    """Give the exported copy a test identity. The repository itself is never written."""
    current = identity(tree)
    for name in ('pyproject.toml', 'src/dune_hooks/core.py', 'src/dune_hooks/__init__.py'):
        path = tree / name
        path.write_bytes(path.read_bytes().replace(f"'{current}'".encode(), f"'{version}'".encode())
                         .replace(f'version = "{current}"'.encode(), f'version = "{version}"'.encode()))
    shutil.copyfile(trust_file, tree / 'src/dune_hooks/trust.py')


def locked(name, given):
    entry = json.loads((ROOT / 'tools/windows/toolchain.lock.json').read_text(encoding='utf-8'))[name]
    data = Path(given).read_bytes()
    require(digest(data) == entry['sha256'], f'{given} is not the locked {name} {entry["version"]}')
    return entry, zipfile.ZipFile(io.BytesIO(data))


def build_wheel(tree, out, epoch):
    import setuptools
    require(setuptools.__version__ == SETUPTOOLS, f'setuptools {SETUPTOOLS} is required, found {setuptools.__version__}')
    subprocess.run([sys.executable, '-I', '-m', 'pip', '--isolated', '--disable-pip-version-check', 'wheel', '--no-deps',
                    '--no-build-isolation', '--no-index', '--wheel-dir', str(out), str(tree)], check=True,
                   stdout=subprocess.DEVNULL, env={**os.environ, 'SOURCE_DATE_EPOCH': str(epoch)})
    wheel, = out.glob('*.whl')
    return wheel


def build_installer(tree, work, out, wheel, version, epoch, runtime, innosetup):
    entry, python = locked('python', runtime)
    compiler, package = locked('innosetup', innosetup)
    stamp = time.gmtime(epoch)
    identifier = f'{version}-{digest(wheel.read_bytes())[:12]}'
    payload = work / 'payload'
    for item in python.infolist():
        name = item.filename
        if item.is_dir() or not name.startswith('tools/') or name[6:].startswith(OMIT):
            continue
        target = payload / 'runtime' / name[6:]
        require(payload in target.resolve().parents, 'unsafe archive path')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(python.read(item))
    shutil.copyfile(wheel, payload / wheel.name)
    shutil.copyfile(tree / 'tools/windows/setup_dune.py', payload / 'setup_dune.py')
    for file in ('LICENSE', 'THIRD-PARTY.txt'):
        if (out / file).is_file():
            shutil.copyfile(out / file, payload / file)
    package.extractall(work / 'inno')
    iscc, = (work / 'inno').rglob('ISCC.exe')
    base = f'dune-{version}-windows-x64-setup'
    defines = {'Version': version, 'NumericVersion': version.partition('-')[0], 'Id': identifier, 'Payload': payload,
               'Output': out, 'BaseName': base, 'Wheel': wheel.name, 'TouchDate': time.strftime('%Y-%m-%d', stamp),
               'TouchTime': time.strftime('%H:%M:%S', stamp)}
    proc = subprocess.run([str(iscc), '/Qp', *(f'/D{k}={v}' for k, v in defines.items()), str(tree / 'tools/windows/dune.iss')],
                          capture_output=True, text=True)
    require(proc.returncode == 0, 'Inno Setup failed: ' + proc.stdout + proc.stderr)
    return out / (base + '.exe'), {'python': entry, 'innosetup': compiler}


NOTES = """# Dune {version}

{banner}
Source commit: `{commit}`

## Install on Windows x64

Run `dune-{version}-windows-x64-setup.exe`. It installs for the current user without
administrator rights and includes its own Python. Open a new terminal and run `dune --version`.

## Update

`dune upgrade --check` shows the plan. `dune upgrade` asks before switching.
Deployed hooks change only through `dune update`.

## Roll back

`dune upgrade --status` lists the recorded switches. `dune upgrade --rollback ID` reverses one.
Earlier installer versions stay under `%LOCALAPPDATA%\\Programs\\Dune\\versions`.
See docs/distribution.md for the complete procedure.
"""
THIRD = """This package contains or was built with third-party software.

Python {python} (Python Software Foundation License 2.0), unmodified files from the
official NuGet package, without development headers. Its full license is installed as
runtime\\LICENSE.txt. The bundled pip keeps its own license files.
Installer engine: Inno Setup {inno}, Copyright (C) Jordan Russell and Martijn Laan.
"""


def build(args):
    out = args.out.resolve()
    require(not out.exists() or not any(out.iterdir()), '--out must be absent or empty')
    out.mkdir(parents=True, exist_ok=True)
    commit = git('rev-parse', '--verify', args.commit + '^{commit}').decode().strip()
    epoch = int(git('show', '-s', '--format=%ct', commit))
    with tempfile.TemporaryDirectory(prefix='dune-build-') as temporary:
        work = Path(temporary).resolve()
        tree = work / 'source'
        tree.mkdir()
        with tarfile.open(fileobj=io.BytesIO(git('archive', '--format=tar', commit))) as archive:
            archive.extractall(tree, filter='data')
        if args.test_version:
            synthesize(tree, args.test_version, args.test_trust)
        version = identity(tree)
        trust = constants((tree / 'src/dune_hooks/trust.py').read_text(encoding='utf-8'))
        require((trust['PURPOSE'] == 'test') == bool(args.test_version), 'test trust belongs to test versions only')
        if args.purpose == 'official':
            require(args.minimum_bootstrap, 'state --minimum-bootstrap for an official release')
            official(version, trust, tree)
        wheel = build_wheel(tree, out, epoch)
        raw = wheel.read_bytes()
        with zipfile.ZipFile(wheel) as archive:
            core = digest(archive.read('dune_hooks/core.py'))
        lock = json.loads((ROOT / 'tools/windows/toolchain.lock.json').read_text(encoding='utf-8'))
        banner = '' if args.purpose == 'official' else '**Unsigned engineering candidate. Not for distribution.**\n'
        (out / 'RELEASE-NOTES.md').write_text(NOTES.format(version=version, commit=commit, banner=banner), encoding='utf-8', newline='\n')
        (out / 'THIRD-PARTY.txt').write_text(THIRD.format(python=lock['python']['version'], inno=lock['innosetup']['version']),
                                             encoding='utf-8', newline='\n')
        if (tree / 'LICENSE').is_file():
            shutil.copyfile(tree / 'LICENSE', out / 'LICENSE')
        tools = {}
        if args.innosetup:
            _, tools = build_installer(tree, work, out, wheel, version, epoch, args.runtime, args.innosetup)
    issued = args.issued or epoch
    expires = issued + args.days * 86400
    common = {'format': 1, 'version': version, 'expires': expires, 'revoked': False, 'size': len(raw), 'sha256': digest(raw), 'core': core}
    assets = [{'name': p.name, 'size': p.stat().st_size, 'sha256': digest(p.read_bytes())}
              for p in sorted(out.iterdir()) if p != wheel]
    (out / ENVELOPE).write_bytes(encode({
        'format': 1, 'kind': 'dune-release', 'purpose': 'test' if args.test_version else args.purpose, 'repository': trust['REPOSITORY'], 'version': version,
        'tag': 'v' + version, 'channel': 'preview' if '-rc.' in version else 'stable', 'commit': commit,
        'issued': issued, 'expires': expires, 'minimumBootstrap': args.minimum_bootstrap or '0.3.0-rc.4',
        'revoked': sorted(set(args.revoke)), 'wheel': {'name': wheel.name, 'size': len(raw), 'sha256': digest(raw)},
        'assets': assets,
        'packages': [{**common, 'platform': system, 'machine': machine, 'python': list(python)}
                     for system, machine in PLATFORMS for python in PYTHONS]}))
    (out / 'provenance.json').write_bytes(encode({
        'commit': commit, 'tree': git('rev-parse', commit + '^{tree}').decode().strip(), 'sourceDateEpoch': epoch,
        'python': '.'.join(map(str, sys.version_info[:3])), 'setuptools': SETUPTOOLS, 'toolchain': tools}))
    sums = [f'{digest(p.read_bytes())}  {p.name}\n' for p in sorted(out.iterdir())]
    (out / 'SHA256SUMS').write_text(''.join(sums), encoding='ascii', newline='\n')
    check_private(out)
    return out


def check_private(out):
    """Release files must not carry credentials or the builder's home and work paths."""
    needles = {str(Path.home()), str(ROOT), str(out)}
    needles = [n.encode(code) for text in needles for n in (text, text.replace('\\', '/')) for code in ('utf-8', 'utf-16-le')]
    for path in out.iterdir():
        blobs = [path.read_bytes()]
        if path.suffix == '.whl':
            with zipfile.ZipFile(path) as archive:
                blobs += [archive.read(n) for n in archive.namelist()]
        for data in blobs:
            require(not PRIVATE.search(data) and not any(n in data for n in needles), f'private data in {path.name}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--commit', default='HEAD')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--purpose', choices=('candidate', 'official'), default='candidate')
    parser.add_argument('--runtime', type=Path)
    parser.add_argument('--innosetup', type=Path)
    parser.add_argument('--issued', type=int, help='Unix time, default the commit time')
    parser.add_argument('--days', type=int, default=180)
    parser.add_argument('--minimum-bootstrap')
    parser.add_argument('--revoke', action='append', default=[], metavar='VERSION')
    parser.add_argument('--test-version')
    parser.add_argument('--test-trust', type=Path)
    options = parser.parse_args()
    require(bool(options.test_version) == bool(options.test_trust) and not (options.test_version and options.purpose == 'official'),
            'supply --test-version and --test-trust together, for a candidate')
    require(bool(options.runtime) == bool(options.innosetup), 'supply --runtime and --innosetup together')
    folder = build(options)
    print((folder / 'SHA256SUMS').read_text(encoding='ascii'), end='')
