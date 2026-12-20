"""DAH-B-05: the file-name prefilter of the asset recheck produced false negatives; it is gone.

Duet's final delta review reproduced two ways an unchanged JavaScript importer reached a newly added forbidden asset
without its source ever spelling the asset's name: an escape sequence in the specifier (`'../data/secret\\u002ecss'`,
which Babel decodes and the resolver then reaches) and an alias that names the file itself (`{"#styles":
"data/secret.css"}`). A raw-byte search for the basename can be neither necessary nor reliable, so any added forbidden or
removed non-source file now re-judges every JavaScript-family importer in scope. The tests below that need Babel use the
pinned real parser; the rest use the synthetic analyzer of test_boundaries (`IMPORT <specifier>` lines).
"""
import shutil
import unittest

import test_boundaries as tb
from test_boundaries import Boundaries, PARSER, PIN, WEB_DATA, core, patch

HEAD = ' (committed in HEAD)'
CSS = 'forbids importing data/secret.css'


class RealAsset(Boundaries):
    """Real @babel/parser under real node. A missing provision is a failure, never a skip."""

    def setUp(self):
        super().setUp()
        self.assertTrue((PARSER / 'package.json').is_file(), 'run `npm ci --ignore-scripts` in tests/parsers first')
        shutil.copytree(PARSER, self.repo / 'node_modules' / '@babel' / 'parser', ignore=shutil.ignore_patterns('__pycache__'))
        report = core.parser_report(self.repo)['js-family:@babel/parser']
        self.assertTrue(report['available'], report)
        self.pins = {'js-family': {'parser': '@babel/parser', 'sha256': report['sha256']}}

    def real(self, **extra):
        return self.rule([WEB_DATA], pins=self.pins, **extra)

    def importer(self, text, name='web/a.ts'):
        """An importer committed before its target exists, so the approved base tolerates it as unresolved."""
        self.write(name, text)
        self.commit('importer of an asset that does not exist yet')
        self.rebase()
        self.assertEqual(self.check(self.real())[0], [], 'nothing to judge while the asset does not exist')

    def hits(self, found, text=CSS):
        return [item for item in found if text in item['message']]


class EscapedSpecifiers(RealAsset):
    FORMS = {'unicode-4': "'../data/secret\\u002ecss'", 'unicode-braced': "'../data/secret\\u{2e}css'",
             'hex': "'../data/secret\\x2ecss'", 'double-quoted': '"../data/secret\\u002ecss"',
             'escaped-separator': "'..\\u002fdata/secret.css'", 'escaped-letters': "'../data/\\u0073ecret.css'"}
    STATEMENTS = {'require-template': 'const c = require(`../data/secret\\u002ecss`);',
                  'dynamic-import': "const c = import('../data/secret\\u002ecss');",
                  'export-from': "export * from '../data/secret\\u002ecss';"}

    def reaches(self, label, source):
        """The importer is committed first, so the asset appears after it; every outcome leaves the repository clean."""
        try:
            self.importer(source + '\nexport const a = c;\n', f'web/{label}.ts')
            self.write('data/secret.css', '.x{}\n')
            found = self.check(self.real())[0]
            self.assertEqual([(i['file'], i['line']) for i in self.hits(found)], [(f'web/{label}.ts', 1)], found)
        finally:
            (self.repo / 'data' / 'secret.css').unlink(missing_ok=True)
            (self.repo / 'web' / f'{label}.ts').unlink(missing_ok=True)
            self.commit('clean up')
            self.rebase()

    def test_every_escape_form_reaches_a_new_forbidden_asset_from_an_unchanged_importer(self):
        for label, specifier in self.FORMS.items():
            with self.subTest(form=label):
                self.reaches(label, f'import c from {specifier};')

    def test_every_statement_form_with_an_escape_is_re_judged(self):
        for label, statement in self.STATEMENTS.items():
            with self.subTest(form=label):
                self.reaches(label, statement)

    def test_the_control_without_an_escape_and_the_changed_importer_agree(self):
        self.importer("import c from '../data/secret\\u002ecss';\nexport const a = c;\n")
        self.write('data/secret.css', '.x{}\n')
        self.write('web/a.ts', "import c from '../data/secret\\u002ecss';\nexport const a = c;\nexport const b = 2;\n")
        self.assertEqual(len(self.hits(self.check(self.real())[0])), 1, 'the resolver reaches the asset; only the recheck missed it')

    def test_the_escaped_asset_committed_in_head_and_deleted_in_the_working_tree_is_judged_in_head(self):
        self.importer("import c from '../data/secret\\u002ecss';\nexport const a = c;\n")
        self.write('data/secret.css', '.x{}\n')
        self.commit('asset committed')
        (self.repo / 'data' / 'secret.css').unlink()
        found = self.hits(self.check(self.real())[0])
        self.assertEqual([(i['file'], i['message'].endswith(HEAD)) for i in found], [('web/a.ts', True)])

    def test_the_same_occurrence_in_head_and_the_working_tree_is_one_finding(self):
        self.importer("import c from '../data/secret\\u002ecss';\nexport const a = c;\n")
        self.write('data/secret.css', '.x{}\n')
        self.commit('asset committed')
        found = self.hits(self.check(self.real())[0])
        self.assertEqual([(i['file'], i['message'].endswith(HEAD)) for i in found], [('web/a.ts', False)])

    def test_the_index_snapshot_is_judged_without_reading_the_working_tree(self):
        self.importer("import c from '../data/secret\\u002ecss';\nexport const a = c;\n")
        self.write('data/secret.css', '.x{}\n')
        self.git('add', 'data/secret.css')
        self.assertEqual(len(self.hits(self.check(self.real(), 'staged')[0])), 1)
        self.git('reset', '-q', 'data/secret.css')
        self.assertEqual(self.hits(self.check(self.real(), 'staged')[0]), [], 'an untracked file is not in the index')

    def test_a_tolerated_edge_stays_tolerated_when_another_forbidden_asset_appears(self):
        self.write('data/secret.css', '.x{}\n')
        self.write('web/a.ts', "import c from '../data/secret\\u002ecss';\nexport const a = c;\n")
        self.commit('forbidden edge that already existed')
        self.rebase()
        self.write('data/other.css', '.y{}\n')
        self.assertEqual(self.check(self.real())[0], [], 'baseline tolerance is unchanged by the wider recheck')
        self.write('web/a.ts', "import c from '../data/secret\\u002ecss';\nimport d from '../data/other.css';\n")
        found = self.check(self.real())[0]
        self.assertEqual([(i['file'], i['line']) for i in found], [('web/a.ts', 2)], 'only the new edge is reported')


