"""Shared Dune core, derived from verified v1 seed; see docs/migration.md."""
import argparse
import copy
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import tomllib

VERSION = '0.1.0'
EVENTS = ('Stop', 'SubagentStop')
AGENTS = ('codex', 'claude')


def digest(content):
    return hashlib.sha256(content).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')


def strict_json(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate JSON key: ' + key)
            result[key] = value
        return result
    def invalid(value):
        raise ValueError('Non-finite JSON number: ' + value)
    return json.loads(text, object_pairs_hook=pairs, parse_constant=invalid)


def read_json(path, default=None):
    return strict_json(path.read_text(encoding='utf-8-sig')) if path.exists() else default


def safe_path(path):
    path = Path(os.path.abspath(path))
    for part in (path, *path.parents):
        reparse = part.exists() and bool(getattr(part.lstat(), 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0))
        if part.is_symlink() or reparse:
            raise ValueError('Symlink/junction path refused: ' + str(part))
    return path


def atomic_bytes(path, content):
    path = safe_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save(path, value):
    atomic_bytes(path, encode(value))


def snapshot(path):
    path = safe_path(path)
    return path.read_bytes() if path.exists() else None


def fingerprint(content):
    return digest(content) if content is not None else None


@contextmanager
def locked(home):
    home = safe_path(home)
    home.mkdir(parents=True, exist_ok=True)
    lock = home / 'operation.lock'
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.close(fd)
        yield
    finally:
        lock.unlink()


def transaction(home, changes, expected=None):
    """Seed backups strengthened into write-ahead, content-checked recovery."""
    for pending in (home / 'backups').glob('*/restore.json'):
        if read_json(pending).get('phase') == 'prepared':
            raise ValueError('Recover interrupted transaction before writing: ' + str(pending.parent))
    changes = [(safe_path(p), snapshot(p), data) for p, data in changes]
    if expected is not None and any(before != expected[path] for path, before, _ in changes):
        raise ValueError('Concurrent edit before transaction; no changes written')
    changes = [(p, before, after) for p, before, after in changes if before != after]
    if not changes:
        return {'changed': False, 'backup': None}
    if len({p for p, _, _ in changes}) != len(changes):
        raise ValueError('Duplicate transaction targets')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    directory = safe_path(home / 'backups' / stamp)
    directory.mkdir(parents=True)
    entries = []
    for index, (path, before, after) in enumerate(changes):
        name = str(index) + '.bin'
        if before is not None:
            atomic_bytes(directory / name, before)
        entries.append({'path': str(path), 'backup': name,
                        'before': fingerprint(before), 'after': fingerprint(after)})
    journal = {'schemaVersion': 1, 'home': str(home), 'phase': 'prepared', 'files': entries}
    save(directory / 'restore.json', journal)
    for path, before, after in changes:
        if snapshot(path) != before:
            raise ValueError('Concurrent edit; recover transaction: ' + str(directory))
        if after is None:
            path.unlink()
        else:
            atomic_bytes(path, after)
    journal['phase'] = 'complete'
    save(directory / 'restore.json', journal)
    return {'changed': True, 'backup': str(directory)}


def project_root(cwd):
    result = subprocess.run(['git', '-C', str(cwd), 'rev-parse', '--show-toplevel'],
                            capture_output=True, text=True, encoding='utf-8', timeout=5)
    return Path(result.stdout.strip()).resolve() if result.returncode == 0 else None


def trusted(root, home):
    config = home / 'config.toml'
    data = tomllib.loads(config.read_text(encoding='utf-8-sig')) if config.exists() else {}
    if not isinstance(data.get('projects', {}), dict):
        raise ValueError('Invalid Codex projects trust table')
    return any(Path(name).resolve() == root and isinstance(value, dict)
               and value.get('trust_level') == 'trusted'
               for name, value in data.get('projects', {}).items())


def project_file(root, name):
    if not isinstance(name, str) or not name or '\x00' in name:
        raise ValueError('Expected a project-relative filename')
    relative = Path(name)
    windows = PureWindowsPath(name)
    path = (root / relative).resolve()
    if (relative.is_absolute() or windows.drive or windows.root or
            '..' in relative.parts or '..' in windows.parts or
            not path.is_relative_to(root) or not path.is_file()):
        raise ValueError('Expected an existing project-relative file: ' + name)
    return path


def adapter(root):
    config_path = project_file(root, '.dune-hook.json')
    config = read_json(config_path)
    if not isinstance(config, dict) or type(config.get('schemaVersion')) is not int or config['schemaVersion'] != 1:
        raise ValueError('Unsupported Dune project adapter schema')
    if set(config) - {'schemaVersion', 'checker', 'timeout', 'guidance'}:
        raise ValueError('Unknown Dune adapter fields')
    checker = project_file(root, config.get('checker'))
    timeout = config.get('timeout', 45)
    if type(timeout) is not int or not 1 <= timeout <= 50:
        raise ValueError('Dune timeout must be between 1 and 50 seconds')
    names = config.get('guidance', [])
    if not isinstance(names, list) or any(not isinstance(n, str) for n in names) or len(names) != len(set(names)):
        raise ValueError('Guidance must be a list of unique filenames')
    guidance = [project_file(root, name) for name in names]
    proof = {str(path.relative_to(root)): digest(path.read_bytes())
             for path in [config_path, checker, *guidance]}
    return checker, timeout, guidance, proof


def approval_key(root, agent):
    if agent not in AGENTS:
        raise ValueError('Unknown agent')
    return agent + ':' + str(root)


def approve(home, project, agent, adapter_sha, checker_sha):
    root = project_root(project)
    if root is None or root != Path(project).resolve():
        raise ValueError('Approval requires the exact Git/worktree root')
    checker, _, _, proof = adapter(root)
    if proof['.dune-hook.json'] != adapter_sha or digest(checker.read_bytes()) != checker_sha:
        raise ValueError('Review hashes do not match adapter/checker')
    with locked(home):
        path = home / 'approvals.json'
        before = snapshot(path)
        value = read_json(path, {})
        if not isinstance(value, dict):
            raise ValueError('Invalid approvals database')
        value[approval_key(root, agent)] = proof
        result = transaction(home, [(path, encode(value))], {path: before})
    return {**result, 'project': str(root), 'agent': agent, 'scope': 'project execution', 'proof': proof}


def approved(home, root, agent, proof):
    value = read_json(home / 'approvals.json', {})
    return isinstance(value, dict) and value.get(approval_key(root, agent)) == proof


def validate_response(response):
    if not isinstance(response, dict):
        raise ValueError('Checker must return one JSON object')
    allowed = {'decision', 'reason', 'continue', 'stopReason', 'systemMessage', 'suppressOutput'}
    if set(response) - allowed:
        raise ValueError('Unknown checker JSON contract fields')
    for name in ('reason', 'stopReason', 'systemMessage'):
        if name in response and not isinstance(response[name], str):
            raise ValueError('Invalid checker string field: ' + name)
    for name in ('continue', 'suppressOutput'):
        if name in response and type(response[name]) is not bool:
            raise ValueError('Invalid checker boolean field: ' + name)
    if 'decision' in response and response['decision'] != 'block':
        raise ValueError('Stop checker decision must be block or omitted')
    if response.get('decision') == 'block' and not response.get('reason', '').strip():
        raise ValueError('Blocking checker requires a nonempty reason')
    if 'reason' in response and 'decision' not in response:
        raise ValueError('Checker reason requires decision')
    return response


def incomplete(message):
    return {'continue': False, 'stopReason': message,
            'systemMessage': 'Dune acceptance is incomplete; inspect diagnostics or interrupt manually.'}


def dispatch(payload, home, agent='codex', codex_home=None):
    if not isinstance(payload, dict):
        raise ValueError('Hook payload must be an object')
    event = payload.get('hook_event_name')
    if event == 'Interrupt':
        return {}
    if event not in EVENTS:
        raise ValueError('Unsupported or missing hook event')
    if not isinstance(payload.get('cwd'), str) or not Path(payload['cwd']).is_absolute():
        raise ValueError('Hook cwd must be an absolute path')
    if 'stop_hook_active' in payload and type(payload['stop_hook_active']) is not bool:
        raise ValueError('stop_hook_active must be boolean')
    root = project_root(payload['cwd'])
    if root is None:
        return {}
    config_path = root / '.dune-hook.json'
    if not config_path.exists() and not config_path.is_symlink():
        return {}
    checker, timeout, guidance, proof = adapter(root)
    if agent == 'codex' and not trusted(root, codex_home or home):
        return incomplete('Dune project adapter requires normal Codex project trust review.')
    if not approved(home, root, agent, proof):
        return incomplete('Dune project execution requires explicit adapter approval for ' + agent + '.')
    # Global ownership is unconditional: declarations prove neither trust nor execution.
    result = subprocess.run([sys.executable, '-X', 'utf8', str(checker), '--agent', agent],
                            cwd=root, capture_output=True, text=True, encoding='utf-8', timeout=timeout)
    if result.stderr:
        print(result.stderr, file=sys.stderr, end='')
    if result.returncode:
        raise ValueError('Dune checker exited nonzero: ' + str(result.returncode))
    response = validate_response(strict_json(result.stdout))
    if adapter(root)[3] != proof:
        raise ValueError('Project adapter/checker changed during validation')
    if response.get('decision') == 'block':
        if guidance:
            response['reason'] += '\nAcceptance guidance: ' + ', '.join(map(str, guidance))
        if payload.get('stop_hook_active'):
            return incomplete(response['reason'] + '\nDune remains blocked after continuation.')
    return response


def settings(value):
    if not isinstance(value, dict) or not isinstance(value.get('hooks', {}), dict):
        raise ValueError('Hook settings must contain an object of events')
    for entries in value.get('hooks', {}).values():
        if not isinstance(entries, list):
            raise ValueError('Hook event must be a list')
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get('hooks'), list):
                raise ValueError('Hook group must contain a hooks list')
            if any(not isinstance(h, dict) for h in entry['hooks']):
                raise ValueError('Hook handlers must be objects')
    return value


