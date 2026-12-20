"""Stage 6 remediation round 2: interaction regressions across features.

Each class pins one interaction that two individually tested features used to get wrong together:
rename exemption x analyzer failure, approval review x adapter mutation, approval proof x analyzer contract,
timeout/interruption x process cleanup, and file extension x parser configuration. Synthetic analyzers and
approval races are driven deterministically; nothing here sleeps to win a race, installs a dependency, runs a model,
a native agent or live settings. The real-parser class needs the pinned parser (`npm ci --ignore-scripts` in
tests/parsers) and fails, never skips, without it.
"""
import contextlib
import copy
import io
import json
import shutil
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import test_analyzers as base
from test_dune_cli import IGNORE
from test_seed import CORE, ROOT
from dune_hooks import cli, core, lifecycle

PIN = base.PIN
FAILURES = (('report', 'unavailable'), ('report-incompatible', 'incompatible'), ('nonzero', 'failed'),
            ('not-json', 'invalid-output'), ('identity', 'invalid-output'))


class Sent:
    """Records the file names every analyzer exchange was asked to analyze."""

    def __init__(self, case):
        self.batches = []
        genuine = core.run_analyzer

        def spy(root, name, pins, capability, files, *rest):
            self.batches.append([display for _, display, _ in files])
            return genuine(root, name, pins, capability, files, *rest)
        patcher = patch.object(core, 'run_analyzer', spy)
        patcher.start()
        case.addCleanup(patcher.stop)

    @property
    def names(self):
        return sorted(name for batch in self.batches for name in batch)


