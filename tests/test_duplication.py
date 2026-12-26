"""Stage 8B: the deterministic Type-1 (exact) structural duplication evaluator for Python.

Pure functions of source text (core.duplication_items / duplication_index / duplication_findings): no project code
runs, no Git, no files except the golden fixture whose expected items were derived by hand from docs/duplication.md.
Rule integration (adapter, approval proof, other languages) is a separate, conditional step and is not tested here.
"""
import json
import sys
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
        self.assertEqual(len(GOLDEN), 16)
        text = ' '.join(case['source'] for case in GOLDEN)
        for construct in ('#', '\n\n', '(\n', '0x10', '1_0', '; ', '"""', 'f"', "rf'", '\\\n', '{{', '{a:>{w}}'):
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


# ----------------------------------------------------------------------------------------------------------------
# Stage 8B independent review remediation (H-1, H-2, H-3, M-1, L-1) and independently designed fingerprint vectors.
# ----------------------------------------------------------------------------------------------------------------
import hashlib

CAP = core.DUPLICATION_LIMITS['bytes']
ENDINGS = {'LF': '\n', 'CRLF': '\r\n', 'CR': '\r'}


def with_ending(source, ending):
    return source.replace('\n', ENDINGS[ending])


def sized(size):
    """A valid source of exactly `size` UTF-8 bytes whose filler comment holds multi-byte characters."""
    tail = 'x = 1\n'
    filler = size - len(tail)
    multi = (filler - 3) // 2
    comment = '# ' + '\u00e9' * multi + 'a' * (filler - 3 - 2 * multi) + '\n'
    text = comment + tail
    assert len(text.encode('utf-8')) == size and len(text) < size, (len(text.encode('utf-8')), size)
    return text


def first_status(files, window=1, tokens=1):
    return core.duplication_index(files, window, tokens)['files']


class LineEndings(unittest.TestCase):
    """H-1: the kind of physical line ending never changes items, fingerprints or line ranges."""

    def test_every_golden_case_is_identical_under_lf_crlf_and_cr(self):
        for case in GOLDEN:
            for ending in ENDINGS:
                with self.subTest(case=case['name'], ending=ending):
                    result = core.duplication_items(with_ending(case['source'], ending))
                    self.assertEqual(result['status'], 'ok')
                    self.assertEqual([shape(item) for item in result['items']], case['items'])

    def test_fingerprints_and_physical_ranges_agree_for_every_window_size(self):
        source = 'a = 1\nb = """x\ny"""\nc = f(a,\n      b)\n'
        for window, tokens in ((1, 1), (2, 3), (3, 1)):
            reference = core.duplication_index({'f.py': source}, window, tokens)['groups']
            self.assertTrue(reference)
            for ending in ('CRLF', 'CR'):
                with self.subTest(window=window, ending=ending):
                    got = core.duplication_index({'f.py': with_ending(source, ending)}, window, tokens)['groups']
                    self.assertEqual(got, reference)
        ranges = sorted(place[1:3] for places in core.duplication_index({'f.py': with_ending(source, 'CR')}, 1, 1)['groups'].values() for place in places)
        self.assertEqual(ranges, [(1, 1), (2, 3), (4, 5)])

    def test_mixed_endings_in_one_file_equal_the_uniform_file(self):
        mixed = 'a = 1\r\nb = 2\nc = """x\ry"""\r\nd = 4\n'
        uniform = 'a = 1\nb = 2\nc = """x\ny"""\nd = 4\n'
        self.assertEqual(core.duplication_items(mixed)['items'], core.duplication_items(uniform)['items'])

    def test_literal_spelling_quotes_and_escapes_are_still_distinct(self):
        base = fingerprints('x = "a\\nb"\n', 1, 1)
        for name, source in {'single quotes': "x = 'a\\nb'\n", 'real newline': 'x = """a\nb"""\n', 'other escape': 'x = "a\\tb"\n',
                             'escape text of CR': 'x = "a\\rb"\n', 'raw prefix': 'x = r"a\\nb"\n'}.items():
            with self.subTest(source=name):
                self.assertNotEqual(fingerprints(source, 1, 1), base)
        self.assertNotEqual(fingerprints('x = "a\\r\\nb"\n', 1, 1), fingerprints('x = """a\nb"""\n', 1, 1))

    def test_a_byte_order_mark_and_an_encoding_cookie_do_not_change_the_items(self):
        plain = 'name = "caf\u00e9"\n'
        self.assertEqual(core.duplication_items(b'\xef\xbb\xbf' + plain.encode('utf-8'))['items'], core.duplication_items(plain)['items'])
        latin = b'# -*- coding: latin-1 -*-\nname = "caf\xe9"\n'
        self.assertEqual(core.duplication_items(latin)['items'][0]['tokens'], ('name', '=', '"caf\u00e9"'))


