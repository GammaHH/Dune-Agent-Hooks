"""PR 12 review cases. Source snippets are parsed, never executed."""
import ast
import json
import unittest

from support import CORE
from test_dune_cli import Dune
from test_universal import Project


AMBIGUOUS = 'if False:\n    eval = str\nresult = eval("1+2")\n'


class Bindings(unittest.TestCase):
    def inspect(self, source):
        visitor = CORE.RestrictedCalls()
        visitor.visit(ast.parse(source))
        return tuple(sorted((line, api) for line, _, _, api in group)
                     for group in (visitor.calls, visitor.advisories))

    def test_cleanup(self):
        source = ('try:\n    raise ValueError()\nexcept ValueError as eval:\n    pass\n'
                  'result = eval("1+2")\n')
        self.assertEqual(CORE.restricted_calls(source.encode()), [(5, 9, 5, 'eval')])
        self.assertEqual(self.inspect('eval = str\n' + source), ([(6, 'eval')], []))

    def test_type_order(self):
        source = ('try:\n    raise ValueError()\nexcept eval("ValueError") as eval:\n'
                  '    result = "caught"\n    eval(123)\n')
        self.assertEqual(CORE.restricted_calls(source.encode()), [(3, 7, 3, 'eval')])

    def test_class_comprehensions(self):
        for expression in ('[eval("1+2") for _ in (0,)]', '{eval(s) for _ in seq}',
                           '{k: eval(s) for k in seq}', '(eval(s) for _ in seq)'):
            with self.subTest(expression=expression):
                source = 'class Example:\n    eval = str\n    result = ' + expression
                self.assertEqual(CORE.restricted_calls(source.encode()), [(3, 17 if expression.startswith('{k:') else 14, 3, 'eval')])

    def test_capture(self):
        source = 'match str:\n    case eval:\n        result = eval(123)\n'
        self.assertEqual(CORE.restricted_calls(source.encode()), [])
        self.assertEqual(self.inspect(source + 'eval(123)\n'), ([], []))

    def test_conditional(self):
        self.assertEqual(self.inspect(AMBIGUOUS), ([], [(3, 'eval')]))
        self.assertEqual(self.inspect('if cond:\n    eval = str\nelse:\n    eval = int\neval(x)'), ([], []))
        self.assertEqual(self.inspect('if cond:\n    pass\nelse:\n    pass\neval(x)'), ([(5, 'eval')], []))

    def test_function_cleanup(self):
        source = ('def run():\n    try: raise ValueError()\n    except ValueError as exec: pass\n'
                  '    exec(x)\nexec(x)')
        self.assertEqual(self.inspect(source), ([(5, 'exec')], []))
        self.assertEqual(self.inspect(source.replace('    try:', '    global exec\n    try:')),
                         ([(5, 'exec'), (6, 'exec')], []))

    def test_class_cleanup(self):
        self.assertEqual(self.inspect('class C:\n    try: raise ValueError()\n'
                                      '    except ValueError as eval: pass\n    eval(x)'), ([(4, 'eval')], []))
        self.assertEqual(self.inspect('eval = str\nclass C:\n    try: raise ValueError()\n'
                                      '    except ValueError as eval: pass\n    eval(x)'), ([], []))

    def test_first_iterable(self):
        source = ('class C:\n    eval = str\n    a = [eval(x) for x in eval(seq) if eval(x)]\n'
                  '    b = [x for x in seq for y in eval(x)]\n'
                  '    c = [eval(x) for eval in seq]\n')
        self.assertEqual(self.inspect(source), ([(3, 'eval'), (3, 'eval'), (4, 'eval')], []))
        self.assertEqual(self.inspect('class C:\n    a = [eval(x) for eval in eval(seq)]'), ([(2, 'eval')], []))

    def test_capture_paths(self):
        source = ('match obj:\n    case {"x": [eval, *exec], **builtins} if eval(x):\n'
                  '        exec(x); builtins.eval(x)\n    case _:\n        eval(x)\neval(x)')
        # A failed guard may leave captures bound for the next case.
        self.assertEqual(self.inspect(source), ([], [(5, 'eval'), (6, 'eval')]))
        self.assertEqual(self.inspect(source.replace(' if eval(x)', '')), ([(5, 'eval')], [(6, 'eval')]))
        self.assertEqual(self.inspect('match x:\n    case [eval]: pass\neval(x)'), ([], [(3, 'eval')]))

    def test_alias_paths(self):
        source = ('if x:\n    from builtins import eval as f\nelse:\n    from builtins import exec as f\n'
                  'f(x)\nif y: import builtins as b\nb.exec(x)\nf = str\nf(x)')
        self.assertEqual(self.inspect(source), ([], [(5, 'eval'), (5, 'exec'), (7, 'exec')]))

    def test_zero_iterations(self):
        self.assertEqual(self.inspect('for eval in items:\n    eval(x)\neval(x)'), ([], [(3, 'eval')]))
        self.assertEqual(self.inspect('while ready:\n    exec = str\nexec(x)'), ([], [(3, 'exec')]))

    def test_short_circuit(self):
        for expr in ('flag and (eval := str)', '(eval := str) if flag else None'):
            self.assertEqual(self.inspect(expr + '\neval(x)'), ([], [(2, 'eval')]))

    def test_handler_alternatives(self):
        self.assertEqual(self.inspect('eval = str\ntry: task()\nexcept Error as eval: pass\neval(x)'),
                         ([], [(4, 'eval')]))
        self.assertEqual(self.inspect('try: task()\nexcept Error as eval: pass\nexcept eval(x): pass'),
                         ([(3, 'eval')], []))


