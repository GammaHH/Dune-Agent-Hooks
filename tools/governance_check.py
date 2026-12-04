"""Read-only governance diagnostics. No approval, enforcement or candidate imports.

Run with a trusted Python and Git, e.g. python -I -S governance_check.py ... .
Caller-supplied digests bind bytes; they do not establish independent trust.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys

VERSION = '1.0'
DISCOVERY = 'dune-governance-v1'
EXCLUDED = ('.git', '.local', '.migration', '.venv', '__pycache__', 'node_modules', 'build', 'dist')
SHA256 = re.compile(r'[0-9a-f]{64}\Z')
EXACT = {'agents.md', '.dune-hook.json', '.codex/hooks.json', '.codex/config.toml',
         '.claude/settings.json', '.claude/settings.local.json', 'docs/contracts.md',
         'pyproject.toml', '.gitattributes', '.gitignore'}


class CheckError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf-8')


def read_baseline(data):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise CheckError('INVALID_BASELINE', 'Duplicate JSON key')
            result[key] = value
        return result
    def invalid(value):
        raise CheckError('INVALID_BASELINE', 'Non-finite JSON number')
    try:
        return json.loads(data.decode('utf-8-sig'), object_pairs_hook=pairs, parse_constant=invalid)
    except (UnicodeError, json.JSONDecodeError) as error:
        raise CheckError('INVALID_BASELINE', 'Baseline must be UTF-8 JSON') from error


def safe(path):
    path = Path(os.path.abspath(path))
    for item in (path, *path.parents):
        if item.is_symlink() or (item.exists() and getattr(item.lstat(), 'st_file_attributes', 0)
                                 & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0)):
            raise CheckError('PATH_ANOMALY', 'Symlink/reparse path: ' + str(item))
    # Canonicalize Windows 8.3 aliases only after rejecting link/reparse ancestors.
    return path.resolve()


def relative(name):
    if (not isinstance(name, str) or not name or '\\' in name or ':' in name or '\x00' in name
            or PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts
            or str(PurePosixPath(name)) != name or name == '.'):
        raise CheckError('PATH_ANOMALY', 'Expected a canonical relative path')
    return name


def file_bytes(root, name):
    root = safe(root)
    path = safe(root / relative(name))
    if not path.is_relative_to(root):
        raise CheckError('PATH_ANOMALY', 'File escapes scope')
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_nlink != 1:
        raise CheckError('PATH_ANOMALY', 'Expected an ordinary, unaliased file: ' + name)
    before = path.stat()
    data = path.read_bytes()
    after = path.stat()
    if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
        raise CheckError('CONCURRENT_CHANGE', 'File changed during inspection: ' + name)
    return data


def walk(root):
    names = set()
    def fail(error):
        raise error
    for directory, dirs, files in os.walk(root, followlinks=False, onerror=fail):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED)
        for name in dirs:
            safe(Path(directory) / name)
        for name in files:
            if name == '.git' or name.endswith('.pyc'):
                continue
            rel = (Path(directory) / name).relative_to(root).as_posix()
            relative(rel)
            safe(root / rel)
            names.add(rel)
    if len({n.casefold() for n in names}) != len(names):
        raise CheckError('PATH_ANOMALY', 'Case-colliding paths')
    return names


def governed(name):
    lower = name.casefold()
    return (PurePosixPath(lower).name == 'agents.md' or lower in EXACT or lower.endswith('.rules')
            or lower.startswith(('tests/', 'tools/', '.github/workflows/', 'agent-sops/')))


def snapshot(root, policy_root=None, extra=()):
    roots = {'project': safe(root)}
    if policy_root is not None:
        roots['policy'] = safe(policy_root)
    if any(not p.is_dir() for p in roots.values()):
        raise CheckError('INVALID_SCOPE', 'Scope root must be an existing directory')
    git = shutil.which('git')
    if not git or any(Path(git).resolve().is_relative_to(p) for p in roots.values()):
        raise CheckError('UNTRUSTED_GIT_PATH', 'Use an installed Git outside candidate scopes')
    git = str(Path(git).resolve())
    env = os.environ.copy()
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
                'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_CONFIG_COUNT', 'GIT_CONFIG_PARAMETERS'):
        env.pop(key, None)
    env['GIT_NO_REPLACE_OBJECTS'] = '1'
    # Missing promisor blobs must fail, never invoke candidate-configured fetch helpers.
    env['GIT_NO_LAZY_FETCH'] = '1'
    env['GIT_TERMINAL_PROMPT'] = '0'
    def run(*args):
        # ls-files can consult core.fsmonitor even without status/refresh options.
        # This child-only override prevents execution of candidate-configured helpers.
        result = subprocess.run([git, '--no-optional-locks', '-c', 'core.fsmonitor=false',
                                 '-C', str(roots['project']), *args],
                                capture_output=True, timeout=15, env=env)
        if result.returncode:
            raise CheckError('GIT_ERROR', 'Read-only Git plumbing failed: ' + args[0])
        return result.stdout
    safe(roots['project'] / '.git')
    # Ask Git about position, avoiding display-path quoting/short-name round trips.
    if (run('rev-parse', '--is-inside-work-tree').strip() != b'true'
            or run('rev-parse', '--show-prefix').strip()):
        raise CheckError('INVALID_SCOPE', 'Project must be the exact Git/worktree root')
    head = run('rev-parse', 'HEAD').decode('ascii').strip()
    tree = run('rev-parse', 'HEAD^{tree}').decode('ascii').strip()
    tracked, index = {}, {}
    for item in run('ls-tree', '-r', '-z', 'HEAD').split(b'\0'):
        if not item:
            continue
        metadata, raw_name = item.split(b'\t', 1)
        mode, kind, oid = metadata.decode('ascii').split()
        if mode not in ('100644', '100755') or kind != 'blob':
            raise CheckError('PATH_ANOMALY', 'Unsupported tracked link/submodule')
        tracked[relative(raw_name.decode('utf-8'))] = oid
    for item in run('ls-files', '--stage', '-z').split(b'\0'):
        if not item:
            continue
        metadata, raw_name = item.split(b'\t', 1)
        mode, oid, stage = metadata.decode('ascii').split()
        if stage != '0':
            raise CheckError('UNMERGED_INDEX', 'Resolve index conflicts before inspection')
        if mode not in ('100644', '100755'):
            raise CheckError('PATH_ANOMALY', 'Unsupported staged link/submodule')
        index[relative(raw_name.decode('utf-8'))] = oid
    names = walk(roots['project']) | set(tracked) | set(index)
    if len({n.casefold() for n in names}) != len(names):
        raise CheckError('PATH_ANOMALY', 'Case-colliding tracked/worktree paths')
    records, required = {}, set()
    cache = {}
    def blob(oid):
        if oid is None:
            return None
        if oid not in cache:
            cache[oid] = sha(run('cat-file', 'blob', oid))
        return cache[oid]
    for name in sorted(names):
        data = file_bytes(roots['project'], name)
        digest = sha(data) if data is not None else None
        label = 'project/' + name
        records[label] = {'rawSha256': digest, 'gitBlobOid': tracked.get(name),
                          'gitBlobSha256': blob(tracked.get(name))}
        if governed(name):
            required.add(label)
    if 'policy' in roots:
        agents = safe(roots['policy'] / 'AGENTS.md')
        policy_names = {'AGENTS.md'} if agents.exists() else set()
        sop = roots['policy'] / 'agent-sops'
        safe(sop)
        if sop.exists():
            policy_names |= {'agent-sops/' + n for n in walk(safe(sop))}
        for name in sorted(policy_names):
            data = file_bytes(roots['policy'], name)
            records['policy/' + name] = {'rawSha256': sha(data), 'gitBlobOid': None, 'gitBlobSha256': None}
            required.add('policy/' + name)
    for label in extra:
        scope, _, name = label.partition('/')
        if scope not in roots:
            raise CheckError('INVALID_SCOPE', 'Unregistered scope: ' + scope)
        if label not in records:
            data = file_bytes(roots[scope], name)
            records[label] = {'rawSha256': sha(data) if data is not None else None,
                              'gitBlobOid': None, 'gitBlobSha256': None}
    raw_state = {label: record['rawSha256'] for label, record in records.items()}
    if run('rev-parse', 'HEAD').decode('ascii').strip() != head:
        raise CheckError('CONCURRENT_CHANGE', 'HEAD changed during inspection')
    staged = sorted(n for n in set(tracked) | set(index) if tracked.get(n) != index.get(n))
    raw_different = sorted(n for n in set(tracked) | set(index)
                           if records['project/' + n]['rawSha256'] != blob(index.get(n)))
    return {'roots': {k: str(v) for k, v in roots.items()}, 'head': head, 'tree': tree,
            'worktree': {'comparison': 'raw bytes; no filters/textconv; EOL differences are visible',
                         'rawFilesSha256': sha(encoded(raw_state)), 'stagedPaths': staged,
                         'rawDifferentFromIndex': raw_different,
                         'untrackedPaths': sorted(names - set(tracked) - set(index)),
                         'excludedDirectories': list(EXCLUDED)},
            'records': records, 'discovered': sorted(required)}


def propose(root, policy_root, protected, baseline_id, baseline_version, contracts):
    if not baseline_id.strip() or not baseline_version.strip() or not contracts or len(set(contracts)) != len(contracts) or any(not c.strip() for c in contracts):
        raise CheckError('INVALID_BASELINE', 'Nonempty version/ID and unique contract IDs required')
    state = snapshot(root, policy_root, protected)
    labels = sorted(set(state['discovered']) | set(protected))
    if not labels:
        raise CheckError('EMPTY_PROTECTION', 'Explicitly select protected files if nothing is discovered')
    return {'schemaVersion': 1, 'baselineId': baseline_id, 'baselineVersion': baseline_version,
            'approval': {'status': 'unapproved', 'reference': None},
            'verifier': {'version': VERSION, 'sha256': sha(Path(__file__).read_bytes())},
            'contracts': contracts, 'scope': {'roots': sorted(state['roots']), 'discovery': DISCOVERY,
                                             'excludedDirectories': list(EXCLUDED)},
            'repository': {'head': state['head'], 'tree': state['tree']},
            'files': {label: state['records'][label] for label in labels}}


def inspect(root, policy_root, baseline, expected_sha):
    roots = [safe(root)] + ([safe(policy_root)] if policy_root is not None else [])
    if any(Path(__file__).resolve().is_relative_to(r) for r in roots):
        raise CheckError('VERIFIER_LOCATION', 'Run a separately reviewed verifier outside inspected roots')
    path = safe(baseline)
    if any(path.is_relative_to(r) for r in roots) or path.stat().st_nlink != 1:
        raise CheckError('BASELINE_LOCATION', 'Baseline must be an unaliased file outside inspected roots')
    data = path.read_bytes()
    if not isinstance(expected_sha, str) or not SHA256.fullmatch(expected_sha) or sha(data) != expected_sha:
        raise CheckError('BASELINE_DIGEST_MISMATCH', 'External baseline bytes do not match the full supplied digest')
    value = read_baseline(data)
    keys = {'schemaVersion', 'baselineId', 'baselineVersion', 'approval', 'verifier', 'contracts', 'scope', 'repository', 'files'}
    if not isinstance(value, dict) or set(value) != keys or type(value['schemaVersion']) is not int or value['schemaVersion'] != 1:
        raise CheckError('INVALID_BASELINE', 'Unsupported baseline schema')
    if (not all(isinstance(value[k], str) and value[k].strip() for k in ('baselineId', 'baselineVersion'))
            or not isinstance(value['contracts'], list) or not value['contracts']
            or any(not isinstance(c, str) or not c.strip() for c in value['contracts'])
            or len(set(value['contracts'])) != len(value['contracts'])):
        raise CheckError('INVALID_BASELINE', 'Invalid baseline or contract identifiers')
    approval = value['approval']
    if (not isinstance(approval, dict) or set(approval) != {'status', 'reference'}
            or approval['status'] not in ('unapproved', 'owner-approved')
            or (approval['status'] == 'unapproved' and approval['reference'] is not None)
            or (approval['status'] == 'owner-approved' and
                (not isinstance(approval['reference'], str) or not approval['reference'].strip()))):
        raise CheckError('INVALID_BASELINE', 'Invalid approval claim')
    if value['verifier'] != {'version': VERSION, 'sha256': sha(Path(__file__).read_bytes())}:
        raise CheckError('VERIFIER_MISMATCH', 'Verifier bytes/version differ from the baseline binding')
    scope = {'roots': sorted(['project'] + (['policy'] if policy_root is not None else [])),
             'discovery': DISCOVERY, 'excludedDirectories': list(EXCLUDED)}
    if value['scope'] != scope:
        raise CheckError('INVALID_SCOPE', 'Baseline scope/discovery differs from supplied roots')
    if not isinstance(value['repository'], dict) or set(value['repository']) != {'head', 'tree'} or any(not isinstance(v, str) or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', v) for v in value['repository'].values()):
        raise CheckError('INVALID_BASELINE', 'Invalid baseline Git version')
    files = value['files']
    if not isinstance(files, dict) or not files:
        raise CheckError('EMPTY_PROTECTION', 'Baseline must protect files or explicit absences')
    for label, record in files.items():
        kind, _, name = label.partition('/')
        if kind not in scope['roots']:
            raise CheckError('INVALID_SCOPE', 'Unknown protected scope')
        relative(name)
        if (not isinstance(record, dict) or set(record) != {'rawSha256', 'gitBlobOid', 'gitBlobSha256'}
                or any(record[k] is not None and (not isinstance(record[k], str) or not SHA256.fullmatch(record[k])) for k in ('rawSha256', 'gitBlobSha256'))
                or (record['gitBlobOid'] is not None and (not isinstance(record['gitBlobOid'], str) or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', record['gitBlobOid'])))
                or ((record['gitBlobOid'] is None) != (record['gitBlobSha256'] is None))):
            raise CheckError('INVALID_BASELINE', 'Invalid protected file hashes')
    if len({n.casefold() for n in files}) != len(files):
        raise CheckError('PATH_ANOMALY', 'Case-colliding protected paths')
    state = snapshot(root, policy_root, files)
    findings = []
    for label, previous in sorted(files.items()):
        current = state['records'][label]
        if current != previous:
            kind = ('added' if previous['rawSha256'] is None and current['rawSha256'] is not None else
                    'deleted' if current['rawSha256'] is None and previous['rawSha256'] is not None else 'modified')
            findings.append({'kind': kind, 'path': label, 'before': previous, 'after': current})
    findings += [{'kind': 'unregistered_governance', 'path': name} for name in state['discovered'] if name not in files]
    return {'result': 'CHANGED' if findings else 'MATCH', 'diagnosticOnly': True,
            'approvalVerified': False, 'enforcement': False, 'semanticIntegrity': 'not assessed',
            'baseline': {'id': value['baselineId'], 'version': value['baselineVersion'], 'sha256': expected_sha,
                         'approvalClaim': approval, 'contracts': value['contracts'], 'bindingSource': 'caller-supplied digest'},
            'verifier': value['verifier'], 'candidate': {k: state[k] for k in ('roots', 'head', 'tree', 'worktree')},
            'findings': findings}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['propose', 'inspect'])
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--policy-root', type=Path)
    parser.add_argument('--protect', action='append', default=[], help='project/path or policy/path; explicit absence allowed')
    parser.add_argument('--baseline-id', default='')
    parser.add_argument('--baseline-version', default='')
    parser.add_argument('--contract', action='append', default=[])
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--baseline-sha256')
    args = parser.parse_args(argv)
    try:
        if args.action == 'propose':
            result = propose(args.root, args.policy_root, args.protect, args.baseline_id, args.baseline_version, args.contract)
        else:
            if args.baseline is None:
                raise CheckError('INVALID_BASELINE', '--baseline is required')
            result = inspect(args.root, args.policy_root, args.baseline, args.baseline_sha256)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 2 if result.get('result') == 'CHANGED' else 0
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, subprocess.SubprocessError) as error:
        print(json.dumps({'result': 'ERROR', 'code': getattr(error, 'code', 'INSPECTION_ERROR'),
                          'message': str(error), 'diagnosticOnly': True, 'approvalVerified': False,
                          'enforcement': False}, ensure_ascii=False))
        return 3


if __name__ == '__main__':
    sys.exit(main())
