"""Stage 6: analyzer protocol 1 and the JavaScript-family pack.

Protocol behaviour is tested with synthetic analyzers (small Python programs that speak or break the protocol).
The pack itself is tested with one real parser integration: the pinned CommonJS @babel/parser installed by
`npm ci --ignore-scripts` in tests/parsers. Nothing here installs a dependency on its own, runs a model, a
native agent or live settings, and an approval is only ever granted by the typed `dune approve` fixture step.
"""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap
import time
import unittest
from unittest.mock import patch

from test_dune_cli import Dune, IGNORE
from test_lifecycle import REASON, Fixture, link_directory
from test_seed import CORE, ROOT
from dune_hooks import core, lifecycle, proposals

PARSER = ROOT / 'tests' / 'parsers' / 'node_modules' / '@babel' / 'parser'
SYNTHETIC = textwrap.dedent('''
    import hashlib, json, sys, time
    mode = sys.argv[1]
    request = json.load(sys.stdin)
    parser = request['parser']

    def result(file):
        text = file['text']
        if 'SYNTAX' in text:
            return {'id': file['id'], 'status': 'parse-error', 'message': 'synthetic syntax error'}
        lines = text.split('\\n')
        spans = [{'first': n, 'last': n, 'kind': 'comment'} for n, line in enumerate(lines, 1) if '//' in line]
        digest = None
        if request['capability'] == 'syntax':
            digest = hashlib.sha256('\\n'.join(line.split('//')[0].rstrip() for line in lines).encode()).hexdigest()
        return {'id': file['id'], 'status': 'ok', 'syntaxHash': digest, 'comments': spans, 'preserved': []}

    response = {'protocol': 1, 'analyzer': {'id': 'js-family', 'version': '1.1.0',
                'parser': {key: parser[key] for key in ('name', 'version', 'sha256')}},
                'results': [result(file) for file in request['files']]}
    first = response['results'][0]
    if mode == 'protocol':
        response['protocol'] = 2
    elif mode == 'protocol-bool':
        response['protocol'] = True
    elif mode == 'extra':
        response['extra'] = 1
    elif mode == 'identity':
        response['analyzer']['id'] = 'other'
    elif mode == 'version':
        response['analyzer']['version'] = '9.9.9'
    elif mode == 'parser':
        response['analyzer']['parser']['version'] = '0.0.0'
    elif mode == 'missing':
        response['results'] = response['results'][:-1]
    elif mode == 'duplicate':
        response['results'][-1] = dict(response['results'][0])
    elif mode == 'unknown-id':
        first['id'] = 'zzz'
    elif mode == 'range':
        first['comments'] = [{'first': 1, 'last': 9999, 'kind': 'comment'}]
    elif mode == 'order':
        first['comments'] = [{'first': 3, 'last': 2, 'kind': 'comment'}]
    elif mode == 'zero':
        first['comments'] = [{'first': 0, 'last': 1, 'kind': 'comment'}]
    elif mode == 'bool-line':
        first['comments'] = [{'first': True, 'last': 1, 'kind': 'comment'}]
    elif mode == 'kind':
        first['comments'] = [{'first': 1, 'last': 1, 'kind': 'bogus'}]
    elif mode == 'status':
        first['status'] = 'maybe'
    elif mode == 'extra-result':
        first['extra'] = 1
    elif mode == 'bad-hash':
        first['syntaxHash'] = 'ABC'
    elif mode == 'parse-silent':
        response['results'][0] = {'id': first['id'], 'status': 'parse-error', 'message': '  '}
    elif mode == 'preserved':
        first['preserved'] = [{'line': 1, 'reason': 'because'}]
    elif mode == 'not-json':
        print('not json')
        sys.exit(0)
    elif mode == 'empty':
        sys.exit(0)
    elif mode == 'array':
        print('[]')
        sys.exit(0)
    elif mode == 'duplicate-key':
        print('{"protocol": 1, "protocol": 1}')
        sys.exit(0)
    elif mode == 'nonzero':
        sys.stderr.write('synthetic crash\\nsecond line\\n')
        sys.exit(1)
    elif mode == 'report':
        print(json.dumps({'protocol': 1, 'status': 'unavailable', 'message': 'synthetic parser is missing'}))
        sys.exit(3)
    elif mode == 'report-incompatible':
        print(json.dumps({'protocol': 1, 'status': 'incompatible', 'message': 'synthetic parser is too old'}))
        sys.exit(3)
    elif mode == 'report-bad':
        print(json.dumps({'unexpected': 1}))
        sys.exit(3)
    elif mode == 'report-status':
        print(json.dumps({'protocol': 1, 'status': 'ok', 'message': 'fine'}))
        sys.exit(3)
    elif mode == 'sleep':
        time.sleep(30)
    elif mode == 'grandchild':
        import subprocess
        subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'])
        time.sleep(30)
    elif mode == 'flood':
        while True:
            sys.stdout.write('x' * 65536)
            sys.stdout.flush()
    elif mode == 'stderr-flood':
        sys.stderr.write('e' * 3000000)
        sys.exit(1)
    elif mode == 'large':
        sys.stdout.write('"' + 'x' * 4096 + '"')
        sys.exit(0)
    print(json.dumps(response))
''')
PIN = {'js-family': {'parser': '@babel/parser', 'sha256': '0' * 64}}
SYNTHETIC_PARSER = {'name': '@babel/parser', 'version': '7.0.0', 'sha256': 'a' * 64, 'file': 'synthetic'}


class Analyzers(Dune):
    """A repository whose adapter selects the JavaScript-family analyzer under a synthetic or real parser."""

    def setUp(self):
        super().setUp()
        self.write('.gitignore', IGNORE + 'node_modules/\n')
        self.commit('ignore node_modules')
        self.base = self.git('rev-parse', 'HEAD')
        self.script = self.directory / 'synthetic analyzer.py'
        self.script.write_text(SYNTHETIC, encoding='utf-8')
        self.calls = []

    def adapter_with(self, pins=PIN, **rule):
        value = {'schemaVersion': 1, 'rules': {'comments': {'base': self.base, 'analyzers': copy.deepcopy(pins), **rule}}}
        CORE.save(self.repo / '.dune-hook.json', value)
        self.commit('adapter')
        return value['rules']['comments']

    def synthetic(self, mode='ok'):
        def command(root, name, pins, workdir):
            self.calls.append(mode)
            return [sys.executable, '-X', 'utf8', str(self.script), mode], dict(SYNTHETIC_PARSER)
        patchers = [patch.object(module, 'analyzer_command', command) for module in (core, CORE)]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def scan(self, rule, mode='normal', run=True, module=core):
        analysis = {}
        found, unchecked = module.scan_comments(self.repo, rule, mode, analysis, run)
        return found, unchecked, analysis

    @staticmethod
    def text(found):
        return [core.render(item) for item in found]

    def approve(self):
        self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])

    def stop(self):
        return CORE.dispatch({'hook_event_name': 'Stop', 'cwd': str(self.repo)}, self.home, 'claude')


