"""Stage 8B: the deterministic Type-1 (exact) structural duplication evaluator for Python.

Pure functions of source text (core.duplication_items / duplication_index / duplication_findings): no project code
runs, no Git, no files except the golden fixture whose expected items were derived by hand from docs/duplication.md.
Rule integration (adapter, approval proof, other languages) is a separate, conditional step and is not tested here.
"""
import json
import unittest
from pathlib import Path
from unittest import mock

from test_analyzers import core

GOLDEN = json.loads((Path(__file__).parent / 'golden' / 'duplication.json').read_text(encoding='utf-8'))['cases']

# Five logical lines and 21 tokens: def(6) total=0(3) for(5) total+=(5) return(2).
BLOCK = 'def compute(values):\n    total = 0\n    for value in values:\n        total += value * 2\n    return total\n'
WINDOW, TOKENS = 5, 21


def shape(item):
    if item['structure']:
        return item['tokens'][0].strip('\0')
    return {'tokens': list(item['tokens']), 'start': item['start'], 'end': item['end']}


def fingerprints(source, window=WINDOW, tokens=TOKENS):
    return sorted(core.duplication_index({'f.py': source}, window, tokens)['groups'])


def judge(base, current, window=WINDOW, tokens=TOKENS):
    return core.duplication_findings(current, base, window, tokens)


def places(result):
    return [(hit['file'], hit['line'], hit['end'], hit['current'], hit['base']) for hit in result['findings']]


class Golden(unittest.TestCase):
    def test_every_golden_case_matches_its_hand_derived_items(self):
        for case in GOLDEN:
            with self.subTest(case=case['name']):
                result = core.duplication_items(case['source'])
                self.assertEqual(result['status'], 'ok')
                self.assertEqual([shape(item) for item in result['items']], case['items'])

    def test_the_golden_file_covers_the_normalization_rules(self):
        self.assertEqual(len(GOLDEN), 5)
        text = ' '.join(case['source'] for case in GOLDEN)
        for construct in ('#', '\n\n', '(\n', '0x10', '1_0', '; '):
            self.assertIn(construct, text)


class Normalization(unittest.TestCase):
    def test_formatting_comments_and_indent_width_do_not_change_the_fingerprint(self):
        reformatted = ('# header\ndef compute(\n    values\n):   # tail\n\n  total=0\n\n  for value in values :\n'
                       '    total +=value*2   # twice\n  return   total\n')
        self.assertEqual(fingerprints(reformatted), fingerprints(BLOCK))
        self.assertEqual(len(fingerprints(BLOCK)), 1)
        self.assertEqual(fingerprints(BLOCK.replace('\n', '\r\n')), fingerprints(BLOCK))
        self.assertEqual(fingerprints(BLOCK.encode('utf-8')), fingerprints(BLOCK))
        nested = fingerprints('class K:\n' + ''.join('    ' + line + '\n' for line in BLOCK.splitlines()))
        self.assertIn(fingerprints(BLOCK)[0], nested, 'the same block one level deeper keeps its relative structure')
        self.assertEqual(len(nested), 2)

    def test_identifiers_literals_operators_and_statement_order_are_kept(self):
        variants = {
            'identifier': BLOCK.replace('total', 'result'),
            'literal': BLOCK.replace('* 2', '* 3'),
            'literal-spelling': BLOCK.replace('= 0', '= 0.0'),
            'operator': BLOCK.replace('+=', '-='),
            'operand-order': BLOCK.replace('value * 2', '2 * value'),
            'statement-order': BLOCK.replace('    total = 0\n    for value in values:\n        total += value * 2\n',
                                             '    for value in values:\n        total += value * 2\n    total = 0\n'),
            'block-structure': BLOCK.replace('        total += value * 2\n    return total\n', '    total += value * 2\n    return total\n'),
            'extra-statement': BLOCK.replace('    return total\n', '    total += 1\n    return total\n'),
        }
        self.assertEqual(len(fingerprints(BLOCK)), 1)
        for name, source in variants.items():
            with self.subTest(variant=name):
                got = core.duplication_index({'f.py': source}, WINDOW, 1)['groups']
                self.assertTrue(got)
                self.assertFalse(set(got) & set(core.duplication_index({'f.py': BLOCK}, WINDOW, 1)['groups']))

    def test_string_quotes_are_literal_text_and_not_normalized(self):
        a, b = 'x = "a"\ny = f(x)\n', "x = 'a'\ny = f(x)\n"
        self.assertNotEqual(fingerprints(a, 2, 1), fingerprints(b, 2, 1))

    def test_unparsable_source_is_reported_and_never_equal_to_a_clean_one(self):
        for source in ('x = (1,\n', 'if x:\n    a\n  b\n', b'\xff\xfe\x00bad = "', 'x = """open\n'):
            with self.subTest(source=source):
                self.assertEqual(core.duplication_items(source), {'status': 'parse-error', 'message': mock.ANY, 'items': []})


