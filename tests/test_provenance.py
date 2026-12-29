import ast
import json
from pathlib import Path
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Provenance(unittest.TestCase):
    def test_source_metadata_and_version_are_consistent(self):
        source = json.loads((ROOT / 'docs/source-provenance.json').read_text(encoding='utf-8-sig'))
        self.assertEqual(source['commit'], '3acc5647bfb8993910ffb4aab498e19e18cad856')
        self.assertEqual(len(source['files']), 4)
        self.assertEqual(len({f['seed'] for f in source['files']}), 4)
        for file in source['files']:
            self.assertRegex(file['sha256'], r'^[0-9a-f]{64}$')
        package = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8-sig'))
        self.assertEqual(package['project']['version'], '0.3.0-rc.4')
        for file, line in (('src/dune_hooks/core.py', "VERSION = '0.3.0-rc.4'"), ('src/dune_hooks/__init__.py', "__version__ = '0.3.0-rc.4'")):
            self.assertIn(line, (ROOT / file).read_text(encoding='utf-8').splitlines())
        self.assertEqual(json.loads((ROOT / 'npm/package.json').read_text(encoding='utf-8'))['version'], '0.3.0-rc.4')
        self.assertEqual(package['project']['requires-python'], '>=3.11')

    def test_ten_seed_regressions_remain_permanent(self):
        tree = ast.parse((ROOT / 'tests/test_seed.py').read_text(encoding='utf-8-sig'))
        tests = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name.startswith('test_')]
        self.assertEqual(len(tests), 10)
        self.assertIn('test_local_legacy_hook_never_suppresses_global_ownership', tests)
