"""Track C: cross-rule interaction tests for the system invariants INV-01 .. INV-10.

Each invariant is exercised with `comments` and `dependencyBoundaries` selected together in one adapter, sharing one
approved `js-family` analyzer pin, because that is where the rules can disturb each other. The analyzer is a synthetic
Python program that answers the `comments` and `imports` capabilities, so no parser, model, native agent, live setting
or approval other than the typed `dune approve` fixture step is involved.

INV-01 unapproved project code never runs          INV-06 a blocking finding is never eliminated by another rule
INV-02 executed config equals approved config      INV-07 read-only operations never run unauthorized project code
INV-03 an analyzer failure is never a pass         INV-08 UNCHECKED is never reported as verified
INV-04 each rule uses the snapshot it names        INV-09 unselected rules never change existing verdicts
INV-05 baseline and current are never confused     INV-10 rules never overwrite each other's configuration or results
"""
import copy
import json
import textwrap

from test_analyzers import PIN, SYNTHETIC, core, CORE
from test_boundaries import IMPORTS, RULE, UI_CORE, WEB_DATA, Boundaries

# Dispatches on the requested capability so one approved pin serves both rules. `fail-imports` and `fail-comments`
# break exactly one capability; every other mode is passed through to the capability's own synthetic program.
COMBINED = textwrap.dedent('''
    import io, json, sys
    from pathlib import Path
    raw = sys.stdin.read()
    capability = json.loads(raw)['capability']
    with Path(__file__).with_name('capabilities.log').open('a') as log:
        log.write(capability + '\\n')
    mode = sys.argv[1]
    if mode == 'fail-imports':
        mode = 'nonzero' if capability == 'imports' else 'ok'
    elif mode == 'fail-comments':
        mode = 'nonzero' if capability != 'imports' else 'ok'
    sys.argv = [sys.argv[0], mode]
    sys.stdin = io.StringIO(raw)
    program = IMPORTS if capability == 'imports' else SYNTHETIC
    exec(compile(program, 'synthetic-' + capability, 'exec'), {'__name__': '__main__', '__file__': __file__})
''')


class Combined(Boundaries):
    """A repository whose approved adapter selects `comments` and `dependencyBoundaries` with one shared pin."""

    def setUp(self):
        super().setUp()
        self.script.write_text('IMPORTS = ' + repr(IMPORTS) + '\nSYNTHETIC = ' + repr(SYNTHETIC) + '\n' + COMBINED, encoding='utf-8')
        self.synthetic('ok')
        self.write('web/a.ts', 'IMPORT ../data/store.ts\n// note\n')
        self.write('lib/new.js', '// comment\n')
        self.write('src/ui/page.py', 'import core.engine\n')
        self.install()

    def install(self, comments=None, **boundary):
        rules = {'comments': {'base': self.base, 'include': ['web/*', 'lib/*'], 'analyzers': copy.deepcopy(PIN)},
                 RULE: self.rule([UI_CORE, WEB_DATA], pins=PIN)}
        rules['comments'].update(comments or {})
        rules[RULE].update(boundary)
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': rules})
        self.commit_changes('adapter')
        self.calls.clear()
        return rules

    def commit_changes(self, message):
        if self.git('status', '--porcelain'):
            self.commit(message)

    def capabilities(self):
        log = self.script.with_name('capabilities.log')
        return sorted(set(log.read_text(encoding='utf-8').split())) if log.exists() else []

    def reset_log(self):
        self.calls.clear()
        for name in ('capabilities.log', 'seen.log'):
            log = self.script.with_name(name)
            if log.exists():
                log.unlink()

    def reasons(self, result):
        return result.get('reason', '').splitlines()

    def report(self, *args):
        code, out, err = self.dune('check', '--project', self.repo, *args)
        if not out:
            self.fail(f'check produced no report (exit {code}): {err[-300:]}')
        return code, json.loads(out), err

    def stopped(self):
        try:
            return self.stop()
        except Exception as error:
            self.fail(f'the Stop hook crashed instead of judging: {error!r}')


