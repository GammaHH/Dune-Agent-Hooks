"""Stage 1: structured violations, inventory and staged scopes, unchecked policy, capability diagnostics.

Isolated Git fixtures and the real Core. No agent runtime, no live settings, approvals or hooks.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from unittest.mock import patch

from support import CORE
from test_dune_cli import Dune
from test_universal import Project

COMMENT_FIX = 'express intent in names, types or tests'
SUPPORTED = 'a changed file of a language Dune cannot check'


class Verdicts(Project):
    """The Stop hook: external text, proofs and continuation are exactly the legacy ones."""

    def test_structured_records_render_to_the_exact_legacy_hook_text(self):
        self.put('app.py', '# legacy comment\nvalue = 1  # patch\n')
        found, unchecked = CORE.scan_comments(self.repo, {'base': self.base})
        self.assertEqual(unchecked, [])
        self.assertEqual(found, [{'rule': 'comments', 'file': 'app.py', 'line': 2, 'message': 'remove this comment/docstring',
                                  'fix': COMMENT_FIX, 'scope': 'normal'}])
        legacy = 'app.py:2: comments: remove this comment/docstring; ' + COMMENT_FIX
        self.assertEqual(CORE.render(found[0]), legacy)
        self.assertEqual(CORE.check_comments(self.repo, {'base': self.base}), ([legacy], []))
        response = self.stop()
        self.assertEqual(set(response), {'decision', 'reason'})
        self.assertEqual(response['reason'], legacy)

    def test_every_rule_message_keeps_its_legacy_shape(self):
        self.assertEqual(CORE.check_comments(self.repo, {'base': '0' * 40}),
                         (['.dune-hook.json: comments: base commit 000000000000 is unavailable; restore that history'], []))
        self.put('app.py', '# legacy comment\nvalue = 1  # patch\n')
        self.commit()
        self.put('app.py', '# legacy comment\nvalue = 1\n')
        self.put('bad.py', 'def (\n')
        digest = CORE.digest(b'frozen\n')
        self.configure({'comments': {}, 'sha256': {'pinned.txt': 'a' * 64, 'gone.txt': 'b' * 64},
                        'evidence': [{'record': 'evidence.json', 'covers': ['app.py'], 'command': ['python', '-V']}]})
        lines = self.stop()['reason'].splitlines()
        self.assertEqual(lines[0], 'app.py:2: comments: remove this comment/docstring (committed in HEAD); ' + COMMENT_FIX)
        self.assertRegex(lines[1], r'^bad\.py: comments: cannot parse \(.*\); fix the file$')
        self.assertEqual(lines[2], 'gone.txt: sha256: pinned file missing; restore it')
        self.assertEqual(lines[3], f'pinned.txt: sha256: got {digest[:12]}, pinned aaaaaaaaaaaa; '
                                   'restore the file (changing the pin needs user re-approval)')
        self.assertTrue(lines[4].startswith('evidence.json: evidence: missing or unusable record ('), lines[4])
        self.assertTrue(lines[5].startswith('Refresh evidence after fixing: '), lines[5])
        self.assertEqual(len(lines), 6)

    def test_schema_one_adapter_proof_and_approval_are_unchanged(self):
        with patch.dict(CORE.RULES['comments'], contract=1):
            self.approve()
            self.check_legacy_approval()
        self.assertEqual(CORE.RULES['comments']['contract'], 2)
        self.assertEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'stale')
        self.assertEqual(CORE.adapter(self.repo)[3]['dune:rule-contracts'], CORE.digest(CORE.encode({'comments': 2})))
        response = self.stop()
        self.assertFalse(response['continue'])
        self.assertIn('explicit adapter approval', response['stopReason'])

    def check_legacy_approval(self):
        data = (self.repo / '.dune-hook.json').read_bytes()
        self.assertEqual(CORE.adapter(self.repo)[3], {'.dune-hook.json': CORE.digest(data)})
        self.assertEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'current')
        self.assertEqual(CORE.RULES['comments']['contract'], 1)
        self.assertEqual(self.stop(), {})
        self.put('app.py', '# legacy comment\nvalue = 1  # patch\n')
        self.assertEqual(self.stop()['decision'], 'block')
        self.assertIn('remains blocked', self.stop(stop_hook_active=True)['stopReason'])

    def test_unchecked_languages_report_by_default_and_block_only_by_explicit_choice(self):
        self.put('web.tsx', '// why\nconst a = 1\n')
        reported = self.stop()
        self.assertNotIn('decision', reported)
        self.assertIn('did not check comments in 1 changed file(s): web.tsx', reported['systemMessage'])
        self.configure({'comments': {'onUnchecked': 'report'}})
        self.assertEqual(self.stop(), reported)
        self.configure({'comments': {'onUnchecked': 'block'}})
        blocked = self.stop()
        self.assertEqual(blocked.get('decision'), 'block')
        self.assertEqual(blocked.get('reason'), f'web.tsx: comments: {SUPPORTED}; check it with a project checker, or set '
                                            'rules.comments.onUnchecked to "report" (the adapter change needs re-approval)')
        self.assertNotIn('systemMessage', blocked)
        self.assertIn('remains blocked', self.stop(stop_hook_active=True)['stopReason'])
        self.configure({'comments': {'onUnchecked': 'block', 'exclude': ['*.tsx']}})
        self.assertEqual(self.stop(), {})
        self.configure({'comments': {'onUnchecked': 'block'}})
        (self.repo / 'web.tsx').unlink()
        self.put('app.py', '# legacy comment\nvalue = 2\n')
        self.assertEqual(self.stop(), {})

    def test_policy_values_are_validated_and_an_edit_needs_reapproval(self):
        for value in ('Block', 'warn', True, ['block'], None, 1):
            with self.subTest(value=value):
                CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {
                    'comments': {'base': self.base, 'onUnchecked': value}}})
                with self.assertRaisesRegex(ValueError, 'onUnchecked'):
                    CORE.adapter(self.repo)
        self.configure({'comments': {}})
        self.configure({'comments': {'onUnchecked': 'block'}}, approve=False)
        self.put('web.tsx', '// why\n')
        self.assertIn('requires explicit adapter approval', self.stop()['stopReason'])

    def test_stop_hook_scope_is_not_changed_by_the_index(self):
        self.put('app.py', '# legacy comment\nvalue = 1  # patch\n')
        self.git('add', 'app.py')
        self.put('app.py', '# legacy comment\nvalue = 1\n')
        self.assertEqual(self.stop(), {})
        self.put('app.py', '# legacy comment\nvalue = 1\n')
        self.git('add', 'app.py')
        self.put('app.py', '# legacy comment\nvalue = 1  # patch\n')
        self.assertIn('app.py:2: comments:', self.stop()['reason'])


class Scopes(Dune):
    def setUp(self):
        super().setUp()
        self.git('config', 'core.autocrlf', 'false')
        self.write('legacy.py', '# legacy comment\nvalue = 1\n')
        self.write('web.ts', '// legacy\nconst a = 1\n')
        self.commit('legacy')
        self.base = self.git('rev-parse', 'HEAD')

    def rule(self, **extra):
        return {'base': self.base, **extra}

    def scan(self, mode, **extra):
        return CORE.scan_comments(self.repo, self.rule(**extra), mode)

    def snapshot(self):
        files = {path.relative_to(self.repo).as_posix(): CORE.digest(path.read_bytes())
                 for path in sorted(self.repo.rglob('*')) if path.is_file() and '.git' not in path.relative_to(self.repo).parts}
        return {'index': (self.repo / '.git' / 'index').read_bytes(), 'files': files, 'staged': self.git('ls-files', '--stage'),
                'refs': self.git('for-each-ref'), 'head': self.git('rev-parse', 'HEAD')}

    def where(self, found):
        return sorted((item['file'], item['line'], item['message'].split(' (')[0]) for item in found)

    def merge_conflict(self):
        self.git('checkout', '-b', 'side')
        self.write('legacy.py', '# legacy comment\nvalue = 2\n')
        self.commit('side')
        self.git('checkout', '-')
        self.write('legacy.py', '# legacy comment\nvalue = 3\n')
        self.commit('main')
        result = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', '-C', str(self.repo), 'merge', 'side'],
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(self.git('ls-files', '--unmerged'))

    def test_staged_reads_index_blobs_and_never_the_working_tree(self):
        self.write('legacy.py', '# legacy comment\nvalue = 1  # staged\n')
        self.git('add', 'legacy.py')
        self.write('legacy.py', '# legacy comment\nvalue = 1\n')
        found, _ = self.scan('staged')
        self.assertEqual(self.where(found), [('legacy.py', 2, 'remove this comment/docstring')])
        self.assertEqual(found[0]['scope'], 'staged')
        self.assertEqual(self.scan('normal')[0], [])
        self.write('legacy.py', '# legacy comment\nvalue = 1\n')
        self.git('add', 'legacy.py')
        self.write('legacy.py', '# legacy comment\nvalue = 1  # unstaged\n')
        self.assertEqual(self.scan('staged'), ([], []))
        self.assertEqual(self.where(self.scan('normal')[0]), [('legacy.py', 2, 'remove this comment/docstring')])

    def test_partial_staging_inspects_only_the_staged_hunks(self):
        self.write('legacy.py', '# legacy comment\nvalue = 1\nother = 2  # staged\n')
        self.git('add', 'legacy.py')
        self.write('legacy.py', '# legacy comment\nvalue = 1  # later\nother = 2\n')
        self.assertEqual(self.where(self.scan('staged')[0]), [('legacy.py', 3, 'remove this comment/docstring')])

    def test_staged_deletion_rename_and_untracked_recreation(self):
        self.git('rm', '-q', 'legacy.py')
        self.write('legacy.py', '# contradictory working tree\n')
        self.assertEqual(self.scan('staged'), ([], []))
        self.git('reset', '-q', '--hard')
        self.git('mv', 'legacy.py', 'moved.py')
        self.assertEqual(self.scan('staged'), ([], []))
        self.write('moved.py', '# legacy comment\nvalue = 1  # added\n')
        self.git('add', 'moved.py')
        self.assertEqual(self.where(self.scan('staged')[0]), [('moved.py', 1, 'remove this comment/docstring'),
                                                              ('moved.py', 2, 'remove this comment/docstring')])

    def test_binary_unsupported_and_unchecked_staged_files(self):
        (self.repo / 'blob.py').write_bytes(b'\x00\xff\xfe\x00')
        (self.repo / 'data.bin').write_bytes(b'# not source\x00\xff')
        (self.repo / 'blob.tsx').write_bytes(b'\x00\xff//\x00')
        self.git('add', '-A')
        found, unchecked = self.scan('staged')
        self.assertEqual([(i['file'], i['fix']) for i in found], [('blob.py', 'fix the file')])
        self.assertRegex(found[0]['message'], r'^cannot parse \(')
        self.assertEqual(unchecked, ['blob.tsx'])
        found, unchecked = self.scan('staged', onUnchecked='block')
        self.assertEqual(sorted(i['file'] for i in found), ['blob.py', 'blob.tsx'])
        self.assertEqual(unchecked, [])

    def test_unmerged_index_entries_fail_closed_only_for_governed_files(self):
        self.merge_conflict()
        found, _ = self.scan('staged')
        self.assertEqual([(i['file'], i['message'], i['fix']) for i in found],
                         [('legacy.py', 'unmerged index entry; the merge is unresolved', 'resolve and stage the file')])
        self.assertEqual(self.scan('staged', exclude=['legacy.py']), ([], []))
        self.assertEqual(self.scan('staged', include=['*.ts']), ([], []))

    def test_unavailable_base_is_a_violation_but_inventory_needs_no_base(self):
        expected = '.dune-hook.json: comments: base commit 000000000000 is unavailable; restore that history'
        for mode in ('normal', 'staged'):
            found, unchecked = CORE.scan_comments(self.repo, {'base': '0' * 40}, mode)
            self.assertEqual(([CORE.render(i) for i in found], unchecked), ([expected], []), mode)
        found, _ = CORE.scan_comments(self.repo, {'base': '0' * 40}, 'inventory')
        self.assertEqual(self.where(found), [('legacy.py', 1, 'remove this comment/docstring')])

    def test_inventory_reports_every_working_tree_finding_without_gating(self):
        found, unchecked = self.scan('inventory')
        self.assertEqual(self.where(found), [('legacy.py', 1, 'remove this comment/docstring')])
        self.assertEqual(unchecked, ['web.ts'])
        self.assertEqual(self.scan('normal'), ([], []))
        self.git('rm', '-q', '--cached', 'legacy.py')
        self.write('fresh.py', 'def f():\n    """doc"""\n')
        found, _ = self.scan('inventory')
        self.assertEqual(self.where(found), [('fresh.py', 2, 'remove this comment/docstring'),
                                             ('legacy.py', 1, 'remove this comment/docstring')])
        found, unchecked = self.scan('inventory', onUnchecked='block', exclude=['fresh.py'])
        self.assertEqual((self.where(found), unchecked), ([('legacy.py', 1, 'remove this comment/docstring')], ['web.ts']))

    def test_unchecked_policy_in_staged_scope(self):
        self.write('web.ts', '// legacy\nconst a = 2\n')
        self.git('add', 'web.ts')
        self.assertEqual(self.scan('staged'), ([], ['web.ts']))
        found, unchecked = self.scan('staged', onUnchecked='block')
        self.assertEqual(([i['file'] for i in found], unchecked), (['web.ts'], []))
        self.git('reset', '-q', 'web.ts')
        self.assertEqual(self.scan('staged', onUnchecked='block'), ([], []))

    def test_paths_and_line_endings_are_exact_on_every_platform(self):
        name = '雪 dir/with space.py'
        self.write(name, 'a = 1\r\nb = 2  # staged\r\nc = 3\r\n')
        self.git('add', '-A')
        self.write(name, 'a = 1\nb = 2\nc = 3\n')
        found, _ = self.scan('staged')
        self.assertEqual(self.where(found), [(name, 2, 'remove this comment/docstring')])
        self.assertEqual(self.where(self.scan('inventory')[0]), [('legacy.py', 1, 'remove this comment/docstring')])
        self.write('legacy.py', '# legacy comment\r\nvalue = 1  # unstaged\r\n')
        self.assertEqual(self.where(self.scan('staged')[0]), [(name, 2, 'remove this comment/docstring')])

    def test_scope_patterns_apply_to_every_mode(self):
        self.write('skip/x.py', 'a = 1  # no\n')
        self.write('keep/y.py', 'a = 1  # no\n')
        self.git('add', '-A')
        for mode in ('normal', 'staged', 'inventory'):
            found, _ = self.scan(mode, include=['keep/*'], exclude=['skip/*'])
            self.assertEqual([i['file'] for i in found], ['keep/y.py'], mode)

    def test_scans_are_read_only(self):
        self.write('legacy.py', '# legacy comment\nvalue = 1  # staged\n')
        self.git('add', 'legacy.py')
        self.write('new.py', 'a = 1  # untracked\n')
        before = self.snapshot()
        for mode in CORE.MODES:
            self.scan(mode)
            self.scan(mode, onUnchecked='block')
        self.assertEqual(self.snapshot(), before)

    def test_unknown_mode_is_rejected(self):
        for mode in ('', 'STAGED', 'index', None):
            with self.assertRaisesRegex(ValueError, 'Unknown check mode'):
                CORE.scan_comments(self.repo, self.rule(), mode)


class Check(Dune):
    def setUp(self):
        super().setUp()
        self.write('legacy.py', '# legacy comment\nvalue = 1\n')
        self.commit('legacy')
        self.base = self.git('rev-parse', 'HEAD')
        self.save({'comments': {'base': self.base}})

    def save(self, rules, **extra):
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': rules, **extra})

    def check(self, mode=None, expect=0):
        code, out, err = self.dune('check', '--project', self.repo, *(['--mode', mode] if mode else []))
        self.assertEqual(code, expect, err + out)
        return json.loads(out)

    def test_check_modes_exit_codes_and_report_shape(self):
        report = self.check()
        self.assertEqual((report['mode'], report['writes'], report['executed']),
                         ('normal', 'none', 'no project-controlled program'))
        self.assertEqual(report['rules']['comments'], {'violations': [], 'unchecked': [], 'onUnchecked': 'report'})
        self.write('legacy.py', '# legacy comment\nvalue = 1  # patch\n')
        self.git('add', 'legacy.py')
        for mode in ('normal', 'staged'):
            found = self.check(mode, expect=1)['rules']['comments']['violations']
            self.assertEqual([(i['file'], i['line'], i['scope']) for i in found], [('legacy.py', 2, mode)])
        inventory = self.check('inventory')['rules']['comments']['violations']
        self.assertEqual(sorted(i['line'] for i in inventory), [1, 2])

    def test_check_reports_what_it_does_not_evaluate(self):
        self.save({'comments': {'base': self.base, 'onUnchecked': 'block'}, 'sha256': {'legacy.py': 'a' * 64},
                   'evidence': [{'record': 'e.json', 'covers': ['legacy.py'], 'command': ['python', '-V']}]},
                  checker='checker.py')
        self.write('checker.py', 'print("{}")\n')
        report = self.check('staged')
        self.assertEqual(sorted(report['notChecked']), ['checker', 'evidence', 'sha256'])
        self.assertEqual(report['rules']['comments']['onUnchecked'], 'block')

    def test_invalid_mode_adapter_and_non_repository_are_refused(self):
        with self.assertRaises(SystemExit):
            self.dune('check', '--project', self.repo, '--mode', 'index')
        (self.repo / '.dune-hook.json').write_text('{"schemaVersion": 2}', encoding='utf-8')
        code, _, err = self.dune('check', '--project', self.repo)
        self.assertEqual(code, 1)
        self.assertIn('Unsupported Dune project adapter schema', err)
        outside = self.directory / 'not a repo'
        outside.mkdir()
        code, _, err = self.dune('check', '--project', outside)
        self.assertEqual(code, 1)
        self.assertIn('Not inside a Git repository', err)

    def test_unapproved_project_programs_never_run_and_nothing_is_written(self):
        self.write('checker.py', 'import pathlib\npathlib.Path("checker-ran.txt").write_text("x")\nprint("{}")\n')
        self.write('writer.py', 'import pathlib\npathlib.Path("writer-ran.txt").write_text("x")\n')
        self.write('web.ts', '// legacy\n')
        self.git('add', '-A')
        self.save({'comments': {'base': self.base},
                   'evidence': [{'record': 'e.json', 'covers': ['legacy.py'], 'command': [sys.executable, 'writer.py']}]},
                  checker='checker.py')
        self.git('add', '.dune-hook.json')
        files = sorted(path.name for path in self.repo.iterdir())
        for mode in CORE.MODES:
            self.check(mode)
        for marker in ('checker-ran.txt', 'writer-ran.txt', 'e.json'):
            self.assertFalse((self.repo / marker).exists(), marker)
        self.assertEqual(sorted(path.name for path in self.repo.iterdir()), files)
        self.assertFalse(self.home.exists())
        self.assertEqual(self.approvals(), {})

    def test_rules_report_capabilities_without_state(self):
        report = json.loads(self.ok('rules'))
        comments = report['rules']['comments']
        self.assertEqual((comments['contract'], comments['modes'], comments['onUnchecked'], comments['onUncheckedDefault']),
                         (2, ['normal', 'inventory', 'staged'], ['report', 'block'], 'report'))
        self.assertFalse(comments['extensionCaseSensitive'])
        self.assertIn('working-tree adapter', report['modeSemantics']['staged'])
        for name in ('sha256', 'evidence'):
            self.assertEqual((report['rules'][name]['modes'], report['rules'][name]['executesProjectCode']), (['normal'], False))
        self.assertEqual(set(report['modeSemantics']), set(CORE.MODES))
        self.assertIn('not per-project', report['contractSemantics'])
        self.assertFalse(self.home.exists())

    def test_approval_preview_names_the_unchecked_policy_only_when_chosen(self):
        self.assertNotIn('unchecked languages', self.approval_text())
        self.save({'comments': {'base': self.base, 'onUnchecked': 'block'}})
        self.assertIn('; unchecked languages: block', self.approval_text())

    def approval_text(self):
        return self.dune('approve', '--agent', 'claude', '--project', self.repo, answers=['no'])[1]
