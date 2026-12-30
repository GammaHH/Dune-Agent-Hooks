"""Exercise the plan without starting hosts, installing or granting trust."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_seed import CORE, ROOT
from test_dune_cli import cli

KIT = ROOT / 'tools/deploy/Prepare-Rc4Uat.ps1'


class Preparation(unittest.TestCase):
    def test_sop_uses_existing_cli(self):
        sop = (ROOT / 'CROSS-MACHINE-DEPLOYMENT-SOP.md').read_text('utf8')
        for key in ('hooks/list', '<home>-receipts', 'ACL', 'PUB-tool', 'Manual Migration', 'schema 2'):
            self.assertIn(key, sop)
        examples = re.findall(r'\x60dune ((?:install|restore|update|diagnose) --[^\x60]+--home HOME[^\x60]*)\x60', sop)
        self.assertGreaterEqual(len(examples), 9)
        for line in examples:
            self.assertEqual(cli.parser().parse_args(line.split()).command, line.split()[0])

    def test_plan_and_rejection(self):
        pwsh = shutil.which('pwsh')
        if not pwsh:
            self.skipTest('PowerShell 7 needed to inspect the plan')
        with tempfile.TemporaryDirectory() as folder:
            for args, count in [([], 56), (['-Machine', 'HH-5060', '-Agent', 'codex'], 14),
                                (['-Machine', 'invalid'], 0), (['-Inspect'], 0), (['-Deploy'], 0)]:
                p = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-File', str(KIT), *args],
                                   cwd=folder, capture_output=True, timeout=25)
                if not count:
                    self.assertNotEqual(p.returncode, 0)
                    continue
                self.assertEqual(p.returncode, 0, p.stderr)
                data = json.loads(p.stdout)
                self.assertIs(data['authorizedToExecute'], False)
                self.assertIsNone(data['inventory'])
                self.assertEqual(data['mode'], 'PLAN')
                self.assertEqual(data['candidateCoreSha256'], CORE.digest(Path(CORE.__file__).read_bytes()))
                rows = data['cases']
                self.assertEqual(len(rows), count)
                self.assertEqual(len({(r['machine'], r['agent'], r['case']['id']) for r in rows}), count)
                self.assertTrue(all(r['status'] == 'NOT RUN' and r['nativeAcceptance'] == 'UNVERIFIED' for r in rows))
            self.assertEqual(list(Path(folder).iterdir()), [])