def remove_handlers(config, predicate):
    config = copy.deepcopy(settings(config))
    for event in EVENTS:
        if event not in config.get('hooks', {}):
            continue
        kept = []
        for entry in config['hooks'][event]:
            handlers = [h for h in entry['hooks'] if not predicate(h)]
            if handlers or not entry['hooks']:
                kept.append({**entry, 'hooks': handlers})
        config['hooks'][event] = kept
    return config


def legacy(handler):
    command = handler.get('command', '')
    return (isinstance(command, str) and 'dune-comments.py' in command
            and "'--agent','codex'" in command and "'git','rev-parse','--show-toplevel'" in command)


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def handler(core, home, codex_home, agent):
    if agent not in AGENTS:
        raise ValueError('Unknown agent')
    args = ['-I', '-X', 'utf8', str(core), 'run', '--home', str(home),
            '--agent', agent, '--core-sha', digest(Path(__file__).read_bytes())]
    if agent == 'codex':
        args += ['--codex-home', str(codex_home)]
        return {'type': 'command', 'command': shlex.join([sys.executable, *args]),
                'commandWindows': '& ' + ' '.join(ps_quote(a) for a in [sys.executable, *args]), 'timeout': 60}
    return {'type': 'command', 'command': sys.executable, 'args': args, 'timeout': 60, 'onFailure': 'block'}


