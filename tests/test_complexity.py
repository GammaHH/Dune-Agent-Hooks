"""Stage 8A: the deterministic Python complexity evaluator (core.function_metrics / core.complexity_findings).

The evaluator is a pure function of source text: no project code runs, no Git, no files except the golden fixture,
whose sources are hand-written and whose expected values were derived by hand from the rules in docs/complexity.md.
Rule integration (adapter, approval proof, JavaScript) is a separate, conditional step and is not tested here.
"""
import json
import unittest
from pathlib import Path
from unittest import mock

from test_analyzers import core

GOLDEN = json.loads((Path(__file__).parent / 'golden' / 'complexity.json').read_text(encoding='utf-8'))['cases']
KEYS = ('identity', 'cyclomatic', 'nesting', 'length', 'parameters')


def measured(source):
    return {item['identity']: item for item in core.function_metrics(source)['functions']}


def branches(count):
    return 'def f(x):\n' + ''.join(f'    if x == {number}:\n        pass\n' for number in range(count))


class Golden(unittest.TestCase):
    def test_every_golden_case_matches_its_hand_derived_metrics(self):
        for case in GOLDEN:
            with self.subTest(case=case['name']):
                result = core.function_metrics(case['source'])
                self.assertEqual(result['status'], 'ok')
                self.assertEqual([{key: item[key] for key in KEYS} for item in result['functions']], case['functions'])

    def test_the_golden_file_covers_each_metric_and_construct(self):
        names = {case['name'] for case in GOLDEN}
        self.assertEqual(len(GOLDEN), 7)
        self.assertGreaterEqual(len(names), 7)
        sources = '\n'.join(case['source'] for case in GOLDEN)
        for construct in ('elif', 'else:', 'match ', 'async ', 'lambda', 'except', 'with ', '@dec', ' and ', '/,', '*,'):
            self.assertIn(construct, sources)