class Windows(unittest.TestCase):
    def count(self, window, tokens):
        return sum(len(places) for places in core.duplication_index({'f.py': BLOCK}, window, tokens)['groups'].values())

    def test_window_counts_logical_lines_and_the_minimum_is_inclusive(self):
        self.assertEqual([self.count(window, 1) for window in (1, 2, 4, 5, 6)], [5, 4, 2, 1, 0])
        self.assertEqual((self.count(5, 21), self.count(5, 22)), (1, 0))
        self.assertEqual((self.count(1, 6), self.count(1, 7)), (1, 0))

    def test_occurrence_ranges_cover_the_physical_lines_of_the_window(self):
        shifted = '# a\n\n' + BLOCK
        group = next(iter(core.duplication_index({'f.py': shifted}, 5, 1)['groups'].values()))
        self.assertEqual([(name, first, last) for name, first, last, _ in group], [('f.py', 3, 7)])

    def test_parameters_are_explicit_integers_of_one_or_more(self):
        for bad in ((0, 1), (1, 0), (-1, 5), (5, -1), (True, 5), (5, True), (2.0, 5), (5, 2.0), ('5', 5), (None, 5)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                core.duplication_index({}, *bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                core.duplication_findings({}, {}, *bad)
        self.assertEqual(core.duplication_parameters(1, 1), (1, 1))


class NewDuplication(unittest.TestCase):
    def test_a_copy_added_in_a_changed_file_is_new(self):
        result = judge({'a.py': BLOCK}, {'a.py': BLOCK, 'b.py': BLOCK})
        self.assertEqual((result['status'], places(result)), ('ok', [('b.py', 1, 5, 2, 1)]))
        self.assertEqual(len(result['regions']), 1)

    def test_a_block_that_occurs_once_is_never_a_duplicate(self):
        self.assertEqual(judge({}, {'a.py': BLOCK})['findings'], [])
        self.assertEqual(judge({'a.py': 'x = 1\n'}, {'a.py': BLOCK})['findings'], [])

    def test_a_duplicate_that_already_existed_is_baseline_and_moves_do_not_change_counts(self):
        both = {'a.py': BLOCK, 'b.py': BLOCK}
        self.assertEqual(judge(both, both)['findings'], [])
        self.assertEqual(judge(both, {'a.py': '# touched\n' + BLOCK, 'b.py': BLOCK + '\n# x\n'})['findings'], [])
        self.assertEqual(judge(both, {'a.py': BLOCK, 'c.py': BLOCK})['findings'], [])
        self.assertEqual(judge(both, {'a.py': BLOCK, 'b.py': BLOCK.replace('total', 'result')})['findings'], [])

    def test_one_more_occurrence_than_the_base_is_new_whatever_file_it_is_in(self):
        both = {'a.py': BLOCK, 'b.py': BLOCK}
        result = judge(both, {**both, 'c.py': BLOCK})
        self.assertEqual(places(result), [('c.py', 1, 5, 3, 2)])
        inside = judge(both, {'a.py': BLOCK + '\n' + BLOCK, 'b.py': BLOCK})
        self.assertEqual(places(inside), [('a.py', 1, 5, 3, 2), ('a.py', 7, 11, 3, 2)])

    def test_a_new_file_that_repeats_itself_reports_every_occurrence(self):
        result = judge({}, {'n.py': BLOCK + '\n' + BLOCK})
        self.assertEqual(places(result), [('n.py', 1, 5, 2, 0), ('n.py', 7, 11, 2, 0)])

    def test_unchanged_files_never_carry_findings(self):
        result = judge({'a.py': BLOCK}, {'a.py': BLOCK, 'b.py': BLOCK, 'c.py': 'x = 1\n'})
        self.assertEqual({hit['file'] for hit in result['findings']}, {'b.py'})

    def test_removing_a_copy_is_never_a_finding(self):
        self.assertEqual(judge({'a.py': BLOCK, 'b.py': BLOCK}, {'a.py': BLOCK})['findings'], [])

    def test_overlapping_windows_merge_into_one_region(self):
        result = judge({'a.py': BLOCK}, {'a.py': BLOCK, 'b.py': BLOCK}, window=2, tokens=1)
        self.assertEqual(len(result['findings']), 4)
        self.assertEqual([(r['file'], r['line'], r['end'], r['windows']) for r in result['regions']], [('b.py', 1, 5, 4)])

    def test_a_base_file_that_cannot_be_indexed_tolerates_nothing(self):
        base = {'a.py': BLOCK + 'x = (\n'}
        self.assertEqual(core.duplication_index(base, WINDOW, TOKENS)['files'], {'a.py': 'parse-error'})
        result = judge(base, {'a.py': BLOCK, 'b.py': BLOCK})
        self.assertEqual(places(result), [('a.py', 1, 5, 2, 0), ('b.py', 1, 5, 2, 0)])

    def test_a_current_file_that_cannot_be_indexed_is_reported_not_passed(self):
        result = judge({'a.py': BLOCK}, {'a.py': BLOCK, 'b.py': BLOCK, 'bad.py': 'x = (\n'})
        self.assertEqual(result['files'], {'a.py': 'ok', 'b.py': 'ok', 'bad.py': 'parse-error'})
        self.assertEqual(places(result), [('b.py', 1, 5, 2, 1)])

    def test_the_result_does_not_depend_on_input_order(self):
        current = {'z.py': BLOCK, 'a.py': BLOCK, 'm.py': BLOCK + '\n' + BLOCK}
        base = {'a.py': BLOCK}
        forward, backward = judge(base, current), judge(dict(reversed(list(base.items()))), dict(reversed(list(current.items()))))
        self.assertEqual(forward, backward)
        self.assertEqual(forward, judge(base, current))


class Limits(unittest.TestCase):
    def test_too_many_files_or_windows_is_a_limit_never_a_pass(self):
        with mock.patch.dict(core.DUPLICATION_LIMITS, {'files': 1}):
            result = judge({}, {'a.py': BLOCK, 'b.py': BLOCK})
            self.assertEqual((result['status'], result['findings']), ('limit', []))
            self.assertEqual(judge({}, {'a.py': BLOCK})['status'], 'ok')
        with mock.patch.dict(core.DUPLICATION_LIMITS, {'windows': 1}):
            self.assertEqual(judge({}, {'a.py': BLOCK + '\n' + BLOCK})['status'], 'limit')
            self.assertEqual(judge({}, {'a.py': BLOCK})['status'], 'ok')

    def test_an_oversized_file_is_a_limit_for_that_file_only(self):
        with mock.patch.dict(core.DUPLICATION_LIMITS, {'bytes': len(BLOCK)}):
            result = core.duplication_index({'big.py': BLOCK + 'x = 1\n', 'ok.py': BLOCK}, WINDOW, TOKENS)
            self.assertEqual(result['files'], {'big.py': 'limit', 'ok.py': 'ok'})
            self.assertEqual(len(result['groups']), 1)

    def test_a_limit_in_the_base_is_reported_even_when_the_current_corpus_is_small(self):
        with mock.patch.dict(core.DUPLICATION_LIMITS, {'files': 1}):
            result = judge({'a.py': BLOCK, 'b.py': BLOCK}, {'a.py': BLOCK})
            self.assertEqual(result['status'], 'limit')


if __name__ == '__main__':
    unittest.main()
