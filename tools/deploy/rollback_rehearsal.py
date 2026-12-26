#!/usr/bin/env python3
"""Isolated install, upgrade, failure and rollback rehearsal for the Dune Core (dune-rollback-rehearsal/3).

Everything that is written happens under a fresh temporary base. The live Dune home and the live agent hook files are
only measured (read-only, content hashes); they are never written here. A guard refuses to run if the base overlaps
the live home.

Scenarios:
  S  stages on one fixture: S0 empty, A install, B remove, C restore (= S1), D failed remove, E restore of the failed
     attempt (= the state before the attempt)
  U  upgrade of a real earlier Core (commit 504ddbea, installed under 9780a0...) to the candidate Core, with the
     measured write set, rollback, and the approval state before and after the upgrade
  F  fault matrix: install, update and remove each fail at each live write, with the write landed and not landed;
     every failure must be restored from its journal to the state before the action

Measurements (the claims in the report are exactly these):
  liveScope   full content hashes of the live Dune home and the global agent hook files, before and after
  sensitivity a control that proves the same measurement reports a write made under a simulated live root
  fixture    content hashes of the fixture, excluding backups/ and git metadata

The report is written in a finally block, so a failure keeps its evidence: the base is kept and its path printed.
Exit 0 only when every check is True; None (not run) is not a pass.
"""
import argparse
import datetime
import glob
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OLD_COMMIT = '504ddbea2ff393b520439a492360c67bcb34ec3c'  # the Core installed on the RTX 4050 (9780a0...)
SCHEMA = 'dune-rollback-rehearsal/3'


def digest_bytes(data):
    return hashlib.sha256(data).hexdigest()


def digest_file(path):
    return digest_bytes(Path(path).read_bytes())


def measure(root, skip=('.git',)):
    """Relative path -> SHA-256 of every regular file under root. Missing root is an empty measurement."""
    out = {}
    root = Path(root)
    if not root.is_dir():
        return out
    for p in sorted(root.rglob('*')):
        if p.is_symlink() or not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part in skip for part in rel.parts):
            continue
        out[rel.as_posix()] = digest_file(p)
    return out


def fixture_state(base):
    """Stage state of the fixture: everything except backup journals and the fixture project's git metadata."""
    return {k: v for k, v in measure(base).items() if 'backups/' not in k and not k.startswith('project/.git/')}


def state_digest(state):
    return digest_bytes(json.dumps(state, sort_keys=True).encode('utf-8'))


def resolve_git(repo=ROOT, search=None):
    """Resolve Git from explicit absolute PATH entries outside the checkout and current directory."""
    binary = 'git.exe' if os.name == 'nt' else 'git'
    cwd = Path.cwd().resolve()
    for item in (os.environ.get('PATH', '') if search is None else search).split(os.pathsep):
        folder = Path(item.strip('"') if os.name == 'nt' else item)
        if not folder.is_absolute():
            continue
        path = Path(os.path.abspath(folder / binary))
        try:
            target = path.resolve(strict=True)
            if any(p.parent == cwd or repo.resolve() in p.parents for p in (path, target)):
                continue
            if target.is_file() and os.access(target, os.X_OK) and (os.name != 'nt' or target.suffix.lower() == '.exe'):
                return str(target)
        except (OSError, RuntimeError, ValueError):
            continue
    raise FileNotFoundError('No eligible Git outside the checkout and current directory')


class FixtureProcesses:
    """Bind the historical Core's Git calls without editing its bytes or process-wide PATH."""
    def __init__(self, git):
        self.git = git

    def run(self, args, **kwargs):
        if args[0] == 'git':
            args = [self.git, *args[1:]]
        return subprocess.run(args, **kwargs)

    def __getattr__(self, name):
        return getattr(subprocess, name)


def load_module(path, name):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    module.subprocess = FixtureProcesses(resolve_git())
    return module


def live_scope(live_home, agent_files):
    """Read-only measurement of the live Dune home and the global agent hook files."""
    scope = {'duneHome/' + k: v for k, v in measure(live_home).items()}
    for name, path in agent_files.items():
        scope[name] = digest_file(path) if Path(path).is_file() else None
    scope['absentMarker'] = 'present' if Path(live_home).exists() else 'absent'
    return scope