class Metrics(unittest.TestCase):
    def test_cyclomatic_counts_each_decision_and_nothing_else(self):
        for source, expected in [('def f():\n    pass\n', 1), ('def f(x):\n    return x if x else 0\n', 2),
                                 ('def f(x):\n    return x and 1 and 2\n', 3), ('def f(x):\n    assert x\n    with x:\n        pass\n', 1),
                                 ('def f(x):\n    while x:\n        pass\n    else:\n        pass\n', 2),
                                 ('def f(x):\n    for i in x:\n        pass\n    else:\n        pass\n', 2),
                                 ('def f(x):\n    try:\n        pass\n    except A:\n        pass\n    else:\n        pass\n    finally:\n        pass\n', 2),
                                 ('def f(x):\n    return [i for i in x for j in i if j if i]\n', 5),
                                 ('def f(x):\n    return {i: 1 for i in x}\n', 2),
                                 ('def f(x):\n    match x:\n        case _:\n            pass\n', 1),
                                 ('def f(x):\n    match x:\n        case y:\n            pass\n', 1),
                                 ('def f(x):\n    match x:\n        case _ if x:\n            pass\n', 2),
                                 ('def f(x):\n    match x:\n        case 1 | 2:\n            pass\n', 2)]:
            with self.subTest(source=source):
                self.assertEqual(measured(source)['f']['cyclomatic'], expected)

    def test_nesting_counts_control_structures_not_expressions_or_definitions(self):
        for source, expected in [('def f():\n    pass\n', 0), ('def f(x):\n    if x:\n        pass\n', 1),
                                 ('def f(x):\n    if x:\n        pass\n    elif x:\n        pass\n    elif x:\n        pass\n', 1),
                                 ('def f(x):\n    with x:\n        for i in x:\n            pass\n', 2),
                                 ('def f(x):\n    try:\n        pass\n    except A:\n        if x:\n            pass\n', 2),
                                 ('def f(x):\n    return [i for i in x if i]\n', 0),
                                 ('def f(x):\n    def g():\n        if x:\n            pass\n    return g\n', 0),
                                 ('def f(x):\n    class K:\n        if x:\n            pass\n', 0),
                                 ('def f(x):\n    match x:\n        case 1:\n            if x:\n                pass\n', 2),
                                 ('def f(x):\n    if x:\n        pass\n    else:\n        if x:\n            pass\n', 2)]:
            with self.subTest(source=source):
                self.assertEqual(measured(source)['f']['nesting'], expected)

    def test_length_is_physical_lines_from_the_def_line_to_the_last_line(self):
        self.assertEqual(measured('def f():\n    pass\n')['f']['length'], 2)
        self.assertEqual(measured('def f(): pass\n')['f']['length'], 1)
        self.assertEqual(measured('def f():\n    # a comment\n\n    pass\n')['f']['length'], 4)
        self.assertEqual(measured('@a\n@b\ndef f():\n    pass\n')['f']['length'], 2)

    def test_parameters_count_every_kind_once(self):
        for signature, expected in [('', 0), ('a', 1), ('self, a', 2), ('a, /, b', 2), ('*, a', 1), ('*args', 1),
                                    ('**kw', 1), ('a, b=1, /, c=2, *d, e, f=3, **g', 7)]:
            with self.subTest(signature=signature):
                self.assertEqual(measured(f'def f({signature}):\n    pass\n')['f']['parameters'], expected)

    def test_identity_is_lexical_and_never_a_line_number(self):
        source = 'class A:\n    def m(self):\n        def n():\n            pass\n    def m(self):\n        pass\ndef m():\n    pass\n'
        identities = [item['identity'] for item in core.function_metrics(source)['functions']]
        self.assertEqual(identities, ['A.m', 'A.m.<locals>.n', 'A.m#2', 'm'])
        shifted = core.function_metrics('# a\n\n# b\n' + source)
        self.assertEqual([item['identity'] for item in shifted['functions']], identities)
        self.assertEqual([item['line'] for item in shifted['functions']], [5, 6, 8, 10])
        self.assertEqual(['m', 'm#2', 'm#3'], [i['identity'] for i in core.function_metrics(
            'def m():\n    pass\nif x:\n    def m():\n        pass\nelse:\n    def m():\n        pass\n')['functions']])

    def test_the_metrics_do_not_depend_on_line_endings_or_unrelated_edits(self):
        source = 'def f(x):\n    if x:\n        return 1\n    return 0\n'
        self.assertEqual(core.function_metrics(source.replace('\n', '\r\n'))['functions'][0]['cyclomatic'], 2)
        self.assertEqual(core.function_metrics(source.encode())['functions'], core.function_metrics(source)['functions'])
        self.assertEqual(core.function_metrics(source)['functions'], core.function_metrics(source)['functions'])

    def test_unparsable_oversized_or_over_populated_sources_are_never_a_pass(self):
        for source in ('def f(:\n', 'x = "\0"\n', b'def f():\n\xff\n'):
            with self.subTest(source=source):
                result = core.function_metrics(source)
                self.assertEqual((result['status'], result['functions']), ('parse-error', []))
        with mock.patch.dict(core.COMPLEXITY_LIMITS, {'bytes': 10}):
            self.assertEqual(core.function_metrics('x = 1\n' * 5)['status'], 'limit')
            self.assertEqual(core.function_metrics('x = 1\n')['status'], 'ok')
        with mock.patch.dict(core.COMPLEXITY_LIMITS, {'functions': 2}):
            many = ''.join(f'def f{n}():\n    pass\n' for n in range(3))
            self.assertEqual(core.function_metrics(many)['status'], 'limit')
            self.assertEqual(core.function_metrics(many.rsplit('def', 1)[0])['status'], 'ok')
        self.assertEqual(core.function_metrics('x = ' + '(' * 400 + '1' + ')' * 400 + '\n')['status'], 'parse-error')


