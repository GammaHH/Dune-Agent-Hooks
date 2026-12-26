"""Read-only content inventory for a separately authorized installation window."""
import argparse
import hashlib
import json
from pathlib import Path
import stat


def absolute(name):
    p = Path(name)
    if not p.is_absolute() or '..' in p.parts:
        raise ValueError(f'expected absolute path without traversal: {name}')
    for parent in reversed(p.parents):
        if (parent.exists() or parent.is_symlink()) and is_link(parent.lstat()):
            raise ValueError(f'linked parent: {parent}')
    return p


def is_link(info):
    return stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def snapshot(policy):
    if not isinstance(policy, dict) or any(not isinstance(policy.get(k), list)
                                           for k in ('trees', 'files', 'allowFiles')):
        raise ValueError('expected arrays for trees, files and allowFiles')
    entries = {}

    def visit(path, tree):
        try:
            info = path.lstat()
        except FileNotFoundError:
            if tree:
                raise
            entries[str(path)] = None
            return
        if is_link(info):
            raise ValueError(f'link in scope: {path}')
        if tree and stat.S_ISDIR(info.st_mode):
            for child in path.iterdir():
                visit(child, True)
        elif stat.S_ISREG(info.st_mode):
            with path.open('rb') as stream:
                entries[str(path)] = hashlib.file_digest(stream, 'sha256').hexdigest()
        else:
            raise ValueError(f'unexpected type: {path}')

    for root in policy['trees']:
        path = absolute(root)
        if not path.is_dir():
            raise ValueError(f'not a directory: {path}')
        visit(path, True)
    for name in policy['files']:
        visit(absolute(name), False)
    if not entries or not policy['trees']:
        raise ValueError('empty inventory')
    return entries


def compare(policy, before, after):
    allowed = {absolute(name) for name in policy['allowFiles']}
    trees = [absolute(name) for name in policy['trees']]
    files = {absolute(name) for name in policy['files']}
    backup = absolute(policy['newBackupRoot'])
    if not any(root in backup.parents for root in trees):
        raise ValueError('backup directory must be below a measured tree')
    if any(p not in files and not any(root in p.parents for root in trees) for p in allowed):
        raise ValueError('permission outside measured scope')
    if backup.name != 'backups':
        raise ValueError('expected the backups directory')
    previous_sessions = {Path(old).relative_to(backup).parts[0] for old in before if backup in Path(old).parents}
    changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    unexpected = []
    for name in changed:
        path = Path(name)
        new_backup = (backup in path.parents and before.get(name) is None and
                      len(path.relative_to(backup).parts) >= 2 and
                      path.relative_to(backup).parts[0] not in previous_sessions and
                      str(backup / path.relative_to(backup).parts[0] / 'restore.json') in after)
        if path not in allowed and not new_backup:
            unexpected.append(name)
    return {'changed': changed, 'unexpected': unexpected, 'withinScope': not unexpected}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('policy', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--before', type=Path)
    args = parser.parse_args()
    raw = args.policy.read_bytes()
    policy = json.loads(raw)
    digest = hashlib.sha256(raw).hexdigest()
    if args.output.resolve() in {absolute(name) for name in policy['files']}:
        raise ValueError('cannot write evidence into protected file')
    if any(Path(root).resolve() in args.output.resolve().parents for root in policy['trees']):
        raise ValueError('store evidence outside measured trees')
    current = snapshot(policy)
    report = {'policySha256': digest, 'files': current, 'phase': 'before'}
    compare(policy, current, current)
    if args.before:
        prior = json.loads(args.before.read_bytes())
        if prior['phase'] != 'before' or digest != prior['policySha256']:
            raise ValueError('baseline or policy mismatch')
        report.update(compare(policy, prior['files'], current), phase='after')
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, sort_keys=True)
    return 3 if report.get('unexpected') else 0


if __name__ == '__main__':
    raise SystemExit(main())
