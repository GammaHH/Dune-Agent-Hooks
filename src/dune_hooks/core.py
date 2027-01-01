"""Shared Dune core, derived from verified v1 seed; see docs/migration.md."""
import argparse
from collections import Counter, deque
import ast
import copy
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from difflib import SequenceMatcher
from fnmatch import fnmatchcase
import hashlib
import io
import json
import os
import posixpath
from pathlib import Path, PureWindowsPath
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tokenize
import tomllib
from typing import NamedTuple, Optional

VERSION = '0.3.0-rc.4'
MANIFEST_SCHEMA = 2
EVENTS = ('Stop', 'SubagentStop')
AGENTS = ('codex', 'claude')
BEGIN, END = '<!-- dune-hooks:begin -->', '<!-- dune-hooks:end -->'
DOCUMENTS = {'claude': 'CLAUDE.md', 'codex': 'AGENTS.md'}
COMMENTED = ('.py', '.java', '.go')
UNCHECKED = ('.js', '.cjs', '.mjs', '.jsx', '.ts', '.cts', '.mts', '.tsx', '.ps1', '.psm1', '.c', '.h', '.cc',
             '.cpp', '.hpp', '.cs', '.rs', '.rb', '.sh', '.kt', '.swift', '.php', '.lua', '.sql', '.bat', '.cmd')
JS_FAMILY = ('.js', '.cjs', '.mjs', '.jsx', '.ts', '.cts', '.mts', '.tsx')
ANALYZER_PROTOCOL = 1
ANALYZERS = {'js-family': {'contract': 3, 'version': '1.1.0', 'suffixes': JS_FAMILY,
                           'capabilities': ('comments', 'syntax', 'imports'), 'parsers': ('@babel/parser',)}}
ANALYZER_LIMITS = {'files': 100, 'bytes': 8 * 1024 * 1024, 'file': 2 * 1024 * 1024, 'seconds': 20,
                   'budget': 30, 'output': 16 * 1024 * 1024, 'parser': 16 * 1024 * 1024,
                   'request': 10 * 1024 * 1024, 'stderr': 64 * 1024, 'grace': 2}
ADAPTER_SCHEMA = 1
MODES = ('normal', 'inventory', 'staged')
UNCHECKED_POLICIES = ('report', 'block')
PYTHON_APIS = ('eval', 'exec')
PYTHON_RULES = ('restrictedApis', 'exceptionHandlers', 'restrictedDelays')
BOUNDARIES = 'dependencyBoundaries'
BOUNDARY_LIMITS = {'boundaries': 100, 'patterns': 200, 'aliases': 50, 'roots': 20, 'specifier': 300}
RULES = {'exceptionHandlers': {'contract': 1, 'modes': MODES},
         'restrictedDelays': {'contract': 1, 'modes': MODES},
         'restrictedApis': {'contract': 1, 'modes': MODES},
         'comments': {'contract': 2, 'enforced': COMMENTED, 'reported': UNCHECKED,
                      'modes': MODES, 'onUnchecked': UNCHECKED_POLICIES},
         'dependencyBoundaries': {'contract': 1, 'modes': MODES, 'onUnresolved': UNCHECKED_POLICIES},
         'sha256': {'contract': 1, 'modes': ('normal',)}, 'evidence': {'contract': 1, 'modes': ('normal',)}}
C_TOKENS = re.compile(r'"""(?:\\.|[^\\])*?"""|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`[^`]*`'
                      r'|(?P<comment>//[^\n]*|/\*.*?\*/)', re.DOTALL)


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


RELEASE = re.compile(r'(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?')


def release_key(version):
    """Sortable form of MAJOR.MINOR.PATCH[-PRERELEASE] (a pre-release sorts before its release), or None."""
    match = RELEASE.fullmatch(version) if isinstance(version, str) else None
    if match is None:
        return None
    parts = [(0, int(p), '') if p.isdigit() else (1, 0, p) for p in (match[4] or '').split('.') if p]
    return tuple(int(n) for n in match.groups()[:3]) + ((0, parts) if match[4] else (1, []),)


def core_identity(data):
    """Declared version and contracts of a Core, from its source text. Nothing is imported or run."""
    # Pre-analyzer 0.1.0 releases (including 504ddbea) have no ANALYZERS declaration.
    found = {'VERSION': None, 'ADAPTER_SCHEMA': None, 'RULES': None, 'ANALYZERS': {}}
    declared = set()
    for node in ast.parse(data).body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id in found):
            continue
        name = node.targets[0].id
        if name in declared:
            raise ValueError('Duplicate Core identity field: ' + name)
        declared.add(name)
        if isinstance(node.value, ast.Dict):
            table = {}
            for key, value in zip(node.value.keys, node.value.values):
                numbers = [v.value for k, v in zip(value.keys, value.values) if isinstance(k, ast.Constant)
                           and k.value == 'contract' and isinstance(v, ast.Constant) and type(v.value) is int
                           ] if isinstance(value, ast.Dict) else []
                if (not isinstance(key, ast.Constant) or not isinstance(key.value, str) or not key.value
                        or key.value in table or len(numbers) != 1 or numbers[0] < 1):
                    raise ValueError(node.targets[0].id + ' is not a literal contract table')
                table[key.value] = numbers[0]
            found[node.targets[0].id] = table
        elif isinstance(node.value, ast.Constant):
            found[node.targets[0].id] = node.value.value
        else:
            raise ValueError('Non-literal Core identity field: ' + name)
    if (release_key(found['VERSION']) is None or type(found['ADAPTER_SCHEMA']) is not int
            or found['ADAPTER_SCHEMA'] < 1 or not isinstance(found['RULES'], dict)
            or not isinstance(found['ANALYZERS'], dict)
            or ('ANALYZERS' not in declared and found['VERSION'] != '0.1.0')):
        raise ValueError('Core does not declare a literal version and contracts')
    contracts = {'schema': found['ADAPTER_SCHEMA'], **{'rule:' + n: c for n, c in found['RULES'].items()},
                 **{'analyzer:' + n: c for n, c in found['ANALYZERS'].items()}}
    return {'version': found['VERSION'], 'contracts': contracts}


def core_relation(installed, candidate):
    """What replacing `installed` by `candidate` would be. Different bytes alone never count as newer.

    current: same bytes. upgrade: a higher version, or the same version with more contracts, that drops no contract.
    downgrade: a lower version, or the same version with only fewer or older contracts. divergent: contracts are lost
    although the version is not lower. unordered: nothing declared tells the two apart, or one cannot be read."""
    if not isinstance(installed, bytes) or not isinstance(candidate, bytes):
        return 'unordered'
    if installed == candidate:
        return 'current'
    try:
        old, new = core_identity(installed), core_identity(candidate)
    except (SyntaxError, ValueError, RecursionError):
        return 'unordered'
    before, after = release_key(old['version']), release_key(new['version'])
    lost = any(new['contracts'].get(name, 0) < number for name, number in old['contracts'].items())
    gained = any(old['contracts'].get(name, 0) < number for name, number in new['contracts'].items())
    if after < before or (after == before and lost and not gained):
        return 'downgrade'
    if lost:
        return 'divergent'
    return 'upgrade' if after > before or gained else 'unordered'


def installed_assessment(entry, candidate):
    """Compare only verified bytes. Preserve the reason an installation cannot be ordered."""
    if not isinstance(entry, dict) or not isinstance(entry.get('core'), str) or not entry['core']:
        return 'unordered', 'invalid-registration'
    path = Path(entry['core'])
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return 'unordered', 'missing'
    except (OSError, ValueError):
        return 'unordered', 'unavailable'
    if digest(data) != path.parent.name:
        return 'unordered', 'modified'
    return core_relation(data, candidate), 'verified'


def installed_relation(entry, candidate):
    return installed_assessment(entry, candidate)[0]


def check_replacement(entry, candidate, accepted):
    """Refuse to replace an installed Core by an older one, or by one of unknown order nobody named explicitly."""
    if not isinstance(entry, dict) or not isinstance(entry.get('core'), str) or not entry['core']:
        raise ValueError('Invalid Core in installation manifest')
    relation, status = installed_assessment(entry, candidate)
    sha = digest(candidate)
    if status == 'verified' and (relation in ('current', 'upgrade') or (relation != 'downgrade' and accepted == sha)):
        return
    detail = f'installed Core {Path(entry["core"]).parent.name[:12]}, this Core {VERSION} {sha[:12]}'
    if relation == 'downgrade':
        raise ValueError(f'Refusing to downgrade ({detail}); run the newer dune, or use restore with a recorded backup')
    if status != 'verified':
        raise ValueError(f'Registered Core {status}, order is unordered ({detail}). Automatic recovery unsupported. '
                         'Preserve the manifest and inspect the recorded backup manually.')
    raise ValueError(f'Refusing to replace the installed Core: the order is {relation} ({detail}). Different bytes do not '
                     f'make a Core newer; after reviewing it, repeat with --accept-core {sha}')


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
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as error:
        raise FileExistsError(f'Operation lock present: {lock}. Verify writer ownership and run dune diagnose --all.') from error
    try:
        os.close(fd)
        yield
    finally:
        lock.unlink()


def same_home(recorded, home):
    """Allow Windows case variants only for the same directory, never a copied state."""
    if not isinstance(recorded, str) or Path(recorded) != home:
        return False
    if recorded == str(home):
        return True
    try:
        return safe_path(recorded).samefile(home)
    except (ValueError, OSError):
        return False


def recovery_state(home):
    pending = []
    for path in sorted((home / 'backups').glob('*/restore.json')):
        try:
            journal = read_json(safe_path(path))
            if (not isinstance(journal, dict) or journal.get('schemaVersion') != 1 or
                    not same_home(journal.get('home'), home) or not isinstance(journal.get('files'), list) or
                    journal.get('phase') not in ('prepared', 'complete', 'restored')):
                raise ValueError('Invalid restore journal')
            if journal['phase'] == 'prepared':
                pending.append({'backup': str(path.parent), 'action': 'Recover interrupted transaction'})
        except (OSError, ValueError) as error:
            pending.append({'backup': str(path.parent), 'action': 'Review journal manually: ' + str(error)})
    return pending


def require_recovered(home, restoring=None):
    for item in recovery_state(home):
        if restoring is None or not same_home(item['backup'], restoring):
            raise ValueError(item['action'] + ' before writing: ' + item['backup'])


def transaction(home, changes, expected=None):
    try:
        return write_transaction(home, changes, expected)
    except (OSError, ValueError) as error:
        pending = recovery_state(home)
        if pending:
            backup = pending[0]['backup']
            detail = (f'Inspect {backup}. After owner review use dune restore --backup "{backup}" '
                      'with the original home and explicit targets.')
            if isinstance(error, OSError) and error.errno is not None:
                error.strerror = f'{error.strerror}. {detail}'
            else:
                error.args = (f'{error}. {detail}',)
        raise


def write_transaction(home, changes, expected):
    """Seed backups strengthened into write-ahead, content-checked recovery."""
    require_recovered(home)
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
    if any(snapshot(path) != after for path, _, after in changes):
        raise ValueError('Post-write verification failed; recover transaction: ' + str(directory))
    journal['phase'] = 'complete'
    save(directory / 'restore.json', journal)
    return {'changed': True, 'backup': str(directory)}


# Isolated deployment probes can supply their already resolved absolute executable.
GIT_EXECUTABLE = None


