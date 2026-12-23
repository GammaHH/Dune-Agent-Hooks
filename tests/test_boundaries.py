"""Stage 7: the dependencyBoundaries rule.

Python imports are read with the standard library parser. JavaScript-family imports come through the Stage 6
analyzer protocol (capability `imports`): protocol faults and failure semantics are tested with a synthetic
analyzer, and one real integration uses the pinned CommonJS @babel/parser from tests/parsers. Nothing here installs
a dependency, calls a model, touches live settings or grants an approval other than the typed `dune approve` step.
"""
import copy
import json
import shutil
import sys
import textwrap

from test_analyzers import PARSER, Analyzers, CORE, REASON, core, patch, proposals
from test_lifecycle import Fixture

RULE = 'dependencyBoundaries'
UI_CORE = {'name': 'ui-core', 'from': ['src/ui/*'], 'forbid': ['src/core/*'], 'allow': ['src/core/api.py']}
WEB_DATA = {'name': 'web-data', 'from': ['web/*'], 'forbid': ['data/*']}
PIN = {'js-family': {'parser': '@babel/parser', 'sha256': '0' * 64}}

# A synthetic analyzer that reads `IMPORT <specifier> [kind]` and `DYNAMIC` lines instead of JavaScript.
IMPORTS = textwrap.dedent('''
    import json, sys
    from pathlib import Path
    mode = sys.argv[1]
    request = json.load(sys.stdin)
    parser = request['parser']
    with Path(__file__).with_name('seen.log').open('a') as log:
        log.write(request['capability'] + ' ' + ','.join(file['name'] for file in request['files']) + '\\n')

    def result(file):
        text = file['text']
        if 'SYNTAX' in text:
            return {'id': file['id'], 'status': 'parse-error', 'message': 'synthetic syntax error'}
        edges = []
        for number, line in enumerate(text.split('\\n'), 1):
            words = line.split()
            if line.startswith('IMPORT '):
                edges.append({'specifier': words[1], 'line': number, 'kind': words[2] if len(words) > 2 else 'import',
                              'literal': True})
            elif line.startswith('DYNAMIC'):
                edges.append({'specifier': None, 'line': number, 'kind': 'dynamic-import', 'literal': False})
        return {'id': file['id'], 'status': 'ok', 'imports': edges}

    response = {'protocol': 1, 'analyzer': {'id': 'js-family', 'version': '1.1.0',
                'parser': {key: parser[key] for key in ('name', 'version', 'sha256')}},
                'results': [result(file) for file in request['files']]}
    first = response['results'][0]
    edge = {'specifier': './x', 'line': 1, 'kind': 'import', 'literal': True}
    if mode == 'bad-kind':
        first['imports'] = [dict(edge, kind='bogus')]
    elif mode == 'literal-mismatch':
        first['imports'] = [dict(edge, specifier=None)]
    elif mode == 'dynamic-literal-mismatch':
        first['imports'] = [dict(edge, literal=False)]
    elif mode == 'line-range':
        first['imports'] = [dict(edge, line=9999)]
    elif mode == 'zero-line':
        first['imports'] = [dict(edge, line=0)]
    elif mode == 'bool-line':
        first['imports'] = [dict(edge, line=True)]
    elif mode == 'extra-result':
        first['extra'] = 1
    elif mode == 'extra-field':
        first['imports'] = [dict(edge, extra=1)]
    elif mode == 'missing-field':
        first['imports'] = [{key: value for key, value in edge.items() if key != 'kind'}]
    elif mode == 'not-list':
        first['imports'] = 'x'
    elif mode == 'bool-literal':
        first['imports'] = [dict(edge, literal=1)]
    elif mode == 'non-string':
        first['imports'] = [dict(edge, specifier=5)]
    elif mode == 'comment-shaped':
        response['results'][0] = {'id': first['id'], 'status': 'ok', 'syntaxHash': None, 'comments': [], 'preserved': []}
    elif mode == 'nonzero':
        sys.stderr.write('synthetic crash\\n')
        sys.exit(1)
    elif mode == 'report':
        print(json.dumps({'protocol': 1, 'status': 'unavailable', 'message': 'synthetic parser is missing'}))
        sys.exit(3)
    elif mode == 'report-incompatible':
        print(json.dumps({'protocol': 1, 'status': 'incompatible', 'message': 'synthetic parser is too old'}))
        sys.exit(3)
    elif mode == 'not-json':
        print('not json')
        sys.exit(0)
    print(json.dumps(response))
''')


class Boundaries(Analyzers):
    """Repositories with a Python tree under src/ and a TypeScript tree under web/ and data/."""

    def setUp(self):
        super().setUp()
        self.script.write_text(IMPORTS, encoding='utf-8')
        self.files({'src/core/__init__.py': '', 'src/core/engine.py': 'X = 1\n', 'src/core/engine2.py': 'Y = 1\n',
                    'src/core/api.py': 'Z = 1\n', 'src/ui/__init__.py': '', 'src/other/x.py': 'import os\n',
                    'data/store.ts': 'export const x = 1\n', 'web/index.ts': 'export const i = 1\n',
                    'web/lib/index.ts': 'export const j = 1\n', 'web/old.ts': 'IMPORT ../data/store.ts\n'})
        self.commit('tree')
        self.rebase()

    def files(self, mapping):
        for name, text in mapping.items():
            self.write(name, text)

    def rebase(self):
        self.base = self.git('rev-parse', 'HEAD')

    def rule(self, boundaries=(UI_CORE,), pins=None, **extra):
        value = {'base': self.base, 'roots': ['src'], 'aliases': {'@/': 'web'}, 'boundaries': copy.deepcopy(list(boundaries))}
        if pins is not None:
            value['analyzers'] = copy.deepcopy(pins)
        value.update(extra)
        return value

    def check(self, rule, mode='normal', run=True, module=core):
        advisories, analysis = [], {}
        found, unchecked = module.scan_source(self.repo, rule, mode, RULE, advisories, analysis, run)
        return found, advisories, unchecked, analysis

    def lines(self, found):
        return sorted((item['file'], item['line']) for item in found)

    def messages(self, found):
        return [item['message'] for item in found]

    def seen(self):
        log = self.script.with_name('seen.log')
        return log.read_text(encoding='utf-8').splitlines() if log.exists() else []

    def adapter_rule(self, rule):
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {RULE: rule}})
        self.commit('adapter')


