"""Acceptance remediation wave 2, Track B: DAH-B-01 .. DAH-B-04 and the residual risks of the static resolver.

Every class names a defect that reproduced on PR #18's head f6e521f and pins the corrected behavior with the synthetic
analyzer of test_boundaries (it reads `IMPORT <specifier>` lines), so nothing here needs Node, a parser, a model, live
settings or an approval store other than the sandboxed one of the fixture.
"""
import unittest
from pathlib import Path

import test_boundaries as tb
from test_boundaries import Boundaries, PIN, RULE, UI_CORE, WEB_DATA, core, patch

SECRET = 'src/core/secret.py'
FORBID_DATA = {'name': 'web-data', 'from': ['web/*'], 'forbid': ['data/*']}


class Js(Boundaries):
    """A fixture whose JavaScript importers are read by the synthetic analyzer."""

    def setUp(self):
        super().setUp()
        self.synthetic('ok')
        self.script.write_text(tb.IMPORTS, encoding='utf-8')
        self.calls.clear()
        log = self.script.with_name('seen.log')
        if log.exists():
            log.unlink()

    def check_js(self, boundaries=(WEB_DATA,), mode='normal', **extra):
        return self.check(self.rule(list(boundaries), pins=PIN, **extra), mode)


class HeadSnapshot(Js):
    """B-01: HEAD is a snapshot of its own. A target that changed in HEAD re-judges importers whose bytes are the base's."""

    def tolerated_importer(self, text='from core import secret\n'):
        """`from core import secret` resolves to src/core/__init__.py while secret.py is absent: tolerated at the base."""
        self.write('src/ui/a.py', text)
        self.commit('importer of a module that does not exist yet')
        self.rebase()
        self.assertEqual(self.check(self.rule())[0], [], 'tolerated at the approved base')

    def commit_secret_then_delete_it_from_the_working_tree(self):
        self.write(SECRET, 'S = 1\n')
        self.commit('add the forbidden module')
        (self.repo / SECRET).unlink()

    def test_an_uncommitted_deletion_does_not_hide_a_forbidden_edge_committed_in_head(self):
        self.tolerated_importer()
        self.commit_secret_then_delete_it_from_the_working_tree()
        found = self.check(self.rule())[0]
        self.assertEqual(self.lines(found), [('src/ui/a.py', 1)])
        self.assertIn(f'forbids importing {SECRET}', found[0]['message'])
        self.assertTrue(found[0]['message'].endswith(' (committed in HEAD)'), found[0]['message'])

    def test_the_same_holds_when_the_importer_is_also_edited_in_the_working_tree(self):
        self.tolerated_importer()
        self.commit_secret_then_delete_it_from_the_working_tree()
        self.write('src/ui/a.py', 'from core import secret\nvalue = 1\n')
        found = self.check(self.rule())[0]
        self.assertEqual([(i['file'], i['line'], i['message'].endswith(' (committed in HEAD)')) for i in found],
                         [('src/ui/a.py', 1, True)], 'the working tree resolves to the tolerated edge; HEAD does not')

    def test_a_forbidden_module_that_is_still_present_is_one_finding_not_two(self):
        self.tolerated_importer()
        self.write(SECRET, 'S = 1\n')
        self.commit('add the forbidden module')
        found = self.check(self.rule())[0]
        self.assertEqual([(i['file'], i['message'].endswith(' (committed in HEAD)')) for i in found], [('src/ui/a.py', False)],
                         'the same occurrence in both snapshots is one finding, named for the working tree')

    def test_a_committed_removal_that_shifts_an_import_is_judged_even_when_the_working_tree_restores_it(self):
        forbid_x = {'name': 'web-x', 'from': ['web/*'], 'forbid': ['data/x/*']}
        self.files({'data/x.ts': 'export const a = 1\n', 'data/x/index.ts': 'export const b = 1\n', 'web/imp.ts': 'IMPORT ../data/x\n'})
        self.commit('shadowed index')
        self.rebase()
        rule = self.rule([forbid_x], pins=PIN)
        self.assertEqual(self.check(rule)[0], [])
        (self.repo / 'data' / 'x.ts').unlink()
        self.commit('remove the shadowing file')
        self.write('data/x.ts', 'export const a = 1\n')
        found = self.check(rule)[0]
        self.assertEqual([(i['file'], i['message'].endswith(' (committed in HEAD)')) for i in found], [('web/imp.ts', True)])
        self.assertIn('forbids importing data/x/index.ts', found[0]['message'])

    def test_staged_mode_judges_the_index_snapshot_the_same_way(self):
        self.tolerated_importer()
        self.write(SECRET, 'S = 1\n')
        self.git('add', SECRET)
        self.assertEqual(self.lines(self.check(self.rule(), 'staged')[0]), [('src/ui/a.py', 1)])

    def test_head_is_not_judged_again_when_nothing_changed_in_it(self):
        self.tolerated_importer()
        with patch.object(core, 'python_imports', wraps=core.python_imports) as spy:
            self.assertEqual(self.check(self.rule())[0], [])
        self.assertEqual(spy.call_count, 0, 'no importer is re-read when no file of HEAD changed')
        self.assertEqual(self.check_js()[0], [])
        self.assertEqual(self.seen(), [], 'no analyzer ran for a tree that did not change')

    def test_a_javascript_importer_is_judged_against_head_too(self):
        self.write('web/imp.ts', 'IMPORT ../data/late\n')
        self.commit('importer of a file that does not exist yet')
        self.rebase()
        self.assertEqual(self.check_js()[0], [])
        self.write('data/late.ts', 'export const late = 1\n')
        self.commit('add the forbidden target')
        (self.repo / 'data' / 'late.ts').unlink()
        found = self.check_js()[0]
        self.assertEqual([(i['file'], i['message'].endswith(' (committed in HEAD)')) for i in found], [('web/imp.ts', True)])

    def test_inventory_has_no_head_snapshot(self):
        self.tolerated_importer()
        self.commit_secret_then_delete_it_from_the_working_tree()
        self.assertEqual([m for m in self.messages(self.check(self.rule(), 'inventory')[0]) if 'HEAD' in m], [])


