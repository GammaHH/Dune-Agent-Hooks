"""Installer logic for the Windows package. The Inno Setup shell only copies files and calls this script.

Layout under the per-user application folder:
  versions/<id>/runtime   bundled Python, used by this version only
  versions/<id>/cli       dedicated venv, its dune.exe and its upgrade slots
  bin/dune.exe            byte-identical copy of the active version's launcher, the only folder put on PATH

A version folder is never rewritten, so hooks and rollbacks that use its
interpreter keep working. Hooks, approvals and native trust are never changed.
"""
import argparse
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

VARIABLE = 'Path'


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def write(path, value):
    draft = path.with_name(path.name + '.' + uuid.uuid4().hex)
    draft.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(draft, path)


def read(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def run(*command, timeout=180):
    proc = subprocess.run([str(c) for c in command], capture_output=True, text=True, encoding='utf-8', errors='replace',
                          stdin=subprocess.DEVNULL, timeout=timeout)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


class UserPath:
    """The raw per-user PATH value. Its registry type and every unrelated entry are preserved."""
    def read(self):
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, 'Environment') as key:
            try:
                return winreg.QueryValueEx(key, VARIABLE)
            except FileNotFoundError:
                return '', winreg.REG_EXPAND_SZ

    def write(self, text, kind):
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, 'Environment', 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, VARIABLE, 0, kind, text)

    def machine(self):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment') as key:
                return winreg.QueryValueEx(key, VARIABLE)[0]
        except OSError:
            return ''


def same(entry, folder):
    return os.path.normcase(os.path.normpath(os.path.expandvars(entry.strip().strip('"')) or '.')) == \
        os.path.normcase(os.path.normpath(str(folder)))


def add_path(store, folder):
    text, kind = store.read()
    if any(same(e, folder) for e in text.split(';') if e.strip()):
        return False
    # Appended, so an unrelated dune that already answers keeps answering.
    store.write(text.rstrip(';') + (';' if text.strip(';') else '') + str(folder), kind)
    return True


def remove_path(store, folder):
    text, kind = store.read()
    kept = [e for e in text.split(';') if not (e.strip() and same(e, folder))]
    if ';'.join(kept) != text:
        store.write(';'.join(kept), kind)


def others(store, folder):
    """Other dune commands that a new terminal could start, in PATH order."""
    found = []
    for entry in (store.machine() + ';' + store.read()[0]).split(';'):
        if not entry.strip() or same(entry, folder):
            continue
        base = Path(os.path.expandvars(entry.strip().strip('"')))
        for name in ('dune.com', 'dune.exe', 'dune.bat', 'dune.cmd', 'dune.ps1'):
            try:
                if (base / name).is_file():
                    found.append(str(base / name))
            except OSError:
                continue
    return found


def key(version):
    head, _, rc = version.partition('-rc.')
    return tuple(int(n) for n in head.split('.')), (0, int(rc)) if rc else (1, 0)


@contextmanager
def writer(cli):
    """Hold the CLI's own writer lock, so no dune command of that version can write during a switch."""
    folder = str(cli / 'Lib/site-packages')
    sys.path.insert(0, folder)
    try:
        from dune_hooks import upgrade
    finally:
        sys.path.remove(folder)
    with upgrade.kernel_lock(cli / 'pyvenv.cfg', False, anchor=True):
        yield