def marker_exists(path):
    """Dangling entries still signal a workspace. Access errors are not absence."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def repository_marker(start):
    return next((d for d in (start, *start.parents) if marker_exists(d / '.git')), None)


def trusted_git(root, search=None):
    """Select Git without an implicit current-directory search, including before rev-parse."""
    # A link can enter a checkout below its .git marker. Check both paths, but
    # never exclude the entire subtree of an unrelated, non-repository parent.
    written = Path(root).absolute()
    projects = set()
    for start in {written, Path(os.path.realpath(written))}:
        project = repository_marker(start)
        if project is not None:
            projects.add(project)
    binary = 'git.exe' if os.name == 'nt' else 'git'
    if GIT_EXECUTABLE is not None:
        explicit = Path(GIT_EXECUTABLE)
        if not explicit.is_absolute() or os.path.normcase(explicit.name) != binary:
            raise FileNotFoundError('Invalid deployment Git path')
        search = str(explicit.parent)
    found, _ = path_executable(projects, (binary,), search, exclude_cwd=True)
    if found is None:
        raise FileNotFoundError('No eligible Git on PATH outside the project and current directory')
    return found


def read_git(root, *args, timeout=15, **options):
    """Local plumbing only. Do not ask the repository to refresh, sign, prompt or fetch."""
    env = {**os.environ, 'GIT_NO_LAZY_FETCH': '1', 'GIT_ALLOW_PROTOCOL': '', 'GIT_TERMINAL_PROMPT': '0'}
    if args == ('rev-parse', '--show-toplevel'):
        # Only the ordinary outside-repository diagnostic permits a skip.
        env.update(LC_ALL='C', LANGUAGE='C')
    command = ['git', '--no-pager', '--no-optional-locks', '--no-replace-objects',
               '-c', 'core.fsmonitor=false', '-c', 'log.showSignature=false', '-C', str(root), *args]
    # A multicall binary dispatches on argv[0]. Only the checked absolute path
    # selects the executable (also on Windows, where it is lpApplicationName).
    return subprocess.run(command, executable=trusted_git(root), capture_output=True,
                          env=env, timeout=timeout, **options)


def project_root(cwd, *, required=False):
    # Optional CLI probes historically return no project for a missing path.
    # Stop verifies an existing directory separately and never skips on this basis.
    if not required:
        try:
            Path(cwd).stat()
        except (FileNotFoundError, NotADirectoryError):
            return None
    result = read_git(cwd, 'rev-parse', '--show-toplevel', text=True, encoding='utf-8', timeout=5)
    if result.returncode:
        if (not required and result.returncode == 128 and
                any(line.startswith('fatal: not a git repository') for line in result.stderr.splitlines()) and
                repository_marker(Path(cwd).resolve()) is None):
            return None
        result.check_returncode()
    name = result.stdout.removesuffix('\n')
    if not Path(name).is_absolute() or '\n' in name:
        raise ValueError('Git returned an invalid worktree root. Verify Git and the worktree metadata.')
    root = Path(name).resolve(strict=True)
    if repository_marker(Path(cwd).resolve(strict=True)) != root:
        raise ValueError('Git resolved a different root from the nearest repository metadata')
    return root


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


def relative_name(name):
    windows = PureWindowsPath(name) if isinstance(name, str) else None
    if (not name or windows is None or '\x00' in name or ':' in name or windows.drive or windows.root
            or any(part.endswith(('.', ' ')) or part.lower() == '.git' for part in windows.parts)):
        raise ValueError('Expected a project-relative path: ' + str(name))
    return windows.as_posix()


def strings(value):
    return isinstance(value, list) and bool(value) and all(isinstance(v, str) and v for v in value)


def validate_analyzers(value, label='rules.comments.analyzers'):
    """Opt-in analyzer selection: the analyzer, its parser and the SHA-256 of the one parser file it may load."""
    if not isinstance(value, dict) or not value or set(value) - set(ANALYZERS):
        raise ValueError(label + ' must select known analyzers: ' + ', '.join(ANALYZERS))
    for name, pin in value.items():
        if (not isinstance(pin, dict) or set(pin) != {'parser', 'sha256'}
                or not isinstance(pin['parser'], str) or pin['parser'] not in ANALYZERS[name]['parsers']
                or not isinstance(pin['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', pin['sha256'])):
            raise ValueError(f'{label}.{name} needs parser ({", ".join(ANALYZERS[name]["parsers"])}) '
                             'and the full SHA-256 of that parser file')


def project_pattern(value, label, directory=False):
    """A project-relative POSIX glob (or directory) in canonical form.

    Canonical means: / separators only, no empty (`a//b`, trailing `/`), `.` or `..` segment, no surrounding
    whitespace, never absolute, never leaving the project. Names are matched as written against project paths, so an
    equivalent but non-canonical spelling (`./src/*`, `src/`) would silently govern nothing; it is rejected instead.
    The one directory spelling of the project root, `.`, is accepted by the callers that allow it, before this check.
    """
    if (not isinstance(value, str) or not value or len(value) > BOUNDARY_LIMITS['specifier'] or '\x00' in value
            or '\\' in value or ':' in value or value.startswith('/') or value != value.strip()
            or any(part in ('', '.', '..') for part in value.split('/'))
            or (directory and any(c in value for c in '*?[]'))):
        raise ValueError(f'{label} must be a canonical project-relative {"directory" if directory else "pattern"}: '
                         '/ separators, no empty, . or .. segments, no trailing slash, not absolute')
    return value


def pattern_list(value, label):
    if (not strings(value) or len(value) > BOUNDARY_LIMITS['patterns'] or len(set(value)) != len(value)):
        raise ValueError(f'{label} must be a nonempty list of at most {BOUNDARY_LIMITS["patterns"]} unique patterns')
    for pattern in value:
        project_pattern(pattern, label)


def validate_boundaries(value):
    allowed = {'base', 'include', 'exclude', 'roots', 'aliases', 'boundaries', 'onUnresolved', 'analyzers'}
    if not isinstance(value, dict) or set(value) - allowed or not {'base', 'boundaries'} <= set(value):
        raise ValueError('rules.dependencyBoundaries accepts base, boundaries, include, exclude, roots, aliases, '
                         'onUnresolved and analyzers; base and boundaries are required')
    if not isinstance(value['base'], str) or not re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', value['base']):
        raise ValueError('rules.dependencyBoundaries.base must be a full commit id')
    for key in ('include', 'exclude'):
        if key in value:
            pattern_list(value[key], 'rules.dependencyBoundaries.' + key)
    if 'roots' in value:
        roots = value['roots']
        if not strings(roots) or len(roots) > BOUNDARY_LIMITS['roots'] or len(set(roots)) != len(roots):
            raise ValueError('rules.dependencyBoundaries.roots must list unique Python source directories')
        for entry in roots:
            if entry != '.':
                project_pattern(entry, 'rules.dependencyBoundaries.roots', True)
    if 'aliases' in value:
        aliases = value['aliases']
        if not isinstance(aliases, dict) or not aliases or len(aliases) > BOUNDARY_LIMITS['aliases']:
            raise ValueError('rules.dependencyBoundaries.aliases maps specifier prefixes to project directories')
        for prefix, directory in aliases.items():
            if not prefix or len(prefix) > 100 or '\x00' in prefix or prefix.startswith('.'):
                raise ValueError('an alias prefix must be a nonempty specifier prefix that does not start with a dot')
            if directory != '.':
                project_pattern(directory, 'rules.dependencyBoundaries.aliases', True)
    if 'onUnresolved' in value and value['onUnresolved'] not in UNCHECKED_POLICIES:
        raise ValueError('rules.dependencyBoundaries.onUnresolved must be "report" or "block"')
    if 'analyzers' in value:
        validate_analyzers(value['analyzers'], 'rules.dependencyBoundaries.analyzers')
    boundaries = value['boundaries']
    if not isinstance(boundaries, list) or not boundaries or len(boundaries) > BOUNDARY_LIMITS['boundaries']:
        raise ValueError('rules.dependencyBoundaries.boundaries must be a nonempty list')
    names = set()
    for entry in boundaries:
        if (not isinstance(entry, dict) or not {'name', 'from', 'forbid'} <= set(entry)
                or set(entry) - {'name', 'from', 'forbid', 'allow'}
                or not isinstance(entry['name'], str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,63}', entry['name'])
                or entry['name'] in names):
            raise ValueError('each boundary needs a unique name, from and forbid (and optional allow)')
        names.add(entry['name'])
        for key in ('from', 'forbid', 'allow'):
            if key in entry:
                pattern_list(entry[key], f'boundary {entry["name"]} {key}')


def validate_rules(rules):
    if not isinstance(rules, dict) or not rules or set(rules) - set(RULES):
        raise ValueError('rules contain unknown or no rule names')
    if BOUNDARIES in rules:
        validate_boundaries(rules[BOUNDARIES])
    for name in ('exceptionHandlers', 'restrictedDelays'):
        if name not in rules:
            continue
        policy = rules[name]
        if (not isinstance(policy, dict) or set(policy) - {'base', 'include', 'exclude'}
                or any(not strings(v) for k, v in policy.items() if k != 'base')
                or not isinstance(policy.get('base'), str)
                or not re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', policy['base'])):
            raise ValueError(f'rules.{name} requires a full base commit and optional include/exclude lists')
    if 'restrictedApis' in rules:
        policy = rules['restrictedApis']
        if (not isinstance(policy, dict) or set(policy) - {'base', 'include', 'exclude', 'apis'}
                or any(not strings(v) for k, v in policy.items() if k != 'base')):
            raise ValueError('rules.restrictedApis accepts base, include/exclude pattern lists and apis')
        apis = policy.get('apis', list(PYTHON_APIS))
        if len(set(apis)) != len(apis) or set(apis) - set(PYTHON_APIS):
            raise ValueError('rules.restrictedApis.apis requires unique eval/exec names')
        if not isinstance(policy.get('base'), str) or not re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', policy['base']):
            raise ValueError('rules.restrictedApis.base must be a full commit id')
    if 'comments' in rules:
        value = rules['comments']
        if (not isinstance(value, dict) or set(value) - {'base', 'include', 'exclude', 'onUnchecked', 'analyzers'}
                or any(not strings(v) for k, v in value.items() if k not in ('base', 'onUnchecked', 'analyzers'))):
            raise ValueError('rules.comments accepts base, include/exclude pattern lists, onUnchecked and analyzers')
        if 'analyzers' in value:
            validate_analyzers(value['analyzers'])
        if 'onUnchecked' in value and value['onUnchecked'] not in UNCHECKED_POLICIES:
            raise ValueError('rules.comments.onUnchecked must be "report" or "block"')
        if not isinstance(value.get('base'), str) or not re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', value['base']):
            raise ValueError('rules.comments.base must be a full commit id (git rev-parse HEAD)')
    comment_pins = (rules.get('comments') or {}).get('analyzers') or {}
    boundary_pins = (rules.get(BOUNDARIES) or {}).get('analyzers') or {}
    for name in sorted(set(comment_pins) & set(boundary_pins)):
        if comment_pins[name] != boundary_pins[name]:
            raise ValueError(f'rules.comments.analyzers.{name} and rules.{BOUNDARIES}.analyzers.{name} pin different '
                             'parsers; one analyzer cannot have two pins in one adapter')
    if 'sha256' in rules:
        value = rules['sha256']
        if (not isinstance(value, dict) or not value
                or any(not isinstance(v, str) or not re.fullmatch('[0-9a-f]{64}', v) for v in value.values())):
            raise ValueError('rules.sha256 maps filenames to full SHA-256')
        for name in value:
            relative_name(name)
    if 'evidence' in rules:
        value = rules['evidence']
        if not isinstance(value, list) or not value:
            raise ValueError('rules.evidence must be a nonempty list')
        for entry in value:
            if (not isinstance(entry, dict) or set(entry) != {'record', 'covers', 'command'}
                    or not strings(entry['covers']) or not strings(entry['command'])):
                raise ValueError('rules.evidence entries need record, covers and command')
            relative_name(entry['record'])


def clone_mode(root):
    """A configuration hint, never evidence of object availability."""
    try:
        result = read_git(root, 'config', '--local', '--get-regexp',
                          r'^(extensions\.partialclone|remote\..*\.(promisor|partialclonefilter))$',
                          timeout=5)
    except (OSError, subprocess.SubprocessError):
        return 'unknown'
    if result.returncode == 1 and not result.stdout:
        return 'ordinary'
    if result.returncode or not result.stdout:
        return 'unknown'
    for line in result.stdout.splitlines():
        key, sep, value = line.partition(b' ')
        if key.endswith(b'.promisor'):
            if not sep or value.lower() in (b'1', b'true', b'on', b'yes'):
                return 'partial'
            if value.lower() not in (b'', b'0', b'false', b'no', b'off'):
                return 'unknown'
        elif value and (key == b'extensions.partialclone' or key.endswith(b'.partialclonefilter')):
            return 'partial'
        else:
            return 'unknown'
    return 'ordinary'


class GitObjectUnavailable(subprocess.SubprocessError):
    """A required local Git object could not be read. Never initiate a fetch."""


def object_problem(mode, operation):
    context = {'partial': 'partial clone', 'ordinary': 'local repository',
               'unknown': 'clone type unknown'}[mode]
    return GitObjectUnavailable(
        f'Incomplete Git check ({context}): required {operation} unavailable locally. '
        'No automatic fetch. Have the owner verify repository integrity and restore the required '
        'objects from a trusted source or use a full clone, then rerun dune check.')


def git_output(root, *args):
    try:
        return read_git(root, *args, check=True).stdout
    except subprocess.CalledProcessError as error:
        if args[0] == 'log' and clone_mode(root) == 'partial':
            raise object_problem('partial', 'local history') from error
        if args[0] == 'ls-tree' or args[:2] == ('cat-file', 'blob'):
            kind = 'tree' if args[0] == 'ls-tree' else 'blob'
            raise object_problem(clone_mode(root), f'{kind} for {args[-1][:12]}') from error
        raise


def git_names(root, *args):
    return {os.fsdecode(n) for n in git_output(root, *args, '-z').split(b'\0') if n}


def matches(name, patterns):
    return any(fnmatchcase(name, pattern) for pattern in patterns)


def comment_lines(name, data):
    """(first, last) line of every comment or Python docstring-style string."""
    data = re.sub(rb'\r\n?', b'\n', data)
    text = data.decode('utf-8-sig')
    suffix = Path(name).suffix.lower()
    if suffix != '.py':
        found = [(text.count('\n', 0, m.start()) + 1, text.count('\n', 0, m.end()) + 1)
                 for m in C_TOKENS.finditer(text)
                 if m['comment'] and not (suffix == '.go' and m['comment'].startswith('//go:'))]
        return found
    found = [(n.lineno, n.end_lineno) for n in ast.walk(ast.parse(data))
             if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)]
    for token in tokenize.tokenize(io.BytesIO(data).readline):
        if token.type != tokenize.COMMENT:
            continue
        row, column = token.start
        if (row == 1 and column == 0 and token.string.startswith('#!')) or (
                row <= 2 and re.match(r'#.*coding[:=]\s*[-\w.]+', token.string)):
            continue
        found.append((row, row))
    return sorted(found)


def tree_files(root, commit):
    """Regular files of one commit: name -> blob id."""
    result = {}
    for item in git_output(root, 'ls-tree', '-r', '-z', '--full-tree', commit).split(b'\0'):
        if item:
            meta, name = item.split(b'\t', 1)
            mode, _, oid = meta.decode('ascii').split()
            if mode.startswith('100'):
                result[os.fsdecode(name)] = oid
    return result


def blob_id(data, like):
    algorithm = hashlib.sha1 if len(like) == 40 else hashlib.sha256
    return algorithm(b'blob %d\0' % len(data) + data).hexdigest()


def added_lines(before, after):
    old, new = (re.split(rb'\r\n|\r|\n', value) for value in (before, after))
    return {line for tag, _, _, start, end in SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
            if tag in ('replace', 'insert') for line in range(start + 1, end + 1)}


def has_commit(root, commit):
    try:
        return git_output(root, 'cat-file', '-t', commit).strip() == b'commit'
    except subprocess.CalledProcessError:
        return False


def violation(rule, file, message, line=None, fix=None, scope='normal'):
    """One structured finding. Hook output is its `render`; nothing else reads the text."""
    return {'rule': rule, 'file': file, 'line': line, 'message': message, 'fix': fix, 'scope': scope}


def render(item):
    place = item['file'] + (f":{item['line']}" if item['line'] is not None else '')
    return f"{place}: {item['rule']}: {item['message']}" + (f"; {item['fix']}" if item['fix'] else '')


def rename_sources(root, original, present, include, exclude, suffixes):
    """Count eligible removals once per snapshot, independent of Git rename heuristics."""
    available = Counter()
    for name, oid in original.items():
        suffix = Path(name).suffix.lower()
        if (suffix not in suffixes or not matches(name, include)
                or matches(name, exclude) or present(name)):
            continue
        data = git_output(root, 'cat-file', 'blob', oid)
        available[suffix, normalized_id(data, oid)] += 1
    return available


def normalized_id(data, like):
    return blob_id(data.replace(b'\r\n', b'\n'), like)


def index_entries(root):
    """Exact Git index content: name -> [(mode, blob id, stage)]. Reads only; never the working tree."""
    entries = {}
    for item in git_output(root, 'ls-files', '--stage', '-z').split(b'\0'):
        if item:
            meta, name = item.split(b'\t', 1)
            mode, oid, stage = meta.decode('ascii').split()
            entries.setdefault(os.fsdecode(name), []).append((mode, oid, int(stage)))
    return entries


class RestrictedCalls(ast.NodeVisitor):
    """Resolve builtin call spellings and import aliases without loading project modules."""

    def __init__(self, delays=False):
        self.delays = delays
        self.targets = ('time.sleep',) if delays else PYTHON_APIS
        self.names = {'eval': 'eval', 'exec': 'exec', 'builtins': 'builtins'}
        self.enclosing = None
        self.calls = []
        self.advisories = []
        self.module = self.names
        self.scope, self.globals = 'module', set()

    def visit_Import(self, node):
        for item in node.names:
            name = item.asname or item.name.split('.')[0]
            self.names[name] = 'builtins' if item.name == 'builtins' else None
            if self.delays and item.name == 'time':
                self.names[name] = 'time'

    def visit_ImportFrom(self, node):
        for item in node.names:
            known = not node.level and node.module == 'builtins' and item.name in PYTHON_APIS
            self.names[item.asname or item.name] = item.name if known else None
            if self.delays and not node.level and node.module == 'time' and item.name == 'sleep':
                self.names[item.asname or item.name] = 'time.sleep'

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Del):
            self.clear(node.id)
        elif isinstance(node.ctx, ast.Store):
            self.names[node.id] = None

    def visit_Assign(self, node):
        self.visit(node.value)
        for target in node.targets:
            self.visit(target)

    def visit_AnnAssign(self, node):
        self.visit(node.annotation)
        if node.value is not None:
            self.visit(node.value)
            self.visit(node.target)

    def clear(self, name):
        # DELETE_FAST leaves an unbound local. DELETE_NAME in a class falls
        # through to the module, while DELETE_GLOBAL exposes the builtin.
        if self.scope == 'class' and name not in self.globals:
            self.names[name] = self.module.get(name)
        elif self.scope == 'function' and name not in self.globals:
            self.names[name] = None
        else:
            self.names[name] = name if name in PYTHON_APIS else None

    def visit_Global(self, node):
        self.globals.update(node.names)

    @staticmethod
    def joined(paths):
        # Each spelling holds a bounded subset of the supported targets, modules and other.
        result = {}
        for name in set().union(*paths):
            choices = set()
            for path in paths:
                value = path.get(name)
                choices.update(value if isinstance(value, frozenset) else (value,))
            result[name] = next(iter(choices)) if len(choices) == 1 else frozenset(choices)
        return result

    def branch(self, statements, initial):
        outer = self.names
        self.names = initial.copy()
        if self.scope == 'module':
            self.module = self.names
        for statement in statements:
            self.visit(statement)
        outcome, self.names = self.names, outer
        if self.scope == 'module':
            self.module = outer
        return outcome

    def visit_If(self, node):
        self.visit(node.test)
        self.names.update(self.joined([self.branch(node.body, self.names),
                                       self.branch(node.orelse, self.names)]))

    def visit_IfExp(self, node):
        self.visit(node.test)
        self.names.update(self.joined([self.branch([node.body], self.names),
                                       self.branch([node.orelse], self.names)]))

    def visit_BoolOp(self, node):
        self.visit(node.values[0])
        for value in node.values[1:]:
            self.names.update(self.joined([self.names, self.branch([value], self.names)]))

    def visit_While(self, node):
        self.visit(node.test)
        self.loop(node.body, node.orelse)

    def loop(self, body, otherwise):
        self.names.update(self.joined([self.names, self.branch(body, self.names)]))
        for statement in otherwise:
            self.visit(statement)

    def visit_For(self, node):
        self.visit(node.iter)
        self.loop([node.target, *node.body], node.orelse)

    visit_AsyncFor = visit_For

    def visit_NamedExpr(self, node):
        self.visit(node.value)
        self.visit(node.target)

    def visit_ExceptHandler(self, node):
        if node.type:
            self.visit(node.type)
        if node.name:
            self.names[node.name] = None
        for statement in node.body:
            self.visit(statement)
        if node.name:
            self.clear(node.name)

    def visit_Try(self, node):
        body = self.branch(node.body, self.names)
        possibilities = []
        if not isinstance(node.body[-1], ast.Raise):
            possibilities.append(self.branch(node.orelse, body))
        # One pass per handler. Only a terminal explicit raise rules out normal fallthrough.
        entry = self.joined([self.names, body])
        for handler in node.handlers:
            possibilities.append(self.branch([handler], entry))
        self.names.update(self.joined(possibilities or [body]))
        for statement in node.finalbody:
            self.visit(statement)

    visit_TryStar = visit_Try

    def visit_Match(self, node):
        self.visit(node.subject)
        pending = self.names.copy()
        outcomes = []
        for case in node.cases:
            self.visit(case.pattern)
            matched = pending.copy()
            for pattern in ast.walk(case.pattern):
                if isinstance(pattern, (ast.MatchAs, ast.MatchStar)) and pattern.name:
                    matched[pattern.name] = None
                if isinstance(pattern, ast.MatchMapping) and pattern.rest:
                    matched[pattern.rest] = None
            if case.guard:
                matched = self.branch([case.guard], matched)
                pending = self.joined([pending, matched])
            outcomes.append(self.branch(case.body, matched))
            if not case.guard and isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None:
                break
        else:
            outcomes.append(pending)
        self.names.update(self.joined(outcomes))

    def visit_FunctionDef(self, node):
        for decorator in getattr(node, 'decorator_list', []):
            self.visit(decorator)
        self.visit(node.args)
        if getattr(node, 'returns', None):
            self.visit(node.returns)
        outer, parent = self.names, self.enclosing
        scope, declared = self.scope, self.globals
        self.scope, self.globals = 'function', set()
        if not isinstance(node, ast.Lambda):
            outer[node.name] = None
        self.names = (outer if parent is None else parent).copy()
        self.enclosing = None
        for arg in ast.iter_child_nodes(node.args):
            if isinstance(arg, ast.arg):
                self.names[arg.arg] = None
        if isinstance(node, ast.Lambda):
            self.visit(node.body)
        else:
            for statement in node.body:
                self.visit(statement)
        self.names, self.enclosing = outer, parent
        self.scope, self.globals = scope, declared

    visit_AsyncFunctionDef = visit_Lambda = visit_FunctionDef

    def visit_ClassDef(self, node):
        for expr in [*node.decorator_list, *node.bases, *node.keywords]:
            self.visit(expr)
        outer, parent = self.names, self.enclosing
        scope, declared = self.scope, self.globals
        self.scope, self.globals = 'class', set()
        self.enclosing = outer if parent is None else parent
        self.names = self.enclosing.copy()
        for statement in node.body:
            self.visit(statement)
        self.names, self.enclosing = outer, parent
        self.scope, self.globals = scope, declared
        outer[node.name] = None

    def visit_ListComp(self, node):
        self.visit(node.generators[0].iter)
        outer, parent = self.names, self.enclosing
        scope, declared = self.scope, self.globals
        self.scope, self.globals = 'function', set()
        self.names = (outer if parent is None else parent).copy()
        self.enclosing = None
        for index, generator in enumerate(node.generators):
            if index:
                self.visit(generator.iter)
            self.visit(generator.target)
            for condition in generator.ifs:
                self.visit(condition)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self.names, self.enclosing = outer, parent
        self.scope, self.globals = scope, declared

    visit_DictComp = visit_SetComp = visit_GeneratorExp = visit_ListComp

    def visit_Call(self, node):
        func = node.func
        api = None
        if isinstance(func, ast.Name):
            api = self.names.get(func.id)
        elif (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
              and self.names.get(func.value.id) == 'builtins'):
            api = func.attr
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            binding = self.names.get(func.value.id)
            if isinstance(binding, frozenset) and 'builtins' in binding:
                api = frozenset((func.attr, None))
        if self.delays and isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            binding = self.names.get(func.value.id)
            if binding == 'time' and func.attr == 'sleep':
                api = 'time.sleep'
            elif isinstance(binding, frozenset) and 'time' in binding and func.attr == 'sleep':
                api = frozenset(('time.sleep', None))
        if isinstance(api, frozenset):
            for candidate in self.targets:
                if candidate in api:
                    self.advisories.append((node.lineno, node.col_offset, node.end_lineno, candidate))
        elif api in self.targets:
            self.calls.append((node.lineno, node.col_offset, node.end_lineno, api))
        self.generic_visit(node)


def classify_calls(data):
    visitor = RestrictedCalls()
    visitor.visit(ast.parse(data.decode('utf-8-sig')))
    return sorted(visitor.calls), sorted(visitor.advisories)


def delay_calls(data):
    visitor = RestrictedCalls(delays=True)
    visitor.visit(ast.parse(data.decode('utf-8-sig')))
    return sorted(visitor.calls), sorted(visitor.advisories)


def handler_occurrences(data):
    tree = ast.parse(data.decode('utf-8-sig'))
    confirmed, advisory = [], []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        body = node.body
        placeholder = all(isinstance(item, ast.Pass) or
                          (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant)
                           and item.value.value is Ellipsis) for item in body)
        kind = None
        if placeholder:
            kind = 'placeholder'
        elif len(body) == 1 and isinstance(body[0], ast.Continue):
            kind = 'continue'
        elif (len(body) == 1 and isinstance(body[0], ast.Return) and
              (body[0].value is None or
               (isinstance(body[0].value, ast.Constant) and body[0].value.value is None))):
            kind = 'return-none'
        if kind:
            target = confirmed if placeholder else advisory
            target.append((node.lineno, node.col_offset, node.end_lineno, kind))
    return sorted(confirmed), sorted(advisory)


def restricted_calls(data):
    return classify_calls(data)[0]


def new_calls(data, previous, selected, classify=classify_calls):
    """Compare categories separately so confirmed calls cannot inherit an advisory."""
    calls, uncertain = classify(data)
    if previous is None or not (calls or uncertain):
        return ([call for call in calls if call[3] in selected],
                [item for item in uncertain if item[3] in selected])
    try:
        confirmed_before, uncertain_before = classify(previous)
    except (SyntaxError, ValueError, RecursionError):
        confirmed_before, uncertain_before = [], []
    old, new = (re.split(rb'\r\n|\r|\n', value) for value in (previous, data))
    unchanged = {}
    for before, after, size in SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks():
        for i in range(1, size + 1):
            unchanged[after + i] = (before - after, after + size)
    return (changed_calls(calls, set(confirmed_before), unchanged, selected),
            changed_calls(uncertain, set(uncertain_before), unchanged, selected))


def changed_calls(calls, baseline, unchanged, selected):
    result = []
    for first, column, last, api in calls:
        offset, end = unchanged.get(first, (0, 0))
        if api in selected and (last > end or (first + offset, column, last + offset, api) not in baseline):
            result.append((first, column, last, api))
    return result


JS_FAMILY_SCRIPT = r'''
'use strict';
const fs = require('fs');
const crypto = require('crypto');
const vm = require('vm');
const VERSION = '1.1.0';
const SOURCE_TYPES = {'.mjs': 'module', '.mts': 'module', '.cjs': 'commonjs'};
let json = JSON;
const DIRECTIVES = new Set(['use strict', 'use asm', 'use client', 'use server']);
const IGNORED = new Set(['start', 'end', 'loc', 'extra', 'range', 'comments', 'leadingComments', 'trailingComments',
    'innerComments', 'tokens']);
const FUNCTIONS = new Set(['FunctionDeclaration', 'FunctionExpression', 'ArrowFunctionExpression', 'ObjectMethod',
    'ClassMethod', 'ClassPrivateMethod']);

function failure(status, message) { return [3, {protocol: 1, status: status, message: message}]; }

function refusingLoader() {
    var log = [];
    return {
        require: function require(id) { log.push(String(id)); throw new Error('module loading is refused: ' + String(id)); },
        refusals: function () { return log.join(', '); },
        module: {exports: {}},
        json: JSON
    };
}

function imports(tree, lineOf) {
    const found = [];
    const literal = node => {
        if (node && node.type === 'StringLiteral') return node.value;
        if (node && node.type === 'TemplateLiteral' && node.expressions.length === 0 && node.quasis.length === 1) return node.quasis[0].value.cooked;
        return null;
    };
    const add = (kind, node, argument) => {
        const value = literal(argument);
        found.push({specifier: value, line: lineOf(node.start), kind: kind, literal: value !== null});
    };
    const visit = node => {
        if (!node || typeof node !== 'object') return;
        if (node.type === 'ImportDeclaration') add('import', node, node.source);
        else if ((node.type === 'ExportNamedDeclaration' || node.type === 'ExportAllDeclaration') && node.source) add('export', node, node.source);
        else if (node.type === 'TSImportEqualsDeclaration' && node.moduleReference && node.moduleReference.type === 'TSExternalModuleReference') add('import-equals', node, node.moduleReference.expression);
        else if (node.type === 'TSImportType') add('import-type', node, node.argument && node.argument.literal ? node.argument.literal : node.argument);
        else if (node.type === 'CallExpression' && node.callee && node.callee.type === 'Identifier' && node.callee.name === 'require' && node.arguments.length > 0) add('require', node, node.arguments[0]);
        else if (node.type === 'CallExpression' && node.callee && node.callee.type === 'Import' && node.arguments.length > 0) add('dynamic-import', node, node.arguments[0]);
        else if (node.type === 'ImportExpression') add('dynamic-import', node, node.source);
        for (const key of Object.keys(node)) {
            if (IGNORED.has(key)) continue;
            const value = node[key];
            if (Array.isArray(value)) value.forEach(visit); else if (value && typeof value === 'object') visit(value);
        }
    };
    visit(tree.program);
    return found.sort((a, b) => a.line - b.line);
}

function analyze(parser, file, capability) {
    const text = file.text;
    const starts = [0];
    for (let i = 0; i < text.length; i++) if (text.charCodeAt(i) === 10) starts.push(i + 1);
    const lineOf = position => {
        let low = 0, high = starts.length - 1;
        while (low < high) {
            const mid = (low + high + 1) >> 1;
            if (starts[mid] <= position) low = mid; else high = mid - 1;
        }
        return low + 1;
    };
    const typed = /\.[cm]?tsx?$/i.test(file.name), jsx = /\.[jt]sx$/i.test(file.name);
    const extension = (/\.[^./\\]+$/.exec(file.name) || [''])[0].toLowerCase();
    const strictTyped = extension === '.mts' || extension === '.cts';
    let tree;
    try {
        const options = {sourceType: SOURCE_TYPES[extension] || 'unambiguous',
            plugins: [].concat(typed ? [strictTyped ? ['typescript', {disallowAmbiguousJSXLike: true}] : 'typescript'] : [],
                               jsx ? ['jsx'] : [])};
        tree = parser.parse(text, json.parse(JSON.stringify(options)));
    } catch (error) {
        return {id: file.id, status: 'parse-error',
            message: String((error && error.message) || error).split('\n')[0].slice(0, 300)};
    }
    const ranges = [], preserved = [];
    let misuse = null;
    const formatMisuse = (node, insideFunction) => {
        if (extension === '.mts' && (node.type === 'TSExportAssignment' || (node.type === 'TSImportEqualsDeclaration' &&
            node.moduleReference && node.moduleReference.type === 'TSExternalModuleReference')))
            return 'CommonJS-only TypeScript syntax is not valid in a .mts file';
        if (extension === '.cts' && node.type === 'MetaProperty' && node.meta && node.meta.name === 'import')
            return 'import.meta is not valid in a .cts file';
        if (extension === '.cts' && !insideFunction && (node.type === 'AwaitExpression' || (node.type === 'ForOfStatement' && node.await)
            || (node.type === 'VariableDeclaration' && node.kind === 'await using')))
            return 'top-level await is not valid in a .cts file';
        return null;
    };
    const comment = (start, end) => {
        const value = text.slice(start, end);
        if (start === 0 && value.startsWith('#!')) return;
        if (typed && /^\/\/\/\s*<reference\b/.test(value)) return;
        const license = /@license\b|@preserve\b|SPDX-License-Identifier:|\bcopyright\b/i.test(value);
        const directive = /^\s*(?:[#@]\s*source(?:Mapping)?URL=|[#@]__PURE__\b|@ts-(?:check|nocheck|ignore|expect-error)\b|@jsx(?:Runtime|ImportSource|Frag)?\b)/.test(value.slice(2));
        if (license || directive) preserved.push({start: start, end: end, reason: license ? 'license' : 'compiler-directive'});
        else ranges.push({start: start, end: end, kind: 'comment'});
    };
    for (const value of tree.comments || []) comment(value.start, value.end);
    const visit = (node, insideFunction) => {
        if (!node || typeof node !== 'object') return;
        misuse = misuse || formatMisuse(node, insideFunction);
        insideFunction = insideFunction || FUNCTIONS.has(node.type);
        if (node.type === 'ExpressionStatement' && node.expression && node.expression.type === 'StringLiteral')
            ranges.push({start: node.start, end: node.end, kind: 'statement'});
        if (node.type === 'Directive' && !DIRECTIVES.has(node.value.value))
            ranges.push({start: node.start, end: node.end, kind: 'statement'});
        if (node.type === 'JSXExpressionContainer' && node.expression.type === 'JSXEmptyExpression' &&
            node.expression.innerComments && node.expression.innerComments.length &&
            !node.expression.innerComments.some(value => preserved.some(item => item.start === value.start)))
            ranges.push({start: node.start, end: node.end, kind: 'jsx'});
        for (const key of Object.keys(node)) {
            if (IGNORED.has(key)) continue;
            const value = node[key];
            if (Array.isArray(value)) value.forEach(item => visit(item, insideFunction)); else if (value && typeof value === 'object') visit(value, insideFunction);
        }
    };
    visit(tree.program, false);
    if (misuse) return {id: file.id, status: 'parse-error', message: misuse};
    if (capability === 'imports') return {id: file.id, status: 'ok', imports: imports(tree, lineOf)};
    const syntax = capability === 'syntax';
    let hash = null;
    if (syntax) {
        const discarded = new Set(ranges.filter(value => value.kind !== 'comment').map(value => value.start + ':' + value.end));
        const normalize = value => {
            if (!value || typeof value !== 'object') return value;
            if (Array.isArray(value)) return value.map(normalize).filter(item => item !== undefined);
            if (discarded.has(value.start + ':' + value.end)) return undefined;
            const result = {};
            for (const key of Object.keys(value).filter(name => !IGNORED.has(name)).sort()) result[key] = normalize(value[key]);
            return result;
        };
        hash = crypto.createHash('sha256').update(JSON.stringify(normalize(tree.program))).digest('hex');
    }
    ranges.sort((a, b) => a.start - b.start || a.end - b.end);
    return {id: file.id, status: 'ok', syntaxHash: hash,
        comments: ranges.map(value => ({first: lineOf(value.start), last: lineOf(Math.max(value.start, value.end - 1)), kind: value.kind})),
        preserved: preserved.map(value => ({line: lineOf(value.start), reason: value.reason}))};
}

function main() {
    let request;
    try { request = JSON.parse(fs.readFileSync(0, 'utf8')); }
    catch (error) { return [1, {protocol: 1, status: 'failed', message: 'the request is not JSON'}]; }
    if (request.protocol !== 1 || !['comments', 'syntax', 'imports'].includes(request.capability))
        return failure('incompatible', 'unsupported protocol or capability');
    let bytes;
    try { bytes = fs.readFileSync(request.parser.file); }
    catch (error) { return failure('unavailable', 'the parser file cannot be read'); }
    if (crypto.createHash('sha256').update(bytes).digest('hex') !== request.parser.sha256)
        return failure('unavailable', 'the parser file changed after its pin was checked');
    const context = vm.createContext(Object.create(null));
    const guarded = vm.runInContext('(' + refusingLoader.toString() + ')()', context);
    json = guarded.json;
    let parser;
    try {
        const factory = vm.runInContext('(function (module, exports, require, __filename, __dirname) {' + bytes.toString('utf8') + '\n})',
            context, {filename: request.parser.file});
        factory.call(guarded.module.exports, guarded.module, guarded.module.exports, guarded.require, request.parser.file, '');
        parser = guarded.module.exports;
    } catch (error) {
        return failure('incompatible', guarded.refusals()
            ? 'the parser file tried to load other modules (' + guarded.refusals() + '); only the one pinned file may load'
            : 'the parser file cannot be loaded as one CommonJS file');
    }
    if (guarded.refusals()) return failure('incompatible', 'the parser file tried to load other modules (' + guarded.refusals() + '); only the one pinned file may load');
    if (!parser || typeof parser.parse !== 'function') return failure('incompatible', 'the parser exports no parse function');
    const results = request.files.map(file => analyze(parser, file, request.capability));
    if (guarded.refusals()) return failure('incompatible', 'the parser file tried to load other modules (' + guarded.refusals() + ') while parsing; only the one pinned file may load');
    return [0, {protocol: 1, analyzer: {id: 'js-family', version: VERSION,
        parser: {name: request.parser.name, version: request.parser.version, sha256: request.parser.sha256}},
        results: results}];
}

const outcome = main();
process.stdout.write(JSON.stringify(outcome[1]));
process.exitCode = outcome[0];
'''


class AnalyzerProblem(Exception):
    """The analyzer cannot run: `status` is unavailable or incompatible."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def linked(root, path):
    """True when any component below the project root is a symbolic link or Windows reparse point."""
    reparse = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0)
    while path != root and root in path.parents:
        if path.is_symlink() or (path.exists() and getattr(path.lstat(), 'st_file_attributes', 0) & reparse):
            return True
        path = path.parent
    return False


