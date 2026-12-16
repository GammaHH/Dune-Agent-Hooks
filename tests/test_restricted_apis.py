"""Stage 2A. Analyze source text only, in disposable Git projects."""
import json
import unittest

from support import CORE
from test_dune_cli import Dune
from test_universal import Project


class Calls(unittest.TestCase):
    def names(self, source):
        return [(line, api) for line, _, _, api in CORE.restricted_calls(source.encode())]

    def test_direct(self):
        self.assertEqual(self.names('eval(x); exec(y)\nbuiltins.eval(x)\nbuiltins.exec(y)'),
                         [(1, 'eval'), (1, 'exec'), (2, 'eval'), (3, 'exec')])

    def test_imports(self):
        source = ('import builtins as b\nfrom builtins import eval as read, exec as run\n'
                  'b.eval(s)\nb.exec(s)\nread(s)\nrun(s)\n')
        self.assertEqual(self.names(source), [(3, 'eval'), (4, 'exec'), (5, 'eval'), (6, 'exec')])

    def test_allowed(self):
        source = ('# eval(x)\ntext = "exec(s)"\nast.literal_eval(x)\ncompile(s, "a", "exec")\n'
                  'subprocess.run(args)\nobj.eval(s)\ngetattr(builtins, name)(s)\n'
                  'from other import exec\nexec(s)\nimport other as builtins\nbuiltins.eval(x)\n')
        self.assertEqual(self.names(source), [])

    def test_shadowing(self):
        source = ('from builtins import eval as read\n'
                  'def f(read, /, *, exec):\n    read(x); exec(x)\n'
                  'def g():\n    read = custom\n    read(s)\n'
                  'class A:\n    read = custom\n    def method(self): read(s)\n'
                  'read(x)\nread = custom\nread(x)\n')
        self.assertEqual(self.names(source), [(9, 'eval'), (10, 'eval')])

    def test_scope(self):
        self.assertEqual(self.names('def f(eval=eval(s)): return eval(s)\n'
                                    'x = [eval(y) for eval in callbacks]\n'
                                    'y = lambda exec: exec(s)\n'
                                    'def exec(x): return x\nexec(s)\neval(x)'),
                         [(1, 'eval'), (6, 'eval')])

    def test_bindings(self):
        self.assertEqual(self.names('eval = eval(s)\neval(x)\ndel eval\neval(x)\n'
                                    'for exec in exec(s): exec(s)\n'), [(1, 'eval'), (4, 'eval'), (5, 'exec')])
        self.assertEqual(self.names('from .builtins import eval\neval(x)\n'), [])

    def test_invalid_policy(self):
        for bad in [None, [], {}, {'base': 'HEAD'}, {'base': 1}, *[
                {'base': '1' * 40, **fields} for fields in
                ({'apis': []}, {'apis': ['exec', 'exec']}, {'apis': ['sleep']}, {'apis': 'eval'},
                 {'include': [1]}, {'exclude': []}, {'onUnchecked': 'block'}, {'unknown': True})]]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'restrictedApis'):
                CORE.validate_rules({'restrictedApis': bad})