class RenameInteraction(base.Analyzers):
    """Files that need no analysis are never sent; a failure for a file that does is never hidden by a rename."""

    def setUp(self):
        super().setUp()
        self.synthetic('ok')
        self.write('lib/old.js', 'export const old = 1; // pre-existing\nexport const keep = 2;\n')
        self.write('lib/same.ts', 'const same = 1;\n')
        self.write('vendor/legacy.ts', 'const legacy = 1; // vendored\n')
        self.commit('baseline javascript')
        self.base = self.git('rev-parse', 'HEAD')
        self.rule = self.adapter_with()
        self.rule['base'] = self.base
        self.calls.clear()
        self.sent = Sent(self)

    def rename(self, source, target, text=None):
        (self.repo / target).parent.mkdir(parents=True, exist_ok=True)
        self.git('mv', source, target)
        if text is not None:
            self.write(target, text)

    def test_a_same_content_rename_sends_nothing_and_finds_nothing_in_every_mode(self):
        self.rename('lib/same.ts', 'lib/moved.ts')
        for mode in ('normal', 'staged'):
            with self.subTest(mode=mode):
                found, unchecked, analysis = self.scan(self.rule, mode)
                self.assertEqual((found, unchecked), ([], []))
                self.assertEqual((self.sent.names, self.calls), ([], []))
                self.assertEqual(analysis['js-family']['status'], 'not-run')
                self.assertIn('no changed file needed analysis', analysis['js-family']['message'])
        self.commit('commit the rename')
        found, unchecked, _ = self.scan(self.rule)
        self.assertEqual((found, unchecked, self.sent.names, self.calls), ([], [], [], []))

    def test_inventory_has_no_base_so_it_analyzes_everything(self):
        self.rename('lib/same.ts', 'lib/moved.ts')
        found, _, analysis = self.scan(self.rule, 'inventory')
        self.assertEqual(self.sent.names, ['lib/moved.ts', 'lib/old.js', 'vendor/legacy.ts'])
        self.assertEqual(sorted({item['file'] for item in found}), ['lib/old.js', 'vendor/legacy.ts'])
        self.assertEqual(analysis['js-family']['status'], 'ok')

    def test_a_failing_analyzer_cannot_fail_for_a_file_that_needed_no_analysis(self):
        self.rename('lib/same.ts', 'lib/moved.ts')
        for mode, _ in FAILURES + (('sleep', 'timeout'),):
            for scope in ('normal', 'staged'):
                with self.subTest(mode=mode, scope=scope), patch.dict(core.ANALYZER_LIMITS, {'seconds': 1}):
                    self.synthetic(mode)
                    found, unchecked, analysis = self.scan(self.rule, scope)
                    self.assertEqual((found, unchecked, analysis['js-family']['status']), ([], [], 'not-run'))
        self.assertEqual((self.sent.names, self.calls), ([], []))

    def test_a_failure_for_a_changed_file_is_reported_beside_an_exempt_rename(self):
        self.rename('lib/same.ts', 'lib/moved.ts')
        self.write('lib/new.js', '// added\n')
        for mode, status in FAILURES:
            for scope in ('normal', 'staged'):
                if scope == 'staged':
                    self.git('add', 'lib/new.js')
                with self.subTest(mode=mode, scope=scope):
                    self.synthetic(mode)
                    found, unchecked, analysis = self.scan(self.rule, scope)
                    self.assertEqual([(item['file'], item['scope']) for item in found], [('lib/new.js', scope)])
                    self.assertTrue(found[0]['message'].startswith(f'analyzer js-family {status}: '), found)
                    self.assertEqual((unchecked, analysis['js-family']['status']), ([], status))
        self.assertNotIn('lib/moved.ts', self.sent.names)
        self.assertTrue(self.sent.names and set(self.sent.names) == {'lib/new.js'})

    def test_timeout_and_parse_errors_block_the_changed_file_and_never_the_rename(self):
        self.rename('lib/same.ts', 'lib/moved.ts')
        self.write('lib/new.js', '// added\n')
        self.synthetic('sleep')
        with patch.dict(core.ANALYZER_LIMITS, {'seconds': 1}):
            found, _, analysis = self.scan(self.rule)
        self.assertEqual(([item['file'] for item in found], analysis['js-family']['status']), (['lib/new.js'], 'timeout'))
        self.synthetic('ok')
        self.write('lib/new.js', 'SYNTAX // broken\n')
        found, _, _ = self.scan(self.rule)
        self.assertEqual(self.text(found), ['lib/new.js: comments: cannot parse (synthetic syntax error); fix the file'])

    def test_an_edited_rename_is_a_new_file_and_is_analyzed(self):
        self.rename('lib/same.ts', 'lib/moved.ts', 'const same = 1;\n// added while moving\n')
        found, _, _ = self.scan(self.rule)
        self.assertEqual([(item['file'], item['line']) for item in found], [('lib/moved.ts', 2)])
        self.assertEqual(self.sent.names, ['lib/moved.ts'])
        for mode, status in FAILURES:
            with self.subTest(mode=mode):
                self.synthetic(mode)
                found, _, _ = self.scan(self.rule)
                self.assertEqual([item['file'] for item in found], ['lib/moved.ts'])
                self.assertTrue(found[0]['message'].startswith(f'analyzer js-family {status}: '), found)

    def test_a_copy_is_not_a_rename_and_is_analyzed(self):
        self.write('lib/copy.ts', 'const same = 1;\n')
        self.assertEqual(self.scan(self.rule)[:2], ([], []))
        self.assertEqual(self.sent.names, ['lib/copy.ts'])
        self.synthetic('nonzero')
        found, _, _ = self.scan(self.rule)
        self.assertEqual([item['file'] for item in found], ['lib/copy.ts'])

    def test_one_removed_file_exempts_exactly_one_new_file(self):
        self.write('lib/twin.ts', 'const same = 1;\n')
        self.rename('lib/same.ts', 'lib/moved.ts')
        self.assertEqual(self.scan(self.rule)[:2], ([], []))
        self.assertEqual(len(self.sent.names), 1)
        self.assertIn(self.sent.names[0], ('lib/moved.ts', 'lib/twin.ts'))

    def test_a_rename_into_scope_from_an_excluded_path_is_not_exempt(self):
        rule = {**self.rule, 'exclude': ['vendor/*']}
        self.rename('vendor/legacy.ts', 'lib/legacy.ts')
        found, _, _ = self.scan(rule)
        self.assertEqual([(item['file'], item['line']) for item in found], [('lib/legacy.ts', 1)])
        self.assertEqual(self.sent.names, ['lib/legacy.ts'])
        self.synthetic('report')
        found, _, _ = self.scan(rule)
        self.assertTrue(found[0]['message'].startswith('analyzer js-family unavailable: '), found)

    def test_a_rename_out_of_scope_is_never_analyzed(self):
        rule = {**self.rule, 'exclude': ['vendor/*']}
        self.rename('lib/same.ts', 'vendor/same.ts')
        self.synthetic('nonzero')
        self.assertEqual(self.scan(rule)[:2], ([], []))
        self.assertEqual((self.sent.names, self.calls), ([], []))

    def test_an_excluded_or_unselected_file_is_never_sent_even_when_new(self):
        self.write('vendor/new.js', '// excluded\n')
        self.write('docs/readme.md', '# not a governed language\n')
        self.synthetic('nonzero')
        self.assertEqual(self.scan({**self.rule, 'exclude': ['vendor/*']})[:2], ([], []))
        self.assertEqual((self.sent.names, self.calls), ([], []))

    def test_a_deletion_only_edit_still_blocks_beside_a_rename(self):
        self.rename('lib/same.ts', 'lib/moved.ts')
        self.write('lib/old.js', 'export const old = 1; // pre-existing\n')
        self.assertEqual(self.scan(self.rule)[:2], ([], []))
        self.assertEqual(self.sent.names, ['lib/old.js'])
        for mode, status in FAILURES:
            with self.subTest(mode=mode):
                self.synthetic(mode)
                found, _, _ = self.scan(self.rule)
                self.assertEqual([item['file'] for item in found], ['lib/old.js'])
                self.assertTrue(found[0]['message'].startswith(f'analyzer js-family {status}: '), found)

    def test_baseline_line_filtering_never_hides_a_failure_for_an_edit_without_new_comments(self):
        self.write('lib/old.js', 'export const old = 1; // pre-existing\nexport const keep = 3;\n')
        self.assertEqual(self.scan(self.rule)[:2], ([], []))
        for mode, status in FAILURES:
            with self.subTest(mode=mode):
                self.synthetic(mode)
                found, _, _ = self.scan(self.rule)
                self.assertEqual([item['file'] for item in found], ['lib/old.js'])
                self.assertTrue(found[0]['message'].startswith(f'analyzer js-family {status}: '), found)

    def test_the_committed_rename_and_the_working_copy_are_both_exempt_and_both_unsent(self):
        self.rename('lib/same.ts', 'lib/moved.ts')
        self.commit('rename')
        self.synthetic('nonzero')
        self.assertEqual(self.scan(self.rule)[:2], ([], []))
        self.assertEqual((self.sent.names, self.calls), ([], []))

    def test_an_unauthorized_scan_still_lists_a_changed_file_but_never_an_exempt_rename(self):
        self.rename('lib/same.ts', 'lib/moved.ts')
        self.write('lib/new.js', '// added\n')
        found, unchecked, analysis = self.scan(self.rule, run=False)
        self.assertEqual((found, unchecked), ([], ['lib/new.js']))
        self.assertIn('not authorized', analysis['js-family']['message'])
        self.assertEqual((self.sent.names, self.calls), ([], []))


