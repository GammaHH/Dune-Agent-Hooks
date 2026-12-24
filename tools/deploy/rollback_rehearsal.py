#!/usr/bin/env python3
"""Isolated install / failure / rollback rehearsal for the Dune Core.

Everything runs under a fresh temporary directory. The live Dune home (%USERPROFILE%\\.dune-hooks),
live Claude settings and any real project are never opened for writing. The guard below refuses to
run if the temporary base resolves inside the live home.

Stages (state hashes are taken over the live-state files, excluding backups/ journals):
  S0  empty fixture
  A   install                      -> S1
  B   remove                       -> S2
  C   restore(remove backup)       -> must equal S1 (state is installed again)
  D   remove from S1 with an injected fault after the first live write (expected to fail)
  E   restore(journal of the failed attempt) -> must equal S1, the state before the attempt

Writes rehearsal.json to --evidence-dir. Exit 0 only when every comparison holds.
"""
import argparse
import datetime
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def live_state(base):
    """Hashes of everything except backup journals and the git metadata of the fixture project."""
    out = {}
    for p in sorted(base.rglob('*')):
        if not p.is_file() or '.git' in p.parts or 'backups' in p.parts:
            continue
        out[p.relative_to(base).as_posix()] = sha256_file(p)
    return out


def state_digest(state):
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode('utf-8')).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--evidence-dir', required=True, type=Path)
    args = parser.parse_args(argv)

    sys.path.insert(0, str(ROOT / 'src'))
    from dune_hooks import core  # the Core under test, imported from the checkout

    live = Path(os.environ.get('USERPROFILE', str(Path.home()))) / '.dune-hooks'
    base = Path(tempfile.mkdtemp(prefix='dune-rehearsal-')).resolve()
    if base == live.resolve() or live.resolve() in base.parents or base in live.resolve().parents:
        raise SystemExit('refusing: rehearsal base overlaps the live Dune home')
    home, claude_home, project = base / 'home', base / 'claude', base / 'project'
    for d in (home, claude_home, project):
        d.mkdir(parents=True)

    def git(*a):
        return subprocess.run(['git', '-C', str(project), *a], check=True, capture_output=True, text=True)
    git('init', '-q', '-b', 'main')
    (project / '.gitignore').write_text('.claude/settings.local.json\n', encoding='utf-8')
    (project / 'README.md').write_text('fixture\n', encoding='utf-8')
    git('add', '-A')
    git('-c', 'user.name=rehearsal', '-c', 'user.email=rehearsal@example.invalid', 'commit', '-q', '-m', 'fixture')

    stages, checks = [], {}

    def record(name, extra=None):
        state = live_state(base)
        stages.append({'stage': name, 'stateDigest': state_digest(state), 'files': state, **(extra or {})})
        return state

    def install(action):
        return core.install(home, action, claude_home=claude_home, claude_projects=[project],
                            native_review_confirmed=True)

    def backups():
        return sorted(glob.glob(str(home / 'backups' / '*')))

    def live_fingerprint():
        """Read-only fingerprint of the live home's manifest (existence and SHA-256 only)."""
        manifest = live / 'installation.json'
        return {'exists': manifest.exists(),
                'sha256': sha256_file(manifest) if manifest.is_file() else None,
                'releases': sorted(p.name for p in (live / 'releases').glob('*')) if (live / 'releases').is_dir() else None}

    live_before = live_fingerprint()
    s0 = record('S0-empty')
    a = install('install')
    s1 = record('A-install', {'result': {k: a[k] for k in ('changed', 'action', 'trustReviewRequired') if k in a}})
    checks['A-install-created-state'] = s1 != s0

    b = install('remove')
    s2 = record('B-remove', {'result': {k: b[k] for k in ('changed', 'action') if k in b}})
    checks['B-remove-changed-state'] = s2 != s1

    core.restore(Path(b['backup']), home, claude_home=claude_home, claude_projects=[project])
    s3 = record('C-restore-remove')
    checks['C-restore-equals-S1'] = s3 == s1

    # D: fault injection on the first LIVE write (outside backups/), i.e. after the journal exists.
    # Faults before the journal (backup-only writes) leave no journal, so they are recorded separately.
    original_atomic = core.atomic_bytes
    calls = {'writes': 0, 'live': 0}

    def failing_atomic(path, data, *rest, **kw):
        calls['writes'] += 1
        if 'backups' not in Path(path).parts:
            calls['live'] += 1
            if calls['live'] == 1:
                original_atomic(path, data, *rest, **kw)  # the partial change really lands
                raise OSError('rehearsal: injected failure after first live write')
        return original_atomic(path, data, *rest, **kw)

    before_backups = set(backups())
    core.atomic_bytes = failing_atomic
    failure = None
    try:
        install('remove')
    except Exception as error:  # the fault is expected here
        failure = {'type': type(error).__name__, 'message': str(error)}
    finally:
        core.atomic_bytes = original_atomic
    s4_fail = record('D-failed-remove', {'failure': failure, 'writes': calls['writes'], 'liveWrites': calls['live']})
    checks['D-fault-was-injected'] = failure is not None
    checks['D-failure-changed-live-state'] = s4_fail != s3  # the attempt starts from S1 after stage C

    new_backups = sorted(set(backups()) - before_backups)
    journaled = [b for b in new_backups if (Path(b) / 'restore.json').exists()]
    checks['D-failed-attempt-has-journal'] = bool(journaled)
    if journaled:
        core.restore(Path(journaled[-1]), home, claude_home=claude_home, claude_projects=[project])
        s5 = record('E-restore-failed-attempt')
        checks['E-restore-equals-state-before-attempt'] = s5 == s3
    else:
        checks['E-restore-equals-state-before-attempt'] = None  # no journal: restore is refused by design; see evidence

    live_after = live_fingerprint()
    checks['live-home-unchanged'] = live_before == live_after
    report = {
        'schema': 'dune-rollback-rehearsal/2',
        'generatedUtc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'coreSha256': sha256_file(ROOT / 'src' / 'dune_hooks' / 'core.py'),
        'liveHomeBefore': live_before,
        'liveHomeAfter': live_after,
        'liveHomeTouched': live_before != live_after,
        'fixtureBase': 'temporary, removed after the run',
        'stages': stages,
        'checks': checks,
        # None (no journal to restore) is a reported outcome, not a pass; only True values count as passing.
        'passed': all(v is True for v in checks.values()),
    }
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    (args.evidence_dir / 'rehearsal.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    shutil.rmtree(base, ignore_errors=True)
    print(json.dumps({'passed': report['passed'], 'checks': checks}, indent=2))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