class Advisory(Project):
    def test_stop(self):
        self.put('candidate.py', AMBIGUOUS)
        self.configure({'restrictedApis': {'base': self.base}})
        response = self.stop()
        self.assertEqual(set(response), {'systemMessage'})
        self.assertIn('candidate.py:3: restrictedApis:', response['systemMessage'])
        self.assertEqual(self.stop(stop_hook_active=True), response)
        self.put('other.py', 'exec(x)\n')
        mixed = self.stop()
        self.assertEqual(mixed['decision'], 'block')
        self.assertIn('exec()', mixed['reason'])
        self.assertNotIn('eval()', mixed['reason'])
        self.assertIn('eval()', mixed['systemMessage'])
        stopped = self.stop(stop_hook_active=True)
        self.assertFalse(stopped['continue'])
        self.assertIn('eval()', stopped['systemMessage'])
        self.assertNotIn('eval()', stopped['stopReason'])

    def test_mixed_alias_selection(self):
        self.put('candidate.py', 'if flag:\n    from builtins import eval as f\n'
                                 'else:\n    from builtins import exec as f\nf(x)\n')
        self.configure({'restrictedApis': {'base': self.base, 'apis': ['exec']}})
        response = self.stop()
        self.assertEqual(set(response), {'systemMessage'})
        self.assertIn('exec()', response['systemMessage'])
        self.assertNotIn('eval()', response['systemMessage'])

    def test_selection_and_baseline(self):
        self.put('candidate.py', AMBIGUOUS)
        self.commit()
        base = self.git('rev-parse', 'HEAD').stdout.strip()
        self.configure({'restrictedApis': {'base': base}})
        self.put('candidate.py', 'x = 1\n' + AMBIGUOUS)
        self.assertEqual(self.stop(), {})
        self.put('candidate.py', 'result = eval("1+2")\n')
        self.assertEqual(self.stop()['decision'], 'block')
        self.put('candidate.py', AMBIGUOUS + 'eval(x)\n')
        for options in ({'apis': ['exec']}, {'exclude': ['candidate.py']}):
            self.configure({'restrictedApis': {'base': base, **options}})
            self.assertEqual(self.stop(), {})


class Modes(Dune):
    def test_snapshots(self):
        config = {'schemaVersion': 1, 'rules': {'restrictedApis': {'base': self.git('rev-parse', 'HEAD')}}}
        CORE.save(self.repo / '.dune-hook.json', config)
        self.write('src/app.py', AMBIGUOUS)
        self.git('add', 'src/app.py')
        self.write('src/app.py', 'exec(x)\n')
        before = {p: p.read_bytes() for p in self.repo.rglob('*') if p.is_file()}
        for mode in CORE.MODES:
            code, out, err = self.dune('check', '--project', self.repo, '--mode', mode)
            self.assertEqual(code, int(mode == 'normal'), err)
            result = json.loads(out)['rules']['restrictedApis']
            self.assertEqual(len(result['violations']), int(mode != 'staged'))
            self.assertIn('advisories', result)
            self.assertEqual([a['line'] for a in result['advisories']], [3] if mode == 'staged' else [])
        self.assertEqual(before, {p: p.read_bytes() for p in self.repo.rglob('*') if p.is_file()})
        self.assertFalse(self.home.exists())