class ApprovalSnapshot(base.Analyzers):
    """The reviewed adapter, its analyzer pins, the contracts and the stored proof come from one validated read."""

    def setUp(self):
        super().setUp()
        self.synthetic('ok')
        self.rule = self.adapter_with()
        self.path = self.repo / '.dune-hook.json'
        self.store = self.home / 'approvals.json'

    def review(self, ask, agent='claude'):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(['approve', '--agent', agent, '--project', str(self.repo), '--home', str(self.home)],
                            ask=ask, interactive=True)
        return code, out.getvalue(), err.getvalue()

    def changed(self, **fields):
        value = CORE.read_json(self.path)
        value['rules']['comments'].update(fields)
        CORE.save(self.path, value)

    def store_bytes(self):
        return self.store.read_bytes() if self.store.exists() else None

    def test_an_unchanged_review_stores_exactly_the_reviewed_proof(self):
        shown = []
        code, out, err = self.review(lambda prompt: shown.append(prompt) or 'approve')
        self.assertEqual(code, 0, err)
        proof = core.adapter(self.repo)[3]
        self.assertEqual(CORE.read_json(self.store), {'claude:' + str(self.repo): proof})
        self.assertIn('sha256 ' + proof['.dune-hook.json'], out)
        self.assertIn('analyzer contracts: {\'js-family\': 3}', out)
        self.assertIn('EXECUTES PROJECT CODE: analyzer js-family', out)

    def test_the_review_reads_the_adapter_once_and_shows_what_the_proof_covers(self):
        reads = []
        genuine = core.adapter_snapshot

        def counted(root):
            result = genuine(root)
            reads.append(result)
            return result
        seen = []
        with patch.object(core, 'adapter_snapshot', counted):
            code, out, _ = self.review(lambda prompt: seen.append(len(reads)) or 'no')
        self.assertEqual((code, seen), (1, [1]))
        self.assertEqual(len(reads), 1)
        self.assertIn('sha256 ' + reads[0].proof['.dune-hook.json'], out)
        self.assertIsNone(self.store_bytes())

    def test_a_change_between_the_snapshot_and_the_review_text_cannot_split_them(self):
        genuine = core.adapter_snapshot
        calls = []

        def mutate_after_first(root):
            result = genuine(root)
            if not calls:
                self.changed(onUnchecked='block')
            calls.append(1)
            return result
        with patch.object(core, 'adapter_snapshot', mutate_after_first):
            code, out, err = self.review(lambda prompt: 'approve')
        self.assertEqual(code, 1)
        self.assertIn('changed after the review; nothing approved', err)
        self.assertNotIn('unchecked languages', out, 'the text must describe the bytes the proof covers, not the later file')
        self.assertIsNone(self.store_bytes())

    def asking(self, mutate):
        def ask(prompt):
            mutate()
            return 'approve'
        return ask

    def test_a_change_during_the_review_refuses_and_leaves_the_store_untouched(self):
        self.ok('approve', '--agent', 'codex', '--project', self.repo, answers=['approve'])
        before = self.store_bytes()
        reviewed = core.adapter(self.repo)[3]
        for label, mutate in (
                ('adapter semantics', lambda: self.changed(onUnchecked='block')),
                ('adapter whitespace', lambda: self.path.write_bytes(self.path.read_bytes() + b'\n')),
                ('adapter pin', lambda: self.changed(analyzers={'js-family': {**PIN['js-family'], 'sha256': '1' * 64}}))):
            with self.subTest(label=label):
                CORE.save(self.path, self.adapter_value())
                code, out, err = self.review(self.asking(mutate))
                self.assertEqual(code, 1)
                self.assertIn('changed after the review; nothing approved', err)
                self.assertEqual(self.store_bytes(), before)
        self.assertEqual(CORE.read_json(self.store), {'codex:' + str(self.repo): reviewed})

    def adapter_value(self):
        return {'schemaVersion': 1, 'rules': {'comments': {'base': self.base, 'analyzers': copy.deepcopy(PIN)}}}

    def test_a_change_to_the_checker_or_guidance_during_the_review_refuses(self):
        for name, mutate in (('checker', lambda: self.write('check.py', 'print("{\\"continue\\": true}")\n')),
                             ('guidance', lambda: self.write('RULES.md', 'changed rules\n'))):
            with self.subTest(name=name):
                self.write('check.py', 'print("{}")\n')
                self.write('RULES.md', 'rules\n')
                CORE.save(self.path, {'schemaVersion': 1, 'checker': 'check.py', 'guidance': ['RULES.md']})
                before = self.store_bytes()
                code, _, err = self.review(self.asking(mutate))
                self.assertEqual(code, 1)
                self.assertIn('changed after the review; nothing approved', err)
                self.assertEqual(self.store_bytes(), before)

    def test_a_change_after_verification_cannot_rebind_the_stored_proof(self):
        reviewed = core.adapter(self.repo)[3]
        genuine = core.transaction

        def mutate_then_write(home, changes, expected=None):
            self.changed(onUnchecked='block')
            return genuine(home, changes, expected)
        with patch.object(core, 'transaction', mutate_then_write):
            code, _, err = self.review(lambda prompt: 'approve')
        self.assertEqual(code, 0, err)
        self.assertEqual(CORE.read_json(self.store), {'claude:' + str(self.repo): reviewed})
        self.assertNotEqual(core.adapter(self.repo)[3], reviewed)
        self.assertFalse(core.approved(self.home, self.repo, 'claude', core.adapter(self.repo)[3]))
        self.assertEqual(self.stop()['stopReason'], 'Dune project execution requires explicit adapter approval for claude.')

    def test_a_change_after_the_confirmation_check_but_before_the_lock_is_refused(self):
        genuine = core.locked

        @contextlib.contextmanager
        def mutate_then_lock(home):
            self.changed(onUnchecked='block')
            with genuine(home):
                yield
        with patch.object(core, 'locked', mutate_then_lock):
            code, _, err = self.review(lambda prompt: 'approve')
        self.assertEqual(code, 1)
        self.assertIn('changed after the review; nothing approved', err)
        self.assertFalse(self.store.exists(), 'the approval store must not be written for an unreviewed adapter')

    def test_a_refused_approval_runs_no_project_code_and_creates_no_store(self):
        marker = self.directory / 'checker-ran.txt'
        self.write('check.py', f'open({str(marker)!r}, "w").write("x")\nprint("{{}}")\n')
        CORE.save(self.path, {'schemaVersion': 1, 'checker': 'check.py'})
        code, _, err = self.review(self.asking(lambda: CORE.save(self.path, {'schemaVersion': 1, 'checker': 'check.py',
                                                                            'timeout': 7})))
        self.assertEqual(code, 1)
        self.assertIn('nothing approved', err)
        self.assertFalse(marker.exists())
        self.assertFalse(self.store.exists())
        self.assertEqual(self.calls, [])

    def test_the_core_entry_point_refuses_a_confirmed_snapshot_that_no_longer_matches(self):
        confirmed = core.adapter_snapshot(self.repo)
        self.changed(onUnchecked='block')
        with self.assertRaisesRegex(ValueError, 'changed after the review'):
            core.approve(self.home, self.repo, 'claude', confirmed.proof['.dune-hook.json'], None,
                         expected=confirmed.proof, confirmed=confirmed)
        self.assertFalse(self.store.exists())
        self.assertFalse(self.home.exists(), 'a refusal must not create the Dune home')

    def test_the_hash_arguments_are_checked_against_the_one_verified_read(self):
        confirmed = core.adapter_snapshot(self.repo)
        with self.assertRaisesRegex(ValueError, 'Review hashes do not match'):
            core.approve(self.home, self.repo, 'claude', '0' * 64, None, confirmed=confirmed)
        with self.assertRaisesRegex(ValueError, 'Review hashes do not match'):
            core.approve(self.home, self.repo, 'claude', confirmed.proof['.dune-hook.json'], '0' * 64, confirmed=confirmed)
        self.assertFalse(self.store.exists())
        result = core.approve(self.home, self.repo, 'claude', confirmed.proof['.dune-hook.json'], None, confirmed=confirmed)
        self.assertEqual(result['proof'], confirmed.proof)

    def test_the_policy_analyzers_report_selection_and_authorization_come_from_one_read(self):
        self.review(lambda prompt: 'approve')
        genuine = core.adapter_snapshot
        reads = []

        def counted(root):
            reads.append(1)
            return genuine(root)
        with patch.object(core, 'adapter_snapshot', counted):
            report = cli.analyzer_report(self.repo, self.home)
        self.assertEqual((len(reads), report['authorization']['claude']), (1, 'current'))

    def test_recording_evidence_starts_no_command_when_the_approved_adapter_changed(self):
        marker = self.directory / 'recorded.txt'
        self.write('.gitignore', IGNORE + 'node_modules/\n.dune-evidence/\n')
        self.write('run.py', f'open({str(marker)!r}, "w").write("x")\n')
        value = {'schemaVersion': 1, 'rules': {'evidence': [
            {'record': '.dune-evidence/t.json', 'command': [sys.executable, 'run.py'], 'covers': ['src/*']}]}}
        CORE.save(self.path, value)
        self.commit('evidence rule')
        self.approve()
        genuine = core.covered

        def mutate(root, entry):
            result = genuine(root, entry)
            value['rules']['evidence'][0]['covers'] = ['src/*', 'tests/*']
            CORE.save(self.path, value)
            return result
        with patch.object(core, 'covered', mutate), self.assertRaisesRegex(ValueError, 'no command was started'):
            core.record_evidence(self.home, self.repo, 'claude')
        self.assertFalse(marker.exists())