class Authority(Combined):
    """INV-01, INV-02, INV-07."""

    def test_inv01_nothing_runs_before_approval_through_any_entry_point(self):
        self.assertIn('requires explicit adapter approval', self.stop().get('stopReason', ''))
        code, out, err = self.dune('check', '--project', self.repo, '--analyzers')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('must be approved first', err)
        self.assertEqual(self.dune('policy', 'syntax', '--project', self.repo, '--file', 'web/a.ts')[0], 1)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.capabilities(), [])

    def test_inv01_after_approval_one_pin_serves_both_rules_and_nothing_else_runs(self):
        self.approve()
        self.assertEqual(self.calls, [])
        result = self.stopped()
        self.assertEqual(result.get('decision'), 'block')
        self.assertEqual(self.capabilities(), ['comments', 'imports'])
        self.assertTrue(set(self.calls) == {'ok'})

    def test_inv02_any_change_to_either_rule_or_the_shared_pin_makes_the_approval_stale_and_runs_nothing(self):
        self.approve()
        other = {'js-family': {'parser': '@babel/parser', 'sha256': '1' * 64}}
        edits = {
            'boundary list': lambda: self.install(**{'boundaries': [UI_CORE]}),
            'boundary resolution': lambda: self.install(onUnresolved='block'),
            'comments scope': lambda: self.install(comments={'include': ['web/*']}),
            'shared pin': lambda: self.install(comments={'analyzers': other}, analyzers=other),
        }
        for name, edit in edits.items():
            with self.subTest(edit=name):
                edit()
                self.assertIn('requires explicit adapter approval', self.stop().get('stopReason', ''))
                self.assertEqual(self.dune('check', '--project', self.repo, '--analyzers')[0], 1)
                self.assertEqual(self.calls, [])
                self.install()
                self.assertEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'current')
        self.assertEqual(self.stop().get('decision'), 'block')

    def test_inv02_two_pins_for_one_analyzer_are_refused_before_any_analyzer_starts(self):
        other = {'js-family': {'parser': '@babel/parser', 'sha256': '1' * 64}}
        self.install(analyzers=other)
        with self.assertRaisesRegex(ValueError, 'pin different parsers'):
            self.stop()
        code, out, err = self.dune('check', '--project', self.repo, '--analyzers')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('pin different parsers', err)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.capabilities(), [])
    def test_inv02_the_boundary_rule_alone_cannot_borrow_the_approval_of_a_different_selection(self):
        self.approve()
        rules = self.install()
        del rules['comments']
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': rules})
        self.commit_changes('drop comments')
        self.assertNotEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'current')
        self.assertEqual(self.calls, [])

    def test_inv02_both_entry_points_start_nothing_when_the_adapter_changes_after_their_snapshot(self):
        self.approve()
        target = (self.repo / '.dune-hook.json').resolve()
        replacement = target.read_bytes() + b' '
        from pathlib import Path
        from unittest.mock import patch
        genuine = Path.read_bytes

        def flipping():
            reads = []

            def read_bytes(path):
                data = genuine(path)
                if path.resolve() == target:
                    reads.append(path)
                    if len(reads) > 1:
                        return replacement
                return data
            return patch.object(Path, 'read_bytes', read_bytes)
        with flipping(), self.assertRaisesRegex(ValueError, 'adapter changed after its snapshot'):
            self.stop()
        with flipping():
            code, out, err = self.dune('check', '--project', self.repo, '--analyzers')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('adapter changed after its snapshot', err)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.capabilities(), [])

    def test_inv07_read_only_operations_never_run_the_analyzer_approved_or_not(self):
        operations = [('policy', 'discover'), ('policy', 'analyzers'), ('policy', 'inspect'), ('policy', 'history'),
                      ('policy', 'compat'), ('check',), ('check', '--mode', 'inventory'), ('check', '--mode', 'staged')]
        for approved in (False, True):
            if approved:
                self.approve()
            for operation in operations:
                with self.subTest(operation=operation, approved=approved):
                    self.dune(*operation[:1], '--project', self.repo, *operation[1:])
                    self.assertEqual(self.calls, [])
        self.assertEqual(self.capabilities(), [])
        self.assertEqual(self.dune('check', '--project', self.repo, '--analyzers')[0], 1)
        self.assertEqual(self.capabilities(), ['comments', 'imports'])


