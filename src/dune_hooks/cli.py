"""`dune`: a front end over the pinned core. It keeps no state, approval or hook logic of its own."""
import argparse
from collections import Counter
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import sysconfig

from . import core
from .core import emit, use_utf8

RECORDS = '.dune-evidence'
MANAGED = {'AGENTS.md', 'CLAUDE.md', '.dune-hook.json', '.gitignore'}
SOURCE = set(core.COMMENTED + core.UNCHECKED)
BUILD_FILES = {'pyproject.toml', 'setup.py', 'setup.cfg', 'tox.ini', 'pytest.ini', 'package.json', 'tsconfig.json',
               'Makefile', 'go.mod', 'pom.xml', 'build.gradle', 'build.gradle.kts', 'Cargo.toml'}
NOT_SOURCE_DIRS = {'docs', '.github', RECORDS, '.claude', '.codex', 'node_modules'}
TEST_NAME = re.compile(r'(^|/)(test_[^/]*\.py|[^/]*_test\.(py|go)|conftest\.py|[^/]*\.(test|spec)\.[cm]?[jt]sx?|[^/]*Test\.java)$')
ACCEPT_NAME = re.compile(r'(^|/)[^/]*(accept|regression|governance)[^/]*\.(py|ps1|sh|cmd|bat)$', re.I)
DOC_NAME = re.compile(r'(^|/)(GOVERNANCE|CONTRIBUTING|SECURITY|CODEOWNERS)(\.md)?$|^\.github/workflows/[^/]+\.ya?ml$', re.I)
CONFIG_NAME = re.compile(r'(^|/)[^/]*\.config\.[cm]?[jt]s$')
TEST_CAP = 100
ENTRY_CAP = 6


def default_home():
    return Path.home() / '.dune-hooks'


def agent_home(agent):
    variable, folder = ('CODEX_HOME', '.codex') if agent == 'codex' else ('CLAUDE_CONFIG_DIR', '.claude')
    return Path(os.environ.get(variable) or Path.home() / folder)


def detect(project):
    """The Git/worktree root containing PROJECT (default: the working directory)."""
    start = Path(project) if project else Path.cwd()
    root = core.project_root(start) if start.exists() else None
    if root is None:
        raise ValueError('Not inside a Git repository or worktree: ' + str(start.resolve()))
    return root


def inventory(root):
    names = core.git_names(root, 'ls-files', '--cached', '--others', '--exclude-standard')
    return sorted(n for n in names if (root / n).is_file() and not (root / n).is_symlink())


def suffix(name):
    return PurePosixPath(name).suffix.lower()


def basename(name):
    return PurePosixPath(name).name


def comments_rule(root, names, exclude):
    counts = Counter(suffix(n) for n in names)
    supported = [s for s in core.COMMENTED if counts[s]]
    unchecked = {s: counts[s] for s in sorted(core.UNCHECKED) if counts[s]}
    if not supported:
        why = 'unchecked only: ' + ', '.join(unchecked) if unchecked else 'no source files'
        return None, unchecked, f'comments: no supported language ({why}); not enabled'
    try:
        head = core.git_output(root, 'rev-parse', '--verify', 'HEAD').decode('ascii').strip()
    except subprocess.SubprocessError:
        return None, unchecked, 'comments: no commit yet; commit, then rerun init to fix the base'
    rule = {'base': head, 'include': ['*' + s for s in supported + list(unchecked)]}
    if exclude:
        rule['exclude'] = list(exclude)
    return rule, unchecked, None


def sha256_rule(root, names, pin, unpin):
    chosen = set()
    for name in names:
        if name.split('/')[0] in NOT_SOURCE_DIRS - {'docs', '.github'}:
            continue
        if (DOC_NAME.search(name) or ACCEPT_NAME.search(name) or TEST_NAME.search(name)
                or basename(name) in BUILD_FILES or CONFIG_NAME.search(name)):
            chosen.add(name)
    tests = sorted(n for n in chosen if TEST_NAME.search(n))
    dropped = tests[TEST_CAP:]
    chosen -= set(dropped)
    for name in names:
        if core.matches(name, pin):
            if name in MANAGED:
                raise ValueError(f'Pinning {name} would be circular: Dune writes or manages it')
            chosen.add(name)
    chosen = {n for n in chosen if not core.matches(n, unpin)}
    pins, notes, warnings = {}, [], []
    for name in sorted(chosen):
        try:
            core.relative_name(name)
        except ValueError:
            notes.append(f'sha256: skipped unsupported filename {name!r}')
            continue
        data = (root / name).read_bytes()
        pins[name] = core.digest(data)
        if b'\r\n' in data:
            warnings.append(f'{name} has CRLF endings; another checkout with LF endings hashes differently '
                            '(add `<file> text eol=lf` to .gitattributes)')
    if dropped:
        notes.append(f'sha256: {len(dropped)} more test file(s) beyond the first {TEST_CAP} were not proposed; add with --pin')
    if not pins:
        return None, notes + ['sha256: nothing to protect was found; not enabled'], warnings
    return pins, notes, warnings


def cover_patterns(names):
    top = sorted({n.split('/')[0] for n in names if '/' in n and suffix(n) in SOURCE
                  and n.split('/')[0] not in NOT_SOURCE_DIRS and not re.search(r'[\[\]*?]', n.split('/')[0])})
    files = sorted(n for n in names if '/' not in n and (suffix(n) in SOURCE or n in BUILD_FILES)
                   and not re.search(r'[\[\]*?]', n))
    return [d + '/*' for d in top] + files


def read_text(root, name):
    try:
        return (root / name).read_text(encoding='utf-8-sig')
    except (OSError, UnicodeDecodeError):
        return ''


def evidence_rule(root, names):
    entries, pending = [], []
    covers = cover_patterns(names)
    if not covers:
        return None, ['evidence: no source files to cover; not enabled']

    def add(record, command):
        if all(e['command'] != command for e in entries):
            if len(entries) < ENTRY_CAP:
                entries.append({'record': f'{RECORDS}/{record}.json', 'covers': covers, 'command': command})
            else:
                pending.append(f"evidence: more than {ENTRY_CAP} commands; not proposed: {' '.join(command)}")

    py_tests = [n for n in names if re.search(r'(^|/)test_[^/]*\.py$', n)]
    if py_tests:
        directories = sorted({str(PurePosixPath(n).parent) for n in py_tests})
        texts = [read_text(root, n) for n in py_tests]
        project = read_text(root, 'pyproject.toml')
        pytest = ((root / 'pytest.ini').is_file() or 'conftest.py' in map(basename, names)
                  or '[tool.pytest' in project or any('import pytest' in t or 'from pytest' in t for t in texts))
        unittest = any('unittest' in t for t in texts)
        if unittest and not pytest and len(directories) == 1:
            add('python-tests', ['python', '-m', 'unittest', 'discover', '-s', directories[0], '-p', 'test_*.py'])
        elif pytest and not unittest:
            add('python-tests', ['python', '-m', 'pytest'])
        else:
            pending.append('evidence: Python test runner is ambiguous (' + ', '.join(directories[:3])
                           + '); configure covers/command by hand')
    for package in (n for n in names if basename(n) == 'package.json' and 'node_modules/' not in n):
        folder = str(PurePosixPath(package).parent)
        try:
            scripts = json.loads(read_text(root, package)).get('scripts', {})
        except (ValueError, AttributeError):
            scripts = {}
        scripts = scripts if isinstance(scripts, dict) else {}
        prefix = ['npm'] if folder == '.' else ['npm', '--prefix', folder]
        slug = 'npm' if folder == '.' else 'npm-' + re.sub(r'\W+', '-', folder)
        if isinstance(scripts.get('test'), str) and 'no test specified' not in scripts['test']:
            add(slug + '-test', prefix + ['test'])
        if isinstance(scripts.get('build'), str):
            add(slug + '-build', prefix + ['run', 'build'])
    others = []
    for name in names:
        if ACCEPT_NAME.search(name):
            if suffix(name) == '.py' and 'accept' in basename(name).lower():
                add('accept-' + re.sub(r'\W+', '-', PurePosixPath(name).stem), ['python', name])
            else:
                others.append(name)
    if others:
        pending.append('evidence: acceptance candidates need a manual command: ' + ', '.join(others[:5]))
    if not entries:
        return None, pending + ['evidence: no reliable acceptance command found; not enabled']
    return entries, pending