class Validation(Boundaries):
    def accepted(self, **change):
        value = self.rule(pins=PIN)
        value.update(change)
        for module in (core, CORE):
            module.validate_rules({RULE: value})

    def rejected(self, pattern='.', **change):
        value = self.rule(pins=PIN)
        value.update(change)
        with self.assertRaises(ValueError, msg=str(change)):
            core.validate_rules({RULE: value})
        with self.assertRaises(ValueError):
            CORE.validate_rules({RULE: value})

    def test_a_complete_configuration_is_accepted_by_both_loaders(self):
        self.accepted()
        self.accepted(include=['src/*'], exclude=['src/gen/*'], onUnresolved='block', roots=['.', 'src/lib'])
        core.validate_rules({RULE: {'base': self.base, 'boundaries': [UI_CORE]}})
        core.validate_rules({RULE: {'base': 'a' * 64, 'boundaries': [{'name': 'a', 'from': ['x'], 'forbid': ['y']}]}})

    def test_the_catalog_and_contracts_declare_the_rule(self):
        self.assertEqual(core.RULES[RULE]['contract'], 1)
        self.assertEqual(core.RULES[RULE]['modes'], core.MODES)
        self.assertEqual(core.RULES[RULE]['onUnresolved'], core.UNCHECKED_POLICIES)
        code, out, err = self.dune('rules')
        entry = json.loads(out)['rules'][RULE]
        self.assertEqual((code, entry['contract'], entry['executesProjectCode'], entry['onUnresolvedDefault']), (0, 1, False, 'report'))
        self.assertEqual(entry['analyzedWithAnalyzer'], list(core.JS_FAMILY))

    def test_structure_is_validated_exactly(self):
        for bad in ({'boundaries': []}, {'boundaries': 'x'}, {'boundaries': [{}]}, {'base': 'abc'}, {'base': 'A' * 40},
                    {'onUnresolved': 'ignore'}, {'onUnresolved': True}, {'roots': []}, {'roots': 'src'}, {'roots': ['a', 'a']},
                    {'aliases': {}}, {'aliases': ['x']}, {'include': []}, {'include': ['a', 'a']}, {'exclude': 'x'},
                    {'analyzers': {}}, {'analyzers': {'other': PIN['js-family']}}):
            with self.subTest(bad=bad):
                self.rejected(**bad)
        for key in ('base', 'boundaries'):
            value = self.rule()
            del value[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                core.validate_rules({RULE: value})
        with self.assertRaises(ValueError):
            core.validate_rules({RULE: {**self.rule(), 'unknown': 1}})

    def test_each_boundary_needs_a_unique_safe_name_and_scoped_patterns(self):
        good = {'name': 'a', 'from': ['x/*'], 'forbid': ['y/*']}
        for bad in ({**good, 'name': ''}, {**good, 'name': '-a'}, {**good, 'name': 'a b'}, {**good, 'name': 'a' * 65},
                    {**good, 'name': 5}, {**good, 'extra': 1}, {**good, 'allow': []}, {**good, 'from': []},
                    {**good, 'forbid': ['y', 'y']}, {**good, 'from': 'x'}, {k: v for k, v in good.items() if k != 'from'},
                    {k: v for k, v in good.items() if k != 'forbid'}, {k: v for k, v in good.items() if k != 'name'}, 'x'):
            with self.subTest(bad=bad):
                self.rejected(boundaries=[bad])
        self.accepted(boundaries=[{**good, 'name': 'a' * 64}])
        self.rejected(boundaries=[good, dict(good)])

    def test_patterns_roots_and_aliases_cannot_leave_the_project(self):
        for bad in ('/abs', '../x', 'a/../b', 'a\\b', 'c:/x', 'a\x00b', 'x' * 301, ''):
            with self.subTest(pattern=bad):
                self.rejected(boundaries=[{**UI_CORE, 'forbid': [bad]}])
                self.rejected(include=[bad])
        for bad in ('/abs', '../x', 'a/*', 'a?b', 'a\\b'):
            with self.subTest(root=bad):
                self.rejected(roots=[bad])
                self.rejected(aliases={'@/': bad})
        for bad in ('', '.rel', './x', 'a' * 101):
            with self.subTest(prefix=bad):
                self.rejected(aliases={bad: 'web'})
        self.accepted(roots=['.'], aliases={'~': '.'})

    def test_list_sizes_have_exact_bounds(self):
        limits = core.BOUNDARY_LIMITS
        names = [{'name': f'b{i}', 'from': ['x'], 'forbid': ['y']} for i in range(limits['boundaries'] + 1)]
        self.accepted(boundaries=names[:limits['boundaries']])
        self.rejected(boundaries=names)
        patterns = [f'p{i}/*' for i in range(limits['patterns'] + 1)]
        self.accepted(include=patterns[:limits['patterns']])
        self.rejected(include=patterns)
        aliases = {f'@{i}/': 'web' for i in range(limits['aliases'] + 1)}
        self.accepted(aliases=dict(list(aliases.items())[:limits['aliases']]))
        self.rejected(aliases=aliases)
        roots = [f'r{i}' for i in range(limits['roots'] + 1)]
        self.accepted(roots=roots[:limits['roots']])
        self.rejected(roots=roots)

    def test_analyzer_selection_uses_the_same_pin_rules_and_names_its_owner(self):
        for bad in ({'js-family': {'parser': '@babel/parser', 'sha256': 'a' * 63}}, {'js-family': {'parser': 'x', 'sha256': 'a' * 64}},
                    {'js-family': {'parser': '@babel/parser'}}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'rules.dependencyBoundaries.analyzers'):
                core.validate_rules({RULE: self.rule(pins=bad)})
        with self.assertRaisesRegex(ValueError, 'rules.comments.analyzers'):
            core.validate_rules({'comments': {'base': self.base, 'analyzers': {'x': {}}}})

    def test_the_rule_adds_no_contract_but_a_selection_binds_the_analyzer_into_the_proof(self):
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {RULE: self.rule()}})
        plain = core.adapter(self.repo)[3]
        self.assertNotIn('dune:rule-contracts', plain)
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {RULE: self.rule(pins=PIN)}})
        selected = core.adapter(self.repo)[3]
        self.assertEqual(selected.get('dune:rule-contracts'), core.digest(core.encode({'analyzer:js-family': 3})))
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {
            RULE: self.rule(pins=PIN), 'comments': {'base': self.base, 'analyzers': PIN}}})
        both = core.adapter(self.repo)[3]
        self.assertEqual(both.get('dune:rule-contracts'), core.digest(core.encode({'comments': 2, 'analyzer:js-family': 3})))
        self.assertEqual(CORE.adapter(self.repo)[3], both)