class Completeness(unittest.TestCase):
    """H-2: one byte count decides the size limit, and every outcome states what was and was not evaluated."""

    def test_the_limit_applies_to_the_actual_bytes_of_text_and_bytes_alike(self):
        for size, expected in ((CAP - 1, 'ok'), (CAP, 'ok'), (CAP + 1, 'limit'), (CAP + 2, 'limit')):
            text = sized(size)
            with self.subTest(size=size - CAP):
                self.assertEqual(first_status({'f.py': text}), {'f.py': expected})
                self.assertEqual(first_status({'f.py': text.encode('utf-8')}), {'f.py': expected})
        self.assertLessEqual(len(sized(CAP + 2)), CAP, 'the text has fewer characters than the limit but more bytes')

    def test_an_oversized_file_on_either_side_is_visible_and_never_a_pass(self):
        big, small = sized(CAP + 1), 'x = 1\n'
        on_base = {'side': 'base', 'file': 'b.py', 'status': 'limit'}
        on_current = {'side': 'current', 'file': 'c.py', 'status': 'limit'}
        for side, current, base, expected in (('base', {'c.py': small}, {'b.py': big}, [on_base]),
                                              ('current', {'c.py': big}, {'b.py': small}, [on_current]),
                                              ('both', {'c.py': big}, {'b.py': big}, [on_current, on_base])):
            with self.subTest(side=side):
                result = judge(base, current)
                self.assertEqual((result['status'], result['complete'], result['findings']), ('incomplete', False, []))
                self.assertEqual(result['incomplete'], expected)
                self.assertEqual((result['files'], result['baseFiles']),
                                 ({'c.py': 'limit' if side != 'base' else 'ok'}, {'b.py': 'limit' if side != 'current' else 'ok'}))

    def test_both_sides_keep_their_own_statuses(self):
        result = judge({'a.py': BLOCK, 'oversize.py': sized(CAP + 1), 'bad.py': 'x = (\n'}, {'a.py': BLOCK, 'b.py': BLOCK, 'worse.py': "x = 'open\n"})
        self.assertEqual(result['files'], {'a.py': 'ok', 'b.py': 'ok', 'worse.py': 'parse-error'})
        self.assertEqual(result['baseFiles'], {'a.py': 'ok', 'bad.py': 'parse-error', 'oversize.py': 'limit'})
        self.assertEqual([(i['side'], i['file'], i['status']) for i in result['incomplete']],
                         [('current', 'worse.py', 'parse-error'), ('base', 'bad.py', 'parse-error'), ('base', 'oversize.py', 'limit')])
        self.assertEqual((result['status'], result['complete']), ('incomplete', False))
        self.assertEqual(places(result), [('b.py', 1, 5, 2, 1)], 'evaluated files still produce their findings')

    def test_ok_means_complete_and_nothing_else_does(self):
        clean = judge({'a.py': BLOCK}, {'a.py': BLOCK, 'b.py': BLOCK})
        self.assertEqual((clean['status'], clean['complete'], clean['incomplete']), ('ok', True, []))
        for current, base in (({'a.py': 'x = (\n'}, {}), ({}, {'a.py': 'x = (\n'}), ({'a.py': sized(CAP + 1)}, {})):
            result = judge(base, current)
            self.assertFalse(result['complete'])
            self.assertNotEqual(result['status'], 'ok')
        with mock.patch.dict(core.DUPLICATION_LIMITS, {'files': 1}):
            result = judge({}, {'a.py': BLOCK, 'b.py': BLOCK})
            self.assertEqual((result['status'], result['complete'], result['findings'], result['regions']), ('limit', False, [], []))

    def test_text_that_is_not_encodable_is_a_parse_error_not_a_crash(self):
        self.assertEqual(first_status({'f.py': 'x = "\ud800"\n'}), {'f.py': 'parse-error'})
        self.assertEqual(core.duplication_items('x = "\ud800"\n')['status'], 'parse-error')

    def test_a_change_that_only_differs_in_text_or_bytes_is_not_a_change(self):
        both = {'a.py': BLOCK, 'b.py': BLOCK}
        self.assertEqual(judge({k: v.encode() for k, v in both.items()}, both)['findings'], [])