class ExactFileAliases(RealAsset):
    def test_an_alias_that_names_the_file_itself_reaches_a_new_forbidden_asset(self):
        rule = lambda: self.real(aliases={'#styles': 'data/secret.css'})
        self.write('web/a.ts', "import c from '#styles';\nexport const a = c;\n")
        self.commit('importer of an asset that does not exist yet')
        self.rebase()
        self.assertEqual(self.check(rule())[0], [])
        self.write('data/secret.css', '.x{}\n')
        found = self.hits(self.check(rule())[0])
        self.assertEqual([(i['file'], i['line']) for i in found], [('web/a.ts', 1)], found)

    def test_removing_the_target_of_an_exact_file_alias_is_unresolved_and_blocks_when_asked(self):
        rule = lambda **extra: self.real(aliases={'#styles': 'data/secret.css'}, **extra)
        self.write('data/secret.css', '.x{}\n')
        self.write('web/a.ts', "import c from '#styles';\nexport const a = c;\n")
        self.commit('forbidden edge that already existed')
        self.rebase()
        (self.repo / 'data' / 'secret.css').unlink()
        self.assertEqual(self.check(rule())[0], [], 'report mode: an advisory, not a block')
        found = self.check(rule(onUnresolved='block'))[0]
        self.assertEqual([(i['file'], i['line']) for i in found], [('web/a.ts', 1)])
        self.assertIn('cannot resolve', found[0]['message'])

    def test_a_directory_alias_keeps_working(self):
        self.importer("import c from '@data/secret.css';\nexport const a = c;\n")
        self.write('data/secret.css', '.x{}\n')
        found = self.hits(self.check(self.real(aliases={'@data/': 'data'}))[0])
        self.assertEqual(len(found), 1)