class PythonScans(Boundaries):
    def test_every_python_import_form_that_crosses_a_boundary_is_found(self):
        self.write('src/ui/page.py', textwrap.dedent('''\
            import core.engine
            from core import engine
            from core.engine import X
            from ..core import engine2
            import importlib
            importlib.import_module('core.engine')
            __import__('core.engine')
            from core import api
            import core.api
            '''))
        for module in (core, CORE):
            found, advisories, unchecked, _ = self.check(self.rule(), module=module)
            self.assertEqual(self.lines(found), [('src/ui/page.py', n) for n in (1, 2, 3, 4, 6, 7)])
            self.assertEqual((advisories, unchecked), ([], []))
        found = self.check(self.rule())[0]
        self.assertEqual([item['rule'] for item in found], [RULE] * 6)
        self.assertIn("boundary ui-core forbids importing src/core/engine.py (import 'core.engine')", self.messages(found)[0])
        self.assertIn("(import-from 'core')", self.messages(found)[1])
        self.assertIn("(dynamic-import 'core.engine')", self.messages(found)[4])
        self.assertIn('approved interface', found[0]['fix'])

    def test_the_shared_interface_is_allowed_and_the_reverse_direction_is_not_forbidden(self):
        self.write('src/ui/page.py', 'from core import api\nimport core.api\nfrom core.api import Z\n')
        self.write('src/core/engine.py', 'import ui.page\nfrom ui import page\n')
        self.assertEqual(self.check(self.rule())[0], [])
        rule = self.rule([UI_CORE, {'name': 'core-ui', 'from': ['src/core/*'], 'forbid': ['src/ui/*']}])
        self.assertEqual(self.lines(self.check(rule)[0]), [('src/core/engine.py', 1), ('src/core/engine.py', 2)])

    def test_files_outside_every_from_scope_and_external_imports_are_ignored(self):
        self.write('src/other/x.py', 'import core.engine\nimport os, json, requests\nfrom core import engine\n')
        self.write('src/ui/page.py', 'import os, json, requests\nimport numpy.linalg\nfrom collections import abc\n')
        found, advisories, unchecked, _ = self.check(self.rule())
        self.assertEqual((found, advisories, unchecked), ([], [], []))

    def test_without_the_declared_source_root_the_same_import_is_external(self):
        self.write('src/ui/page.py', 'import core.engine\n')
        self.assertEqual(self.lines(self.check(self.rule())[0]), [('src/ui/page.py', 1)])
        without = self.rule()
        del without['roots']
        self.assertEqual(self.check(without)[0], [])
        self.assertEqual(self.lines(self.check(self.rule(roots=['.', 'src']))[0]), [('src/ui/page.py', 1)])

    def test_from_import_binds_the_module_member_else_the_module_never_a_guessed_prefix(self):
        self.write('src/ui/page.py', 'from core.engine import missing_name\nfrom core import not_a_module\nfrom core.nothing import x\nimport core.engine.deep\n')
        found, advisories, _, _ = self.check(self.rule())
        self.assertEqual(self.lines(found), [('src/ui/page.py', 1), ('src/ui/page.py', 2)])
        self.assertIn('src/core/engine.py', self.messages(found)[0])
        self.assertIn('src/core/__init__.py', self.messages(found)[1])
        self.assertEqual(advisories, [])

    def test_unresolved_relative_and_dynamic_imports_are_advisory_by_default_and_block_on_request(self):
        self.write('src/ui/page.py', textwrap.dedent('''\
            from .... import q
            from ... import z
            import importlib
            importlib.import_module(name)
            importlib.import_module('.rel')
            __import__()
            '''))
        found, advisories, unchecked, _ = self.check(self.rule())
        self.assertEqual(found, [])
        self.assertEqual(sorted(item['line'] for item in advisories), [1, 2, 4, 5, 6])
        self.assertTrue(all(item['rule'] == RULE and item['file'] == 'src/ui/page.py' for item in advisories))
        self.assertIn('non-literal specifier', next(i['message'] for i in advisories if i['line'] == 4))
        self.assertIn('cannot resolve', next(i['message'] for i in advisories if i['line'] == 5))
        blocking, quiet, _, _ = self.check(self.rule(onUnresolved='block'))
        self.assertEqual(sorted(item['line'] for item in blocking), [1, 2, 4, 5, 6])
        self.assertEqual(quiet, [])
        self.assertEqual(self.check(self.rule(onUnresolved='report'))[0], [])

    def test_a_pre_existing_edge_is_baseline_a_new_edge_or_new_file_is_not(self):
        self.write('src/ui/old.py', 'import core.engine\n')
        self.commit('legacy violation')
        self.rebase()
        self.assertEqual(self.check(self.rule())[0], [])
        self.write('src/ui/old.py', 'import core.engine\nvalue = 1\nimport core.engine\n')
        self.assertEqual(self.lines(self.check(self.rule())[0]), [('src/ui/old.py', 3)],
                         'a second occurrence of an already tolerated edge is a new occurrence')
        self.write('src/ui/old.py', 'import core.engine\nfrom core import engine2\n')
        self.assertEqual(self.lines(self.check(self.rule())[0]), [('src/ui/old.py', 2)])
        self.write('src/ui/old.py', 'import core.engine\n')
        self.write('src/ui/new.py', 'import core.engine\n')
        self.assertEqual(self.lines(self.check(self.rule())[0]), [('src/ui/new.py', 1)])

    def test_a_moved_file_is_checked_again_because_location_is_the_rule(self):
        self.write('src/ui/old.py', 'import core.engine\n')
        self.commit('legacy violation')
        self.rebase()
        self.git('mv', 'src/ui/old.py', 'src/ui/moved.py')
        self.assertEqual(self.lines(self.check(self.rule())[0]), [('src/ui/moved.py', 1)])

    def test_a_file_moved_into_scope_is_judged_by_its_new_location(self):
        self.write('src/other/x.py', 'import core.engine\n')
        self.commit('outside scope')
        self.rebase()
        self.assertEqual(self.check(self.rule())[0], [])
        self.git('mv', 'src/other/x.py', 'src/ui/x.py')
        self.assertEqual(self.lines(self.check(self.rule())[0]), [('src/ui/x.py', 1)])

    def test_a_baseline_unresolved_import_is_not_reported_again_but_a_new_one_is(self):
        self.write('src/ui/old.py', 'import importlib\nimportlib.import_module(name)\n')
        self.commit('dynamic')
        self.rebase()
        self.write('src/ui/old.py', 'import importlib\nimportlib.import_module(name)\nx = 1\n')
        self.assertEqual(self.check(self.rule(onUnresolved='block'))[0], [])
        self.write('src/ui/old.py', 'import importlib\nimportlib.import_module(name)\n__import__(other)\n')
        self.assertEqual(self.lines(self.check(self.rule(onUnresolved='block'))[0]), [('src/ui/old.py', 3)],
                         'a second non-literal dynamic import is a new occurrence, not the baseline one')
        self.write('src/ui/old.py', 'import importlib\nimportlib.import_module(name)\nfrom ... import z\n')
        self.assertEqual(self.lines(self.check(self.rule(onUnresolved='block'))[0]), [('src/ui/old.py', 3)])

    def test_unchanged_files_and_a_committed_change_follow_the_base_not_the_working_tree(self):
        self.write('src/ui/page.py', 'import core.engine\n')
        self.commit('violation committed after the base')
        found = self.check(self.rule())[0]
        self.assertEqual(self.lines(found), [('src/ui/page.py', 1)])
        self.write('src/ui/page.py', 'x = 1\n')
        found = self.check(self.rule())[0]
        self.assertEqual(self.lines(found), [('src/ui/page.py', 1)])
        self.assertIn('(committed in HEAD)', self.messages(found)[0])
        self.rebase()
        self.assertEqual(self.check(self.rule())[0], [])

    def test_staged_scans_read_the_index_blob_and_inventory_ignores_the_base(self):
        self.write('src/ui/old.py', 'import core.engine\n')
        self.commit('legacy')
        self.rebase()
        self.write('src/ui/page.py', 'import core.engine\n')
        self.git('add', 'src/ui/page.py')
        self.write('src/ui/page.py', 'x = 1\n')
        self.write('src/ui/loose.py', 'import core.engine\n')
        self.assertEqual(self.lines(self.check(self.rule(), 'staged')[0]), [('src/ui/page.py', 1)])
        self.assertEqual(self.check(self.rule())[0][0]['file'], 'src/ui/loose.py')
        inventory = self.check(self.rule(), 'inventory')[0]
        self.assertEqual(self.lines(inventory), [('src/ui/loose.py', 1), ('src/ui/old.py', 1)])
        self.assertEqual({item['scope'] for item in inventory}, {'inventory'})
        self.assertEqual({item['scope'] for item in self.check(self.rule(), 'staged')[0]}, {'staged'})
        with self.assertRaisesRegex(ValueError, 'Unknown check mode'):
            self.check(self.rule(), 'weekly')

    def test_include_and_exclude_scope_the_governed_files(self):
        self.files({'src/ui/a.py': 'import core.engine\n', 'src/ui/gen/b.py': 'import core.engine\n'})
        self.assertEqual(self.lines(self.check(self.rule())[0]), [('src/ui/a.py', 1), ('src/ui/gen/b.py', 1)])
        self.assertEqual(self.lines(self.check(self.rule(exclude=['src/ui/gen/*']))[0]), [('src/ui/a.py', 1)])
        self.assertEqual(self.lines(self.check(self.rule(include=['src/ui/gen/*']))[0]), [('src/ui/gen/b.py', 1)])

    def test_unparseable_python_and_nul_bytes_block_and_a_missing_base_is_reported(self):
        self.write('src/ui/bad.py', 'import (\n')
        self.write('src/ui/nul.py', 'import core.engine\0\n')
        found = self.check(self.rule())[0]
        self.assertEqual(self.lines(found), [('src/ui/bad.py', None), ('src/ui/nul.py', None)])
        self.assertIn('cannot parse', self.messages(found)[0])
        self.assertIn('NUL byte', self.messages(found)[1])
        missing = self.check(self.rule(base='f' * 40))[0]
        self.assertEqual([item['file'] for item in missing], ['.dune-hook.json'])
        self.assertIn('is unavailable', missing[0]['message'])

    def test_a_file_importing_itself_and_repeated_lines_are_reported_once_each(self):
        self.write('src/core/engine.py', 'import core.engine\n')
        rule = self.rule([{'name': 'self', 'from': ['src/core/*'], 'forbid': ['src/core/*']}])
        self.assertEqual(self.check(rule)[0], [])
        self.write('src/ui/page.py', 'import core.engine\nimport core.engine\n')
        self.assertEqual(self.lines(self.check(self.rule())[0]), [('src/ui/page.py', 1), ('src/ui/page.py', 2)])

    def test_two_boundaries_report_independently_and_a_boundary_allow_does_not_leak(self):
        rule = self.rule([UI_CORE, {'name': 'strict', 'from': ['src/ui/*'], 'forbid': ['src/core/api.py']}])
        self.write('src/ui/page.py', 'import core.api\nimport core.engine\n')
        found = self.check(rule)[0]
        self.assertEqual([(i['line'], i['message'].split()[1]) for i in found], [(1, 'strict'), (2, 'ui-core')])

    def test_imports_that_do_not_match_a_forbid_pattern_are_never_findings(self):
        self.files({'src/ui/helper.py': 'H = 1\n', 'src/ui/page.py': 'import ui.helper\nfrom ui import helper\nimport core.api\n'})
        self.assertEqual(self.check(self.rule())[0], [])

    def test_a_relative_import_climbing_above_the_source_tree_is_unresolved_even_when_a_package_exists_there(self):
        self.files({'src/__init__.py': '', 'src/ui/page.py': 'from .... import q\nfrom ... import z\n'})
        advisories = self.check(self.rule())[1]
        self.assertEqual(sorted(item['line'] for item in advisories), [1, 2])

    def test_each_boundary_applies_only_to_its_own_from_scope(self):
        self.files({'src/ui/helper.py': 'H = 1\n', 'src/ui/page.py': 'import ui.helper\n'})
        rule = self.rule([UI_CORE, {'name': 'other-ui', 'from': ['src/other/*'], 'forbid': ['src/ui/*']}])
        self.assertEqual(self.check(rule)[0], [])
        self.write('src/other/x.py', 'import ui.helper\n')
        found = self.check(rule)[0]
        self.assertEqual([(i['file'], i['message'].split()[1]) for i in found], [('src/other/x.py', 'other-ui')])

    def test_the_python_pack_needs_no_analyzer_node_or_approval(self):
        self.write('src/ui/page.py', 'import core.engine\n')
        with patch.object(core, 'analyzer_command', side_effect=AssertionError('no analyzer may start')):
            found, _, _, analysis = self.check(self.rule(), run=False)
        self.assertEqual(self.lines(found), [('src/ui/page.py', 1)])
        self.assertEqual(analysis, {})


