"""User-initiated CLI upgrades for a dedicated pip virtual environment.

The installed console script remains the bootstrap. It never overwrites packages,
invokes a project installer or changes a shell's search path.
"""
import ast
from contextlib import contextmanager
import email
import io
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time
import uuid
import zipfile

from . import core

HEX = re.compile('[0-9a-f]{64}')
MODULE = re.compile(r'dune_hooks/[a-z_][a-z_0-9]*\.py')
LIMIT = 16 * 1024 * 1024
ENTRY = ('import sys; root=sys.argv.pop(1); sys.path.insert(0,root); '
         'from dune_hooks import cli; sys.exit(cli.main(sys.argv[1:],bootstrap=False))')
PROBE = ('import sys,json; sys.path.insert(0,sys.argv[1]); from dune_hooks import cli,core,__version__; '
         'print(json.dumps([__version__,core.VERSION,cli.__file__,core.__file__,sys.executable]))')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def root():
    return core.safe_path(Path(sys.prefix) / '.dune-cli')


def version(value):
    key = core.release_key(value)
    require(key is not None and re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-rc\.(0|[1-9][0-9]*))?', value),
            'Expected MAJOR.MINOR.PATCH or -rc.N')
    return key


def managed_launcher(expected):
    """The stable command the Windows installer placed on PATH: a byte-identical copy of this venv's launcher."""
    record = core.read_json(Path(sys.prefix) / 'dune-launcher.json') if os.name == 'nt' else None
    if record is None:
        return None
    path = Path(record['launcher'])
    return path if path.is_file() and path.read_bytes() == expected.read_bytes() else None


def check_launcher(*, warn=True):
    from . import cli
    owner = cli.distribution()
    require(sys.prefix != sys.base_prefix and owner['kind'] == 'pip' and cli.aligned_distribution(owner),
            'Use a dedicated pip virtual environment with an aligned bootstrap')
    expected = Path(sys.prefix) / ('Scripts/dune.exe' if os.name == 'nt' else 'bin/dune')
    found = cli.launchers()
    invoked = Path(sys.argv[0]).absolute()
    # pip's Windows zip launcher removes .exe from argv[0]. Also require the
    # original interpreter invocation to name this exact executable.
    if (os.name == 'nt' and invoked == expected.with_suffix('') and
            any(Path(a) == expected for a in sys.orig_argv[:3])):
        invoked = expected
    managed = managed_launcher(expected) if expected.is_file() else None
    if managed and invoked == managed.with_suffix('') and any(Path(a) == managed for a in sys.orig_argv[:3]):
        expected = invoked = managed
    require(expected.is_file() and invoked == expected, 'Shadowed launcher. Use the dedicated dune by full path')
    from shutil import which
    resolved = which('dune')
    conflict = (found and found != [expected]) or (resolved and Path(resolved).absolute() != expected)
    if os.name == 'nt':
        conflict = conflict or any((Path(d.strip('"')) / 'dune.ps1').is_file()
                                   for d in os.environ.get('PATH', '').split(os.pathsep))
    if conflict and warn:
        print('Warning: Shadowed PATH. Using only ' + str(expected), file=sys.stderr)
    return {'launcher': str(expected), 'launcherSha': core.digest(expected.read_bytes()),
            'python': str(sys.executable), 'bootstrap': core.VERSION, 'managerSha': core.digest(Path(__file__).read_bytes())}


def read_pointer():
    data = core.snapshot(root() / 'active.json')
    if data is None:
        return None
    record = core.strict_json(data.decode('utf-8'))
    require(isinstance(record, dict) and core.encode(record) == data, 'Unexpected pointer contents')
    return record


def verify(record):
    if record is None:
        return None
    version(record['version'])
    require(HEX.fullmatch(record['slot']) and isinstance(record['files'], dict), 'Invalid slot')
    slot = core.safe_path(root() / 'slots' / record['slot'])
    require({p.name for p in slot.iterdir()} == {'dune_hooks'}, 'Unexpected slot contents')
    folder = core.safe_path(slot / 'dune_hooks')
    actual = {}
    for file in folder.iterdir():
        name = 'dune_hooks/' + file.name
        require(MODULE.fullmatch(name) and file.is_file() and file.stat().st_nlink == 1, 'Unexpected slot entry')
        actual[name] = core.digest(core.safe_path(file).read_bytes())
    require(actual == record['files'] and {'dune_hooks/__init__.py', 'dune_hooks/core.py', 'dune_hooks/cli.py'} <= actual.keys(),
            'Slot integrity failure')
    return slot