class ResolvableAssets(Js):
    """B-02: whatever the resolver can return as a target, appearing or disappearing re-judges the importers that name it."""

    ASSETS = (('data/secret.css', '../data/secret.css'), ('data/icon.svg', '../data/icon.svg'),
              ('data/view.vue', '../data/view.vue'), ('data/blob.bin', '../data/blob.bin'),
              ('data/noext', '../data/noext'), ('data/styles/theme.scss', '../data/styles/theme.scss'),
              ('data/schema.graphql', '../data/schema.graphql'))

    def test_the_resolver_reaches_each_asset_by_its_written_name(self):
        for asset, specifier in self.ASSETS:
            with self.subTest(asset=asset):
                edge = {'specifier': specifier, 'literal': True}
                self.assertEqual(core.javascript_target('web/a.ts', edge, {}, frozenset({asset})), ('internal', asset))

    def test_a_new_forbidden_asset_re_judges_an_unchanged_importer_that_names_it(self):
        for asset, specifier in self.ASSETS:
            with self.subTest(asset=asset):
                importer = f'web/imp_{abs(hash(asset)) % 10 ** 6}.ts'
                self.write(importer, f'IMPORT {specifier}\n')
                self.commit(f'importer of {asset}')
                self.rebase()
                self.assertEqual([f for f in self.check_js()[0] if f['file'] == importer], [])
                self.write(asset, 'asset\n')
                found = [f for f in self.check_js()[0] if f['file'] == importer]
                self.assertEqual(self.lines(found), [(importer, 1)])
                self.assertIn(f'forbids importing {asset}', found[0]['message'])
                (self.repo / asset).unlink()

    def test_the_disappearance_of_an_asset_re_judges_the_importer_that_named_it(self):
        for asset, specifier in self.ASSETS:
            with self.subTest(asset=asset):
                importer = f'web/gone_{abs(hash(asset)) % 10 ** 6}.ts'
                self.write(asset, 'asset\n')
                self.write(importer, f'IMPORT {specifier}\n')
                self.commit(f'importer and asset {asset}')
                self.rebase()
                (self.repo / asset).unlink()
                found = [f for f in self.check_js(onUnresolved='block')[0] if f['file'] == importer]
                self.assertEqual(self.lines(found), [(importer, 1)])
                self.assertIn('cannot resolve', found[0]['message'])

    def test_an_asset_that_cannot_create_a_hit_never_sends_an_importer(self):
        # DAH-B-05: a forbidden asset re-judges every importer in scope (test_dah_b05); one that matches no forbid pattern
        # and was not removed cannot change any edge and sends nothing.
        self.write('web/styles/other.css', 'a\n')
        self.write('docs/other.svg', 'a\n')
        (self.repo / 'data' / 'store.ts').write_text('export const x = 1\n', encoding='utf-8')
        self.assertEqual(self.check_js()[0], [])
        self.assertEqual(self.seen(), [], 'the new assets match no forbid pattern, so no unchanged importer needed analysis')

    def test_python_importers_do_not_care_about_assets(self):
        self.write('src/core/notes.txt', 'n\n')
        with patch.object(core, 'python_imports', wraps=core.python_imports) as spy:
            self.assertEqual(self.check(self.rule())[0], [])
        self.assertEqual(spy.call_count, 0)

    def test_an_importable_target_keeps_its_broad_rule(self):
        self.write('web/imp.ts', 'IMPORT ../data/late\n')
        self.commit('importer')
        self.rebase()
        self.write('data/late.ts', 'export const late = 1\n')
        self.assertEqual(self.lines(self.check_js()[0]), [('web/imp.ts', 1)])