class JavaScriptScans(Boundaries):
    def setUp(self):
        super().setUp()
        self.synthetic()

    def test_unauthorized_or_unselected_javascript_stays_unchecked_and_says_so(self):
        self.write('web/a.ts', 'IMPORT ../data/store.ts\n')
        found, advisories, unchecked, analysis = self.check(self.rule([WEB_DATA], pins=PIN), run=False)
        self.assertEqual((found, unchecked), ([], ['web/a.ts']))
        self.assertEqual(self.seen(), [])
        self.assertIn('not checked', advisories[0]['message'])
        self.assertEqual(analysis['js-family']['status'], 'not-run')
        found, advisories, unchecked, analysis = self.check(self.rule([WEB_DATA]), run=True)
        self.assertEqual((found, unchecked, analysis), ([], ['web/a.ts'], {}))
        self.assertEqual(len(advisories), 1)
        self.assertEqual(self.seen(), [])

    def test_unchecked_files_are_only_those_inside_a_from_scope_and_reported_once(self):
        self.files({'web/a.ts': 'x', 'web/b.tsx': 'y', 'elsewhere/c.ts': 'z'})
        found, advisories, unchecked, _ = self.check(self.rule([WEB_DATA]), run=False)
        self.assertEqual(unchecked, ['web/a.ts', 'web/b.tsx'])
        self.assertEqual(len(advisories), 2)

    def test_authorized_resolution_covers_relative_alias_extension_index_and_swaps(self):
        self.files({'data/mod.ts': 'a', 'data/sub/index.ts': 'b', 'data/c.mts': 'c', 'data/d.tsx': 'd', 'data/e.json': '{}'})
        self.write('web/a.ts', textwrap.dedent('''\
            IMPORT ../data/store
            IMPORT ../data/store.ts
            IMPORT ../data/mod.js
            IMPORT ../data/sub
            IMPORT ../data/c.mjs
            IMPORT ../data/d.jsx
            IMPORT ../data/e.json
            IMPORT @/lib
            IMPORT #data/store
            IMPORT @/data/store
            IMPORT react
            IMPORT @scope/pkg
            IMPORT ./missing
            IMPORT ../../outside
            DYNAMIC
            '''))
        rule = self.rule([WEB_DATA], pins=PIN, aliases={'@/': 'web', '#data/': 'data', '@/data/': 'data'})
        found, advisories, unchecked, analysis = self.check(rule)
        targets = [m.split(' importing ')[1].split(' (')[0] for m in self.messages(found)]
        self.assertEqual(targets, ['data/store.ts', 'data/store.ts', 'data/mod.ts', 'data/sub/index.ts', 'data/c.mts',
                                   'data/d.tsx', 'data/e.json', 'data/store.ts', 'data/store.ts'])
        self.assertEqual([i['line'] for i in found], [1, 2, 3, 4, 5, 6, 7, 9, 10])
        self.assertEqual(sorted(i['line'] for i in advisories), [13, 14, 15])
        self.assertEqual((unchecked, analysis['js-family']['status']), ([], 'ok'))

    def test_alias_and_relative_specifiers_never_leave_the_project_or_match_external_packages(self):
        self.write('web/a.ts', 'IMPORT ../../data/store.ts\nIMPORT /data/store.ts\nIMPORT data/store.ts\n')
        found, advisories, _, _ = self.check(self.rule([WEB_DATA], pins=PIN))
        self.assertEqual(found, [])
        self.assertEqual(sorted(i['line'] for i in advisories), [1])

    def test_only_governed_changed_files_are_sent_and_each_file_once(self):
        self.files({'web/a.ts': 'IMPORT ../data/store.ts\n', 'web/b.ts': 'IMPORT ../data/store.ts\n\n',
                    'elsewhere/c.ts': 'IMPORT ../data/store.ts\n', 'web/skip.ts': 'IMPORT ../data/store.ts\n'})
        found = self.check(self.rule([WEB_DATA], pins=PIN, exclude=['web/skip.ts']))[0]
        self.assertEqual(self.lines(found), [('web/a.ts', 1), ('web/b.ts', 1)])
        sent = [name for line in self.seen() for name in line.split(' ', 1)[1].split(',')]
        self.assertEqual(sorted(sent), ['web/a.ts', 'web/b.ts'])
        self.assertTrue(all(line.startswith('imports ') for line in self.seen()))

    def test_a_pre_existing_javascript_edge_is_baseline_a_new_one_is_not(self):
        self.write('web/old.ts', 'IMPORT ../data/store.ts\nIMPORT ../web/lib\n')
        self.assertEqual(self.check(self.rule([WEB_DATA], pins=PIN))[0], [])
        self.write('web/old.ts', 'IMPORT ../data/store.ts\nIMPORT ../data/store\n')
        self.assertEqual(self.lines(self.check(self.rule([WEB_DATA], pins=PIN))[0]), [('web/old.ts', 2)],
                         'a second import of an already tolerated target is a new occurrence')
        self.files({'data/other.ts': 'o'})
        self.write('web/old.ts', 'IMPORT ../data/store.ts\nIMPORT ../data/other.ts\n')
        self.assertEqual(self.lines(self.check(self.rule([WEB_DATA], pins=PIN))[0]), [('web/old.ts', 2)])
        self.assertEqual(self.lines(self.check(self.rule([WEB_DATA], pins=PIN), 'inventory')[0]),
                         [('web/old.ts', 1), ('web/old.ts', 2)])

    def test_files_identical_to_the_base_are_never_sent(self):
        self.assertEqual(self.check(self.rule([WEB_DATA], pins=PIN))[0], [])
        self.assertEqual(self.seen(), [])

    def test_a_selected_authorized_analyzer_that_fails_blocks_every_governed_file_never_a_pass(self):
        self.files({'web/a.ts': 'IMPORT ../data/store.ts\n', 'web/b.ts': 'x'})
        for mode, status in (('nonzero', 'failed'), ('report', 'unavailable'), ('report-incompatible', 'incompatible'),
                             ('not-json', 'invalid-output')):
            with self.subTest(mode=mode):
                self.synthetic(mode)
                found, advisories, unchecked, analysis = self.check(self.rule([WEB_DATA], pins=PIN))
                self.assertEqual(self.lines(found), [('web/a.ts', None), ('web/b.ts', None)])
                self.assertTrue(all(f'analyzer js-family {status}:' in m for m in self.messages(found)), self.messages(found))
                self.assertEqual((unchecked, analysis['js-family']['status']), ([], status))
        self.synthetic('report')
        fix = self.check(self.rule([WEB_DATA], pins=PIN))[0][0]['fix']
        self.assertIn('rules.dependencyBoundaries.analyzers', fix)
        self.assertNotIn('rules.comments.analyzers', fix)

    def test_protocol_violations_in_the_imports_response_are_invalid_output(self):
        self.write('web/a.ts', 'IMPORT ../data/store.ts\n')
        for mode in ('bad-kind', 'literal-mismatch', 'dynamic-literal-mismatch', 'line-range', 'zero-line', 'bool-line',
                     'extra-field', 'extra-result', 'missing-field', 'not-list', 'bool-literal', 'non-string', 'comment-shaped'):
            with self.subTest(mode=mode):
                self.synthetic(mode)
                found = self.check(self.rule([WEB_DATA], pins=PIN))[0]
                self.assertEqual(self.lines(found), [('web/a.ts', None)])
                self.assertIn('analyzer js-family invalid-output:', self.messages(found)[0])

    def test_parse_errors_block_and_a_failing_javascript_analyzer_does_not_hide_python_findings(self):
        self.files({'web/a.ts': 'SYNTAX', 'src/ui/page.py': 'import core.engine\n'})
        found = self.check(self.rule([UI_CORE, WEB_DATA], pins=PIN))[0]
        self.assertEqual(self.lines(found), [('src/ui/page.py', 1), ('web/a.ts', None)])
        self.assertIn('cannot parse (synthetic syntax error)', self.messages(found)[1])
        self.synthetic('nonzero')
        found = self.check(self.rule([UI_CORE, WEB_DATA], pins=PIN))[0]
        self.assertEqual(self.lines(found), [('src/ui/page.py', 1), ('web/a.ts', None)])
        self.assertIn('analyzer js-family failed', self.messages(found)[1])

    def test_unresolved_javascript_specifiers_follow_the_unresolved_policy(self):
        self.write('web/a.ts', 'IMPORT ./nowhere\nDYNAMIC\n')
        found, advisories, _, _ = self.check(self.rule([WEB_DATA], pins=PIN))
        self.assertEqual((found, sorted(i['line'] for i in advisories)), ([], [1, 2]))
        found, advisories, _, _ = self.check(self.rule([WEB_DATA], pins=PIN, onUnresolved='block'))
        self.assertEqual((self.lines(found), advisories), ([('web/a.ts', 1), ('web/a.ts', 2)], []))

    def test_crlf_and_utf8_bom_files_report_the_same_lines(self):
        self.files({'web/a.ts': 'x\r\nIMPORT ../data/store.ts\r\n'})
        self.assertEqual(self.lines(self.check(self.rule([WEB_DATA], pins=PIN))[0]), [('web/a.ts', 2)])
        (self.repo / 'web' / 'a.ts').write_bytes(b'\xef\xbb\xbfIMPORT ../data/store.ts\n')
        self.assertEqual(self.lines(self.check(self.rule([WEB_DATA], pins=PIN))[0]), [('web/a.ts', 1)])
        (self.repo / 'web' / 'a.ts').write_bytes(b'IMPORT \xff\n')
        self.assertIn('not valid UTF-8', self.check(self.rule([WEB_DATA], pins=PIN))[0][0]['message'])
        (self.repo / 'web' / 'a.ts').write_bytes(b'IMPORT ../data/store.ts\0\n')
        self.assertIn('NUL byte', self.check(self.rule([WEB_DATA], pins=PIN))[0][0]['message'])


