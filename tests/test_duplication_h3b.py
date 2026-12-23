"""H3-B source-boundary evidence on the actual executing interpreter."""
import ast
import hashlib
import io
import itertools
import json
import sys
import tokenize
import unittest
from unittest import mock

from test_analyzers import core

NAMES = ('℘1', 'a·1', 'cafe\u03011', '℘1e2', '℘1j', '℘1_2', 'a·١')


def canonical(tokens):
    return json.dumps([tokens], ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def observation(source):
    try:
        ast.parse(source)
        parser = True
    except (SyntaxError, ValueError):
        parser = False
    raw = list(tokenize.generate_tokens(io.StringIO(source).readline))
    logical = list(core.lexical_tokens(iter(raw)))
    items = core.duplication_items(source)
    return {'source': source, 'parserAccepts': parser,
            'raw': [(tokenize.tok_name[t.type], t.string, t.start, t.end) for t in raw],
            'lexical': [(tokenize.tok_name[t.type], t.string, t.start, t.end) for t in logical],
            'items': items,
            'threshold3': core.duplication_findings({'a.py': source, 'b.py': source}, {}, 1, 3),
            'threshold4': core.duplication_findings({'a.py': source, 'b.py': source}, {}, 1, 4)}


class DigitBoundary(unittest.TestCase):
    def test_legacy_fragments_on_every_runtime(self):
        # Explicit unit stream supplements, and never replaces, real-interpreter evidence.
        for fragment, kind, expected in (
            ('1', tokenize.NUMBER, ('℘1',)),
            ('١', tokenize.OP, ('℘١',)),
            ('1e+2', tokenize.NUMBER, ('℘1e', '+', '2')),
        ):
            source = '℘' + fragment
            tokens = [tokenize.TokenInfo(tokenize.ERRORTOKEN, '℘', (1, 0), (1, 1), source),
                      tokenize.TokenInfo(kind, fragment, (1, 1), (1, len(source)), source)]
            result = list(core.lexical_tokens(iter(tokens)))
            self.assertEqual(tuple(t.string for t in result), expected)
            for token in result:
                self.assertEqual(source[token.start[1]:token.end[1]], token.string)

    def test_identifier_sequence_and_span(self):
        for name in NAMES:
            with self.subTest(name=name):
                source = name + ' = 1\n'
                ast.parse(source)
                tokens = list(core.lexical_tokens(tokenize.generate_tokens(io.StringIO(source).readline)))
                first = tokens[0]
                self.assertEqual((first.type, first.string, first.start, first.end),
                                 (tokenize.NAME, name, (1, 0), (1, len(name))))
                self.assertEqual(core.duplication_items(source)['items'][0]['tokens'], (name, '=', '1'))

    def test_threshold_and_canonical(self):
        for name in NAMES:
            source = name + ' = 1\n'
            expected = hashlib.sha256(canonical([name, '=', '1'])).hexdigest()
            for threshold, count in ((3, 2), (4, 0)):
                result = core.duplication_findings({'a.py': source, 'b.py': source}, {}, 1, threshold)
                self.assertTrue(result['complete'])
                self.assertEqual(result['status'], 'ok')
                self.assertEqual(len(result['findings']), count)
                if count:
                    self.assertEqual({v['fingerprint'] for v in result['findings']}, {expected})

    def test_overlong_number_boundary(self):
        for source, expected in (
            ('℘1e+2\n', ('℘1e', '+', '2')),
            ('℘1e-2\n', ('℘1e', '-', '2')),
            ('a·1.2\n', ('a·1', '.2')),
            ('℘1.e2\n', ('℘1', '.', 'e2')),
            ('℘1e+2j\n', ('℘1e', '+', '2j')),
        ):
            result = core.duplication_items(source)
            self.assertEqual(result['status'], 'ok')
            self.assertEqual(result['items'][0]['tokens'], expected)
            tokens = list(core.lexical_tokens(tokenize.generate_tokens(io.StringIO(source).readline)))
            for token in tokens:
                if token.type not in (tokenize.ENDMARKER, tokenize.NEWLINE):
                    self.assertEqual(source[token.start[1]:token.end[1]], token.string)

    def test_numeric_reconstruction_matrix(self):
        literals = ('2', '2.3', '2.3j', '2e3', '2e-3j', '0xFF', '0b101', '0o71',
                    '2_3.4', '2_3', '2j', '2.', '2.e3')
        for stem, marker, sign, number in itertools.product(('℘', 'a·', 'a\u0301', '℮'),
                                                            ('1e', '2E'), '+-', literals):
            name = stem + marker
            expected = (name, sign, number)
            fp = hashlib.sha256(canonical(expected)).hexdigest()
            for gap in ('', ' '):
                source = gap.join(expected) + '\n'
                with self.subTest(source=source):
                    result = observation(source)
                    offset = len(name) + len(gap)
                    start = offset + 1 + len(gap)
                    self.assertEqual(result['lexical'][:-2], [
                        ('NAME', name, (1, 0), (1, len(name))),
                        ('OP', sign, (1, offset), (1, offset + 1)),
                        ('NUMBER', number, (1, start), (1, start + len(number)))])
                    self.assertEqual(result['items']['status'], 'ok')
                    self.assertEqual([i['tokens'] for i in result['items']['items']], [expected])
                    for key, count in (('threshold3', 2), ('threshold4', 0)):
                        self.assertTrue(result[key]['complete'])
                        self.assertEqual(result[key]['status'], 'ok')
                        self.assertEqual([f['fingerprint'] for f in result[key]['findings']], [fp] * count)

    def test_legacy_numeric_region(self):
        # Replay the 3.11 split on both runtimes, including a gap and a closing delimiter.
        for gap in ('', ' '):
            line = '(℘1e+2' + gap + '.3)\n'
            raw = []
            pos = 0
            for kind, text in ((tokenize.OP, '('), (tokenize.ERRORTOKEN, '℘'), (tokenize.NUMBER, '1e+2'),
                               (tokenize.NUMBER, '.3'), (tokenize.OP, ')')):
                pos = line.index(text, pos)
                raw.append(tokenize.TokenInfo(kind, text, (2, pos), (2, pos + len(text)), line))
                pos += len(text)
            result = list(core.lexical_tokens(iter(raw)))
            numbers = ['2', '.3'] if gap else ['2.3']
            self.assertEqual([t.string for t in result], ['(', '℘1e', '+', *numbers, ')'])
            for t in result:
                self.assertEqual((t.start[0], t.end[0], t.line), (2, 2, line))
                self.assertEqual(line[t.start[1]:t.end[1]], t.string)

    def test_numeric_region_barriers(self):
        source = "(℘1e+2.3,℮2E-0xFF,'2.3')# .4\n℘1e+2 .3\n℘1e+2'foo'\n"
        self.assertEqual([i['tokens'] for i in core.duplication_items(source)['items']], [
            ('(', '℘1e', '+', '2.3', ',', '℮2E', '-', '0xFF', ',', "'2.3'", ')'),
            ('℘1e', '+', '2', '.3'), ('℘1e', '+', '2', "'foo'")])
        for other in ('℘1e-2.3', '℘1e+2.30', '℘1e+2 .3'):
            result = core.duplication_findings({'a.py': '℘1e+2.3\n', 'b.py': other + '\n'}, {}, 1, 3)
            self.assertTrue(result['complete'])
            self.assertEqual(result['findings'], [])
        for source in ('℘1e+2.3$', '℘1e+2☃', '℘1e+2.3"'):
            self.assertEqual(core.duplication_items(source)['status'], 'parse-error')
            self.assertFalse(core.duplication_findings({'a.py': source}, {}, 1, 3)['complete'])

    def test_numbers_and_whitespace(self):
        source = '℘ 1\na·b ١\n1e+2 1j 1_2 .2 1.2 + - * /\n'
        result = core.duplication_items(source)
        self.assertEqual(result['status'], 'parse-error')
        for source, expected in (
            ('℘ 1\n', ('℘', '1')),
            ('a·b 12\n', ('a·b', '12')),
            ('1e+2 1j 1_2 .2 1.2 + - * /\n', ('1e+2', '1j', '1_2', '.2', '1.2', '+', '-', '*', '/')),
        ):
            result = core.duplication_items(source)
            self.assertEqual(result['status'], 'ok')
            self.assertEqual(result['items'][0]['tokens'], expected)

    def test_literals_and_spelling(self):
        for prefix in ('', 'b', 'r', 'f'):
            source = prefix + '"℘1e+2"\n'
            self.assertEqual(core.duplication_items(source)['items'][0]['tokens'], (source.strip(),))
        for first, second in (('café1', 'cafe\u03011'), ('K1', 'K1')):
            a = core.duplication_items(first + '=1\n')['items'][0]['tokens']
            b = core.duplication_items(second + '=1\n')['items'][0]['tokens']
            self.assertNotEqual(hashlib.sha256(canonical(a)).hexdigest(), hashlib.sha256(canonical(b)).hexdigest())

    def test_illegal_and_incomplete(self):
        for source in ('a$1=1', 'a×1=1', '\u03011=1', 'a\u00a01=1', 'a\ufeff1=1', "'unterminated"):
            self.assertEqual(core.duplication_items(source)['status'], 'parse-error', source)
            result = core.duplication_findings({'a.py': source}, {}, 1, 1)
            self.assertFalse(result['complete'])
        self.assertEqual(core.duplication_items('x =\n')['status'], 'ok')
        with mock.patch.dict(core.DUPLICATION_LIMITS, bytes=1):
            result = core.duplication_findings({'a.py': '℘1=1\n'}, {}, 1, 1)
            self.assertFalse(result['complete'])


if __name__ == '__main__':
    cases = [observation(name + ' = 1\n') for name in NAMES]
    cases += [observation('℘1e+2\n')]
    print(json.dumps({'python': sys.version, 'coreSha256': hashlib.sha256(
        core.Path(core.__file__).read_bytes()).hexdigest(), 'cases': cases}, ensure_ascii=False, indent=2))
