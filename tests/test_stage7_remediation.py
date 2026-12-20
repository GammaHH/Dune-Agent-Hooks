"""Stage 7 remediation: snapshot isolation, occurrence identity, canonical paths, scope isolation, analyzer ownership.

Every test here names a defect that was reproducible on PR #17's head 50145c3 and pins the corrected behavior. The
synthetic analyzer of test_boundaries reads `IMPORT <specifier>` lines, so nothing here needs Node, a parser, a model,
live settings or an approval store other than the sandboxed one of the fixture.
"""
import unittest

import test_boundaries as tb
from test_boundaries import Boundaries, CORE, PIN, RULE, WEB_DATA, core

FORBID_X = {'name': 'web-x', 'from': ['web/*'], 'forbid': ['data/x/*']}


class ResolverUniverses(Boundaries):
    """F1: the approved base and the current tree each resolve against their own files; moved targets re-judge importers."""

    def setUp(self):
        super().setUp()
        self.synthetic('ok')
        self.script.write_text(tb.IMPORTS, encoding='utf-8')
        self.calls.clear()
        log = self.script.with_name('seen.log')
        if log.exists():
            log.unlink()

    def check_js(self, boundaries=(WEB_DATA,), **extra):
        return self.check(self.rule(list(boundaries), pins=PIN, **extra))

    def test_a_target_that_exists_only_in_the_current_tree_is_not_baseline_for_a_modified_importer(self):
        self.write('web/m.ts', 'IMPORT ../data/new\n')
        self.commit('importer of a file that does not exist yet')
        self.rebase()
        self.assertEqual(self.check_js()[0], [], 'unresolved at the base, not a boundary edge')
        self.write('data/new.ts', 'export const n = 1\n')
        self.write('web/m.ts', 'IMPORT ../data/new\n// edited\n')
        found = self.check_js()[0]
        self.assertEqual(self.lines(found), [('web/m.ts', 1)])
        self.assertIn('forbids importing data/new.ts', found[0]['message'])

    def test_a_target_that_exists_only_in_the_base_does_not_resolve_for_the_current_tree(self):
        self.write('web/old.ts', 'IMPORT ../data/store.ts\n// edited\n')
        (self.repo / 'data' / 'store.ts').unlink()
        found = self.check_js(onUnresolved='block')[0]
        self.assertEqual([(i['file'], i['line']) for i in found], [('web/old.ts', 1)])
        self.assertIn('cannot resolve', found[0]['message'])
        self.assertNotIn('forbids importing', ' '.join(self.messages(found)))

    def test_an_unchanged_importer_is_judged_again_when_a_forbidden_target_appears(self):
        self.write('web/imp.ts', 'IMPORT ../data/y\n')
        self.commit('importer of a missing file')
        self.rebase()
        self.assertEqual(self.check_js()[0], [])
        self.write('data/y.ts', 'export const y = 1\n')
        found = self.check_js()[0]
        self.assertEqual(self.lines(found), [('web/imp.ts', 1)])
        self.assertIn('web/imp.ts', ','.join(self.seen()), 'the unchanged importer had to be analyzed again')

    def test_removing_a_file_can_shift_an_unchanged_import_onto_a_forbidden_target(self):
        self.files({'data/x.ts': 'export const a = 1\n', 'data/x/index.ts': 'export const b = 1\n',
                    'web/imp.ts': 'IMPORT ../data/x\n'})
        self.commit('shadowed index')
        self.rebase()
        rule = self.rule([FORBID_X], pins=PIN)
        self.assertEqual(self.check(rule)[0], [], 'data/x.ts wins at the base and is not forbidden')
        (self.repo / 'data' / 'x.ts').unlink()
        found = self.check(rule)[0]
        self.assertEqual(self.lines(found), [('web/imp.ts', 1)])
        self.assertIn('forbids importing data/x/index.ts', found[0]['message'])

    def test_removing_the_target_of_an_unchanged_import_is_reported_as_unresolved_when_blocking(self):
        (self.repo / 'data' / 'store.ts').unlink()
        self.assertEqual(self.check_js()[0], [])
        found = self.check_js(onUnresolved='block')[0]
        self.assertEqual([(i['file'], i['line']) for i in found], [('web/old.ts', 1)])
        self.assertIn('cannot resolve', found[0]['message'])

    def test_unrelated_additions_and_unimportable_removals_never_send_unchanged_importers(self):
        self.write('web/added.ts', 'export const added = 1\n')
        self.write('docs/readme.md', '# new\n')
        self.assertEqual(self.check_js()[0], [])
        self.assertEqual(self.seen(), ['imports web/added.ts'], 'only the new file needed analysis, never an unchanged importer')
        self.assertEqual(self.check_js(onUnresolved='block')[0], [])

    def test_a_failing_analyzer_is_blocking_for_an_unchanged_importer_that_needs_analysis(self):
        (self.repo / 'data' / 'store.ts').unlink()
        self.synthetic('nonzero')
        found = self.check_js(onUnresolved='block')[0]
        self.assertEqual(sorted({i['file'] for i in found}), ['web/index.ts', 'web/lib/index.ts', 'web/old.ts'],
                         'a removal re-judges every governed importer, and each one blocks when the analyzer fails')
        self.assertTrue(found and all('analyzer js-family failed' in m for m in self.messages(found)), self.messages(found))

    def test_python_importers_use_the_base_tree_for_their_baseline(self):
        self.write('src/ui/p.py', 'import core.later\n')
        self.commit('importer of a module that does not exist yet')
        self.rebase()
        self.assertEqual(self.check(self.rule())[0], [])
        self.write('src/core/later.py', 'L = 1\n')
        self.write('src/ui/p.py', 'import core.later\nvalue = 1\n')
        self.assertEqual(self.lines(self.check(self.rule())[0]), [('src/ui/p.py', 1)])
        self.write('src/ui/p.py', 'import core.later\n')
        self.assertEqual(self.lines(self.check(self.rule())[0]), [('src/ui/p.py', 1)],
                         'an unchanged Python importer is judged again when a forbidden module appears')

    def test_inventory_has_no_base_and_resolves_only_the_working_tree(self):
        self.write('web/inv.ts', 'IMPORT ../data/ghost\n')
        mine = lambda found: [line for line in self.lines(found) if line[0] == 'web/inv.ts']
        self.assertEqual(mine(self.check(self.rule([WEB_DATA], pins=PIN), 'inventory')[0]), [])
        self.write('data/ghost.ts', 'g\n')
        self.assertEqual(mine(self.check(self.rule([WEB_DATA], pins=PIN), 'inventory')[0]), [('web/inv.ts', 1)])