def gitignore_update(root):
    path = root / '.gitignore'
    before = path.read_bytes() if path.is_file() else b''
    probe = f'{RECORDS}/probe.json'
    ignored = core.read_git(root, 'check-ignore', '-q', '--', probe)
    if ignored.returncode not in (0, 1):
        raise ValueError('Evidence ignore status unknown: ' + ignored.stderr.decode('utf-8', 'replace').strip())
    if ignored.returncode == 0:
        return None
    newline = '\r\n' if b'\r\n' in before else '\n'
    text = before.decode('utf-8')
    lead = '' if not text or text.endswith('\n') else newline
    return (text + lead + RECORDS + '/' + newline).encode('utf-8')


class TrackingError(ValueError):
    """Only the Git facts are unavailable; independent diagnostics remain valid."""


def tracking_unknown(reason):
    return {'adapter': '.dune-hook.json', 'tracked': None, 'ignored': None, 'ignoreRule': None,
            'committedAtHead': None, 'policyHistoryAvailable': None, 'policyRollbackAvailable': None,
            'message': 'Adapter tracking unknown: ' + reason.removeprefix('Adapter tracking unknown: ')}


def adapter_tracking(root):
    """Whether Git carries the adapter, and the ignore rule that decides it. Read-only; ignore files are never edited."""
    name = '.dune-hook.json'

    def git(*args, **options):
        return core.read_git(root, *args, timeout=30, **options)

    def problem(operation, result):
        if operation in ('ls-tree', 'log') and core.clone_mode(root) == 'partial':
            return TrackingError(str(core.object_problem('partial', 'history for ' + operation)))
        detail = result.stderr.decode('utf-8', 'replace').strip()
        return TrackingError(f'Adapter tracking unknown: git {operation} '
                             f'failed ({result.returncode}): {detail}')

    index = git('ls-files', '--error-unmatch', '--', name)
    if index.returncode not in (0, 1):
        raise problem('ls-files', index)
    tracked = index.returncode == 0
    matched = git('check-ignore', '--no-index', '-v', '-z', '--stdin', input=name.encode() + b'\0')
    if matched.returncode not in (0, 1):
        raise problem('check-ignore', matched)
    rule = None
    if matched.returncode == 0:
        fields = matched.stdout.split(b'\0')
        if len(fields) != 5 or not fields[1].isdigit() or fields[3:] != [name.encode(), b'']:
            raise TrackingError('Adapter tracking unknown: malformed git check-ignore response')
        source, line, pattern = (part.decode('utf-8', 'replace') for part in fields[:3])
        if not pattern.startswith('!'):
            rule = {'source': source, 'line': int(line), 'pattern': pattern}
    head = git('rev-parse', '--verify', '--quiet', 'HEAD')
    if head.returncode not in (0, 1):
        raise problem('rev-parse', head)
    committed = history = False
    if head.returncode == 0:
        tree = git('ls-tree', '--name-only', 'HEAD', '--', name)
        if tree.returncode:
            raise problem('ls-tree', tree)
        log = git('log', '--no-ext-diff', '--no-textconv', '-1', '--format=%H', 'HEAD', '--', name)
        if log.returncode:
            raise problem('log', log)
        committed = bool(tree.stdout.strip())
        history = bool(log.stdout.strip())
    where = f"{rule['source']}:{rule['line']} `{rule['pattern']}`" if rule else ''
    if rule and not tracked:
        message = (f'{name} is ignored by {where}: Git will not add or list it, so new changes will not be shared. '
                   f'To track it, add an exception (!/{name}) after that rule or run '
                   f'`git add -f {name}`. Dune does not change this rule')
    elif rule:
        message = f'{name} is tracked although {where} matches it; if it is ever untracked, adding it again needs `git add -f`'
    elif not tracked:
        message = f'{name} is not tracked by Git yet; commit it so that policy history and rollback can use it'
    elif not committed:
        message = f'{name} is staged but not committed; policy history and rollback read commits only'
    else:
        message = f'{name} is tracked'
    return {'adapter': name, 'tracked': tracked, 'ignored': bool(rule) and not tracked, 'ignoreRule': rule,
            'committedAtHead': committed, 'policyHistoryAvailable': history, 'policyRollbackAvailable': history,
            'message': message}


def draft(root, args):
    names = inventory(root)
    rules, pending, notes, warnings = {}, [], [], []
    skip = set(args.skip)
    unchecked = {}
    if 'comments' not in skip:
        rule, unchecked, reason = comments_rule(root, names, args.comments_exclude)
        if rule:
            rules['comments'] = rule
        else:
            pending.append(reason)
    if 'sha256' not in skip:
        pins, more, warnings = sha256_rule(root, names, args.pin, args.unpin)
        notes += more
        if pins:
            rules['sha256'] = pins
    ignore = None
    if 'evidence' not in skip:
        entries, more = evidence_rule(root, names)
        pending += more
        if entries:
            rules['evidence'] = entries
            ignore = gitignore_update(root)
    config = {'schemaVersion': 1, 'rules': rules}
    if rules:
        core.validate_rules(rules)
    return {'config': config, 'pending': pending, 'notes': notes, 'warnings': warnings,
            'unchecked': unchecked, 'gitignore': ignore, 'tracking': adapter_tracking(root), 'skipped': sorted(skip)}


def render(root, plan):
    rules = plan['config']['rules']
    lines = [f'Dune init preview for {root}', 'adapter: .dune-hook.json (new; nothing is written yet)']
    if 'comments' in rules:
        rule = rules['comments']
        lines.append(f"comments: base {rule['base'][:12]} (current HEAD); include {', '.join(rule['include'])}"
                     + (f"; exclude {', '.join(rule['exclude'])}" if 'exclude' in rule else ''))
    if plan['unchecked']:
        lines.append('  reported but NOT enforced (unsupported languages): '
                     + ', '.join(f'{s} x{n}' for s, n in plan['unchecked'].items()))
    if 'sha256' in rules:
        lines.append(f"sha256: {len(rules['sha256'])} protected file(s)")
        lines += [f'  {name}  {sha[:12]}' for name, sha in rules['sha256'].items()]
    if 'evidence' in rules:
        lines.append('evidence: commands run only by `dune record` after approval')
        for entry in rules['evidence']:
            lines.append(f"  {entry['record']}: {' '.join(entry['command'])}")
            lines.append('    covers ' + ', '.join(entry['covers']))
    if plan['gitignore'] is not None:
        lines.append(f'write: .gitignore (+{RECORDS}/ so evidence stays local)')
    lines.append(('WARNING git: ' if plan['tracking']['ignored'] else 'git: ') + plan['tracking']['message'])
    for title, key in (('pending (not enabled)', 'pending'), ('notes', 'notes'), ('warnings', 'warnings')):
        if plan[key]:
            lines += [title + ':'] + ['  - ' + item for item in plan[key]]
    lines.append('Nothing is approved or executed. Next: dune install, dune approve, dune record.')
    return '\n'.join(lines)


def cmd_init(args, home, ask, tty):
    root = detect(args.project)
    if core.adapter_present(root):
        raise ValueError('A Dune adapter already exists in this project; init never overwrites it')
    plan = draft(root, args)
    print(render(root, plan))
    if not plan['config']['rules']:
        print('No rule is ready; nothing to write.')
        return 1
    if not args.write:
        if not tty:
            print('Preview only (no terminal). Re-run in a terminal, or pass --write to create the files.')
            return 0
        if ask('Type "write" to create these files: ').strip() != 'write':
            print('Nothing written.')
            return 1
    if core.adapter_present(root):
        raise ValueError('A Dune adapter appeared during init; nothing written')
    if plan['gitignore'] is not None:
        core.atomic_bytes(root / '.gitignore', plan['gitignore'])
    core.atomic_bytes(root / '.dune-hook.json', core.encode(plan['config']))
    emit({'created': ['.dune-hook.json'] + (['.gitignore'] if plan['gitignore'] is not None else []),
          'approved': False, 'tracking': adapter_tracking(root), 'next': 'dune install, then dune approve --agent <codex|claude>, then dune record'})
    return 0