def local_settings(root):
    return safe_path(Path(root) / '.claude/settings.local.json')


def local_root(project, action):
    """Exact checkout/worktree root for a per-machine Claude registration."""
    root = safe_path(project).resolve()
    if action == 'remove' and not root.exists():
        return root
    if project_root(root) != root:
        raise ValueError('Local scope requires the exact Git/worktree root: ' + str(root))
    if action != 'remove':
        # Tracked files report as not ignored; machine-absolute paths must stay uncommitted.
        ignored = subprocess.run(['git', '-c', 'core.fsmonitor=false', '-C', str(root), 'check-ignore', '-q',
                                  '.claude/settings.local.json'], capture_output=True, timeout=5)
        if ignored.returncode:
            raise ValueError('.claude/settings.local.json must be untracked and Git-ignored: ' + str(root))
    return root


def targets(home, codex_home=None, claude_home=None, projects=(), claude_projects=()):
    result = {safe_path(home / 'installation.json'), safe_path(home / 'approvals.json')}
    for path, name in ((codex_home, 'hooks.json'), (claude_home, 'settings.json')):
        if path is not None:
            result.add(safe_path(path / name))
    for project in projects:
        result.add(safe_path(Path(project) / '.codex/hooks.json'))
    for project in claude_projects:
        result.add(local_settings(Path(project).resolve()))
    return result