class OccurrenceIdentity(Boundaries):
    """F2: occurrences are counted. The first N of an already tolerated kind are baseline, the next one is new."""

    def setUp(self):
        super().setUp()
        self.synthetic('ok')
        self.files({'web/dyn.ts': 'DYNAMIC\n'})
        self.commit('one dynamic import')
        self.rebase()
        self.log = self.script.with_name('seen.log')

    def rule_block(self):
        return self.rule([WEB_DATA], pins=PIN, onUnresolved='block')

    def test_the_baseline_occurrence_stays_quiet_wherever_it_moves(self):
        self.assertEqual(self.check(self.rule_block())[0], [])
        self.write('web/dyn.ts', '// moved\n\nDYNAMIC\n')
        self.assertEqual(self.check(self.rule_block())[0], [])

    def test_a_second_non_literal_import_is_new_even_with_the_same_kind_and_specifier(self):
        self.write('web/dyn.ts', 'DYNAMIC\nDYNAMIC\n')
        found = self.check(self.rule_block())[0]
        self.assertEqual(self.lines(found), [('web/dyn.ts', 2)])
        self.write('web/dyn.ts', 'DYNAMIC\nDYNAMIC\nDYNAMIC\n')
        self.assertEqual(self.lines(self.check(self.rule_block())[0]), [('web/dyn.ts', 2), ('web/dyn.ts', 3)])

    def test_replacing_the_baseline_occurrence_does_not_hide_an_added_one(self):
        self.write('web/dyn.ts', 'IMPORT ./nowhere\nDYNAMIC\nDYNAMIC\n')
        found = self.check(self.rule_block())[0]
        self.assertEqual(self.lines(found), [('web/dyn.ts', 1), ('web/dyn.ts', 3)])

    def test_two_identical_occurrences_on_distinct_lines_are_both_reported_in_inventory(self):
        self.write('web/dyn.ts', 'DYNAMIC\nDYNAMIC\n')
        found = self.check(self.rule_block(), 'inventory')[0]
        self.assertEqual([line for line in self.lines(found) if line[0] == 'web/dyn.ts'], [('web/dyn.ts', 1), ('web/dyn.ts', 2)])

    def test_the_count_applies_per_file_and_per_kind(self):
        self.write('web/other.ts', 'DYNAMIC\n')
        found = self.check(self.rule_block())[0]
        self.assertEqual(self.lines(found), [('web/other.ts', 1)])
        self.write('web/dyn.ts', 'DYNAMIC\nIMPORT ./a\n')
        found = self.check(self.rule_block())[0]
        self.assertEqual(self.lines(found), [('web/dyn.ts', 2), ('web/other.ts', 1)])

    def test_a_second_import_of_a_tolerated_forbidden_target_is_a_new_hit(self):
        self.write('web/old.ts', 'IMPORT ../data/store.ts\nIMPORT ../data/store.ts\n')
        found = self.check(self.rule([WEB_DATA], pins=PIN))[0]
        self.assertEqual(self.lines(found), [('web/old.ts', 2)])
        self.write('web/old.ts', 'IMPORT ../data/store.ts\n')
        self.assertEqual(self.check(self.rule([WEB_DATA], pins=PIN))[0], [])

    def test_uncertain_identity_never_removes_a_blocking_finding(self):
        self.write('web/dyn.ts', 'DYNAMIC\nDYNAMIC\n')
        self.synthetic('nonzero')
        found = self.check(self.rule_block())[0]
        self.assertTrue(found, 'an analyzer failure for the baseline version must not erase the new finding')
        self.assertTrue(all('analyzer js-family failed' in m for m in self.messages(found)))