def scope(args, action):
    """Explicit agent plus exactly one of global or project scope; never both agents, never implicit."""
    if not args.agent:
        raise ValueError('--agent codex|claude is required; Dune never registers an agent implicitly')
    if args.global_scope == (args.project is not None):
        raise ValueError('choose exactly one of --global or --project [PATH]')
    if args.global_scope:
        path = args.agent_home or agent_home(args.agent)
        return (path, None, (), ()) if args.agent == 'codex' else (None, path, (), ())
    if args.agent_home:
        raise ValueError('--agent-home applies only to --global')
    value = Path(args.project)
    # A missing inner checkout must never redirect removal to its parent.
    root = core.safe_path(value).resolve() if action == 'remove' else detect(value)
    return (None, None, (), (root,)) if args.agent == 'codex' else (None, None, (root,), ())


def targets(args, home, action):
    if getattr(args, 'all', False):
        if args.agent or args.global_scope or args.project is not None or args.agent_home:
            raise ValueError('--all takes no other target')
        return core.registered(home, reporting=getattr(args, 'check', False))
    return scope(args, action)


def versions():
    return {'cli': core.VERSION, 'core': core.VERSION, 'coreSha256': core.digest(Path(core.__file__).read_bytes()),
            'adapterSchema': core.ADAPTER_SCHEMA, 'ruleContracts': {n: r['contract'] for n, r in core.RULES.items()}}


def cmd_install(args, home, ask, tty):
    if args.command in ('update', 'migrate'):
        from . import updates
        if getattr(args, 'check', False):
            emit(updates.compute(home, args)[0])
            return 0
        return updates.run(args, home)
    codex, claude, claude_projects, codex_projects = targets(args, home, args.command)
    if args.command != 'remove' and not aligned_distribution(distribution()):
        raise ValueError('Package, CLI or Core versions differ. Repair the installation before updating.')
    result = core.install(home, args.command, codex, claude, (), (), False, claude_projects, codex_projects,
                          getattr(args, 'accept_core', None))
    if result.get('backup'):
        if getattr(args, 'all', False):
            flags = '--all'
        elif args.global_scope:
            flags = f'--agent {args.agent} --global' + (f' --agent-home "{args.agent_home}"' if args.agent_home else '')
        else:
            flags = f'--agent {args.agent} --project "{(claude_projects or codex_projects)[0]}"'
        from .updates import restore_warning
        result['rollbackPrecaution'] = restore_warning(home, result['backup'])
        result['rollback'] = f"dune restore {flags} --backup \"{result['backup']}\""
        if args.home:
            result['rollback'] += f' --home "{home}"'
    emit(result)
    return 0


def cmd_restore(args, home, ask, tty):
    codex, claude, claude_projects, codex_projects = targets(args, home, 'restore')
    from .updates import restore_warning
    print(restore_warning(home, args.backup), file=sys.stderr)
    emit(core.restore(args.backup, home, codex, claude, (), claude_projects, codex_projects))
    return 0


def cmd_rules(args, home, ask, tty):
    summary = {'exceptionHandlers': 'Python placeholder exception handlers; continue and return-None advisories',
               'restrictedDelays': 'Python synchronous time.sleep calls; ambiguous bindings are advisory',
               'restrictedApis': 'new Python builtin calls including direct import aliases, static analysis only',
               'comments': 'no new comments/docstrings relative to an approved base commit',
               'dependencyBoundaries': 'directional import boundaries between project areas, relative to an approved base; static imports only',
               'sha256': 'listed files must match their pinned SHA-256', 'evidence': 'a current, successful local record of an approved command over the covered files'}
    emit({'versions': versions(), 'rules': {
        name: {'contract': rule['contract'], 'summary': summary[name],
               'modes': list(rule['modes']), 'executesProjectCode': False,
               **({'enforced': ['.py'], 'apis': list(core.PYTHON_APIS), 'extensionCaseSensitive': False,
                   'optIn': True, 'ambiguity': 'advisory', 'limitations': 'bounded branch joins, no dynamic resolution'}
                  if name == 'restrictedApis' else {}),
               **({'enforced': ['.py'], 'extensionCaseSensitive': False, 'optIn': True,
                   'advisories': ['continue-only', 'return-None-only'] if name == 'exceptionHandlers' else ['ambiguous binding'],
                   'limitations': 'syntactic analysis; logging-only handlers are not checked'}
                  if name in ('exceptionHandlers', 'restrictedDelays') else {}),
               **({'enforced': ['.py'], 'analyzedWithAnalyzer': list(core.JS_FAMILY), 'extensionCaseSensitive': False,
                   'optIn': True, 'onUnresolved': list(rule['onUnresolved']), 'onUnresolvedDefault': 'report',
                   'analyzers': sorted(core.ANALYZERS), 'analyzersOptIn': True, 'baseline': 'edges present at the approved base are tolerated',
                   'limitations': 'static literal imports only; unresolved or non-literal imports are advisory; no type-only or path-mapping inference beyond declared roots and aliases'}
                  if name == core.BOUNDARIES else {}),
               **({'enforced': list(rule['enforced']), 'reportedOnly': list(rule['reported']),
                   'extensionCaseSensitive': False,
                   'onUnchecked': list(rule['onUnchecked']), 'onUncheckedDefault': 'report',
                   'analyzers': sorted(core.ANALYZERS), 'analyzersOptIn': True} if 'enforced' in rule else {})}
        for name, rule in core.RULES.items()},
        'analyzers': {name: {'contract': item['contract'], 'version': item['version'], 'protocol': core.ANALYZER_PROTOCOL,
                             'suffixes': list(item['suffixes']), 'capabilities': list(item['capabilities']),
                             'parsers': list(item['parsers']), 'selectedBy': ['rules.comments.analyzers', 'rules.dependencyBoundaries.analyzers'],
                             'executesProjectCode': True, 'optIn': True, 'authorization': 'an approved adapter that pins the parser file',
                             'onFailure': 'a selected analyzer that is unavailable, incompatible, failed, timed out or invalid '
                                          'is a blocking finding for each changed file, never a pass'}
                      for name, item in core.ANALYZERS.items()},
        'modeSemantics': {'normal': 'working tree and HEAD against the approved base (the Stop hook scope)',
                          'inventory': 'every finding in the working tree, base-independent; read-only report',
                          'staged': 'exact Git index source blobs against the base in the working-tree adapter'},
        'changePolicy': 'A rule contract bump changes the approval proof of adapters that use it: re-approval is required.',
        'contractSemantics': 'supported = the Core number above; selected and approved contracts are not per-project in this version (docs/contracts.md)'})
    return 0


def authorize_analyzers(home, root, proof):
    """Selection is the adapter's, authorization is an approval of exactly this adapter proof."""
    if not any(approval_reason(home, root, agent, proof) == 'current' for agent in core.AGENTS):
        raise ValueError('Running analyzers executes the pinned project parser, so the current adapter must be '
                         'approved first (dune approve); nothing was executed')


def selected_analyzers(rules):
    return {name: pin for owner in ('comments', core.BOUNDARIES) for name, pin in (rules.get(owner, {}).get('analyzers') or {}).items()}


