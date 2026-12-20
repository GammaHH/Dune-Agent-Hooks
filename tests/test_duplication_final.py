"""Stage 8B final targeted remediation (dot, REQUEST_CHANGES on 9efa10f): H-1 encoding with universal newlines, H-3 Unicode identifiers.

Oracle: Python's own parser (`ast.parse`) decides whether a source is valid; the evaluator must accept exactly what it accepts for
the cases below (it stays lexical-only and claims nothing about validity beyond "tokenizes cleanly"). dot's original inputs are
not in the evidence available to this work; the cases are built from the two defect classes dot reported and checked against the
parser, they are not guesses at dot's bytes.

The Python 3.11 tokenizer cuts an identifier at every character that is not alphanumeric (a combining mark, the middle dot, ...)
and reports it as an ERRORTOKEN; 3.12 tokenizes identifiers whole. `legacy_tokens` rebuilds the 3.11 shape from the real token
stream so that the 3.11 behavior is exercised on every interpreter (on 3.11 itself it is the real stream), and the CI jobs run
the real 3.11.
"""
import ast
import io
import re
import tokenize
import unicodedata
import unittest
from unittest import mock

from test_analyzers import core


def parser_accepts(data):
    try:
        ast.parse(data)
        return True
    except (SyntaxError, ValueError):
        return False


REAL_GENERATE_TOKENS = tokenize.generate_tokens


def legacy_tokens(readline):
    """The token stream of the Python 3.11 tokenizer for identifiers.

    3.11 matches `Whitespace + group(..., Name)` with `Name = \\w+`: a run of `\\w` is a NAME, and when the regex fails at a character
    that is not `\\w` it reports ONE character of ERRORTOKEN starting at the current position, which is the first whitespace
    character if there is whitespace before it (so `x = \u2118y` gives an ERRORTOKEN ' ' for each space, then ERRORTOKEN for the
    character, then NAME). The CI jobs that run the real 3.11 found this: it is part of the shape reproduced here."""
    previous_end = (0, 0)
    for token in REAL_GENERATE_TOKENS(readline):
        if token.type != tokenize.NAME or re.fullmatch(r'\w+', token.string):
            yield token
            previous_end = token.end
            continue
        row, column = token.start
        pieces = list(re.finditer(r'\w+|.', token.string, re.DOTALL))
        if not re.fullmatch(r'\w+', pieces[0].group()) and previous_end[0] == row:
            for offset, character in enumerate(token.line[previous_end[1]:column]):
                yield tokenize.TokenInfo(tokenize.ERRORTOKEN, character, (row, previous_end[1] + offset), (row, previous_end[1] + offset + 1), token.line)
        for piece in pieces:
            kind = tokenize.NAME if re.fullmatch(r'\w+', piece.group()) else tokenize.ERRORTOKEN
            yield tokenize.TokenInfo(kind, piece.group(), (row, column + piece.start()), (row, column + piece.end()), token.line)
        previous_end = token.end

def under_legacy_tokenizer():
    return mock.patch.object(core.tokenize, 'generate_tokens', legacy_tokens)


def items_of(data):
    result = core.duplication_items(data)
    return result['status'], [item['tokens'] for item in result['items'] if not item['structure']]


COOKIE_BODY = [b'# -*- coding: latin-1 -*-', b'x = "\xe9"', b'y = x  # \xe8', b'if y:', b'    z = "\xe0\xe8\xec"', b'w = 1']
SEPARATORS = {'LF': b'\n', 'CRLF': b'\r\n', 'CR': b'\r'}


def joined(lines, separators):
    out = b''
    for line, separator in zip(lines, separators):
        out += line + separator
    return out


def mixed(lines, pattern):
    return joined(lines, [pattern[index % len(pattern)] for index in range(len(lines))])


