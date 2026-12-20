"""Stage 8A final integration: the evaluator's real limits, determinism, isolation and its evaluator-only status.

Complements tests/test_complexity.py (metrics, thresholds, ratchet) without changing it. Every source here is generated or
a few lines long; nothing reads a project file, runs project code or uses Git. `core` is the repository's own Core.
"""
import ast
import copy
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from test_analyzers import core

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = json.loads((Path(__file__).parent / 'golden' / 'complexity.json').read_text(encoding='utf-8'))['cases']
THRESHOLDS = {'cyclomatic': 2, 'nesting': 1, 'length': 4, 'parameters': 2}
EVALUATOR = {'decision_points', 'nesting_blocks', 'nesting_depth', 'function_record', 'function_metrics',
             'complexity_thresholds', 'complexity_findings'}


class RealLimits(unittest.TestCase):
    """The limits of the shipped Core, not a patched stand-in: exactly at the limit passes, one over is a limit status."""

    def test_the_documented_limits_are_the_shipped_limits(self):
        self.assertEqual(core.COMPLEXITY_LIMITS, {'bytes': 1 << 20, 'functions': 5000})
        text = (ROOT / 'docs' / 'complexity.md').read_text(encoding='utf-8')
        self.assertIn('over 1 MiB', text)
        self.assertIn('more than 5,000 functions', text)

    def test_a_source_of_exactly_the_byte_limit_is_measured_and_one_byte_more_is_a_limit(self):
        limit = core.COMPLEXITY_LIMITS['bytes']
        exact = b'#' * (limit - 1) + b'\n'
        self.assertEqual(len(exact), limit)
        self.assertEqual(core.function_metrics(exact), {'status': 'ok', 'functions': []})
        over = core.function_metrics(exact + b'\n')
        self.assertEqual(over['status'], 'limit')
        self.assertEqual(over['functions'], [])

    def test_the_byte_limit_counts_utf8_bytes_of_bytes_input_not_characters(self):
        limit = core.COMPLEXITY_LIMITS['bytes']
        two_bytes = '\u00e9'.encode('utf-8')
        body = b'#' + two_bytes * ((limit - 2) // 2) + b'\n'
        self.assertEqual(len(body), limit)
        self.assertLess(len(body.decode('utf-8')), limit)
        self.assertEqual(core.function_metrics(body)['status'], 'ok')
        self.assertEqual(core.function_metrics(body + b'#')['status'], 'limit')

    def test_exactly_the_function_limit_is_measured_and_one_more_is_a_limit(self):
        limit = core.COMPLEXITY_LIMITS['functions']
        source = ''.join(f'def f{number}(): pass\n' for number in range(limit))
        result = core.function_metrics(source)
        self.assertEqual((result['status'], len(result['functions'])), ('ok', limit))
        over = core.function_metrics(source + 'def one_more(): pass\n')
        self.assertEqual((over['status'], over['functions']), ('limit', []))

    def test_an_unmeasurable_source_has_no_functions_and_a_status_the_caller_must_read(self):
        # The evaluator reports `limit` and `parse-error` as data: no function is invented and nothing reads as `ok`.
        # (docs/complexity.md: an integration must turn these into blocking findings; that integration is not built.)
        over = core.function_metrics(b'#' * core.COMPLEXITY_LIMITS['bytes'] + b'\n')
        for label, result in {'limit': over, 'parse-error': core.function_metrics(b'def (:\n'),
                              'nul': core.function_metrics(b'def f():\n    pass\n\x00'),
                              'deep': core.function_metrics('x = ' + '(' * 400 + '1' + ')' * 400 + '\n')}.items():
            with self.subTest(case=label):
                self.assertIn(result['status'], ('limit', 'parse-error'))
                self.assertEqual(result['functions'], [])
                self.assertTrue(result['message'])
                self.assertEqual(core.complexity_findings(result, None, {'cyclomatic': 1}), [])

class DeepSources(unittest.TestCase):
    """A source the evaluator cannot walk is a `limit` result, never an exception and never a pass (found in this closure:
    an `elif` chain of about a thousand branches raised RecursionError out of nesting_depth)."""

    @staticmethod
    def elifs(count):
        return 'def f(x):\n    if x == 0:\n        pass\n' + ''.join(f'    elif x == {n}:\n        pass\n' for n in range(1, count))

    def test_a_moderate_elif_chain_is_measured_as_one_nesting_level(self):
        result = core.function_metrics(self.elifs(200))
        self.assertEqual(result['status'], 'ok')
        self.assertEqual([(item['cyclomatic'], item['nesting']) for item in result['functions']], [(201, 1)])

    def test_an_elif_chain_too_deep_to_walk_is_a_limit_not_an_exception(self):
        for count in (1000, 2000, 5000):
            with self.subTest(branches=count):
                try:
                    result = core.function_metrics(self.elifs(count))
                except RecursionError as error:
                    self.fail(f'the evaluator raised instead of reporting a limit: {error}')
                self.assertIn(result['status'], ('ok', 'limit'))
                if result['status'] == 'limit':
                    self.assertEqual(result['functions'], [])
                    self.assertTrue(result['message'])
        self.assertEqual(core.function_metrics(self.elifs(2000))['status'], 'limit')

    def test_the_documentation_names_the_measurement_limit(self):
        text = (ROOT / 'docs' / 'complexity.md').read_text(encoding='utf-8')
        self.assertIn('parse or to measure', text)

    def test_the_recursion_limit_of_the_caller_is_restored_and_not_changed_by_the_evaluator(self):
        before = sys.getrecursionlimit()
        core.function_metrics(self.elifs(2000))
        self.assertEqual(sys.getrecursionlimit(), before)


class Determinism(unittest.TestCase):
    PROGRAM = ('import json, sys; sys.path.insert(0, sys.argv[1]); from dune_hooks import core; '
               'cases = json.loads(sys.stdin.read()); out = []\n'
               'for source in cases:\n'
               '    result = core.function_metrics(source); out.append(result)\n'
               '    out.append(core.complexity_findings(result, result, ' + repr(THRESHOLDS) + ', False))\n'
               '    out.append(core.complexity_findings(result, result, ' + repr(THRESHOLDS) + ', True))\n'
               'print(json.dumps(out, sort_keys=True))')

    def run_with_seed(self, seed):
        environment = {**os.environ, 'PYTHONHASHSEED': seed, 'PYTHONDONTWRITEBYTECODE': '1'}
        done = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', self.PROGRAM, str(ROOT / 'src')],
                              input=json.dumps([case['source'] for case in GOLDEN]), capture_output=True, text=True,
                              encoding='utf-8', env=environment, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_the_output_does_not_depend_on_hash_seed_or_process(self):
        outputs = {seed: self.run_with_seed(seed) for seed in ('0', '1', '12345', 'random')}
        self.assertEqual(len(set(outputs.values())), 1, 'metrics or findings differ between processes')
        self.assertGreater(len(next(iter(outputs.values()))), 1000)

    def test_repeated_calls_return_equal_but_independent_results(self):
        for case in GOLDEN:
            with self.subTest(case=case['name']):
                first, second = core.function_metrics(case['source']), core.function_metrics(case['source'])
                self.assertEqual(first, second)
                self.assertIsNot(first['functions'], second['functions'])
                first['functions'].clear()
                self.assertEqual(core.function_metrics(case['source']), second)

    def test_findings_are_ordered_by_line_then_metric_whatever_the_function_order(self):
        source = ('def b(a, b, c):\n    if a:\n        if b:\n            pass\n'
                  'def a(a, b, c):\n    if a:\n        if b:\n            pass\n')
        result = core.function_metrics(source)
        shuffled = {'status': 'ok', 'functions': list(reversed(result['functions']))}
        forward = core.complexity_findings(result, None, THRESHOLDS)
        self.assertEqual(forward, core.complexity_findings(shuffled, None, THRESHOLDS))
        keys = [(hit['line'], core.COMPLEXITY_METRICS.index(hit['metric'])) for hit in forward]
        self.assertEqual(keys, sorted(keys))
        self.assertGreaterEqual(len(forward), 4)


class Isolation(unittest.TestCase):
    def test_one_sources_metrics_never_depend_on_other_sources_measured_before_or_between(self):
        sources = [case['source'] for case in GOLDEN]
        alone = [core.function_metrics(source) for source in sources]
        for order in (list(range(len(sources))), list(reversed(range(len(sources))))):
            measured = {index: core.function_metrics(sources[index]) for index in order}
            self.assertEqual([measured[index] for index in range(len(sources))], alone)

    def test_the_comparison_never_changes_its_inputs(self):
        base = core.function_metrics('def f(x):\n    if x:\n        pass\n')
        current = core.function_metrics('def f(x):\n    if x:\n        pass\n    if x > 1:\n        pass\n')
        thresholds = {'cyclomatic': 1}
        before = copy.deepcopy((base, current, thresholds))
        core.complexity_findings(current, base, thresholds, True)
        core.complexity_findings(current, None, thresholds, False)
        self.assertEqual((base, current, thresholds), before)

    def test_the_measurement_runs_no_project_code_and_reads_no_file(self):
        # Importing, calling and defining are never executed: the measured source only has to parse.
        marker = ROOT / '.dune-never-created-by-the-evaluator'
        source = (f"import os\nopen({str(marker)!r}, 'w')\nraise SystemExit(7)\n"
                  "def f():\n    __import__('os').remove(__file__)\n")
        self.assertEqual(core.function_metrics(source)['status'], 'ok')
        self.assertFalse(marker.exists())

    def test_invalid_thresholds_are_refused_before_anything_is_compared(self):
        current = core.function_metrics('def f(): pass\n')
        for bad in ({}, {'cyclomatic': 0}, {'cyclomatic': True}, {'cyclomatic': 1.0}, {'unknown': 1}, {'cyclomatic': '1'}, None, []):
            with self.subTest(thresholds=bad), self.assertRaises(ValueError):
                core.complexity_findings(current, None, bad)


class EvaluatorOnly(unittest.TestCase):
    """Stage 8A is not an enabled governance rule: nothing selects, approves or runs it."""

    def test_it_is_not_in_the_rule_catalog_the_analyzers_or_the_adapter_validation(self):
        self.assertNotIn('complexity', core.RULES)
        self.assertNotIn('complexity', core.ANALYZERS)
        for name in ('complexity', 'functionComplexity', 'complexityBudget'):
            with self.subTest(rule=name), self.assertRaises(ValueError):
                core.validate_rules({name: {'thresholds': {'cyclomatic': 5}}})

    def test_no_hook_check_or_approval_path_calls_the_evaluator(self):
        tree = ast.parse((ROOT / 'src' / 'dune_hooks' / 'core.py').read_text(encoding='utf-8'))
        users = set()
        for top in tree.body:
            owner = getattr(top, 'name', None)
            for node in ast.walk(top):
                used = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
                if used in EVALUATOR and owner not in EVALUATOR:
                    users.add((owner, used))
        self.assertEqual(users, set(), 'code outside the evaluator references it; the integration is a separate decision')
        for module in ('cli.py', 'proposals.py', 'lifecycle.py'):
            text = (ROOT / 'src' / 'dune_hooks' / module).read_text(encoding='utf-8')
            for name in EVALUATOR:
                with self.subTest(module=module, name=name):
                    self.assertNotIn(name, text)

    def test_the_documentation_states_what_is_not_claimed(self):
        text = (ROOT / 'docs' / 'complexity.md').read_text(encoding='utf-8')
        self.assertIn('evaluator only', text.lower().replace('evaluator-only', 'evaluator only'))
        self.assertIn('## Not claimed', text)
        for phrase in ('CONDITIONAL', 'approval contract', 'JavaScript'):
            self.assertIn(phrase, text)

    def test_the_approval_proof_of_an_adapter_does_not_mention_it(self):
        text = (ROOT / 'src' / 'dune_hooks' / 'core.py').read_text(encoding='utf-8')
        start = text.index('def adapter_snapshot(root):')
        end = text.index('def adapter(root):')
        self.assertNotIn('omplexity', text[start:end])


if __name__ == '__main__':
    unittest.main()