class CanonicalPaths(Boundaries):
    """F3: one spelling per project path. Equivalent non-canonical spellings are rejected, never silently inert."""

    BAD = ('./src/core/*', 'src/core/', 'src//core/*', 'src/./core', '../src/*', 'src/../core/*', ' src/core/*',
           'src/core/* ', '/src/core/*', 'src\\core\\*', 'C:/src/*', '')
    DIRECTORIES = ('./src', 'src/', 'src//core', 'src/./core', '../src', 'src/..', ' src', '/src', 'src\\core', '')

    def validate(self, rule):
        core.validate_rules({RULE: rule})

    def rejected(self, rule, label):
        with self.assertRaises(ValueError, msg=label):
            self.validate(rule)

    def test_the_canonical_spellings_are_accepted(self):
        self.validate(self.rule(include=['src/*', '*.py'], exclude=['src/core/*'], roots=['.', 'src', 'src/a b']))
        self.validate(self.rule(aliases={'@/': '.', '#x/': 'web/lib'}))
        for value in ('src/*', 'src/core/*', '*', '**/x', 'a.b/c', 'web/[ab]*.ts'):
            self.validate(self.rule([{'name': 'b', 'from': [value], 'forbid': [value]}]))

    def test_equivalent_non_canonical_patterns_are_rejected_in_every_pattern_field(self):
        for bad in self.BAD:
            for key in ('from', 'forbid', 'allow'):
                boundary = {'name': 'b', 'from': ['src/ui/*'], 'forbid': ['src/core/*'], key: [bad]}
                self.rejected(self.rule([boundary]), f'{key}={bad!r}')
            for key in ('include', 'exclude'):
                self.rejected(self.rule(**{key: [bad]}), f'{key}={bad!r}')

    def test_equivalent_non_canonical_roots_and_alias_directories_are_rejected(self):
        for bad in self.DIRECTORIES:
            self.rejected(self.rule(roots=[bad]), f'roots={bad!r}')
            self.rejected(self.rule(aliases={'@/': bad}), f'aliases={bad!r}')
        self.rejected(self.rule(roots=['src/*']), 'a glob is not a directory')

    def test_a_non_canonical_adapter_is_refused_by_the_cli_before_anything_runs(self):
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {RULE: self.rule(roots=['./src'])}})
        code, out, err = self.dune('check', '--project', self.repo)
        self.assertEqual((code, out), (1, ''))
        self.assertIn('canonical', err)

    def test_a_canonical_rule_governs_exactly_what_it_names(self):
        self.write('src/ui/page.py', 'import core.engine\n')
        self.assertEqual(self.lines(self.check(self.rule())[0]), [('src/ui/page.py', 1)])


