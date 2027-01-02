"""Read-only inventory, byte-bound installation plans and recovery diagnostics."""
import json
import os
from pathlib import Path
import re
import shlex
import sys

from . import cli, core

WINDOWS = os.name == 'nt'
KNOWN_LEGACY = '48a205af7737bd5aa7dc3f2e36a385e2d91c6f1a5c3daf83c0e662402ded9edd'
HISTORICAL = '9780a0a4633f9672d6cbd89d351aece2d6b1e4bf044f62ff60ce0dd9a35fe565'
# Independently inventoried checker source digests. Do not normalize or infer a
# policy owner from a filename. No selection below grants permission to execute.
MANAGED = {
    '4c0ab29b1f589c698a2f6a3cede8323466c4f9f911fb90ca4acfa5b2c4782f69': ['comments', 'syntax'],
    '8a61f63c9d74c6589b2c081d52ca6a76062cf1105e4911d5bd7a6e9cf987b917': ['comments', 'syntax'],
}
CUSTOM = {'e64841060219d952c1017b3167153d0bf99bbac87dde336ba622c232724eb10a'}
REVIEW = ('Close all Codex and Claude sessions before restore. Retain the outgoing release. '
          'Review Stop and SubagentStop in each host. Recheck project approvals.')
ERRORS = cli.PREVIEW_ERRORS + (AttributeError, SyntaxError)


def token(item):
    return core.digest(json.dumps(item, ensure_ascii=True, allow_nan=False, sort_keys=True).encode())


def identity(path):
    """Record bytes and permission bits. Missing and unreadable are different."""
    path = core.safe_path(path)
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return [core.digest(path.read_bytes()), info.st_mode, info.st_dev, info.st_ino]


def writable(path):
    parent = path.parent
    while not core.marker_exists(parent):
        parent = parent.parent
    info = parent.stat()
    if not parent.is_dir() or not info.st_mode & 0o222 or not os.access(parent, os.W_OK):
        raise PermissionError(f'Parent is not writable: {parent}')
    if core.marker_exists(path) and (not path.stat().st_mode & 0o222 or not os.access(path, os.W_OK)):
        raise PermissionError(f'Target is not writable: {path}')


def settings_path(agent, folder):
    return core.safe_path(folder / ('hooks.json' if agent == 'codex' else 'settings.json'))


def provenance(root):
    if core.project_root(root) != root:
        raise ValueError('Exact project unavailable: ' + str(root))
    if not core.adapter_present(root):
        return {'root': str(root), 'adapter': 'absent'}
    snap = core.adapter_snapshot(root)
    sha = core.digest(snap.checker.read_bytes()) if snap.checker else None
    owner = ('native' if not sha else 'DUNE Managed' if sha in MANAGED
             else 'Project Custom' if sha in CUSTOM else 'UNKNOWN')
    return {'root': str(root), 'adapter': core.digest(snap.raw), 'proof': token(snap.proof),
            'checker': sha, 'checkerOwner': owner, 'managedCapabilities': MANAGED.get(sha, []),
            'rules': sorted(snap.rules), 'policyOwner': 'Project', 'preserve': True}


def predecessor(source, pin, python):
    # No args array, quoting, commandWindows or extra fields in this profile.
    if (python.is_absolute() and python.parts[-2:] == ('Python312', 'python.exe')
            and re.fullmatch(r'[a-zA-Z0-9_:.\\/-]+', str(python) + str(source))):
        return {'type': 'command', 'timeout': 60, 'command': f'{python} -X utf8 {source} run --core-sha {pin}'}
    return None


def legacy_python(handler):
    # The Windows predecessor used an unquoted, whitespace-free system Python.
    return sys.executable if ' -I ' in handler['command'] else handler['command'].split(' -X utf8 ', 1)[0]