class Selection(Analyzers):
    def test_the_selection_is_validated_exactly(self):
        base = {'base': self.base}
        valid = {'js-family': {'parser': '@babel/parser', 'sha256': 'a' * 64}}
        for module in (core, CORE):
            module.validate_rules({'comments': {**base, 'analyzers': valid, 'onUnchecked': 'block', 'exclude': ['x/*']}})
        invalid = [
            [], {}, 'js-family', None, {'other': valid['js-family']}, {'js-family': {}}, {'js-family': 'x'},
            {'js-family': {'parser': '@babel/parser'}}, {'js-family': {'sha256': 'a' * 64}},
            {'js-family': {'parser': '@babel/parser', 'sha256': 'a' * 64, 'extra': 1}},
            {'js-family': {'parser': 'typescript', 'sha256': 'a' * 64}},
            {'js-family': {'parser': ['@babel/parser'], 'sha256': 'a' * 64}},
            {'js-family': {'parser': '@babel/parser', 'sha256': 'a' * 63}},
            {'js-family': {'parser': '@babel/parser', 'sha256': 'a' * 65}},
            {'js-family': {'parser': '@babel/parser', 'sha256': 'A' * 64}},
            {'js-family': {'parser': '@babel/parser', 'sha256': 5}},
            {'js-family': {'parser': '@babel/parser', 'sha256': None}},
        ]
        for value in invalid:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'analyzers'):
                core.validate_rules({'comments': {**base, 'analyzers': value}})
        with self.assertRaises(ValueError):
            core.validate_rules({'restrictedApis': {**base, 'analyzers': valid}})

    def test_selection_changes_the_approval_proof_and_contract_digest(self):
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {'comments': {'base': self.base}}})
        plain = core.adapter(self.repo)[3]
        self.adapter_with()
        selected = core.adapter(self.repo)[3]
        self.assertEqual(plain['dune:rule-contracts'], core.digest(core.encode({'comments': 2})))
        self.assertEqual(selected['dune:rule-contracts'], core.digest(core.encode({'comments': 2, 'analyzer:js-family': 3})))
        self.assertNotEqual(plain['.dune-hook.json'], selected['.dune-hook.json'])
        self.adapter_with({'js-family': {'parser': '@babel/parser', 'sha256': '1' * 64}})
        self.assertNotEqual(core.adapter(self.repo)[3]['.dune-hook.json'], selected['.dune-hook.json'])
        self.assertEqual(CORE.adapter(self.repo)[3], core.adapter(self.repo)[3])

    def test_the_catalog_declares_the_pack_without_changing_existing_rule_contracts(self):
        code, out, err = self.dune('rules')
        catalog = json.loads(out)
        self.assertEqual(code, 0, err)
        self.assertEqual({name: rule['contract'] for name, rule in catalog['rules'].items()},
                         {'exceptionHandlers': 1, 'restrictedDelays': 1, 'restrictedApis': 1, 'comments': 2,
                          'dependencyBoundaries': 1, 'sha256': 1, 'evidence': 1})
        pack = catalog['analyzers']['js-family']
        self.assertEqual((pack['contract'], pack['version'], pack['protocol'], pack['parsers']),
                         (3, '1.1.0', 1, ['@babel/parser']))
        self.assertEqual(pack['suffixes'], ['.js', '.cjs', '.mjs', '.jsx', '.ts', '.cts', '.mts', '.tsx'])
        self.assertTrue(pack['executesProjectCode'] and pack['optIn'])
        self.assertIs(catalog['rules']['comments']['executesProjectCode'], False)
        self.assertEqual(catalog['rules']['comments']['analyzers'], ['js-family'])
        self.assertTrue(proposals.valid_catalog(catalog))

    def test_pack_declaration_matches_the_embedded_script(self):
        self.assertIn("const VERSION = '" + core.ANALYZERS['js-family']['version'] + "';", core.JS_FAMILY_SCRIPT)
        self.assertNotIn('"', core.JS_FAMILY_SCRIPT)
        self.assertEqual(core.ANALYZERS, CORE.ANALYZERS)
        self.assertEqual(core.JS_FAMILY, tuple(s for s in core.UNCHECKED if s in core.JS_FAMILY))


class Protocol(Analyzers):
    def exchange(self, mode, files=None, capability='comments', **limits):
        self.synthetic(mode)
        files = files or [('0', 'a.js', 'one\n// two\n'), ('1', 'b.ts', 'x\n')]
        with patch.dict(core.ANALYZER_LIMITS, limits):
            return core.run_analyzer(self.repo, 'js-family', PIN, capability, files, core.time.monotonic() + 60)

    def test_a_conforming_analyzer_is_accepted(self):
        result = self.exchange('ok')
        self.assertEqual((result['status'], result['message']), ('ok', None))
        self.assertEqual(result['parser'], {'name': '@babel/parser', 'version': '7.0.0', 'sha256': 'a' * 64})
        self.assertEqual(result['results']['0']['comments'], [{'first': 2, 'last': 2, 'kind': 'comment'}])
        self.assertEqual(result['results']['1']['comments'], [])

    def test_every_protocol_violation_is_invalid_output_never_a_pass(self):
        for mode in ('protocol', 'protocol-bool', 'extra', 'identity', 'version', 'parser', 'missing', 'duplicate',
                     'unknown-id', 'range', 'order', 'zero', 'bool-line', 'kind', 'status', 'extra-result', 'bad-hash',
                     'parse-silent', 'preserved', 'not-json', 'empty', 'array', 'duplicate-key', 'report-bad',
                     'report-status'):
            with self.subTest(mode=mode):
                result = self.exchange(mode)
                self.assertEqual(result['status'], 'invalid-output', result)
                self.assertNotIn('results', result)

    def test_exit_codes_and_reports(self):
        failed = self.exchange('nonzero')
        self.assertEqual(failed['status'], 'failed')
        self.assertIn('exited with status 1: synthetic crash', failed['message'])
        self.assertNotIn('second line', failed['message'])
        self.assertEqual(self.exchange('report')['status'], 'unavailable')
        self.assertIn('synthetic parser is missing', self.exchange('report')['message'])
        self.assertEqual(self.exchange('report-incompatible')['status'], 'incompatible')

    def test_a_slow_analyzer_times_out_and_an_exhausted_budget_never_starts_one(self):
        result = self.exchange('sleep', seconds=1)
        self.assertEqual(result['status'], 'timeout')
        self.assertIn('did not finish within 1s', result['message'])
        self.assertEqual(core.run_analyzer(self.repo, 'js-family', PIN, 'comments', [('0', 'a.js', 'x')], core.time.monotonic())['status'],
                         'timeout')
        self.assertEqual(len(self.calls), 1)

    def test_output_size_boundary(self):
        over = self.exchange('large', output=4097)
        self.assertEqual(over['status'], 'invalid-output')
        self.assertIn('exceeds the limit', over['message'])
        exact = self.exchange('large', output=4098)
        self.assertEqual(exact['status'], 'invalid-output')
        self.assertNotIn('exceeds the limit', exact['message'])

    def test_unreadable_preparation_is_unavailable(self):
        def broken(root, name, pins, workdir):
            raise core.AnalyzerProblem('incompatible', 'synthetic incompatibility')
        with patch.object(core, 'analyzer_command', broken):
            result = core.run_analyzer(self.repo, 'js-family', PIN, 'comments', [('0', 'a.js', 'x')], core.time.monotonic() + 9)
        self.assertEqual((result['status'], result['message']), ('incompatible', 'synthetic incompatibility'))
        with patch.object(core, 'analyzer_command', side_effect=PermissionError('denied')):
            result = core.run_analyzer(self.repo, 'js-family', PIN, 'comments', [('0', 'a.js', 'x')], core.time.monotonic() + 9)
        self.assertEqual(result['status'], 'unavailable')

    def spied(self):
        seen = []
        genuine = core.exchange

        def spy(command, request, *rest):
            outcome = genuine(command, request, *rest)
            seen.append((request, outcome))
            return outcome
        return patch.object(core, 'exchange', spy), seen

    def started(self):
        processes = []

        class Recording(subprocess.Popen):
            def __init__(inner, *args, **kwargs):
                super().__init__(*args, **kwargs)
                processes.append(inner)
        return patch.object(core.subprocess, 'Popen', Recording), processes

    def test_comments_and_syntax_share_one_input_size_limit(self):
        self.synthetic('ok')
        text = ('x' * 40 + '\n').encode()
        self.assertIsNone(core.file_limit(text))
        with patch.dict(core.ANALYZER_LIMITS, {'file': len(text)}):
            self.assertIsNone(core.file_limit(text))
            exact = core.syntax_compare(self.repo, PIN, 'a.js', text, text)
            over = core.syntax_compare(self.repo, PIN, 'a.js', text, text + b'y')
            self.assertEqual(core.file_limit(text + b'y'), 'the file is larger than the analyzer limit')
        self.assertEqual(exact['status'], 'ok')
        self.assertEqual((over['status'], over.get('message')), ('limit', 'the file is larger than the analyzer limit'))
        self.assertEqual(self.calls, ['ok'])

    def test_the_serialized_request_is_limited_not_the_utf8_length(self):
        self.synthetic('ok')
        text = '\u00e9' * 300
        self.assertEqual(len(text.encode()), 600)
        self.assertEqual(core.wire_size(text), len(json.dumps(text)))
        self.assertGreater(core.wire_size(text), 1800)
        patcher, seen = self.spied()
        with patcher:
            accepted = self.exchange('ok', files=[('0', 'a.js', text)])
        self.assertEqual(accepted['status'], 'ok')
        request = seen[0][0]
        self.assertTrue(request.isascii())
        self.assertGreater(len(request), 1800)
        patcher, seen = self.spied()
        with patcher:
            exact = self.exchange('ok', files=[('0', 'a.js', text)], request=len(request))
            over = self.exchange('ok', files=[('0', 'a.js', text)], request=len(request) - 1)
        self.assertEqual((exact['status'], len(seen)), ('ok', 1))
        self.assertEqual(over['status'], 'limit')
        self.assertIn(f'{len(request)} bytes', over['message'])

    def test_stdout_is_read_with_a_bound_and_the_process_is_stopped(self):
        patcher, seen = self.spied()
        recorder, processes = self.started()
        with patcher, recorder:
            result = self.exchange('flood', output=4096, seconds=3)
        self.assertEqual(result['status'], 'invalid-output')
        self.assertIn('exceeds the limit', result['message'])
        self.assertEqual(seen[0][1].status, 'overflow')
        self.assertLessEqual(len(seen[0][1].stdout), 4097)
        self.assertTrue(all(process.poll() is not None for process in processes))

    def test_stderr_is_read_with_a_bound_and_drained(self):
        patcher, seen = self.spied()
        with patcher:
            result = self.exchange('stderr-flood', stderr=2048)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(seen[0][1].status, 'exited')
        self.assertLessEqual(len(seen[0][1].stderr), 2049)
        self.assertLess(len(result['message']), 400)
        self.assertIn('exited with status 1: eeee', result['message'])

    def test_a_timeout_terminates_the_process_dune_started(self):
        recorder, processes = self.started()
        begin = time.monotonic()
        with recorder:
            result = self.exchange('sleep', seconds=1)
        self.assertEqual(result['status'], 'timeout')
        self.assertLess(time.monotonic() - begin, 20)
        analyzers = [process for process in processes if str(self.script) in map(str, process.args)]
        self.assertEqual(len(analyzers), 1)
        self.assertIsNotNone(analyzers[0].poll())

    def test_a_descendant_holding_the_pipes_cannot_extend_the_exchange(self):
        begin = time.monotonic()
        result = self.exchange('grandchild', seconds=1, grace=1)
        elapsed = time.monotonic() - begin
        self.assertEqual(result['status'], 'timeout')
        self.assertLess(elapsed, 8, 'the exchange waited for a descendant that holds the pipes')