class LexicalErrors(unittest.TestCase):
    """H-3: malformed lexical input is never clean on any supported Python; grammar validity is not claimed."""

    MALFORMED = {
        'unterminated single-quote string': "x = 'unterminated\n",
        'unterminated double-quote string': 'x = "unterminated\n',
        'unterminated triple-quote string': 'x = """open\n',
        'unterminated bracket': 'x = (1,\n',
        'dangling continuation': 'x = 1 \\\n',
        'inconsistent dedent': 'if x:\n    a\n  b\n',
        'stray dollar sign': 'x = $\n',
        'stray question mark': 'x = 1 ? 2\n',
        'character that is not an operator or letter': 'x = 1 \u00a3 2\n',
        'NUL byte': 'x = "a\0b"\n',
        'invalid UTF-8': b'x = "\xff"\n',
        'unknown encoding cookie': b'# coding: no-such-encoding\nx = 1\n',
    }
    GRAMMAR_ONLY = {'missing right-hand side': 'x =\n', 'else without if': 'else:\n    pass\n', 'return outside a function': 'return 1\n'}

    def test_every_malformed_source_is_a_parse_error_with_no_items(self):
        for name, source in self.MALFORMED.items():
            with self.subTest(source=name):
                result = core.duplication_items(source)
                self.assertEqual((result['status'], result['items']), ('parse-error', []))
                self.assertTrue(result['message'])
                self.assertEqual(first_status({'f.py': source}), {'f.py': 'parse-error'})

    def test_a_malformed_base_gives_no_tolerance_and_a_malformed_current_stays_visibly_incomplete(self):
        for name, source in self.MALFORMED.items():
            if isinstance(source, bytes):
                continue
            with self.subTest(source=name):
                as_base = judge({'a.py': BLOCK + source}, {'a.py': BLOCK, 'b.py': BLOCK})
                self.assertEqual(places(as_base), [('a.py', 1, 5, 2, 0), ('b.py', 1, 5, 2, 0)])
                self.assertEqual(as_base['baseFiles'], {'a.py': 'parse-error'})
                self.assertEqual((as_base['status'], as_base['complete']), ('incomplete', False))
                as_current = judge({'a.py': BLOCK}, {'a.py': BLOCK, 'b.py': BLOCK, 'bad.py': source})
                self.assertEqual(as_current['files']['bad.py'], 'parse-error')
                self.assertEqual((as_current['status'], as_current['complete']), ('incomplete', False))

    def test_the_contract_is_lexical_not_grammatical(self):
        for name, source in self.GRAMMAR_ONLY.items():
            with self.subTest(source=name):
                self.assertEqual(core.duplication_items(source)['status'], 'ok')
        with self.assertRaises(SyntaxError):
            compile(self.GRAMMAR_ONLY['missing right-hand side'], 'f.py', 'exec')

    def test_valid_source_next_to_the_malformed_cases_stays_clean(self):
        for source in ("x = 'closed'\n", 'x = f"{a}"\n', 'x = 1 \\\n    + 2\n', 'if x:\n    a\nelse:\n    b\n', 'x = "\\0"\n', '\ufeffx = 1\n'):
            with self.subTest(source=source):
                self.assertEqual(core.duplication_items(source)['status'], 'ok')


