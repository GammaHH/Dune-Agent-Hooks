"""Run with Python 3.11+ from a committed candidate, in a fresh output directory."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
BASE = '1533db21281fa97ee6bdf9cf4f64d515dfad7d55'
BASE_CORE_SHA256 = 'cd13cf1cf487d5a51e35ec288451e8cc39e1380027d1b5d554c2a55e7eb1bc31'  # Stage 5 Core, the historical baseline
BASE_MODULES = {'__init__', '__main__', 'cli', 'core', 'lifecycle', 'proposals'}
CANDIDATE_MODULES = BASE_MODULES | {'updates', 'upgrade', 'releases', 'trust'}
TEMPLATES = ('bin/dune.js', 'bin/dune-npm.js', 'lib/discover.js', 'lib/manifest.js', 'python/dune_entry.py')


def run(*args, cwd=ROOT, env=None):
    print('>', *map(str, args), flush=True)
    subprocess.run(args, cwd=cwd, env=env, check=True)


def git(*args, cwd=ROOT):
    return subprocess.check_output(['git', *args], cwd=cwd)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, label):
    if not condition:
        raise ValueError(label)


def check_core(core, rev, base=BASE, base_sha256=BASE_CORE_SHA256, cwd=ROOT):
    """The bundled Core must be the exact bytes of the trusted candidate revision.

    `rev` is a full commit id (never an abbreviation or a ref name). The historical Stage 5 baseline stays verified: when the
    payload is that baseline, the Core must also equal the baseline's Core byte for byte. A later candidate (Stage 6 and on)
    may change Core, but only through its own revision: the bundle is never allowed to carry another Core, including the
    baseline's, and no provenance, manifest or integrity check is relaxed for it.
    """
    require(isinstance(rev, str) and len(rev) == 40 and all(c in '0123456789abcdef' for c in rev), 'revision must be a full commit id')
    require(core == git('show', rev + ':src/dune_hooks/core.py', cwd=cwd), 'Core differs from the candidate revision')
    if rev == base:
        require(digest(core) == base_sha256 and core == git('show', base + ':src/dune_hooks/core.py', cwd=cwd), 'Core changed')


def audit(tgz, rev, template_rev, modules):
    with tarfile.open(tgz) as archive:
        files = {}
        for member in archive:
            key = member.name.removeprefix('package/')
            require(member.isfile() and member.name == 'package/' + key and key not in files, member.name)
            files[key] = archive.extractfile(member).read()
    bundle = json.loads(files['BUNDLE.json'])
    manifest = json.loads(files['MANIFEST.json'])
    report = json.loads((tgz.parent / 'bundle-report.json').read_bytes())
    require(report['sha256'] == digest(tgz.read_bytes()) and report['sourceRevision'] == rev, 'report')
    require(bundle['source']['revision'] == manifest['baseline'] == rev, 'revision')
    require(bundle['source']['tree'] == git('rev-parse', rev + '^{tree}').decode().strip(), 'tree')
    names = {'python/dune_hooks/' + m + '.py' for m in modules}
    require(set(bundle['sourceFiles']) == names, 'Python module inventory for revision')
    expected = names | set(TEMPLATES) | {'BUNDLE.json'}
    require(set(files) == expected | {'README.md', 'package.json', 'MANIFEST.json'}, 'package contents')
    require(manifest['files'] == {f: digest(files[f]) for f in expected}, 'manifest')
    for name in names:
        path = 'src/' + name.removeprefix('python/')
        blob = git('rev-parse', rev + ':' + path).decode().strip()
        require(files[name] == git('cat-file', 'blob', blob), path)
        require(bundle['sourceFiles'][name] == {'sha256': digest(files[name]), 'gitBlob': blob}, blob)
    check_core(files['python/dune_hooks/core.py'], rev)
    for name in TEMPLATES:
        require(files[name] == git('show', template_rev + ':npm/' + name), name)
        require(bundle['launcher']['files'][name] == digest(files[name]), 'launcher ' + name)
    return dict(source=rev, templates=template_rev, tarball=report['sha256'],
                files={k: digest(v) for k, v in files.items()})


def main():
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=False)
    head = git('rev-parse', 'HEAD').decode().strip()
    rev, modules = (BASE, BASE_MODULES) if '--accepted' in sys.argv else (head, CANDIDATE_MODULES)
    print('checkout', head, 'payload', rev, flush=True)
    require(not git('status', '--porcelain', '--', 'npm', 'src', 'pyproject.toml'), 'uncommitted inputs')
    node = subprocess.check_output(['node', '--version'], text=True).strip()
    require(node == 'v24.19.0', 'use Node 24.19.0')
    first = None
    for label in ('a', 'b'):
        checkout = out / label
        run('git', 'clone', '--quiet', '--no-local', '--no-checkout', ROOT, checkout)
        run('git', 'checkout', '--quiet', '--detach', head, cwd=checkout)
        require(not git('status', '--porcelain', cwd=checkout), 'unclean checkout')
        pkg = out / (label + '-pkg')
        run('node', 'npm/scripts/bundle.js', '--source', checkout, '--rev', rev, '--out', pkg, cwd=checkout)
        tgz, = pkg.with_name(pkg.name + '-tarball').glob('*.tgz')
        run('node', 'npm/scripts/verify-bundle.js', tgz, '--source', checkout, '--rev', rev, '--template-rev', head, cwd=checkout)
        result = audit(tgz, rev, head, modules)
        result['node'] = node
        result['npm'] = json.loads((tgz.parent / 'bundle-report.json').read_bytes())['npm']
        if first is None:
            first = result
        require(first == result, 'independent builds differ')
    (out / 'identity.json').write_text(json.dumps(first, indent=2), encoding='utf8')
    print('reproduced', first['tarball'], flush=True)
    env = dict(os.environ, DUNE_PKG_ROOT=str(pkg), DUNE_REF_ROOT=str(checkout),
               DUNE_SOURCE=str(checkout), DUNE_REVISION=rev, DUNE_TARBALL=str(tgz), DUNE_MATRIX_OUT=str(out))
    if '--accepted' in sys.argv:
        run('node', '--test', 'npm/test/candidate.test.js', env=env)
        return
    tests = ['bundle', 'candidate', 'interactive', 'launcher', 'lifecycle', 'package', 'shim', 'detection', 'remediation']
    run('node', '--test', '--test-concurrency=1', *['npm/test/' + f + '.test.js' for f in tests], env=env)
    run('node', 'npm/scripts/negative-controls.js', env=env)


if __name__ == '__main__':
    main()