def active_slot(recovery=False):
    if sys.prefix == sys.base_prefix:
        return None
    pointer = read_pointer()
    if not recovery:
        require(status()['canContinue'], 'Interrupted or concurrent CLI upgrade')
    if pointer is None:
        return None
    require(pointer['bootstrap'] == bootstrap_id(), 'CLI bootstrap changed')
    return verify(pointer)


def bootstrap_id():
    return core.digest(core.encode([sys.executable, core.VERSION, core.digest(Path(__file__).read_bytes()),
                                    core.digest(Path(core.__file__).read_bytes())]))


def child(code, slot, *argv):
    return [sys.executable, '-I', '-B', '-S', '-X', 'utf8', '-c', code, str(slot), *argv]


READ_RECOVERY = ('--version', 'diagnose', 'recovery')


@contextmanager
def command_lock(argv):
    # Read-only emergency commands must remain usable even with an active writer.
    if sys.prefix == sys.base_prefix or (argv and argv[0] in READ_RECOVERY):
        yield
    else:
        with writer_lock(inspect=True):
            yield


# Python -S can reset sys.prefix. Load the installed manager under a private
# package name so its checks run before any import from the selected slot.
FORWARD = """
import sys, types
slot, directory, prefix, origin = sys.argv[1:5]
del sys.argv[1:5]
manager = types.ModuleType('_dune_manager')
manager.__path__ = [directory]
sys.modules[manager.__name__] = manager
from _dune_manager import upgrade
sys.prefix = prefix
sys.exit(upgrade.forwarded(slot, sys.argv[1:], origin))
"""


def forwarded(slot, argv, origin='null'):
    # A killed parent cannot protect its child. Independently lock, reselect
    # and verify before import, and keep this handle through the last write.
    try:
        with command_lock(argv):
            # Emergency readers use the immutable slot already checked by the parent,
            # even when a concurrent switch changes the pointer during startup.
            if not argv or argv[0] not in READ_RECOVERY:
                selected = active_slot(recovery=argv[:1] == ['restore'])
                require(selected == Path(slot), 'CLI selection changed before forwarding')
            sys.path.insert(0, slot)
            from dune_hooks import cli
            # Diagnostics only. Do not use this label for authorization or package checks.
            cli._forward_origin = json.loads(origin)
            return cli.main(argv, bootstrap=False)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        print('dune: ' + str(error) + '. Inspect dune upgrade --status', file=sys.stderr)
        return 1


def forward(slot, argv):
    if argv and argv[0] in ('--version', 'recovery'):
        return subprocess.run(child(ENTRY, slot, *argv)).returncode
    from . import cli
    origin = None
    try:
        launcher = check_launcher(warn=False)['launcher']
        if any(Path(arg).absolute() == Path(launcher) for arg in sys.orig_argv[:3]):
            origin = {'launcher': launcher, 'bootstrap': cli.distribution()}
    except (OSError, ValueError, RuntimeError, IndexError, TypeError, KeyError):
        # An unverified invocation cannot claim the dedicated console script.
        pass
    return subprocess.run(child(FORWARD, slot, str(Path(__file__).parent), sys.prefix,
                                json.dumps(origin), *argv)).returncode


def probe(record):
    slot = verify(record)
    if not slot:
        return core.VERSION
    proc = subprocess.run(child(PROBE, slot), capture_output=True, timeout=20, check=True)
    output = json.loads(proc.stdout)
    require(output == [record['version'], record['version'], str(slot / 'dune_hooks/cli.py'),
                       str(slot / 'dune_hooks/core.py'), sys.executable], 'Actual CLI identity mismatch')
    check = subprocess.run(child(ENTRY, slot, '--version'), capture_output=True, timeout=20, check=True)
    require(check.stdout.decode().strip() == record['version'], 'Effective version mismatch')
    return record['version']