def permitted_target(path, home, allowed):
    path = safe_path(path)
    relative = path.relative_to(home) if path.is_relative_to(home) else None
    release = (relative is not None and len(relative.parts) == 3 and relative.parts[0] == 'releases'
               and re.fullmatch('[0-9a-f]{64}', relative.parts[1]) and relative.parts[2] == 'core.py')
    if path not in allowed and not release:
        raise ValueError('Target outside explicit operation scope: ' + str(path))
    return path


def restore(directory, home, codex_home=None, claude_home=None, projects=(), claude_projects=()):
    home = safe_path(home)
    directory = safe_path(directory)
    if directory.parent != home / 'backups':
        raise ValueError('Backup must be directly inside this home/backups')
    with locked(home):
        journal = read_json(directory / 'restore.json')
        if (not isinstance(journal, dict) or journal.get('schemaVersion') != 1 or journal.get('home') != str(home)
                or journal.get('phase') not in ('prepared', 'complete', 'restored') or not isinstance(journal.get('files'), list)):
            raise ValueError('Invalid restore journal')
        changes = []
        allowed = targets(home, codex_home, claude_home, projects, claude_projects)
        for index, entry in enumerate(journal['files']):
            path = permitted_target(Path(entry['path']), home, allowed)
            if entry['backup'] != str(index) + '.bin':
                raise ValueError('Invalid backup filename')
            before = snapshot(directory / entry['backup']) if entry['before'] is not None else None
            if fingerprint(before) != entry['before']:
                raise ValueError('Backup content hash mismatch')
            if fingerprint(snapshot(path)) not in (entry['before'], entry['after']):
                raise ValueError('Independent edit; rollback refused: ' + str(path))
            changes.append((path, before, entry))
        if len({p for p, _, _ in changes}) != len(changes):
            raise ValueError('Duplicate restore targets')
        for path, before, entry in reversed(changes):
            if fingerprint(snapshot(path)) not in (entry['before'], entry['after']):
                raise ValueError('Concurrent edit during rollback: ' + str(path))
            if before is None:
                if path.exists():
                    path.unlink()
            else:
                atomic_bytes(path, before)
        journal['phase'] = 'restored'
        save(directory / 'restore.json', journal)
    return {'restored': str(directory)}


