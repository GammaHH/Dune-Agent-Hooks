"""Write the three WinGet manifest files for one release folder. Submits nothing.

Official:  winget_manifest.py DIR --out M --license ID
           The folder must pass verify_release. InstallerUrl is the fixed GitHub asset of that tag.
Candidate: winget_manifest.py DIR --out M --candidate-url http://127.0.0.1:PORT/FILE
           For a disposable test machine. Every file says so and the URL must be loopback.
"""
import argparse
import json
from pathlib import Path
import re
import sys

from verify_release import check, core, releases, trust

IDENTIFIER = 'GammaHH.Dune'
# The newest schema that winget 1.11 validates. Later clients accept it too.
SCHEMA = '1.10.0'
PRODUCT = '{7B0E3C55-6E0D-4C3B-9B0A-D15713A2C0DE}_is1'


def manifests(folder, license_id=None, candidate=None):
    require = releases.require
    report = check(folder, unsigned=bool(candidate))
    version = report['version']
    installer, = (n for n in report['assets'] if n.endswith('-setup.exe'))
    if candidate:
        require(re.fullmatch(r'http://127\.0\.0\.1:\d+/[A-Za-z0-9._/-]+', candidate), 'A candidate URL must be loopback')
        url, license_id, note = candidate, license_id or 'Undecided', '# TEST CANDIDATE. Never submit this file.\n'
    else:
        require(report['purpose'] == 'official' and license_id, 'An official manifest needs a signed release and its license')
        url, note = f'https://github.com/{trust.REPOSITORY}/releases/download/v{version}/{installer}', ''
    value = core.digest((folder / installer).read_bytes()).upper()
    head = f'PackageIdentifier: {IDENTIFIER}\nPackageVersion: {version}\n'

    def document(kind, body):
        return (f'{note}# yaml-language-server: $schema=https://aka.ms/winget-manifest.{kind}.{SCHEMA}.schema.json\n{head}{body}'
                f'ManifestType: {kind}\nManifestVersion: {SCHEMA}\n')
    return {
        f'{IDENTIFIER}.yaml': document('version', 'DefaultLocale: en-US\n'),
        f'{IDENTIFIER}.installer.yaml': document('installer', f"""Platform:
- Windows.Desktop
MinimumOSVersion: 10.0.17763.0
InstallerType: inno
Scope: user
InstallModes:
- interactive
- silent
- silentWithProgress
UpgradeBehavior: install
ExpectedReturnCodes:
- InstallerReturnCode: 10
  ReturnResponse: custom
Commands:
- dune
ProductCode: '{PRODUCT}'
AppsAndFeaturesEntries:
- DisplayName: Dune {version}
  Publisher: GammaHH
  ProductCode: '{PRODUCT}'
Installers:
- Architecture: x64
  InstallerUrl: {url}
  InstallerSha256: {value}
"""),
        f'{IDENTIFIER}.locale.en-US.yaml': document('defaultLocale', f"""PackageLocale: en-US
Publisher: GammaHH
PublisherUrl: https://github.com/GammaHH
PackageName: Dune
PackageUrl: https://github.com/{trust.REPOSITORY}
License: {license_id}
ShortDescription: Manage hash-pinned quality hooks for Codex and Claude Code.
Moniker: dune-hooks
Tags:
- claude-code
- cli
- codex
- hooks
""")}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--license')
    parser.add_argument('--candidate-url')
    options = parser.parse_args()
    try:
        files = manifests(options.folder, options.license, options.candidate_url)
        options.out.mkdir(parents=True)
        for name, text in files.items():
            (options.out / name).write_text(text, encoding='utf-8', newline='\n')
        print(json.dumps(sorted(files)))
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit('winget_manifest: ' + str(error))
