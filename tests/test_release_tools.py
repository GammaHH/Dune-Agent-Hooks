"""Release tooling: official gates, private data, envelope integrity and WinGet manifests. Publishes nothing."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from release_support import SIGNER, Publisher
from test_cli_update import bundle
from test_seed import ROOT
from dune_hooks import core, releases, trust

sys.path.insert(0, str(ROOT / 'tools/release'))
import verify_release  # noqa: E402
spec = importlib.util.spec_from_file_location('build_release', ROOT / 'tools/release/build_release.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class ReleaseFolder(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='dune-release-tools-')
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.publisher = Publisher(self.base)
        roots = patch.object(trust, 'ROOTS', ((SIGNER.replace('test', 'example'), self.publisher.root),))
        roots.start()
        self.addCleanup(roots.stop)
        self.folder = self.base / 'release'
        self.folder.mkdir()
        made = bundle(self.base, '0.5.0')
        self.item = core.read_json(made.manifest)
        self.wheel = 'dune_agent_hooks-0.5.0-py3-none-any.whl'
        (self.folder / self.wheel).write_bytes(made.wheel.read_bytes())
        self.installer = 'dune-0.5.0-windows-x64-setup.exe'
        (self.folder / self.installer).write_bytes(b'inert installer')
        (self.folder / 'RELEASE-NOTES.md').write_bytes(b'notes')
        self.seal()

    def seal(self, **changes):
        made = SimpleNamespace(version='0.5.0', manifest=self.base / 'release.json', wheel=self.folder / self.wheel)
        assets = [{'name': n, 'size': (self.folder / n).stat().st_size, 'sha256': core.digest((self.folder / n).read_bytes())}
                  for n in (self.installer, 'RELEASE-NOTES.md')]
        wheel = {'name': self.wheel, 'size': self.item['size'], 'sha256': self.item['sha256']}
        for name, data in self.publisher.release(made, wheel=wheel, assets=assets, **changes).items():
            (self.folder / name).write_bytes(data)
        (self.folder / 'SHA256SUMS').write_text(f'{core.digest((self.folder / self.installer).read_bytes())}  {self.installer}\n')

    def test_signed_folder(self):
        self.assertTrue(verify_release.check(self.folder)['approved'])
        self.assertFalse(verify_release.check(self.folder, unsigned=True)['approved'])
        cases = {
            'changed': lambda: (self.folder / self.installer).write_bytes(b'inert installeR'),
            'extra': lambda: (self.folder / 'LICENSE').write_bytes(b'unlisted'),
            'foreign': lambda: (self.folder / 'id_ed25519').write_bytes(b'inert'),
            'sums': lambda: (self.folder / 'SHA256SUMS').write_text('0' * 64 + '  ' + self.installer + '\n'),
            'signature': lambda: (self.folder / releases.SIGNATURE).write_bytes(b'broken'),
            'missing': lambda: (self.folder / self.installer).unlink()}
        backup = self.base / 'backup'
        shutil.copytree(self.folder, backup)
        for label, damage in cases.items():
            with self.subTest(label):
                damage()
                with self.assertRaises((ValueError, OSError)):
                    verify_release.check(self.folder)
                shutil.rmtree(self.folder)
                shutil.copytree(backup, self.folder)
        self.seal(expires=1)
        with self.assertRaisesRegex(ValueError, 'expired'):
            verify_release.check(self.folder)

    def test_test_root_never_approves(self):
        with patch.object(trust, 'ROOTS', ((SIGNER, self.publisher.root),)), self.assertRaisesRegex(ValueError, 'test trust'):
            verify_release.check(self.folder)

    def test_private_data(self):
        build.check_private(self.folder)
        for data in (str(Path.home()).encode('utf-16-le'), b'-----BEGIN OPENSSH PRIVATE KEY-----', b'ghp_' + b'a' * 36):
            (self.folder / 'RELEASE-NOTES.md').write_bytes(b'x' + data)
            with self.assertRaisesRegex(SystemExit, 'private data'):
                build.check_private(self.folder)


class Gates(unittest.TestCase):
    def test_publish_refuses_an_unsigned_folder(self):
        shell = shutil.which('pwsh')
        self.assertTrue(shell, 'PowerShell 7 is required for the release tools')
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / 'called'
            fake = Path(temporary) / ('gh.cmd' if os.name == 'nt' else 'gh')
            fake.write_text(f'@echo x> "{marker}"\n' if os.name == 'nt' else f'#!/bin/sh\ntouch "{marker}"\n')
            fake.chmod(0o755)
            folder = Path(temporary) / 'release'
            folder.mkdir()
            (folder / 'dune-release.json').write_bytes(b'{}')
            proc = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-File', str(ROOT / 'tools/release/Publish-Release.ps1'),
                                   '-Folder', str(folder), '-CreateDraft'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60,
                                  env={**os.environ, 'PATH': temporary + os.pathsep + os.environ['PATH']})
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('Only a signed', proc.stderr)
            self.assertFalse(marker.exists())

    def test_current_source_cannot_become_official(self):
        """Fails when the owner decisions are made: update it in the same change as trust.py, LICENSE and the version."""
        shipped = build.constants((ROOT / 'src/dune_hooks/trust.py').read_text(encoding='utf-8'))
        version = build.identity(ROOT) if (ROOT / 'pyproject.toml').is_file() else core.VERSION
        with self.assertRaisesRegex(SystemExit, 'reserved'):
            build.official(version, shipped, ROOT)
        with self.assertRaisesRegex(SystemExit, 'no production trust root'):
            build.official('0.5.0', shipped, ROOT)

    def test_each_gate(self):
        good = {'PURPOSE': 'official', 'RESERVED': ('0.4.0-rc.1',), 'ROOTS': (('release@dune.example', 'ssh-ed25519 AAAA'),)}
        with tempfile.TemporaryDirectory() as temporary:
            tree = Path(temporary)
            with self.assertRaisesRegex(SystemExit, 'LICENSE'):
                build.official('0.5.0', good, tree)
            (tree / 'LICENSE').write_text('x')
            build.official('0.5.0', good, tree)
            for change, message in [({'PURPOSE': 'test'}, 'test build'), ({'ROOTS': ()}, 'trust root'),
                                    ({'ROOTS': ((SIGNER, 'x'),)}, 'test signer'), ({'RESERVED': ('0.5.0',)}, 'reserved')]:
                with self.assertRaisesRegex(SystemExit, message):
                    build.official('0.5.0', {**good, **change}, tree)

    def test_lock_and_canonical_encoding(self):
        with tempfile.TemporaryDirectory() as temporary:
            fake = Path(temporary) / 'x.nupkg'
            fake.write_bytes(b'other')
            with self.assertRaisesRegex(SystemExit, 'not the locked python'):
                build.locked('python', fake)
        value = {'a': ['測試', 1], 'b': None}
        self.assertEqual(build.encode(value), core.encode(value))
        for entry in json.loads((ROOT / 'tools/windows/toolchain.lock.json').read_text(encoding='utf-8')).values():
            self.assertRegex(entry['sha256'], '^[0-9a-f]{64}$')
            self.assertTrue(entry['url'].startswith('https://api.nuget.org/'))


if __name__ == '__main__':
    unittest.main()