class Scans(Analyzers):
    def setUp(self):
        super().setUp()
        self.synthetic('ok')
        self.write('lib/old.js', 'export const old = 1; // pre-existing\nexport const keep = 2;\n')
        self.write('lib/same.ts', 'const same = 1;\n')
        self.commit('baseline javascript')
        self.base = self.git('rev-parse', 'HEAD')
        self.rule = self.adapter_with()
        self.rule['base'] = self.base
        self.calls.clear()

    def test_only_added_comments_in_changed_files_are_findings(self):
        self.write('lib/old.js', 'export const old = 1; // pre-existing\nexport const keep = 2; // added\n')
        self.write('lib/new.ts', 'const a = 1;\n// first\nconst b = 2; // second\n')
        found, unchecked, analysis = self.scan(self.rule)
        self.assertEqual(self.text(found), [
            'lib/new.ts:2: comments: remove this comment/docstring; express intent in names, types or tests',
            'lib/new.ts:3: comments: remove this comment/docstring; express intent in names, types or tests',
            'lib/old.js:2: comments: remove this comment/docstring; express intent in names, types or tests'])
        self.assertEqual(unchecked, [])
        self.assertEqual((analysis['js-family']['status'], analysis['js-family']['files']), ('ok', 2))
        self.assertEqual(analysis['js-family']['parser']['version'], '7.0.0')

    def test_files_identical_to_the_base_are_never_analyzed(self):
        self.write('lib/old.js', 'export const old = 1; // pre-existing\nexport const keep = 2;\n')
        self.assertEqual(self.scan(self.rule)[:2], ([], []))
        self.assertEqual(self.calls, [])

    def test_no_selected_language_change_means_no_process(self):
        self.write('src/app.py', 'def f():\n    return 2\n')
        self.assertEqual(self.scan(self.rule)[:2], ([], []))
        self.assertEqual(self.calls, [])

    def test_crlf_files_report_the_same_lines(self):
        (self.repo / 'lib' / 'crlf.js').write_bytes(b'const a = 1;\r\n// note\r\nconst b = 2;\r\n')
        found, _, _ = self.scan(self.rule)
        self.assertEqual([item['line'] for item in found], [2])

    def test_an_unauthorized_scan_checks_nothing_and_says_so(self):
        self.write('lib/new.ts', '// added\n')
        found, unchecked, analysis = self.scan(self.rule, run=False)
        self.assertEqual((found, unchecked), ([], ['lib/new.ts']))
        self.assertEqual(analysis['js-family']['status'], 'not-run')
        self.assertIn('not authorized', analysis['js-family']['message'])
        self.assertEqual(self.calls, [])
        blocking = {**self.rule, 'onUnchecked': 'block'}
        found, unchecked, _ = self.scan(blocking, run=False)
        self.assertEqual((len(found), unchecked), (1, []))

    def test_parse_errors_unreadable_text_and_nul_bytes_are_findings(self):
        self.write('lib/bad.js', 'SYNTAX // here\n')
        (self.repo / 'lib' / 'latin.js').write_bytes(b'caf\xe9 // x\n')
        (self.repo / 'lib' / 'nul.ts').write_bytes(b'a\0b\n')
        found, _, _ = self.scan(self.rule)
        self.assertEqual(self.text(found), [
            'lib/bad.js: comments: cannot parse (synthetic syntax error); fix the file',
            'lib/latin.js: comments: cannot parse (the file is not valid UTF-8); fix the file',
            'lib/nul.ts: comments: cannot parse (NUL byte); fix the file'])
        self.assertEqual(len(self.calls), 1)

    def test_every_analyzer_failure_blocks_each_changed_file(self):
        self.write('lib/a.js', '// a\n')
        self.write('lib/b.ts', '// b\n')
        self.write('src/new.py', 'x = 1\n')
        for mode, status in (('report', 'unavailable'), ('report-incompatible', 'incompatible'), ('nonzero', 'failed'),
                             ('not-json', 'invalid-output'), ('identity', 'invalid-output')):
            with self.subTest(mode=mode):
                self.synthetic(mode)
                found, unchecked, analysis = self.scan(self.rule)
                self.assertEqual([item['file'] for item in found], ['lib/a.js', 'lib/b.ts'])
                self.assertTrue(all(item['message'].startswith(f'analyzer js-family {status}: ') for item in found), found)
                self.assertTrue(all(item['fix'] for item in found))
                self.assertEqual((unchecked, analysis['js-family']['status']), ([], status))

    def test_timeout_and_the_file_size_boundary(self):
        self.write('lib/a.js', '// a\n')
        self.synthetic('sleep')
        with patch.dict(core.ANALYZER_LIMITS, {'seconds': 1}):
            found, _, analysis = self.scan(self.rule)
        self.assertEqual((analysis['js-family']['status'], len(found)), ('timeout', 1))
        self.synthetic('ok')
        size = len('// a\n')
        with patch.dict(core.ANALYZER_LIMITS, {'file': size}):
            found, _, _ = self.scan(self.rule)
        self.assertEqual(self.text(found)[0][:18], 'lib/a.js:1: commen')
        with patch.dict(core.ANALYZER_LIMITS, {'file': size - 1}):
            found, _, _ = self.scan(self.rule)
        self.assertIn('analyzer js-family limit: the file is larger than the analyzer limit', found[0]['message'])

    def test_batches_are_bounded_and_every_file_is_still_covered(self):
        for index in range(5):
            self.write(f'lib/f{index}.js', f'// {index}\n')
        self.calls.clear()
        with patch.dict(core.ANALYZER_LIMITS, {'files': 2}):
            found, _, analysis = self.scan(self.rule)
        self.assertEqual((len(found), len(self.calls), analysis['js-family']['files']), (5, 3, 5))
        self.calls.clear()
        with patch.dict(core.ANALYZER_LIMITS, {'bytes': 7}):
            self.assertEqual((len(self.scan(self.rule)[0]), len(self.calls)), (5, 5))

    def test_batches_are_bounded_by_serialized_bytes_not_file_bytes(self):
        for index in range(2):
            (self.repo / 'lib' / f'c{index}.js').write_bytes(b'\x01' * 20 + bytes([65 + index]) + b'\n')
        self.calls.clear()
        with patch.dict(core.ANALYZER_LIMITS, {'bytes': 200}):
            found, _, analysis = self.scan(self.rule)
        self.assertEqual((len(self.calls), analysis['js-family']['files']), (2, 2))

    def test_staged_scans_index_blobs_and_inventory_ignores_the_base(self):
        self.write('lib/staged.js', 'a\n// staged\n')
        self.git('add', 'lib/staged.js')
        self.write('lib/staged.js', 'a\n')
        found, _, _ = self.scan(self.rule, 'staged')
        self.assertEqual([(item['file'], item['line'], item['scope']) for item in found], [('lib/staged.js', 2, 'staged')])
        self.calls.clear()
        found, _, _ = self.scan(self.rule, 'inventory')
        self.assertEqual({item['file'] for item in found}, {'lib/old.js'})
        self.assertTrue(all(item['scope'] == 'inventory' for item in found))

    def test_a_committed_change_is_still_checked_against_the_base(self):
        self.write('lib/new.ts', '// kept\n')
        self.commit('commit the comment')
        found, _, _ = self.scan(self.rule)
        self.assertEqual([(item['file'], item['line']) for item in found], [('lib/new.ts', 1)])

    def test_include_and_exclude_scope_the_analyzer(self):
        self.write('lib/a.js', '// a\n')
        self.write('vendor/b.js', '// b\n')
        self.assertEqual({item['file'] for item in self.scan({**self.rule, 'exclude': ['vendor/*']})[0]}, {'lib/a.js'})
        self.assertEqual({item['file'] for item in self.scan({**self.rule, 'include': ['vendor/*']})[0]}, {'vendor/b.js'})

    def test_a_moved_file_with_identical_bytes_is_not_new(self):
        self.write('lib/moved.ts', 'const same = 1;\n')
        self.git('rm', '-q', 'lib/same.ts')
        self.assertEqual(self.scan(self.rule)[:2], ([], []))

    def test_python_rules_and_other_languages_are_unaffected(self):
        self.write('src/new.py', '# note\n')
        self.write('tools/run.ps1', '# powershell\n')
        found, unchecked, _ = self.scan(self.rule)
        self.assertEqual(([item['file'] for item in found], unchecked), (['src/new.py'], ['tools/run.ps1']))
        self.assertEqual(self.calls, [])