class Authorization(Boundaries):
    """Selection is the adapter's, authorization is an approved proof, and read-only paths execute nothing."""

    def setUp(self):
        super().setUp()
        self.write('web/a.ts', 'IMPORT ../data/store.ts\n')
        self.write('src/ui/page.py', 'import core.engine\n')
        self.adapter_rule(self.rule([UI_CORE, WEB_DATA], pins=PIN))
        self.synthetic()

    def test_the_stop_hook_runs_nothing_until_the_adapter_is_approved(self):
        self.assertIn('requires explicit adapter approval', self.stop().get('stopReason', ''))
        self.assertEqual(self.calls, [])

    def test_the_approved_stop_hook_blocks_on_python_and_javascript_edges_and_clears_when_fixed(self):
        self.approve()
        result = self.stop()
        self.assertEqual(result.get('decision'), 'block')
        reason = result.get('reason', '')
        self.assertIn('src/ui/page.py:1: dependencyBoundaries: boundary ui-core forbids importing src/core/engine.py', reason)
        self.assertIn('web/a.ts:1: dependencyBoundaries: boundary web-data forbids importing data/store.ts', reason)
        self.assertEqual(self.calls, ['ok'])
        self.write('web/a.ts', 'IMPORT ./lib\n')
        self.write('src/ui/page.py', 'import core.api\n')
        self.commit('fix')
        self.assertEqual(self.stop(), {})

    def test_a_failing_analyzer_blocks_the_stop_hook_even_without_edge_violations(self):
        self.write('src/ui/page.py', 'import core.api\n')
        self.approve()
        self.synthetic('nonzero')
        result = self.stop()
        self.assertEqual(result.get('decision'), 'block')
        self.assertIn('web/a.ts: dependencyBoundaries: analyzer js-family failed:', result.get('reason', ''))

    def test_unresolved_imports_are_advisory_in_the_stop_hook_unless_the_rule_blocks(self):
        self.write('src/ui/page.py', 'import core.api\nimport importlib\nimportlib.import_module(name)\n')
        self.write('web/a.ts', 'IMPORT ./lib\n')
        self.commit('only unresolved imports remain')
        self.approve()
        result = self.stop()
        self.assertNotIn('decision', result)
        self.assertIn('src/ui/page.py:3: dependencyBoundaries: cannot resolve a dynamic-import with a non-literal specifier', result['systemMessage'])

    def test_check_never_runs_the_analyzer_unless_asked_and_approved(self):
        code, out, _ = self.dune('check', '--project', self.repo)
        report = json.loads(out)
        entry = report['rules'][RULE]
        self.assertEqual((code, report['executed']), (1, 'no project-controlled program'))
        self.assertEqual([v['file'] for v in entry['violations']], ['src/ui/page.py'])
        self.assertEqual((entry['unchecked'], entry['onUnresolved']), (['web/a.ts'], 'report'))
        self.assertIn('not checked', entry['advisories'][0]['message'])
        self.assertEqual(entry['analyzers']['js-family']['status'], 'not-run')
        code, out, err = self.dune('check', '--project', self.repo, '--analyzers')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('must be approved first', err)
        self.assertEqual(self.calls, [])
        self.approve()
        code, out, _ = self.dune('check', '--project', self.repo, '--analyzers')
        report = json.loads(out)
        self.assertEqual(code, 1)
        self.assertIn('pinned analyzers js-family', report['executed'])
        self.assertEqual(sorted(v['file'] for v in report['rules'][RULE]['violations']), ['src/ui/page.py', 'web/a.ts'])
        self.assertEqual(self.calls, ['ok'])

    def test_check_exit_codes_follow_the_mode(self):
        self.assertEqual(self.dune('check', '--project', self.repo)[0], 1)
        self.assertEqual(self.dune('check', '--project', self.repo, '--mode', 'inventory')[0], 0)
        self.git('add', '-A')
        self.assertEqual(self.dune('check', '--project', self.repo, '--mode', 'staged')[0], 1)

    def test_discovery_and_review_never_execute_the_analyzer(self):
        self.approve()
        discovery = proposals.discover(self.repo, self.home)
        self.assertIs(discovery['projectProgramsExecuted'], False)
        self.assertEqual(discovery['completeness'], 'complete')
        self.assertTrue(discovery['capabilities'][RULE]['selected'])
        self.assertEqual(self.calls, [])

    def test_the_approval_text_discloses_that_project_code_will_run(self):
        code, out, _ = self.dune('approve', '--agent', 'claude', '--project', self.repo, answers=['no'])
        self.assertEqual(code, 1)
        self.assertIn('EXECUTES PROJECT CODE: analyzer js-family runs node with @babel/parser file sha256 ' + '0' * 64, out)
        self.assertIn('boundary ui-core:', out)
        self.assertIn("rule contracts: {'dependencyBoundaries': 1}", out)

    def test_analyzer_discovery_and_syntax_see_a_selection_owned_by_the_boundary_rule(self):
        code, out, err = self.dune('policy', 'analyzers', '--project', self.repo)
        report = json.loads(out)
        self.assertEqual((code, list(report['selected'])), (0, ['js-family']))
        self.assertEqual(report['analyzers']['js-family']['capabilities'], ['comments', 'syntax', 'imports'])
        self.assertEqual(self.calls, [])

    def test_changing_the_pin_or_a_boundary_makes_the_approval_stale(self):
        self.approve()
        self.assertEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'current')
        self.adapter_rule(self.rule([UI_CORE], pins=PIN))
        self.assertNotEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'current')
        self.assertIn('requires explicit adapter approval', self.stop().get('stopReason', ''))