class ContractVersion(base.Analyzers):
    """analyzer:js-family contract 3: approvals recorded under contract 1 or 2 are stale; adapters without an analyzer are unaffected."""

    def proof_under(self, contract):
        with patch.dict(core.ANALYZERS['js-family'], {'contract': contract}):
            return core.adapter(self.repo)[3]

    def test_the_contract_is_three_and_the_protocol_is_still_one(self):
        self.assertEqual((core.ANALYZERS['js-family']['contract'], core.ANALYZER_PROTOCOL), (3, 1))
        self.assertEqual({name: item['contract'] for name, item in core.RULES.items()},
                         {'exceptionHandlers': 1, 'restrictedDelays': 1, 'restrictedApis': 1, 'comments': 2,
                          'dependencyBoundaries': 1, 'sha256': 1, 'evidence': 1})
        self.assertEqual(core.ADAPTER_SCHEMA, 1)
        self.synthetic('ok')
        sent = []
        genuine = core.exchange

        def spy(command, request, *rest):
            sent.append(json.loads(request))
            return genuine(command, request, *rest)
        self.adapter_with()
        self.write('lib/a.js', '// a\n')
        with patch.object(core, 'exchange', spy):
            self.scan(CORE.read_json(self.repo / '.dune-hook.json')['rules']['comments'])
        self.assertEqual(sent[0]['protocol'], 1)
        self.assertEqual(set(sent[0]), {'protocol', 'analyzer', 'capability', 'parser', 'files'})

    def test_an_adapter_that_selects_an_analyzer_gets_a_different_proof(self):
        self.adapter_with()
        old, new = self.proof_under(2), self.proof_under(3)
        self.assertNotEqual(old['dune:rule-contracts'], new['dune:rule-contracts'])
        self.assertEqual({k: v for k, v in old.items() if k != 'dune:rule-contracts'},
                         {k: v for k, v in new.items() if k != 'dune:rule-contracts'})
        self.assertEqual(new['dune:rule-contracts'], core.digest(core.encode({'comments': 2, 'analyzer:js-family': 3})))
        self.assertEqual(core.adapter(self.repo)[3], new)

    def store(self, proof):
        self.home.mkdir(parents=True, exist_ok=True)
        CORE.save(self.home / 'approvals.json', {'claude:' + str(self.repo): proof})

    def test_an_adapter_without_an_analyzer_keeps_its_exact_proof(self):
        for rules in ({'comments': {'base': self.base}}, {'restrictedApis': {'base': self.base}},
                      {'comments': {'base': self.base, 'onUnchecked': 'block'}}):
            with self.subTest(rules=list(rules)):
                CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': rules})
                self.assertEqual(self.proof_under(1), self.proof_under(2))
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {'comments': {'base': self.base}}})
        self.assertEqual(self.proof_under(2)['dune:rule-contracts'], core.digest(core.encode({'comments': 2})))

    def test_a_contract_one_approval_is_stale_and_runs_no_analyzer(self):
        self.synthetic('ok')
        self.adapter_with()
        self.write('lib/new.js', '// added\n')
        self.store(self.proof_under(1))
        stored = (self.home / 'approvals.json').read_bytes()
        self.assertEqual(cli.approval_reason(self.home, self.repo, 'claude', core.adapter(self.repo)[3]),
                         'stale: rule contract changed')
        self.assertFalse(core.approved(self.home, self.repo, 'claude', core.adapter(self.repo)[3]))
        result = self.stop()
        self.assertIn('requires explicit adapter approval', result['stopReason'])
        self.assertEqual(self.calls, [])
        code, _, err = self.dune('check', '--project', self.repo, '--analyzers')
        self.assertEqual(code, 1)
        self.assertIn('must be approved first', err)
        self.assertEqual(self.calls, [])
        self.assertEqual((self.home / 'approvals.json').read_bytes(), stored, 'a check must not touch the approval store')

    def test_an_explicit_reapproval_restores_the_current_state_and_the_hook_runs(self):
        self.synthetic('ok')
        self.adapter_with()
        self.write('lib/new.js', '// added\n')
        self.store(self.proof_under(1))
        self.approve()
        self.assertEqual(cli.approval_reason(self.home, self.repo, 'claude', core.adapter(self.repo)[3]), 'current')
        result = self.stop()
        self.assertEqual(result.get('decision'), 'block')
        self.assertIn('lib/new.js:1: comments: remove this comment/docstring', result['reason'])
        self.assertEqual(self.calls, ['ok'])

    def test_the_update_preview_names_the_stale_contract_and_changes_nothing(self):
        self.adapter_with()
        self.store(self.proof_under(1))
        before = (self.home / 'approvals.json').read_bytes()
        preview = cli.update_check(self.home, False, False, [], [])
        project = next(item for item in preview['projects'] if item['root'] == str(self.repo))
        self.assertEqual(project['approval']['claude'], 'stale: rule contract changed')
        self.assertEqual(project['reapprovalRequired'], ['claude'])
        self.assertEqual((self.home / 'approvals.json').read_bytes(), before)

    def test_an_installed_core_is_judged_by_its_own_contract(self):
        self.adapter_with()
        policy = CORE.read_json(self.repo / '.dune-hook.json')
        current, older = core.adapter(self.repo)[3], self.proof_under(1)
        info = {'contracts': {'comments': 2}, 'integrity': 'verified', 'adapterSchema': 1}
        old_core, new_core = {**info, 'analyzers': {'js-family': 1}}, {**info, 'analyzers': {'js-family': 3}}
        self.assertEqual(lifecycle.predicted(old_core, policy, current, current), 'stale')
        self.assertEqual(lifecycle.predicted(new_core, policy, current, older), 'stale')
        self.assertEqual(lifecycle.predicted(new_core, policy, current, current), 'current')
        self.assertEqual(lifecycle.predicted(old_core, policy, current, older), 'current')