class Authorization(Analyzers):
    def setUp(self):
        super().setUp()
        self.synthetic('ok')
        self.rule = self.adapter_with()
        self.write('lib/new.js', '// comment\n')
        self.calls.clear()

    def test_the_stop_hook_runs_nothing_until_the_adapter_is_approved(self):
        before = self.stop()
        self.assertIn('requires explicit adapter approval', before.get('stopReason', ''))
        self.assertEqual(self.calls, [])
        self.approve()
        after = self.stop()
        self.assertEqual(after.get('decision'), 'block')
        self.assertIn('lib/new.js:1: comments:', after.get('reason', ''))
        self.assertEqual(self.calls, ['ok'])

    def test_changing_the_pin_makes_the_approval_stale_and_runs_nothing(self):
        self.approve()
        self.adapter_with({'js-family': {'parser': '@babel/parser', 'sha256': '1' * 64}})
        self.calls.clear()
        self.assertIn('requires explicit adapter approval', self.stop().get('stopReason', ''))
        self.assertEqual(self.calls, [])

    def test_a_failing_analyzer_blocks_the_stop_hook(self):
        self.approve()
        self.synthetic('nonzero')
        result = self.stop()
        self.assertEqual(result.get('decision'), 'block')
        self.assertIn('lib/new.js: comments: analyzer js-family failed:', result.get('reason', ''))

    def test_check_never_runs_the_analyzer_unless_asked_and_approved(self):
        code, out, _ = self.dune('check', '--project', self.repo)
        report = json.loads(out)
        self.assertEqual((code, report['executed']), (0, 'no project-controlled program'))
        self.assertEqual(report['rules']['comments']['unchecked'], ['lib/new.js'])
        self.assertEqual(report['rules']['comments']['analyzers']['js-family']['status'], 'not-run')
        code, out, err = self.dune('check', '--project', self.repo, '--analyzers')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('must be approved first', err)
        self.assertEqual(self.calls, [])
        self.approve()
        code, out, _ = self.dune('check', '--project', self.repo, '--analyzers')
        report = json.loads(out)
        self.assertEqual(code, 1)
        self.assertIn('pinned analyzers js-family', report['executed'])
        self.assertEqual(report['rules']['comments']['violations'][0]['file'], 'lib/new.js')
        self.assertEqual(self.calls, ['ok'])

    def test_check_refuses_analyzers_when_none_are_selected(self):
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {'comments': {'base': self.base}}})
        code, out, err = self.dune('check', '--project', self.repo, '--analyzers')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('selects no analyzers', err)

    def test_discovery_and_review_never_execute_the_analyzer(self):
        self.approve()
        discovery = proposals.discover(self.repo, self.home)
        self.assertIs(discovery['projectProgramsExecuted'], False)
        self.assertEqual(discovery['completeness'], 'complete')
        self.assertTrue(discovery['capabilities']['comments']['selected'])
        self.assertEqual(self.calls, [])

    def test_the_approval_text_discloses_that_project_code_will_run(self):
        code, out, _ = self.dune('approve', '--agent', 'claude', '--project', self.repo, answers=['no'])
        self.assertEqual(code, 1)
        self.assertIn('EXECUTES PROJECT CODE: analyzer js-family runs node with @babel/parser file sha256 ' + '0' * 64, out)
        self.assertIn("rule contracts: {'comments': 2}", out)

    def test_analyzer_discovery_reports_availability_apart_from_authorization(self):
        before = {p: p.read_bytes() for p in self.repo.rglob('*') if p.is_file() and '.git' not in p.parts}
        code, out, err = self.dune('policy', 'analyzers', '--project', self.repo)
        report = json.loads(out)
        self.assertEqual(code, 0, err)
        self.assertEqual((report['executed'], report['writes'], report['approvalGranted']),
                         ('no project-controlled program', 'none', False))
        self.assertEqual(report['authorization'], {'codex': 'missing', 'claude': 'missing'})
        self.assertEqual(report['selected']['js-family']['pinMatchesInstalledFile'], False)
        self.assertFalse(report['parsers']['js-family:@babel/parser']['available'])
        self.assertEqual(report['node']['available'], core.trusted_node(self.repo)[0] is not None)
        self.assertEqual(report['analyzers']['js-family']['contract'], 3)
        self.assertEqual({p: p.read_bytes() for p in self.repo.rglob('*') if p.is_file() and '.git' not in p.parts}, before)
        self.assertEqual(self.calls, [])

    def test_syntax_comparison_needs_approval_and_a_selected_analyzer(self):
        code, out, err = self.dune('policy', 'syntax', '--project', self.repo, '--file', 'lib/new.js')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('must be approved first', err)
        self.approve()
        self.write('lib/new.js', 'const a = 1; // changed comment\n')
        self.commit('track')
        self.write('lib/new.js', 'const a = 1;\n')
        code, out, _ = self.dune('policy', 'syntax', '--project', self.repo, '--file', 'lib/new.js')
        report = json.loads(out)
        self.assertEqual((code, report['status'], report['equal']), (0, 'ok', True))
        self.assertIn('not evidence of equal behaviour', report['limitation'])
        self.write('lib/new.js', 'const a = 2;\n')
        report = json.loads(self.dune('policy', 'syntax', '--project', self.repo, '--file', 'lib/new.js')[1])
        self.assertIs(report['equal'], False)
        for argument in (['--file', 'src/app.py'], ['--file', 'lib/missing.js'], ['--file', '../x.js'], []):
            with self.subTest(argument=argument):
                self.assertEqual(self.dune('policy', 'syntax', '--project', self.repo, *argument)[0], 1)

    def test_syntax_options_belong_to_their_operation(self):
        for operation in ('inspect', 'analyzers', 'discover'):
            code, out, err = self.dune('policy', operation, '--project', self.repo, '--file', 'a.js')
            self.assertEqual((code, out), (1, ''))
            self.assertIn('does not accept: file', err)