class FormattedStrings(unittest.TestCase):
    """M-1: a formatted string is one literal token with its source text, identically on Python 3.11 and 3.12."""

    def test_the_fingerprint_of_a_formatted_assignment_is_a_hand_written_vector(self):
        canonical = '[["x","=","f\\"{n+1}\\""]]'
        self.assertEqual(fingerprints('x = f"{n+1}"\n', 1, 1), [hashlib.sha256(canonical.encode('utf-8')).hexdigest()])
        self.assertEqual(fingerprints('x=f"{n+1}"\n', 1, 1), fingerprints('x = f"{n+1}"\n', 1, 1))

    def test_expression_spacing_is_a_literal_distinction_on_every_version(self):
        self.assertNotEqual(fingerprints('x=f"{n+1}"\n', 1, 1), fingerprints('x=f"{n + 1}"\n', 1, 1))
        self.assertNotEqual(fingerprints('x = f"{a}"\n', 1, 1), fingerprints("x = f'{a}'\n", 1, 1))
        self.assertNotEqual(fingerprints('x = f"{a}"\n', 1, 1), fingerprints('x = f"{b}"\n', 1, 1))
        self.assertNotEqual(fingerprints('x = f"{a}"\n', 1, 1), fingerprints('x = F"{a}"\n', 1, 1))
        self.assertNotEqual(fingerprints('x = f"{a}"\n', 1, 1), fingerprints('x = "{a}"\n', 1, 1))

    def test_an_assignment_of_a_formatted_string_has_three_tokens_whatever_the_version(self):
        for source in ('x = f"{n+1}"\n', 'x = f"{n + 1}"\n', 'x = f"{a:>{w}}"\n', 'x = f"""a\n{n}\n"""\n'):
            with self.subTest(source=source):
                self.assertEqual(len(core.duplication_index({'f.py': source}, 1, 3)['groups']), 1)
                self.assertEqual(core.duplication_index({'f.py': source}, 1, 4)['groups'], {})

    def test_the_token_minimum_treats_every_spacing_of_an_assignment_alike(self):
        for source in ('x=f"{n+1}"\n', 'x=f"{n + 1}"\n', "x = f'{n+1}'\n"):
            for tokens, windows in ((3, 1), (4, 0), (5, 0)):
                with self.subTest(source=source, tokens=tokens):
                    index = core.duplication_index({'f.py': source}, 1, tokens)
                    self.assertEqual(sum(len(places_) for places_ in index['groups'].values()), windows)

    def test_nested_formatted_strings_with_different_quotes_are_one_literal_on_every_version(self):
        items = core.duplication_items("x = f\"{f'{a}'}\"\n")['items']
        self.assertEqual(list(items[0]['tokens']), ['x', '=', "f\"{f'{a}'}\""])

    def test_same_quote_nesting_is_a_python_3_12_syntax_and_is_not_part_of_the_common_contract(self):
        tokens = list(core.duplication_items('x = f"{f"{a}"}"\n')['items'][0]['tokens'])
        if sys.version_info >= (3, 12):
            self.assertEqual(tokens, ['x', '=', 'f"{f"{a}"}"'])
        else:
            self.assertNotEqual(tokens, ['x', '=', 'f"{f"{a}"}"'], 'before 3.12 this is not one literal: documented, not supported')
    def test_formatted_strings_inside_other_syntax_keep_their_place_and_count(self):
        source = "print(f\"{a}\" \"b\", f'{c}')\n"
        self.assertEqual(len(core.duplication_index({'f.py': source}, 1, 7)['groups']), 1)
        self.assertEqual(core.duplication_index({'f.py': source}, 1, 8)['groups'], {})

    def test_a_formatted_string_is_never_silently_excluded(self):
        with_literal, without = 'x = f"{a}"\ny = 1\n', 'x = f"{a}"\ny = 2\n'
        self.assertNotEqual(fingerprints(with_literal, 2, 1), fingerprints(without, 2, 1))
        self.assertEqual(core.duplication_items('x = f"{a}"\n')['items'][0]['tokens'][2], 'f"{a}"')

    def test_the_same_formatted_block_in_two_files_is_a_duplicate(self):
        block = 'name = f"{first} {last}"\nprint(f"{name:>10}")\n'
        result = judge({'a.py': block}, {'a.py': block, 'b.py': block}, window=2, tokens=1)
        self.assertEqual(places(result), [('b.py', 1, 2, 2, 1)])