class Snapshots(Project):
    def scan(self, mode='normal', **options):
        return CORE.scan_restricted_apis(self.repo, {'base': self.base, **options}, mode)

    def test_selection(self):
        self.put('main.Py', 'eval(x); exec(x)\n')
        self.put('safe.py', 'eval(x)\n')
        self.put('web.js', 'eval(x)\n')
        found = self.scan(include=['*.Py', 'safe.py'], exclude=['safe.py'], apis=['exec'])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0], {'rule': 'restrictedApis', 'file': 'main.Py', 'line': 1,
                                    'scope': 'normal', 'message': 'restricted Python call to exec()',
                                    'fix': 'use a data parser or explicit function dispatch'})
        self.assertEqual(len(self.scan('inventory')), 3)

    def test_staged(self):
        self.put('app.py', 'exec(code)\n')
        self.git('add', 'app.py')
        self.put('app.py', 'print(code)\n')
        self.assertEqual(self.scan(), [])
        self.assertEqual([v['scope'] for v in self.scan('staged')], ['staged'])
        self.git('commit', '-m', 'staged call')
        self.assertIn('committed in HEAD', self.scan()[0]['message'])
        self.assertEqual(self.scan('inventory'), [])

    def test_baseline(self):
        self.put('app.py', 'eval(old)\nexec(\n    old\n)\n')
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').stdout.strip()
        self.put('app.py', 'x = 2\neval(old)\nexec(\n    new\n)\n')
        self.assertEqual([v['line'] for v in self.scan()], [3])
        self.assertEqual([v['line'] for v in self.scan('inventory')], [2, 3])

    def test_import_only(self):
        self.put('app.py', 'from other import eval as read\nread(s)\n')
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').stdout.strip()
        self.put('app.py', 'from builtins import eval as read\nread(s)\n')
        self.assertEqual([v['line'] for v in self.scan()], [2])

    def test_move(self):
        self.put('app.py', 'eval(x)\n')
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').stdout.strip()
        self.git('mv', 'app.py', 'a.py')
        self.put('b.py', 'eval(x)\n')
        self.git('add', '-A')
        self.assertEqual([v['file'] for v in self.scan('staged')], ['b.py'])
        self.assertEqual([v['file'] for v in self.scan(exclude=['app.py'])], ['a.py', 'b.py'])

    def test_parse(self):
        self.put('bad.py', 'eval(\n')
        self.put('binary.PY', 'x\0y')
        self.git('add', '-A')
        for mode in CORE.MODES:
            found = self.scan(mode)
            self.assertEqual(len(found), 2)
            self.assertTrue(all('cannot parse' in v['message'] for v in found))

    def test_approval(self):
        self.put('new.py', 'exec(x)\n')
        self.assertEqual(self.stop(), {})
        policy = {'restrictedApis': {'base': self.base}}
        self.configure(policy, approve=False)
        self.assertFalse(self.stop()['continue'])
        self.approve()
        self.assertEqual(set(CORE.adapter(self.repo)[3]), {'.dune-hook.json'})
        self.assertIn('new.py:1: restrictedApis:', self.stop().get('reason', ''))
        self.assertIn('remains blocked', self.stop(stop_hook_active=True)['stopReason'])
        self.assertIn('eval, exec', CORE.guidance_block(self.repo))
        policy['restrictedApis']['exclude'] = ['new.py']
        self.configure(policy, approve=False)
        self.assertEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'stale')
        self.approve()
        self.assertEqual(self.stop(), {})

    def test_unavailable(self):
        self.base = '0' * 40
        self.configure({'restrictedApis': {'base': self.base}}, approve=False)
        with self.assertRaisesRegex(ValueError, 'restrictedApis.base'):
            self.approve()
        self.assertIn('unavailable', self.scan()[0]['message'])
        self.assertEqual(self.scan('inventory'), [])


class Command(Dune):
    def test_capabilities(self):
        rule = json.loads(self.ok('rules'))['rules']['restrictedApis']
        self.assertTrue(rule['optIn'])
        self.assertFalse(rule['executesProjectCode'])
        self.assertEqual(rule['apis'], ['eval', 'exec'])
        self.assertEqual(rule['modes'], list(CORE.MODES))
        self.init()
        self.assertNotIn('restrictedApis', self.adapter()['rules'])

    def test_check(self):
        base = self.git('rev-parse', 'HEAD')
        self.write('src/app.py', 'open("ran","w")\neval(x)\n')
        self.git('add', 'src/app.py')
        config = {'schemaVersion': 1, 'rules': {'restrictedApis': {'base': base}, 'comments': {'base': base}}}
        CORE.save(self.repo / '.dune-hook.json', config)

        def snapshot():
            return {p: p.read_bytes() for p in self.repo.rglob('*') if p.is_file()}

        before = snapshot()
        for mode in CORE.MODES:
            code, out, err = self.dune('check', '--project', self.repo, '--mode', mode)
            self.assertEqual(code, 0 if mode == 'inventory' else 1, err)
            result = json.loads(out)['rules']
            self.assertEqual(result['restrictedApis']['violations'][0]['line'], 2)
            self.assertIn('comments', result)
        self.assertEqual(snapshot(), before)
        self.assertFalse(self.home.exists())