class Verdicts(Combined):
    """INV-03, INV-06, INV-08."""

    def setUp(self):
        super().setUp()
        self.approve()
        self.reset_log()

    def test_inv03_a_failing_capability_blocks_for_its_rule_whatever_the_other_rule_found(self):
        for mode, rule, files in (('fail-imports', RULE, ['web/a.ts']), ('fail-comments', 'comments', ['lib/new.js', 'web/a.ts'])):
            with self.subTest(mode=mode):
                self.synthetic(mode)
                result = self.stop()
                self.assertEqual(result.get('decision'), 'block')
                lines = self.reasons(result)
                for name in files:
                    self.assertTrue(any(line.startswith(f'{name}: {rule}: analyzer js-family failed') for line in lines), lines)
                self.assertEqual(sorted({c for c in self.capabilities()}), ['comments', 'imports'])

    def test_inv03_fixing_every_ordinary_finding_still_blocks_while_the_analyzer_fails(self):
        self.write('web/a.ts', 'IMPORT ./lib\n')
        self.write('src/ui/page.py', 'import core.api\n')
        self.write('lib/new.js', 'const a = 1;\n')
        self.commit('clean')
        self.assertEqual(self.stop(), {})
        self.synthetic('nonzero')
        result = self.stop()
        self.assertEqual(result.get('decision'), 'block')
        self.assertIn('analyzer js-family failed', result['reason'])

    def test_inv03_check_exits_nonzero_for_a_failed_selected_analyzer_even_without_findings(self):
        self.write('web/a.ts', 'IMPORT ./lib\n')
        self.write('src/ui/page.py', 'import core.api\n')
        self.write('lib/new.js', 'const a = 1;\n')
        self.commit('clean')
        for failing in ('nonzero', 'fail-imports', 'fail-comments'):
            self.synthetic(failing)
            for mode in ('normal', 'inventory'):
                with self.subTest(failing=failing, mode=mode):
                    code, report, err = self.report('--analyzers', '--mode', mode)
                    self.assertEqual(code, 1)
                    self.assertTrue(report['analysisIncomplete'])
                    self.assertIn('analysis did not complete', err)
        self.assertEqual(self.report('--analyzers', '--mode', 'inventory')[1]['analysisIncomplete'][0].split(':')[0], 'analyzer js-family failed')
        self.synthetic('ok')
        self.assertEqual(self.report('--analyzers', '--mode', 'inventory')[0], 0)

    def test_inv06_neither_an_analyzer_failure_nor_a_python_finding_hides_the_other(self):
        self.synthetic('fail-imports')
        lines = self.reasons(self.stop())
        self.assertTrue(any(line.startswith('src/ui/page.py:1: dependencyBoundaries: boundary ui-core') for line in lines), lines)
        self.assertTrue(any('analyzer js-family failed' in line for line in lines), lines)
        self.assertTrue(any(line.startswith('lib/new.js:1: comments:') for line in lines), lines)

    def test_inv06_a_moved_file_is_exempt_for_comments_but_still_judged_by_its_new_location(self):
        self.install()
        self.write('lib/m.ts', 'IMPORT ../data/store.ts\n// kept\n')
        self.commit('inside the comments scope, outside every boundary scope')
        self.rebase()
        self.write('web/a.ts', 'export const a = 1;\n')
        self.write('lib/new.js', 'const a = 1;\n')
        self.write('src/ui/page.py', 'import core.api\n')
        self.install(comments={'base': self.base}, base=self.base)
        self.approve()
        self.reset_log()
        self.git('mv', 'lib/m.ts', 'web/m.ts')
        result = self.stop()
        lines = self.reasons(result)
        self.assertEqual(result.get('decision'), 'block')
        self.assertTrue(any(line.startswith('web/m.ts:1: dependencyBoundaries: boundary web-data forbids') for line in lines), lines)
        self.assertFalse(any(': comments:' in line for line in lines), lines)

    def test_inv08_unauthorized_javascript_is_unchecked_for_both_rules_and_never_a_clean_pass(self):
        code, report, _ = self.report()
        self.assertEqual(report['executed'], 'no project-controlled program')
        self.assertIn('web/a.ts', report['rules'][RULE]['unchecked'])
        self.assertIn('lib/new.js', report['rules']['comments']['unchecked'])
        self.assertEqual(report['rules'][RULE]['analyzers']['js-family']['status'], 'not-run')
        self.assertEqual(report['rules']['comments']['analyzers']['js-family']['status'], 'not-run')
        self.assertNotIn('web/a.ts', [v['file'] for v in report['rules'][RULE]['violations']])
        self.assertEqual(self.calls, [])
        self.assertEqual(code, 1, 'the Python boundary finding still gates, unchecked files never turn it into a pass')