def cmd_check(args, home, ask, tty):
    root = detect(args.project)
    snapshot = core.adapter_snapshot(root)
    config = snapshot.config
    rules = snapshot.rules
    report = {'mode': args.mode, 'project': str(root), 'executed': 'no project-controlled program',
              'writes': 'none', 'rules': {}, 'notChecked': {}}
    if args.analyzers:
        selected = selected_analyzers(rules)
        if not selected:
            raise ValueError('The adapter selects no analyzers; nothing was executed')
        authorize_analyzers(home, root, snapshot.proof)
        report['executed'] = ('pinned analyzers ' + ', '.join(selected)
                              + ' (node and the pinned parser file) under an approved adapter')
    failed = False
    if 'comments' in rules:
        analysis = {}
        found, unchecked = core.scan_comments(root, rules['comments'], args.mode, analysis, bool(args.analyzers),
                                              core.snapshot_guard(root, snapshot) if args.analyzers else None)
        report['rules']['comments'] = {'violations': found, 'unchecked': sorted(unchecked),
                                       'onUnchecked': rules['comments'].get('onUnchecked', 'report'),
                                       **({'analyzers': analysis} if analysis else {})}
        failed = bool(found) and args.mode != 'inventory'
    if 'restrictedApis' in rules:
        policy = rules['restrictedApis']
        advisories = []
        calls = core.scan_restricted_apis(root, policy, args.mode, advisories)
        report['rules']['restrictedApis'] = {'violations': calls, 'advisories': advisories,
                                             'apis': list(policy.get('apis', core.PYTHON_APIS))}
        failed = failed or (bool(calls) and args.mode != 'inventory')
    for name in ('exceptionHandlers', 'restrictedDelays'):
        if name in rules:
            advisories = []
            found = core.scan_python_rule(root, rules[name], name, args.mode, advisories)
            report['rules'][name] = {'violations': found, 'advisories': advisories}
            failed = failed or (bool(found) and args.mode != 'inventory')
    if core.BOUNDARIES in rules:
        advisories, analysis = [], {}
        found, unchecked = core.scan_source(root, rules[core.BOUNDARIES], args.mode, core.BOUNDARIES, advisories, analysis,
                                            bool(args.analyzers), core.snapshot_guard(root, snapshot) if args.analyzers else None)
        report['rules'][core.BOUNDARIES] = {'violations': found, 'advisories': advisories, 'unchecked': sorted(unchecked),
                                            'onUnresolved': rules[core.BOUNDARIES].get('onUnresolved', 'report'),
                                            **({'analyzers': analysis} if analysis else {})}
        failed = failed or (args.mode != 'inventory' and bool(found))
    for name in ('sha256', 'evidence'):
        if name in rules:
            report['notChecked'][name] = 'no ' + args.mode + ' semantics; the Stop hook and diagnose evaluate it'
    if 'checker' in config:
        report['notChecked']['checker'] = 'a custom checker has no inventory or staged semantics and is never run by check'
    # Findings and an incomplete analysis are different things: inventory may report findings and still exit 0, but a
    # selected and authorized analyzer that did not finish means the report is partial, which is an operational failure.
    incomplete = [f'analyzer {name} {state["status"]}: {state["message"]}'
                  for rule in ("comments", core.BOUNDARIES)
                  for name, state in report['rules'].get(rule, {}).get('analyzers', {}).items()
                  if args.analyzers and state['status'] not in ('ok', 'not-run')]
    if incomplete:
        report['analysisIncomplete'] = incomplete
    emit(report)
    if incomplete:
        print('dune: the analysis did not complete (' + '; '.join(incomplete) + '); the report above is partial', file=sys.stderr)
    return 1 if failed or incomplete else 0


def approval_reason(home, root, agent, proof, database=None):
    records = core.read_json(home / 'approvals.json', {}) if database is None else database
    if not isinstance(records, dict):
        raise ValueError('Invalid approvals database')
    key = core.approval_key(root, agent)
    recorded = records.get(key)
    if key in records and not isinstance(recorded, dict):
        raise ValueError('Invalid approval for ' + agent)
    if recorded is None:
        return 'missing'
    if recorded == proof:
        return 'current'
    same = {k: v for k, v in recorded.items() if k != 'dune:rule-contracts'} == \
           {k: v for k, v in proof.items() if k != 'dune:rule-contracts'}
    return 'stale: rule contract changed' if same else 'stale: adapter, checker or guidance changed'


UPDATE_ACTIONS = {'current': 'none', 'upgrade': 'dune update may replace it',
                  'downgrade': 'refused: the installed Core is newer than this CLI; run the newer dune',
                  'divergent': 'refused unless this Core is named with --accept-core: it lacks contracts the installed Core has',
                  'unordered': 'refused unless this Core is named with --accept-core: different bytes, no evidence which is newer'}


def installed_version(entry):
    try:
        return core.core_identity(Path(entry['core']).read_bytes())['version'] if entry else None
    except (OSError, SyntaxError, ValueError, RecursionError):
        return None


PREVIEW_ERRORS = (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError)


def unregistered_issues(agents):
    issues = []
    for agent in core.AGENTS:
        if agent in agents:
            continue
        path = agent_home(agent) / ('hooks.json' if agent == 'codex' else 'settings.json')
        try:
            if core.other_dune(core.settings(core.read_json(core.safe_path(path), {}))):
                issues.append(f'Unregistered {agent} Dune hook at {path}. Review manually.')
        except PREVIEW_ERRORS as error:
            issues.append(f'{agent} settings unreadable: {error}')
    return issues


def update_check(home, codex, claude, claude_projects, codex_projects, *, all_scopes=False, under_lock=False):
    """Read-only preview: nothing is written, locked or approved."""
    state = core.read_json(home / 'installation.json', {'agents': {}})
    if (not isinstance(state, dict) or not isinstance(state.get('agents'), dict)
            or not isinstance(state.get('claudeProjects', {}), dict)):
        raise ValueError('Invalid installation manifest')
    content = Path(core.__file__).read_bytes()
    current = core.digest(content)
    scopes = []

    issues = unregistered_issues(state['agents']) if all_scopes else []
    pending = core.recovery_state(home)
    locked = not under_lock and (home / 'operation.lock').exists()
    if pending or locked:
        issues.append('Pending recovery or operation lock. Inspect the writer and backups before updating.')

    def compared(scope, agent, path, entry, present=True):
        row = {'scope': scope, 'installedCore': None, 'installedVersion': None, 'relation': None,
               'coreStatus': None, 'updateAvailable': False, 'action': None, 'nativeReviewRequired': False}
        if not present:
            return row
        if agent not in core.AGENTS or not core.valid_registration(entry):
            if not all_scopes:
                raise ValueError('Invalid installation manifest entry for ' + scope)
            issues.append(scope + ': invalid registration')
            return {**row, 'relation': 'unordered', 'coreStatus': 'invalid-registration',
                    'action': 'Automatic recovery unsupported. Review the registration manually.'}
        try:
            target = path or Path(entry['path']).parent / ('hooks.json' if agent == 'codex' else 'settings.json')
            if not target.is_absolute():
                raise ValueError('Relative registration path')
            info = core.definition_status(home, target, entry, agent)
            status, relation = info['coreStatus'], info['coreRelation']
            action = UPDATE_ACTIONS[relation]
            row.update(installedCore=Path(entry['core']).parent.name, installedVersion=installed_version(entry),
                       coreStatus=status, relation=relation, definitionsIntact=info['definitionsIntact'],
                       interpreter=info['interpreter'], interpreterPresent=info['interpreterPresent'],
                       interpreterMatchesCli=info['interpreterMatchesCli'])
            if status in ('missing', 'modified', 'unavailable'):
                action = f'Registered Core {status}. Preserve the manifest and inspect the backup manually.'
                if status == 'missing' and Path(entry['core']) == core.safe_path(home) / 'releases' / current / 'core.py':
                    action = 'An authorized same-byte update can restore this exact missing target.'
            elif not info['definitionsIntact']:
                action = 'Inspect missing, modified, disabled or duplicate definitions and the pinned interpreter.'
            elif relation == 'current' and not info['interpreterMatchesCli']:
                action = 'Update changes the Python interpreter. Re-review native hooks.'
            if not info['definitionsIntact']:
                row['repairable'] = (info['bindingValid'] and not info['disableAllHooks']
                                     and not info['otherDuneDefinition']
                                     and all(count == 1 for count in info['registrations'].values())
                                     and (not info['interpreterPresent'] or status == 'missing'))
                issues.append(scope + ': ' + action)
            return {**row, 'action': action, 'updateAvailable': relation == 'upgrade' and info['definitionsIntact'],
                    'nativeReviewRequired': relation == 'upgrade' or not info['interpreterMatchesCli']}
        except PREVIEW_ERRORS as error:
            issues.append(scope + ': ' + str(error))
            return {**row, 'coreStatus': 'unavailable', 'action': 'Inspect settings: ' + str(error)}

    for agent, entry in sorted(state.get('agents', {}).items()):
        folder = {'codex': codex, 'claude': claude}.get(agent)
        if all_scopes or folder:
            path = folder / ('hooks.json' if agent == 'codex' else 'settings.json') if folder else None
            scopes.append(compared('global ' + agent, agent, path, entry))
    local = state.get('claudeProjects', {})
    for root in claude_projects:
        scopes.append(compared(f'claude project {root}', 'claude', Path(root) / '.claude/settings.local.json',
                               local.get(str(root)), str(root) in local))
    for root in codex_projects:
        scopes.append(compared(f'codex guidance {root}', 'codex', None, None, False))

    roots = {Path(r) for r in (*claude_projects, *codex_projects)}
    records = core.read_json(home / 'approvals.json', {})
    if not isinstance(records, dict):
        raise ValueError('Invalid approvals database')
    for key in records:
        agent, _, name = key.partition(':')
        if agent not in core.AGENTS or not Path(name).is_absolute():
            issues.append('Invalid approval key. Review the database manually.')
            continue
        if all_scopes or not (claude_projects or codex_projects):
            roots.add(Path(name))
    projects = []
    for root in sorted(roots):
        item = {'root': str(root)}
        try:
            if not root.is_absolute() or not root.is_dir() or core.project_root(root) != root:
                raise ValueError('Exact worktree unavailable. If permanently deleted, review dune release --project ' + str(root))
            if not core.adapter_present(root):
                if core.governed(home, root):
                    raise ValueError('Governed adapter missing')
                item['adapter'] = 'absent'
            else:
                snapshot = core.adapter_snapshot(root)
                proof = snapshot.proof
                item.update(adapter='compatible', adapterSha256=core.digest(snapshot.raw),
                            proofSha256=core.digest(core.encode(proof)), rules=sorted(snapshot.rules))
                item['approval'] = {a: approval_reason(home, root, a, proof, records) for a in core.AGENTS}
                item['reapprovalRequired'] = [a for a, s in item['approval'].items() if s.startswith('stale')]
        except PREVIEW_ERRORS as error:
            item.update(adapter='incompatible: ' + str(error), error=str(error))
            issues.append(str(root) + ': ' + str(error))
            for scope in scopes:
                if scope['scope'] in (f'claude project {root}', f'codex guidance {root}'):
                    scope.update(updateAvailable=False, action='Review project: ' + str(error))
        projects.append(item)
    return {'versions': versions(), 'availableCore': current, 'cliWarnings': path_report()['warnings'],
            'scopes': scopes, 'projects': projects, 'issues': issues, 'previewComplete': not issues,
            'recoveryRequired': pending, 'operationLockPresent': locked,
            'nativeReviewRequired': any(s['nativeReviewRequired'] for s in scopes), 'writes': 'none (read-only preview)'}