class ScopeIsolation(Boundaries):
    """F4: rule applicability comes first. A file outside `from` never produces a read, NUL or merge finding."""

    def setUp(self):
        super().setUp()
        self.synthetic('ok')

    def test_a_nul_file_outside_the_governed_scope_is_ignored_and_inside_it_blocks(self):
        (self.repo / 'src' / 'other' / 'blob.py').write_bytes(b'x = 1\0\n')
        (self.repo / 'web' / 'blob.ts').write_bytes(b'x\0')
        self.assertEqual(self.check(self.rule())[0], [])
        self.assertEqual(self.check(self.rule([WEB_DATA, tb.UI_CORE], pins=PIN))[0][0]['file'], 'web/blob.ts')
        (self.repo / 'src' / 'ui' / 'blob.py').write_bytes(b'x = 1\0\n')
        found = self.check(self.rule())[0]
        self.assertEqual([(i['file'], 'NUL byte' in i['message']) for i in found], [('src/ui/blob.py', True)])

    def test_the_same_holds_for_staged_and_inventory(self):
        (self.repo / 'src' / 'other' / 'blob.py').write_bytes(b'x = 1\0\n')
        self.git('add', 'src/other/blob.py')
        for mode in ('staged', 'inventory'):
            with self.subTest(mode=mode):
                self.assertEqual(self.check(self.rule(), mode)[0], [])

    def test_an_excluded_governed_file_is_ignored_too(self):
        (self.repo / 'src' / 'ui' / 'blob.py').write_bytes(b'x = 1\0\n')
        self.assertEqual(self.check(self.rule(exclude=['src/ui/blob.py']))[0], [])

    def test_an_unreadable_out_of_scope_path_is_not_a_finding(self):
        (self.repo / 'src' / 'other' / 'dir.py').mkdir()
        self.assertEqual(self.check(self.rule())[0], [])


class AnalyzerOwnership(Boundaries):
    """F5: one analyzer has one pin per adapter; conflicting pins are rejected instead of silently overwritten."""

    OTHER = {'js-family': {'parser': '@babel/parser', 'sha256': '1' * 64}}

    def adapter_value(self, comment_pins, boundary_pins):
        return {'schemaVersion': 1, 'rules': {
            'comments': {'base': self.base, 'analyzers': comment_pins},
            RULE: self.rule([WEB_DATA], pins=boundary_pins)}}

    def test_conflicting_pins_for_one_analyzer_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'pin different parsers'):
            core.validate_rules(self.adapter_value(PIN, self.OTHER)['rules'])
        with self.assertRaisesRegex(ValueError, 'pin different parsers'):
            core.validate_rules(self.adapter_value(self.OTHER, PIN)['rules'])

    def test_identical_pins_and_disjoint_selections_stay_valid(self):
        core.validate_rules(self.adapter_value(PIN, PIN)['rules'])
        core.validate_rules({RULE: self.rule([WEB_DATA], pins=PIN)})
        core.validate_rules({'comments': {'base': self.base, 'analyzers': PIN}, RULE: self.rule([WEB_DATA])})

    def test_every_entry_refuses_a_conflicting_adapter_and_runs_nothing(self):
        self.synthetic('ok')
        CORE.save(self.repo / '.dune-hook.json', self.adapter_value(PIN, self.OTHER))
        for args in (('check', '--project', self.repo), ('policy', 'analyzers', '--project', self.repo),
                     ('policy', 'syntax', '--project', self.repo, '--file', 'web/old.ts')):
            with self.subTest(args=args[:2]):
                code, out, err = self.dune(*args)
                self.assertEqual(code, 1)
                self.assertIn('pin different parsers', err)
        self.assertEqual(self.calls, [])
        with self.assertRaisesRegex(ValueError, 'pin different parsers'):
            self.stop()

    def test_the_approval_text_names_the_analyzer_contract_for_a_boundary_only_selection(self):
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {RULE: self.rule([WEB_DATA], pins=PIN)}})
        from dune_hooks import cli
        text = cli.describe(self.repo, 'claude', self.home)[0]
        self.assertIn("analyzer contracts: {'js-family': 3}", text)
        self.assertIn('EXECUTES PROJECT CODE: analyzer js-family', text)

    def test_a_proposal_cannot_introduce_a_conflicting_pin(self):
        rules = self.adapter_value(PIN, PIN)['rules']
        rules[RULE]['analyzers'] = self.OTHER
        with self.assertRaisesRegex(ValueError, 'pin different parsers'):
            core.validate_rules(rules)


if __name__ == '__main__':
    unittest.main()