def package(args):
    require(args.pin and HEX.fullmatch(args.pin) and args.manifest and args.wheel and args.version,
            'Supply --version, --wheel, --manifest and an independently authenticated --pin')
    manifest = core.safe_path(args.manifest).read_bytes()
    require(core.digest(manifest) == args.pin, 'Unapproved manifest')
    meta = core.strict_json(manifest.decode('utf-8'))
    version(args.version)
    require(meta['version'] == args.version and meta['format'] == 1 and meta['platform'] == sys.platform
            and meta['machine'] == platform.machine() and meta['python'] == list(sys.version_info[:2])
            and meta['revoked'] is False and type(meta['expires']) is int and meta['expires'] > time.time(),
            'Wrong release, platform, runtime, revoked or expired manifest')
    wheel = core.safe_path(args.wheel)
    require(0 < wheel.stat().st_size == meta['size'] <= LIMIT, 'Unexpected wheel size')
    raw = wheel.read_bytes()
    require(core.digest(raw) == meta['sha256'], 'Wheel is not the independently approved artifact')
    pep = args.version.replace('-rc.', 'rc')
    prefix = f'dune_agent_hooks-{pep}.dist-info/'
    files = {}
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = archive.namelist()
            require(len(names) == len(set(names)) and sum(i.file_size for i in archive.infolist()) <= LIMIT,
                    'Duplicate entries or excessive expansion')
            metadata = email.message_from_bytes(archive.read(prefix + 'METADATA'))
            require(metadata['Name'] == 'dune-agent-hooks' and metadata['Version'] == pep
                    and not metadata.get_all('Requires-Dist') and metadata['Requires-Python'] == '>=3.11',
                    'Unsupported distribution, Python requirement or dependencies')
            tags = email.message_from_bytes(archive.read(prefix + 'WHEEL'))
            require(tags.get_all('Tag') == ['py3-none-any'] and tags['Root-Is-Purelib'] == 'true', 'Unsupported wheel')
            for name in names:
                if name in {prefix + n for n in ('METADATA', 'WHEEL', 'RECORD', 'entry_points.txt', 'top_level.txt')}:
                    continue
                require(MODULE.fullmatch(name), 'Unexpected executable payload or unsafe path')
                files[name] = archive.read(name)
    except zipfile.BadZipFile as error:
        raise ValueError('Invalid wheel') from error
    data = files['dune_hooks/core.py']
    require(core.digest(data) == meta['core'] and core.core_identity(data)['version'] == args.version,
            'Mismatched bundled Core')
    require('dune_hooks/cli.py' in files and 'dune_hooks/upgrade.py' in files and
            any(isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id == '__version__'
                and isinstance(n.value, ast.Constant) and n.value.value == args.version
                for n in ast.parse(files['dune_hooks/__init__.py']).body), 'Wrong CLI version or missing bootstrap')
    record = {'version': args.version, 'slot': meta['sha256'], 'bootstrap': bootstrap_id(),
              'files': {n: core.digest(data) for n, data in files.items()}, 'pin': args.pin}
    return record, files


def journal(tx):
    require(HEX.fullmatch(tx), 'Invalid transaction id')
    directory = core.safe_path(root() / 'transactions' / tx)
    raw = core.safe_path(directory / 'backup.json').read_bytes()
    require(core.digest(raw) == tx, 'Corrupt CLI backup')
    return core.strict_json(raw.decode()), core.safe_path(directory / 'phase.json')


@contextmanager
def kernel_lock(path, shared, *, anchor=False):
    # Reserve a byte beyond the venv configuration so Windows startup reads
    # never conflict. LockFileEx supports both modes on a read-only handle.
    with path.open('rb' if shared or anchor else 'a+b') as stream:
        try:
            if os.name == 'nt':
                import ctypes
                import msvcrt
                handle = ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
                overlapped = (ctypes.c_void_p * 5)()
                if anchor:
                    overlapped[2] = 1 << 30
                flags = 1 if shared else 3  # FAIL_IMMEDIATELY, optionally EXCLUSIVE
                if not ctypes.windll.kernel32.LockFileEx(handle, flags, 0, 1, 0, ctypes.byref(overlapped)):
                    raise ctypes.WinError()
            else:
                import fcntl
                mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
                fcntl.flock(stream, mode | fcntl.LOCK_NB)
        except OSError as exc:
            raise BlockingIOError('CLI writer busy or lock unavailable') from exc
        yield


@contextmanager
def writer_lock(inspect=False):
    """Always take the venv anchor first, even before .dune-cli exists."""
    from contextlib import ExitStack
    path = core.safe_path(root() / 'writer.guard')
    anchor = core.safe_path(root().parent / 'pyvenv.cfg')
    with ExitStack() as stack:
        if anchor.is_file():
            stack.enter_context(kernel_lock(anchor, inspect, anchor=True))
        elif sys.prefix != sys.base_prefix and root().parent == Path(sys.prefix):
            raise ValueError('Dedicated venv configuration unavailable')
        if not inspect:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not inspect or path.exists():
            stack.enter_context(kernel_lock(path, inspect))
        require(not (root() / 'operation.lock').exists(), 'Legacy writer lock requires manual review')
        yield