class HandWrittenFingerprints(unittest.TestCase):
    """E2: the fingerprint is the SHA-256 of a canonical JSON text written out by hand here, not computed by the code."""

    def single(self, source, window=1, tokens=1):
        groups = core.duplication_index({'f.py': source}, window, tokens)['groups']
        self.assertEqual(len(groups), 1)
        return next(iter(groups))

    def digest(self, canonical):
        return hashlib.sha256(canonical.encode('utf-8')).hexdigest()

    def test_canonical_json_has_no_spaces(self):
        self.assertEqual(self.single('x = 1\n'), self.digest('[["x","=","1"]]'))
        self.assertEqual(self.single('x = 1\ny = 2\n', 2), self.digest('[["x","=","1"],["y","=","2"]]'))

    def test_non_ascii_text_is_kept_and_not_escaped(self):
        self.assertEqual(self.single('s = "\u00e9"\n'), self.digest('[["s","=","\\"\u00e9\\""]]'))
        self.assertNotEqual(self.single('s = "\u00e9"\n'), self.digest('[["s","=","\\"\\u00e9\\""]]'))

    def test_quotes_and_backslashes_are_json_escaped(self):
        self.assertEqual(self.single('s = "\\t"\n'), self.digest('[["s","=","\\"\\\\t\\""]]'))

    def test_block_structure_is_part_of_the_vector(self):
        self.assertEqual(self.single('if x:\n    pass\n', 2), self.digest('[["if","x",":"],["\\u0000INDENT"],["pass"]]'))
        self.assertEqual(self.single('if x:\n    a\n    b\nc\n', 4),
                         self.digest('[["if","x",":"],["\\u0000INDENT"],["a"],["b"],["\\u0000DEDENT"],["c"]]'))

    def test_markers_around_a_window_are_not_part_of_it(self):
        groups = core.duplication_index({'f.py': 'if x:\n    a\nb\n'}, 1, 1)['groups']
        self.assertIn(self.digest('[["a"]]'), groups)
        self.assertIn(self.digest('[["b"]]'), groups)


class OverlapsAndRegions(unittest.TestCase):
    """L-1 and the window arithmetic: findings keep their own counts; a region only groups overlapping ranges."""

    def test_adjacent_ranges_are_separate_regions(self):
        two = 'x = 1\ny = 2\n'
        result = judge({}, {'a.py': two, 'b.py': two}, window=1, tokens=1)
        self.assertEqual([(r['file'], r['line'], r['end']) for r in result['regions']],
                         [('a.py', 1, 1), ('a.py', 2, 2), ('b.py', 1, 1), ('b.py', 2, 2)])
        self.assertEqual(len(result['findings']), 4)

    def test_ranges_that_share_a_line_are_one_region(self):
        three = 'a = 1\nb = 2\nc = 3\n'
        result = judge({}, {'a.py': three, 'b.py': three}, window=2, tokens=1)
        self.assertEqual([(r['file'], r['line'], r['end'], r['windows']) for r in result['regions']], [('a.py', 1, 3, 2), ('b.py', 1, 3, 2)])

    def test_the_first_window_of_a_file_is_always_indexed(self):
        groups = core.duplication_index({'f.py': 'a = 1\nb = 2\nc = 3\n'}, 2, 1)['groups']
        self.assertEqual(sorted(place[1:3] for places_ in groups.values() for place in places_), [(1, 2), (2, 3)])
        self.assertEqual(sum(len(p) for p in core.duplication_index({'f.py': 'a = 1\nb = 2\n'}, 2, 1)['groups'].values()), 1)

    def test_structure_markers_are_never_counted_as_source_tokens(self):
        source = 'if x:\n    a\n'
        self.assertEqual(sum(len(p) for p in core.duplication_index({'f.py': source}, 2, 4)['groups'].values()), 1)
        self.assertEqual(core.duplication_index({'f.py': source}, 2, 5)['groups'], {})

    def test_a_region_names_its_aggregate_values_and_keeps_every_window_count(self):
        base = {f'o{n}.py': 'a = 1\nb = 2\n' for n in (1, 2, 3)}
        current = {**base, 'n.py': 'a = 1\nb = 2\nc = 3\n', 'p.py': 'b = 2\nc = 3\n'}
        result = judge(base, current, window=2, tokens=1)
        mine = [r for r in result['regions'] if r['file'] == 'n.py']
        self.assertEqual(len(mine), 1)
        region = mine[0]
        self.assertEqual(sorted((m['current'], m['base']) for m in region['members']), [(2, 0), (4, 3)])
        self.assertEqual((region['windows'], region['maxCurrent'], region['minBase']), (2, 4, 0))
        self.assertNotIn((region['maxCurrent'], region['minBase']), [(m['current'], m['base']) for m in region['members']],
                         'the aggregate pair is not any one fingerprint\'s counts')
        self.assertFalse({'current', 'base'} & set(region))
        self.assertEqual(sorted((h['file'], h['current'], h['base']) for h in result['findings'] if h['file'] == 'n.py'), [('n.py', 2, 0), ('n.py', 4, 3)])
        self.assertEqual(len(result['findings']), 3)