def legacy_source(path, agent, config):
    """A filename is a discovery hint only. Require pinned bytes and an exact two-event contract."""
    if agent != 'codex' or config.get('disableAllHooks'):
        return None
    source = core.safe_path(path.parent / 'dune/core.py')
    pin = core.fingerprint(core.snapshot(source))
    if pin != KNOWN_LEGACY:
        return None
    handler = {'type': 'command', 'timeout': 60, 'command': shlex.join(
        [sys.executable, '-I', str(source), 'run', '--agent', 'codex', '--core-sha', pin])}
    python = Path(getattr(sys, '_base_executable', None) or sys.executable)
    windows = predecessor(source, pin, python) if WINDOWS and python.is_file() else None
    if windows and {'hooks': [windows]} in config.get('hooks', {}).get('Stop', []):
        handler = windows
    for event in core.EVENTS:
        groups = config.get('hooks', {}).get(event, [])
        if groups.count({'hooks': [handler]}) != 1:
            return None
        if any(handler in g['hooks'] for g in groups if g != {'hooks': [handler]}):
            return None
    if core.other_dune(config, handler):
        return None
    return path, handler


def hook_info(home, agent, path, registration=None):
    config = core.settings(core.read_json(core.safe_path(path), {}))
    counts = {e: sum(core.other_dune({'hooks': {e: [{'hooks': [h]}]}})
                     for group in config.get('hooks', {}).get(e, []) for h in group['hooks']) for e in core.EVENTS}
    item = {'agent': agent, 'path': str(path), 'counts': counts, 'duplicates': any(n > 1 for n in counts.values()),
            'registered': registration is not None, 'identity': identity(path)}
    if registration is not None:
        if not core.valid_registration(registration):
            raise ValueError('Invalid installation manifest entry')
        info = core.definition_status(home, path, registration, agent)
        item.update(core=registration['core'], version=cli.installed_version(registration),
                    status='REGISTERED' if info['definitionsIntact'] else 'BLOCKED',
                    sha256=Path(registration['core']).parent.name, integrity=info['coreStatus'])
    elif any(counts.values()):
        file = path.parent / 'dune/core.py'
        item.update(status='MIGRATION_REQUIRED' if legacy_source(path, agent, config) else 'UNKNOWN',
                    legacySha256=core.fingerprint(core.snapshot(file)))
    else:
        item['status'] = 'NO_DUNE_DETECTED'
    return item


HISTORY_SCOPE = 'Recorded entries and preimages only. Schema v1 has no independent file count or seal.'


def history_evidence(home, backup, journal=None):
    """Validate recorded facts without comparing a historical snapshot to today's files."""
    backup = core.safe_path(backup)
    if backup.parent != home / 'backups':
        raise ValueError('Backup outside this home')
    # A complete single-file repair can inform later history, but is not
    # sufficient evidence to recommend rolling back that repair itself.
    requested = journal is not None
    if journal is None:
        journal = core.read_json(core.safe_path(backup / 'restore.json'))
    if (not isinstance(journal, dict) or type(journal.get('schemaVersion')) is not int
            or journal['schemaVersion'] != 1 or not core.same_home(journal.get('home'), home)
            or journal.get('phase') not in ('prepared', 'complete', 'restored')
            or not isinstance(journal.get('files'), list) or not journal['files']):
        raise ValueError('Invalid or empty restore journal')
    paths, expected = set(), {'restore.json'}
    created_release = False
    for index, entry in enumerate(journal['files']):
        path = Path(entry['path'])
        before, after = entry['before'], entry['after']
        name = f'{index}.bin'
        if (not path.is_absolute() or '..' in path.parts or path in paths or entry['backup'] != name
                or before == after or any(h is not None and not re.fullmatch('[a-f0-9]{64}', h)
                                          for h in (before, after))):
            raise ValueError('Invalid journal entry')
        paths.add(path)
        if before is not None:
            expected.add(name)
            image = core.safe_path(backup / name)
            if not image.is_file() or image.stat().st_nlink != 1 or core.digest(image.read_bytes()) != before:
                raise ValueError('Backup missing or damaged: ' + str(path))
        if path.name == 'core.py' and path.parent.parent == home / 'releases':
            if after != path.parent.name or before is not None:
                raise ValueError('Invalid release record')
            created_release = True
    if {f.name for f in backup.iterdir()} != expected:
        raise ValueError('Journal and backup contents disagree')
    # A v1 release creation alone cannot distinguish a repair from a cut-off
    # install. Require corroborating profile and registration changes for the exception.
    if created_release and (requested or journal['phase'] == 'restored'):
        if (home / 'installation.json' not in paths
                or not any(p.name in ('hooks.json', 'settings.json', 'settings.local.json') for p in paths)):
            raise ValueError('Insufficient release history: missing profile or registration change')
    return journal