def create(folder, version, wheel):
    """Build the venv once. The marker is written last, so an unmarked folder was never usable."""
    cli, marker = folder / 'cli', folder / 'installed.json'
    launcher = cli / 'Scripts/dune.exe'
    if read(marker):
        code, out, err = run(launcher, '--version')
        require(code == 0 and key(out) >= key(version), f'The existing {version} installation is damaged and was kept: {err}')
        return 'reused'
    if cli.exists():
        shutil.rmtree(cli)
    runtime = folder / 'runtime/python.exe'
    for command in ([runtime, '-I', '-m', 'venv', '--without-pip', cli],
                    [runtime, '-I', '-m', 'pip', '--isolated', '--disable-pip-version-check', '--python',
                     cli / 'Scripts/python.exe', 'install', '--no-index', '--no-deps', wheel]):
        code, out, err = run(*command)
        require(code == 0, 'Cannot prepare the CLI environment: ' + (err or out)[-800:])
    code, out, err = run(launcher, '--version')
    require((code, out) == (0, version), f'The installed CLI did not start: {out} {err}')
    write(marker, {'version': version, 'wheel': Path(wheel).name})
    return 'created'


def swap(source, target):
    """Replace a launcher that may be running: Windows allows renaming it, not overwriting it."""
    target.parent.mkdir(parents=True, exist_ok=True)
    draft = target.with_name('dune.' + uuid.uuid4().hex + '.new')
    shutil.copyfile(source, draft)
    previous = None
    if target.exists():
        previous = target.with_name('dune.' + uuid.uuid4().hex + '.old')
        os.rename(target, previous)
    try:
        os.rename(draft, target)
    except OSError:
        if previous:
            os.rename(previous, target)
        raise
    return previous


def tidy(folder):
    for pattern in ('dune.*.old', 'dune.*.new'):
        for item in folder.glob(pattern):
            try:
                item.unlink()
            except OSError:
                pass  # Still running. The next installation removes it.


def activate(app, folder, *, explicit=False):
    """Point bin/dune.exe at one version. Keep the current one when that would lose a newer or unfinished CLI."""
    target, cli = app / 'bin/dune.exe', folder / 'cli'
    version = read(folder / 'installed.json')['version']
    state = read(app / 'active.json')
    current = app / 'versions' / state['directory'] if state else None
    lock = nullcontext()
    if current and current != folder and (current / 'cli/Scripts/dune.exe').is_file():
        code, out, _ = run(target, 'upgrade', '--status')
        if code or not json.loads(out)['canContinue']:
            return {'activation': 'KEPT_CURRENT', 'reason': 'The current CLI has an interrupted or active upgrade. '
                    'Resolve dune upgrade --status, then run this installer again.'}
        code, effective, _ = run(target, '--version')
        require(code == 0, 'The current CLI does not start. Nothing was switched')
        if not explicit and key(effective) > key(version):
            return {'activation': 'KEPT_CURRENT', 'reason': f'dune {effective} is active and newer than {version}.'}
        lock = writer(current / 'cli')
    with lock:
        write(cli / 'dune-launcher.json', {'launcher': str(target)})
        previous = swap(cli / 'Scripts/dune.exe', target)
        code, out, err = run(target, '--version')
        if code:
            failed = swap(previous, target) if previous else target
            failed.unlink(missing_ok=True)
            raise ValueError('The new launcher did not start. The previous one was restored: ' + err)
        write(app / 'active.json', {'version': version, 'directory': folder.name})
    tidy(target.parent)
    return {'activation': 'ACTIVE', 'effective': out, 'previous': current.name if current and current != folder else None}


def install(app, name, version, wheel, store):
    folder = app / 'versions' / name
    report = {'version': version, 'environment': create(folder, version, wheel), **activate(app, folder)}
    report['pathAdded'] = add_path(store, app / 'bin')
    report['otherDune'] = others(store, app / 'bin')
    report['command'] = str(app / 'bin/dune.exe')
    report['hooks'] = 'unchanged'
    write(app / 'install-report.json', report)
    (app / 'RETAINED.txt').unlink(missing_ok=True)
    return report


def strings(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)
    elif isinstance(value, str):
        yield value