def locate_parser(root, parser):
    """The single parser file the analyzer may load: (path, version). Reads package metadata; runs nothing."""
    package = root.joinpath('node_modules', *parser.split('/'))
    manifest = package / 'package.json'
    if linked(root, manifest):
        raise AnalyzerProblem('unavailable', f'{parser} is reached through a symbolic link or junction')
    if not manifest.is_file():
        raise AnalyzerProblem('unavailable', f'{parser} is not installed in the project node_modules')
    try:
        info = strict_json(manifest.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise AnalyzerProblem('incompatible', f'{parser} package.json is unusable ({error})') from None
    if not isinstance(info, dict) or info.get('name') != parser or not isinstance(info.get('version'), str):
        raise AnalyzerProblem('incompatible', f'{parser} package.json does not identify that package and version')
    if info.get('type') == 'module':
        raise AnalyzerProblem('incompatible', f'{parser} {info["version"]} is an ES module package; this analyzer '
                              'loads one CommonJS file (use a CommonJS release of the parser)')
    main = info.get('main', 'index.js')
    if not isinstance(main, str) or not main or '\x00' in main:
        raise AnalyzerProblem('incompatible', f'{parser} package.json has no usable main file')
    file = Path(os.path.normpath(package / main))
    if not file.is_file() and (file.parent / (file.name + '.js')).is_file():
        file = file.parent / (file.name + '.js')
    if not file.is_relative_to(package) or not file.is_file() or linked(root, file):
        raise AnalyzerProblem('unavailable', f'the main file of {parser} is missing or outside its package')
    if file.stat().st_size > ANALYZER_LIMITS['parser']:
        raise AnalyzerProblem('incompatible', f'the main file of {parser} is larger than the analyzer limit')
    return file, info['version']


def parser_report(root):
    """Availability only: package metadata and the SHA-256 a pin must carry. No project program runs."""
    report = {}
    for name, analyzer in ANALYZERS.items():
        for parser in analyzer['parsers']:
            try:
                file, version = locate_parser(root, parser)
                item = {'available': True, 'version': version, 'file': file.relative_to(root).as_posix(),
                        'sha256': digest(file.read_bytes()), 'message': None}
            except AnalyzerProblem as problem:
                item = {'available': False, 'version': None, 'file': None, 'sha256': None,
                        'message': str(problem), 'status': problem.status}
            report[f'{name}:{parser}'] = item
    return report


def analyzer_readiness(root, pins):
    """Could each selected analyzer start here? Reads package metadata and hashes the parser file; runs nothing."""
    node, reason = trusted_node(root)
    parsers, report = parser_report(root), {}
    for name, pin in pins.items():
        found = parsers[f'{name}:{pin["parser"]}']
        valid = found['sha256'] == pin['sha256'] if found['available'] else None
        problem = reason if node is None else found['message']
        if pin['sha256'] == '0' * 64:
            valid, problem = False, problem or 'the pin is all zeros, which is no file'
        elif valid is False:
            problem = problem or f'the pin {pin["sha256"][:12]} is not the installed parser file {found["sha256"][:12]}'
        report[name] = {'available': node is not None and found['available'], 'pinValid': valid,
                        'pinnedSha256': pin['sha256'], 'installedSha256': found['sha256'],
                        'parserVersion': found['version'], 'problem': problem}
    return report


NODE_NAMES = ('node.exe',) if os.name == 'nt' else ('node',)


def path_inside(path, folder):
    """True when `path` is `folder` or lies below it (case-insensitive where the file system is)."""
    path, folder = os.path.normcase(path), os.path.normcase(folder)
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # another drive
        return False


def absolute_entry(entry):
    """A PATH entry that names one fixed place: absolute, and on Windows carrying a drive or UNC share."""
    return os.path.isabs(entry) and (os.name != 'nt' or bool(os.path.splitdrive(entry)[0]))


def trusted_node(root, search=None):
    """(path, None) of the first Node executable on PATH that does not live in the project, else (None, reason).

    PATH is walked here instead of calling shutil.which, which on Windows looks in the current directory first (unless
    the host exports NoDefaultCurrentDirectoryInExePath) and treats empty and relative entries as the current directory.
    Empty and relative entries are ignored and the working directory is never searched. An entry, or an executable,
    whose location is the project root or below, as written or once symbolic links, junctions and other reparse points
    are followed, is refused: a link outside the project that points into it does not help, and neither does an entry
    inside the project that links elsewhere (the user, not the project, decides what PATH contains). On Windows only `node.exe`
    qualifies (a `.cmd` or `.bat` would run through cmd.exe). A candidate is looked up as a file and never started.

    Node itself is not pinned: that the directories on PATH hold a genuine Node is an external deployment assumption.
    The resolved real path is what runs, so a link swapped after this check changes nothing the check already saw."""
    found, refused = path_executable((root,), NODE_NAMES, search)
    if found:
        return found, None
    where = f'; the only candidate is inside the project ({refused[0]})' if refused else ''
    return None, ('no trusted node executable was found on PATH (empty, relative and project-local entries are not '
                  'searched, and the working directory is not either)' + where)


def path_executable(projects, names, search, *, exclude_cwd=False):
    roots = {path for root in projects for path in (os.path.realpath(root), os.path.abspath(root))}
    cwd = os.path.normcase(os.path.realpath(os.getcwd())) if exclude_cwd else None
    walked = os.environ.get('PATH', '') if search is None else search
    refused = []
    for entry in walked.split(os.pathsep):
        entry = entry.strip('"') if os.name == 'nt' else entry
        if not entry or not absolute_entry(entry):
            continue
        written = os.path.abspath(entry)
        if exclude_cwd and not any(os.path.isfile(os.path.join(entry, name)) for name in names):
            continue
        folder = os.path.realpath(entry)
        for name in names:
            found = os.path.realpath(os.path.join(folder, name))
            if exclude_cwd and (cwd in (os.path.normcase(place) for place in (written, folder, os.path.dirname(found)))
                                or (os.name == 'nt' and not found.lower().endswith('.exe'))):
                continue
            if not os.path.isfile(found) or (os.name != 'nt' and not os.access(found, os.X_OK)):
                continue
            if any(path_inside(place, inside) for place in (written, folder, found) for inside in roots):
                refused.append(found)
            else:
                return found, refused
    return None, refused


def analyzer_command(root, name, pins, workdir):
    """(argv, parser identity) after the pinned parser file has been located and its SHA-256 compared."""
    pin = pins[name]
    node, reason = trusted_node(root)
    if node is None:
        raise AnalyzerProblem('unavailable', reason)
    file, version = locate_parser(root, pin['parser'])
    actual = digest(file.read_bytes())
    if actual != pin['sha256']:
        raise AnalyzerProblem('unavailable', f'the parser file changed: pinned {pin["sha256"][:12]}, found {actual[:12]}')
    script = Path(workdir) / 'analyzer.cjs'
    script.write_text(JS_FAMILY_SCRIPT, encoding='utf-8')
    return [node, '--no-warnings', str(script)], {'name': pin['parser'], 'version': version, 'sha256': actual,
                                                    'file': str(file)}


def whole(value, minimum=1):
    return type(value) is int and value >= minimum


IMPORT_KINDS = ('import', 'export', 'import-equals', 'import-type', 'require', 'dynamic-import')


def validate_analysis(response, name, parser, sent, capability='comments'):
    """Strict protocol 1 response -> {id: result}. Anything else is invalid output, never a pass."""
    if (not isinstance(response, dict) or set(response) != {'protocol', 'analyzer', 'results'}
            or not whole(response['protocol']) or response['protocol'] != ANALYZER_PROTOCOL):
        raise ValueError('response is not a protocol 1 analysis')
    identity = response['analyzer']
    expected = {'name': parser['name'], 'version': parser['version'], 'sha256': parser['sha256']}
    if (not isinstance(identity, dict) or set(identity) != {'id', 'version', 'parser'} or identity['id'] != name
            or identity['version'] != ANALYZERS[name]['version'] or identity['parser'] != expected):
        raise ValueError('analyzer identity, version or parser does not match the request')
    results = response['results']
    if not isinstance(results, list) or len(results) != len(sent):
        raise ValueError('results do not cover each requested file exactly once')
    found = {}
    for item in results:
        if not isinstance(item, dict) or not isinstance(item.get('id'), str) or item['id'] not in sent or item['id'] in found:
            raise ValueError('result names an unknown or repeated file')
        lines = sent[item['id']]
        if item.get('status') == 'parse-error':
            if set(item) != {'id', 'status', 'message'} or not isinstance(item['message'], str) or not item['message'].strip():
                raise ValueError('parse-error result needs a message')
        elif item.get('status') == 'ok' and capability == 'imports':
            if set(item) != {'id', 'status', 'imports'} or not isinstance(item['imports'], list):
                raise ValueError('ok imports result has unexpected fields')
            for edge in item['imports']:
                if (not isinstance(edge, dict) or set(edge) != {'specifier', 'line', 'kind', 'literal'}
                        or type(edge['literal']) is not bool or edge['kind'] not in IMPORT_KINDS
                        or not whole(edge['line']) or edge['line'] > lines
                        or (edge['specifier'] is not None and not isinstance(edge['specifier'], str))
                        or (edge['literal'] != (edge['specifier'] is not None))):
                    raise ValueError('import entry is malformed or outside the file')
        elif item.get('status') == 'ok':
            if (set(item) != {'id', 'status', 'syntaxHash', 'comments', 'preserved'}
                    or not (item['syntaxHash'] is None or (isinstance(item['syntaxHash'], str)
                                                           and re.fullmatch('[0-9a-f]{64}', item['syntaxHash'])))
                    or not isinstance(item['comments'], list) or not isinstance(item['preserved'], list)):
                raise ValueError('ok result has unexpected fields')
            for span in item['comments']:
                if (not isinstance(span, dict) or set(span) != {'first', 'last', 'kind'}
                        or not whole(span['first']) or not whole(span['last']) or not span['first'] <= span['last'] <= lines
                        or span['kind'] not in ('comment', 'statement', 'jsx')):
                    raise ValueError('comment range is outside the file')
            for span in item['preserved']:
                if (not isinstance(span, dict) or set(span) != {'line', 'reason'} or not whole(span['line'])
                        or span['line'] > lines or span['reason'] not in ('license', 'compiler-directive')):
                    raise ValueError('preserved range is outside the file')
        else:
            raise ValueError('result status must be ok or parse-error')
        found[item['id']] = item
    return found


def wire_size(text):
    """Bytes one string occupies in the ASCII JSON request (escapes included), not its UTF-8 length."""
    return len(json.dumps(text))


class Exchange(NamedTuple):
    status: str
    returncode: Optional[int]
    stdout: bytes
    stderr: bytes


def exchange(command, request, workdir, environment, timeout):
    """Run one analyzer process under bounded I/O and an explicit wall-clock limit.

    stdout is read up to the output limit plus one byte; more kills the process (status `overflow`). stderr keeps
    at most the stderr limit and discards the rest. On timeout or overflow Dune terminates the process it started
    (TerminateProcess on Windows, SIGKILL elsewhere). Descendants it did not start are neither tracked nor stopped;
    reader threads are daemons and are abandoned after the grace period if a descendant still holds a pipe.
    """
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               cwd=workdir, env=environment)
    overflow = threading.Event()
    captured = {'out': bytearray(), 'err': bytearray()}

    def pump(stream, sink, limit, stops):
        try:
            while True:
                chunk = stream.read1(65536)
                if not chunk:
                    return
                if len(sink) <= limit:
                    sink += chunk[:limit + 1 - len(sink)]
                if stops and len(sink) > limit:
                    overflow.set()
                    process.kill()
                    return
        except (OSError, ValueError):
            return
        finally:
            # The reader owns its pipe: close it when reading ends, even if a descendant kept it open past the grace
            # period. release() cannot close a pipe a live reader still holds, so without this the pipe is left for GC.
            try:
                stream.close()
            except (OSError, ValueError):
                pass

    def feed():
        try:
            process.stdin.write(request)
            process.stdin.close()
        except (OSError, ValueError):
            pass

    threads = [threading.Thread(target=pump, args=(process.stdout, captured['out'], ANALYZER_LIMITS['output'], True), daemon=True),
               threading.Thread(target=pump, args=(process.stderr, captured['err'], ANALYZER_LIMITS['stderr'], False), daemon=True),
               threading.Thread(target=feed, daemon=True)]
    for thread in threads:
        thread.start()
    status = 'exited'

    def release():
        """Join the readers under one grace deadline for all of them, then close the pipes no reader still holds."""
        deadline = time.monotonic() + ANALYZER_LIMITS['grace']
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        for stream, thread in zip((process.stdout, process.stderr, process.stdin), threads):
            if not thread.is_alive():
                try:
                    stream.close()
                except OSError:
                    pass

    try:
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            status = 'timeout'
            process.kill()
            process.wait()
    except BaseException:
        # KeyboardInterrupt and every other abort: stop and reap the process Dune started, release its pipes, and let
        # the original exception continue unchanged. A failure while cleaning up must not replace it.
        try:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=ANALYZER_LIMITS['grace'])
            release()
        except (OSError, subprocess.TimeoutExpired):
            pass
        raise
    if overflow.is_set():
        status = 'overflow'
    release()
    return Exchange(status, process.returncode, bytes(captured['out']), bytes(captured['err']))