class Thresholds(unittest.TestCase):
    def test_a_value_equal_to_its_threshold_passes_one_more_fails(self):
        for count in (1, 3, 8):
            with self.subTest(count=count):
                current = core.function_metrics(branches(count))
                self.assertEqual(current['functions'][0]['cyclomatic'], count + 1)
                self.assertEqual(core.complexity_findings(current, None, {'cyclomatic': count + 1}), [])
                found = core.complexity_findings(current, None, {'cyclomatic': count})
                self.assertEqual([(hit['identity'], hit['metric'], hit['value'], hit['threshold']) for hit in found],
                                 [('f', 'cyclomatic', count + 1, count)])

    def test_each_metric_is_checked_only_when_named_and_reported_in_a_fixed_order(self):
        source = 'def f(a, b, c):\n    if a:\n        if b:\n            return c\n    return 0\n'
        current = core.function_metrics(source)
        self.assertEqual(core.complexity_findings(current, None, {'length': 99}), [])
        limits = {'parameters': 2, 'length': 4, 'nesting': 1, 'cyclomatic': 2}
        found = core.complexity_findings(current, None, limits)
        self.assertEqual([hit['metric'] for hit in found], ['cyclomatic', 'nesting', 'length', 'parameters'])
        self.assertEqual([hit['value'] for hit in found], [3, 2, 5, 3])
        for metric in limits:
            self.assertEqual([hit['metric'] for hit in core.complexity_findings(current, None, {metric: limits[metric]})], [metric])

    def test_there_are_no_implicit_thresholds(self):
        huge = core.function_metrics(branches(200))
        self.assertEqual(huge['functions'][0]['cyclomatic'], 201)
        for bad in (None, {}, [], 'x', {'cyclomatic': 0}, {'cyclomatic': -1}, {'cyclomatic': True}, {'cyclomatic': 1.0},
                    {'cyclomatic': '5'}, {'unknown': 3}, {'cyclomatic': 3, 'unknown': 3}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                core.complexity_findings(huge, None, bad)
        self.assertEqual(core.complexity_findings(huge, None, {'cyclomatic': 1})[0]['value'], 201)


class Ratchet(unittest.TestCase):
    LIMIT = {'cyclomatic': 3}

    def judge(self, base, current, ratchet=True):
        return [(hit['identity'], hit['value'], hit['base'])
                for hit in core.complexity_findings(core.function_metrics(current), None if base is None else core.function_metrics(base),
                                                    self.LIMIT, ratchet)]

    def test_without_the_ratchet_every_function_over_the_limit_is_reported(self):
        self.assertEqual(self.judge(branches(4), branches(4), ratchet=False), [('f', 5, None)])

    def test_an_existing_function_is_tolerated_while_it_is_no_worse_than_the_base(self):
        self.assertEqual(self.judge(branches(4), branches(4)), [])
        self.assertEqual(self.judge(branches(4), branches(3)), [])
        self.assertEqual(self.judge(branches(4), branches(5)), [('f', 6, 5)])

    def test_a_function_that_crosses_the_limit_or_is_new_is_reported(self):
        self.assertEqual(self.judge(branches(2), branches(4)), [('f', 5, 3)])
        self.assertEqual(self.judge('def g():\n    pass\n', branches(4)), [('f', 5, None)])
        self.assertEqual(self.judge(None, branches(4)), [('f', 5, None)])

    def test_moving_a_function_within_the_file_does_not_change_its_identity_but_renaming_it_does(self):
        moved = '# header\n\n' + branches(4)
        self.assertEqual(self.judge(branches(4), moved), [])
        self.assertEqual(self.judge(branches(4), branches(4).replace('def f', 'def renamed')), [('renamed', 5, None)])
        two = branches(4) + branches(4)
        self.assertEqual(self.judge(two, two), [])
        self.assertEqual(self.judge(branches(4), two), [('f#2', 5, None)])

    def test_a_base_that_cannot_be_measured_tolerates_nothing(self):
        for broken in ('def f(:\n', ''.join(f'def f{n}():\n    pass\n' for n in range(3))):
            with self.subTest(broken=broken[:12]), mock.patch.dict(core.COMPLEXITY_LIMITS, {'functions': 2}):
                base = core.function_metrics(broken)
                self.assertNotEqual(base['status'], 'ok')
                found = core.complexity_findings(core.function_metrics(branches(4)), base, self.LIMIT, True)
                self.assertEqual([(hit['identity'], hit['base']) for hit in found], [('f', None)])

    def test_the_ratchet_is_opt_in_and_never_changes_the_measured_values(self):
        current = core.function_metrics(branches(4))
        base = core.function_metrics(branches(4))
        self.assertEqual(len(core.complexity_findings(current, base, self.LIMIT)), 1)
        self.assertEqual(core.complexity_findings(current, base, self.LIMIT, True), [])
        self.assertEqual(current, core.function_metrics(branches(4)))


if __name__ == '__main__':
    unittest.main()
