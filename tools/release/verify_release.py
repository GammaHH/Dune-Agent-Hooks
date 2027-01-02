"""Check a downloaded or built release folder. Reads only.

python tools/release/verify_release.py DIR              signed official release, against src/dune_hooks/trust.py
python tools/release/verify_release.py DIR --unsigned   integrity of a candidate only, never an approval
"""
import argparse
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from dune_hooks import core, releases, trust  # noqa: E402

ALLOWED = (r'dune_agent_hooks-[0-9rc.]+-py3-none-any\.whl', r'dune-[0-9rc.-]+-windows-x64-setup\.exe', r'dune-release\.json(\.sig)?',
           'SHA256SUMS', r'RELEASE-NOTES\.md', r'THIRD-PARTY\.txt', 'LICENSE', r'provenance\.json')


def check(folder, unsigned=False):
    require = releases.require
    names = {p.name for p in folder.iterdir()}
    for name in names:
        require(any(re.fullmatch(p, name) for p in ALLOWED), 'Unexpected release asset: ' + name)
    raw = (folder / releases.ENVELOPE).read_bytes()
    if unsigned:
        data, identity = core.strict_json(raw.decode('utf-8')), None
    else:
        data, identity, _ = releases.envelope(raw, (folder / releases.SIGNATURE).read_bytes())
        require(not any('test' in name for name, _ in trust.ROOTS), 'A test trust root cannot approve a release')
        require(data['expires'] > time.time(), 'Release envelope has expired')
    listed = {item['name']: item for item in [data['wheel'], *data['assets']]}
    for name, item in listed.items():
        content = (folder / name).read_bytes()
        require((len(content), core.digest(content)) == (item['size'], item['sha256']), 'Release asset differs from the envelope: ' + name)
    extra = names - listed.keys() - {releases.ENVELOPE, releases.SIGNATURE, 'SHA256SUMS', 'provenance.json'}
    require(not extra, 'Assets missing from the envelope: ' + ', '.join(sorted(extra)))
    for line in (folder / 'SHA256SUMS').read_text(encoding='ascii').splitlines():
        value, name = line.split('  ')
        require(core.digest((folder / name).read_bytes()) == value, 'SHA256SUMS differs for ' + name)
    return {'version': data['version'], 'commit': data['commit'], 'purpose': data['purpose'], 'signer': identity,
            'assets': sorted(listed), 'approved': identity is not None}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--unsigned', action='store_true')
    options = parser.parse_args()
    try:
        print(json.dumps(check(options.folder, options.unsigned), indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit('verify_release: ' + str(error))
