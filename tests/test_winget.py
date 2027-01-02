"""WinGet manifests for official and loopback candidate releases. Submits nothing."""
import re
import unittest

import test_release_tools
from test_release_tools import ROOT
from dune_hooks import core, releases
import winget_manifest


class Manifests(test_release_tools.ReleaseFolder):
    test_signed_folder = test_test_root_never_approves = test_private_data = None

    def test_winget_manifests(self):
        files = winget_manifest.manifests(self.folder, 'MIT')
        installer = files['GammaHH.Dune.installer.yaml']
        self.assertIn('https://github.com/GammaHH/Dune-Agent-Hooks/releases/download/v0.5.0/' + self.installer, installer)
        self.assertIn('InstallerSha256: ' + core.digest(b'inert installer').upper(), installer)
        product = re.search(r'^AppId=\{(\{[^}]+\})', (ROOT / 'tools/windows/dune.iss').read_text(encoding='utf-8'), re.M)[1]
        self.assertIn(product + '_is1', installer)
        with self.assertRaisesRegex(ValueError, 'license'):
            winget_manifest.manifests(self.folder)
        url = 'http://127.0.0.1:8000/' + self.installer
        for text in winget_manifest.manifests(self.folder, candidate=url).values():
            self.assertTrue(text.startswith('# TEST CANDIDATE'))
        for bad in ('https://example.com/x.exe', 'http://127.0.0.1.example.com:80/x.exe'):
            with self.assertRaisesRegex(ValueError, 'loopback'):
                winget_manifest.manifests(self.folder, candidate=bad)
        # An official purpose is only a claim until the signature proves it.
        (self.folder / releases.SIGNATURE).write_bytes(b'broken')
        with self.assertRaisesRegex(ValueError, 'trusted signer'):
            winget_manifest.manifests(self.folder, 'MIT')
        self.seal(purpose='candidate')
        with self.assertRaises(ValueError):
            winget_manifest.manifests(self.folder, 'MIT')


if __name__ == '__main__':
    unittest.main()