def describe(root, agent, home, snapshot=None):
    """The review text, built from one validated adapter snapshot: what is shown is what the proof covers."""
    snapshot = snapshot or core.adapter_snapshot(root)
    checker, timeout, proof, config = snapshot.checker, snapshot.timeout, snapshot.proof, snapshot.config
    lines = [f'Approve {agent} hook execution for {root}',
             f'status now: {approval_reason(home, root, agent, proof)}', 'files covered by this approval:']
    lines += [f'  {name}  sha256 {sha}' for name, sha in proof.items()]
    contracts = {n: core.RULES[n]['contract'] for n in config.get('rules', {})}
    lines.append(f'rule contracts: {contracts or "none"}')
    analyzers = {n: core.ANALYZERS[n]['contract'] for n in selected_analyzers(config.get('rules', {}))}
    if analyzers:
        lines.append(f'analyzer contracts: {analyzers}')
    lines.append(f'checker: {checker.name if checker else "none (built-in rules only)"}; timeout {timeout}s')
    rules = config.get('rules', {})
    if 'comments' in rules:
        rule = rules['comments']
        lines.append(f"comments: base {rule['base']}; include {rule.get('include', ['*'])}; exclude {rule.get('exclude', [])}"
                     + (f"; unchecked languages: {rule['onUnchecked']}" if 'onUnchecked' in rule else ''))
        for analyzer, pin in rule.get('analyzers', {}).items():
            lines.append(f"EXECUTES PROJECT CODE: analyzer {analyzer} runs node with {pin['parser']} file sha256 {pin['sha256']} "
                         f"over changed {', '.join(core.ANALYZERS[analyzer]['suffixes'])} files at every Stop")
    if core.BOUNDARIES in rules:
        policy = rules[core.BOUNDARIES]
        lines.append(f"dependencyBoundaries: base {policy['base']}; include {policy.get('include', ['*'])}; exclude {policy.get('exclude', [])}; "
                     f"on unresolved imports: {policy.get('onUnresolved', 'report')}")
        for item in policy['boundaries']:
            lines.append(f"  boundary {item['name']}: {item['from']} must not import {item['forbid']}" + (f" except {item['allow']}" if 'allow' in item else ''))
        for analyzer, pin in policy.get('analyzers', {}).items():
            lines.append(f"EXECUTES PROJECT CODE: analyzer {analyzer} runs node with {pin['parser']} file sha256 {pin['sha256']} "
                         f"over changed {', '.join(core.ANALYZERS[analyzer]['suffixes'])} files at every Stop")
    if 'restrictedApis' in rules:
        policy = rules['restrictedApis']
        lines.append(f"restrictedApis: Python {list(policy.get('apis', core.PYTHON_APIS))}; base {policy['base']}; "
                     f"include {policy.get('include', ['*'])}; exclude {policy.get('exclude', [])}")
    for name in ('exceptionHandlers', 'restrictedDelays'):
        if name in rules:
            policy = rules[name]
            lines.append(f"{name}: base {policy['base']}; include {policy.get('include', ['*'])}; "
                         f"exclude {policy.get('exclude', [])}")
    if 'sha256' in rules:
        lines.append(f"sha256 protects {len(rules['sha256'])} file(s):")
        lines += [f'  {name}  {sha}' for name, sha in rules['sha256'].items()]
        mismatched = core.check_sha256(root, rules['sha256'])
        lines += ['  WARNING ' + item for item in mismatched]
    for analyzer, state in core.analyzer_readiness(root, selected_analyzers(rules)).items():
        if state['problem']:
            lines.append(f"  WARNING analyzer {analyzer} cannot run here: {state['problem']}; every affected file would be blocked")
    for entry in rules.get('evidence', []):
        lines.append(f"evidence {entry['record']}: runs `{' '.join(entry['command'])}` over {entry['covers']}")
    lines.append('Approval lets the Stop hook enforce these rules and lets `dune record` run the commands above.')
    lines.append('Native Codex/Claude trust is separate and is not granted here.')
    return '\n'.join(lines), proof, checker


def cmd_approve(args, home, ask, tty):
    root = detect(args.project)
    snapshot = core.adapter_snapshot(root)
    text, proof, checker = describe(root, args.agent, home, snapshot)
    print(text)
    if not tty:
        raise ValueError('Approval needs an interactive terminal; nothing was approved')
    if ask('Type "approve" to approve: ').strip() != 'approve':
        print('Not approved.')
        return 1
    emit(core.approve(home, root, args.agent, proof['.dune-hook.json'],
                      proof[str(checker.relative_to(root))] if checker else None, expected=proof, confirmed=snapshot))
    return 0


def cmd_record(args, home, ask, tty):
    response = core.record_evidence(home, detect(args.project), args.agent)
    emit(response)
    return 1 if any(response['recorded'].values()) else 0


def cmd_release(args, home, ask, tty):
    if args.project is None:
        root = core.stop_root(Path.cwd(), home)
        if root is None:
            raise ValueError('Specify the exact project root to release')
    else:
        root = args.project
    emit(core.release(home, root, explicit=args.project is not None))
    return 0


def launchers():
    """Every `dune` a shell could start, in PATH order. Files are only looked up; relative entries are skipped."""
    windows = os.name == 'nt'
    names = ['dune' + e.lower() for e in os.environ.get('PATHEXT', '.COM;.EXE;.BAT;.CMD').split(';')
             if e.lower() in ('.com', '.exe', '.bat', '.cmd')] if windows else ['dune']
    found = {}
    for entry in os.environ.get('PATH', '').split(os.pathsep):
        entry = entry.strip('"') if windows else entry
        if not entry or not core.absolute_entry(entry):
            continue
        for name in names:
            path = Path(entry, name)
            if path.is_file() and (windows or os.access(path, os.X_OK)):
                found.setdefault(os.path.normcase(os.path.abspath(path)), path)
    return list(found.values())