def restored_releases(home):
    """Only a restored creation can account for an absent release. Never delete evidence."""
    restored = set()
    backups = core.safe_path(home / 'backups')
    for directory in sorted(backups.iterdir() if backups.exists() else []):
        journal = history_evidence(home, directory)
        for entry in journal['files']:
            path = Path(entry['path'])
            if path.name != 'core.py' or path.parent.parent != home / 'releases':
                continue
            restored.discard(path)
            if (journal['phase'] == 'restored' and entry['before'] is None
                    and entry['after'] == path.parent.name):
                restored.add(path)
    return restored


def inventory(home, args):
    state = core.read_json(core.safe_path(home / 'installation.json'), {'agents': {}})
    hooks, projects, releases, issues = [], [], [], []
    profiles = {}
    roots = {core.safe_path(p) for p in args.inspect_root}
    for agent in core.AGENTS:
        folder = getattr(args, agent + '_home') or cli.agent_home(agent)
        profiles[settings_path(agent, folder)] = (agent, None)
    for agent, entry in state['agents'].items():
        if agent not in core.AGENTS or not core.valid_registration(entry) or not Path(entry['path']).is_absolute():
            issues.append('Invalid registration: ' + agent)
            continue
        profiles[Path(entry['path'])] = (agent, entry)
    for name, entry in state.get('claudeProjects', {}).items():
        root = Path(name)
        if not root.is_absolute() or not core.valid_registration(entry):
            issues.append('Invalid project registration: ' + name)
            continue
        roots.add(root)
        profiles[root / '.claude/settings.local.json'] = ('claude', entry)
    roots.update(Path(name).parent for name in state.get('guidance', {}) if Path(name).is_absolute())
    for key in core.read_json(core.safe_path(home / 'approvals.json'), {}):
        name = Path(key.partition(':')[2])
        if name.is_absolute():
            roots.add(name)
        else:
            issues.append('Unknown approval root')
    for root in sorted(roots):
        for agent, sub in (('codex', '.codex/hooks.json'), ('claude', '.claude/settings.json'),
                           ('claude', '.claude/settings.local.json')):
            profiles.setdefault(root / sub, (agent, None))
        try:
            project = provenance(root)
            projects.append(project)
            if project.get('checkerOwner') == 'UNKNOWN':
                issues.append(f'Unverified checker ownership: {root}')
        except ERRORS as exc:
            issues.append(f'{root}: {exc}')
    for path, (agent, entry) in profiles.items():
        try:
            row = hook_info(home, agent, path, entry)
            hooks.append(row)
            if row['status'] in ('BLOCKED', 'UNKNOWN', 'MIGRATION_REQUIRED'):
                issues.append(row['status'] + ': ' + str(path))
        except ERRORS as exc:
            issues.append(f'{path}: {exc}')
    release_root = core.safe_path(home / 'releases')
    pins = {Path(entry['core']) for _, entry in profiles.values() if entry}
    restored = None
    history_checked = False
    uncertain = bool(issues) or (home / 'operation.lock').exists()
    for folder in sorted(release_root.iterdir() if release_root.exists() else []):
        path = folder / 'core.py'
        try:
            core.safe_path(folder)
            if (not uncertain and path not in pins and re.fullmatch('[a-f0-9]{64}', folder.name)
                    and folder.is_dir() and not any(folder.iterdir())):
                if restored is None:
                    history_checked = True
                    restored = restored_releases(home)
                if path in restored:
                    continue
            body = core.safe_path(path).read_bytes()
            sha = core.digest(body)
            item = {'path': str(path), 'sha256': sha, 'nameMatches': folder.name == sha,
                    'knownHistorical': sha == HISTORICAL,
                    'references': [r['path'] for r in hooks if r.get('core') == str(path)]}
            releases.append(item)
            item.update(version=core.core_identity(body)['version'], shared=len(item['references']) > 1)
            if not item['nameMatches']:
                issues.append('Mismatched release: ' + str(path))
        except ERRORS as exc:
            issues.append(f'{path}: {exc}')
    report = cli.path_report()
    report['npmLaunchers'] = [str(path) for item in os.environ.get('PATH', '').split(os.pathsep)
                              if item and Path(item.strip('"')).is_absolute()
                              for name in ('dune-npm', 'dune-npm.cmd', 'dune-npm.ps1', 'dune.ps1')
                              if (path := Path(item.strip('"')) / name).is_file()]
    return {'cli': report, 'hooks': hooks, 'projects': projects, 'releases': releases, 'issues': issues,
            'multipleCores': len({r['sha256'] for r in releases}) > 1,
            'remnantHistoryCheckAttempted': history_checked, 'historyScope': HISTORY_SCOPE,
            'coverage': 'Current PATH, default or explicit profiles, registered and named roots only',
            'trust': 'unverified', 'writes': 'none'}