class TrueLimits(unittest.TestCase):
    """H-2: the documented limits at their real values, never patched. Empty files and one-token lines keep it cheap."""

    def test_the_documented_limits_are_the_real_constants(self):
        self.assertEqual(core.DUPLICATION_LIMITS, {'files': 2000, 'bytes': 1 << 20, 'windows': 500000})

    def test_two_thousand_files_are_indexed_and_two_thousand_and_one_are_a_limit(self):
        for count, status in ((2000, 'ok'), (2001, 'limit')):
            with self.subTest(files=count):
                index = core.duplication_index({f'f{number}.py': '' for number in range(count)}, 1, 1)
                self.assertEqual(index['status'], status)
                self.assertEqual(len(index['files']), count if status == 'ok' else 0)
        many, few = {f'f{number}.py': '' for number in range(2001)}, {'a.py': BLOCK}
        for side, current, base, sides in (('current', many, few, ['current']), ('base', few, many, ['base']),
                                           ('both', many, many, ['current', 'base'])):
            with self.subTest(limited=side):
                result = judge(base, current)
                self.assertEqual((result['status'], result['complete'], result['findings'], result['regions']), ('limit', False, [], []))
                self.assertEqual([(item['side'], item['file'], item['status']) for item in result['incomplete']], [(s, None, 'limit') for s in sides])
                self.assertTrue(all(result['message'].count(f'{s}: more than 2000 files') == 1 for s in sides), result['message'])

    def test_five_hundred_thousand_qualifying_windows_are_indexed_and_one_more_is_a_limit(self):
        at, over = 'x\n' * 500000, 'x\n' * 500001
        self.assertLessEqual(len(over), CAP)
        index = core.duplication_index({'f.py': at}, 1, 1)
        self.assertEqual((index['status'], sum(len(places) for places in index['groups'].values())), ('ok', 500000))
        index = core.duplication_index({'f.py': over}, 1, 1)
        self.assertEqual((index['status'], index['groups']), ('limit', {}))
        for side, current, base in (('current', {'f.py': over}, {}), ('base', {'a.py': 'y = 1\n'}, {'f.py': over})):
            with self.subTest(limited=side):
                result = judge(base, current, window=1, tokens=1)
                self.assertEqual((result['status'], result['complete'], result['findings']), ('limit', False, []))
                self.assertEqual([(item['side'], item['file']) for item in result['incomplete']], [(side, None)])

    def test_windows_below_the_token_minimum_do_not_count_toward_the_limit(self):
        self.assertEqual(core.duplication_index({'f.py': 'x\n' * 500001}, 1, 2)['status'], 'ok')

    def test_the_byte_boundary_holds_for_ascii_and_multibyte_text_and_bytes_on_both_sides(self):
        ascii_text = lambda size: 'x = 1\n' + '#' * (size - 6 - 1) + '\n'
        for label, make in (('ascii', ascii_text), ('multibyte', sized)):
            for delta, status in ((-1, 'ok'), (0, 'ok'), (1, 'limit')):
                text = make(CAP + delta)
                self.assertEqual(len(text.encode('utf-8')), CAP + delta)
                for form, value in (('str', text), ('bytes', text.encode('utf-8'))):
                    with self.subTest(content=label, delta=delta, form=form):
                        self.assertEqual(first_status({'f.py': value}), {'f.py': status})
                        result = judge({'f.py': value}, {'g.py': BLOCK})
                        self.assertEqual(result['baseFiles'], {'f.py': status})
                        result = judge({'g.py': BLOCK}, {'f.py': value})
                        self.assertEqual(result['files'], {'f.py': status})
                        self.assertEqual(result['complete'], status == 'ok')