class Recheck(Boundaries):
    """With the synthetic analyzer: what is re-judged, what is not, and what a failure or the budget does to it."""

    def setUp(self):
        super().setUp()
        self.synthetic('ok')
        self.script.write_text(tb.IMPORTS, encoding='utf-8')
        self.calls.clear()
        log = self.script.with_name('seen.log')
        if log.exists():
            log.unlink()
        self.write('web/styles/own.css', 'a{}\n')
        self.commit('a css file that is not forbidden')
        self.rebase()

    def js(self, **extra):
        return self.check(self.rule([WEB_DATA], pins=PIN, **extra))

    def analyzed(self):
        return sorted(name for line in self.seen() for name in line.split(' ', 1)[1].split(','))

    ALL = ['web/index.ts', 'web/lib/index.ts', 'web/old.ts']

    def test_a_new_forbidden_asset_re_judges_every_importer_in_scope_whether_or_not_it_names_the_asset(self):
        self.write('data/secret.css', '.x{}\n')
        self.assertEqual(self.js()[0], [], 'the edges themselves are unchanged and the importers name nothing new')
        self.assertEqual(self.analyzed(), self.ALL)

    def test_a_removed_non_source_file_re_judges_every_importer_in_scope(self):
        (self.repo / 'web' / 'styles' / 'own.css').unlink()
        self.assertEqual(self.js()[0], [])
        self.assertEqual(self.analyzed(), self.ALL)

    def test_assets_that_cannot_create_a_hit_do_not_re_judge_anything(self):
        self.write('docs/readme.md', '# new\n')
        self.write('web/styles/other.css', 'b{}\n')
        self.assertEqual(self.js()[0], [])
        self.assertEqual(self.seen(), [], 'neither file matches a forbid pattern and none was removed')

    def test_files_outside_the_from_scope_are_never_re_judged(self):
        self.write('src/ui/__init__.py', '')
        self.write('data/secret.css', '.x{}\n')
        self.assertEqual(self.js()[0], [])
        self.assertTrue(all(name.startswith('web/') for name in self.analyzed()), self.analyzed())

    def test_python_importers_are_never_sent_for_an_asset_change(self):
        self.write('data/secret.css', '.x{}\n')
        with patch.object(core, 'python_imports', wraps=core.python_imports) as spy:
            self.assertEqual(self.check(self.rule([tb.UI_CORE, WEB_DATA], pins=PIN))[0], [])
        self.assertEqual(spy.call_count, 0, 'src/ui/__init__.py is in scope of the Python boundary and was not sent')

    def test_an_edge_to_an_asset_that_the_importer_names_is_still_found(self):
        self.write('web/esc.ts', 'IMPORT ../data/secret.css\n')
        self.commit('importer')
        self.rebase()
        self.write('data/secret.css', '.x{}\n')
        found = self.js()[0]
        self.assertEqual(self.lines(found), [('web/esc.ts', 1)])
        self.assertIn('forbids importing data/secret.css', found[0]['message'])

    def test_a_failing_analyzer_blocks_every_re_judged_importer(self):
        self.synthetic('nonzero')
        self.write('data/secret.css', '.x{}\n')
        found = self.js(onUnresolved='report')[0]
        self.assertEqual(sorted({i['file'] for i in found}), self.ALL)
        self.assertTrue(all('analyzer js-family failed' in m for m in self.messages(found)), self.messages(found))

    def test_an_exhausted_analysis_budget_blocks_instead_of_passing(self):
        self.write('data/secret.css', '.x{}\n')
        with patch.dict(core.ANALYZER_LIMITS, {'budget': -1}):
            found = self.js()[0]
        self.assertEqual(sorted({i['file'] for i in found}), self.ALL)
        self.assertTrue(all('time budget' in m for m in self.messages(found)), self.messages(found))

    def test_the_budget_is_not_touched_when_nothing_needs_a_recheck(self):
        with patch.dict(core.ANALYZER_LIMITS, {'budget': -1}):
            self.assertEqual(self.js()[0], [])
        self.assertEqual(self.seen(), [])

    def test_the_re_judged_importers_are_sent_in_bounded_batches(self):
        self.write('data/secret.css', '.x{}\n')
        with patch.dict(core.ANALYZER_LIMITS, {'files': 1}):
            self.assertEqual(self.js()[0], [])
        self.assertGreaterEqual(len(self.seen()), 3, 'several analyzer requests under a one-file limit')
        self.assertEqual(sorted(set(self.analyzed())), self.ALL)

    def test_identical_importer_bytes_are_analyzed_once(self):
        self.write('web/twin.ts', (self.repo / 'web' / 'index.ts').read_text(encoding='utf-8'))
        self.commit('a second file with the same bytes')
        self.rebase()
        self.write('data/secret.css', '.x{}\n')
        self.js()
        names = self.analyzed()
        self.assertEqual(names.count('web/index.ts') + names.count('web/twin.ts'), 1, names)


if __name__ == '__main__':
    unittest.main()