def environment(home, args, scopes, expected, changes):
    codex, claude, local, guidance = scopes
    paths = set(expected) | {home / 'installation.json', home / 'approvals.json',
                             Path(core.__file__), Path(cli.__file__), Path(__file__)}
    paths.add(Path(sys.executable).resolve(strict=True))
    state = core.read_json(home / 'installation.json', {'agents': {}})
    for entry in [*state['agents'].values(), *state.get('claudeProjects', {}).values()]:
        if core.valid_registration(entry):
            pin = Path(entry['core'])
            if not pin.is_absolute() or pin.parent.parent != home / 'releases':
                raise ValueError('Invalid registered Core path')
            paths.add(pin)
    if args.all:
        paths.update(settings_path(a, cli.agent_home(a)) for a in core.AGENTS)
    if args.command == 'migrate' and codex:
        paths.add(codex / 'dune/core.py')
    for path, data in changes:
        if expected[path] != data:
            writable(path)
    for path, before in expected.items():
        if core.snapshot(path) != before:
            raise ValueError('Concurrent edit before transaction: ' + str(path))
    info = {str(p): identity(p) for p in sorted(paths)}
    # Existing directories are part of the precondition, including their permissions.
    # The lock itself may create a fresh state root, so bind its parent separately.
    for path in sorted({p.parent for p in expected} | {home.parent}):
        if path == home and expected.get(home / 'installation.json') is None:
            continue
        if core.marker_exists(path):
            stat = core.safe_path(path).stat()
            info[str(path)] = [stat.st_mode, stat.st_dev, stat.st_ino, os.access(path, os.W_OK)]
    return info