def run_analyzer(root, name, pins, capability, files, deadline, guard=None):
    """One protocol exchange. Always returns a status; only 'ok' carries results.

    files: [(id, display name, normalized text)]. Exit 0 = response on stdout, exit 3 = the analyzer reports itself
    unavailable or incompatible (JSON), anything else = failed. A timeout and unreadable output are their own statuses.
    `guard`, when given, runs once before anything is prepared or started and raises if the approved snapshot is stale.
    """
    left = deadline - time.monotonic()
    if left <= 0:
        return {'status': 'timeout', 'message': 'the analysis time budget is exhausted'}
    if guard is not None:
        guard()
    with tempfile.TemporaryDirectory(prefix='dune-analyzer-', ignore_cleanup_errors=True) as workdir:
        try:
            command, parser = analyzer_command(root, name, pins, workdir)
        except AnalyzerProblem as problem:
            return {'status': problem.status, 'message': str(problem)}
        except OSError as error:
            return {'status': 'unavailable', 'message': f'the analyzer cannot be prepared ({error})'}
        request = json.dumps({'protocol': ANALYZER_PROTOCOL, 'analyzer': name, 'capability': capability,
                              'parser': parser, 'files': [{'id': i, 'name': n, 'text': t} for i, n, t in files]}).encode('ascii')
        if len(request) > ANALYZER_LIMITS['request']:
            return {'status': 'limit', 'message': f'the serialized request is {len(request)} bytes, over the '
                                                  f'{ANALYZER_LIMITS["request"]} byte analyzer limit'}
        environment = {k: v for k, v in os.environ.items() if not k.upper().startswith('NODE_')}
        try:
            result = exchange(command, request, workdir, environment, max(1, min(ANALYZER_LIMITS['seconds'], left)))
        except OSError as error:
            return {'status': 'unavailable', 'message': f'the analyzer cannot start ({error})'}
    if result.status == 'timeout':
        return {'status': 'timeout', 'message': f'the analyzer did not finish within {ANALYZER_LIMITS["seconds"]}s'}
    if result.status == 'overflow' or len(result.stdout) > ANALYZER_LIMITS['output']:
        return {'status': 'invalid-output', 'message': 'the analyzer output exceeds the limit'}
    problem = (result.stderr.decode('utf-8', 'replace').strip().splitlines() or [''])[0][:300]
    try:
        response = strict_json(result.stdout.decode('utf-8'))
    except ValueError:
        response = None
    if result.returncode == 3:
        if (isinstance(response, dict) and set(response) == {'protocol', 'status', 'message'}
                and response['protocol'] == ANALYZER_PROTOCOL and response['status'] in ('unavailable', 'incompatible')
                and isinstance(response['message'], str) and response['message'].strip()):
            return {'status': response['status'], 'message': response['message'][:300]}
        return {'status': 'invalid-output', 'message': 'the analyzer exit status 3 carried no valid report'}
    if result.returncode != 0:
        return {'status': 'failed', 'message': f'the analyzer exited with status {result.returncode}'
                + (': ' + problem if problem else '')}
    if response is None:
        return {'status': 'invalid-output', 'message': 'the analyzer output is not one JSON value'}
    try:
        results = validate_analysis(response, name, parser, {i: t.count('\n') + 1 for i, _, t in files}, capability)
    except ValueError as error:
        return {'status': 'invalid-output', 'message': str(error)}
    return {'status': 'ok', 'message': None, 'parser': {k: v for k, v in parser.items() if k != 'file'},
            'results': results}


def file_limit(data):
    """The one per-file size rule shared by comment scans and syntax comparison; None when the file may be sent."""
    if len(data) > ANALYZER_LIMITS['file']:
        return 'the file is larger than the analyzer limit'
    return None


class AnalyzerRun:
    """Batched exchanges for one scan. Selection is the adapter's, authorization is the caller's.

    `active` is False when the caller did not authorize execution; files then stay unchecked and say so.
    """

    FIXES = {'unavailable': 'install the pinned parser, or remove {where} (re-approval required)',
             'incompatible': 'use a CommonJS release of the pinned parser, or remove {where}',
             'timeout': 'reduce the changed JavaScript-family files or inspect them with a project checker',
             'failed': 'inspect the analyzer failure; Dune will not treat the files as checked',
             'invalid-output': 'the analyzer violated protocol 1; Dune will not treat the files as checked',
             'limit': 'split the change or inspect the file with a project checker'}

    def __init__(self, root, pins, active, capability='comments', where='rules.comments.analyzers', guard=None):
        self.root, self.pins, self.active, self.capability, self.where, self.guard = root, pins, active, capability, where, guard
        self.suffixes = {s for name in pins for s in ANALYZERS[name]['suffixes']}
        self.deadline = time.monotonic() + ANALYZER_LIMITS['budget']
        idle = ('selected; no changed file needed analysis' if active
                else 'selected; execution was not authorized for this read-only check')
        self.outcomes, self.state = {}, {name: {'status': 'not-run', 'message': idle, 'parser': None, 'files': 0}
                                         for name in pins}

    def selects(self, suffix):
        return suffix in self.suffixes

    @staticmethod
    def prepare_text(data):
        return re.sub(rb'\r\n?', b'\n', data).decode('utf-8-sig')

    def key(self, name, data):
        return Path(name).suffix.lower(), digest(re.sub(rb'\r\n?', b'\n', data))

    def prepare(self, items):
        """Analyze every distinct (name, bytes) once, in bounded batches, before the scan reads results."""
        if not self.active:
            return
        batches, current, size = [], [], 0
        for name, data in items:
            key = self.key(name, data)
            if key in self.outcomes or any(key == k for k, _, _ in current):
                continue
            try:
                text = self.prepare_text(data)
            except UnicodeDecodeError:
                self.outcomes[key] = {'status': 'parse-error', 'message': 'the file is not valid UTF-8'}
                continue
            if file_limit(data):
                self.outcomes[key] = {'status': 'limit', 'message': file_limit(data)}
                for state in self.state.values():
                    if state['status'] in ('not-run', 'ok'):
                        state.update(status='limit', message=file_limit(data))
                continue
            weight = wire_size(text)
            if current and (len(current) >= ANALYZER_LIMITS['files'] or size + weight > ANALYZER_LIMITS['bytes']):
                batches.append(current)
                current, size = [], 0
            current.append((key, name, text))
            size += weight
        if current:
            batches.append(current)
        for batch in batches:
            files = [(str(index), name, text) for index, (_, name, text) in enumerate(batch)]
            for analyzer in self.pins:
                result = run_analyzer(self.root, analyzer, self.pins, self.capability, files, self.deadline, self.guard)
                state = self.state[analyzer]
                if result['status'] != 'ok':
                    state.update(status=result['status'], message=result['message'])
                    for key, _, _ in batch:
                        self.outcomes[key] = {'status': result['status'], 'message': result['message']}
                    continue
                if state['status'] == 'not-run':
                    state.update(status='ok', message=None)
                state.update(parser=result['parser'], files=state['files'] + len(batch))
                for (key, _, _), file in zip(batch, files):
                    item = result['results'][file[0]]
                    self.outcomes[key] = (
                        {'status': 'parse-error', 'message': item['message']} if item['status'] == 'parse-error' else
                        {'status': 'ok', 'imports': item['imports']} if self.capability == 'imports' else
                        {'status': 'ok', 'comments': sorted({(s['first'], s['last']) for s in item['comments']}),
                         'preserved': item['preserved']})

    def outcome(self, name, data):
        """What the scan needs for one file: ok + ranges, or a status with a message and a fix."""
        if not self.active:
            return {'status': 'not-run'}
        item = self.outcomes.get(self.key(name, data))
        if item is None:
            return {'status': 'failed', 'message': 'the analyzer produced no result for this file',
                    'fix': self.FIXES['failed']}
        if item['status'] in ('ok', 'parse-error'):
            return item if item['status'] == 'ok' else {**item, 'fix': 'fix the file'}
        return {**item, 'fix': self.FIXES[item['status']].format(where=self.where)}

    def report(self):
        return {name: dict(state) for name, state in self.state.items()}


def syntax_compare(root, pins, name, before, after, guard=None):
    """Normalized syntax comparison of two versions of one file through the pinned analyzer.

    Equal means only that the parser produced the same tree once positions, comments and string statements are
    ignored. It is not evidence that behaviour, types, evaluation order or runtime effects are the same.
    """
    suffix = Path(name).suffix.lower()
    analyzer = next((n for n in pins if suffix in ANALYZERS[n]['suffixes'] and 'syntax' in ANALYZERS[n]['capabilities']), None)
    if analyzer is None:
        raise ValueError('No selected analyzer handles ' + suffix)
    run = AnalyzerRun(root, pins, True, guard=guard)
    texts = []
    for data in (before, after):
        try:
            texts.append(run.prepare_text(data))
        except UnicodeDecodeError:
            return {'status': 'parse-error', 'message': 'the file is not valid UTF-8', 'analyzer': analyzer}
        if file_limit(data):
            return {'status': 'limit', 'message': file_limit(data), 'analyzer': analyzer}
    files = [(str(i), name, t) for i, t in enumerate(texts)]
    result = run_analyzer(root, analyzer, pins, 'syntax', files, time.monotonic() + ANALYZER_LIMITS['budget'], guard)
    if result['status'] != 'ok':
        return {'status': result['status'], 'message': result['message'], 'analyzer': analyzer}
    items = [result['results'][i] for i, _, _ in files]
    failed = [item for item in items if item['status'] != 'ok']
    if failed:
        return {'status': 'parse-error', 'message': failed[0]['message'], 'analyzer': analyzer}
    if any(item['syntaxHash'] is None for item in items):
        return {'status': 'invalid-output', 'message': 'the analyzer returned no syntax digest', 'analyzer': analyzer}
    return {'status': 'ok', 'analyzer': analyzer, 'parser': result['parser'], 'equal': items[0]['syntaxHash'] == items[1]['syntaxHash'],
            'beforeSyntaxSha256': items[0]['syntaxHash'], 'afterSyntaxSha256': items[1]['syntaxHash']}


COMPLEXITY_METRICS = ('cyclomatic', 'nesting', 'length', 'parameters')
COMPLEXITY_LIMITS = {'bytes': 1 << 20, 'functions': 5000}
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
NESTING_STATEMENTS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.TryStar, ast.With, ast.AsyncWith, ast.Match)


def decision_points(node):
    """What one syntax node adds to cyclomatic complexity (McCabe): one per branch that can be skipped or repeated."""
    if isinstance(node, (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler)):
        return 1
    if isinstance(node, ast.BoolOp):
        return len(node.values) - 1
    if isinstance(node, ast.comprehension):
        return 1 + len(node.ifs)
    if isinstance(node, ast.match_case):
        irrefutable = isinstance(node.pattern, ast.MatchAs) and node.pattern.pattern is None and node.guard is None
        return 0 if irrefutable else 1
    return 0


def nesting_blocks(node):
    if isinstance(node, ast.Match):
        return [case.body for case in node.cases]
    blocks = [node.body] if isinstance(node.body, list) else []
    blocks += [handler.body for handler in getattr(node, 'handlers', [])]
    return blocks + [getattr(node, 'orelse', []), getattr(node, 'finalbody', [])]


def nesting_depth(statements, depth, chained=False):
    """Deepest control-structure nesting below `statements`; `elif` continues its chain instead of nesting."""
    deepest = depth
    for statement in statements:
        if isinstance(statement, DEFINITIONS) or not isinstance(statement, NESTING_STATEMENTS):
            continue
        level = depth if chained else depth + 1
        deepest = max(deepest, level)
        for index, block in enumerate(nesting_blocks(statement)):
            elif_chain = (isinstance(statement, ast.If) and len(block) == 1 and isinstance(block[0], ast.If)
                          and block is statement.orelse and block[0].col_offset == statement.col_offset)
            deepest = max(deepest, nesting_depth(block, level, elif_chain))
    return deepest


def function_record(function, qualname):
    cyclomatic, pending = 1, list(reversed(function.body))
    while pending:
        node = pending.pop()
        if isinstance(node, DEFINITIONS):
            continue
        cyclomatic += decision_points(node)
        pending.extend(reversed(list(ast.iter_child_nodes(node))))
    arguments = function.args
    return {'qualname': qualname, 'line': function.lineno, 'cyclomatic': cyclomatic,
            'nesting': nesting_depth(function.body, 0), 'length': function.end_lineno - function.lineno + 1,
            'parameters': (len(arguments.posonlyargs) + len(arguments.args) + len(arguments.kwonlyargs)
                           + (arguments.vararg is not None) + (arguments.kwarg is not None))}


def function_metrics(data):
    """Deterministic complexity metrics of every function and method of one Python source.

    `identity` is the lexical qualified name (`Class.method`, `outer.<locals>.inner`), with `#2`, `#3` for further
    definitions of the same name in source order; it never depends on line numbers. Lambdas are expressions of their
    enclosing function. Statements of a class body belong to no function. Status is `ok`, `parse-error` or `limit`.
    """
    if len(data) > COMPLEXITY_LIMITS['bytes']:
        return {'status': 'limit', 'message': f"larger than {COMPLEXITY_LIMITS['bytes']} bytes", 'functions': []}
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError) as error:
        return {'status': 'parse-error', 'message': str(error), 'functions': []}
    except (RecursionError, MemoryError):
        return {'status': 'limit', 'message': 'too deeply nested to parse', 'functions': []}
    records, seen, pending = [], Counter(), [(node, '') for node in reversed(tree.body)]
    while pending:
        node, scope = pending.pop()
        if isinstance(node, ast.ClassDef):
            name, inner = node.name, node.name
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name, inner = node.name, node.name + '.<locals>'
        else:
            pending.extend((child, scope) for child in reversed(list(ast.iter_child_nodes(node))))
            continue
        qualified = scope + name
        if not isinstance(node, ast.ClassDef):
            seen[qualified] += 1
            if len(records) >= COMPLEXITY_LIMITS['functions']:
                return {'status': 'limit', 'message': f"more than {COMPLEXITY_LIMITS['functions']} functions", 'functions': []}
            try:
                record = function_record(node, qualified)
            except RecursionError:  # nesting_depth recurses once per nested block, e.g. an `elif` chain of about a thousand
                return {'status': 'limit', 'message': 'too deeply nested to measure', 'functions': []}
            record['identity'] = qualified if seen[qualified] == 1 else f'{qualified}#{seen[qualified]}'
            records.append(record)
        pending.extend((child, scope + inner + '.') for child in reversed(list(ast.iter_child_nodes(node))))
    return {'status': 'ok', 'functions': records}


def complexity_thresholds(value):
    """Explicit thresholds only: no metric is checked unless the adapter names its limit."""
    if (not isinstance(value, dict) or not value or set(value) - set(COMPLEXITY_METRICS)
            or any(type(limit) is not int or limit < 1 for limit in value.values())):
        raise ValueError(f'thresholds must name at least one of {list(COMPLEXITY_METRICS)} with an integer limit of 1 or more')
    return value


def complexity_findings(current, base, thresholds, ratchet=False):
    """Functions of `current` whose metric exceeds its threshold (value > limit; equal passes).

    With `ratchet`, an exceeding function that exists at the approved base with the same identity is tolerated while it
    is no worse than at the base. A base that is missing or could not be measured tolerates nothing.
    """
    complexity_thresholds(thresholds)
    earlier = {}
    if ratchet and base is not None and base['status'] == 'ok':
        earlier = {item['identity']: item for item in base['functions']}
    found = []
    for item in current['functions']:
        for metric in COMPLEXITY_METRICS:
            limit = thresholds.get(metric)
            if limit is None or item[metric] <= limit:
                continue
            before = earlier.get(item['identity'], {}).get(metric)
            if before is not None and item[metric] <= before:
                continue
            found.append({'identity': item['identity'], 'line': item['line'], 'metric': metric, 'value': item[metric],
                          'threshold': limit, 'base': before})
    return sorted(found, key=lambda hit: (hit['line'], COMPLEXITY_METRICS.index(hit['metric'])))


DUPLICATION_LIMITS = {'files': 2000, 'bytes': 1 << 20, 'windows': 500000}
STRUCTURE = {tokenize.INDENT: '\0INDENT', tokenize.DEDENT: '\0DEDENT'}
FSTRING_START, FSTRING_END = getattr(tokenize, 'FSTRING_START', None), getattr(tokenize, 'FSTRING_END', None)


def source_bytes(data):
    """The bytes a source is judged by: text is UTF-8 encoded, so text and bytes of one source are one source."""
    if isinstance(data, str):
        try:
            return data.encode('utf-8')
        except UnicodeEncodeError:
            return None
    return bytes(data)


def source_lines(data):
    """Decoded source lines with Python's universal newlines: CRLF, CR and LF all end a physical line (a literal
    newline inside a string is one `\\n`, as the compiler reads it). Explicit `\\r` escape sequences are unchanged."""
    # The encoding declaration sits on the first or second physical line, and BytesIO.readline ends a line at LF only: with CR-only
    # or mixed endings the "first line" would be the whole file and a non-UTF-8 byte anywhere in it would be an invalid
    # declaration. Detection therefore reads a copy whose endings are universal newlines (a CR byte is never part of a character
    # in an ASCII-compatible source encoding); the original bytes are what is decoded.
    lines_for_detection = data.replace(b'\r\n', b'\n').replace(b'\r', b'\n')
    encoding, _ = tokenize.detect_encoding(io.BytesIO(lines_for_detection).readline)
    text = data.decode(encoding).replace('\r\n', '\n').replace('\r', '\n')
    *whole, last = text.split('\n')
    return [line + '\n' for line in whole] + ([last] if last else [])


def source_between(lines, start, end):
    """The exact source text from (row, column) `start` to `end`, rows counted from 1."""
    if start[0] == end[0]:
        return lines[start[0] - 1][start[1]:end[1]]
    return lines[start[0] - 1][start[1]:] + ''.join(lines[start[0]:end[0] - 1]) + lines[end[0] - 1][:end[1]]


def malformed_token(token, inside_fstring):
    """A token no Python source can contain. 3.11 reports a stray character (`$`, `?`, a lone quote) as an error token,
    3.12 as an ordinary OP or NAME token; both are rejected so one source gets one status on every version. This is a
    lexical check only: it does not claim the source is valid Python."""
    if token.type == tokenize.ERRORTOKEN:
        return True
    if inside_fstring:
        return False
    return (token.type == tokenize.OP and (token.string not in tokenize.EXACT_TOKEN_TYPES or token.string == '!')
            or token.type == tokenize.NAME and not token.string.isidentifier())


def identifier_character(text, first):
    """True for one character that can begin (`first`) or continue a Python identifier (XID_Start / XID_Continue, as `str.isidentifier`
    reads them). Lexical only: no normalization, the character is judged as written."""
    return len(text) == 1 and (text.isidentifier() if first else ('a' + text).isidentifier())


def rebuild_numeric_region(token, suffix, start, stream, remainder):
    """Replace a split token's tail and contiguous numeric candidates exactly once."""
    fragments = [suffix]
    stop = token.end
    while True:
        part = remainder.popleft() if remainder else next(stream, None)
        if part is None:
            break
        # Legacy boundaries may leave exponent digits in a NAME or a sign in an OP.
        if part.start != stop or not (part.type in (tokenize.NAME, tokenize.NUMBER)
                                      or part.type == tokenize.OP and part.string in ('+', '-', '.', '...')):
            remainder.appendleft(part)
            break
        fragments.append(part.string)
        stop = part.end

    row, column = start
    rebuilt = []
    for part in tokenize.generate_tokens(io.StringIO(''.join(fragments)).readline):
        if part.type not in (tokenize.NEWLINE, tokenize.ENDMARKER):
            rebuilt.append(part._replace(start=(row, column + part.start[1]),
                                         end=(row, column + part.end[1]), line=token.line))
    remainder.extendleft(reversed(rebuilt))