class InventoryExit(base.Analyzers):
    """Findings never gate an inventory; an authorized analyzer that did not finish makes the report partial (exit 1)."""

    def setUp(self):
        super().setUp()
        self.synthetic('ok')
        self.write('lib/old.js', 'const old = 1; // pre-existing\n')
        self.write('tools/old.py', 'value = 1  # noqa\n')
        self.commit('pre-existing comments')
        self.base = self.git('rev-parse', 'HEAD')
        self.rule = self.adapter_with()
        self.approve()
        self.calls.clear()

    def inventory(self, *extra):
        code, out, err = self.dune('check', '--project', self.repo, '--mode', 'inventory', *extra)
        return code, (json.loads(out) if out else None), err

    def test_a_normally_completed_inventory_with_findings_still_exits_zero(self):
        code, report, err = self.inventory('--analyzers')
        self.assertEqual((code, err), (0, ''))
        comments = report['rules']['comments']
        self.assertEqual([item['file'] for item in comments['violations']], ['lib/old.js', 'tools/old.py'])
        self.assertEqual(comments['analyzers']['js-family']['status'], 'ok')
        self.assertNotIn('analysisIncomplete', report)
        self.assertEqual(self.calls, ['ok'])

    def test_a_file_that_cannot_be_parsed_is_a_finding_not_an_incomplete_analysis(self):
        self.write('lib/broken.js', 'SYNTAX // broken\n')
        code, report, err = self.inventory('--analyzers')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('cannot parse', json.dumps(report['rules']['comments']['violations']))
        self.assertNotIn('analysisIncomplete', report)

    def test_an_authorized_analyzer_failure_exits_nonzero_and_keeps_the_partial_report(self):
        for mode, status in base_failures():
            with self.subTest(mode=mode), patch.dict(core.ANALYZER_LIMITS, {'seconds': 1}):
                self.synthetic(mode)
                code, report, err = self.inventory('--analyzers')
                self.assertEqual(code, 1)
                self.assertIn('the analysis did not complete', err)
                self.assertIn(f'analyzer js-family {status}', err)
                comments = report['rules']['comments']
                self.assertEqual(comments['analyzers']['js-family']['status'], status)
                self.assertTrue(comments['analyzers']['js-family']['message'])
                self.assertEqual(report.get('analysisIncomplete'), [f'analyzer js-family {status}: '
                                                                + comments['analyzers']['js-family']['message']])
                files = [item['file'] for item in comments['violations']]
                self.assertIn('tools/old.py', files, 'findings obtained before the failure must be kept')
                self.assertTrue(any(item['message'].startswith(f'analyzer js-family {status}') for item in comments['violations']))

    def test_a_file_over_the_analyzer_limit_makes_the_inventory_incomplete(self):
        self.write('lib/huge.js', '// ' + 'x' * 64 + '\n')
        with patch.dict(core.ANALYZER_LIMITS, {'file': 16}):
            code, report, err = self.inventory('--analyzers')
        self.assertEqual(code, 1)
        self.assertEqual(report['rules']['comments']['analyzers']['js-family']['status'], 'limit')
        self.assertIn('analyzer js-family limit', (report.get('analysisIncomplete') or [''])[0])

    def test_unchecked_stays_a_legitimate_result_when_no_analyzer_was_authorized_to_run(self):
        code, report, err = self.inventory()
        self.assertEqual((code, err), (0, ''))
        comments = report['rules']['comments']
        self.assertEqual(comments['analyzers']['js-family']['status'], 'not-run')
        self.assertIn('not authorized', comments['analyzers']['js-family']['message'])
        self.assertEqual(comments['unchecked'], ['lib/old.js'])
        self.assertNotIn('analysisIncomplete', report)
        self.assertEqual(self.calls, [])
        self.synthetic('nonzero')
        self.assertEqual(self.inventory()[0], 0, 'a failing analyzer is never started without --analyzers')
        self.assertEqual(self.calls, [])

    def test_an_adapter_without_analyzers_and_an_unapproved_adapter_keep_their_behavior(self):
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {'comments': {'base': self.base}}})
        self.commit('no analyzers')
        code, report, err = self.inventory()
        self.assertEqual((code, err, 'analysisIncomplete' in report), (0, '', False))
        code, out, err = self.dune('check', '--project', self.repo, '--mode', 'inventory', '--analyzers')
        self.assertEqual((code, out), (1, ''))
        self.assertIn('selects no analyzers', err)

    def test_a_selected_analyzer_with_nothing_to_analyze_is_not_a_failure(self):
        for name in ('lib/old.js',):
            (self.repo / name).unlink()
        self.synthetic('nonzero')
        code, report, err = self.inventory('--analyzers')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(report['rules']['comments']['analyzers']['js-family']['status'], 'not-run')
        self.assertEqual(self.calls, [])

    def test_findings_alone_gate_normal_and_staged_but_never_inventory(self):
        self.write('lib/new.js', '// added\n')
        for mode in ('normal', 'inventory'):
            with self.subTest(mode=mode):
                code, out, err = self.dune('check', '--project', self.repo, '--mode', mode, '--analyzers')
                self.assertEqual(code, 1 if mode == 'normal' else 0)
                self.assertEqual(json.loads(out)['rules']['comments']['analyzers']['js-family']['status'], 'ok')
        self.synthetic('nonzero')
        code, out, err = self.dune('check', '--project', self.repo, '--analyzers')
        self.assertEqual(code, 1)
        self.assertIn('the analysis did not complete', err)