def compute(home, args, under_lock=False):
    scopes = cli.targets(args, home, 'update')
    codex, claude, local, guidance = scopes
    state = core.read_json(core.safe_path(home / 'installation.json'), {'agents': {}})
    if not args.check and not args.all:
        for root in local:
            entries = state.get('claudeProjects', {})
            if str(root) in entries and not core.valid_registration(entries[str(root)]):
                raise ValueError('Invalid entry in installation manifest. Review manually.')
        for agent, folder in zip(core.AGENTS, (codex, claude)):
            if folder and agent in state['agents'] and not core.valid_registration(state['agents'][agent]):
                raise ValueError('Invalid entry in installation manifest')
    report = cli.update_check(home, *scopes, all_scopes=args.all, under_lock=under_lock)
    rows = report['scopes']
    issues = report['issues']
    blocked = list(issues)
    adopting = None
    create = False
    projects = []
    # Legacy previewComplete also signals a broken old interpreter. Repair is safe only
    # for an exact registered binding and a full replacement, never an omitted scope.
    for row in rows:
        if row.get('repairable'):
            diagnostic = row['scope'] + ': ' + row['action']
            if diagnostic in blocked:
                blocked.remove(diagnostic)
        row['decision'] = ('REPAIR' if row.get('repairable') else
                           'UPDATE' if row.get('updateAvailable') or row.get('interpreterMatchesCli') is False else
                           'BLOCKED' if row.get('definitionsIntact') is False else 'NO_CHANGE')
    if any(row.get('repairable') for row in rows) and not all(row.get('repairable') for row in rows):
        blocked.append('Incomplete mixed batch. Preview the repair separately.')
    if args.command == 'migrate' and args.all:
        blocked.append('Migrate one named scope at a time')
    if not cli.aligned_distribution(cli.distribution()):
        blocked.append('Package, CLI or Core versions differ. Repair the installation before updating.')
    changes, expected, affected, missing = [], {}, [], []
    files, inputs = [], {}
    try:
        for agent, folder in zip(core.AGENTS, (codex, claude)):
            if not folder:
                if args.all and agent not in state['agents'] and any(
                        i.startswith('Unregistered ' + agent + ' ') for i in issues):
                    rows.append({'scope': 'global ' + agent, 'decision': 'MIGRATION_REQUIRED',
                                 'path': str(settings_path(agent, cli.agent_home(agent))),
                                 'nativeReviewRequired': True, 'installedVersion': None})
                continue
            path = settings_path(agent, folder)
            config = core.settings(core.read_json(path, {}))
            if config.get('disableAllHooks'):
                blocked.append('Hooks are disabled: ' + str(path))
            if agent not in state['agents']:
                legacy = core.other_dune(config)
                row = {'scope': 'global ' + agent, 'installedVersion': None, 'nativeReviewRequired': True,
                       'decision': 'MIGRATION_REQUIRED' if legacy else 'CREATE', 'path': str(path)}
                rows.append(row)
                if legacy and args.command == 'migrate':
                    adopting = legacy_source(path, agent, config)
                    if adopting:
                        row['interpreter'] = legacy_python(adopting[1])
                    if not adopting:
                        row['decision'] = 'BLOCKED'
                        blocked.append('Unknown legacy provenance or duplicate definitions. Preserve for manual review.')
                elif legacy:
                    blocked.append('Unregistered Dune hook: preview dune migrate first.')
                elif args.command == 'migrate':
                    blocked.append('No known legacy installation. Use dune install.')
                else:
                    create = True
            elif args.all:
                default = settings_path(agent, cli.agent_home(agent))
                if path != default and core.other_dune(core.settings(core.read_json(default, {}))):
                    blocked.append(f'Unregistered {agent} Dune hook at {default}')
        for row in rows:
            if row['scope'].startswith('claude project ') and row.get('relation') is None:
                if args.command == 'migrate':
                    blocked.append('No registered project installation')
                create = True
                row.update(decision='CREATE', nativeReviewRequired=True)
        inspect = {core.safe_path(p) for p in args.inspect_root}
        if args.command == 'migrate' and guidance:
            blocked.append('Guidance is not a legacy installation. Preview the global agent scope.')
        if args.command == 'migrate' or args.all or local or guidance:
            inspect.update(Path(p['root']) for p in report['projects'])
        if args.command == 'migrate' or args.all:
            inspect.update(Path(p) for p in state.get('claudeProjects', {}))
        for root in sorted(inspect):
            p = provenance(root)
            projects.append(p)
            if args.command == 'migrate' and p.get('checkerOwner') == 'UNKNOWN':
                blocked.append(f'Unknown checker owner: {root}. Preserve and review the adapter.')
            for agent, sub in (('codex', '.codex/hooks.json'), ('claude', '.claude/settings.json'),
                               ('claude', '.claude/settings.local.json')):
                path = root / sub
                entry = state.get('claudeProjects', {}).get(str(root)) if sub.endswith('.local.json') else None
                try:
                    item = hook_info(home, agent, path, entry)
                except ERRORS as exc:
                    raise ValueError(f'Cannot read settings {path}: {exc}') from exc
                p[sub] = item
                if item['status'] not in ('REGISTERED', 'NO_DUNE_DETECTED'):
                    blocked.append('Review competing or damaged project hook: ' + str(path))
        if args.command == 'migrate' and any(p.get('adapter') == 'absent' for p in projects):
            blocked.append('Adapter missing. Verify project ownership before migration.')
        if not any(scopes):
            blocked.append('No registered scope. Use dune install with an explicit agent and target.')
        elif not any('invalid registration' in issue for issue in blocked):
            changes, expected, affected, missing = core.install(
                home, 'update', codex, claude, claude_projects=local, codex_projects=guidance,
                accept_core=args.accept_core, plan_only=True, adoption=adopting)
            if missing:
                blocked.append('Missing governed adapter: ' + ', '.join(missing))
            inputs = environment(home, args, scopes, expected, changes)
            for path, after in changes:
                before = expected[path]
                files.append({'path': str(path), 'before': core.fingerprint(before), 'after': core.fingerprint(after),
                              'decision': 'NO_CHANGE' if after == before else 'CREATE' if before is None else 'UPDATE'})
            changed = {f['path'] for f in files if f['decision'] != 'NO_CHANGE'}
            for row in rows:
                name = row['scope']
                if name.startswith('global '):
                    agent = name.split()[1]
                    folder = codex if agent == 'codex' else claude
                    if not folder:
                        continue
                    path = settings_path(agent, folder)
                else:
                    root = Path(name.split(' ', 2)[2])
                    path = core.local_settings(root) if name.startswith('claude ') else root / 'AGENTS.md'
                row['path'] = str(path)
                if not name.startswith('codex guidance '):
                    row.update(interpreterBefore=row.get('interpreter'), interpreterAfter=sys.executable,
                               interpreterWarning='Deleting this venv will break the deployed hooks.')
                if name.startswith(('claude project ', 'codex guidance ')):
                    document = root / core.DOCUMENTS[name.split()[0]]
                    if (str(document) not in state.get('guidance', {}) and
                            (name.startswith('codex ') or ('claude', root) in affected)):
                        row['decision'] = 'CREATE'
                        create = True
                    elif str(document) in changed and row['decision'] == 'NO_CHANGE':
                        row['decision'] = 'UPDATE'
                if str(path) in changed and row['decision'] == 'NO_CHANGE':
                    row['decision'] = 'UPDATE' if expected[path] else 'CREATE'
                    row['nativeReviewRequired'] = not name.startswith('codex guidance ')
                    create |= row['decision'] == 'CREATE'
    except ERRORS as exc:
        blocked.append(str(exc))
    for reason in blocked:
        if reason not in issues:
            issues.append(reason)
    if blocked:
        for row in rows:
            if row['decision'] != 'MIGRATION_REQUIRED' and not row.get('updateAvailable'):
                row['decision'] = 'BLOCKED'
    report.update(previewComplete=not issues, planComplete=not blocked, blockers=blocked,
                  inspected=projects, operation=args.command, files=files, trust=REVIEW,
                  targetVersion=core.VERSION, agentCount=len({r['scope'].split()[1] if r['scope'].startswith('global ')
                                                             else r['scope'].split()[0] for r in rows}),
                  projectCount=len({p['root'] for p in report['projects'] + projects}),
                  requiresPlanId=create or args.command == 'migrate',
                  nativeReviewRequired=any(r['nativeReviewRequired'] for r in rows),
                  next='Resolve blockers and preview again' if blocked else 'Review files and repeat without --check using --plan-id')
    report['summary'] = ', '.join(r['scope'] + ' ' + r['decision'] for r in rows) or 'No registered scope'
    changed_files = [f for f in files if f['decision'] != 'NO_CHANGE']
    if changed_files and all(r['decision'] == 'NO_CHANGE' for r in rows):
        report['summary'] = 'UPDATE ' + ', '.join(f['path'] for f in changed_files)
    if args.command == 'migrate':
        report['coverage'] = 'Named scope, reported approvals, registered Claude projects and --inspect-root only. No disk-wide scan or native trust verification.'
    report['planId'] = token([str(home), args.all, args.accept_core, inputs, report, sys.executable]) if not blocked else None
    return report, changes, expected, affected, scopes


