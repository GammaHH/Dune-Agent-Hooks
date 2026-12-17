"""Generate staging artifacts from the single canonical Skill. No live installation."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def artifacts(root=ROOT):
    source = root / 'skills' / 'dune'
    body = (source / 'SKILL.md').read_bytes()
    reference = (source / 'references' / 'proposals.md').read_bytes()
    generated = {}
    for platform in ('codex', 'claude'):
        prefix = root / 'skills' / 'platforms' / platform / 'dune'
        content = body
        if platform == 'claude':
            content = body.replace(b'---\n', b'---\ndisable-model-invocation: true\n', 1)
        generated[prefix / 'SKILL.md'] = content
        generated[prefix / 'references' / 'proposals.md'] = reference
        if platform == 'codex':
            generated[prefix / 'agents' / 'openai.yaml'] = b'policy:\n  allow_implicit_invocation: false\n'
    return generated


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='regenerate repository staging artifacts')
    args = parser.parse_args(argv)
    expected = artifacts()
    staging = ROOT / 'skills' / 'platforms'
    if staging.exists() and any(path.is_symlink() for path in [staging, *staging.rglob('*')]):
        raise ValueError('Symlink in generated artifacts')
    if staging.exists():
        unexpected = set(p for p in staging.rglob('*') if p.is_file()) - set(expected)
        if unexpected:
            raise ValueError('Unexpected staging files; preserve and review them')
    for path, content in expected.items():
        if args.write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        elif not path.is_file() or path.read_bytes() != content:
            print('Generated artifact differs: ' + str(path), file=sys.stderr)
            return 1
    print('Skill staging artifacts match canonical source')
    return 0


if __name__ == '__main__':
    sys.exit(main())