class Review(Fixture):
    """Policy proposals may add or change boundaries; reviewing one never executes an analyzer."""

    def files(self, mapping):
        for name, text in mapping.items():
            self.write(name, text)

    def draft(self, action, configuration, reasons=()):
        value = self.proposal(action, RULE, configuration, None, list(reasons))
        value.update(include=configuration.get('include', ['*']), exclude=configuration.get('exclude', []),
                     approvedBaseline=configuration['base'])
        return value

    def test_adding_a_rule_reports_prospective_findings_and_executes_nothing(self):
        self.commit_rules({'comments': {'base': self.base}}, 'comments')
        self.files({'src/ui/page.py': 'import core.engine\n', 'src/core/engine.py': 'X = 1\n', 'src/core/__init__.py': '',
                    'src/ui/__init__.py': '', 'web/a.ts': 'x'})
        configuration = {'base': self.base, 'roots': ['src'], 'boundaries': [UI_CORE, WEB_DATA], 'analyzers': PIN}
        calls = []

        def spy(root, name, pins, workdir):
            calls.append(name)
            raise core.AnalyzerProblem('unavailable', 'review must never reach the analyzer')
        with patch.object(core, 'analyzer_command', spy):
            result = self.review(self.draft('add', configuration))
        self.assertTrue(result['ruleContractSupported'], result)
        self.assertFalse(result['enforceable'], 'an all-zero pin without a parser cannot be enforced')
        self.assertEqual(calls, [])
        self.assertFalse(result['approvalGranted'])
        prospective = result['prospective']
        self.assertEqual(len(prospective['violations']), 1)
        self.assertIn('src/ui/page.py:1: dependencyBoundaries', prospective['violations'][0])
        self.assertIn('web/a.ts', json.dumps(prospective['advisories']))
        self.assertNotIn(RULE, CORE.read_json(self.repo / '.dune-hook.json').get('rules', {}))

    def test_changing_boundaries_scope_or_resolution_needs_an_explicit_reason(self):
        original = {'base': self.base, 'boundaries': [UI_CORE]}
        self.commit_rules({RULE: original}, 'boundaries')
        for key, value in (('boundaries', [UI_CORE, WEB_DATA]), ('roots', ['src']), ('aliases', {'@/': 'web'}),
                           ('onUnresolved', 'block'), ('exclude', ['src/ui/gen/*']), ('analyzers', PIN)):
            changed = {**original, key: value}
            with self.subTest(field=key):
                with self.assertRaisesRegex(ValueError, f'Explicit review reason required for {key}'):
                    self.review(self.draft('modify', changed))
                reasoned = self.review(self.draft('modify', changed, [key]))
                self.assertTrue(reasoned['ruleContractSupported'])
                self.assertEqual(reasoned['enforceable'], key != 'analyzers')
                self.assertEqual(reasoned['explicitReviewReasons'], {key: REASON})

    def test_unknown_or_malformed_configurations_are_rejected_before_any_check(self):
        self.commit_rules({'comments': {'base': self.base}}, 'comments')
        for bad in ({'base': self.base}, {'base': self.base, 'boundaries': []}, {'base': self.base, 'boundaries': [UI_CORE], 'x': 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.review(self.draft('add', bad))

    def test_scope_metadata_must_match_the_effective_rule(self):
        self.commit_rules({'comments': {'base': self.base}}, 'comments')
        configuration = {'base': self.base, 'boundaries': [UI_CORE], 'exclude': ['src/ui/gen/*']}
        value = self.draft('add', configuration)
        value['exclude'] = []
        with self.assertRaisesRegex(ValueError, 'Proposal scope/baseline metadata differs'):
            self.review(value)

    def test_the_lifecycle_treats_the_rule_as_source_scoped(self):
        from dune_hooks import lifecycle
        self.assertIn(RULE, lifecycle.SOURCE_RULES)
        self.commit_rules({RULE: {'base': self.base, 'boundaries': [UI_CORE]}}, 'one')
        first = self.git('rev-parse', 'HEAD')
        self.commit_rules({RULE: {'base': self.base, 'boundaries': [UI_CORE, WEB_DATA], 'analyzers': PIN,
                                  'exclude': ['x/*']}}, 'two')
        comparison = self.policy('compare', '--from', first)
        signals = {item['signal'] for item in comparison['reviewSignals']}
        self.assertTrue({'exclude-added', 'analyzers-changed'} <= signals, signals)


class RealParser(Boundaries):
    """The shipped pack against @babel/parser 7 under real node. A missing provision is a failure, never a skip."""

    def setUp(self):
        super().setUp()
        self.assertTrue((PARSER / 'package.json').is_file(), 'run `npm ci --ignore-scripts` in tests/parsers first')
        self.assertIsNotNone(shutil.which('node'), 'node must be on PATH')
        shutil.copytree(PARSER, self.repo / 'node_modules' / '@babel' / 'parser', ignore=shutil.ignore_patterns('__pycache__'))
        report = core.parser_report(self.repo)['js-family:@babel/parser']
        self.assertTrue(report['available'], report)
        self.pins = {'js-family': {'parser': '@babel/parser', 'sha256': report['sha256']}}

    def real(self, **extra):
        return self.rule([WEB_DATA], pins=self.pins, **extra)

    def test_every_static_import_form_is_extracted_with_exact_lines_and_kinds(self):
        self.write('web/forms.ts', textwrap.dedent('''\
            import a from '../data/store';
            import type { T } from '../data/store';
            export { x } from '../data/store';
            export * from '../data/store';
            import eq = require('../data/store');
            const r = require('../data/store');
            const d = import('../data/store');
            const t = require(`../data/store`);
            type U = import('../data/store').x;
            import '../data/store';
            export const keep = 1;
            '''))
        found, advisories, unchecked, analysis = self.check(self.real())
        self.assertEqual([item['line'] for item in found], list(range(1, 11)))
        kinds = [m.split(' (')[1].split(' ')[0] for m in self.messages(found)]
        self.assertEqual(kinds, ['import', 'import', 'export', 'export', 'import-equals', 'require', 'dynamic-import',
                                 'require', 'import-type', 'import'])
        self.assertEqual((advisories, unchecked, analysis['js-family']['status']), ([], [], 'ok'))

    def test_jsx_tsx_and_commonjs_files_are_parsed_by_suffix(self):
        self.files({'web/a.jsx': "import s from '../data/store.ts';\nexport const A = () => <div />;\n",
                    'web/b.tsx': "import s from '../data/store.ts';\nexport const B = () => <div />;\n",
                    'web/c.cjs': "const s = require('../data/store.ts');\n", 'web/d.mjs': "import s from '../data/store.ts';\n",
                    'web/e.cts': "const s = require('../data/store.ts');\n", 'web/f.mts': "import s from '../data/store.ts';\n",
                    'web/g.js': "import s from '../data/store.ts';\n"})
        found = self.check(self.real())[0]
        self.assertEqual(self.lines(found), [(f'web/{n}', 1) for n in ('a.jsx', 'b.tsx', 'c.cjs', 'd.mjs', 'e.cts', 'f.mts', 'g.js')])

    def test_dynamic_and_template_specifiers_are_literal_only_when_fully_static(self):
        self.write('web/a.ts', "import(name);\nrequire(`../data/${name}`);\nimport(`../data/store`);\nrequire(1);\nrequire();\n")
        found, advisories, _, _ = self.check(self.real())
        self.assertEqual([item['line'] for item in found], [3])
        self.assertEqual(sorted(i['line'] for i in advisories), [1, 2, 4])

    def test_a_local_function_named_require_is_still_a_require_call_by_documented_limit(self):
        self.write('web/a.ts', "function f(require) { return require('../data/store'); }\n")
        self.assertEqual([item['line'] for item in self.check(self.real())[0]], [1])

    def test_baseline_with_the_real_parser_and_comments_do_not_change_edges(self):
        self.write('web/old.ts', "import a from '../data/store';\nexport const k = 1;\n")
        self.commit('legacy typescript')
        self.rebase()
        self.write('web/old.ts', "import a from '../data/store';\n// a comment is not an import: import b from '../data/other';\nexport const k = 1;\n")
        self.assertEqual(self.check(self.real())[0], [])
        self.write('web/old.ts', "import a from '../data/store';\nimport z from '../data/zeta';\n")
        self.files({'data/zeta.ts': 'z'})
        self.assertEqual(self.lines(self.check(self.real())[0]), [('web/old.ts', 2)])

    def test_syntax_errors_and_type_syntax_in_plain_javascript_are_findings(self):
        self.write('web/bad.ts', "import { from '../data/store';\n")
        self.write('web/plain.js', "const x: number = 1;\nimport a from '../data/store';\n")
        found = self.check(self.real())[0]
        self.assertEqual(self.lines(found), [('web/bad.ts', None), ('web/plain.js', None)])
        self.assertTrue(all('cannot parse (' in m for m in self.messages(found)), self.messages(found))

    def test_the_stop_hook_end_to_end_with_the_real_parser(self):
        self.write('web/a.ts', "import a from '../data/store';\n")
        self.adapter_rule(self.real())
        self.approve()
        result = self.stop()
        self.assertEqual(result.get('decision'), 'block')
        self.assertIn('web/a.ts:1: dependencyBoundaries: boundary web-data forbids importing data/store.ts', result.get('reason', ''))
        self.write('web/a.ts', "import a from './lib';\n")
        self.commit('fix')
        self.assertEqual(self.stop(), {})

    def test_a_changed_parser_file_stops_the_analysis_even_under_an_approved_adapter(self):
        self.write('web/a.ts', "import a from './lib';\n")
        self.adapter_rule(self.real())
        self.approve()
        parser = self.repo / 'node_modules' / '@babel' / 'parser' / 'lib' / 'index.js'
        parser.write_bytes(parser.read_bytes() + b'\n// tampered\n')
        result = self.stop()
        self.assertEqual(result.get('decision'), 'block')
        self.assertIn('dependencyBoundaries: analyzer js-family', result.get('reason', ''))
        self.assertIn('web/a.ts', result.get('reason', ''))

    def test_comment_and_import_capabilities_share_one_selection_without_interference(self):
        self.write('web/a.ts', "import a from '../data/store'; // note\n")
        rule = {'schemaVersion': 1, 'rules': {RULE: self.real(), 'comments': {'base': self.base, 'analyzers': self.pins}}}
        CORE.save(self.repo / '.dune-hook.json', rule)
        self.commit('both')
        self.approve()
        reason = self.stop().get('reason', '')
        self.assertIn('web/a.ts:1: comments: remove this comment/docstring', reason)
        self.assertIn('web/a.ts:1: dependencyBoundaries: boundary web-data', reason)


class Compatibility(Boundaries):
    def test_an_installed_core_without_the_rule_predicts_incompatible_never_current(self):
        from dune_hooks import lifecycle
        info = {'contracts': {'comments': 2}, 'integrity': 'verified', 'adapterSchema': 1, 'analyzers': {'js-family': 1}}
        policy = {'schemaVersion': 1, 'rules': {RULE: self.rule()}}
        result = lifecycle.predicted(info, policy, {}, None)
        self.assertTrue(str(result).startswith('incompatible: installed Core does not support dependencyBoundaries'), result)

    def test_a_core_that_supports_the_rule_but_not_the_pack_is_incompatible_for_a_selection(self):
        from dune_hooks import lifecycle
        info = {'contracts': {RULE: 1}, 'integrity': 'verified', 'adapterSchema': 1, 'analyzers': {}}
        policy = {'schemaVersion': 1, 'rules': {RULE: self.rule(pins=PIN)}}
        result = lifecycle.predicted(info, policy, {}, None)
        self.assertTrue(str(result).startswith('incompatible: installed Core does not support analyzers'), result)


if __name__ == '__main__':
    import unittest
    unittest.main()
