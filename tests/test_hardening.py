"""Contract 2 scanner checks against real Git snapshots."""
import os
from unittest.mock import patch

from support import CORE
from test_universal import Project


class Hardening(Project):
    legacy = '# legacy comment\nvalue = 1\n'

    def findings(self, mode='staged'):
        return CORE.scan_comments(self.repo, {'base': self.base}, mode)[0]

    def paths(self, mode='staged'):
        return [v['file'] for v in self.findings(mode)]

    def test_settings(self):
        with patch.dict(os.environ, CODEX_HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.home)):
            paths = [self.home / 'hooks.json', self.home / 'settings.json']
            for path in paths:
                path.write_bytes(b'{}')
            for mode in CORE.MODES:
                self.findings(mode)
                self.assertEqual([p.read_bytes() for p in paths], [b'{}', b'{}'])

    def test_copy(self):
        self.put('copy.py', self.legacy)
        self.git('add', 'copy.py')
        (self.repo / 'app.py').unlink()
        self.assertEqual(self.paths(), ['copy.py'])
        self.assertEqual(self.paths('normal'), [])
        self.git('commit', '-m', 'copy')
        self.assertEqual(self.paths('normal'), ['copy.py'])
        self.git('rm', '--cached', 'app.py')
        self.put('app.py', self.legacy)
        self.assertEqual(self.paths(), [])
        self.assertEqual(self.paths('normal'), ['copy.py'])

    def test_unique(self):
        self.git('mv', 'app.py', 'b.py')
        self.put('a.py', self.legacy)
        self.commit()
        self.assertEqual(self.paths(), ['b.py'])
        self.assertEqual(self.paths('normal'), ['b.py'])

    def test_case_only_move(self):
        self.git('mv', 'app.py', 'temporary.py')
        self.git('mv', 'temporary.py', 'app.PY')
        self.assertEqual(self.paths(), [])
        self.assertEqual(self.paths('normal'), [])
        self.commit()
        self.assertEqual(self.paths('normal'), [])

    def test_independent_head_matches(self):
        self.put('old.ts', '// retained\n')
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').stdout.strip()
        self.git('mv', 'old.ts', 'a.ts')
        self.put('b.ts', '// retained\n')
        self.commit()
        self.put('a.ts', '// changed\n')
        (self.repo / 'b.ts').unlink()
        self.assertEqual(CORE.scan_comments(self.repo, {'base': self.base})[1], ['a.ts', 'b.ts'])

    def test_endings(self):
        self.git('mv', 'app.py', 'new.Py')
        self.put('new.Py', self.legacy.replace('\n', '\r\n'))
        self.commit()
        self.assertEqual(self.paths(), [])
        self.assertEqual(self.paths('normal'), [])
        self.base = self.git('rev-parse', 'HEAD').stdout.strip()
        self.git('mv', 'new.Py', 'back.py')
        self.put('back.py', self.legacy)
        self.git('add', '-A')
        self.assertEqual(self.paths(), [])

    def test_modified(self):
        self.git('mv', 'app.py', 'new.py')
        self.put('new.py', self.legacy + '# new\n')
        self.git('add', '-A')
        self.put('new.py', self.legacy)
        self.assertEqual([v['line'] for v in self.findings()], [1, 3])
        self.assertEqual(self.paths('normal'), [])

    def test_language(self):
        self.put('old.txt', self.legacy + '# text\n')
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').stdout.strip()
        self.git('mv', 'old.txt', 'new.py')
        self.assertEqual(self.paths(), ['new.py', 'new.py'])

    def test_case(self):
        expected = []
        for ext in ('PY', 'Py', 'GO', 'gO', 'JAVA', 'JaVa'):
            name = str(len(expected)) + '.' + ext
            expected.append(name)
            self.put(name, '# yes\n' if ext.lower() == 'py' else '//go:build linux\n// yes\n')
        self.git('add', '-A')
        for mode in CORE.MODES:
            actual = [(v['file'], v['line']) for v in self.findings(mode) if v['file'] in expected]
            self.assertEqual(actual, [(n, i) for n in expected for i in
                                      ([1] if n.lower().endswith('.py') else [2] if n.lower().endswith('.go') else [1, 2])])

    def test_binary(self):
        names = ['bad.go', 'bad.java', 'bad.py']
        for name in names:
            self.put(name, 'x\0y')
        self.git('add', '-A')
        for mode in CORE.MODES:
            errors = [v for v in self.findings(mode) if v['file'] in names]
            self.assertEqual([v['file'] for v in errors], names)
            self.assertTrue(all('cannot parse' in v['message'] and 'NUL' in v['message'] for v in errors))
        for name in names:
            self.put(name, '')
        self.assertEqual(self.paths(), names)
        self.assertEqual(self.paths('normal'), [])

    def test_occurrences(self):
        self.put('two.go', '/* one */ /* two */')
        self.assertEqual(self.paths('inventory').count('two.go'), 2)
        self.assertEqual(self.paths('normal'), ['two.go'])
        self.assertEqual(self.stop()['reason'].count('two.go:1:'), 1)