class BaselineParseFailure(Js):
    """B-03: an identical pre-existing parse failure is not a new effect; a new one, a read failure and an analyzer failure are."""

    def python_setup(self):
        self.write('src/ui/weird.py', 'x = 1\0\n')
        self.write('src/ui/bad.py', 'def (:\n')
        self.commit('pre-existing unparsable files')
        self.rebase()

    def test_an_unchanged_file_with_a_nul_byte_is_not_blocked_by_an_unrelated_deletion(self):
        self.python_setup()
        (self.repo / 'src' / 'other' / 'x.py').unlink()
        self.assertEqual(self.check(self.rule())[0], [])

    def test_an_unchanged_syntax_error_is_still_tolerated_on_a_recheck(self):
        self.python_setup()
        (self.repo / 'src' / 'other' / 'x.py').unlink()
        self.assertEqual([f for f in self.check(self.rule())[0] if f['file'] == 'src/ui/bad.py'], [])

    def test_a_newly_introduced_nul_byte_or_syntax_error_blocks(self):
        self.write('src/ui/ok.py', 'import os\n')
        self.commit('fine')
        self.rebase()
        self.write('src/ui/ok.py', 'import os\0\n')
        found = self.check(self.rule())[0]
        self.assertEqual([(f['file'], 'NUL byte' in f['message']) for f in found], [('src/ui/ok.py', True)])
        self.write('src/ui/ok.py', 'import (\n')
        found = self.check(self.rule())[0]
        self.assertEqual([(f['file'], 'cannot parse' in f['message']) for f in found], [('src/ui/ok.py', True)])

    def test_a_changed_file_that_already_had_a_nul_byte_still_blocks(self):
        self.python_setup()
        self.write('src/ui/weird.py', 'x = 2\0\n')
        found = self.check(self.rule())[0]
        self.assertEqual([(f['file'], 'NUL byte' in f['message']) for f in found], [('src/ui/weird.py', True)])

    def test_an_unreadable_file_is_a_read_failure_whether_or_not_it_changed(self):
        self.write('src/ui/locked.py', 'import os\n')
        self.commit('fine')
        self.rebase()
        genuine = core.project_file

        def locked(root, name):
            if name == 'src/ui/locked.py':
                raise OSError('synthetic: permission denied')
            return genuine(root, name)
        with patch.object(core, 'project_file', locked):
            found = self.check(self.rule())[0]
        self.assertEqual([(f['file'], 'cannot read' in f['message']) for f in found], [('src/ui/locked.py', True)])

    def test_a_javascript_nul_byte_is_tolerated_only_while_the_bytes_are_the_bases(self):
        self.write('web/zero.ts', 'IMPORT ../x\0\n')
        self.commit('pre-existing nul')
        self.rebase()
        (self.repo / 'data' / 'store.ts').unlink()
        found = [f for f in self.check_js(onUnresolved='block')[0] if f['file'] == 'web/zero.ts']
        self.assertEqual(found, [])
        self.write('web/zero.ts', 'IMPORT ../x\0\n// edited\n')
        found = [f for f in self.check_js(onUnresolved='block')[0] if f['file'] == 'web/zero.ts']
        self.assertEqual(len(found), 1)
        self.assertIn('NUL byte', found[0]['message'])

    def test_an_analyzer_failure_for_an_unchanged_importer_is_never_tolerated(self):
        (self.repo / 'data' / 'store.ts').unlink()
        self.synthetic('nonzero')
        found = self.check_js(onUnresolved='block')[0]
        self.assertTrue(found and all('analyzer js-family failed' in m for m in self.messages(found)), self.messages(found))