def lexical_tokens(tokens):
    """`tokenize` tokens with every identifier whole, so one source has one token stream on every Python version.

    The 3.11 tokenizer matches a name with `\\w+` and reports each other character, even a valid identifier character such as a
    combining mark or the middle dot, as its own ERRORTOKEN; 3.12 returns the identifier as one NAME. Directly adjacent NAME and
    ERRORTOKEN pieces that are identifier characters are joined into one NAME holding the exact source spelling (no NFKC), and
    the joined text must itself be a valid identifier. Every other ERRORTOKEN is passed on unchanged and is still rejected by
    `malformed_token`; pieces with any gap between them are never joined.

    3.11 matches `Whitespace + group(..., Name)`, so when the regex fails at a character that is not `\\w` the one character it
    reports is the first whitespace character before it: `x = \u2118y` gives an ERRORTOKEN for each space, then one for the
    character. Such a whitespace-only ERRORTOKEN is dropped only when the token directly after it is also an ERRORTOKEN (the
    character that failed, which is judged on its own); anywhere else it is passed on and rejected."""
    pending, blanks = None, []
    stream, remainder = iter(tokens), deque()
    while True:
        token = remainder.popleft() if remainder else next(stream, None)
        if token is None:
            break
        blank = token.type == tokenize.ERRORTOKEN and token.string in (' ', '\t', '\f')
        if blanks:
            if token.type == tokenize.ERRORTOKEN and token.start == blanks[-1].end:
                if blank:
                    blanks.append(token)
                    continue
                blanks = []
            else:
                yield from blanks
                blanks = []
        if blank:
            if pending is not None:
                yield pending
                pending = None
            blanks.append(token)
            continue
        joins = pending is not None and token.start == pending.end
        if joins and token.type in (tokenize.NUMBER, tokenize.OP):
            length = 0
            for character in token.string:
                if not identifier_character(character, False):
                    break
                length += 1
            if length and (pending.string + token.string[:length]).isidentifier():
                # A legacy NUMBER can extend past the name into an exponent sign.
                # Its suffix may also begin a literal spanning several old tokens.
                end = (token.start[0], token.start[1] + length)
                suffix = token.string[length:]
                if suffix:
                    rebuild_numeric_region(token, suffix, end, stream, remainder)
                token = token._replace(type=tokenize.NAME, string=token.string[:length], end=end)
        piece = token.type == tokenize.NAME or (token.type == tokenize.ERRORTOKEN and identifier_character(token.string, not joins))
        if piece and joins:
            pending = pending._replace(string=pending.string + token.string, end=token.end, type=tokenize.NAME)
            continue
        if pending is not None:
            yield pending
            pending = None
        if piece:
            pending = token if token.type == tokenize.NAME else token._replace(type=tokenize.NAME)
        else:
            yield token
    if pending is not None:
        yield pending
    yield from blanks


def duplication_items(data):
    """The ordered logical lines of one Python source, as comparable items, for Type-1 (exact) duplication.

    Comments, blank lines, line breaks inside brackets, spacing, the width of indentation and the kind of physical line
    ending are dropped. Every other token is kept exactly: identifiers, literals (their source text, so quotes, prefixes
    and escape sequences stay), keywords, operators and their order. A formatted string is one literal token holding its
    source text on every Python version (3.12 tokenizes its parts; they are put back together). Block structure is kept
    as INDENT/DEDENT items. Each item is `{'tokens': (...), 'start': line, 'end': line, 'structure': bool}`.
    Status is `ok` only for a source that tokenizes cleanly; it does not claim the source is valid Python.
    """
    data = source_bytes(data)
    if data is None:
        return {'status': 'parse-error', 'message': 'not encodable as UTF-8', 'items': []}
    if b'\0' in data:
        return {'status': 'parse-error', 'message': 'source contains a NUL byte', 'items': []}
    items, line, first, depth, opened = [], [], None, 0, None
    try:
        lines = source_lines(data)
        for token in lexical_tokens(tokenize.generate_tokens(iter(lines).__next__)):
            if malformed_token(token, depth > 0):
                raise tokenize.TokenError(f'malformed token {token.string!r} on line {token.start[0]}', token.start)
            if FSTRING_START is not None and token.type == FSTRING_START:
                opened = token.start if depth == 0 else opened
                depth += 1
            elif FSTRING_END is not None and token.type == FSTRING_END:
                depth -= 1
                if depth == 0:
                    first = opened[0] if first is None else first
                    line.append(source_between(lines, opened, token.end))
            elif depth > 0:
                continue
            elif token.type in STRUCTURE:
                items.append({'tokens': (STRUCTURE[token.type],), 'start': token.start[0], 'end': token.start[0], 'structure': True})
            elif token.type == tokenize.NEWLINE:
                if line:
                    items.append({'tokens': tuple(line), 'start': first, 'end': token.start[0], 'structure': False})
                line, first = [], None
            elif token.type not in (tokenize.COMMENT, tokenize.NL, tokenize.ENCODING, tokenize.ENDMARKER):
                first = token.start[0] if first is None else first
                line.append(token.string)
        if line:
            items.append({'tokens': tuple(line), 'start': first, 'end': first, 'structure': False})
    except (tokenize.TokenError, SyntaxError, ValueError, UnicodeDecodeError, LookupError, StopIteration) as error:
        return {'status': 'parse-error', 'message': str(error), 'items': []}
    return {'status': 'ok', 'items': items}


def duplication_parameters(window, tokens):
    """Explicit minimum size of a duplicate, in logical lines and in tokens; there is no default."""
    if any(type(value) is not int or value < 1 for value in (window, tokens)):
        raise ValueError('duplication needs integer window (logical lines) and tokens limits of 1 or more')
    return window, tokens


def duplication_index(files, window, tokens):
    """Every window of `window` consecutive logical lines with at least `tokens` tokens, by SHA-256 fingerprint.

    `files` maps project paths to source bytes or text. The size limit applies to the actual bytes (text is UTF-8
    encoded first), so a text and its bytes always get the same decision. The result keeps a per-file status, so an
    unparsable or oversized file is never treated as free of duplicates, and a `limit` status when the corpus is too
    large to index.
    """
    duplication_parameters(window, tokens)
    if len(files) > DUPLICATION_LIMITS['files']:
        return {'status': 'limit', 'message': f"more than {DUPLICATION_LIMITS['files']} files", 'files': {}, 'groups': {}}
    statuses, groups, windows = {}, {}, 0
    for name in sorted(files):
        data = source_bytes(files[name])
        if data is None:
            statuses[name] = 'parse-error'
            continue
        if len(data) > DUPLICATION_LIMITS['bytes']:
            statuses[name] = 'limit'
            continue
        parsed = duplication_items(data)
        statuses[name] = parsed['status']
        items = parsed['items']
        lines = [index for index, item in enumerate(items) if not item['structure']]
        for position in range(len(lines) - window + 1):
            # `window` consecutive logical lines, with the INDENT/DEDENT markers between them but not around them
            block = items[lines[position]:lines[position + window - 1] + 1]
            real = [item for item in block if not item['structure']]
            index = lines[position]
            if sum(len(item['tokens']) for item in real) < tokens:
                continue
            windows += 1
            if windows > DUPLICATION_LIMITS['windows']:
                return {'status': 'limit', 'message': f"more than {DUPLICATION_LIMITS['windows']} windows", 'files': statuses, 'groups': {}}
            fingerprint = hashlib.sha256(json.dumps([item['tokens'] for item in block], ensure_ascii=False,
                                                    separators=(',', ':')).encode('utf-8')).hexdigest()
            groups.setdefault(fingerprint, []).append((name, min(item['start'] for item in real), max(item['end'] for item in real), index))
    return {'status': 'ok', 'files': statuses, 'groups': groups}


def duplication_findings(current, base, window, tokens):
    """Duplicated blocks that are new relative to the approved base, with the completeness of the evaluation.

    A block (fingerprint) is new when it occurs more often in the current corpus than in the base corpus. Occurrences
    in files unchanged since the base cannot add to the count, so the extra ones are in changed files, and every
    occurrence in a changed file is reported as `{fingerprint, file, line, end, current, base}`, where `current` and
    `base` are that one fingerprint's occurrence counts: which copy is the new one is not decidable from the text. A
    block that occurs once is never a duplicate. `current` and `base` map paths to source; a path missing from `base` is
    a new file.

    The result says whether it is complete. `status` is `ok` only when every file of both sides was evaluated;
    `incomplete` when some file was unparsable or over the size limit (its path and status are in `incomplete`, and the
    per-side file statuses in `files` and `baseFiles`); `limit` when a corpus limit stopped the evaluation. An
    incomplete or limited result is never a pass: an absent finding proves nothing about a file that was not evaluated. A
    base file that could not be evaluated contributes nothing and tolerates nothing.
    """
    now, before = duplication_index(current, window, tokens), duplication_index(base, window, tokens)
    unevaluated = [{'side': side, 'file': name, 'status': state}
                   for side, index in (('current', now), ('base', before))
                   for name, state in sorted(index['files'].items()) if state != 'ok']
    outcome = {'files': now['files'], 'baseFiles': before['files'], 'incomplete': unevaluated}
    if now['status'] != 'ok' or before['status'] != 'ok':
        corpus = [{'side': side, 'file': None, 'status': 'limit', 'message': index['message']}
                  for side, index in (('current', now), ('base', before)) if index['status'] != 'ok']
        return {'status': 'limit', 'complete': False, 'message': '; '.join(f"{item['side']}: {item['message']}" for item in corpus),
                'findings': [], 'regions': [], **outcome, 'incomplete': corpus + unevaluated}
    changed = {name for name in current if name not in base or source_bytes(current[name]) != source_bytes(base[name])}
    found = []
    for fingerprint, places in now['groups'].items():
        earlier = len(before['groups'].get(fingerprint, ()))
        if len(places) < 2 or len(places) <= earlier:
            continue
        for name, line, end, _ in sorted(places):
            if name in changed:
                found.append({'fingerprint': fingerprint, 'file': name, 'line': line, 'end': end,
                              'current': len(places), 'base': earlier})
    found.sort(key=lambda hit: (hit['file'], hit['line'], hit['end'], hit['fingerprint']))
    regions = []
    for hit in found:
        if regions and regions[-1]['file'] == hit['file'] and hit['line'] <= regions[-1]['end']:
            region = regions[-1]
            region['end'], region['windows'] = max(region['end'], hit['end']), region['windows'] + 1
            region['maxCurrent'], region['minBase'] = max(region['maxCurrent'], hit['current']), min(region['minBase'], hit['base'])
            region['members'].append(hit)
        else:
            regions.append({'file': hit['file'], 'line': hit['line'], 'end': hit['end'], 'windows': 1,
                            'maxCurrent': hit['current'], 'minBase': hit['base'], 'members': [hit]})
    return {'status': 'incomplete' if unevaluated else 'ok', 'complete': not unevaluated,
            'findings': found, 'regions': regions, **outcome}

JS_RESOLVE = ('.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.mts', '.cts', '.json')
JS_SWAPS = {'.js': ('.ts', '.tsx'), '.jsx': ('.tsx',), '.mjs': ('.mts',), '.cjs': ('.cts',)}
DYNAMIC_CALLS = ('__import__', 'import_module', 'importlib.import_module')