def base_failures():
    return (('report', 'unavailable'), ('report-incompatible', 'incompatible'), ('nonzero', 'failed'),
            ('not-json', 'invalid-output'), ('identity', 'invalid-output'), ('sleep', 'timeout'))


class Interruption(base.Analyzers):
    """The process Dune started is stopped and reaped on every exit path; the original exception is never replaced."""

    def started(self, interrupt=False, hostile_kill=False):
        """Only the analyzer process is recorded, interrupted or made hard to signal; git children run normally."""
        processes = []
        script = str(self.script)

        class Recording(base.subprocess.Popen):
            def __init__(inner, *args, **kwargs):
                super().__init__(*args, **kwargs)
                ours = script in map(str, args[0] if args and isinstance(args[0], list) else [])
                inner.interrupts = 1 if interrupt and ours else 0
                inner.ours = ours
                if ours:
                    processes.append(inner)

            def wait(inner, timeout=None):
                if inner.interrupts and timeout is not None and inner.returncode is None:
                    inner.interrupts -= 1
                    raise KeyboardInterrupt
                return super().wait(timeout)

            def kill(inner):
                if hostile_kill and inner.ours and inner.returncode is None and not getattr(inner, 'refused', False):
                    inner.refused = True
                    raise PermissionError('synthetic refusal to signal')
                return super().kill()
        return patch.object(core.subprocess, 'Popen', Recording), processes

    def threads(self):
        started = []
        genuine = core.threading.Thread

        class Recording(genuine):
            def __init__(inner, *args, **kwargs):
                super().__init__(*args, **kwargs)
                started.append(inner)
        return patch.object(core.threading, 'Thread', Recording), started

    def run_exchange(self, mode, **limits):
        self.synthetic(mode)
        files = [('0', 'a.js', 'one\n// two\n')]
        with patch.dict(core.ANALYZER_LIMITS, limits):
            return core.run_analyzer(self.repo, 'js-family', PIN, 'comments', files, core.time.monotonic() + 60)

    def test_a_keyboard_interrupt_stops_reaps_and_propagates_unchanged(self):
        recorder, processes = self.started(interrupt=True)
        pool, threads = self.threads()
        begin = time.monotonic()
        with recorder, pool, self.assertRaises(KeyboardInterrupt):
            self.run_exchange('sleep', seconds=30)
        self.assertLess(time.monotonic() - begin, 20)
        self.assertEqual(len(processes), 1)
        self.assertIsNotNone(processes[0].returncode, 'the interrupted process must be reaped, not merely signalled')
        self.assertTrue(all(not thread.is_alive() for thread in threads))

    def test_a_cleanup_failure_never_replaces_the_interrupt(self):
        recorder, processes = self.started(interrupt=True, hostile_kill=True)
        raised = None
        try:
            with recorder:
                try:
                    self.run_exchange('sleep', seconds=30)
                except BaseException as error:
                    raised = error
        finally:
            for process in processes:
                if process.poll() is None:
                    base.subprocess.Popen.kill(process)
                    process.wait()
        self.assertIsInstance(raised, KeyboardInterrupt, repr(raised))

    def test_a_timeout_stops_and_reaps_the_process_and_reports_the_status(self):
        recorder, processes = self.started()
        with recorder:
            result = self.run_exchange('sleep', seconds=1)
        self.assertEqual(result['status'], 'timeout')
        self.assertEqual(len(processes), 1)
        self.assertTrue(all(p.returncode is not None for p in processes))

    def test_a_resource_limit_abort_stops_and_reaps_the_process(self):
        recorder, processes = self.started()
        pool, threads = self.threads()
        with recorder, pool:
            result = self.run_exchange('flood', output=4096, seconds=5)
        self.assertEqual(result['status'], 'invalid-output')
        self.assertEqual(len(processes), 1)
        self.assertTrue(all(p.returncode is not None for p in processes))
        self.assertTrue(all(not thread.is_alive() for thread in threads))

    def test_every_reader_shares_one_grace_deadline(self):
        timeouts = []
        genuine = core.threading.Thread

        class Timed(genuine):
            def join(inner, timeout=None):
                timeouts.append(timeout)
                return super().join(timeout)
        with patch.object(core.threading, 'Thread', Timed):
            begin = time.monotonic()
            result = self.run_exchange('grandchild', seconds=1, grace=3)
            elapsed = time.monotonic() - begin
        self.assertEqual(result['status'], 'timeout')
        self.assertEqual(len(timeouts), 3)
        self.assertLessEqual(sum(timeouts), 3.0 + 0.05, timeouts)
        self.assertLess(elapsed, 1 + 3 + 2.5, 'the exchange waited longer than one grace period for its readers')

    def test_a_clean_exit_keeps_the_exit_status_and_diagnostics(self):
        seen = []
        genuine = core.exchange

        def spy(*args):
            outcome = genuine(*args)
            seen.append(outcome)
            return outcome
        with patch.object(core, 'exchange', spy):
            result = self.run_exchange('nonzero')
        self.assertEqual((seen[0].status, seen[0].returncode), ('exited', 1))
        self.assertIn(b'synthetic crash', seen[0].stderr)
        self.assertIn('exited with status 1: synthetic crash', result['message'])

    def test_the_stop_hook_reports_an_interrupted_run_as_incomplete_not_as_a_pass(self):
        self.synthetic('sleep')
        self.adapter_with()
        self.write('lib/new.js', '// added\n')
        self.approve()
        recorder, processes = self.started(interrupt=True)
        with recorder, self.assertRaises(KeyboardInterrupt):
            self.stop()
        self.assertEqual(len(processes), 1)
        self.assertTrue(all(p.returncode is not None for p in processes))