def install(home, action, codex_home=None, claude_home=None, projects=(), legacy_hashes=(), native_review_confirmed=False, claude_projects=()):
    if action not in ('install', 'update', 'remove'):
        raise ValueError('Invalid installation action')
    home = safe_path(home)
    homes = {a: safe_path(p) for a, p in [('codex', codex_home), ('claude', claude_home)] if p is not None}
    if not homes and not claude_projects:
        raise ValueError('Supply at least one explicit agent home or Claude project')
    roots = list(dict.fromkeys(local_root(p, action) for p in claude_projects))
    with locked(home):
        state_file = home / 'installation.json'
        expected_bytes = {state_file: snapshot(state_file)}
        state = read_json(state_file, {'schemaVersion': 1, 'agents': {}})
        if not isinstance(state, dict) or state.get('schemaVersion') != 1 or not isinstance(state.get('agents'), dict):
            raise ValueError('Invalid installation manifest')
        original = copy.deepcopy(state)
        local = state.get('claudeProjects', {})
        if not isinstance(local, dict):
            raise ValueError('Invalid installation manifest')
        changes = []
        content = Path(__file__).read_bytes()
        core = home / 'releases' / digest(content) / 'core.py'
        expected_bytes[core] = snapshot(core)
        if core.exists() and snapshot(core) != content:
            raise ValueError('Immutable core modified; investigate before update')
        if action != 'remove':
            changes.append((core, content))
        if projects:
            previous_codex = original['agents'].get('codex')
            if (codex_home is None or not previous_codex
                    or previous_codex['handler'] != handler(core, home, homes.get('codex'), 'codex')):
                raise ValueError('Update and re-review global definitions before a separate legacy migration')
        scopes = [(agent, agent_home / ('hooks.json' if agent == 'codex' else 'settings.json'), state['agents'], agent)
                  for agent, agent_home in homes.items()]
        scopes += [('claude', local_settings(root), local, str(root)) for root in roots]
        if len({path for _, path, _, _ in scopes}) != len(scopes):
            raise ValueError('Duplicate registration targets')
        for agent, path, store, key in scopes:
            expected_bytes[path] = snapshot(path)
            config = settings(read_json(path, {}))
            if projects and agent == 'codex' and config.get('disableAllHooks'):
                raise ValueError('Global hooks are disabled; legacy migration refused')
            previous = store.get(key)
            if action == 'remove' and store is local and not Path(key).exists():
                store.pop(key, None)  # Deleted worktree: only the manifest entry remains.
                continue
            if previous:
                if previous['path'] != str(path):
                    raise ValueError('Agent home differs from installation manifest')
                for event in EVENTS:
                    current = config.get('hooks', {}).get(event, [])
                    expected = previous['handler']
                    if not any(h == expected for group in current for h in group['hooks']):
                        raise ValueError('Owned hook missing/modified; preserve edits and inspect native /hooks')
                    for group in current:
                        if any(h == expected for h in group['hooks']) and set(group) != {'hooks'}:
                            raise ValueError('Owned hook group modified; explicit review required')
                config = remove_handlers(config, lambda h: h == previous['handler'])
            if action == 'remove':
                store.pop(key, None)
            else:
                new_handler = handler(core, home, homes.get('codex'), agent)
                if previous is None and any(h == new_handler for e in EVENTS
                                           for g in config.get('hooks', {}).get(e, []) for h in g['hooks']):
                    raise ValueError('Unowned identical Dune definition; restore the manifest or review manually')
                for event in EVENTS:
                    config.setdefault('hooks', {}).setdefault(event, []).append({'hooks': [new_handler]})
                store[key] = {'path': str(path), 'handler': new_handler, 'core': str(core)}
            if previous or action != 'remove':
                changes.append((path, encode(config)))
        if local:
            state['claudeProjects'] = local
        else:
            state.pop('claudeProjects', None)
        wanted, matched = set(legacy_hashes), set()
        if projects and (not native_review_confirmed or 'codex' not in original['agents']):
            raise ValueError('Install first, review native /hooks, then explicitly confirm native review before migration')
        if projects and (action == 'remove' or not wanted):
            raise ValueError('Migration requires install/update and explicit legacy handler hashes')
        for project in projects:
            root = project_root(project)
            if root is None or root != Path(project).resolve():
                raise ValueError('Migration requires exact project root')
            adapter(root)
            if not trusted(root, codex_home or home) or not approved(home, root, 'codex', adapter(root)[3]):
                raise ValueError('Migration requires native project trust and current Dune approval')
            path = root / '.codex/hooks.json'
            expected_bytes[path] = snapshot(path)
            config = settings(read_json(path, {}))
            def selected(h):
                sha = digest(encode(h))
                yes = legacy(h) and sha in wanted
                if yes:
                    matched.add(sha)
                return yes
            changes.append((path, encode(remove_handlers(config, selected))))
        if matched != wanted:
            raise ValueError('Every legacy hash must match an exact known legacy handler')
        if state != original:
            changes.append((state_file, encode(state)))
        result = transaction(home, changes, expected_bytes)
    return {**result, 'action': action, 'trustReviewRequired': action != 'remove',
            'ownership': 'global checker never yields to legacy declarations'}