class Snapshots(Combined):
    """INV-04, INV-05."""

    def setUp(self):
        super().setUp()
        self.approve()
        self.reset_log()

    def lines(self, report):
        return sorted((rule, item['file'], item['line']) for rule, entry in report['rules'].items() for item in entry['violations'])

    def test_inv04_staged_mode_judges_the_index_for_both_rules_and_normal_mode_the_working_tree(self):
        self.write('web/s.ts', 'IMPORT ../data/store.ts\n// staged\n')
        self.git('add', 'web/s.ts')
        self.write('web/s.ts', 'export const clean = 1;\n')
        _, staged, _ = self.report('--analyzers', '--mode', 'staged')
        self.assertIn((RULE, 'web/s.ts', 1), self.lines(staged))
        self.assertIn(('comments', 'web/s.ts', 2), self.lines(staged))
        _, working, _ = self.report('--analyzers')
        self.assertNotIn('web/s.ts', [file for _, file, _ in self.lines(working)])

    def test_inv04_a_clean_index_hides_nothing_from_the_working_tree_and_the_reverse(self):
        self.write('web/w.ts', 'IMPORT ../data/store.ts\n// worktree\n')
        _, staged, _ = self.report('--analyzers', '--mode', 'staged')
        self.assertNotIn('web/w.ts', [file for _, file, _ in self.lines(staged)])
        _, working, _ = self.report('--analyzers')
        self.assertIn((RULE, 'web/w.ts', 1), self.lines(working))
        self.assertIn(('comments', 'web/w.ts', 2), self.lines(working))

    def test_inv04_each_rule_resolves_imports_against_its_own_snapshot_universe(self):
        self.write('web/u.ts', 'IMPORT ../data/ghost\n')
        self.commit('importer of a file that does not exist')
        self.rebase()
        self.install(comments={'base': self.base}, base=self.base)
        self.approve()
        self.write('data/ghost.ts', 'g\n')
        _, report, _ = self.report('--analyzers')
        self.assertIn((RULE, 'web/u.ts', 1), self.lines(report))

    def test_inv05_baseline_content_is_tolerated_by_each_rule_and_only_new_content_is_reported(self):
        self.write('web/b.ts', 'IMPORT ../data/store.ts\n// old\n')
        self.commit('legacy')
        self.rebase()
        self.install(comments={'base': self.base}, base=self.base)
        self.approve()
        self.write('web/b.ts', '\nIMPORT ../data/store.ts\n// old\n')
        _, quiet, _ = self.report('--analyzers')
        self.assertNotIn('web/b.ts', [file for _, file, _ in self.lines(quiet)])
        self.write('web/b.ts', 'IMPORT ../data/store.ts\n// old\n// new\nIMPORT ../data/store.ts\n')
        _, loud, _ = self.report('--analyzers')
        self.assertEqual([item for item in self.lines(loud) if item[1] == 'web/b.ts'],
                         [('comments', 'web/b.ts', 3), (RULE, 'web/b.ts', 4)])

    def test_inv05_inventory_ignores_every_base_for_both_rules(self):
        self.write('web/b.ts', 'IMPORT ../data/store.ts\n// old\n')
        self.commit('legacy')
        self.rebase()
        self.install(comments={'base': self.base}, base=self.base)
        self.approve()
        _, inventory, _ = self.report('--analyzers', '--mode', 'inventory')
        mine = [item for item in self.lines(inventory) if item[1] == 'web/b.ts']
        self.assertEqual(mine, [('comments', 'web/b.ts', 2), (RULE, 'web/b.ts', 1)])