def rollback_command(home, args, scopes, backup):
    flags = ['--all'] if args.all else ['--agent', args.agent]
    codex, claude, local, guidance = scopes
    if not args.all:
        flags.extend(['--global', '--agent-home', str(codex or claude)] if args.global_scope
                     else ['--project', str((local or guidance)[0])])
    return 'dune restore ' + ' '.join(s if s.startswith('--') or s in core.AGENTS else core.ps_quote(s)
                                      for s in [*flags, '--backup', str(backup), '--home', str(home)])


def run(args, home):
    report, *_ = compute(home, args)
    if not report['planComplete']:
        raise ValueError('Update blocked. ' + ' | '.join(report['blockers']))
    if (report['requiresPlanId'] or args.plan_id is not None) and args.plan_id != report['planId']:
        raise ValueError('Missing or stale --plan-id. Repeat --check and review all targets, or use dune install.')
    with core.locked(home):
        current, changes, expected, affected, scopes = compute(home, args, under_lock=True)
        if not current['planComplete'] or current['planId'] != report['planId']:
            raise ValueError('Plan changed under lock. Repeat --check.')
        result = core.transaction(home, changes, expected)
        pending = [{'agent': a, 'root': str(r), 'approval': status} for a, r in affected
                   for status in [core.governance(home, r, a)['approval']] if status != 'current']
    if pending:
        result['approvalRequired'] = pending
    if result['backup']:
        result.update(rollback=rollback_command(home, args, scopes, result['backup']), rollbackPrecaution=restore_warning(home, result['backup']))
    core.emit({**result, 'action': args.command, 'planId': report['planId'], 'files': report['files'],
               'summary': report['summary'], 'trustReviewRequired': report['nativeReviewRequired'],
               'ownership': 'global checker never yields to legacy declarations',
               'phase': 'verified', 'next': result.get('rollbackPrecaution', 'No change')})
    return 0