def launcher_cores(launcher):
    """core.py files a launcher can lead to, from the npm and pip folder layouts and its interpreter line. Runs nothing."""
    def packages(prefix):
        return [prefix / 'site-packages', prefix / 'Lib/site-packages', *prefix.glob('lib/python3*/site-packages')]
    inside = Path('@gammahh/dune/python')
    folder, real = launcher.parent, Path(os.path.realpath(launcher))
    places = [folder / 'node_modules' / inside, folder.parent / 'lib/node_modules' / inside, real.parent.parent / 'python',
              *packages(folder.parent)]
    with launcher.open('rb') as stream:
        data = stream.read(4 * 1024 * 1024)
    lines = re.findall(rb'#!\s*"?([^"\r\n\0]*python[^"\r\n\0]*)', data, re.I)
    if lines:
        interpreter = Path(lines[-1].decode('utf-8', 'replace').strip())
        if interpreter.is_absolute():
            places += packages(interpreter.parent) + packages(interpreter.parent.parent)
    files = {os.path.realpath(p / 'dune_hooks/core.py') for p in places if (p / 'dune_hooks/core.py').is_file()}
    return sorted(files)


OTHER_CLI = {'current': 'same', 'upgrade': 'newer', 'downgrade': 'older'}


def describe_launcher(launcher, running):
    item = {'command': str(launcher), 'core': None, 'version': None, 'coreSha256': None, 'comparedWithThisCli': 'unresolved'}
    try:
        copies = {core.digest(data): (path, data) for path in launcher_cores(launcher) for data in [Path(path).read_bytes()]}
    except OSError:
        copies = {}
    if len(copies) != 1:
        return {**item, 'comparedWithThisCli': 'ambiguous'} if copies else item
    (sha, (path, data)), = copies.items()
    try:
        item['version'] = core.core_identity(data)['version']
    except (SyntaxError, ValueError, RecursionError):
        pass
    relation = core.core_relation(running, data)
    return {**item, 'core': path, 'coreSha256': sha, 'comparedWithThisCli': OTHER_CLI.get(relation, relation)}


def distribution():
    """The published package this CLI was loaded from: npm, pip, or source when neither owns these files."""
    package = Path(core.__file__).resolve().parent
    manifest = package.parent.parent / 'package.json'
    try:
        info = core.read_json(manifest, {})
        if isinstance(info, dict) and info.get('name') == '@gammahh/dune' and (manifest.parent / 'MANIFEST.json').is_file():
            return {'kind': 'npm', 'name': info['name'], 'version': info.get('version')}
        owner = importlib.metadata.distribution('dune-agent-hooks')
        if Path(owner.locate_file('dune_hooks')).resolve() == package:
            return {'kind': 'pip', 'name': 'dune-agent-hooks', 'version': owner.version}
    except (OSError, ValueError, importlib.metadata.PackageNotFoundError):
        pass
    return {'kind': 'source', 'name': None, 'version': None}


def aligned_distribution(owner):
    from . import __version__
    expected = re.sub(r'-rc\.(\d+)$', r'rc\1', core.VERSION) if owner['kind'] == 'pip' else core.VERSION
    return __version__ == core.VERSION and (owner['kind'] == 'source' or expected == owner['version'])


_forward_origin = None


def path_report():
    running = Path(core.__file__).read_bytes()
    installations = [describe_launcher(launcher, running) for launcher in launchers()]
    warnings = []
    if len(installations) > 1:
        warnings.append(f'{len(installations)} dune commands are on PATH; first absolute candidate: ' + installations[0]['command'])
    if installations and installations[0]['comparedWithThisCli'] != 'same':
        first = installations[0]
        warnings.append(f"`dune` on PATH is not this CLI ({first['comparedWithThisCli']}: {first['command']}, version "
                        f"{first['version'] or 'unknown'}, Core {(first['coreSha256'] or 'unknown')[:12]}); this CLI is Core "
                        f'{core.VERSION} {core.digest(running)[:12]}. An older dune keeps its own behaviour, including offering '
                        'its older Core as an update; call the intended one by its full path')
    for entry in installations[1:]:
        if entry['comparedWithThisCli'] != 'same':
            warnings.append(f"Additional CLI ({entry['comparedWithThisCli']}): {entry['command']}")
    found = shutil.which('dune')
    if found and (not installations or Path(found).absolute() != Path(installations[0]['command']).absolute()):
        warnings.append('PATH resolution differs from the absolute candidates. Use a reviewed absolute launcher.')
    owner = distribution()
    launcher = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] not in ('', '-c', '-m') else None
    if _forward_origin:
        launcher = _forward_origin['launcher']
        owner = {'kind': 'managed-slot', 'name': 'dune-agent-hooks', 'version': core.VERSION}
    if not aligned_distribution(owner):
        warnings.append('Package, CLI or Core versions differ. Repair the installation before updating.')
    folders = {sysconfig.get_path('scripts'), sysconfig.get_path('scripts', os.name + '_user')}
    report = {'onPath': bool(found), 'command': found, 'scriptsDirectories': sorted(folders),
              'running': {'launcher': launcher,
                          'interpreter': sys.executable, 'core': str(Path(core.__file__).resolve()), 'version': core.VERSION,
                          'coreSha256': core.digest(running), 'distribution': owner,
                          'cliSha256': core.digest(Path(__file__).read_bytes()),
                          'packageAligned': aligned_distribution(owner)},
              'installations': installations, 'duplicates': len(installations) > 1, 'warnings': warnings}
    if _forward_origin:
        report['running']['bootstrapDistribution'] = _forward_origin['bootstrap']
    if not found:
        report['hint'] = 'dune is not on PATH; add one of scriptsDirectories (tools/Install-Dune.ps1 -CheckOnly explains)'
    return report


def pin_problem(root, name, pinned):
    try:
        data = core.project_file(root, name).read_bytes()
    except (OSError, ValueError):
        return 'missing'
    if core.digest(data) == pinned:
        return None
    unix = data.replace(b'\r\n', b'\n')
    if pinned in (core.digest(unix), core.digest(unix.replace(b'\n', b'\r\n'))):
        return 'line-endings'
    return 'changed'


def npm_folder(root, command):
    if command[0] not in ('npm', 'npx', 'node'):
        return None
    return (root / command[command.index('--prefix') + 1]) if '--prefix' in command[:-1] else root


def deployment(home, root):
    """Read-only cross-machine view: governance baseline, local trust and missing prerequisites."""
    state = core.read_json(home / 'installation.json', {'agents': {}})
    active = sorted(set(state.get('agents', {})) | ({'claude'} if str(root) in state.get('claudeProjects', {}) else set()))
    report = {'root': str(root), 'approval': {a: core.governance(home, root, a)['approval'] for a in core.AGENTS},
              'issues': [], 'next': []}
    mode = core.clone_mode(root)
    if mode == 'partial':
        report['next'].append('Partial clone: run dune check for the intended scope. Stop and CLI require '
                              'local objects and never fetch. Restore missing objects manually before deployment.')
    elif mode == 'unknown':
        report['issues'].append('Git clone type unknown. Verify local Git configuration and run dune check.')
    try:
        report['tracking'] = adapter_tracking(root)
    except (TrackingError, OSError, subprocess.SubprocessError) as error:
        report['tracking'] = tracking_unknown(str(error))
        report['issues'].append(report['tracking']['message'])
    if not core.adapter_present(root):
        report['adapter'] = 'absent'
        return report
    issues = report['issues']
    try:
        core.adapter(root)
        rules = core.read_json(root / '.dune-hook.json').get('rules', {})
    except (OSError, ValueError, KeyError, TypeError) as error:
        report['adapter'] = 'invalid'
        issues.append('adapter invalid: ' + str(error))
        return report
    report['adapter'] = 'valid'
    if 'comments' in rules and not core.has_commit(root, rules['comments']['base']):
        try:
            shallow = core.git_output(root, 'rev-parse', '--is-shallow-repository').strip() == b'true'
        except subprocess.SubprocessError as error:
            shallow = False
            issues.append('shallow status unknown: ' + str(error))
        issues.append(f"git history: comments base {rules['comments']['base'][:12]} is unavailable"
                      + ('; shallow clone, ask the owner to authorize and run `git fetch --unshallow`' if shallow else '; fetch the full history'))
    if 'restrictedApis' in rules and not core.has_commit(root, rules['restrictedApis']['base']):
        issues.append(f"git history: restrictedApis base {rules['restrictedApis']['base'][:12]} is unavailable; fetch the full history")
    for name in ('exceptionHandlers', 'restrictedDelays'):
        if name in rules and not core.has_commit(root, rules[name]['base']):
            issues.append(f"git history: {name} base is unavailable; fetch the full history")
    for name, pinned in sorted(rules.get('sha256', {}).items()):
        problem = pin_problem(root, name, pinned)
        if problem == 'line-endings':
            issues.append(f'{name}: sha256 differs only by line endings (CRLF/LF); fix the checkout eol settings, do not re-pin')
        elif problem:
            issues.append(f'{name}: sha256 {problem}; restore it (changing the pin needs re-approval)')
    entries = rules.get('evidence', [])
    for entry in entries:
        program = entry['command'][0]
        if core.find_program(root, program) is None:
            where = 'under the project' if '/' in program or '\\' in program else 'on PATH'
            issues.append(f"dependency missing: `{program}` is not found {where} (needed by {entry['record']})")
        folder = npm_folder(root, entry['command'])
        if folder and (folder / 'package.json').is_file() and not (folder / 'node_modules').is_dir():
            relative = folder.relative_to(root).as_posix()
            issues.append(f"dependency missing: {'' if relative == '.' else relative + '/'}node_modules is absent; "
                          'install the project dependencies (e.g. npm ci)')
    if entries:
        try:
            issues += core.check_evidence(root, entries)
        except subprocess.SubprocessError as error:
            issues.append('evidence unavailable: ' + str(error))
    for agent in active:
        if report['approval'][agent] in ('missing', 'stale'):
            report['next'].append(f'dune approve --agent {agent}')
    if entries and any(i.startswith(tuple(e['record'] for e in entries)) for i in issues) and active:
        report['next'].append(f'dune record --agent {active[0]}')
    return report


