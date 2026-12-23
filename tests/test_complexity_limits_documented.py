"""Duet D-01 (Stage 8A): the documented limits of the evaluator are the measured behavior, and the documentation says so.

Each test pins a behavior that docs/complexity.md ("Known limits and technical debt") describes; none of them changes the
evaluator. Where the behavior depends on the interpreter (8A-R3) both versions are asserted, never skipped.
"""
import inspect
import sys
import unittest
import warnings
from pathlib import Path

from test_analyzers import core

DOCUMENT = (Path(__file__).resolve().parents[1] / 'docs' / 'complexity.md').read_text(encoding='utf-8')


def cyclomatic(source):
    return {item['identity']: item['cyclomatic'] for item in core.function_metrics(source)['functions']}


def elifs(count):
    return 'def f(x):\n    if x == 0:\n        pass\n' + ''.join(f'    elif x == {n}:\n        pass\n' for n in range(1, count))


def stack_depth():
    return len(inspect.stack(0))


class CallerStack(unittest.TestCase):
    """8A-R1: whether a deep chain is measured depends on how much stack the caller has left."""

    def test_the_same_source_is_ok_from_a_shallow_caller_and_a_limit_from_a_lowered_recursion_limit(self):
        source = elifs(120)
        self.assertEqual(core.function_metrics(source)['status'], 'ok')
        original = sys.getrecursionlimit()
        try:
            sys.setrecursionlimit(stack_depth() + 80)
            lowered = core.function_metrics(source)
        finally:
            sys.setrecursionlimit(original)
        self.assertEqual((lowered['status'], lowered['functions']), ('limit', []))
        self.assertEqual(sys.getrecursionlimit(), original)
        self.assertEqual(core.function_metrics(source)['status'], 'ok')

    def test_a_shallow_source_is_not_affected_by_the_same_lowered_limit(self):
        original = sys.getrecursionlimit()
        try:
            sys.setrecursionlimit(stack_depth() + 80)
            result = core.function_metrics(elifs(3))
        finally:
            sys.setrecursionlimit(original)
        self.assertEqual(result['status'], 'ok')


class Warnings(unittest.TestCase):
    """8A-R2: SyntaxWarning is neither silenced nor captured, so warnings-as-errors changes the result."""
    SOURCE = 'def f():\n    return "\\d"\n'

    def test_default_filters_measure_the_source(self):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            result = core.function_metrics(self.SOURCE)
        self.assertEqual((result['status'], len(result['functions'])), ('ok', 1))

    def test_warnings_as_errors_turn_the_same_source_into_a_parse_error(self):
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            result = core.function_metrics(self.SOURCE)
        self.assertEqual((result['status'], result['functions']), ('parse-error', []))
        self.assertTrue(result['message'])

    def test_the_evaluator_does_not_install_a_warning_filter_of_its_own(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            core.function_metrics(self.SOURCE)
        # SyntaxWarning from Python 3.12, DeprecationWarning for an invalid escape sequence before it (found by the 3.11 CI run).
        self.assertTrue(any(issubclass(item.category, (SyntaxWarning, DeprecationWarning)) for item in caught))


class VersionSyntax(unittest.TestCase):
    """8A-R3: syntax newer than the interpreter is a parse error there and measured on newer ones."""
    NEWER = {'generic function (PEP 695)': 'def f[T](x: T) -> T:\n    return x\n', 'type statement (PEP 695)': 'type X = int\n',
             'same-quote nested f-string (PEP 701)': 'def f():\n    return f"{"a"}"\n'}

    def test_each_construct_has_the_status_of_its_interpreter(self):
        expected = 'ok' if sys.version_info >= (3, 12) else 'parse-error'
        for label, source in self.NEWER.items():
            with self.subTest(construct=label, python=sys.version_info[:2]):
                self.assertEqual(core.function_metrics(source)['status'], expected)

    def test_syntax_every_supported_version_accepts_is_ok(self):
        self.assertEqual(core.function_metrics('def f(x: int) -> int:\n    return x if x else 0\n')['status'], 'ok')


class NestedDefinitions(unittest.TestCase):
    """8A-R4: decision points in a nested definition's default values or decorators belong to nobody."""

    def test_default_values_of_a_nested_function_are_counted_for_neither_function(self):
        source = 'def f(a):\n    def g(x=(1 if a else 2), y=(a and 1)):\n        pass\n    return g\n'
        self.assertEqual(cyclomatic(source), {'f': 1, 'f.<locals>.g': 1})

    def test_decorators_of_a_nested_function_are_counted_for_neither_function(self):
        source = 'def f(a):\n    @d(1 if a else 2)\n    def g():\n        pass\n    return g\n'
        self.assertEqual(cyclomatic(source), {'f': 1, 'f.<locals>.g': 1})

    def test_a_lambda_default_is_an_expression_of_its_parent_and_is_counted(self):
        self.assertEqual(cyclomatic('def f(a):\n    h = lambda x=(1 if a else 2): x\n    return h\n'), {'f': 2})

    def test_decisions_in_the_body_of_the_nested_function_are_its_own(self):
        self.assertEqual(cyclomatic('def f(a):\n    def g(x):\n        return 1 if x else 2\n    return g\n'),
                         {'f': 1, 'f.<locals>.g': 2})


class Documentation(unittest.TestCase):
    def test_every_limit_is_named_in_the_documentation(self):
        self.assertIn('## Known limits and technical debt', DOCUMENT)
        for identifier in ('8A-R1', '8A-R2', '8A-R3', '8A-R4', 'G8', 'G9', 'G4', 'TC-01', '8A-T1'):
            with self.subTest(identifier=identifier):
                self.assertIn(identifier, DOCUMENT)

    def test_the_documentation_states_each_measured_behavior(self):
        text = ' '.join(DOCUMENT.split())
        for phrase in ("depends on the caller's stack", 'treats warnings as errors', 'PEP 695', 'PEP 701',
                       'counted for neither the parent nor the nested function', 'blocking for enabling the rule',
                       'returns `parse-error` on Python 3.11', '`DeprecationWarning` before Python 3.12'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_the_blocking_item_is_not_downgraded(self):
        text = ' '.join(DOCUMENT[DOCUMENT.index('## Known limits and technical debt'):DOCUMENT.index('## Not claimed')].split())
        item = text[text.index('**G4'):]
        self.assertTrue(item.startswith('**G4 (blocking for enabling the rule):**'))
        self.assertIn('must exist before any Complexity Hook Rule is enabled', item)

if __name__ == '__main__':
    unittest.main()