def restore_warning(home, backup):
    """Scope advice only. The locked restore still validates every preimage and target."""
    try:
        backup = core.safe_path(backup)
        if backup.parent != home / 'backups':
            return REVIEW
        journal = core.read_json(core.safe_path(backup / 'restore.json'))
        if (journal['schemaVersion'] != 1 or journal['phase'] != 'complete'
                or not core.same_home(journal['home'], home)
                or any(f['backup'] != f'{i}.bin' for i, f in enumerate(journal['files']))):
            return REVIEW
        manifest = home / 'installation.json'
        files = {Path(f['path']): f for f in journal['files']}
        entry = files[manifest]
        current = core.snapshot(manifest)
        if len(files) != len(journal['files']) or core.fingerprint(current) != entry['after']:
            return REVIEW
        states = [core.strict_json(current.decode('utf-8-sig'))] if current else []
        if entry['before']:
            old = core.safe_path(backup / entry['backup'])
            previous = core.snapshot(old)
            if old.parent != backup or core.fingerprint(previous) != entry['before']:
                return REVIEW
            states.append(core.strict_json(previous.decode('utf-8-sig')))
        profiles = set()
        for state in states:
            for host, reg in [*state['agents'].items(),
                              *(('claude', r) for r in state.get('claudeProjects', {}).values())]:
                if (host not in core.AGENTS or not core.valid_registration(reg)
                        or not core.binding(reg, Path(reg['path']), home, host)):
                    return REVIEW
                profiles.add((host, Path(reg['path']), Path(reg['core'])))
        affected = {(host, path, pin) for host, path, pin in profiles if path in files or pin in files}
        if not affected:
            return REVIEW
        details = []
        broad = len({(host, path) for host, path, _ in affected}) > 1
        for host, path, pin in sorted(affected):
            others = sorted({f'{h} {p}' for h, p, c in profiles if c == pin and p != path})
            broad |= bool(others)
            details.append(f'{host} profile {path}, Core {pin}, shared registered profiles: '
                           + (', '.join(others) or 'none'))
        precaution = REVIEW if broad else (
            f'Close all {host} sessions using this profile or Core before restore. '
            'If isolation is uncertain, close all Codex and Claude sessions. Retain the outgoing release. '
            'Review Stop and SubagentStop and recheck project approvals.')
        return precaution + ' Affected: ' + ' | '.join(details)
    except ERRORS:
        return REVIEW