def cmd_diagnose(args, home, ask, tty):
    if args.all:
        try:
            result = core.diagnose(home)
        except PREVIEW_ERRORS as error:
            # A broken shared database invalidates the overview. Preserve independent CLI evidence.
            emit({'versions': versions(), 'cli': path_report(), 'overviewComplete': False,
                  'installationIssues': [str(error)], 'acceptance': 'incomplete', 'writes': 'none'})
            return 1
    else:
        start = Path(args.project or '.').resolve()
        codex, claude, claude_projects, _ = core.registered(home, reporting=True)
        if not start.is_dir():
            raise ValueError('Not inside a Git repository or worktree: ' + str(start))
        marker = core.repository_marker(start)
        try:
            if marker is None:
                root = detect(start)
            else:
                root = core.project_root(start, required=True)
                if root != marker:
                    raise TrackingError('Git resolved a different root from the nearest repository metadata')
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            if marker is None:
                raise
            local = [p for p in claude_projects if Path(p) == marker]
            result = core.diagnose(home, codex, claude, claude_projects=local)
            detail = error.stderr if isinstance(error, subprocess.CalledProcessError) else str(error)
            tracking = tracking_unknown(detail.strip() or str(error))
            result['deployment'] = {'root': str(marker), 'adapter': 'unavailable',
                                    'approval': {agent: 'unavailable' for agent in core.AGENTS},
                                    'issues': [tracking['message']], 'tracking': tracking, 'next': []}
        else:
            local = [p for p in claude_projects if Path(p) == root]
            result = core.diagnose(home, codex, claude, root, local)
            result['deployment'] = deployment(home, root)
    result['cli'] = path_report()
    result['installationIssues'] = []
    if result.get('installationSchema') == 1 and (result['agents'] or result.get('claudeProjects')):
        result['installationIssues'].append('Legacy schema 1 permits historical writers. Review the CLI and all scopes before migration.')
    for label, details in [*result.get('agents', {}).items(), *result.get('claudeProjects', {}).items()]:
        if details.get('coreRelation') == 'upgrade':
            result['installationIssues'].append(label + ': registered Core is older than this CLI. Possible downgrade. '
                                                'Check the approved SHA-256 and native trust before updating.')
        if not details.get('definitionsIntact') or details.get('interpreter') != sys.executable:
            result['installationIssues'].append(label + ': review the native hook, interpreter and registered Core.')
    if result.get('recoveryRequired') or result.get('operationLockPresent'):
        result['installationIssues'].append('Check writer ownership and the interrupted transaction before updating.')
    if args.all:
        result['installationIssues'].extend(unregistered_issues(result['agents']))
    if 'deployment' in result:
        result['deployment']['issues'].extend(result['installationIssues'])
    result['versions'] = versions()
    emit(result)
    return 0


def parser():
    top = argparse.ArgumentParser(prog='dune', description=__doc__)
    top.add_argument('--version', action='version', version=core.VERSION)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--home', type=Path, help='Dune state (default ~/.dune-hooks)')
    where = argparse.ArgumentParser(add_help=False)
    where.add_argument('--agent', choices=core.AGENTS)
    group = where.add_mutually_exclusive_group()
    group.add_argument('--global', dest='global_scope', action='store_true', help="the agent's user-level hooks")
    group.add_argument('--project', nargs='?', const='.', help='one Git/worktree root (default: the current one)')
    where.add_argument('--agent-home', type=Path, help='override the agent home for --global')
    current = argparse.ArgumentParser(add_help=False)
    current.add_argument('--project', help='Git/worktree root (default: the current one)')
    sub = top.add_subparsers(dest='command', required=True)
    init = sub.add_parser('init', parents=[common, current], help='draft .dune-hook.json for this project')
    init.add_argument('--write', action='store_true', help='create the files without the interactive prompt')
    init.add_argument('--skip', action='append', default=[], choices=['comments', 'sha256', 'evidence'])
    init.add_argument('--pin', action='append', default=[], help='extra file glob to protect with sha256')
    init.add_argument('--unpin', action='append', default=[], help='file glob to leave out of the sha256 proposal')
    init.add_argument('--comments-exclude', action='append', default=[], help='file glob the comments rule skips')
    for name in ('install', 'update', 'migrate', 'remove'):
        item = sub.add_parser(name, parents=[common, where])
        if name != 'remove':
            item.add_argument('--accept-core', metavar='SHA256', help='let exactly this CLI Core replace an installed Core whose '
                              'order is unknown. Blocks known downgrades. Missing or modified bytes require recovery.')
        if name in ('update', 'migrate'):
            item.add_argument('--plan-id', help='require this exact preview (required to create or migrate)')
            item.add_argument('--inspect-root', type=Path, action='append', default=[], help='additional project to audit')
            item.add_argument('--all', action='store_true', help='every scope recorded in this Dune home')
            item.add_argument('--check', action='store_true', help='read-only preview of the update')
    audit = sub.add_parser('inventory', parents=[common], help='inspect registrations, profiles and explicit roots')
    audit.add_argument('--inspect-root', type=Path, action='append', default=[])
    audit.add_argument('--codex-home', type=Path)
    audit.add_argument('--claude-home', type=Path)
    status = sub.add_parser('recovery', parents=[common], help='inspect recoverability without changing files')
    status.add_argument('--backup', type=Path, required=True)
    upgrade = sub.add_parser('upgrade', help='check or switch to a signed release or an independently pinned wheel')
    upgrade.set_defaults(home=None)
    upgrade.add_argument('--check', action='store_true')
    upgrade.add_argument('--version')
    upgrade.add_argument('--manifest', type=Path)
    upgrade.add_argument('--pin', help='independent SHA-256 of the approved release manifest')
    upgrade.add_argument('--wheel', type=Path)
    upgrade.add_argument('--plan-id')
    upgrade.add_argument('--channel', choices=('stable', 'preview'), help='signed release channel (default stable)')
    upgrade.add_argument('--bundle', type=Path, help='folder with a signed release, verified without network access')
    upgrade.add_argument('--rollback', metavar='TRANSACTION')
    upgrade.add_argument('--status', action='store_true')
    restore = sub.add_parser('restore', parents=[common, where], help='roll back one backup after closing all Codex and Claude sessions')
    restore.add_argument('--backup', type=Path, required=True)
    restore.add_argument('--all', action='store_true', help='the scopes recorded in this Dune home (batch update)')
    sub.add_parser('rules', parents=[common], help='built-in rules, supported scope and contract versions')
    policy = sub.add_parser('policy', parents=[common, current], help='read-only capability discovery and policy proposal review')
    policy.add_argument('operation', choices=['discover', 'review', 'inspect', 'history', 'compare', 'rollback', 'compat',
                                              'analyzers', 'syntax'])
    policy.add_argument('--file', help='project-relative JavaScript-family file (syntax comparison)')
    policy.add_argument('--proposal', type=Path, help='schema 1 or 2 proposal JSON, required for review')
    policy.add_argument('--rule', help='rule name (history filter, rollback target)')
    policy.add_argument('--from', dest='from_rev', help='revision: compare start, rollback source')
    policy.add_argument('--to', dest='to_rev', help='compare end (default: the working tree)')
    policy.add_argument('--max-count', dest='max_count', type=int, help='history entries, 1-500 (default 50)')
    check = sub.add_parser('check', parents=[common, current], help='read-only source checks: normal, inventory or staged')
    check.add_argument('--mode', choices=core.MODES, default='normal')
    check.add_argument('--analyzers', action='store_true',
                       help='also run the analyzers the approved adapter selects (executes the pinned project parser)')
    for name in ('approve', 'record'):
        item = sub.add_parser(name, parents=[common, current])
        item.add_argument('--agent', choices=core.AGENTS, required=True)
    sub.add_parser('release', parents=[common, current], help='end governance of this project')
    diagnose = sub.add_parser('diagnose', parents=[common, current])
    diagnose.add_argument('--all', action='store_true', help='every scope recorded in this Dune home')
    return top


