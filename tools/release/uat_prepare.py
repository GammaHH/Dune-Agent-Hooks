"""Build signed, clearly synthetic packages for a disposable UAT machine.

uat_prepare.py --out SITE --port N --runtime NUPKG --innosetup NUPKG [--versions 0.90.0 0.90.1 0.91.0]
The signing key exists only in a temporary folder and is deleted before this script returns.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from verify_release import releases, trust

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--runtime', required=True)
    parser.add_argument('--innosetup', required=True)
    parser.add_argument('--versions', nargs='+', default=['0.90.0', '0.90.1', '0.91.0'])
    args = parser.parse_args()
    site = f'http://127.0.0.1:{args.port}'
    args.out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix='dune-uat-') as temporary:
        folder = Path(temporary)
        key = folder / 'key'
        tool = releases.verifier()
        subprocess.run([tool, '-q', '-t', 'ed25519', '-N', '', '-C', 'dune-uat-test', '-f', str(key)], check=True,
                       stdin=subprocess.DEVNULL)
        public = ' '.join((folder / 'key.pub').read_text().split()[:2])
        trusted = folder / 'trust.py'
        trusted.write_text(f'"""Synthetic UAT trust. Never official."""\nPURPOSE = {"test"!r}\nREPOSITORY = {trust.REPOSITORY!r}\n'
                           f'API = {site!r}\nORIGINS = ({site!r},)\nNAMESPACE = {trust.NAMESPACE!r}\n'
                           f'ROOTS = (("uat@dune.test", {public!r}),)\nRESERVED = ()\n', encoding='ascii')

        def build(version):
            out = args.out / ('v' + version)
            subprocess.run([sys.executable, '-X', 'utf8', str(HERE / 'build_release.py'), '--out', str(out), '--runtime', args.runtime,
                            '--innosetup', args.innosetup, '--test-version', version, '--test-trust', str(trusted),
                            '--issued', str(int(time.time()))], check=True, stdout=subprocess.DEVNULL)
            subprocess.run([tool, '-Y', 'sign', '-f', str(key), '-n', trust.NAMESPACE, str(out / releases.ENVELOPE)],
                           check=True, stdin=subprocess.DEVNULL, capture_output=True)
            return {'tag_name': 'v' + version, 'draft': False, 'prerelease': '-rc.' in version, 'assets': [
                {'name': p.name, 'browser_download_url': f'{site}/v{version}/{p.name}'} for p in sorted(out.iterdir())]}
        with ThreadPoolExecutor(3) as pool:
            rows = list(pool.map(build, args.versions))
    for count in range(len(rows) + 1):
        (args.out / f'releases-{count}.json').write_text(json.dumps(rows[:count]), encoding='utf-8')
    (args.out / 'releases.json').write_text('[]', encoding='utf-8')


if __name__ == '__main__':
    main()