def later_changes(home, backup, before):
    """Follow later completed writes only when their recorded inputs match."""
    expected = before.copy()
    for directory in sorted(backup.parent.iterdir()):
        if directory.name <= backup.name:
            continue
        journal = history_evidence(home, directory)
        if journal['phase'] != 'complete':
            continue
        for entry in journal['files']:
            path = Path(entry['path'])
            if path in expected:
                if entry['before'] != expected[path]:
                    raise ValueError('Discontinuous history: ' + str(path))
                expected[path] = entry['after']
    return expected


def recovery(home, backup):
    backup = core.safe_path(backup)
    if backup.parent != home / 'backups':
        raise ValueError('Backup outside this home')
    journal = core.read_json(core.safe_path(backup / 'restore.json'))
    if (not isinstance(journal, dict) or not core.same_home(journal.get('home'), home)
            or journal.get('schemaVersion') != 1):
        raise ValueError('Invalid journal')
    phase = journal['phase']
    issues, items = [], []
    try:
        history_evidence(home, backup, journal)
        now = {Path(f['path']): core.fingerprint(core.snapshot(Path(f['path']))) for f in journal['files']}
        before = {Path(f['path']): f['before'] for f in journal['files']}
        expected = later_changes(home, backup, before) if phase == 'restored' and now != before else before
        for f in journal['files']:
            path = Path(f['path'])
            if phase == 'restored' and expected[path] != before[path] and now[path] == expected[path]:
                state = 'superseded'
            else:
                state = 'before' if now[path] == f['before'] else 'after' if now[path] == f['after'] else 'independent edit'
            if state == 'independent edit' or (phase == 'restored' and now[path] != expected[path]):
                issues.append(str(path) + ': drift')
            items.append({'path': str(path), 'state': state})
    except ERRORS as exc:
        issues.append('Insufficient rollback evidence: ' + str(exc))
    if (home / 'operation.lock').exists() or any(Path(p['backup']) != backup for p in core.recovery_state(home)):
        issues.append('Competing writer or recovery')
    if phase == 'complete' and any(r['state'] != 'after' for r in items):
        issues.append('Completed transaction no longer matches installed state')
    return {'historyScope': HISTORY_SCOPE,
            'phase': phase, 'files': items, 'issues': issues, 'manualReview': bool(issues),
            'canContinue': not issues and phase != 'prepared', 'rollbackPreimagesIntact': not issues,
            'next': ('Owner review required' if issues else 'Already restored. No further restore needed.'
                     if phase == 'restored' else 'Use dune restore with the original explicit scope and backup.')}