def busy():
    if (root() / 'operation.lock').exists():
        return True
    try:
        with writer_lock(inspect=True):
            return False
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True


TERMINAL = ('verified', 'restored')
PHASES = ('preparing', 'prepared', 'switched', 'restoring', *TERMINAL)


def finish(phase, state):
    # A second record distinguishes closed history from an unknown interruption.
    # A readable nonterminal phase always takes precedence over this receipt.
    core.save(phase.with_name('closed.json'), [phase.parent.name, state])
    core.save(phase, state)


def historical(entry):
    try:
        receipt = core.read_json(core.safe_path(entry / 'closed.json'))
        if receipt in ([entry.name, end] for end in TERMINAL):
            return receipt[1]
        # Older journals have no receipt. Only a validated unrelated backup
        # establishes that this transaction cannot own the current pointer.
        backup, _ = journal(entry.name)
        if read_pointer() not in (backup['before'], backup['after']):
            return 'superseded'
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return 'manual'


def status():
    pending = []
    records = []
    store = core.safe_path(root() / 'transactions')
    for entry in sorted(store.iterdir() if store.exists() else []):
        phase = 'manual'
        try:
            phase = core.read_json(core.safe_path(entry / 'phase.json'))
            backup, file = journal(entry.name)
            require(phase in PHASES,
                    'Unknown transaction phase')
            before, after = backup['before'], backup['after']
            verify(before)
            reversible = read_pointer() in (before, after) and phase != 'restored'
            item = {'id': entry.name, 'phase': phase, 'target': after['version'], 'canRollback': reversible,
                    'rollback': 'dune upgrade --rollback ' + entry.name}
        except (OSError, ValueError, TypeError, KeyError) as exc:
            if phase not in PHASES:
                phase = historical(entry)
            item = {'id': entry.name, 'phase': phase, 'canRollback': False, 'error': str(exc)}
        records.append(item)
        if item['phase'] not in (*TERMINAL, 'superseded'):
            pending.append(item['id'])
    locked = busy()
    if locked:
        for item in records:
            item['canRollback'] = False
    for item in records:
        if not item['canRollback']:
            item['rollback'] = None
    return {'transactions': records, 'pending': pending, 'writer': locked,
            'manualReview': locked or any(not r['canRollback'] and r['id'] in pending for r in records),
            'canContinue': not pending and not locked, 'hooks': 'separate transaction, inspect dune update --check --all'}


def plan(args):
    launcher = check_launcher()
    before = read_pointer()
    verify(before)
    if before:
        require(before['bootstrap'] == bootstrap_id(), 'Bootstrap changed')
    active = before['version'] if before else core.VERSION
    candidate, files = package(args)
    key = version(candidate['version'])
    require(key >= version(active), 'Refusing CLI downgrade')
    if key == version(active):
        require(before == candidate, 'Same version with different or unverified bytes')
    report = {'current': active, 'target': candidate['version'], 'launcher': launcher, 'wheel': candidate['slot'],
              'bundledCore': candidate['files']['dune_hooks/core.py'], 'deployedCore': 'unchanged',
              'decision': 'NO_CHANGE' if before == candidate else 'UPDATE',
              'trust': 'Independent manifest pin required. No native trust or approval changes.'}
    if getattr(args, 'release', None):
        # Bound into the plan id, so another source, tag or envelope is another plan.
        report['release'] = args.release
    report['planId'] = core.digest(core.encode([before, candidate, report]))
    return report, before, candidate, files


def change_pointer(old, new):
    path = root() / 'active.json'
    require(read_pointer() == old, 'Independent edit to CLI pointer')
    if old != new:
        if new is None:
            path.unlink()
        else:
            core.save(path, new)
    require(read_pointer() == new, 'Pointer verification failed')


def restore(tx):
    backup, phase = journal(tx)
    before, after = backup['before'], backup['after']
    require(after['bootstrap'] == bootstrap_id(), 'Original bootstrap unavailable')
    current = read_pointer()
    require(current in (before, after), 'Independent edit. Refusing rollback')
    state = core.read_json(phase)
    require(state in PHASES, 'Missing or corrupt transaction phase')
    if state == 'restored':
        require(current == before, 'Already restored. Refusing reuse')
    else:
        try:
            probe(before)
        except (OSError, ValueError) as exc:
            raise ValueError(f'Rollback target unavailable: {exc}') from exc
        core.safe_path(phase.with_name('closed.json')).unlink(missing_ok=True)
        core.save(phase, 'restoring')
        change_pointer(current, before)
        probe(read_pointer())
        finish(phase, 'restored')
    return {'phase': 'restored', 'transaction': tx, 'version': probe(before), 'deployedCore': 'unchanged'}