ACCEPTS = {'discover': set(), 'review': {'proposal'}, 'inspect': set(), 'compat': set(), 'analyzers': set(),
           'history': {'rule', 'max_count'}, 'compare': {'from_rev', 'to_rev'}, 'rollback': {'rule', 'from_rev'},
           'syntax': {'file', 'from_rev'}}


def analyzer_report(root, home):
    """Availability and selection of analyzers. Authorization is reported separately and nothing is executed."""
    snapshot = core.adapter_snapshot(root) if core.adapter_present(root) else None
    selected = selected_analyzers(snapshot.rules) if snapshot else {}
    parsers = core.parser_report(root)
    node, node_message = core.trusted_node(root)
    proof = snapshot.proof if snapshot else None
    return {'project': str(root), 'protocol': core.ANALYZER_PROTOCOL,
            'analyzers': {name: {'contract': item['contract'], 'version': item['version'], 'suffixes': list(item['suffixes']),
                                 'capabilities': list(item['capabilities']), 'parsers': list(item['parsers']),
                                 'executesProjectCode': True, 'optIn': True} for name, item in core.ANALYZERS.items()},
            'node': {'available': node is not None, 'path': node, 'message': node_message},
            'parsers': parsers,
            'selected': {name: {**pin, 'pinMatchesInstalledFile': (parsers.get(f'{name}:{pin["parser"]}') or {}).get('sha256') == pin['sha256']}
                         for name, pin in selected.items()},
            'authorization': {agent: approval_reason(home, root, agent, proof) for agent in core.AGENTS} if proof else None,
            'meaning': {'available': 'Node and a CommonJS parser file exist; discovery reads package metadata only',
                        'selected': 'rules.comments.analyzers or rules.dependencyBoundaries.analyzers in the adapter, with the parser file SHA-256 it may load',
                        'authorized': 'the current adapter proof is approved; a pin that no longer matches runs nothing'},
            'executed': 'no project-controlled program', 'writes': 'none', 'approvalGranted': False}


def syntax_report(root, home, name, revision):
    from . import lifecycle
    snapshot = core.adapter_snapshot(root) if core.adapter_present(root) else None
    pins = ({n: p for n, p in selected_analyzers(snapshot.rules).items() if 'syntax' in core.ANALYZERS[n]['capabilities']}
            if snapshot else None)
    if not pins:
        raise ValueError('The adapter selects no analyzers; nothing was executed')
    authorize_analyzers(home, root, snapshot.proof)
    relative = core.relative_name(name)
    after = core.project_file(root, relative).read_bytes()
    commit = lifecycle.resolve_commit(root, revision or 'HEAD')
    oid = core.tree_files(root, commit).get(relative)
    if oid is None:
        raise ValueError(f'{relative} is not a regular file at {commit[:12]}')
    result = core.syntax_compare(root, pins, relative, core.git_output(root, 'cat-file', 'blob', oid), after,
                                 core.snapshot_guard(root, snapshot))
    return {'project': str(root), 'file': relative, 'revision': commit, **result,
            'comparison': 'parser syntax tree with positions, comments and non-directive string statements ignored',
            'limitation': 'equal normalized syntax is not evidence of equal behaviour, types, evaluation order or runtime effects',
            'executed': 'pinned analyzer under an approved adapter', 'writes': 'none', 'approvalGranted': False}


def cmd_policy(args, home, ask, tty):
    from . import lifecycle, proposals
    root = detect(args.project)
    given = {name for name in ('proposal', 'rule', 'from_rev', 'to_rev', 'max_count', 'file') if getattr(args, name) is not None}
    if args.operation == 'discover' and args.proposal:
        raise ValueError('discover does not accept a proposal')
    if given - ACCEPTS[args.operation]:
        raise ValueError(f'policy {args.operation} does not accept: ' + ', '.join(sorted(given - ACCEPTS[args.operation])))
    if args.operation == 'discover':
        emit(proposals.discover(root, home))
    elif args.operation == 'review':
        if not args.proposal:
            raise ValueError('review requires --proposal')
        emit(proposals.review(root, home, core.read_json(args.proposal)))
    elif args.operation == 'inspect':
        emit(lifecycle.inspect(root, home))
    elif args.operation == 'compat':
        emit(lifecycle.compat(root, home))
    elif args.operation == 'analyzers':
        emit(analyzer_report(root, home))
    elif args.operation == 'syntax':
        if not args.file:
            raise ValueError('syntax requires --file')
        report = syntax_report(root, home, args.file, args.from_rev)
        emit(report)
        return 0 if report['status'] == 'ok' else 1
    elif args.operation == 'history':
        emit(lifecycle.history(root, args.rule, 50 if args.max_count is None else args.max_count))
    elif args.operation == 'compare':
        if not args.from_rev:
            raise ValueError('compare requires --from')
        emit(lifecycle.compare(root, args.from_rev, args.to_rev))
    else:
        if not args.rule or not args.from_rev:
            raise ValueError('rollback requires --rule and --from')
        emit(lifecycle.rollback_draft(root, home, args.rule, args.from_rev))
    return 0


def cmd_inventory(args, home, ask, tty):
    from . import updates
    emit(updates.inventory(home, args))
    return 0


def cmd_recovery(args, home, ask, tty):
    from . import updates
    emit(updates.recovery(home, args.backup))
    return 0


COMMANDS = {'migrate': cmd_install, 'inventory': cmd_inventory, 'recovery': cmd_recovery, 'policy': cmd_policy, 'init': cmd_init, 'install': cmd_install, 'update': cmd_install, 'remove': cmd_install,
            'restore': cmd_restore, 'rules': cmd_rules, 'check': cmd_check, 'approve': cmd_approve, 'record': cmd_record, 'release': cmd_release,
            'diagnose': cmd_diagnose}


def main(argv=None, ask=input, interactive=None, *, bootstrap=True):
    use_utf8()
    argv = list(sys.argv[1:] if argv is None else argv)
    if bootstrap:
        from . import upgrade
        try:
            if argv[:1] == ['upgrade']:
                return upgrade.run(parser().parse_args(argv), ask, interactive)
            with upgrade.command_lock(argv):
                recovery = bool(argv and argv[0] in (*upgrade.READ_RECOVERY, 'restore'))
                active = upgrade.active_slot(recovery=recovery)
                if active:
                    return upgrade.forward(active, argv)
                return _dispatch(argv, ask, interactive)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
            print('dune: ' + str(error) + '. Inspect dune upgrade --status', file=sys.stderr)
            return 1
    return _dispatch(argv, ask, interactive)


def _dispatch(argv, ask, interactive):
    """Run one selected command without re-entering the public CLI entry point."""
    args = parser().parse_args(argv)
    tty = sys.stdin.isatty() if interactive is None else interactive
    try:
        home = core.safe_path(args.home or default_home())
        return COMMANDS[args.command](args, home, ask, tty)
    except (KeyboardInterrupt, EOFError):
        print('dune: no confirmation received; nothing was changed' if args.command in ('approve', 'init') else
              'dune: interrupted. Inspect dune diagnose --all for incomplete transactions before retrying.', file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError) as error:
        print('dune: ' + str(error), file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