class Snapshots(Analyzers):
    """One read of the adapter bytes serves parsing, validation, the approval proof and the execution settings."""

    def setUp(self):
        super().setUp()
        self.synthetic('ok')
        self.rule = self.adapter_with()
        self.write('lib/new.js', '// comment\n')
        self.approve()
        self.calls.clear()

    def flipping(self):
        target = (self.repo / '.dune-hook.json').resolve()
        replacement = target.read_bytes() + b' '
        genuine = Path.read_bytes
        reads = []

        def read_bytes(path):
            data = genuine(path)
            if path.resolve() == target:
                reads.append(path)
                if len(reads) > 1:
                    return replacement
            return data
        return patch.object(Path, 'read_bytes', read_bytes), reads

    def test_one_read_of_the_adapter_serves_parsing_validation_and_proof(self):
        patcher, reads = self.flipping()
        with patcher:
            snapshot = core.adapter_snapshot(self.repo)
        self.assertEqual(len(reads), 1)
        self.assertEqual(snapshot.proof['.dune-hook.json'], core.digest(snapshot.raw))
        self.assertEqual(snapshot.config, json.loads(snapshot.raw))
        self.assertEqual(snapshot.rules['comments']['analyzers'], PIN)
        self.assertEqual(core.adapter(self.repo)[3], snapshot.proof)

    def test_the_stop_hook_starts_no_analyzer_when_the_adapter_changes_after_its_snapshot(self):
        patcher, reads = self.flipping()
        with patcher, self.assertRaisesRegex(ValueError, 'adapter changed after its snapshot'):
            self.stop()
        self.assertGreaterEqual(len(reads), 2)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.stop().get('decision'), 'block')
        self.assertEqual(self.calls, ['ok'])

    def test_check_analyzers_starts_no_analyzer_when_the_adapter_changes_after_its_snapshot(self):
        patcher, _ = self.flipping()
        with patcher:
            code, out, err = self.dune('check', '--project', self.repo, '--analyzers')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('adapter changed after its snapshot', err)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.dune('check', '--project', self.repo, '--analyzers')[0], 1)
        self.assertEqual(self.calls, ['ok'])

    def test_syntax_comparison_starts_no_analyzer_when_the_adapter_changes_after_its_snapshot(self):
        self.write('lib/new.js', 'const a = 1;\n')
        self.commit('track')
        self.calls.clear()
        patcher, _ = self.flipping()
        with patcher:
            code, out, err = self.dune('policy', 'syntax', '--project', self.repo, '--file', 'lib/new.js')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('adapter changed after its snapshot', err)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.dune('policy', 'syntax', '--project', self.repo, '--file', 'lib/new.js')[0], 0)
        self.assertEqual(self.calls, ['ok'])

    def test_the_policy_syntax_checks_use_the_snapshot_of_a_valid_unapproved_adapter(self):
        self.adapter_with({'js-family': {'parser': '@babel/parser', 'sha256': '5' * 64}})
        self.calls.clear()
        code, out, err = self.dune('policy', 'syntax', '--project', self.repo, '--file', 'lib/new.js')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('must be approved first', err)
        self.assertEqual(self.calls, [])


class DeletionOnly(Analyzers):
    """Analyzer failure is decided before the added-lines filter, so deleting lines never hides it."""

    def setUp(self):
        super().setUp()
        self.synthetic('ok')
        self.write('lib/keep.js', 'const a = 1;\nconst b = 2;\n')
        self.commit('baseline')
        self.base = self.git('rev-parse', 'HEAD')
        self.rule = self.adapter_with()
        self.rule['base'] = self.base
        self.write('lib/keep.js', 'const a = 1;\n')
        self.calls.clear()

    FAILURES = (('report', 'unavailable'), ('report-incompatible', 'incompatible'), ('nonzero', 'failed'),
                ('not-json', 'invalid-output'), ('identity', 'invalid-output'))

    def test_a_valid_deletion_is_analyzed_and_passes(self):
        found, unchecked, analysis = self.scan(self.rule)
        self.assertEqual((found, unchecked, self.calls, analysis['js-family']['status']), ([], [], ['ok'], 'ok'))

    def test_every_analyzer_failure_blocks_a_deletion_only_change(self):
        for mode, status in self.FAILURES:
            with self.subTest(mode=mode):
                self.synthetic(mode)
                found, unchecked, analysis = self.scan(self.rule)
                self.assertEqual([item['file'] for item in found], ['lib/keep.js'])
                self.assertTrue(found[0]['message'].startswith(f'analyzer js-family {status}: '), found)
                self.assertEqual((unchecked, analysis['js-family']['status']), ([], status))

    def test_the_same_failures_block_staged_deletions(self):
        self.git('add', 'lib/keep.js')
        found, _, _ = self.scan(self.rule, 'staged')
        self.assertEqual(found, [])
        for mode, status in self.FAILURES:
            with self.subTest(mode=mode):
                self.synthetic(mode)
                found, unchecked, _ = self.scan(self.rule, 'staged')
                self.assertEqual([(item['file'], item['scope']) for item in found], [('lib/keep.js', 'staged')])
                self.assertTrue(found[0]['message'].startswith(f'analyzer js-family {status}: '), found)
                self.assertEqual(unchecked, [])

    def test_a_deletion_that_leaves_an_unparsable_file_is_a_parse_error(self):
        self.write('lib/broken.js', 'SYNTAX\nx\n')
        self.commit('broken baseline')
        self.rule['base'] = self.git('rev-parse', 'HEAD')
        self.write('lib/broken.js', 'SYNTAX\n')
        found, _, _ = self.scan(self.rule)
        self.assertEqual(self.text(found), ['lib/broken.js: comments: cannot parse (synthetic syntax error); fix the file'])

    def test_an_unauthorized_scan_still_neither_runs_nor_lists_a_pure_deletion(self):
        self.assertEqual(self.scan(self.rule, run=False)[:2], ([], []))
        self.assertEqual(self.calls, [])

    def test_a_deleted_file_is_not_analyzed(self):
        self.synthetic('nonzero')
        self.git('rm', '-q', '-f', 'lib/keep.js')
        self.assertEqual(self.scan(self.rule)[:2], ([], []))
        self.assertEqual(self.calls, [])


class SingleFileLoader(Analyzers):
    """The pinned parser file is the only code the analyzer loads. This is a loader restriction, not an OS sandbox."""
    TREE = "{comments: [{start: 0, end: 7}], program: {type: 'Program', body: []}}"

    def setUp(self):
        super().setUp()
        self.assertIsNotNone(shutil.which('node'), 'node must be on PATH')
        self.package = self.repo / 'node_modules' / '@babel' / 'parser'
        (self.package / 'lib').mkdir(parents=True)
        (self.package / 'package.json').write_text(
            json.dumps({'name': '@babel/parser', 'version': '7.0.0', 'main': 'lib/index.js'}), encoding='utf-8')
        self.marker = self.directory / 'marker.txt'
        self.mark = f'require("fs").writeFileSync({json.dumps(str(self.marker))}, "loaded");'

    def analyze(self, source, **siblings):
        (self.package / 'lib' / 'index.js').write_text(source, encoding='utf-8')
        for name, text in siblings.items():
            (self.package / 'lib' / name.replace('_', '.')).write_text(text, encoding='utf-8')
        sha = core.parser_report(self.repo)['js-family:@babel/parser']['sha256']
        pins = {'js-family': {'parser': '@babel/parser', 'sha256': sha}}
        return core.run_analyzer(self.repo, 'js-family', pins, 'comments', [('0', 'a.js', '// note\n')],
                                 core.time.monotonic() + 60)

    def test_a_single_file_parser_that_loads_nothing_works(self):
        result = self.analyze(f'exports.parse = function () {{ return {self.TREE}; }};')
        self.assertEqual((result['status'], result['results']['0']['comments']), ('ok', [{'first': 1, 'last': 1, 'kind': 'comment'}]))

    def test_loading_a_builtin_module_during_initialization_is_refused(self):
        result = self.analyze(self.mark + f'\nexports.parse = function () {{ return {self.TREE}; }};')
        self.assertEqual(result['status'], 'incompatible')
        self.assertIn('other modules (fs)', result['message'])
        self.assertFalse(self.marker.exists())

    def test_loading_a_project_file_next_to_the_parser_is_refused(self):
        result = self.analyze(f'require("./other.js");\nexports.parse = function () {{ return {self.TREE}; }};',
                              other_js=self.mark)
        self.assertEqual(result['status'], 'incompatible')
        self.assertIn('other modules (./other.js)', result['message'])
        self.assertFalse(self.marker.exists())

    def test_loading_a_module_while_parsing_is_refused(self):
        result = self.analyze(f'exports.parse = function () {{ {self.mark} return {self.TREE}; }};')
        self.assertEqual(result['status'], 'incompatible')
        self.assertIn('while parsing', result['message'])
        self.assertFalse(self.marker.exists())

    def test_a_refused_load_swallowed_during_initialization_is_still_reported(self):
        result = self.analyze(f'try {{ require("fs"); }} catch (error) {{}}\nexports.parse = function () {{ return {self.TREE}; }};')
        self.assertEqual(result['status'], 'incompatible')
        self.assertIn('other modules (fs)', result['message'])
        self.assertNotIn('while parsing', result['message'])

    def test_a_refused_load_that_the_parser_swallows_is_still_reported(self):
        result = self.analyze(f'exports.parse = function () {{ try {{ require("child_process"); }} catch (error) {{}} '
                              f'return {self.TREE}; }};')
        self.assertEqual(result['status'], 'incompatible')
        self.assertIn('child_process', result['message'])

    def test_the_parser_sees_no_process_or_buffer_globals(self):
        tree = self.TREE.replace('comments: [{start: 0, end: 7}]',
                                 "comments: typeof process === 'undefined' && typeof Buffer === 'undefined' ? [{start: 0, end: 7}] : []")
        result = self.analyze(f'exports.parse = function () {{ return {tree}; }};')
        self.assertEqual((result['status'], len(result['results']['0']['comments'])), ('ok', 1))