class Selection(Combined):
    """INV-09, INV-10."""

    def test_inv09_an_adapter_without_the_new_rule_keeps_its_verdicts_proof_and_requests(self):
        rules = self.install()
        only = {'comments': rules['comments']}
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': only})
        self.commit_changes('comments only')
        self.approve()
        self.reset_log()
        result = self.stop()
        self.assertEqual(self.capabilities(), ['comments'])
        self.assertTrue(all('dependencyBoundaries' not in line for line in self.reasons(result)))
        self.assertNotIn(RULE, self.report()[1]['rules'])
        self.assertIn("rule contracts: {'comments'", self.dune('approve', '--agent', 'claude', '--project', self.repo, answers=['no'])[1])
        self.assertNotIn(RULE, self.dune('approve', '--agent', 'claude', '--project', self.repo, answers=['no'])[1].split('rule contracts:')[1].split('\n')[0])

    def test_inv09_selecting_the_new_rule_is_a_policy_change_that_needs_a_new_approval(self):
        rules = self.install()
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {'comments': rules['comments']}})
        self.commit_changes('comments only')
        self.approve()
        self.assertEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'current')
        self.install()
        self.assertNotEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'current')
        self.assertEqual(self.calls, [])

    def test_inv10_each_rule_keeps_its_own_base(self):
        before = self.base
        self.write('web/m.ts', 'IMPORT ../data/store.ts\n// early\n')
        self.commit('legacy file')
        after = self.git('rev-parse', 'HEAD')
        for comments_base, boundary_base, expect in ((before, after, [('comments', 'web/m.ts')]), (after, before, [(RULE, 'web/m.ts')])):
            with self.subTest(comments_base='before' if comments_base == before else 'after'):
                self.install(comments={'base': comments_base}, base=boundary_base)
                self.approve()
                report = self.report('--analyzers')[1]
                mine = [(rule, item['file']) for rule, entry in report['rules'].items() for item in entry['violations'] if item['file'] == 'web/m.ts']
                self.assertEqual(sorted(mine), expect)

    def test_inv10_results_are_reported_under_their_own_rule_and_a_failure_names_its_capability(self):
        self.approve()
        self.reset_log()
        self.synthetic('fail-imports')
        report = self.report('--analyzers')[1]
        self.assertTrue(report['analysisIncomplete'])
        comments = [item['file'] for item in report['rules']['comments']['violations']]
        boundary = [item['file'] for item in report['rules'][RULE]['violations']]
        self.assertIn('lib/new.js', comments)
        self.assertNotIn('lib/new.js', boundary)
        self.assertTrue(any('analyzer js-family failed' in item['message'] for item in report['rules'][RULE]['violations']))
        self.assertFalse(any('analyzer js-family failed' in item['message'] for item in report['rules']['comments']['violations']))


if __name__ == '__main__':
    import unittest
    unittest.main()