def registered(home):
    """Every scope recorded in the manifest, for an explicit --registered operation."""
    state = read_json(home / 'installation.json', {'agents': {}})
    if (not isinstance(state, dict) or not isinstance(state.get('agents'), dict)
            or not isinstance(state.get('claudeProjects', {}), dict)):
        raise ValueError('Invalid installation manifest')
    homes = {agent: safe_path(entry['path']).parent for agent, entry in state['agents'].items() if agent in AGENTS}
    return homes.get('codex'), homes.get('claude'), [Path(root) for root in state.get('claudeProjects', {})]


def governance(home, root, agent):
    """Read-only adapter/approval state of one exact root; never runs the checker."""
    try:
        if not root.is_dir() or project_root(root) != root:
            return {'adapter': 'unavailable', 'approval': 'unavailable'}
        config = root / '.dune-hook.json'
        if not config.exists() and not config.is_symlink():
            return {'adapter': 'absent', 'approval': 'not-applicable'}
        proof = adapter(root)[3]
        recorded = read_json(home / 'approvals.json', {}).get(approval_key(root, agent))
        return {'adapter': 'valid', 'approval': 'missing' if recorded is None
                else 'current' if recorded == proof else 'stale'}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        return {'adapter': 'invalid', 'approval': 'unavailable', 'error': str(error)}