def python_imports(data):
    """Static import statements and import_module/__import__ calls of one Python source."""
    found = []
    for node in ast.walk(ast.parse(data)):
        if isinstance(node, ast.Import):
            found += [{'line': node.lineno, 'kind': 'import', 'specifier': alias.name, 'level': 0,
                       'parts': alias.name.split('.'), 'name': None, 'literal': True} for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module.split('.') if node.module else []
            specifier = '.' * node.level + (node.module or '')
            found += [{'line': node.lineno, 'kind': 'import-from', 'specifier': specifier, 'level': node.level,
                       'parts': module, 'name': None if alias.name == '*' else alias.name, 'literal': True}
                      for alias in node.names]
        elif isinstance(node, ast.Call):
            func, chain = node.func, []
            while isinstance(func, ast.Attribute):
                chain.append(func.attr)
                func = func.value
            if isinstance(func, ast.Name) and '.'.join([func.id, *reversed(chain)]) in DYNAMIC_CALLS:
                argument = node.args[0] if node.args else None
                text = argument.value if isinstance(argument, ast.Constant) and isinstance(argument.value, str) else None
                literal = bool(text) and not text.startswith('.')
                found.append({'line': node.lineno, 'kind': 'dynamic-import', 'specifier': text if literal else None,
                              'level': 0, 'parts': text.split('.') if literal else [], 'name': None, 'literal': literal})
    return found


def resolve_dotted(base, edge, universe):
    """`import a.b.c` binds exactly module a.b.c; `from m import n` binds module m.n, else module m."""
    module = edge['parts']
    if edge['kind'] == 'import-from':
        options = ([module + [edge['name']]] if edge['name'] else []) + [module]
    else:
        options = [module]
    for option in options:
        stem = posixpath.join(*base, *option) if base or option else ''
        for candidate in ((stem + '.py',) if stem else ()) + (posixpath.join(stem, '__init__.py') if stem else '__init__.py',):
            if candidate in universe:
                return candidate
    return None


def python_target(name, edge, roots, universe):
    if not edge['literal']:
        return 'unresolved', None
    if edge['level']:
        base = [part for part in posixpath.dirname(name).split('/') if part]
        if edge['level'] - 1 > len(base):
            return 'unresolved', None
        target = resolve_dotted(base[:len(base) - (edge['level'] - 1)], edge, universe)
        return ('internal', target) if target else ('unresolved', None)
    for root in roots:
        target = resolve_dotted([] if root == '.' else root.split('/'), edge, universe)
        if target:
            return 'internal', target
    if '.' not in roots and resolve_dotted([], edge, universe):
        # The name leads to a project file, just not through a declared root. Calling it a third-party package would
        # hide a local dependency, and resolving it would widen what the rule governs: it is reported as unresolved.
        return 'outside-roots', None
    return 'external', None


def javascript_target(name, edge, aliases, universe):
    specifier = edge['specifier']
    if not edge['literal'] or specifier is None:
        return 'unresolved', None
    if specifier.startswith('.'):
        joined = posixpath.normpath(posixpath.join(posixpath.dirname(name), specifier))
    else:
        prefix = next((p for p in sorted(aliases, key=len, reverse=True) if specifier.startswith(p)), None)
        if prefix is None:
            return 'external', None
        directory = aliases[prefix]
        joined = posixpath.normpath(posixpath.join('' if directory == '.' else directory, specifier[len(prefix):]))
    suffix = posixpath.splitext(joined)[1]
    stem = joined[:-len(suffix)] if suffix in JS_SWAPS else None
    candidates = [joined, *(joined + e for e in JS_RESOLVE), *(f'{joined}/index{e}' for e in JS_RESOLVE),
                  *((stem + e for e in JS_SWAPS[suffix]) if stem is not None else ())]
    target = next((c for c in candidates if c in universe), None)
    return ('internal', target) if target else ('unresolved', None)


def import_edges(name, data, suffix, run, rule, universe):
    """Resolved static import edges of one file version, or why they cannot be known."""
    if suffix == '.py':
        try:
            raw = python_imports(data)
        except (SyntaxError, ValueError, RecursionError) as error:
            return {'status': 'parse-error', 'message': f'cannot parse ({error})', 'fix': 'fix the Python source'}
        roots = rule.get('roots', ['.'])
        resolved = [(edge, *python_target(name, edge, roots, universe)) for edge in raw]
    else:
        result = run.outcome(name, data) if run is not None and run.selects(suffix) else {'status': 'not-run'}
        if result['status'] == 'parse-error':
            return {'status': 'parse-error', 'message': f'cannot parse ({result["message"]})', 'fix': result['fix']}
        if result['status'] != 'ok':
            return {'status': result['status'],
                    'message': f'analyzer js-family {result["status"]}: {result.get("message")}' if result['status'] != 'not-run' else '',
                    'fix': result.get('fix')}
        aliases = rule.get('aliases', {})
        resolved = [(edge, *javascript_target(name, edge, aliases, universe)) for edge in result['imports']]
    return {'status': 'ok', 'edges': [{'line': edge['line'], 'kind': edge['kind'], 'specifier': edge['specifier'],
                                       'status': 'unresolved' if status == 'outside-roots' else status, 'target': target,
                                       'why': 'outside-roots' if status == 'outside-roots' else None}
                                      for edge, status, target in resolved]}


def boundary_hits(name, edges, boundaries):
    """(boundary, target, edge) for every governed edge that crosses a forbidden line without an approved interface."""
    hits = []
    for edge in edges:
        target = edge['target']
        if target is None or target == name:
            continue
        for item in boundaries:
            if (matches(name, item['from']) and matches(target, item['forbid'])
                    and not matches(target, item.get('allow', ()))):
                hits.append((item['name'], target, edge))
    return hits


def scan_comments(root, rule, mode='normal', analysis=None, run_analyzers=False, guard=None):
    return scan_source(root, rule, mode, 'comments', analysis=analysis, run_analyzers=run_analyzers, guard=guard)


def scan_restricted_apis(root, rule, mode='normal', advisories=None):
    return scan_source(root, rule, mode, 'restrictedApis', advisories)[0]


def python_finding(rule_name, kind, advisory):
    if rule_name == 'exceptionHandlers':
        message = {'placeholder': 'exception handler contains only pass or ellipsis',
                   'continue': 'continue-only exception handler may discard an error',
                   'return-none': 'return-None-only exception handler may discard an error'}[kind]
        return message, 'review recovery, explicit propagation or a documented rule-local exception'
    if rule_name == 'restrictedDelays':
        message = 'possible synchronous time.sleep() call' if advisory else 'restricted synchronous time.sleep() call'
        return message, 'use a meaningful synchronization mechanism or review an explicit delay exception'
    return (f'possible Python call to {kind}()', 'review the ambiguous binding') if advisory else (
        f'restricted Python call to {kind}()', 'use a data parser or explicit function dispatch')


def scan_python_rule(root, rule, rule_name, mode='normal', advisories=None):
    return scan_source(root, rule, mode, rule_name, advisories)[0]


def scan_source(root, rule, mode, rule_name, advisories=None, analysis=None, run_analyzers=False, guard=None):
    """Shared Git snapshots for the two built-in source checks.

    normal    working tree and HEAD against the approved base
    staged    the exact index blobs against the approved base; the working tree is never read
    inventory all working-tree findings, base-independent; reports, never gates
    No mode runs project-controlled programs, except the analyzers the adapter selected and the caller
    authorized with run_analyzers (the Stop hook after approval, or an explicit check --analyzers).
    """
    if mode not in MODES:
        raise ValueError('Unknown check mode: ' + str(mode))
    restricted = rule_name in PYTHON_RULES
    bounded = rule_name == BOUNDARIES
    suffixes = ('.py',) if restricted else ('.py',) + JS_FAMILY if bounded else COMMENTED + UNCHECKED
    pooled = () if bounded else suffixes
    scoped = rule['boundaries'] if bounded else ()
    found, unchecked = [], []
    include, exclude = rule.get('include', ['*']), rule.get('exclude', [])

    def note(name, message, line=None, fix=None):
        found.append(violation(rule_name, name, message, line, fix, mode))

    original = head = entries = None
    if mode != 'inventory':
        base = rule['base']
        if not has_commit(root, base):
            mode_hint = clone_mode(root)
            if mode_hint != 'ordinary':
                raise object_problem(mode_hint, 'base commit ' + base[:12])
            return [violation(rule_name, '.dune-hook.json', f'base commit {base[:12]} is unavailable',
                              fix='restore that history', scope=mode)], []
        original = tree_files(root, base)
    if mode == 'staged':
        entries = index_entries(root)
        names = set(entries)
    else:
        head = tree_files(root, 'HEAD') if mode == 'normal' else {}
        working = git_names(root, 'ls-files', '--cached', '--others', '--exclude-standard')
        names = working | set(head)

        def working_file(name):
            path = root / name
            if not path.is_file():
                return False
            # After a case-only move the old spelling may still resolve on Windows.
            if os.name == 'nt' and name not in working:
                return path.resolve().as_posix() == path.absolute().as_posix()
            return True

    if mode == 'staged':
        available = rename_sources(root, original, entries.__contains__, include, exclude, pooled)
    elif mode == 'normal':
        committed = rename_sources(root, original, head.__contains__, include, exclude, pooled)
        available = rename_sources(root, original, working_file, include, exclude, pooled)

    # Each snapshot resolves imports against its own project files: the approved base against the base tree, the
    # working tree (or the index, or HEAD) against that tree. Mixing them would let a file that exists only in one of
    # them make an import resolve, or fail to resolve, in the other.
    base_universe = frozenset(original or ())
    if mode == 'staged':
        current_universes = {'': frozenset(entries)}
    else:
        current_universes = {'': frozenset(name for name in names if working_file(name)),
                             ' (committed in HEAD)': frozenset(head)}
    resolvable = ('.py',) + JS_RESOLVE
    changes = {}

    def importable(name):
        return Path(name).suffix.lower() in resolvable

    def changes_for(where):
        """(sources, assets): what differs between the approved base and the snapshot `where` and could change the edges
        of an importer whose own bytes did not.

        A removed file can shift an import to a lower-priority candidate or leave it unresolved, so any removal counts. An
        added file can only create a new boundary hit when it matches a forbidden pattern, so only those count. A file with
        a .py or JavaScript-family suffix can be reached by an extension-less specifier or an index file, so it concerns
        every importer. Any other file (css, svg, a data file, a name without extension) is reachable only by the
        JavaScript resolver, through a specifier written verbatim, so it concerns every JavaScript-family importer in
        scope. It is deliberately not narrowed by looking for the file's name in the importer's bytes: the resolver works
        on the decoded specifier and on aliases, so a name in the bytes is neither necessary (an escape sequence, an alias
        that names the file itself) nor reliable.
        """
        if where not in changes:
            universe = current_universes[where]
            gone = base_universe - universe
            new = {name for name in universe - base_universe if any(matches(name, item['forbid']) for item in scoped)}
            changes[where] = (any(importable(name) for name in gone | new),
                              any(not importable(name) for name in gone | new))
        return changes[where]

    def universe_affects(where, suffix):
        sources, assets = changes_for(where)
        return sources or (suffix in JS_FAMILY and assets)

    run = None
    if rule_name in ('comments', BOUNDARIES) and rule.get('analyzers'):
        run = AnalyzerRun(root, rule['analyzers'], run_analyzers, 'imports' if bounded else 'comments',
                          'rules.dependencyBoundaries.analyzers' if bounded else 'rules.comments.analyzers', guard)

    # One pass decides, per file version: what was selected (snapshot), whether the rule governs it (scope), whether the
    # approved rename exemption covers it, and so whether it needs analysis. The analyzer plan and the findings below
    # both read this queue, so the two can never disagree about which versions exist or which were exempted.
    queue = []
    for name in sorted(names):
        suffix = Path(name).suffix.lower()
        if suffix not in suffixes or not matches(name, include) or matches(name, exclude):
            continue
        if bounded and not any(matches(name, item['from']) for item in scoped):
            continue
        selected = []
        problems = []
        if mode == 'staged':
            if any(stage for _, _, stage in entries[name]):
                queue.append((name, suffix, [('unmerged index entry; the merge is unresolved', 'resolve and stage the file')], []))
                continue
            file_mode, oid, _ = entries[name][0]
            if file_mode not in ('100644', '100755'):
                continue
            try:
                selected.append(('', git_output(root, 'cat-file', 'blob', oid)))
            except (subprocess.CalledProcessError, GitObjectUnavailable) as error:
                problems.append((f'cannot read index blob ({error})', None))
        else:
            if working_file(name):
                try:
                    selected.append(('', project_file(root, name).read_bytes()))
                except (OSError, ValueError) as error:
                    problems.append((f'cannot read ({error})', None))
            if mode == 'normal' and name in head:
                if head[name] != original.get(name):
                    selected.append((' (committed in HEAD)', git_output(root, 'cat-file', 'blob', head[name])))
                elif bounded and universe_affects(' (committed in HEAD)', suffix):
                    # HEAD is a snapshot of its own: its bytes equal the base's, but the files its imports resolve to may not.
                    selected.append((' (committed in HEAD)', git_output(root, 'cat-file', 'blob', head[name])))
        versions = []
        for where, data in selected:
            unchanged = mode != 'inventory' and blob_id(data, base) == original.get(name)
            if unchanged and not (bounded and universe_affects(where, suffix)):
                continue
            # An unchanged importer is judged again when the files its imports resolve to were added, deleted or moved:
            # its bytes are the same but its edges may not be.
            decision = 'recheck' if unchanged else 'check'
            if b'\0' in data and (suffix in COMMENTED or (run is not None and run.active and run.selects(suffix))):
                # Identical bytes to the approved base already failed there and tolerate nothing; a file whose bytes
                # changed is a new parse failure. A read failure or an analyzer failure never takes this path.
                decision = 'baseline' if decision == 'recheck' else 'nul'
            elif mode != 'inventory' and name not in original:
                pool = committed if where else available
                key = suffix, normalized_id(data, base)
                if pool[key] > 0:
                    pool[key] -= 1
                    decision = 'exempt'
            versions.append((where, data, decision))
        if problems or versions:
            queue.append((name, suffix, problems, versions))

    if run is not None:
        plan = [(name, data) for name, suffix, _, versions in queue if run.selects(suffix)
                for _, data, decision in versions if decision in ('check', 'recheck')]
        if bounded:
            # A boundary change is judged against the same file at the approved base, so that version is analyzed too.
            for name, suffix, _, versions in queue:
                if (run.selects(suffix) and mode != 'inventory' and name in original
                        and any(decision in ('check', 'recheck') for _, _, decision in versions)):
                    older = git_output(root, 'cat-file', 'blob', original[name])
                    if b'\0' not in older:
                        plan.append((name, older))
        run.prepare(plan)

    for name, suffix, problems, versions in queue:
        for message, fix in problems:
            note(name, message, fix=fix)
        previous = git_output(root, 'cat-file', 'blob', original[name]) if mode != 'inventory' and name in original else b''
        reported = set()
        reported_unchecked = False
        for where, data, decision in versions:
            lines = None
            if decision == 'baseline':
                continue
            if decision == 'nul':
                note(name, f'cannot parse{where} (NUL byte)', fix='fix the file')
                continue
            if decision == 'exempt':
                continue
            if bounded:
                if not any(matches(name, item['from']) for item in scoped):
                    continue
                found_edges = import_edges(name, data, suffix, run, rule, current_universes[where])
                if found_edges['status'] == 'not-run':
                    if not reported_unchecked:
                        unchecked.append(name)
                        reported_unchecked = True
                        if advisories is not None:
                            advisories.append(violation(
                                rule_name, name, 'not checked: no authorized analyzer parsed this JavaScript-family file',
                                fix='select the js-family analyzer in the adapter and approve it, or review the imports yourself',
                                scope=mode))
                    continue
                if found_edges['status'] == 'parse-error' and decision == 'recheck':
                    # Same bytes as the approved base: an unparsable file is not a new effect of the moved files.
                    continue
                if found_edges['status'] != 'ok':
                    note(name, found_edges['message'] + where, fix=found_edges['fix'])
                    continue
                # What the approved base already contained is counted, not collected: a second occurrence of an
                # already tolerated import is new even though its kind and specifier are the same.
                tolerated, quiet = Counter(), Counter()
                if mode != 'inventory' and name in original:
                    older = import_edges(name, previous, suffix, run, rule, base_universe)
                    if older['status'] == 'ok':
                        tolerated = Counter((boundary, target) for boundary, target, _ in boundary_hits(name, older['edges'], scoped))
                        quiet = Counter((edge['kind'], edge['specifier']) for edge in older['edges'] if edge['status'] == 'unresolved')
                ordinals = Counter()
                for boundary, target, edge in sorted(boundary_hits(name, found_edges['edges'], scoped), key=lambda hit: hit[2]['line']):
                    if mode != 'inventory' and tolerated[(boundary, target)] > 0:
                        tolerated[(boundary, target)] -= 1
                        continue
                    ordinals[boundary, target, edge['line']] += 1
                    key = boundary, target, edge['line'], ordinals[boundary, target, edge['line']]
                    if key not in reported:
                        reported.add(key)
                        note(name, f"boundary {boundary} forbids importing {target} ({edge['kind']} {edge['specifier']!r})" + where,
                             edge['line'], 'import through an approved interface in the boundary allow list, or move the shared code')
                for edge in sorted((e for e in found_edges['edges'] if e['status'] == 'unresolved'), key=lambda e: e['line']):
                    if mode != 'inventory' and quiet[(edge['kind'], edge['specifier'])] > 0:
                        quiet[(edge['kind'], edge['specifier'])] -= 1
                        continue
                    ordinals['unresolved', edge['kind'], edge['specifier'], edge['line']] += 1
                    key = 'unresolved', edge['kind'], edge['specifier'], edge['line'], ordinals['unresolved', edge['kind'], edge['specifier'], edge['line']]
                    if key in reported:
                        continue
                    reported.add(key)
                    message = (f"cannot resolve {edge['kind']} {edge['specifier']!r} to a project file" if edge['specifier'] is not None
                               else f"cannot resolve a {edge['kind']} with a non-literal specifier")
                    fix = 'use a static specifier that resolves to a project file (see roots and aliases)'
                    if edge.get('why') == 'outside-roots':
                        message += ' (it names a project file outside the configured roots)'
                        fix = 'import it through a configured root, or declare the source directory in roots (which widens what is governed)'
                    message += where
                    if rule.get('onUnresolved') == 'block':
                        note(name, message, edge['line'], fix)
                    elif advisories is not None:
                        advisories.append(violation(rule_name, name, message, edge['line'], fix, mode))
                continue
            if restricted:
                try:
                    prior = previous if mode != 'inventory' and name in original else None
                    classify = {'restrictedApis': classify_calls, 'restrictedDelays': delay_calls,
                                'exceptionHandlers': handler_occurrences}[rule_name]
                    selected = {'restrictedApis': rule.get('apis', PYTHON_APIS),
                                'restrictedDelays': ('time.sleep',),
                                'exceptionHandlers': ('placeholder', 'continue', 'return-none')}[rule_name]
                    calls, uncertain = new_calls(data, prior, selected, classify)
                except (SyntaxError, ValueError, RecursionError) as error:
                    note(name, f'cannot parse{where} ({error})', fix='fix the Python source')
                    continue
                if advisories is not None:
                    for first, column, _, api in uncertain:
                        key = first, column, api, 'advisory'
                        if key not in reported:
                            reported.add(key)
                            message, fix = python_finding(rule_name, api, True)
                            advisories.append(violation(rule_name, name, message + where, first, fix, mode))
                for first, column, _, api in calls:
                    key = first, column, api
                    if key not in reported:
                        reported.add(key)
                        message, fix = python_finding(rule_name, api, False)
                        note(name, message + where, first, fix)
                continue
            if mode != 'inventory':
                lines = added_lines(previous, data) if name in original else None
            result = None
            if suffix in UNCHECKED:
                result = run.outcome(name, data) if run is not None and run.selects(suffix) else {'status': 'not-run'}
                if result['status'] not in ('not-run', 'ok'):
                    prefix = ('cannot parse' if result['status'] == 'parse-error'
                              else f'analyzer js-family {result["status"]}: ')
                    note(name, (f'{prefix}{where} ({result["message"]})' if result['status'] == 'parse-error'
                                else f'{prefix}{result["message"]}{where}'), fix=result['fix'])
                    continue
            if lines == set():
                continue
            if result is not None and result['status'] == 'not-run':
                if not reported_unchecked:
                    unchecked.append(name)
                    reported_unchecked = True
                continue
            try:
                comments = result['comments'] if result else comment_lines(name, data)
            except (SyntaxError, ValueError, tokenize.TokenError, RecursionError) as error:
                note(name, f'cannot parse{where} ({error})', fix='fix the file')
                continue
            for first, last in comments:
                if (mode == 'inventory' or first not in reported) and (lines is None or lines.intersection(range(first, last + 1))):
                    reported.add(first)
                    note(name, f'remove this comment/docstring{where}', first,
                         'express intent in names, types or tests')
    if mode != 'inventory' and rule.get('onUnchecked') == 'block':
        found += [violation('comments', name, 'a changed file of a language Dune cannot check',
                            fix='check it with a project checker, or set rules.comments.onUnchecked to "report" '
                                '(the adapter change needs re-approval)', scope=mode) for name in unchecked]
        unchecked = []
    if analysis is not None and run is not None:
        analysis.update(run.report())
    return found, unchecked


def check_comments(root, rule, mode='normal', run_analyzers=False, guard=None):
    """Compare HEAD and the working tree with the approved base; commits never move it.

    Blob bytes are compared directly, so index flags, replace refs and diff attributes do not matter.
    """
    found, unchecked = scan_comments(root, rule, mode, run_analyzers=run_analyzers, guard=guard)
    return [render(item) for item in found], unchecked


def sha256_violations(root, pins):
    found = []
    for name, expected in sorted(pins.items()):
        try:
            actual = digest(project_file(root, name).read_bytes())
        except (OSError, ValueError):
            found.append(violation('sha256', name, 'pinned file missing', fix='restore it'))
            continue
        if actual != expected:
            found.append(violation('sha256', name, f'got {actual[:12]}, pinned {expected[:12]}',
                                   fix='restore the file (changing the pin needs user re-approval)'))
    return found


def check_sha256(root, pins):
    return [render(item) for item in sha256_violations(root, pins)]


def covered(root, entry):
    """Hashes of the covered files, including project files named by the command."""
    names = git_names(root, 'ls-files', '--cached', '--others', '--exclude-standard')
    record = relative_name(entry['record'])
    selected = {n for n in names if matches(n, entry['covers'])}
    for argument in entry['command']:
        candidate = PureWindowsPath(argument).as_posix().removeprefix('./')
        if candidate in names:
            selected.add(candidate)
    return {n: digest(project_file(root, n).read_bytes()) for n in sorted(selected)
            if n != record and (root / n).is_file()}


def record_path(root, name):
    """A record is local evidence: inside the project, untracked and Git-ignored."""
    name = relative_name(name)
    path = safe_path(root / name)
    if not path.is_relative_to(root) or path.is_dir():
        raise ValueError('Evidence record must be a file inside the project: ' + name)
    if git_names(root, 'ls-files', '--cached', '--', ':(icase,literal)' + name):
        raise ValueError('Evidence record is tracked by Git: ' + name)
    try:
        git_output(root, 'check-ignore', '-q', '--', name)
    except subprocess.CalledProcessError:
        raise ValueError('Evidence record must be Git-ignored: ' + name) from None
    return path


def evidence_violations(root, entries):
    found = []
    adapter_sha = digest((root / '.dune-hook.json').read_bytes())
    for entry in entries:
        name = entry['record']
        try:
            path = record_path(root, name)
            record = read_json(path)
            if not isinstance(record, dict) or not isinstance(record.get('files'), dict):
                raise ValueError('no files map')
        except (OSError, ValueError) as error:
            found.append(violation('evidence', name, f'missing or unusable record ({error})'))
            continue
        current = covered(root, entry)
        differing = sorted(n for n in current.keys() | record['files'].keys()
                           if current.get(n) != record['files'].get(n))
        if record.get('adapterSha256') != adapter_sha or record.get('command') != entry['command']:
            found.append(violation('evidence', name, 'recorded under different acceptance rules or command'))
        elif record.get('completed') is not True:
            found.append(violation('evidence', name, 'run did not complete'))
        elif type(record.get('exitCode')) is not int or record['exitCode'] != 0:
            found.append(violation('evidence', name, f'recorded run failed (exitCode {record.get("exitCode")})'))
        elif differing:
            found.append(violation('evidence', name, f'stale for {len(differing)} file(s): ' + ', '.join(differing[:5])))
        elif not current:
            found.append(violation('evidence', name, 'covers patterns match no file'))
    return found


def check_evidence(root, entries):
    return [render(item) for item in evidence_violations(root, entries)]


def check_rules(root, rules, home, agent, advisories=None, run_analyzers=False, guard=None):
    found, unchecked = (check_comments(root, rules['comments'], run_analyzers=run_analyzers, guard=guard)
                        if 'comments' in rules else ([], []))
    if BOUNDARIES in rules:
        found += [render(item) for item in scan_source(root, rules[BOUNDARIES], 'normal', BOUNDARIES, advisories,
                                                       None, run_analyzers, guard)[0]]
    if 'restrictedApis' in rules:
        found += [render(item) for item in scan_restricted_apis(root, rules['restrictedApis'], advisories=advisories)]
    for name in ('exceptionHandlers', 'restrictedDelays'):
        if name in rules:
            found += [render(item) for item in scan_python_rule(root, rules[name], name, advisories=advisories)]
    if 'sha256' in rules:
        found += check_sha256(root, rules['sha256'])
    stale = check_evidence(root, rules['evidence']) if 'evidence' in rules else []
    if len(found) > 20:
        found = found[:20] + [f'... and {len(found) - 20} more']
    if stale:
        command = [sys.executable, str(Path(__file__)), 'record', '--home', str(home), '--agent', agent,
                   '--project', str(root)]
        found += stale + ['Refresh evidence after fixing: ' + ' '.join(f'"{c}"' if ' ' in c else c for c in command)]
    return found, unchecked


def writable_record(root, name):
    """Never overwrite anything that is not already an evidence record."""
    path = record_path(root, name)
    if path.exists():
        try:
            value = read_json(path)
        except (OSError, ValueError):
            value = None
        if not isinstance(value, dict) or not {'completed', 'exitCode', 'files'} <= set(value):
            raise ValueError('Evidence target holds other content; refusing to overwrite: ' + name)
    return path


def find_program(root, program):
    """PATH lookup for bare names; names with a separator are relative to the project, never the caller's cwd."""
    if '/' not in program and '\\' not in program:
        return shutil.which(program)
    path = str(root / program)
    extensions = os.environ.get('PATHEXT', '.COM;.EXE;.BAT;.CMD').split(';') if os.name == 'nt' and not Path(path).suffix else []
    return next((c for c in [path, *(path + e for e in extensions if e)] if os.path.isfile(c) and os.access(c, os.X_OK)), None)


def resolve_command(root, command):
    pathlike = '/' in command[0] or '\\' in command[0]
    return [find_program(root, command[0]) or (str(root / command[0]) if pathlike else command[0]), *command[1:]]


def record_evidence(home, project, agent):
    """Run the approved evidence commands and bind each result to rules, command and bytes."""
    root = project_root(project)
    if root is None or root != Path(project).resolve():
        raise ValueError('record requires the exact Git/worktree root')
    snapshot = adapter_snapshot(root)
    proof = snapshot.proof
    if not approved(home, root, agent, proof):
        raise ValueError('record requires current Dune approval for ' + agent)
    entries = snapshot.rules.get('evidence')
    if not entries:
        raise ValueError('No evidence rules configured')
    guard = snapshot_guard(root, snapshot, 'command')
    for entry in entries:
        writable_record(root, entry['record'])
    results = {}
    for entry in entries:
        before = covered(root, entry)
        guard()
        code = subprocess.run(resolve_command(root, entry['command']), cwd=root, stdout=sys.stderr,
                              timeout=3600).returncode
        unchanged = covered(root, entry) == before and adapter(root)[3] == proof
        atomic_bytes(writable_record(root, entry['record']), encode(
            {'completed': unchanged, 'exitCode': code, 'adapterSha256': proof['.dune-hook.json'],
             'command': entry['command'], 'files': before}))
        results[entry['record']] = code
    return {'recorded': results}


def guidance_block(root):
    """Agent instructions generated from the same adapter the Stop hook enforces."""
    adapter(root)
    config = read_json(root / '.dune-hook.json')
    rules = config.get('rules', {})
    lines = [BEGIN, '## Dune governance (generated; edit .dune-hook.json, not this block)',
             'Stop/SubagentStop checks this project. Fix reported violations; never edit approvals or this block.']
    if 'comments' in rules:
        value = rules['comments']
        scope = ', '.join(value.get('include', ['*']))
        skipped = ', '.join(value.get('exclude', []))
        lines.append(f'- No new comments or docstrings in Python/Java/Go lines changed since {value["base"][:12]} '
                     f'({scope}' + (f'; except {skipped}' if skipped else '') + ').')
        lines.append('- Not checked for comments: JS, TS, JSX, TSX and every other language.')
    if 'restrictedApis' in rules:
        policy = rules['restrictedApis']
        apis = ', '.join(policy.get('apis', PYTHON_APIS))
        lines.append(f'- No new Python calls to {apis} since {policy["base"][:12]} '
                     f'(include {policy.get("include", ["*"])}, exclude {policy.get("exclude", [])}).')
    for name in ('exceptionHandlers', 'restrictedDelays'):
        if name in rules:
            policy = rules[name]
            lines.append(f'- {name}: Python base {policy["base"][:12]}, '
                         f'include {policy.get("include", ["*"])}, exclude {policy.get("exclude", [])}.')
    if 'sha256' in rules:
        lines.append('- Do not modify pinned files: ' + ', '.join(sorted(rules['sha256'])) + '.')
    for entry in rules.get('evidence', []):
        lines.append(f'- After changing {", ".join(entry["covers"])}, refresh {entry["record"]} '
                     'with the command Stop reports.')
    if 'checker' in config:
        lines.append(f'- Project checker: {config["checker"]}.')
    return '\n'.join([*lines, END])


def find_block(text):
    if text.count(BEGIN) == 0 and text.count(END) == 0:
        return None
    start, end = text.find(BEGIN), text.find(END)
    if text.count(BEGIN) != 1 or text.count(END) != 1 or end < start:
        raise ValueError('Malformed Dune guidance markers; repair manually')
    return start, end + len(END)


def block_sha(text):
    return digest(text.replace('\r\n', '\n').encode('utf-8'))


def plan_guidance(path, desired, record):
    """New document bytes and manifest record; text outside the markers is preserved."""
    before = snapshot(path)
    text = (before or b'').decode('utf-8')
    span = find_block(text)
    newline = '\r\n' if '\r\n' in text else '\n'
    if span:
        current = block_sha(text[span[0]:span[1]])
        wanted = block_sha(desired) if desired else None
        if current not in ((record or {}).get('sha'), wanted):
            raise ValueError('Managed guidance block was edited; restore or delete it first: ' + str(path))
    if desired is None:
        if not span or not record:
            return before, before, None
        start, end = span
        if text[end:].startswith(newline):
            end += len(newline)
        padding = record.get('padding', '')
        if padding and text[:start].endswith(padding):
            start -= len(padding)
        result = text[:start] + text[end:]
        return before, None if record.get('created') and not result else result.encode('utf-8'), None
    block = desired.replace('\n', newline)
    if span:
        result = text[:span[0]] + block + text[span[1]:]
        entry = {**(record or {'padding': '', 'created': False}), 'sha': block_sha(desired)}
    else:
        padding = '' if not text else newline if text.endswith(newline) else newline * 2
        result = text + padding + block + newline
        entry = {'padding': padding, 'created': before is None, 'sha': block_sha(desired)}
    return before, result.encode('utf-8'), entry


class AdapterSnapshot(NamedTuple):
    """One read of the adapter bytes: parsing, validation, proof and the rules that execute all come from `raw`."""
    checker: Optional[Path]
    timeout: int
    guidance: list
    proof: dict
    config: dict
    raw: bytes

    @property
    def rules(self):
        return self.config.get('rules', {})


def adapter_snapshot(root):
    config_path = project_file(root, '.dune-hook.json')
    raw = config_path.read_bytes()
    config = strict_json(raw.decode('utf-8-sig'))
    if not isinstance(config, dict) or type(config.get('schemaVersion')) is not int or config['schemaVersion'] != ADAPTER_SCHEMA:
        raise ValueError('Unsupported Dune project adapter schema')
    if set(config) - {'schemaVersion', 'checker', 'timeout', 'guidance', 'rules'}:
        raise ValueError('Unknown Dune adapter fields')
    if 'rules' in config:
        validate_rules(config['rules'])
    checker = project_file(root, config.get('checker')) if 'checker' in config or 'rules' not in config else None
    timeout = config.get('timeout', 45)
    if type(timeout) is not int or not 1 <= timeout <= 50:
        raise ValueError('Dune timeout must be between 1 and 50 seconds')
    names = config.get('guidance', [])
    if not isinstance(names, list) or any(not isinstance(n, str) for n in names) or len(names) != len(set(names)):
        raise ValueError('Guidance must be a list of unique filenames')
    guidance = [project_file(root, name) for name in names]
    proof = {str(path.relative_to(root)): digest(raw if path == config_path else path.read_bytes())
             for path in [config_path, checker, *guidance] if path is not None}
    advanced = {name: RULES[name]['contract'] for name in config.get('rules', {}) if RULES[name]['contract'] > 1}
    advanced.update({'analyzer:' + name: ANALYZERS[name]['contract'] for rule in ('comments', BOUNDARIES)
                     for name in config.get('rules', {}).get(rule, {}).get('analyzers', {})})
    if advanced:
        proof['dune:rule-contracts'] = digest(encode(advanced))
    return AdapterSnapshot(checker, timeout, guidance, proof, config, raw)


def adapter(root):
    snapshot = adapter_snapshot(root)
    return snapshot.checker, snapshot.timeout, snapshot.guidance, snapshot.proof


def snapshot_guard(root, snapshot, started='analyzer'):
    """Called immediately before each analyzer or approved command starts: the adapter on disk must still be the
    bytes that were approved."""
    def guard():
        try:
            current = project_file(root, '.dune-hook.json').read_bytes()
        except (OSError, ValueError):
            current = None
        if current != snapshot.raw:
            raise ValueError(f'Project adapter changed after its snapshot was approved; no {started} was started')
    return guard


def approval_key(root, agent):
    if agent not in AGENTS:
        raise ValueError('Unknown agent')
    return agent + ':' + str(root)


def adapter_present(root):
    path = root / '.dune-hook.json'
    return path.exists() or path.is_symlink()


def guided_documents(home, root):
    state = read_json(home / 'installation.json', {})
    documents = state.get('guidance', {}) if isinstance(state, dict) else None
    if not isinstance(documents, dict):
        raise ValueError('Invalid installation manifest')
    return [path for path in documents if Path(path).parent == root]


def governed(home, root):
    """An approval or a written guidance block outlives a deleted adapter until release/remove."""
    approvals = read_json(home / 'approvals.json', {})
    if not isinstance(approvals, dict):
        raise ValueError('Invalid approvals database')
    return any(approval_key(root, agent) in approvals for agent in AGENTS) or bool(guided_documents(home, root))


def release(home, project, *, explicit=True):
    """Explicit end of governance for one exact root; restorable like any other write."""
    root = safe_path(project).resolve()
    actual = project_root(root) if root.exists() else None
    orphan = root.exists() and actual is None and explicit and not adapter_present(root)
    if root.exists() and actual != root and not orphan:
        raise ValueError(f'release requires the exact Git/worktree root {root}, found {actual}. '
                         'Restore the original metadata first.')
    with locked(home):
        if guided_documents(home, root):
            raise ValueError('Remove the project guidance first (remove --claude-project/--codex-project)')
        path = home / 'approvals.json'
        before = snapshot(path)
        value = read_json(path, {})
        if not isinstance(value, dict):
            raise ValueError('Invalid approvals database')
        keys = [approval_key(root, agent) for agent in AGENTS]
        if orphan and not any(key in value for key in keys):
            raise ValueError('No retained approval at this exact path. Restore the original metadata.')
        released = [key.partition(':')[0] for key in keys if value.pop(key, None) is not None]
        result = transaction(home, [(path, encode(value))] if released else [], {path: before})
    return {**result, 'project': str(root), 'released': released}


def approve(home, project, agent, adapter_sha, checker_sha, expected=None, confirmed=None):
    """Record the proof a person reviewed, never a proof computed from anything read afterwards.

    `confirmed` is the AdapterSnapshot that was shown for review (`expected` is its proof). Approval reads the project
    once more under the approval lock only to verify that the reviewed bytes are still the project's; the validation,
    base-commit checks and review hashes use that single read, and the stored value is the confirmed proof. Any
    difference refuses the approval and leaves the approval store untouched. Nothing here runs project code.
    """
    root = project_root(project)
    if root is None or root != Path(project).resolve():
        raise ValueError('Approval requires the exact Git/worktree root')
    def verified():
        current = adapter_snapshot(root)
        if ((expected is not None and current.proof != expected)
                or (confirmed is not None and (current.raw != confirmed.raw or current.proof != confirmed.proof))):
            raise ValueError('Adapter, checker or guidance changed after the review; nothing approved')
        for name in ('comments', *PYTHON_RULES):
            if name in current.rules and not has_commit(root, current.rules[name]['base']):
                raise ValueError(f'rules.{name}.base is not a commit in this repository')
        checker_sha256 = current.proof[str(current.checker.relative_to(root))] if current.checker else None
        if current.proof['.dune-hook.json'] != adapter_sha or checker_sha256 != checker_sha:
            raise ValueError('Review hashes do not match adapter/checker')
        return (confirmed or current).proof

    verified()
    with locked(home):
        proof = verified()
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


def stop_root(cwd, home):
    """Resolve a worktree without silently substituting a parent for lost metadata."""
    start = Path(cwd).resolve(strict=True)
    if not start.is_dir():
        raise ValueError('Hook cwd is not a directory. Restore the intended worktree.')
    marker = repository_marker(start)
    for folder in (start, *start.parents):
        if folder == marker:
            break
        if marker_exists(folder / '.dune-hook.json') or governed(home, folder):
            if marker_exists(folder / '.dune-hook.json'):
                raise ValueError('Cannot confirm the governed worktree. Have the owner verify the intended root. '
                                 'Restore missing Git metadata. For a misplaced .dune-hook.json only, preserve a '
                                 'backup and relocate it after review. Run dune diagnose and retry the original event.')
            raise ValueError('Cannot confirm the governed worktree. Restore its Git metadata and run dune diagnose. '
                             'Only the owner may end governance with release --project at the exact root.')
    if marker is None and any(os.environ.get(key) for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR')):
        raise ValueError('Cannot confirm redirected Git identity. Verify the worktree and Git environment.')
    try:
        root = project_root(cwd, required=marker is not None)
        if root is None:
            start.stat()  # Fail closed if the directory disappeared during discovery.
    except subprocess.CalledProcessError as error:
        # A work-tree-only command failing does not, by itself, prove a bare repo.
        if error.returncode != 128 or not any(
                line == 'fatal: this operation must be run in a work tree'
                for line in (error.stderr or '').splitlines()):
            raise
        bare = read_git(cwd, 'rev-parse', '--is-bare-repository', timeout=5)
        if bare.returncode or bare.stdout.strip() != b'true':
            raise
        if marker is not None and (marker_exists(marker / '.dune-hook.json') or governed(home, marker)):
            raise ValueError('A governed project resolved to a bare repository. Restore its worktree.')
        return None
    if root != marker:
        raise ValueError('Cannot confirm Git worktree identity. Verify the nearest metadata and run dune diagnose.')
    return root


def dispatch(payload, home, agent='codex', codex_home=None, *, audit=None):
    # Only the actual run boundary persists evidence. No implicit success.
    if audit is None:
        audit = {}
    if not isinstance(payload, dict):
        raise ValueError('Hook payload must be an object')
    event = payload.get('hook_event_name')
    if event == 'Interrupt':
        audit['decision'] = 'SKIP_NOT_APPLICABLE'
        return {}
    if event not in EVENTS:
        raise ValueError('Unsupported or missing hook event')
    if not isinstance(payload.get('cwd'), str) or not Path(payload['cwd']).is_absolute():
        raise ValueError('Hook cwd must be an absolute path')
    if 'stop_hook_active' in payload and type(payload['stop_hook_active']) is not bool:
        raise ValueError('stop_hook_active must be boolean')
    try:
        root = stop_root(payload['cwd'], home)
    except subprocess.TimeoutExpired:
        return incomplete('Git worktree discovery timed out. Inspect local Git, then retry dune diagnose.')
    except subprocess.CalledProcessError as error:
        ownership = 'Check repository ownership manually. ' if 'dubious ownership' in (error.stderr or '') else ''
        return incomplete(f'Git worktree discovery failed (exit {error.returncode}). {ownership}Verify the trusted Git '
                          'installation and worktree metadata, then run dune diagnose.')
    except (OSError, ValueError, RuntimeError) as error:
        return incomplete(f'Project identity unavailable: {error}. Check Dune records, Git, PATH and metadata, '
                          'then run dune diagnose.')
    if root is None:
        audit['decision'] = 'SKIP_NOT_APPLICABLE'
        return {}
    audit['root'] = str(root)
    if not adapter_present(root):
        if governed(home, root):
            return incomplete('Dune adapter .dune-hook.json is missing from a governed project. Restore it; '
                              'only the user may end governance (release).')
        audit['decision'] = 'SKIP_NOT_APPLICABLE'
        return {}
    snapshot = adapter_snapshot(root)
    audit['proofSha256'] = digest(encode(snapshot.proof))
    checker, timeout, guidance, proof = snapshot.checker, snapshot.timeout, snapshot.guidance, snapshot.proof
    if agent == 'codex' and not trusted(root, codex_home or home):
        return incomplete('Dune project adapter requires normal Codex project trust review.')
    if not approved(home, root, agent, proof):
        return incomplete('Dune project execution requires explicit adapter approval for ' + agent + '.')
    # Global ownership is unconditional: declarations prove neither trust nor execution.
    rules = snapshot.config.get('rules')
    advisories = []
    # The adapter proof, which pins any analyzer parser, was approved above: selected analyzers may run now.
    violations, unchecked = (check_rules(root, rules, home, agent, advisories, True, snapshot_guard(root, snapshot))
                             if rules else ([], []))
    response = {}
    if checker is not None:
        result = subprocess.run([sys.executable, '-X', 'utf8', str(checker), '--agent', agent],
                                cwd=root, capture_output=True, text=True, encoding='utf-8', timeout=timeout)
        if result.stderr:
            print(result.stderr, file=sys.stderr, end='')
        if result.returncode:
            raise ValueError('Dune checker exited nonzero: ' + str(result.returncode))
        response = validate_response(strict_json(result.stdout))
    if violations:
        reasons = violations + ([response['reason']] if response.get('decision') == 'block' else [])
        response = {**response, 'decision': 'block', 'reason': '\n'.join(reasons)}
    if unchecked:
        note = f'Dune did not check comments in {len(unchecked)} changed file(s): ' + ', '.join(unchecked[:5])
        response['systemMessage'] = '\n'.join(filter(None, [response.get('systemMessage'), note]))
    if advisories:
        notes = [f'Dune advisory ({len(advisories)}):', *(render(item) for item in advisories[:5])]
        response['systemMessage'] = '\n'.join(filter(None, [response.get('systemMessage'), *notes]))
    if adapter_snapshot(root).proof != proof:
        raise ValueError('Project adapter/checker changed during validation')
    audit['checkerExecuted'] = checker is not None
    audit['rules'] = sorted(rules or {})
    if response.get('decision') == 'block':
        audit['decision'] = 'REMEDIATE'
        if guidance:
            response['reason'] += '\nAcceptance guidance: ' + ', '.join(map(str, guidance))
        if payload.get('stop_hook_active'):
            stopped = incomplete(response['reason'] + '\nDune remains blocked after continuation.')
            if advisories:
                stopped['systemMessage'] += '\n' + response['systemMessage']
            audit['decision'] = 'STOP'
            return stopped
    elif response.get('continue') is not False:
        audit['decision'] = 'PASS'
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
    return pinned_handler(core, home, codex_home, agent, digest(Path(__file__).read_bytes()), sys.executable)


# A cached native command can outlive its release during rollback. The isolated
# interpreter verifies the very bytes it runs and can stop even if the Core vanished.
BOOTSTRAP = (
    "import sys,hashlib,json;sys.argv.pop(0);"
    "p=sys.argv[0];s=sys.argv[sys.argv.index('--core-sha')+1];"
    "exec('try:\\n b=open(p, \\'rb\\').read()\\nexcept OSError:\\n b=None');"
    "exec(compile(b,p,'exec'),dict(__name__='__main__',__file__=p)) "
    "if b is not None and hashlib.sha256(b).hexdigest()==s else "
    "print(json.dumps(dict({'continue':False},stopReason='Dune Core missing or changed. Close sessions and inspect recovery.')))"
)


def pinned_handler(core, home, codex_home, agent, sha, python, *, legacy_command=False):
    if agent not in AGENTS:
        raise ValueError('Unknown agent')
    prefix = [] if legacy_command else ['-c', BOOTSTRAP]
    args = ['-I', '-X', 'utf8', *prefix, str(core), 'run', '--home', str(home),
            '--agent', agent, '--core-sha', sha]
    if agent == 'codex':
        args += ['--codex-home', str(codex_home)]
        return {'type': 'command', 'command': shlex.join([python, *args]),
                'commandWindows': '& ' + ' '.join(ps_quote(a) for a in [python, *args]), 'timeout': 60}
    return {'type': 'command', 'command': python, 'args': args, 'timeout': 60, 'onFailure': 'block'}


def binding(entry, path, home, agent):
    """Reconstruct both native command forms without starting the recorded interpreter."""
    if not valid_registration(entry) or entry['path'] != str(path) or agent not in AGENTS:
        return None
    core = Path(entry['core'])
    sha = core.parent.name
    if (not re.fullmatch('[0-9a-f]{64}', sha) or core != home / 'releases' / sha / 'core.py'
            or not same_home(str(core.parents[2]), home)):
        return None
    home = core.parents[2]  # Native commands are compared with their original spelling.
    safe_path(core)
    command = entry['handler'].get('command')
    if not isinstance(command, str) or not command:
        return None
    try:
        python = shlex.split(command)[0] if agent == 'codex' else command
    except (ValueError, IndexError):
        return None
    if not Path(python).is_absolute() or not any(
            entry['handler'] == pinned_handler(core, home, path.parent, agent, sha, python, legacy_command=old)
            for old in (False, True)):
        return None
    return python


def other_dune(config, owned=None):
    """Recognize a managed invocation or the pre-release user hook. Leave unrelated commands alone."""
    for event in EVENTS:
        for group in config.get('hooks', {}).get(event, []):
            for h in group['hooks']:
                if h == owned:
                    continue
                text = ' '.join(str(h.get(k, '')) for k in ('command', 'commandWindows', 'args')).lower()
                text = text.replace('\\', '/').replace('//', '/')
                if (legacy(h) or '/dune/core.py' in text or
                        'core.py' in text and '--core-sha' in text and '--agent' in text):
                    return True
    return False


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
        ignored = read_git(root, 'check-ignore', '-q', '.claude/settings.local.json', timeout=5)
        if ignored.returncode:
            raise ValueError('.claude/settings.local.json must be untracked and Git-ignored: ' + str(root))
    return root


def targets(home, codex_home=None, claude_home=None, projects=(), claude_projects=(), codex_projects=()):
    result = {safe_path(home / 'installation.json'), safe_path(home / 'approvals.json')}
    for path, name in ((codex_home, 'hooks.json'), (claude_home, 'settings.json')):
        if path is not None:
            result.add(safe_path(path / name))
    for project in projects:
        result.add(safe_path(Path(project) / '.codex/hooks.json'))
    for project in claude_projects:
        result.add(local_settings(Path(project).resolve()))
        result.add(safe_path(Path(project).resolve() / DOCUMENTS['claude']))
    for project in codex_projects:
        result.add(safe_path(Path(project).resolve() / DOCUMENTS['codex']))
    return result


def permitted_target(path, home, allowed):
    path = safe_path(path)
    relative = path.relative_to(home) if path.is_relative_to(home) else None
    release = (relative is not None and len(relative.parts) == 3 and relative.parts[0] == 'releases'
               and re.fullmatch('[0-9a-f]{64}', relative.parts[1]) and relative.parts[2] == 'core.py')
    if path not in allowed and not release:
        raise ValueError('Target outside explicit operation scope: ' + str(path))
    return path


def restore(directory, home, codex_home=None, claude_home=None, projects=(), claude_projects=(), codex_projects=()):
    home = safe_path(home)
    directory = safe_path(directory)
    if directory.parent != home / 'backups':
        raise ValueError('Backup must be directly inside this home/backups')
    with locked(home):
        journal = read_json(directory / 'restore.json')
        if (not isinstance(journal, dict) or journal.get('schemaVersion') != 1 or not same_home(journal.get('home'), home)
                or journal.get('phase') not in ('prepared', 'complete', 'restored') or not isinstance(journal.get('files'), list)):
            raise ValueError('Invalid restore journal')
        require_recovered(home, directory)
        changes = []
        allowed = targets(home, codex_home, claude_home, projects, claude_projects, codex_projects)
        for index, entry in enumerate(journal['files']):
            if (not isinstance(entry, dict) or not isinstance(entry.get('path'), str)
                    or not Path(entry['path']).is_absolute() or 'backup' not in entry
                    or not all(k in entry and (entry[k] is None or
                               isinstance(entry[k], str) and re.fullmatch('[a-f0-9]{64}', entry[k]))
                               for k in ('before', 'after'))):
                raise ValueError('Invalid restore journal entry')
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
        # Reuse the existing recovery phase so earlier compatible CLIs also see the barrier.
        if journal['phase'] == 'restored':
            if any(snapshot(path) != before for path, before, _ in changes):
                raise ValueError('Independent edit; already restored backup cannot be reused')
            return {'restored': str(directory)}
        if journal['phase'] == 'complete':
            journal['phase'] = 'prepared'
            save(directory / 'restore.json', journal)
        for path, before, entry in reversed(changes):
            if fingerprint(snapshot(path)) not in (entry['before'], entry['after']):
                raise ValueError('Concurrent edit during rollback: ' + str(path))
            if before is None:
                if path.exists():
                    path.unlink()
            else:
                atomic_bytes(path, before)
        if any(snapshot(path) != before for path, before, _ in changes):
            raise ValueError('Rollback verification failed; recover transaction: ' + str(directory))
        journal['phase'] = 'restored'
        save(directory / 'restore.json', journal)
    return {'restored': str(directory)}


def install(home, action, codex_home=None, claude_home=None, projects=(), legacy_hashes=(), native_review_confirmed=False, claude_projects=(), codex_projects=(),
            accept_core=None, *, plan_only=False, adoption=None, registered_only=False):
    # The CLI re-runs this same computation under locked(home) and commits only the returned bytes.
    if adoption is not None and not plan_only:
        raise ValueError('Adoption requires a separate verified migration plan')
    if action not in ('install', 'update', 'remove'):
        raise ValueError('Invalid installation action')
    home = safe_path(home)
    homes = {a: safe_path(p) for a, p in [('codex', codex_home), ('claude', claude_home)] if p is not None}
    if not homes and not claude_projects and not codex_projects:
        raise ValueError('Supply at least one explicit agent home or Claude/Codex project')
    roots = list(dict.fromkeys(local_root(p, action) for p in claude_projects))
    with nullcontext() if plan_only else locked(home):
        require_recovered(home)
        if registered_only:
            if registered(home) != (codex_home, claude_home, claude_projects, codex_projects):
                raise ValueError('Registration changed. Preview dune update --check --all')
            for agent, variable, folder, filename in (
                    ('codex', 'CODEX_HOME', '.codex', 'hooks.json'),
                    ('claude', 'CLAUDE_CONFIG_DIR', '.claude', 'settings.json')):
                default = safe_path(Path(os.environ.get(variable) or Path.home() / folder) / filename)
                if homes.get(agent) != default.parent and other_dune(settings(read_json(default, {}))):
                    raise ValueError('Unregistered Dune definition. Preview dune update --check --all')
        state_file = home / 'installation.json'
        expected_bytes = {state_file: snapshot(state_file)}
        state = read_json(state_file, {'schemaVersion': 1, 'agents': {}})
        if (not isinstance(state, dict) or type(state.get('schemaVersion')) is not int
                or state['schemaVersion'] not in (1, MANIFEST_SCHEMA) or not isinstance(state.get('agents'), dict)):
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
            raise ValueError('Immutable core modified. Automatic recovery unsupported. Preserve the file for manual review.')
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
            try:
                config = settings(read_json(path, {}))
            except (OSError, ValueError, RecursionError) as error:
                raise ValueError(f'Cannot read settings {path}: {error}') from error
            if projects and agent == 'codex' and config.get('disableAllHooks'):
                raise ValueError('Global hooks are disabled; legacy migration refused')
            previous = store.get(key)
            if key in store and not valid_registration(previous):
                raise ValueError('Invalid entry in installation manifest. Automatic recovery unsupported. Review manually.')
            if action == 'remove' and store is local and not Path(key).exists():
                store.pop(key, None)  # Deleted worktree: only the manifest entry remains.
                continue
            if previous is None and action != 'remove':
                # A first registration must not use an older CLI to expand an existing installation.
                existing = [*original['agents'].values(), *original.get('claudeProjects', {}).values()]
                for recorded in existing:
                    if not valid_registration(recorded):
                        raise ValueError('Invalid installation manifest entry. Review manually before adding a scope.')
                    check_replacement(recorded, content, accept_core)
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
                if not binding(previous, path, home, agent):
                    raise ValueError('Registered handler or Core path differs from its pin. Review manually.')
                # Only repair a missing copy of the exact registered target.
                repair = Path(previous['core']) == core and expected_bytes[core] is None
                if action != 'remove' and not repair:
                    check_replacement(previous, content, accept_core)
                config = remove_handlers(config, lambda h: h == previous['handler'])
            if action == 'remove':
                store.pop(key, None)
            else:
                # Preserve the approved command when a caller uses another spelling of the same home.
                scope_home = Path(previous['core']).parents[2] if previous else home
                target_core = scope_home / 'releases' / digest(content) / 'core.py'
                new_handler = handler(target_core, scope_home, homes.get('codex'), agent)
                if previous is None and any(h == new_handler for e in EVENTS
                                           for g in config.get('hooks', {}).get(e, []) for h in g['hooks']):
                    raise ValueError('Unowned identical Dune definition; restore the manifest or review manually')
                if adoption is not None and path == adoption[0] and previous is None:
                    # Only the reviewed singleton group in each event, in its original position.
                    for event in EVENTS:
                        groups = config.get('hooks', {}).get(event, [])
                        matches = [group for group in groups if group == {'hooks': [adoption[1]]}]
                        if len(matches) != 1:
                            raise ValueError('Changed or ambiguous legacy definition')
                        matches[0]['hooks'] = [new_handler]
                    if other_dune(config, new_handler):
                        raise ValueError('Competing Dune definition')
                    store[key] = {'path': str(path), 'handler': new_handler, 'core': str(target_core)}
                    changes.append((path, encode(config)))
                    continue
                if other_dune(config):
                    raise ValueError('Unowned Dune definition. Preserve it and review the existing installation manually.')
                for event in EVENTS:
                    config.setdefault('hooks', {}).setdefault(event, []).append({'hooks': [new_handler]})
                store[key] = {'path': str(path), 'handler': new_handler, 'core': str(target_core)}
            if previous or action != 'remove':
                changes.append((path, encode(config)))
        if local:
            state['claudeProjects'] = local
        else:
            state.pop('claudeProjects', None)
        documents = state.get('guidance', {})
        if not isinstance(documents, dict):
            raise ValueError('Invalid installation manifest')
        guided = [('claude', root) for root in roots]
        for value in dict.fromkeys(codex_projects):
            root = safe_path(value).resolve()
            if action != 'remove' or root.exists():
                if project_root(root) != root:
                    raise ValueError('Codex guidance requires the exact Git/worktree root: ' + str(root))
            if action != 'remove' and 'codex' not in state['agents']:
                raise ValueError('Install the Codex user hook before Codex project guidance')
            guided.append(('codex', root))
        affected, missing = [], []
        for agent, root in guided:
            path = safe_path(root / DOCUMENTS[agent])
            if not root.exists():
                documents.pop(str(path), None)
                continue
            present = adapter_present(root)
            if action != 'remove' and not present and governed(home, root):
                missing.append(str(root))  # Keep the block and record: deletion is not a release.
                continue
            desired = guidance_block(root) if action != 'remove' and present else None
            before, after, entry = plan_guidance(path, desired, documents.get(str(path)))
            expected_bytes[path] = before
            if after != before:
                changes.append((path, after))
            if entry:
                documents[str(path)] = entry
                affected.append((agent, root))
            else:
                documents.pop(str(path), None)
        if documents:
            state['guidance'] = documents
        else:
            state.pop('guidance', None)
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
        # Promote in the same transaction as the definitions. Historical writers only accept v1.
        if action != 'remove' and (state['agents'] or local):
            state['schemaVersion'] = MANIFEST_SCHEMA
        if state != original:
            changes.append((state_file, encode(state)))
        if plan_only:
            return changes, expected_bytes, affected, missing
        result = transaction(home, changes, expected_bytes)
    pending = [{'agent': agent, 'root': str(root), 'approval': status} for agent, root in affected
               for status in [governance(home, root, agent)['approval']] if status != 'current']
    if pending:
        result['approvalRequired'] = pending
    if missing:
        result['adapterMissing'] = list(dict.fromkeys(missing))
    return {**result, 'action': action, 'trustReviewRequired': action != 'remove',
            'ownership': 'global checker never yields to legacy declarations'}


def valid_registration(entry):
    return (isinstance(entry, dict) and isinstance(entry.get('handler'), dict) and bool(entry['handler'])
            and all(isinstance(entry.get(k), str) and entry[k] for k in ('path', 'core')))


def registered(home, *, reporting=False):
    """Enumerate scopes. Never infer a writable target from a broken registration."""
    state = read_json(home / 'installation.json', {'agents': {}})
    if (not isinstance(state, dict) or not isinstance(state.get('agents'), dict)
            or not isinstance(state.get('claudeProjects', {}), dict)):
        raise ValueError('Invalid installation manifest')
    homes = {}
    for agent, entry in state['agents'].items():
        if agent not in AGENTS or not valid_registration(entry):
            if not reporting:
                raise ValueError(f'Invalid installation manifest entry for global {agent}. Review manually.')
        elif agent in AGENTS:
            homes[agent] = Path(entry['path']).parent if reporting else safe_path(entry['path']).parent
    if not reporting:
        for root, entry in state.get('claudeProjects', {}).items():
            if not valid_registration(entry):
                raise ValueError(f'Invalid installation manifest entry for claude project {root}. Review manually.')
    codex_projects = [Path(p).parent for p in state.get('guidance', {}) if Path(p).name == DOCUMENTS['codex']]
    return (homes.get('codex'), homes.get('claude'), [Path(root) for root in state.get('claudeProjects', {})],
            codex_projects)


def governance(home, root, agent):
    """Read-only adapter/approval state of one exact root; never runs the checker."""
    try:
        if not root.is_dir() or project_root(root) != root:
            return {'adapter': 'unavailable', 'approval': 'unavailable'}
        if not adapter_present(root):
            if governed(home, root):
                return {'adapter': 'missing', 'approval': 'adapter-missing'}
            return {'adapter': 'absent', 'approval': 'not-applicable'}
        proof = adapter(root)[3]
        recorded = read_json(home / 'approvals.json', {}).get(approval_key(root, agent))
        return {'adapter': 'valid', 'approval': 'missing' if recorded is None
                else 'current' if recorded == proof else 'stale'}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError) as error:
        return {'adapter': 'invalid', 'approval': 'unavailable', 'error': str(error)}


def guidance_state(path, entry):
    try:
        text = (snapshot(path) or b'').decode('utf-8')
        span = find_block(text)
        if not span:
            return 'missing'
        current = block_sha(text[span[0]:span[1]])
        config = path.parent / '.dune-hook.json'
        if config.exists() and current == block_sha(guidance_block(path.parent)):
            return 'current'
        return 'outdated' if current == entry['sha'] else 'modified'
    except (OSError, ValueError, KeyError, TypeError) as error:
        return 'invalid: ' + str(error)


def definition_status(home, path, installed, agent):
    config = settings(read_json(safe_path(path), {}))
    interpreter = binding(installed, path, home, agent)
    additional = other_dune(config, installed.get('handler') if installed else None)
    counts = {event: sum(h == installed['handler'] for g in config.get('hooks', {}).get(event, []) for h in g['hooks'])
              if installed else 0 for event in EVENTS}
    relation, status = installed_assessment(installed, Path(__file__).read_bytes()) if installed else (None, None)
    core_ok = status == 'verified'
    present = bool(interpreter and Path(interpreter).is_file() and os.access(interpreter, os.X_OK))
    return {'registrations': counts, 'coreHashValid': core_ok, 'coreStatus': status,
            'updateAvailable': relation == 'upgrade', 'coreRelation': relation,
            'nativeTrustStatus': 'unverified',
            'nativeReview': ('Review the exact Stop and SubagentStop commands in /hooks after each update. '
                             'Untrusted Codex definitions may not run.' if agent == 'codex'
                             else 'Inspect native Claude hook settings and execution.'),
            'disableAllHooks': config.get('disableAllHooks', False),
            'corePath': installed['core'] if installed else None,
            'interpreter': interpreter, 'interpreterMatchesCli': interpreter == sys.executable,
            'interpreterPresent': present,
            'bindingValid': bool(interpreter), 'otherDuneDefinition': additional,
            'definitionsIntact': bool(core_ok and present and not additional and not config.get('disableAllHooks')
                                      and all(n == 1 for n in counts.values())
                                      and all(set(g) == {'hooks'} for e in EVENTS
                                              for g in config.get('hooks', {}).get(e, [])
                                              if installed['handler'] in g['hooks']))}


def diagnose(home, codex_home=None, claude_home=None, project=None, claude_projects=()):
    state = read_json(home / 'installation.json', {'agents': {}})
    if not isinstance(state, dict) or not isinstance(state.get('agents'), dict):
        raise ValueError('Invalid installation manifest')
    result = {'version': VERSION, 'agents': {},
              'nativeTrust': 'Inspect native /hooks; Dune cannot attest native enabled/trusted status. '
                             'After a command change, Codex requires fresh review before execution.',
              'installationSchema': state.get('schemaVersion'),
              'ownership': 'global; legacy declarations never suppress validation',
              'acceptance': 'incomplete until native lifecycle observed'}
    overview = codex_home is None and claude_home is None and project is None and not claude_projects
    if overview:
        codex_home, claude_home, claude_projects, _ = registered(home, reporting=True)
        result['home'] = str(home)
        result['currentCoreSha256'] = digest(Path(__file__).read_bytes())

    def invalid_registration():
        return {'definitionsIntact': False, 'coreHashValid': False, 'coreStatus': 'invalid-registration',
                'coreRelation': 'unordered', 'updateAvailable': False,
                'error': 'Invalid installation manifest entry. Automatic recovery unsupported. Review manually.'}

    if not isinstance(state.get('guidance', {}), dict):
        raise ValueError('Invalid installation manifest guidance')
    result['recoveryRequired'] = recovery_state(home)
    result['operationLockPresent'] = (home / 'operation.lock').exists()

    def inspect(path, installed, registered_scope, agent):
        if registered_scope and not valid_registration(installed):
            return invalid_registration()
        detail = definition_status(home, path, installed, agent)
        # The registered deployment must look the same from every launcher.
        result.setdefault('interpreterMatchesCli', {})[str(path)] = detail.pop('interpreterMatchesCli')
        return detail

    invalid = [f'global {agent}' for agent, entry in state['agents'].items()
               if agent not in AGENTS or not valid_registration(entry)]
    for agent, agent_home in [('codex', codex_home), ('claude', claude_home)]:
        if agent_home is None and agent in state['agents'] and not valid_registration(state['agents'][agent]):
            result['agents'][agent] = invalid_registration()
        elif agent_home is not None:
            path = agent_home / ('hooks.json' if agent == 'codex' else 'settings.json')
            try:
                result['agents'][agent] = inspect(path, state['agents'].get(agent), agent in state['agents'], agent)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
                if not overview:
                    raise
                result['agents'][agent] = {'definitionsIntact': False, 'error': str(error)}
    local = state.get('claudeProjects', {})
    if not isinstance(local, dict):
        raise ValueError('Invalid installation manifest')
    invalid.extend(f'claude project {name}' for name, entry in local.items() if not valid_registration(entry))
    if invalid:
        result['invalidRegistrations'] = sorted(invalid)
    for value in claude_projects:
        if str(value) in local and not valid_registration(local[str(value)]):
            result.setdefault('claudeProjects', {})[str(value)] = invalid_registration()
            continue
        root = Path(value)
        try:
            root = safe_path(value).resolve()
            entry = inspect(local_settings(root), local.get(str(root)), str(root) in local, 'claude')
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            if not overview:
                raise
            entry = {'definitionsIntact': False, 'error': str(error)}
        result.setdefault('claudeProjects', {})[str(root)] = {**entry, **governance(home, root, 'claude')}
    if local:
        result['registeredClaudeProjects'] = sorted(local)
    if overview:
        result['guidance'] = {path: guidance_state(Path(path), entry)
                              for path, entry in sorted(state.get('guidance', {}).items())}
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
        proof = adapter(root)[3] if adapter_present(root) else None
        result['project'] = {'root': str(root), 'proof': proof,
                             'adapter': 'valid' if proof else 'missing' if governed(home, root) else 'absent',
                             'approved': {a: bool(proof) and approved(home, root, a, proof) for a in AGENTS},
                             'codexProjectTrusted': bool(codex_home and trusted(root, codex_home))}
        local = settings(read_json(root / '.codex/hooks.json', {}))
        result['project']['legacyDeclarations'] = sum(legacy(h) for e in EVENTS for g in local.get('hooks', {}).get(e, []) for h in g['hooks'])
    return result


def use_utf8():
    """Redirected output is UTF-8 whatever the host locale, PYTHONUTF8 or PYTHONIOENCODING say; a console keeps its own."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
            stream.reconfigure(encoding='utf-8', errors='backslashreplace')


def emit(value):
    """One JSON document. Redirected, it is pure ASCII (\\u escapes): valid UTF-8 that survives a reader, such as a
    PowerShell pipeline, that decodes with the host code page."""
    print(json.dumps(value, ensure_ascii=not sys.stdout.isatty()))


def decision_receipt(home, agent, payload, audit, wire, started):
    """Private, per-invocation evidence outside the monitored home. Never store prompts or reasons."""
    invocation = os.urandom(16).hex()
    event = payload if isinstance(payload, dict) else {}
    fields = ('hook_event_name', 'session_id', 'turn_id', 'prompt_id', 'agent_id', 'stop_hook_active')
    host = {k: event[k] for k in fields if k in event and type(event[k]) in (str, bool)}
    record = {'schemaVersion': 1, 'invocation': invocation, 'agent': agent, 'host': host,
              'coreVersion': VERSION, 'startedAt': started, 'finishedAt': datetime.now(timezone.utc).isoformat(),
              'responseSha256': digest(wire), **audit}
    directory = safe_path(home.with_name(home.name + '-receipts'))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    save(directory / (invocation + '.json'), record)


def main(argv=None):
    use_utf8()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', action='version', version=VERSION)
    parser.add_argument('action', choices=['run', 'install', 'update', 'remove', 'restore', 'approve', 'diagnose', 'record', 'release'])
    parser.add_argument('--home', type=Path, required=True, help='Explicit common Dune user state')
    parser.add_argument('--codex-home', type=Path)
    parser.add_argument('--claude-home', type=Path)
    parser.add_argument('--agent', choices=AGENTS, default='codex')
    parser.add_argument('--project', type=Path, action='append', default=[])
    parser.add_argument('--claude-project', type=Path, action='append', default=[],
                        help='Checkout/worktree root for .claude/settings.local.json scope')
    parser.add_argument('--codex-project', type=Path, action='append', default=[],
                        help='Checkout root that receives the AGENTS.md governance block')
    parser.add_argument('--registered', action='store_true',
                        help='Bootstrap Core only. Refuse unregistered default hooks. For preview, slots and creation consent use dune update --check --all')
    parser.add_argument('--accept-core', metavar='SHA256',
                        help='install/update: this exact Core may replace one whose order is unknown. Blocks known downgrades. Missing or modified bytes require manual recovery.')
    parser.add_argument('--legacy-handler-sha', action='append', default=[])
    parser.add_argument('--native-review-confirmed', action='store_true')
    parser.add_argument('--backup', type=Path)
    parser.add_argument('--core-sha')
    parser.add_argument('--adapter-sha')
    parser.add_argument('--checker-sha')
    args = parser.parse_args(argv)
    started = datetime.now(timezone.utc).isoformat()
    audit = {'decision': 'INCOMPLETE'}
    payload = home = None
    try:
        home = safe_path(args.home)
        codex_home = safe_path(args.codex_home) if args.codex_home else None
        claude_home = safe_path(args.claude_home) if args.claude_home else None
        if args.action == 'run':
            audit['coreSha256'] = digest(Path(__file__).read_bytes())
            if args.core_sha != audit['coreSha256']:
                raise ValueError('Dune Core changed; reinstall and review the updated hook')
            if args.agent == 'codex' and codex_home is None:
                raise ValueError('--codex-home is required for Codex project trust')
            raw = sys.stdin.read()
            audit['inputSha256'] = digest(raw.encode('utf-8'))
            payload = strict_json(raw)
            response = dispatch(payload, home, args.agent, codex_home, audit=audit)
        elif args.action in ('install', 'update', 'remove'):
            if args.registered:
                if (args.action != 'update' or codex_home or claude_home or args.project or args.claude_project
                        or args.codex_project):
                    raise ValueError('--registered applies only to update, without other targets')
                codex_home, claude_home, args.claude_project, args.codex_project = registered(home)
            response = install(home, args.action, codex_home, claude_home, args.project, args.legacy_handler_sha, args.native_review_confirmed,
                               args.claude_project, args.codex_project, args.accept_core, registered_only=args.registered)
        elif args.action == 'restore':
            if not args.backup:
                raise ValueError('--backup is required')
            response = restore(args.backup, home, codex_home, claude_home, args.project, args.claude_project,
                               args.codex_project)
        elif args.action == 'record':
            if len(args.project) != 1:
                raise ValueError('record requires exactly one --project')
            response = record_evidence(home, args.project[0], args.agent)
            if any(response['recorded'].values()):
                emit(response)
                return 1
        elif args.action == 'release':
            if len(args.project) != 1:
                raise ValueError('release requires exactly one --project')
            response = release(home, args.project[0])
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
            emit(response)
            return 1
    except Exception as error:
        # The native run protocol must return a terminal, machine-readable decision on validation errors.
        message = str(error) or type(error).__name__
        if args.action == 'run':
            message += ' Inspect the failed check, repair it manually and retry.'
        response = incomplete(message)
        if args.action != 'run':
            emit(response)
            return 1
    if args.action == 'run' and home is not None:
        if response.get('continue') is False and audit['decision'] != 'STOP':
            audit['decision'] = 'INCOMPLETE'
        wire = (json.dumps(response, ensure_ascii=True) + '\n').encode('ascii')
        try:
            decision_receipt(home, args.agent, payload, audit, wire, started)
        except (OSError, ValueError, RuntimeError) as error:
            # Never turn a violation into success or generate a retry loop for a skipped project.
            print('dune: decision receipt unavailable; evidence incomplete: ' + str(error), file=sys.stderr)
        if hasattr(sys.stdout, 'buffer'):
            sys.stdout.buffer.write(wire)
        else:
            sys.stdout.write(wire.decode('ascii'))
    else:
        emit(response)
    return 0


if __name__ == '__main__':
    sys.exit(main())