def switch(before, after, files):
    backup = {'nonce': uuid.uuid4().hex, 'before': before, 'after': after}
    tx = core.digest(core.encode(backup))
    folder = core.safe_path(root() / 'transactions' / tx)
    # Publish only a complete, recoverable journal. Interrupted staging is inert.
    draft = core.safe_path(root() / 'drafts' / tx)
    draft.mkdir(parents=True, mode=0o700)
    core.save(draft / 'backup.json', backup)
    core.save(draft / 'phase.json', 'preparing')
    folder.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    draft.rename(folder)
    saved, phase = journal(tx)
    require(saved == backup, 'CLI backup verification failed')
    try:
        slot = core.safe_path(root() / 'slots' / after['slot'])
        if not slot.exists():
            stage = core.safe_path(root() / 'staging' / tx)
            stage.mkdir(parents=True, mode=0o700)
            for name, data in files.items():
                core.atomic_bytes(stage / name, data)
            slot.parent.mkdir(parents=True, exist_ok=True)
            stage.rename(slot)
        probe(after)
        core.save(phase, 'prepared')
        change_pointer(before, after)
        core.save(phase, 'switched')
        require(probe(read_pointer()) == after['version'], 'Post-switch probe failed')
        check_launcher()
        finish(phase, 'verified')
    except Exception as exc:
        try:
            restore(tx)
        except Exception as recovery_error:
            raise ValueError(f'{exc}. Recovery required: dune upgrade --rollback {tx}. {recovery_error}') from exc
        raise ValueError(f'{exc}. Original version restored. Transaction {tx}') from exc
    return {'phase': 'verified', 'transaction': tx, 'rollback': 'dune upgrade --rollback ' + tx,
            'next': 'Preview dune update --check --all separately. Review native trust after Core changes.'}


def consent(report, ask):
    release = report['release']
    print(f"Dune CLI {report['current']} -> {report['target']} ({release['channel']}, signed by {release['signer']})\n"
          f"Source: {release['source']} {release['tag']}\n"
          'Changes only this CLI. Deployed hooks, approvals, native trust and PATH stay as they are.', file=sys.stderr)
    try:
        return ask('Type "upgrade" to continue: ').strip() == 'upgrade'
    except (EOFError, KeyboardInterrupt):
        return False


def run(args, ask=input, interactive=None):
    channel, bundle = getattr(args, 'channel', None), getattr(args, 'bundle', None)
    chosen = (args.check or args.version or args.pin or args.manifest or args.wheel or args.plan_id or channel or bundle)
    if args.status:
        require(not (args.rollback or chosen), 'Use --status separately')
        core.emit(status())
        return 0
    if args.rollback:
        require(not chosen, 'Use --rollback separately')
        check_launcher()
        with writer_lock():
            require(not set(status()['pending']) - {args.rollback}, 'Different interrupted transaction')
            core.emit(restore(args.rollback))
        return 0
    if args.pin or args.manifest or args.wheel:
        require(not (channel or bundle), 'Use --channel and --bundle without --manifest, --pin or --wheel')
        return apply(args)
    from . import releases
    check_launcher()
    args.channel, args.bundle = channel, bundle
    with releases.resolved(args) as report:
        if report is not None:
            core.emit(report)
            return 0
        tty = sys.stdin.isatty() and sys.stderr.isatty() if interactive is None else interactive
        return apply(args, ask if tty else None)


def apply(args, ask=None):
    with writer_lock(inspect=True):
        require(status()['canContinue'], 'Interrupted upgrade or active writer')
        report, *_ = plan(args)
    if not args.check:
        if args.plan_id is None and ask and report['decision'] != 'NO_CHANGE':
            if not consent(report, ask):
                print('dune: not confirmed. Nothing was changed.', file=sys.stderr)
                return 1
            args.plan_id = report['planId']
        require(report['planId'] == args.plan_id, 'Review --check and supply its exact --plan-id')
        with writer_lock():
            require(not status()['pending'], 'Interrupted upgrade')
            current, before, after, files = plan(args)
            require(current == report, 'Upgrade plan drift')
            if before != after:
                report.update(switch(before, after, files))
    core.emit(report)
    return 0