def diagnose(home, codex_home=None, claude_home=None, project=None, claude_projects=()):
    state = read_json(home / 'installation.json', {'agents': {}})
    if not isinstance(state, dict) or not isinstance(state.get('agents'), dict):
        raise ValueError('Invalid installation manifest')
    result = {'version': VERSION, 'agents': {},
              'nativeTrust': 'Inspect native /hooks; Dune cannot attest native enabled/trusted status.',
              'ownership': 'global; legacy declarations never suppress validation',
              'acceptance': 'incomplete until native lifecycle observed'}
    overview = codex_home is None and claude_home is None and project is None and not claude_projects
    if overview:
        codex_home, claude_home, claude_projects = registered(home)
        result['home'] = str(home)
        result['currentCoreSha256'] = digest(Path(__file__).read_bytes())

    def inspect(path, installed):
        config = settings(read_json(path, {}))
        counts = {event: sum(h == installed['handler'] for g in config.get('hooks', {}).get(event, []) for h in g['hooks'])
                  if installed else 0 for event in EVENTS}
        core_ok = bool(installed and Path(installed['core']).is_file()
                       and digest(Path(installed['core']).read_bytes()) == Path(installed['core']).parent.name)
        return {'registrations': counts, 'coreHashValid': core_ok,
                'updateAvailable': bool(installed) and Path(installed['core']).parent.name != digest(Path(__file__).read_bytes()),
                'disableAllHooks': config.get('disableAllHooks', False),
                'definitionsIntact': core_ok and all(n == 1 for n in counts.values())}

    for agent, agent_home in [('codex', codex_home), ('claude', claude_home)]:
        if agent_home is not None:
            path = agent_home / ('hooks.json' if agent == 'codex' else 'settings.json')
            try:
                result['agents'][agent] = inspect(path, state.get('agents', {}).get(agent))
            except (OSError, ValueError, KeyError, TypeError) as error:
                if not overview:
                    raise
                result['agents'][agent] = {'definitionsIntact': False, 'error': str(error)}
    local = state.get('claudeProjects', {})
    if not isinstance(local, dict):
        raise ValueError('Invalid installation manifest')
    for value in claude_projects:
        root = safe_path(value).resolve()
        try:
            entry = inspect(local_settings(root), local.get(str(root)))
        except (OSError, ValueError, KeyError, TypeError) as error:
            if not overview:
                raise
            entry = {'definitionsIntact': False, 'error': str(error)}
        result.setdefault('claudeProjects', {})[str(root)] = {**entry, **governance(home, root, 'claude')}
    if local:
        result['registeredClaudeProjects'] = sorted(local)
    if overview:
        approvals = read_json(home / 'approvals.json', {})
        if not isinstance(approvals, dict):
            raise ValueError('Invalid approvals database')
        result['approvals'] = []
        for key in sorted(approvals):
            agent, _, name = key.partition(':')
            if agent not in AGENTS:
                raise ValueError('Invalid approvals database')
            result['approvals'].append({'agent': agent, 'root': name,
                                        'approval': governance(home, Path(name), agent)['approval']})
    if project is not None:
        root = project_root(project)
        if root is None:
            raise ValueError('No Git project')
        _, _, _, proof = adapter(root)
        result['project'] = {'root': str(root), 'proof': proof,
                             'approved': {a: approved(home, root, a, proof) for a in AGENTS},
                             'codexProjectTrusted': bool(codex_home and trusted(root, codex_home))}
        local = settings(read_json(root / '.codex/hooks.json', {}))
        result['project']['legacyDeclarations'] = sum(legacy(h) for e in EVENTS for g in local.get('hooks', {}).get(e, []) for h in g['hooks'])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', action='version', version=VERSION)
    parser.add_argument('action', choices=['run', 'install', 'update', 'remove', 'restore', 'approve', 'diagnose'])
    parser.add_argument('--home', type=Path, required=True, help='Explicit common Dune user state')
    parser.add_argument('--codex-home', type=Path)
    parser.add_argument('--claude-home', type=Path)
    parser.add_argument('--agent', choices=AGENTS, default='codex')
    parser.add_argument('--project', type=Path, action='append', default=[])
    parser.add_argument('--claude-project', type=Path, action='append', default=[],
                        help='Checkout/worktree root for .claude/settings.local.json scope')
    parser.add_argument('--registered', action='store_true',
                        help='update: every scope already recorded in this Dune home')
    parser.add_argument('--legacy-handler-sha', action='append', default=[])
    parser.add_argument('--native-review-confirmed', action='store_true')
    parser.add_argument('--backup', type=Path)
    parser.add_argument('--core-sha')
    parser.add_argument('--adapter-sha')
    parser.add_argument('--checker-sha')
    args = parser.parse_args(argv)
    try:
        home = safe_path(args.home)
        codex_home = safe_path(args.codex_home) if args.codex_home else None
        claude_home = safe_path(args.claude_home) if args.claude_home else None
        if args.action == 'run':
            if args.core_sha != digest(Path(__file__).read_bytes()):
                raise ValueError('Dune Core changed; reinstall and review the updated hook')
            if args.agent == 'codex' and codex_home is None:
                raise ValueError('--codex-home is required for Codex project trust')
            response = dispatch(strict_json(sys.stdin.read()), home, args.agent, codex_home)
        elif args.action in ('install', 'update', 'remove'):
            if args.registered:
                if args.action != 'update' or codex_home or claude_home or args.project or args.claude_project:
                    raise ValueError('--registered applies only to update, without other targets')
                codex_home, claude_home, args.claude_project = registered(home)
            response = install(home, args.action, codex_home, claude_home, args.project, args.legacy_handler_sha, args.native_review_confirmed,
                               args.claude_project)
        elif args.action == 'restore':
            if not args.backup:
                raise ValueError('--backup is required')
            response = restore(args.backup, home, codex_home, claude_home, args.project, args.claude_project)
        elif args.action == 'approve':
            if len(args.project) != 1:
                raise ValueError('approve requires exactly one --project')
            response = approve(home, args.project[0], args.agent, args.adapter_sha, args.checker_sha)
        else:
            if len(args.project) > 1:
                raise ValueError('diagnose accepts at most one --project')
            response = diagnose(home, codex_home, claude_home, next(iter(args.project), None), args.claude_project)
    except KeyboardInterrupt:
        response = incomplete('Dune manually interrupted')
        if args.action != 'run':
            print(json.dumps(response, ensure_ascii=False))
            return 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        response = incomplete(str(error))
        if args.action != 'run':
            print(json.dumps(response, ensure_ascii=False))
            return 1
    print(json.dumps(response, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    sys.exit(main())
