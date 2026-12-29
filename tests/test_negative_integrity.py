"""The negative runner needs the right assertion on a valid baseline."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import negative_controls as controls


class Integrity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        folder = self.root / 'tests'
        folder.mkdir()
        (folder / 'negative_probe.py').write_bytes(Path(controls.__file__).with_name('negative_probe.py').read_bytes())
        (folder / 'fixture.py').write_text("""
import unittest

class Case(unittest.TestCase):
    def setUp(self):
        if self._testMethodName == 'setup_failure':
            self.fail('setup assertion')

    def good(self):
        print('FAIL: bogus AssertionError')

    def setup_failure(self):
        pass

    def missing(self):
        raise ModuleNotFoundError('required parser')

    def missing_candidate(self):
        raise FileNotFoundError('candidate output')

    def broken(self):
        raise ValueError('not a contract assertion')

    def mixed(self):
        with self.subTest('missing key'):
            raise KeyError('field')
        with self.subTest('contract'):
            self.assertEqual(1, 2)
""", encoding='utf-8')

    def outcome(self, name, baseline=False):
        test = 'fixture.Case.' + name
        result = controls.probe(test, self.root, dict(controls.os.environ), self.root, name)
        return controls.classify(test, result, baseline=baseline), result

    def test_baseline_failure_dependency_and_timeout_are_not_kills(self):
        self.assertEqual(self.outcome('good', True)[0], 'PASS')
        self.assertEqual(self.outcome('mixed', True)[0], 'INVALID_BASELINE')
        self.assertEqual(self.outcome('missing', True)[0], 'ENVIRONMENT_MISSING')
        self.assertEqual(self.outcome('missing_candidate', True)[0], 'INVALID_BASELINE')
        with patch.object(controls.subprocess, 'run', side_effect=controls.subprocess.TimeoutExpired(sys.executable, 90)):
            status, result = self.outcome('slow', True)
            self.assertEqual(status, 'TIMEOUT')
            self.assertIsNone(result['exitCode'])

    def test_assertion_must_come_from_the_target_method(self):
        self.assertEqual(self.outcome('good')[0], 'SURVIVED')
        self.assertEqual(self.outcome('setup_failure')[0], 'ERROR')
        self.assertEqual(self.outcome('broken')[0], 'ERROR')
        status, result = self.outcome('mixed')
        self.assertEqual(status, 'KILLED')
        self.assertEqual([event['assertion'] for event in result['events']], [False, True])
        self.assertEqual(controls.classify('fixture.Case.other', result, baseline=False), 'ERROR')
        self.assertIn('KeyError', (self.root / result['log']).read_text(encoding='utf-8'))

    def test_invalid_baseline_never_runs_the_mutant(self):
        evidence = self.root / 'evidence'
        case = ('guard', 'one', 'two', 'fixture.Case.broken')
        (self.root / 'src/dune_hooks').mkdir(parents=True)
        (self.root / 'src/dune_hooks/core.py').write_bytes(b'one')
        for name in ('tools', 'docs', 'skills', 'npm'):
            (self.root / name).mkdir()
        for name in ('DEVELOPMENT_CHECKPOINT.md', 'CHANGELOG.md'):
            (self.root / name).touch()
        with (patch.object(controls, 'ROOT', self.root), patch.object(controls, 'MUTATIONS', [case]),
              patch.object(sys, 'argv', ['controls', '--evidence', str(evidence)])):
            self.assertEqual(controls.main(), 1)
        record = controls.json.loads(next(evidence.glob('*/summary.json')).read_bytes())['controls'][0]
        self.assertEqual((record['status'], record['mutation']), ('INVALID_BASELINE', 'NOT_RUN'))
        self.assertFalse(record['detected'])
        self.assertFalse(list(evidence.glob('*/guard.log')))