class RealParser(base.Analyzers):
    """The pinned @babel/parser under real node. A missing provision is a failure, never a skip."""

    NAMES = ('a.js', 'a.cjs', 'a.mjs', 'a.jsx', 'a.ts', 'a.cts', 'a.mts', 'a.tsx')

    def setUp(self):
        super().setUp()
        self.assertTrue((base.PARSER / 'package.json').is_file(), 'run `npm ci --ignore-scripts` in tests/parsers first')
        self.assertIsNotNone(shutil.which('node'), 'node must be on PATH')
        target = self.repo / 'node_modules' / '@babel' / 'parser'
        shutil.copytree(base.PARSER, target, ignore=shutil.ignore_patterns('__pycache__'))
        report = core.parser_report(self.repo)['js-family:@babel/parser']
        self.pins = {'js-family': {'parser': '@babel/parser', 'sha256': report['sha256']}}

    def analyze(self, name, text):
        result = core.run_analyzer(self.repo, 'js-family', self.pins, 'comments', [('0', name, text)],
                                   core.time.monotonic() + 60)
        self.assertEqual(result['status'], 'ok', result)
        return result['results']['0']


class CtsContract(RealParser):
    """.cts is CommonJS-style: no top-level await, await only inside functions; the TypeScript CommonJS forms work."""

    TOP = 'top-level await is not valid in a .cts file'

    def test_a_top_level_await_is_rejected_in_cts_with_a_named_reason(self):
        for text in ('await load();\n', 'const x = await load();\n', 'export const y = await load();\n',
                     'for await (const item of source) { item; }\n', 'if (a) { await load(); }\n'):
            with self.subTest(text=text):
                item = self.analyze('a.cts', text)
                self.assertEqual((item['status'], item.get('message')), ('parse-error', self.TOP))

    def test_await_inside_any_function_is_accepted_in_cts(self):
        for text in ('async function f() { await g(); }\n', 'const f = async () => { await g(); };\n',
                     'const f = async function () { for await (const x of y) { x; } };\n',
                     'class C { async m() { await g(); } }\n', 'const o = { async m() { await g(); } };\n',
                     'async function outer() { async function inner() { await g(); } await inner(); }\n',
                     'async function f() { if (a) { for (;;) { await g(); } } }\n'):
            with self.subTest(text=text):
                self.assertEqual(self.analyze('a.cts', text + '// c\n')['status'], 'ok')

    def test_the_commonjs_forms_of_typescript_are_unaffected(self):
        for text in ('import fs = require("fs");\nexport = fs;\n', 'const a = 1;\nexport = a;\n',
                     'import type { T } from "./t";\nconst v: T = 1;\nmodule.exports = v;\n',
                     'import a from "a";\nexport default a;\n', 'const a = require("a");\nmodule.exports = a;\n',
                     'async function f() { return import("x"); }\nexport = f;\n'):
            with self.subTest(text=text):
                self.assertEqual(self.analyze('a.cts', text)['status'], 'ok')

    def test_mts_keeps_its_top_level_await_and_the_other_extensions_are_unchanged(self):
        text = 'const x = await load();\nfor await (const item of source) { item; }\nexport {};\n'
        self.assertEqual(self.analyze('a.mts', text)['status'], 'ok')
        self.assertEqual(self.analyze('a.mjs', text)['status'], 'ok')
        self.assertEqual(self.analyze('a.ts', text)['status'], 'ok')
        self.assertEqual(self.analyze('a.cjs', 'await load();\n')['status'], 'parse-error')

    def test_the_scan_reports_a_top_level_await_in_cts_as_an_unparsable_file(self):
        rule = self.adapter_with(self.pins)
        rule['base'] = self.base
        self.write('lib/new.cts', 'const x = await load();\n// c\n')
        self.write('lib/fine.cts', 'async function f() { await g(); }\n')
        found, _, _ = self.scan(rule)
        self.assertEqual(self.text(found), [f'lib/new.cts: comments: cannot parse ({self.TOP}); fix the file'])