class Purity(unittest.TestCase):
    """The evaluator is a pure function of its input: it never runs the source and never touches files or processes."""

    FUNCTIONS = ('source_bytes', 'source_lines', 'source_between', 'malformed_token', 'duplication_items',
                 'duplication_parameters', 'duplication_index', 'duplication_findings')
    FORBIDDEN = {'eval', 'exec', 'compile', 'open', '__import__', 'input', 'system', 'popen', 'Popen', 'run', 'call',
                 'check_call', 'check_output', 'read_text', 'read_bytes', 'write_text', 'write_bytes', 'urlopen', 'socket',
                 'import_module', 'getattr', 'setattr'}

    def test_no_function_of_the_evaluator_calls_anything_that_executes_or_does_io(self):
        import ast
        tree = ast.parse((Path(core.__file__)).read_text(encoding='utf-8'))
        found = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in self.FUNCTIONS}
        self.assertEqual(sorted(found), sorted(self.FUNCTIONS))
        for name, function in found.items():
            for node in ast.walk(function):
                if isinstance(node, ast.Call):
                    callee = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, 'id', '')
                    with self.subTest(function=name, line=node.lineno):
                        self.assertNotIn(callee, self.FORBIDDEN)

    def test_hostile_looking_source_is_only_read_as_text_and_every_sentinel_stays_silent(self):
        import builtins
        import io
        import os
        import subprocess
        import tempfile

        def tripped(name):
            def sentinel(*args, **kwargs):
                raise AssertionError(f'the evaluator called {name}')
            return sentinel
        hostile = ("import os\nos.system('echo ran')\n__import__('subprocess').Popen(['x'])\nexec('boom')\neval('1')\n"
                   "open('f', 'w').write('x')\nx = f\"{__import__('os').getcwd()}\"\nprint(compile('1', 'f', 'eval'))\n")
        targets = [(builtins, 'eval'), (builtins, 'exec'), (builtins, 'compile'), (builtins, 'open'), (io, 'open'),
                   (os, 'system'), (os, 'popen'), (os, 'execv'), (subprocess, 'Popen'), (subprocess, 'run'),
                   (tempfile, 'mkdtemp'), (Path, 'open'), (Path, 'read_text'), (Path, 'read_bytes')]
        patches = [mock.patch.object(owner, name, tripped(f'{getattr(owner, "__name__", owner)}.{name}')) for owner, name in targets]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        result = judge({'a.py': hostile}, {'a.py': hostile, 'b.py': hostile}, window=3, tokens=1)
        self.assertEqual(result['status'], 'ok')
        self.assertTrue(result['findings'])


class NetCountCharacterization(unittest.TestCase):
    """E3: the baseline is a corpus-wide net count per fingerprint, not a tracked identity per copy. These cases pin the
    candidate contract, including the case it cannot tell apart; a stronger guarantee needs a decision first."""

    def test_a_moved_copy_and_a_removal_plus_a_new_copy_of_equal_multiplicity_look_the_same(self):
        base = {'a.py': BLOCK, 'b.py': BLOCK}
        moved = judge(base, {'a.py': 'y = 1\n', 'b.py': BLOCK, 'c.py': BLOCK})
        self.assertEqual((moved['status'], moved['findings']), ('ok', []), 'net count unchanged: not reported')
        self.assertEqual(judge(base, {'a.py': 'y = 1\n', 'b.py': 'y = 2\n', 'c.py': BLOCK})['findings'], [], 'fewer copies: never')
        added = judge(base, {'a.py': BLOCK, 'b.py': BLOCK, 'c.py': BLOCK})
        self.assertEqual(sorted(places(added)), [('c.py', 1, 5, 3, 2)], 'one more than the base: the changed file is reported')

    def test_a_second_copy_in_the_same_file_or_another_file_and_a_third_copy_are_findings(self):
        self.assertEqual(places(judge({'a.py': BLOCK}, {'a.py': BLOCK + BLOCK})), [('a.py', 1, 5, 2, 1), ('a.py', 6, 10, 2, 1)])
        self.assertEqual(places(judge({'a.py': BLOCK}, {'a.py': BLOCK, 'b.py': BLOCK})), [('b.py', 1, 5, 2, 1)])
        both = {'a.py': BLOCK, 'b.py': BLOCK}
        self.assertEqual(places(judge(both, {**both, 'c.py': BLOCK})), [('c.py', 1, 5, 3, 2)])

    def test_an_existing_duplicate_an_unchanged_corpus_and_a_comment_edit_are_not_findings(self):
        both = {'a.py': BLOCK, 'b.py': BLOCK}
        self.assertEqual(judge(both, both)['findings'], [])
        self.assertEqual(judge(both, {**both, 'b.py': BLOCK + '# edit\n'})['findings'], [])
        self.assertEqual(judge(both, {'a.py': BLOCK, 'b.py': BLOCK.replace('total', 'sum')})['findings'], [])

    def test_a_malformed_base_file_tolerates_nothing_and_the_result_stays_incomplete(self):
        result = judge({'a.py': 'x = (\n', 'b.py': BLOCK}, {'a.py': 'x = (\n', 'b.py': BLOCK, 'c.py': BLOCK})
        self.assertEqual(places(result), [('c.py', 1, 5, 2, 1)])
        self.assertEqual((result['status'], result['complete']), ('incomplete', False))


if __name__ == '__main__':
    unittest.main()