def scene(folder):
    """A fixture project with the comments rule selected, as on the RTX 4050 project."""
    home, project = folder / 'dune-home', folder / 'project'
    project.mkdir(parents=True)
    git = [resolve_git(), '-C', str(project)]
    env = {**os.environ, 'GIT_AUTHOR_NAME': 'rehearsal', 'GIT_AUTHOR_EMAIL': 'rehearsal@example.invalid',
           'GIT_COMMITTER_NAME': 'rehearsal', 'GIT_COMMITTER_EMAIL': 'rehearsal@example.invalid'}
    subprocess.run(git + ['init', '-q', '-b', 'main'], check=True, capture_output=True)
    (project / '.gitignore').write_text('.claude/settings.local.json\n', encoding='utf-8')
    (project / 'README.md').write_text('fixture\n', encoding='utf-8')
    subprocess.run(git + ['add', '-A'], check=True, capture_output=True)
    subprocess.run(git + ['commit', '-q', '-m', 'fixture'], check=True, capture_output=True, env=env)
    head = subprocess.run(git + ['rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
    (project / '.dune-hook.json').write_text(json.dumps({'schemaVersion': 1, 'rules': {'comments': {
        'base': head, 'include': ['*.py']}}}), encoding='utf-8')
    return home, project


def diff(before, after):
    return [{'path': k, 'change': 'created' if k not in before else 'deleted' if k not in after else 'content'}
            for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)]


def old_core_source(candidate_root):
    """The earlier Core exactly as committed; the rehearsal never takes it from the working tree."""
    data = subprocess.run([resolve_git(candidate_root), '--no-replace-objects', '--no-optional-locks', '-C',
                           str(candidate_root), 'show', OLD_COMMIT + ':src/dune_hooks/core.py'],
                          capture_output=True, check=True, env={**os.environ, 'GIT_NO_LAZY_FETCH': '1',
                                                               'GIT_ALLOW_PROTOCOL': '', 'GIT_TERMINAL_PROMPT': '0'}).stdout
    return data


def run_stages(core, base, report, checks):
    home, claude_home, project = base / 'home', base / 'claude', base / 'project'
    for d in (home, claude_home):
        d.mkdir(parents=True, exist_ok=True)
    project_home, project_ = scene(base / 'stage-project')
    project = project_
    stages = []

    def record(name, extra=None):
        state = fixture_state(base)
        stages.append({'stage': name, 'stateDigest': state_digest(state), **(extra or {})})
        return state

    def install(action):
        return core.install(home, action, claude_home=claude_home, claude_projects=[project], native_review_confirmed=True)

    s0 = record('S0-empty')
    a = install('install')
    s1 = record('A-install', {'changed': a.get('changed'), 'action': a.get('action')})
    checks['A-install-created-state'] = s1 != s0
    b = install('remove')
    s2 = record('B-remove', {'changed': b.get('changed'), 'action': b.get('action')})
    checks['B-remove-changed-state'] = s2 != s1
    core.restore(Path(b['backup']), home, claude_home=claude_home, claude_projects=[project])
    s3 = record('C-restore-remove')
    checks['C-restore-equals-S1'] = s3 == s1

    # D: a fault after the first live write (outside backups/), i.e. after the journal exists.
    original = core.atomic_bytes
    calls = {'writes': 0, 'live': 0}

    def failing(path, data, *rest, **kw):
        calls['writes'] += 1
        if 'backups' not in Path(path).parts:
            calls['live'] += 1
            if calls['live'] == 1:
                original(path, data, *rest, **kw)
                raise OSError('rehearsal: injected failure after first live write')
        return original(path, data, *rest, **kw)

    before_backups = set(glob.glob(str(home / 'backups' / '*')))
    core.atomic_bytes = failing
    failure = None
    try:
        install('remove')
    except Exception as error:
        failure = {'type': type(error).__name__, 'message': str(error)}
    finally:
        core.atomic_bytes = original
    s4 = record('D-failed-remove', {'failure': failure, 'writes': calls['writes'], 'liveWrites': calls['live']})
    checks['D-fault-was-injected'] = failure is not None
    checks['D-failure-changed-live-state'] = s4 != s3
    journaled = [p for p in sorted(set(glob.glob(str(home / 'backups' / '*'))) - before_backups)
                 if (Path(p) / 'restore.json').exists()]
    checks['D-failed-attempt-has-journal'] = bool(journaled)
    if journaled:
        core.restore(Path(journaled[-1]), home, claude_home=claude_home, claude_projects=[project])
        checks['E-restore-equals-state-before-attempt'] = record('E-restore-failed-attempt') == s3
    else:
        checks['E-restore-equals-state-before-attempt'] = None
    report['stages'] = stages


def run_upgrade(core, candidate_root, base, report, checks, agent_home_note):
    old_path = base / 'cores' / 'old' / 'core.py'
    old_path.parent.mkdir(parents=True)
    old_path.write_bytes(old_core_source(candidate_root))
    old = load_module(old_path, 'rehearsal_old_core')
    new_sha = digest_file(ROOT / 'src' / 'dune_hooks' / 'core.py')
    old_sha = digest_file(old_path)
    box = base / 'upgrade'
    box.mkdir()
    home, project = scene(box)
    old.install(home, 'install', claude_projects=[project], native_review_confirmed=True)
    before = fixture_state(box)
    settings = project / '.claude' / 'settings.local.json'
    hook_before = settings.read_text(encoding='utf-8') if settings.exists() else None
    result = core.install(home, 'update', claude_projects=[project], native_review_confirmed=True)
    after = fixture_state(box)
    writes = diff(before, after)
    hook_after = settings.read_text(encoding='utf-8') if settings.exists() else None
    new_release = home / 'releases' / new_sha / 'core.py'
    present_before_rollback = new_release.exists()
    core.restore(Path(result['backup']), home, claude_projects=[project])
    rolled = fixture_state(box)
    report['upgrade'] = {
        'installedCoreSha256': old_sha, 'targetCoreSha256': new_sha,
        'writeSet': writes,
        'writesOutsideDuneHome': [w['path'] for w in writes if not w['path'].startswith('dune-home/')],
        'hookDefinitionChanged': hook_after != hook_before,
        'trustReviewRequired': result.get('trustReviewRequired'),
        'newReleaseExistsBeforeRollback': present_before_rollback,
        'newReleaseExistsAfterRollback': new_release.exists(),
        'note': 'restore() removes the release folder the upgrade created; copy a failed release out first',
    }
    checks['U-upgrade-changed-state'] = before != after
    checks['U-upgrade-write-set-measured'] = bool(writes)
    checks['U-rollback-restores-state'] = rolled == before
    # Approval state: an approval given under the old Core, then the upgrade. Recorded, not assumed.
    from dune_hooks import lifecycle  # the candidate's own compatibility reader
    approval_box = base / 'approval'
    approval_box.mkdir()
    home2, project2 = scene(approval_box)
    old.install(home2, 'install', claude_projects=[project2], native_review_confirmed=True)
    old.approve(home2, project2, 'claude', digest_file(project2 / '.dune-hook.json'), None)
    core.install(home2, 'update', claude_projects=[project2], native_review_confirmed=True)
    rows = lifecycle.compat(project2, home2)['installedCores']
    report['approvalAfterUpgrade'] = {
        'predictedApproval': [{'scope': r['scope'], 'integrity': r['integrity'], 'predictedApproval': r.get('predictedApproval')}
                              for r in rows],
        'note': 'a stale value means the hook needs a human approval after the upgrade',
    }
    checks['U-approval-state-measured'] = any(r.get('predictedApproval') for r in rows)


def run_fault_matrix(core, candidate_root, base, report, checks):
    old_path = base / 'cores' / 'old' / 'core.py'
    old = load_module(old_path, 'rehearsal_old_core_matrix') if old_path.exists() else None
    if old is None:
        old_path.parent.mkdir(parents=True, exist_ok=True)
        old_path.write_bytes(old_core_source(candidate_root))
        old = load_module(old_path, 'rehearsal_old_core_matrix')
    rows = []
    for action in ('install', 'update', 'remove'):
        for landed in (True, False):
            for point in range(1, 8):
                box = base / 'matrix' / f'{action}-{landed}-{point}'
                box.mkdir(parents=True)
                home, project = scene(box)
                if action != 'install':
                    (old if action == 'update' else core).install(home, 'install', claude_projects=[project], native_review_confirmed=True)
                start = fixture_state(box)
                real, count = core.atomic_bytes, [0]

                def failing(path, data, *rest, _point=point, _landed=landed, _real=real, _count=count, _box=box, **kw):
                    if 'backups' not in Path(path).relative_to(_box).parts:
                        _count[0] += 1
                        if _count[0] == _point:
                            if _landed:
                                _real(path, data, *rest, **kw)
                            raise OSError('injected')
                    return _real(path, data, *rest, **kw)

                known = {p.name for p in (home / 'backups').glob('*')} if (home / 'backups').exists() else set()
                core.atomic_bytes = failing
                try:
                    core.install(home, action, claude_projects=[project], native_review_confirmed=True)
                    failed = False
                except OSError:
                    failed = True
                finally:
                    core.atomic_bytes = real
                if not failed:
                    break  # this action has fewer live writes than point
                journal = [p for p in (home / 'backups').glob('*') if p.name not in known and (p / 'restore.json').exists()]
                touched = fixture_state(box) != start
                restored_ok = None
                if journal:
                    core.restore(journal[0], home, claude_projects=[project])
                    restored_ok = fixture_state(box) == start
                rows.append({'action': action, 'failedLiveWrite': point, 'writeLanded': landed, 'stateTouched': touched,
                             'journals': len(journal), 'restoredToStart': restored_ok})
    report['faultInjection'] = rows
    checks['F-fault-matrix-has-rows'] = len(rows) > 0
    checks['F-every-failure-restored'] = bool(rows) and all(r['restoredToStart'] is True and r['journals'] == 1 for r in rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--evidence-dir', required=True, type=Path)
    args = parser.parse_args(argv)

    sys.path.insert(0, str(ROOT / 'src'))
    from dune_hooks import core  # the Core under test, imported from this checkout

    user = Path(os.environ.get('USERPROFILE', str(Path.home())))
    live_home = user / '.dune-hooks'
    agent_files = {'claude/settings.json': user / '.claude' / 'settings.json',
                   'claude/settings.local.json': user / '.claude' / 'settings.local.json',
                   'codex/hooks.json': user / '.codex' / 'hooks.json'}
    report = {'schema': SCHEMA, 'generatedUtc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'coreSha256': digest_file(ROOT / 'src' / 'dune_hooks' / 'core.py'),
              'liveScopeDescribed': 'full Dune home tree and the global agent hook files (read-only hashes)'}
    checks = {}
    base = Path(tempfile.mkdtemp(prefix='dune-rehearsal-')).resolve()
    if base == live_home.resolve() or live_home.resolve() in base.parents or base in live_home.resolve().parents:
        raise SystemExit('refusing: rehearsal base overlaps the live Dune home')
    keep_base = False
    try:
        live_before = live_scope(live_home, agent_files)
        # Sensitivity control: a write under a simulated live root must be reported by the same measurement.
        sim = base / 'sim-live'
        sim.mkdir()
        (sim / 'approvals.json').write_text('{}', encoding='utf-8')
        sim_before = measure(sim)
        (sim / 'approvals.json').write_text('{"changed": true}', encoding='utf-8')
        (sim / 'deploy-lease.json').write_text('{"holder": "x"}', encoding='utf-8')
        checks['live-sensitivity-control'] = measure(sim) != sim_before
        previous_git = core.GIT_EXECUTABLE
        try:
            core.GIT_EXECUTABLE = resolve_git()
            run_stages(core, base / 'stages', report, checks)
            run_upgrade(core, ROOT, base, report, checks, agent_home_note=None)
            run_fault_matrix(core, ROOT, base, report, checks)
        except Exception:
            report['error'] = traceback.format_exc()
            checks['scenarios-completed'] = False
            keep_base = True
        finally:
            core.GIT_EXECUTABLE = previous_git
        live_after = live_scope(live_home, agent_files)
        checks['live-scope-unchanged'] = live_before == live_after
        report['liveScope'] = {'unchanged': live_before == live_after, 'entriesMeasured': len(live_before),
                               'changed': sorted(k for k in set(live_before) | set(live_after) if live_before.get(k) != live_after.get(k))}
    finally:
        report['checks'] = checks
        report['passed'] = bool(checks) and all(v is True for v in checks.values()) and 'error' not in report
        report['fixtureBase'] = str(base) if keep_base else 'temporary, removed after the run'
        args.evidence_dir.mkdir(parents=True, exist_ok=True)
        (args.evidence_dir / 'rehearsal.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
        if keep_base or not report['passed']:
            keep_base = True
            print(f'evidence kept: {base}', file=sys.stderr)
        else:
            shutil.rmtree(base, ignore_errors=True)
    print(json.dumps({'passed': report['passed'], 'checks': checks}, indent=2, ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