class CookieWithUniversalNewlines(unittest.TestCase):
    """H-1: the encoding declaration is read from the first physical lines whatever ends them."""

    def test_every_line_ending_gives_the_same_items_and_the_parser_agrees(self):
        results = {}
        for name, separator in SEPARATORS.items():
            data = separator.join(COOKIE_BODY) + separator
            self.assertTrue(parser_accepts(data), name)
            results[name] = items_of(data)
        for name, pair in {'CR first, LF after': (b'\r', b'\n'), 'LF first, CR after': (b'\n', b'\r'), 'CRLF, CR, LF': (b'\r\n', b'\r', b'\n'),
                           'CR everywhere but the last': (b'\r', b'\r', b'\r', b'\r', b'\r', b'\n'), 'CR then CRLF': (b'\r', b'\r\n')}.items():
            data = mixed(COOKIE_BODY, pair)
            self.assertTrue(parser_accepts(data), name)
            results[name] = items_of(data)
        self.assertEqual(results['LF'][0], 'ok')
        self.assertEqual(len(results['LF'][1]), 5)
        for name, value in results.items():
            with self.subTest(endings=name):
                self.assertEqual(value, results['LF'])

    def test_the_physical_line_ranges_are_the_same_for_every_line_ending(self):
        ranges = {}
        for name, separator in SEPARATORS.items():
            data = separator.join(COOKIE_BODY) + separator
            ranges[name] = [(item['start'], item['end']) for item in core.duplication_items(data)['items'] if not item['structure']]
        self.assertEqual(ranges['CRLF'], ranges['LF'])
        self.assertEqual(ranges['CR'], ranges['LF'])
        self.assertEqual(ranges['LF'], [(2, 2), (3, 3), (4, 4), (5, 5), (6, 6)])

    def test_the_cookie_may_be_on_the_second_line_after_a_shebang_or_comment(self):
        for first in (b'#!/usr/bin/env python', b'# a comment'):
            for name, separator in SEPARATORS.items():
                with self.subTest(first=first[:8], endings=name):
                    data = separator.join([first, b'# vim: set fileencoding=cp1252 :', b'x = "\x93q\x94"', b'y = 2']) + separator
                    self.assertTrue(parser_accepts(data))
                    status, items = items_of(data)
                    self.assertEqual(status, 'ok')
                    self.assertEqual(items, [('x', '=', '"\u201cq\u201d"'), ('y', '=', '2')])  # cp1252 0x93 / 0x94

    def test_a_cookie_on_the_third_line_is_not_a_cookie_exactly_as_for_the_parser(self):
        for name, separator in SEPARATORS.items():
            with self.subTest(endings=name):
                data = separator.join([b'a = 1', b'b = 2', b'# coding: latin-1', b'c = "\xe9"']) + separator
                self.assertFalse(parser_accepts(data))
                self.assertEqual(core.duplication_items(data)['status'], 'parse-error')

    def test_the_utf8_bom_and_a_matching_cookie_are_kept_for_every_ending(self):
        for name, separator in SEPARATORS.items():
            with self.subTest(endings=name):
                data = b'\xef\xbb\xbf' + separator.join([b'# coding: utf-8', 'x = "\u00e9"'.encode('utf-8'), b'y = 1']) + separator
                self.assertTrue(parser_accepts(data))
                self.assertEqual(items_of(data), ('ok', [('x', '=', '"\u00e9"'), ('y', '=', '1')]))
        bare = b'\xef\xbb\xbf' + b'\r'.join([b'x = 1', b'y = 2']) + b'\r'
        self.assertEqual(items_of(bare), ('ok', [('x', '=', '1'), ('y', '=', '2')]))

    def test_string_content_and_explicit_escape_sequences_are_not_touched(self):
        for name, separator in SEPARATORS.items():
            with self.subTest(endings=name):
                data = separator.join([b'# coding: latin-1', b'a = "\\r\\n\xe9"', b"b = 'x\\\\r'", b'c = 1']) + separator
                status, items = items_of(data)
                self.assertEqual(status, 'ok')
                self.assertEqual(items[0], ('a', '=', '"\\r\\n\xe9"'))
                self.assertEqual(items[1], ('b', '=', "'x\\\\r'"))

    def test_the_byte_limit_still_counts_the_original_bytes(self):
        limit = core.DUPLICATION_LIMITS['bytes']
        line = b'x = 1\r'
        exact = b'# coding: latin-1\r' + line * ((limit - 18) // len(line))
        exact += b'#' * (limit - len(exact) - 1) + b'\r'
        self.assertEqual(len(exact), limit)
        over = exact + b'#'
        index = core.duplication_index({'a.py': exact, 'b.py': over}, 1, 1)
        self.assertEqual(index['files']['a.py'], 'ok')
        self.assertEqual(index['files']['b.py'], 'limit')

    def test_invalid_encodings_are_still_parse_errors_for_every_ending(self):
        for name, separator in SEPARATORS.items():
            for label, lines in {'no cookie and a byte that is not UTF-8': [b'x = "\xe9"', b'y = 1'],
                                 'unknown encoding name': [b'# coding: nope-1', b'x = 1'],
                                 'cookie contradicts the BOM': [b'\xef\xbb\xbf# coding: latin-1', b'x = 1'],
                                 'bytes invalid for the declared encoding': [b'# coding: ascii', b'x = "\xe9"'],
                                 'declared utf-8 but not utf-8': [b'# coding: utf-8', b'x = "\xe9"']}.items():
                with self.subTest(case=label, endings=name):
                    data = separator.join(lines) + separator
                    self.assertFalse(parser_accepts(data))
                    self.assertEqual(core.duplication_items(data)['status'], 'parse-error')

    def test_text_input_is_unaffected(self):
        for separator in ('\n', '\r\n', '\r'):
            self.assertEqual(items_of(f'x = "\u00e9"{separator}y = 2{separator}'), ('ok', [('x', '=', '"\u00e9"'), ('y', '=', '2')]))


IDENTIFIERS = {'combining mark': 'cafe\u0301', 'middle dot': 'a\u00b7b', 'greek ano teleia': 'a\u0387b', 'ethiopic digit': 'a\u1369b',
               'devanagari vowel sign (Mc)': 'a\u093eb', 'nonspacing mark (Mn)': 'a\u093ab', 'Other_ID_Start': '\u2118x',
               'Other_ID_Start alone': '\u2118', 'trailing combining mark': 'x\u0301', 'two marks': 'a\u0301\u0302b',
               'mark between marks': 'e\u0301\u00b7\u0301x', 'fullwidth (NFKC differs)': '\uff21\uff22', 'ligature (NFKC differs)': 'a\ufb01b',
               'kelvin sign': '\u212a', 'Lm modifier letter': 'a\u02b0b', 'Nl letter number': 'a\u2160b', 'Pc connector': 'a\u203fb',
               'NFKC-changing mark (Mn)': 'a\u0344b', 'upper case joined': 'A\u0301B\u00b7C', 'CJK': '\u5909\u6570', 'supplementary letter': '\U00010400x'}
INVALID = {'combining mark first': '\u0301x', 'middle dot first': '\u00b7x', 'multiplication sign': 'a\u00d7b', 'dollar': 'a$b',
           'question mark': 'a?', 'emoji': 'a\U0001F600', 'superscript two': 'a\u00b2', 'no-break space': 'a\u00a0b', 'zero width space': 'a\u200bb',
           'lone surrogate-like private use': 'a\ue000', 'currency': 'a\u20acb', 'bang': 'a!b', 'digit first with mark': '1\u0301x'}


class UnicodeIdentifiers(unittest.TestCase):
    """H-3: a valid identifier is one token, spelled exactly as written, on the 3.11 tokenizer shape and on 3.12."""

    def run_both(self, text):
        data = text.encode('utf-8')
        real = items_of(data)
        with under_legacy_tokenizer():
            legacy = items_of(data)
        return real, legacy

    def test_every_valid_identifier_is_accepted_and_spelled_exactly_by_both_tokenizer_shapes(self):
        for label, name in IDENTIFIERS.items():
            with self.subTest(identifier=label):
                text = f'{name} = 1\nresult = {name} + 2\n'
                self.assertTrue(parser_accepts(text) and name.isidentifier())
                real, legacy = self.run_both(text)
                reason = core.duplication_items(text.encode('utf-8')).get('message')
                self.assertEqual(real[0], 'ok', f'{name.encode("unicode_escape").decode()}: {reason}')
                self.assertEqual(real, legacy)
                self.assertEqual(real[1], [(name, '=', '1'), ('result', '=', name, '+', '2')])

    def test_whitespace_before_an_identifier_that_starts_with_a_non_word_character(self):
        # The real 3.11 tokenizer reports the whitespace before such a character as ERRORTOKEN first (found by the 3.11 CI jobs).
        for gap in (' ', '  ', '\t', ' \t ', '\f'):
            for name in ('\u2118x', '\u2118', '\u2118\u0301', '\u212ea', '\u309bx'):
                text = f'x ={gap}{name}\n'
                with self.subTest(gap=gap.encode('unicode_escape').decode(), name=name.encode('unicode_escape').decode()):
                    expected = parser_accepts(text)
                    real, legacy = self.run_both(text)
                    self.assertEqual((real[0] == 'ok', legacy[0] == 'ok'), (expected, expected))
                    if expected:
                        self.assertEqual(real, legacy)
                        self.assertEqual(real[1], [('x', '=', name)])
        for text in ('a, \u2118b = 1, 2\n', 'a  ,  \u2118 = 1, 2\n', 'if a:\n    \u2118b = 1\n', '(\u2118b, \u2118c) = 1, 2\n'):
            with self.subTest(text=text.encode('unicode_escape').decode()):
                self.assertTrue(parser_accepts(text))
                real, legacy = self.run_both(text)
                self.assertEqual(real[0], 'ok')
                self.assertEqual(real, legacy)

    def test_two_names_in_a_row_are_lexically_fine_exactly_like_the_ascii_case(self):
        # The evaluator is lexical only: `a b` is not Python but it tokenizes cleanly, with ASCII and with the 3.11 whitespace artefact.
        for text, tokens in (('a b\n', ('a', 'b')), ('a \u2118b\n', ('a', '\u2118b')), ('a\t\u2118\n', ('a', '\u2118'))):
            with self.subTest(text=text.encode('unicode_escape').decode()):
                real, legacy = self.run_both(text)
                self.assertEqual((real[0], legacy[0]), ('ok', 'ok'))
                self.assertEqual(real[1], [tokens])
                self.assertEqual(real, legacy)

    def test_whitespace_before_a_character_that_is_not_an_identifier_is_still_an_error(self):
        for text in ('x = $\n', 'x =  $\n', 'x =\t?\n', 'x = \u00d7y\n', 'x = \u0301y\n', 'x = a  \u0301\n', 'x = \u00b7\n', 'x = 1 \u2118\u00d7\n'):
            with self.subTest(text=text.encode('unicode_escape').decode()):
                self.assertFalse(parser_accepts(text))
                real, legacy = self.run_both(text)
                self.assertEqual((real[0], legacy[0]), ('parse-error', 'parse-error'))

    def test_the_spelling_is_the_exact_source_and_never_normalized(self):
        for fullwidth, normalized in (('\uff21\uff22', 'AB'), ('a\ufb01b', 'afib'), ('\u212a', 'K'), ('a\u0344b', 'a\u0308\u0301b')):
            real, legacy = self.run_both(f'{fullwidth} = 1\n{normalized} = 1\n')
            self.assertEqual(real, legacy)
            self.assertEqual(real[1], [(fullwidth, '=', '1'), (normalized, '=', '1')])
            first, second = (core.hashlib.sha256(json_of(tokens)).hexdigest() for tokens in real[1])
            self.assertNotEqual(first, second, 'NFKC-equal spellings must stay different fingerprints')

    def test_composed_and_decomposed_spellings_stay_different_items(self):
        real, legacy = self.run_both('caf\u00e9 = 1\ncafe\u0301 = 1\n')
        self.assertEqual(real, legacy)
        self.assertEqual([tokens[0] for tokens in real[1]], ['caf\u00e9', 'cafe\u0301'])
        self.assertNotEqual(real[1][0], real[1][1])

    def test_identifiers_inside_expressions_attributes_calls_and_defs(self):
        text = 'class C\u00b7x:\n    def m\u0301(self, a\u0387b=1):\n        return self.f\u0301(a\u0387b)[x\u0301]\n'
        self.assertTrue(parser_accepts(text))
        real, legacy = self.run_both(text)
        self.assertEqual(real[0], 'ok')
        self.assertEqual(real, legacy)
        flat = [token for tokens in real[1] for token in tokens]
        for spelled in ('C\u00b7x', 'm\u0301', 'a\u0387b', 'f\u0301', 'x\u0301'):
            self.assertIn(spelled, flat)

    def test_keywords_numbers_and_operators_are_not_merged_into_identifiers(self):
        text = 'if x\u0301 and y\u00b7z:\n    pass\nw = 1 if 1 else 2\nv = 3 +x\u0301\n'
        self.assertTrue(parser_accepts(text))
        real, legacy = self.run_both(text)
        self.assertEqual(real[0], 'ok')
        self.assertEqual(real, legacy)
        self.assertIn(('if', 'x\u0301', 'and', 'y\u00b7z', ':'), real[1])

    def test_every_invalid_identifier_is_still_a_parse_error_on_both_shapes(self):
        for label, name in INVALID.items():
            with self.subTest(case=label):
                text = f'{name} = 1\n'
                self.assertFalse(parser_accepts(text))
                real, legacy = self.run_both(text)
                self.assertEqual((real[0], legacy[0]), ('parse-error', 'parse-error'))

    def test_stray_characters_and_unterminated_strings_are_still_errors_on_both_shapes(self):
        for text in ('x = $\n', 'x = ?\n', 'x = a $ b\n', "x = 'abc\n", 'x = `y`\n', 'x = 1 \u00b7 2\n', 'x = \u0301\n', 'x = \u00b7y\n'):
            with self.subTest(text=text):
                self.assertFalse(parser_accepts(text))
                real, legacy = self.run_both(text)
                self.assertEqual((real[0], legacy[0]), ('parse-error', 'parse-error'))

    def test_the_decision_agrees_with_the_parser_for_representatives_of_every_character_class(self):
        chosen, seen = [], {}
        for code in list(range(0x80, 0x3000)) + list(range(0x3000, 0x30000, 7)):
            if 0xD800 <= code < 0xE000:
                continue
            char = chr(code)
            key = (unicodedata.category(char), char.isidentifier(), ('a' + char).isidentifier())
            seen[key] = seen.get(key, 0) + 1
            if seen[key] <= 3:
                chosen.append(char)
        chosen += ['\u00b7', '\u0387', '\u1369', '\u19da', '\u2118', '\u212e', '\u309b', '\u309c']
        self.assertGreater(len(chosen), 100)
        for char in chosen:
            for text in (f'a{char}b = 1\n', f'{char}a = 1\n'):
                with self.subTest(text=text.encode('unicode_escape').decode('ascii')):
                    expected = parser_accepts(text)
                    real, legacy = self.run_both(text)
                    self.assertEqual((real[0] == 'ok', legacy[0] == 'ok'), (expected, expected))
                    if expected:
                        self.assertEqual(real, legacy)


def json_of(tokens):
    import json
    return json.dumps([tokens], ensure_ascii=False, separators=(',', ':')).encode('utf-8')


class Contract(unittest.TestCase):
    """What must not change: lexical-only, pure, and ERRORTOKEN still rejected unless it is part of a valid identifier."""

    def test_an_error_token_that_is_not_part_of_an_identifier_is_never_ignored(self):
        def tokens(readline):
            yield tokenize.TokenInfo(tokenize.NAME, 'a', (1, 0), (1, 1), 'a $ b\n')
            yield tokenize.TokenInfo(tokenize.ERRORTOKEN, '$', (1, 2), (1, 3), 'a $ b\n')
            yield tokenize.TokenInfo(tokenize.NAME, 'b', (1, 4), (1, 5), 'a $ b\n')
            yield tokenize.TokenInfo(tokenize.NEWLINE, '\n', (1, 5), (1, 6), 'a $ b\n')
            yield tokenize.TokenInfo(tokenize.ENDMARKER, '', (2, 0), (2, 0), '')
        with mock.patch.object(core.tokenize, 'generate_tokens', tokens):
            self.assertEqual(core.duplication_items('a $ b\n')['status'], 'parse-error')

    def test_lexical_tokens_passes_every_non_identifier_error_token_through_unchanged(self):
        def piece(kind, text, start, end):
            return tokenize.TokenInfo(kind, text, (1, start), (1, end), '')
        for text in ('$', '?', '\u00d7', ' ', '\u0301'):
            with self.subTest(character=text):
                before = [piece(tokenize.NAME, 'a', 0, 1), piece(tokenize.ERRORTOKEN, text, 1, 2), piece(tokenize.NAME, 'b', 2, 3)]
                after = list(core.lexical_tokens(before))
                if text == '\u0301':
                    # a combining mark continues an identifier: it is joined to the name before it
                    self.assertEqual([(token.type, token.string) for token in after], [(tokenize.NAME, 'a\u0301b')])
                else:
                    self.assertEqual(after, before)
        lone = [piece(tokenize.ERRORTOKEN, '\u0301', 0, 1), piece(tokenize.NAME, 'x', 1, 2)]
        # a mark that begins the identifier has nothing to continue: it stays an error token and the source is rejected
        self.assertEqual([token.type for token in core.lexical_tokens(lone)], [tokenize.ERRORTOKEN, tokenize.NAME])
        self.assertFalse(core.identifier_character('\u0301', True))
        self.assertTrue(core.identifier_character('\u0301', False))
        self.assertFalse(core.identifier_character('$', False))
        self.assertFalse(core.identifier_character('ab', False))

    def test_a_whitespace_error_token_is_dropped_only_before_an_adjacent_error_token(self):
        def piece(kind, text, start, end):
            return tokenize.TokenInfo(kind, text, (1, start), (1, end), '')
        name, space, tab, mark = (piece(tokenize.NAME, 'a', 0, 1), piece(tokenize.ERRORTOKEN, ' ', 1, 2),
                                  piece(tokenize.ERRORTOKEN, '\t', 2, 3), piece(tokenize.ERRORTOKEN, '\u2118', 3, 4))
        # the failed character follows the whitespace directly: the whitespace is the tokenizer's artefact and goes, the name is whole
        self.assertEqual([(token.type, token.string) for token in core.lexical_tokens([name, space, tab, mark])],
                         [(tokenize.NAME, 'a'), (tokenize.NAME, '\u2118')])
        # a whitespace error token that is not followed by an error token is kept (and the source is then rejected)
        after_name = [name, space, piece(tokenize.NAME, 'b', 2, 3)]
        self.assertEqual(list(core.lexical_tokens(after_name)), after_name)
        alone = [name, space]
        self.assertEqual(list(core.lexical_tokens(alone)), alone)
        # a gap between the whitespace and the error token that follows keeps the whitespace too
        far = piece(tokenize.ERRORTOKEN, '\u2118', 6, 7)
        self.assertEqual([token.string for token in core.lexical_tokens([name, space, far])], ['a', ' ', '\u2118'])
        for kept in (after_name, alone, [name, space, far]):
            def tokens(readline, kept=kept):
                yield from kept
                yield tokenize.TokenInfo(tokenize.NEWLINE, '\n', (1, 20), (1, 21), '')
                yield tokenize.TokenInfo(tokenize.ENDMARKER, '', (2, 0), (2, 0), '')
            with mock.patch.object(core.tokenize, 'generate_tokens', tokens):
                self.assertEqual(core.duplication_items('a b\n')['status'], 'parse-error')

    def test_pieces_with_a_gap_between_them_are_never_joined(self):
        def tokens(readline):
            line = 'a \u0301b\n'
            yield tokenize.TokenInfo(tokenize.NAME, 'a', (1, 0), (1, 1), line)
            yield tokenize.TokenInfo(tokenize.ERRORTOKEN, '\u0301', (1, 2), (1, 3), line)
            yield tokenize.TokenInfo(tokenize.NAME, 'b', (1, 3), (1, 4), line)
            yield tokenize.TokenInfo(tokenize.NEWLINE, '\n', (1, 4), (1, 5), line)
            yield tokenize.TokenInfo(tokenize.ENDMARKER, '', (2, 0), (2, 0), '')
        with mock.patch.object(core.tokenize, 'generate_tokens', tokens):
            self.assertEqual(core.duplication_items('a \u0301b\n')['status'], 'parse-error')

    def test_the_fingerprint_contract_is_unchanged_for_ordinary_sources(self):
        source = 'def f(a, b):\n    return a + b  # comment\n'
        before = items_of(source)
        with under_legacy_tokenizer():
            self.assertEqual(items_of(source), before)
        self.assertEqual(before[1], [('def', 'f', '(', 'a', ',', 'b', ')', ':'), ('return', 'a', '+', 'b')])

    def test_the_new_code_is_lexical_only_and_pure(self):
        import inspect
        pieces = [getattr(core, name, None) for name in ('lexical_tokens', 'identifier_character')]
        self.assertNotIn(None, pieces, 'the identifier assembly must exist as named functions')
        text = ''.join(inspect.getsource(piece) for piece in pieces)
        for forbidden in ('open(', 'subprocess', 'os.', 'eval(', 'exec(', 'compile(', 'ast.', 'unicodedata', 'normalize'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, text)


class Documentation(unittest.TestCase):
    TEXT = ' '.join((__import__('pathlib').Path(__file__).resolve().parents[1] / 'docs' / 'duplication.md').read_text(encoding='utf-8').split())

    def test_the_encoding_and_identifier_contracts_are_documented(self):
        for phrase in ('as universal newlines read them', 'The size limit still counts the original bytes',
                       'A cookie on the third line is not a cookie', '**Unicode identifiers.**', 'spelled exactly as written',
                       'never normalized', 'directly adjacent NAME and ERRORTOKEN pieces', 'must itself be a valid identifier',
                       'a gap between pieces', 'whitespace-only error token is dropped only when the token directly after it is an adjacent ERRORTOKEN', "Python's own parser is the oracle", 'U+FEFF is a byte-order mark'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.TEXT)


if __name__ == '__main__':
    unittest.main()