class Documentation(unittest.TestCase):
    def read(self, name):
        return (ROOT / 'docs' / name).read_text(encoding='utf-8')

    def test_the_analyzer_document_names_every_execution_entry_and_the_inventory_exit(self):
        text = self.read('analyzers.md')
        for phrase in ('## Where an analyzer runs', 'Stop hook', 'dune check --analyzers', 'dune policy syntax',
                       'adapter snapshot', 'inventory', 'exit 0', 'not an operating-system sandbox',
                       'changeReasons.analyzers', 'restore', 'rollback'):
            self.assertIn(phrase, text)

    def test_every_document_that_describes_analyzers_agrees_on_the_entries_and_the_proof(self):
        for name in ('cli.md', 'contracts.md', 'skill.md', 'usage.md', 'lifecycle.md'):
            with self.subTest(document=name):
                text = self.read(name)
                self.assertIn('analyzers.md', text)
        for name in ('cli.md', 'skill.md'):
            text = self.read(name)
            for phrase in ('dune check --analyzers', 'dune policy syntax'):
                self.assertIn(phrase, text)
        self.assertIn('`analyzers`', self.read('lifecycle.md'))
        self.assertIn('changeReasons.analyzers', self.read('skill.md'))


class Compatibility(Analyzers):
    CORE_TEXT = ("ADAPTER_SCHEMA = 1\nRULES = {'comments': {'contract': 2}}\n"
                 "ANALYZERS = {'js-family': {'contract': 1, 'suffixes': JS}}\n")

    def test_installed_core_analyzer_contracts_are_parsed_statically(self):
        self.assertEqual(lifecycle.parse_analyzers(self.CORE_TEXT.encode()), {'js-family': 1})
        self.assertEqual(lifecycle.parse_analyzers(b'ADAPTER_SCHEMA = 1\n'), {})
        self.assertEqual(lifecycle.parse_analyzers(core.Path(core.__file__).read_bytes()), {'js-family': 3})
        for text in ("ANALYZERS = dict()\n", "ANALYZERS = {'x': 1}\n", "ANALYZERS = {'x': {'contract': '1'}}\n",
                     "ANALYZERS = {'x': {'contract': 1.5}}\n", "ANALYZERS = {'x': {}}\n"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                lifecycle.parse_analyzers(text.encode())

    def info(self, analyzers):
        return {'contracts': {'comments': 2}, 'integrity': 'verified', 'adapterSchema': 1, 'analyzers': analyzers}

    def test_an_installed_core_without_the_pack_predicts_incompatible_never_current(self):
        self.adapter_with()
        policy = CORE.read_json(self.repo / '.dune-hook.json')
        proof = core.adapter(self.repo)[3]
        recorded = dict(proof)
        self.assertEqual(lifecycle.predicted(self.info({'js-family': 3}), policy, proof, recorded), 'current')
        self.assertEqual(lifecycle.predicted(self.info({'js-family': 3}), policy, proof, None), 'missing')
        self.assertEqual(lifecycle.predicted(self.info({'js-family': 3}), policy, proof, {**recorded, 'x': 'y'}), 'stale')
        self.assertEqual(lifecycle.predicted(self.info({'js-family': 1}), policy, proof, recorded), 'stale')
        self.assertEqual(lifecycle.predicted(self.info({'js-family': 2}), policy, proof, recorded), 'stale')
        for analyzers in ({}, None):
            self.assertEqual(lifecycle.predicted(self.info(analyzers), policy, proof, recorded),
                             'incompatible: installed Core does not support analyzers js-family')
        plain = {'schemaVersion': 1, 'rules': {'comments': {'base': self.base}}}
        CORE.save(self.repo / '.dune-hook.json', plain)
        plain_proof = core.adapter(self.repo)[3]
        self.assertEqual(lifecycle.predicted(self.info({}), plain, plain_proof, dict(plain_proof)), 'current')

    def test_compare_flags_a_changed_selection_for_review(self):
        self.adapter_with()
        before = self.git('rev-parse', 'HEAD')
        self.adapter_with({'js-family': {'parser': '@babel/parser', 'sha256': '2' * 64}})
        comparison = lifecycle.compare(self.repo, before, None)
        self.assertEqual([s['signal'] for s in comparison['reviewSignals']], ['analyzers-changed'])
        self.assertEqual(comparison['rules']['comments']['fields'][0]['field'], 'analyzers')

    def test_changing_a_selection_needs_an_explicit_reason(self):
        old = {'base': 'a' * 40}
        new = {**old, 'analyzers': PIN}
        self.assertEqual(proposals.field_risks('comments', old, new), ['analyzers'])
        self.assertEqual(proposals.field_risks('comments', new, new), [])
        self.assertEqual(proposals.field_risks('comments', new, {**new, 'analyzers': {'js-family': {**PIN['js-family'], 'sha256': '1' * 64}}}),
                         ['analyzers'])

    def test_the_lifecycle_report_for_an_installed_core_lists_its_analyzers(self):
        self.adapter_with()
        text = Path(core.__file__).read_text(encoding='utf-8')
        folder = self.home / 'releases' / core.digest(text.encode('utf-8'))
        folder.mkdir(parents=True)
        (folder / 'core.py').write_bytes(text.encode('utf-8'))
        state = {'schemaVersion': 1, 'agents': {'claude': {'path': str(self.directory / 'agent.json'), 'handler': {},
                                                           'core': str(folder / 'core.py')}}}
        CORE.save(self.home / 'installation.json', state)
        code, out, err = self.dune('policy', 'compat', '--project', self.repo)
        item = json.loads(out)['installedCores'][0]
        self.assertEqual((code, item['integrity'], item['analyzers']), (0, 'verified', {'js-family': 3}))
        self.assertEqual(item['predictedApproval'], 'missing')


class Review(Fixture):
    """Policy proposals may select an analyzer; reviewing one never executes it."""

    def test_enabling_an_analyzer_needs_a_reason_and_review_runs_nothing(self):
        self.commit_rules({'comments': {'base': self.base}}, 'plain comments')
        self.write('lib/new.js', '// comment\n')
        calls = []

        def spy(root, name, pins, workdir):
            calls.append(name)
            raise core.AnalyzerProblem('unavailable', 'review must never reach the analyzer')
        selected = {'base': self.base, 'analyzers': PIN}
        with patch.object(core, 'analyzer_command', spy):
            with self.assertRaisesRegex(ValueError, 'Explicit review reason required for analyzers'):
                self.review(self.proposal('modify', 'comments', selected, None, []))
            reasoned = self.review(self.proposal('modify', 'comments', selected, None, ['analyzers']))
        self.assertTrue(reasoned['ruleContractSupported'], reasoned)
        self.assertFalse(reasoned['enforceable'], 'an all-zero pin without a parser cannot be enforced')
        self.assertEqual(reasoned['explicitReviewReasons'], {'analyzers': REASON})
        self.assertEqual(reasoned['prospective']['unchecked'], ['lib/new.js'])
        self.assertFalse(reasoned['approvalGranted'])
        self.assertEqual(calls, [])
        self.assertEqual(CORE.read_json(self.repo / '.dune-hook.json')['rules']['comments'], {'base': self.base})

    def test_rollback_and_restore_name_the_analyzers_field_when_the_selection_differs(self):
        pinned, plain = {'base': self.base, 'analyzers': PIN}, {'base': self.base}
        selected = self.commit_rules({'comments': pinned, 'restrictedDelays': {'base': self.base}}, 'selects the analyzer')
        self.commit_rules({'comments': plain, 'restrictedDelays': {'base': self.base}}, 'plain comments')
        rollback = self.proposal('rollback', 'comments', pinned, selected, ['rollback'])
        with self.assertRaisesRegex(ValueError, 'reason required for analyzers'):
            self.review(rollback)
        reasoned = self.review(self.proposal('rollback', 'comments', pinned, selected, ['rollback', 'analyzers']))
        self.assertEqual(set(reasoned['explicitReviewReasons']), {'rollback', 'analyzers'})
        self.commit_rules({'restrictedDelays': {'base': self.base}}, 'comments removed')
        restore = self.proposal('restore', 'comments', pinned, selected, ['restore'])
        with self.assertRaisesRegex(ValueError, 'reason required for analyzers'):
            self.review(restore)
        restored = self.review(self.proposal('restore', 'comments', pinned, selected, ['restore', 'analyzers']))
        self.assertEqual(set(restored['explicitReviewReasons']), {'restore', 'analyzers'})


class RealParser(Analyzers):
    """The shipped pack against @babel/parser 7 under real node. A missing provision is a failure, never a skip."""

    def setUp(self):
        super().setUp()
        self.assertTrue((PARSER / 'package.json').is_file(), 'run `npm ci --ignore-scripts` in tests/parsers first')
        self.assertIsNotNone(shutil.which('node'), 'node must be on PATH')
        self.install(PARSER)
        self.rule = self.adapter_with(self.pin())
        self.rule['base'] = self.base

    def install(self, source, root=None):
        target = (root or self.repo) / 'node_modules' / '@babel' / 'parser'
        shutil.copytree(source, target, ignore=shutil.ignore_patterns('__pycache__'))
        return target

    def pin(self, root=None):
        report = core.parser_report(root or self.repo)['js-family:@babel/parser']
        self.assertTrue(report['available'], report)
        return {'js-family': {'parser': '@babel/parser', 'sha256': report['sha256']}}

    def lines(self, found):
        return [(item['file'], item['line']) for item in found]

    def test_the_parser_report_is_availability_metadata_without_execution(self):
        report = core.parser_report(self.repo)['js-family:@babel/parser']
        self.assertEqual((report['available'], report['file']), (True, 'node_modules/@babel/parser/lib/index.js'))
        self.assertEqual(report['sha256'], core.digest((self.repo / report['file']).read_bytes()))
        self.assertRegex(report['version'], r'^7\.')

    def test_comments_in_every_javascript_family_suffix_are_found_at_exact_lines(self):
        bodies = {
            'a.js': 'const a = 1;\n// line comment\n',
            'b.cjs': 'module.exports = 1; /* block */\n',
            'c.mjs': 'export const c = 1;\n\n// c\n',
            'd.jsx': 'const d = <div>{/* in jsx */}</div>;\n',
            'e.ts': 'const e: number = 1;\n// typed\n',
            'f.cts': 'export = 1;\n// cts\n',
            'g.mts': 'export const g: string = "g";\n// mts\n',
            'h.tsx': 'const h = <b>{1}</b>; // tsx\n',
        }
        for name, text in bodies.items():
            self.write('lib/' + name, text)
        found, unchecked, analysis = self.scan(self.rule)
        self.assertEqual(self.lines(found), [('lib/a.js', 2), ('lib/b.cjs', 1), ('lib/c.mjs', 3), ('lib/d.jsx', 1),
                                              ('lib/e.ts', 2), ('lib/f.cts', 2), ('lib/g.mts', 2), ('lib/h.tsx', 1)])
        self.assertEqual((unchecked, analysis['js-family']['status'], analysis['js-family']['files']), ([], 'ok', 8))

    def test_directives_licenses_and_compiler_comments_are_preserved(self):
        self.write('lib/keep.ts', textwrap.dedent('''\
            #!/usr/bin/env node
            'use strict';
            /// <reference types="node" />
            /** @license MIT */
            // SPDX-License-Identifier: MIT
            // Copyright 2026 Example
            //# sourceMappingURL=keep.js.map
            // @ts-ignore
            const a = /*#__PURE__*/ f();
            const b = 1;
            '''))
        self.assertEqual(self.scan(self.rule)[0], [])

    def test_stray_string_statements_and_non_directives_are_findings(self):
        self.write('lib/doc.js', '"use strict";\n"use client";\n"just a string";\nfunction f() {\n  "inner note";\n  return 1;\n}\n')
        found, _, _ = self.scan(self.rule)
        self.assertEqual(self.lines(found), [('lib/doc.js', 3), ('lib/doc.js', 5)])

    def test_pre_existing_comments_in_a_modified_file_are_not_blamed(self):
        self.write('lib/m.ts', 'const a = 1; // old\nconst b = 2;\n')
        self.commit('has an old comment')
        self.rule['base'] = self.git('rev-parse', 'HEAD')
        self.write('lib/m.ts', 'const a = 1; // old\nconst b = 3; // new\n')
        self.assertEqual(self.lines(self.scan(self.rule)[0]), [('lib/m.ts', 2)])

    def test_syntax_errors_are_findings_with_the_parser_message(self):
        self.write('lib/bad.js', 'const = ;\n')
        found, _, _ = self.scan(self.rule)
        self.assertRegex(core.render(found[0]), r'^lib/bad\.js: comments: cannot parse \(Unexpected token \(1:6\)\); fix the file$')
        self.write('lib/bad.js', 'const x = <div>;\n')
        self.assertIn('cannot parse', self.text(self.scan(self.rule)[0])[0])

    NAMES = ('a.js', 'a.cjs', 'a.mjs', 'a.jsx', 'a.ts', 'a.cts', 'a.mts', 'a.tsx')

    def accepted(self, text):
        files = [(str(index), name, text) for index, name in enumerate(self.NAMES)]
        result = core.run_analyzer(self.repo, 'js-family', self.pin(), 'comments', files, core.time.monotonic() + 60)
        self.assertEqual(result['status'], 'ok', result)
        return {name for index, name in enumerate(self.NAMES) if result['results'][str(index)]['status'] == 'ok'}

    def test_every_extension_parses_with_its_own_module_format_and_typescript_rules(self):
        everything = set(self.NAMES)
        typed = {'a.ts', 'a.cts', 'a.mts', 'a.tsx'}
        cases = [
            ('return 1;', {'a.cjs'}),
            ('await 1;', everything - {'a.cjs', 'a.cts'}),
            ('async function f() { await 1; }', everything),
            ('const f = async () => { for await (const x of y) { x; } };', everything),
            ('for await (const x of y) { x; }', everything - {'a.cjs', 'a.cts'}),
            ('var await = 1;', everything - {'a.mjs', 'a.mts'}),
            ('with (a) { b; }', everything - {'a.mjs', 'a.mts'}),
            ('import a from "x";', everything - {'a.cjs'}),
            ('export const a = 1;', everything - {'a.cjs'}),
            ('module.exports = 1;', everything),
            ('const m = import.meta;', everything - {'a.cjs', 'a.cts'}),
            ('const a = <string>b;', {'a.ts'}),
            ('const f = <T,>(x: T) => x;', typed),
            ('const a: number = 1;', typed),
            ('export = 1;', {'a.ts', 'a.cts', 'a.tsx'}),
            ('import fs = require("fs");', {'a.ts', 'a.cts', 'a.tsx'}),
            ('const a = <div/>;', {'a.jsx', 'a.tsx'}),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(self.accepted(text + ' // c\n'), expected)

    def test_module_format_violations_say_which_extension_forbids_them(self):
        files = [('0', 'a.mts', 'export = 1;\n'), ('1', 'a.cts', 'const m = import.meta;\n'), ('2', 'a.cjs', 'import a from "x";\n')]
        result = core.run_analyzer(self.repo, 'js-family', self.pin(), 'comments', files, core.time.monotonic() + 60)
        messages = {key: item.get('message') for key, item in result['results'].items()}
        self.assertEqual(messages['0'], 'CommonJS-only TypeScript syntax is not valid in a .mts file')
        self.assertEqual(messages['1'], 'import.meta is not valid in a .cts file')
        self.assertIn('sourceType', messages['2'])

    def test_the_stop_hook_end_to_end_with_the_real_parser(self):
        self.write('lib/new.ts', 'const a = 1; // added\n')
        self.approve()
        result = self.stop()
        self.assertEqual(result.get('decision'), 'block')
        self.assertIn('lib/new.ts:1: comments: remove this comment/docstring', result.get('reason', ''))
        self.write('lib/new.ts', 'const a = 1;\n')
        self.assertEqual(self.stop(), {})

    def test_a_changed_parser_file_stops_the_analysis_even_under_an_approved_adapter(self):
        self.write('lib/new.ts', 'const a = 1;\n')
        self.approve()
        self.assertEqual(self.stop(), {})
        parser = self.repo / 'node_modules' / '@babel' / 'parser' / 'lib' / 'index.js'
        parser.write_bytes(parser.read_bytes() + b'\n// tampered\n')
        result = self.stop()
        self.assertEqual(result.get('decision'), 'block')
        self.assertIn('analyzer js-family unavailable: the parser file changed: pinned', result.get('reason', ''))

    def test_the_parser_bytes_that_run_are_the_bytes_that_were_pinned(self):
        self.write('lib/new.ts', '// added\n')
        real = core.analyzer_command

        def late_swap(root, name, pins, workdir):
            command, parser = real(root, name, pins, workdir)
            file = Path(parser['file'])
            file.write_bytes(file.read_bytes() + b'\n// swapped after the pin check\n')
            return command, parser
        with patch.object(core, 'analyzer_command', late_swap):
            found, _, analysis = self.scan(self.rule)
        self.assertEqual(analysis['js-family']['status'], 'unavailable')
        self.assertIn('changed after its pin was checked', found[0]['message'])

    def test_missing_node_and_missing_parser_are_unavailable_never_a_pass(self):
        self.write('lib/new.ts', '// added\n')
        # Only the Node search sees the empty PATH: git, which the scan also needs, is still found as before.
        genuine = core.trusted_node
        with patch.object(core, 'trusted_node', lambda root, search=None: genuine(root, str(self.directory))):
            found, _, analysis = self.scan(self.rule)
        self.assertEqual((analysis['js-family']['status'], len(found)), ('unavailable', 1))
        self.assertIn('no trusted node executable was found', found[0]['message'])
        shutil.rmtree(self.repo / 'node_modules')
        found, _, analysis = self.scan(self.rule)
        self.assertEqual(analysis['js-family']['status'], 'unavailable')
        self.assertIn('is not installed in the project node_modules', found[0]['message'])

    def test_an_es_module_parser_is_incompatible_not_loaded(self):
        self.write('lib/new.ts', '// added\n')
        manifest = self.repo / 'node_modules' / '@babel' / 'parser' / 'package.json'
        info = json.loads(manifest.read_text(encoding='utf-8'))
        info['type'] = 'module'
        manifest.write_text(json.dumps(info), encoding='utf-8')
        found, _, analysis = self.scan(self.rule)
        self.assertEqual(analysis['js-family']['status'], 'incompatible')
        self.assertIn('is an ES module package', found[0]['message'])

    def test_package_metadata_must_identify_the_parser_and_stay_inside_it(self):
        self.write('lib/new.ts', '// added\n')
        manifest = self.repo / 'node_modules' / '@babel' / 'parser' / 'package.json'
        original = json.loads(manifest.read_text(encoding='utf-8'))
        (self.directory / 'outside.js').write_text('module.exports = {parse() {}};', encoding='utf-8')
        cases = [({'name': 'other'}, 'does not identify that package'), ({'version': 7}, 'does not identify that package'),
                 ({'main': '../../../../outside.js'}, 'missing or outside its package'),
                 ({'main': 'lib/absent.js'}, 'missing or outside its package'), ({'main': ''}, 'no usable main file'),
                 ({'main': 5}, 'no usable main file')]
        for change, message in cases:
            with self.subTest(change=change):
                manifest.write_text(json.dumps({**original, **change}), encoding='utf-8')
                found, _, analysis = self.scan(self.rule)
                self.assertEqual(analysis['js-family']['status'] in ('unavailable', 'incompatible'), True)
                self.assertIn(message, found[0]['message'])
        manifest.write_text('{"name": "@babel/parser", "name": "x"}', encoding='utf-8')
        self.assertIn('package.json is unusable', self.scan(self.rule)[0][0]['message'])

    def test_a_parser_reached_through_a_link_is_refused(self):
        self.write('lib/new.ts', '// added\n')
        outside = self.directory / 'outside'
        self.install(PARSER, outside)
        shutil.rmtree(self.repo / 'node_modules' / '@babel' / 'parser')
        link_directory(self.repo / 'node_modules' / '@babel' / 'parser', outside / 'node_modules' / '@babel' / 'parser')
        found, _, analysis = self.scan(self.rule)
        self.assertEqual(analysis['js-family']['status'], 'unavailable')
        self.assertIn('symbolic link or junction', found[0]['message'])

    def test_inherited_node_options_cannot_inject_code(self):
        self.write('lib/new.ts', '// added\n')
        with patch.dict(os.environ, {'NODE_OPTIONS': '--require ' + str(self.directory / 'absent.js'), 'NODE_PATH': str(self.directory)}):
            found, _, analysis = self.scan(self.rule)
        self.assertEqual((analysis['js-family']['status'], self.lines(found)), ('ok', [('lib/new.ts', 1)]))

    def test_normalized_syntax_equality_is_a_syntax_statement_not_equivalence(self):
        compare = lambda before, after: core.syntax_compare(self.repo, self.pin(), 'x.ts', before.encode(), after.encode())
        same = compare('const a = 1;\n', 'const   a = 1; // note\n/* more */\n"stray";\n')
        self.assertEqual((same['status'], same['equal']), ('ok', True))
        self.assertIs(compare('const a = 1;\n', 'const a = 2;\n')['equal'], False)
        self.assertIs(compare('f(a, b);\n', 'f(b, a);\n')['equal'], False)
        self.assertIs(compare('const a = 1;\n', 'let a = 1;\n')['equal'], False)
        crlf = compare('const a = 1;\r\nconst b = 2;\r\n', 'const a = 1;\nconst b = 2;\n')
        self.assertIs(crlf['equal'], True)
        self.assertEqual(len(same['beforeSyntaxSha256']), 64)
        broken = compare('const a = 1;\n', 'const = ;\n')
        self.assertEqual(broken['status'], 'parse-error')
        self.assertNotIn('equal', broken)
        self.assertIs(compare('x = "a";\n', 'x = "b";\n')['equal'], False)

    def test_staged_scan_reads_the_index_blob_with_the_real_parser(self):
        self.write('lib/s.ts', 'const s = 1; // staged\n')
        self.git('add', 'lib/s.ts')
        self.write('lib/s.ts', 'const s = 1;\n')
        found, _, _ = self.scan(self.rule, 'staged')
        self.assertEqual(self.lines(found), [('lib/s.ts', 1)])
        self.assertEqual(self.scan(self.rule)[0], [])

    def test_inventory_reports_pre_existing_comments_and_never_gates(self):
        self.write('lib/o.js', 'const o = 1; // old\n')
        self.commit('old comment')
        self.rule['base'] = self.git('rev-parse', 'HEAD')
        code, out, _ = self.dune('check', '--project', self.repo, '--mode', 'inventory')
        self.assertEqual(code, 0)
        self.approve()
        code, out, _ = self.dune('check', '--project', self.repo, '--mode', 'inventory', '--analyzers')
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual([(v['file'], v['line']) for v in report['rules']['comments']['violations']], [('lib/o.js', 1)])