class PythonRoots(Boundaries):
    """B-04: an absolute import of a project file outside the configured roots is unresolved, never silently external."""

    def rule_roots(self, **extra):
        return self.rule([UI_CORE], roots=['src'], **extra)

    def run_importer(self, text, **extra):
        self.write('src/ui/a.py', text)
        return self.check(self.rule_roots(**extra))

    def test_an_import_of_a_project_file_outside_the_roots_is_reported_as_unresolved(self):
        for text in ('import src.core.engine\n', 'from src.core import engine\n', 'from src.core.engine import X\n'):
            with self.subTest(text=text):
                found, advisories, _, _ = self.run_importer(text)
                self.assertEqual(found, [], 'by default unresolved is an advisory')
                self.assertEqual([a['file'] for a in advisories], ['src/ui/a.py'])
                self.assertIn('outside the configured roots', advisories[0]['message'])

    def test_blocking_mode_blocks_it(self):
        found, advisories, _, _ = self.run_importer('import src.core.engine\n', onUnresolved='block')
        self.assertEqual(self.lines(found), [('src/ui/a.py', 1)])
        self.assertIn('outside the configured roots', found[0]['message'])
        self.assertEqual(advisories, [])

    def test_the_declared_roots_keep_their_meaning_and_are_not_widened(self):
        found, advisories, _, _ = self.run_importer('import core.engine\n')
        self.assertEqual(self.lines(found), [('src/ui/a.py', 1)], 'a configured root still resolves and is judged')
        edge = {'literal': True, 'level': 0, 'kind': 'import', 'parts': ['src', 'core', 'engine'], 'name': None}
        universe = frozenset({'src/core/engine.py'})
        self.assertEqual(core.python_target('src/ui/a.py', edge, ['src'], universe), ('outside-roots', None))
        self.assertEqual(core.python_target('src/ui/a.py', edge, ['.'], universe), ('internal', 'src/core/engine.py'))

    def test_a_project_local_module_beside_the_roots_is_unresolved_not_external(self):
        self.write('tools/helper.py', 'H = 1\n')
        self.write('helper.py', 'H = 2\n')
        for text in ('import tools.helper\n', 'import helper\n'):
            with self.subTest(text=text):
                found, advisories, _, _ = self.run_importer(text)
                self.assertEqual(found, [])
                self.assertEqual(len(advisories), 1)

    def test_third_party_and_standard_library_imports_stay_external_and_silent(self):
        found, advisories, _, _ = self.run_importer('import os\nimport requests\nfrom collections import OrderedDict\nimport numpy.linalg\n')
        self.assertEqual((found, advisories), ([], []))

    def test_an_already_tolerated_unresolved_import_is_not_new(self):
        self.write('src/ui/a.py', 'import src.core.engine\n')
        self.commit('importer outside the roots')
        self.rebase()
        found, advisories, _, _ = self.check(self.rule_roots(onUnresolved='block'))
        self.assertEqual((found, advisories), ([], []))
        self.write('src/ui/a.py', 'import src.core.engine\nimport src.core.engine\n')
        found, _, _, _ = self.check(self.rule_roots(onUnresolved='block'))
        self.assertEqual(self.lines(found), [('src/ui/a.py', 2)])

    def test_relative_imports_and_internal_roots_are_unchanged(self):
        self.write('src/ui/b.py', 'X = 1\n')
        found, advisories, _, _ = self.run_importer('from . import b\nimport ui.b\n')
        self.assertEqual((found, advisories), ([], []))


class ResidualRisks(unittest.TestCase):
    """J2: what the static resolver does not model is written down."""

    def test_the_resolver_limits_are_documented(self):
        text = (Path(__file__).resolve().parents[1] / 'docs' / 'boundaries.md').read_text(encoding='utf-8')
        for phrase in ('case-sensitive', 'case-insensitive file system', 'onUnresolved', 'importlib', 'outside the configured roots',
                       'HEAD', 'asset', 'NUL byte', 'every JavaScript-family importer', 'escape sequence'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)


if __name__ == '__main__':
    unittest.main()
