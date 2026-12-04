"""Prepare isolated native-hook acceptance inputs; never launch agent runtimes.

This development tool reuses the unchanged portable core. Prepared files and
fixture checker invocations are not evidence of native lifecycle execution.
"""
import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('dune_lab_core', ROOT / 'src/dune_hooks/core.py')
CORE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CORE)

CHECKER = '''"""Read-only fixture checker; not an agent runtime or native event probe."""
import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--agent', choices=['codex', 'claude'], required=True)
parser.parse_args()
value = json.loads((Path(__file__).parent / 'verdict.json').read_text(encoding='utf-8'))
if value not in ('allow', 'block'):
    raise ValueError('Fixture verdict must be allow or block')
print(json.dumps({} if value == 'allow' else
                 {'decision': 'block', 'reason': 'Native acceptance fixture remains blocked.'}))
'''

SETTINGS = ('codex/hooks.json', 'claude/settings.json', 'codex/config.toml',
            'claude/settings.local.json', 'common/approvals.json')


def settings_state(lab):
    """Record bytes/absence only; do not interpret vendor trust as proof."""
    return {name: CORE.fingerprint(CORE.snapshot(lab / name)) for name in SETTINGS}


def prepare(directory):
    lab = CORE.safe_path(directory)
    if lab.exists() or not lab.parent.is_dir():
        raise ValueError('Supply a fresh lab directory under an existing parent; nothing is removed')
    git = shutil.which('git')
    if not git:
        raise ValueError('Git executable is required')
    lab.mkdir()  # Exclusive creation: never adopt or overwrite existing settings.
    project = lab / 'project'
    project.mkdir()
    # One foreground native process; retain stdout, stderr and completion status.
    completed, exit_code = False, None
    try:
        result = subprocess.run([git, '-C', str(project), 'init'], capture_output=True,
                                text=True, encoding='utf-8', timeout=15)
        completed, exit_code = True, result.returncode
        CORE.atomic_bytes(lab / 'git-init.stdout.log', result.stdout.encode('utf-8'))
        CORE.atomic_bytes(lab / 'git-init.stderr.log', result.stderr.encode('utf-8'))
        if exit_code:
            raise ValueError('Fixture Git initialization failed; preserve this directory')
    except subprocess.TimeoutExpired as error:
        def text(value):
            return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else value or ''
        CORE.atomic_bytes(lab / 'git-init.stdout.log', text(error.stdout).encode('utf-8'))
        CORE.atomic_bytes(lab / 'git-init.stderr.log', (text(error.stderr) + '\n' + str(error)).encode('utf-8'))
        raise
    finally:
        CORE.save(lab / 'git-init.result.json', {'completed': completed, 'exitCode': exit_code,
                                                'executable': git})
    CORE.atomic_bytes(project / 'checker.py', CHECKER.encode('utf-8'))
    CORE.atomic_bytes(project / 'AGENTS.md', b'Isolated acceptance fixture. No deployment or model runtime authorization.\n')
    CORE.save(project / 'verdict.json', 'block')
    CORE.save(project / '.dune-hook.json', {'schemaVersion': 1, 'checker': 'checker.py',
                                           'timeout': 5, 'guidance': ['AGENTS.md']})
    before = settings_state(lab)
    installation = CORE.install(lab / 'common', 'install', lab / 'codex', lab / 'claude')
    state = CORE.read_json(lab / 'common/installation.json')
    core = Path(state['agents']['codex']['core'])
    pinned = {p.relative_to(lab).as_posix(): CORE.digest(p.read_bytes())
              for p in [core, project / 'checker.py', project / '.dune-hook.json', project / 'AGENTS.md']}
    manifest = {'schemaVersion': 1, 'preparedAt': datetime.now(timezone.utc).isoformat(),
                'coreVersion': CORE.VERSION, 'coreSha256': CORE.digest(core.read_bytes()),
                'core': core.relative_to(lab).as_posix(), 'pinnedFiles': pinned,
                'settingsBeforeInstall': before, 'settingsAfterInstall': settings_state(lab),
                'installationBackup': Path(installation['backup']).relative_to(lab).as_posix(),
                'nativeLifecycle': 'unverified', 'runtimeLaunchedByPreparer': False}
    CORE.save(lab / 'lab.json', manifest)
    return inspect(lab)


def inspect(directory):
    lab = CORE.safe_path(directory)
    manifest = CORE.read_json(lab / 'lab.json')
    if (not isinstance(manifest, dict) or type(manifest.get('schemaVersion')) is not int
            or manifest['schemaVersion'] != 1 or manifest.get('coreVersion') != CORE.VERSION
            or not isinstance(manifest.get('pinnedFiles'), dict)):
        raise ValueError('Invalid lab manifest')
    core = CORE.project_file(lab, manifest['core'])
    sha = manifest['coreSha256']
    if (not isinstance(sha, str) or core != lab / 'common/releases' / sha / 'core.py'
            or CORE.digest(core.read_bytes()) != sha):
        raise ValueError('Lab core pin mismatch')
    expected = {manifest['core'], 'project/checker.py', 'project/.dune-hook.json', 'project/AGENTS.md'}
    if set(manifest['pinnedFiles']) != expected:
        raise ValueError('Lab must pin the exact core, checker, adapter and guidance files')
    for name, value in manifest['pinnedFiles'].items():
        path = CORE.project_file(lab, name)
        if CORE.digest(path.read_bytes()) != value:
            raise ValueError('Lab input changed: ' + name)
    baseline = manifest['settingsAfterInstall']
    if not isinstance(baseline, dict) or set(baseline) != set(SETTINGS):
        raise ValueError('Invalid lab settings baseline')
    current = settings_state(lab)
    changes = [name for name in SETTINGS if current[name] != baseline[name]]
    diagnostics = CORE.diagnose(lab / 'common', lab / 'codex', lab / 'claude')
    project = lab / 'project'
    proof = CORE.adapter(project)[3]
    approvals = {agent: CORE.approved(lab / 'common', project, agent, proof) for agent in CORE.AGENTS}
    return {'lab': str(lab), 'coreVersion': manifest['coreVersion'], 'coreSha256': sha,
            'pinnedInputsIntact': True, 'settingsChangedSincePreparation': changes,
            'definitions': diagnostics['agents'], 'nativeLifecycle': 'unverified',
            'requiredAuthorization': ['agent Runtime launch', 'normal native trust confirmation'],
            'duneApprovalRequired': not all(approvals.values()), 'duneApprovals': approvals,
            'nativeTrust': diagnostics['nativeTrust'],
            'note': 'Fixture/contract proof only; no native event or runtime execution is attested.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'inspect'])
    parser.add_argument('--directory', required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        response = prepare(args.directory) if args.action == 'prepare' else inspect(args.directory)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(json.dumps({'error': str(error), 'nativeLifecycle': 'unverified'}, ensure_ascii=False))
        return 1
    print(json.dumps(response, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    raise SystemExit(main())