class Documentation(unittest.TestCase):
    def read(self, name):
        return (ROOT / name).read_text(encoding='utf-8')

    def test_the_analyzer_contract_is_three_everywhere_it_is_described(self):
        for name in ('docs/analyzers.md', 'docs/contracts.md', 'docs/lifecycle.md', 'docs/cli.md', 'docs/usage.md',
                     'CHANGELOG.md', 'DEVELOPMENT_CHECKPOINT.md'):
            with self.subTest(name=name):
                self.assertIn('analyzer contract 3', self.read(name))
        analyzers = self.read('docs/analyzers.md')
        for phrase in ('prerelease', 'contract 1', 're-approval', 'protocol 1', 'wire'):
            self.assertIn(phrase, analyzers)

    def test_the_approval_snapshot_lifecycle_is_documented(self):
        text = self.read('docs/contracts.md')
        for phrase in ('one validated snapshot', 'reviewed proof', 'nothing approved', 'approval store'):
            self.assertIn(phrase, text)
        self.assertIn('approval snapshot', self.read('docs/cli.md'))
        self.assertIn('Approval snapshot', self.read('DEVELOPMENT_CHECKPOINT.md'))

    def test_the_inventory_exit_and_the_loader_boundary_are_stated_precisely(self):
        analyzers = self.read('docs/analyzers.md')
        cli_text = self.read('docs/cli.md')
        for text in (analyzers, cli_text):
            self.assertIn('never gates because of findings', text)
            self.assertIn('operational error', text)
            self.assertIn('analysis did not complete', text)
            self.assertIn('analysisIncomplete', text)
        self.assertNotIn('exit 0 is unconditional', analyzers)
        self.assertIn('loader restriction', analyzers)
        self.assertIn('not an operating-system sandbox', analyzers)
        self.assertIn('not a TypeScript compiler', analyzers)
        self.assertIn('direct child', analyzers)
        self.assertIn('top-level await', analyzers)

    def test_the_rename_exemption_and_the_analyzer_plan_are_documented(self):
        text = self.read('docs/analyzers.md')
        for phrase in ('needs no analysis', 'rename exemption', 'analyzer plan'):
            self.assertIn(phrase, text)


if __name__ == '__main__':
    unittest.main()