def hook_texts(profile, environment):
    """Every string in the known hook settings. An unreadable file or project raises, so the caller keeps everything."""
    home = profile / '.dune-hooks'
    files = [home / 'installation.json', Path(environment.get('CODEX_HOME') or profile / '.codex') / 'hooks.json',
             Path(environment.get('CLAUDE_CONFIG_DIR') or profile / '.claude') / 'settings.json']
    state = json.loads(files[0].read_text(encoding='utf-8-sig')) if files[0].exists() else {}
    for root in state.get('claudeProjects', {}):
        require(Path(root).is_dir(), 'Registered project unavailable: ' + root)
        files.append(Path(root) / '.claude/settings.local.json')
    for file in files:
        if file.exists():
            yield from strings(json.loads(file.read_text(encoding='utf-8-sig')))


def uninstall(app, store, profile, environment):
    """Withdraw the command and list the version folders the installer shell may delete. Hook interpreters stay."""
    versions = sorted(p for p in (app / 'versions').iterdir() if p.is_dir()) if (app / 'versions').is_dir() else []
    try:
        def plain(value):
            return str(value).replace('\\', '/').casefold()
        text = plain('\n'.join(hook_texts(profile, environment)))
        kept, reason = [v for v in versions if plain(v) + '/' in text], 'Used by deployed hooks.'
    except (OSError, ValueError, AttributeError, TypeError) as error:
        kept, reason = versions, f'Hook settings could not be read ({error}).'
    for version in versions:
        if version not in kept and (version / 'installed.json').exists():
            try:
                with writer(version / 'cli'):
                    pass
            except BlockingIOError:
                raise ValueError('A dune command is writing. Close it and uninstall again') from None
    remove_path(store, app / 'bin')
    target = app / 'bin/dune.exe'
    if target.exists():
        os.rename(target, target.with_name('dune.' + uuid.uuid4().hex + '.old'))
    tidy(app / 'bin')
    for name in ('active.json', 'install-report.json', 'RETAINED.txt'):
        (app / name).unlink(missing_ok=True)
    if kept:
        (app / 'RETAINED.txt').write_text(
            f'Dune was uninstalled, but these folders were kept. {reason}\n'
            'Deleting them stops the hooks that start from them. Remove the hooks first:\n\n'
            + ''.join(f'  "{v}\\cli\\Scripts\\dune.exe" diagnose --all\n' for v in kept)
            + '\nHook state in your profile was not changed.\n', encoding='utf-8')
    return {'remove': [str(v) for v in versions if v not in kept], 'retained': [str(v) for v in kept],
            'reason': reason if kept else None}


def main(argv=None, store=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('install', 'activate', 'uninstall'))
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--id', help='version folder name')
    parser.add_argument('--version')
    parser.add_argument('--wheel', type=Path)
    parser.add_argument('--result', type=Path, help='UTF-8 text for the installer shell')
    args = parser.parse_args(argv)
    store, app, code = store or UserPath(), Path(os.path.abspath(args.app)), 0
    try:
        require(args.action == 'uninstall' or args.id and Path(args.id).name == args.id, 'Supply --id')
        if args.action == 'install':
            report = install(app, args.id, args.version, args.wheel, store)
            lines = ['Dune is ready. Open a new terminal and run: dune --version'] if report['activation'] == 'ACTIVE' \
                else ['The existing dune was kept. ' + report['reason']]
            if report['otherDune']:
                lines.append('Another dune command comes first on PATH and was not changed: ' + report['otherDune'][0]
                             + '. Start this one with ' + report['command'])
        elif args.action == 'activate':
            require((app / 'versions' / args.id / 'installed.json').is_file(), 'Unknown installed version')
            report = activate(app, app / 'versions' / args.id, explicit=True)
            lines = [report['activation']]
        else:
            report = uninstall(app, store, Path.home(), os.environ)
            lines = [Path(p).name for p in report['remove']]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        report, lines, code = {'error': str(error)}, [str(error)], 1
    if args.result:
        # Inno Setup reads a file without a byte order mark as ANSI, which breaks non-ASCII profile paths.
        args.result.write_text('\n'.join(lines), encoding='utf-8-sig')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
