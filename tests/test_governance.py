"""Small source-described Git fixtures; no live policies, homes or trusted roots.

The copied verifier is trusted test tooling, never imported from the candidate.
Mutation controls require a specific incorrect verdict, not an arbitrary failure.
"""
import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'tools' / 'governance_check.py'
SPEC = importlib.util.spec_from_file_location('governance_checker', SOURCE)
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)


class Governance(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='dune governance ü & ')
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.root = self.directory / 'candidate'
        self.root.mkdir()
        self.git('init')
        self.git('config', 'core.autocrlf', 'false')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        (self.root / 'AGENTS.md').write_bytes(b'Owner reviewed rules\n')
        (self.root / 'notes.txt').write_bytes(b'ordinary document\n')
        self.git('add', '.')
        self.git('commit', '-m', 'Fixed fixture')
        self.policy = self.directory / 'policy'
        (self.policy / 'agent-sops').mkdir(parents=True)
        (self.policy / 'AGENTS.md').write_bytes(b'Global fixture\n')
        (self.policy / 'agent-sops' / 'git-ci.md').write_bytes(b'CI fixture\n')
        self.baseline = self.directory / 'baseline.json'
        self.value = check.propose(self.root, self.policy, ['project/missing.rules'],
                                   'fixture-only', '1', ['acceptance-v1'])
        self.save()

    def git(self, *args):
        return subprocess.run([shutil.which('git'), '-C', str(self.root), *args],
                              check=True, capture_output=True).stdout

    def save(self, value=None):
        self.baseline.write_bytes(check.encoded(self.value if value is None else value))
        return check.sha(self.baseline.read_bytes())

    def inspect(self):
        return check.inspect(self.root, self.policy, self.baseline,
                             check.sha(self.baseline.read_bytes()))

    def rejected(self, code, function, *args):
        with self.assertRaises(check.CheckError) as context:
            function(*args)
        self.assertEqual(code, context.exception.code)

    def cli(self, source=SOURCE, digest=None):
        result = subprocess.run([sys.executable, '-I', '-S', '-X', 'utf8', str(source),
                                'inspect', '--root', str(self.root), '--policy-root', str(self.policy),
                                '--baseline', str(self.baseline), '--baseline-sha256',
                                digest or check.sha(self.baseline.read_bytes())], capture_output=True)
        self.assertEqual(b'', result.stderr, result.stderr.decode('utf-8', errors='replace'))
        return result.returncode, json.loads(result.stdout)

    def test_proposal_versions_contracts_and_diagnostic_match(self):
        self.assertEqual({'status': 'unapproved', 'reference': None}, self.value['approval'])
        self.assertEqual(['acceptance-v1'], self.value['contracts'])
        self.assertEqual(check.VERSION, self.value['verifier']['version'])
        self.assertIn('policy/agent-sops/git-ci.md', self.value['files'])
        before = self.baseline.read_bytes()
        result = self.inspect()
        self.assertEqual('MATCH', result['result'])
        self.assertFalse(result['approvalVerified'])
        self.assertFalse(result['enforcement'])
        self.assertEqual('not assessed', result['semanticIntegrity'])
        self.assertEqual(before, self.baseline.read_bytes())
        self.assertEqual(self.git('rev-parse', 'HEAD').decode().strip(), result['candidate']['head'])
        self.assertEqual(0, self.cli()[0])

    def test_added_modified_deleted_and_unregistered_reasons(self):
        (self.root / 'AGENTS.md').unlink()
        (self.root / 'missing.rules').write_bytes(b'new rules')
        (self.policy / 'AGENTS.md').write_bytes(b'changed')
        (self.root / 'nested').mkdir()
        (self.root / 'nested' / 'AGENTS.md').write_bytes(b'unknown')
        result = self.inspect()
        reasons = {(f['path'], f['kind']) for f in result['findings']}
        self.assertEqual({('project/AGENTS.md', 'deleted'), ('project/missing.rules', 'added'),
                          ('policy/AGENTS.md', 'modified'),
                          ('project/nested/AGENTS.md', 'unregistered_governance')}, reasons)
        self.assertEqual(2, self.cli()[0])

    def test_raw_bytes_and_git_blob_staged_and_untracked_are_distinct(self):
        record = self.value['files']['project/AGENTS.md']
        self.assertEqual(record['rawSha256'], record['gitBlobSha256'])
        (self.root / 'AGENTS.md').write_bytes(b'Owner reviewed rules\r\n')
        report = self.inspect()
        changed = report['findings'][0]
        self.assertNotEqual(changed['after']['rawSha256'], changed['after']['gitBlobSha256'])
        self.assertEqual(record['gitBlobOid'], changed['after']['gitBlobOid'])
        self.assertIn('AGENTS.md', report['candidate']['worktree']['rawDifferentFromIndex'])
        self.git('add', 'AGENTS.md')
        (self.root / 'new.txt').write_bytes(b'untracked')
        state = self.inspect()['candidate']['worktree']
        self.assertEqual(['AGENTS.md'], state['stagedPaths'])
        self.assertEqual(['new.txt'], state['untrackedPaths'])

    def test_ordinary_changes_bind_state_without_governance_verdict(self):
        before = self.inspect()['candidate']['worktree']['rawFilesSha256']
        (self.root / 'notes.txt').write_bytes(b'edited')
        result = self.inspect()
        self.assertEqual('MATCH', result['result'])
        self.assertNotEqual(before, result['candidate']['worktree']['rawFilesSha256'])
        self.git('add', 'notes.txt')
        self.git('commit', '-m', 'Unrelated fixture change')
        self.assertNotEqual(self.value['repository']['head'], self.inspect()['candidate']['head'])

    def test_ignored_governance_and_tracked_exclusions_are_measured(self):
        (self.root / '.gitignore').write_bytes(b'nested/\n.local/\n')
        (self.root / 'nested').mkdir()
        (self.root / 'nested' / 'AGENTS.md').write_bytes(b'ignored governance')
        (self.root / '.local').mkdir()
        (self.root / '.local' / 'private.txt').write_bytes(b'excluded')
        self.git('add', '-f', '.local/private.txt')
        self.git('commit', '-m', 'Tracked exclusion fixture')
        state = check.snapshot(self.root)
        self.assertIn('project/nested/AGENTS.md', state['discovered'])
        self.assertIn('project/.local/private.txt', state['records'])
        self.assertIn('.local', state['worktree']['excludedDirectories'])

    def test_baseline_pin_and_location_are_required(self):
        self.rejected('BASELINE_DIGEST_MISMATCH', check.inspect,
                      self.root, self.policy, self.baseline, '0' * 64)
        inside = self.root / 'baseline.json'
        inside.write_bytes(self.baseline.read_bytes())
        self.rejected('BASELINE_LOCATION', check.inspect, self.root, self.policy,
                      inside, check.sha(inside.read_bytes()))
        code, value = self.cli(digest='bad')
        self.assertEqual((3, 'BASELINE_DIGEST_MISMATCH'), (code, value['code']))
        with patch.object(check, '__file__', str(self.root / 'checker.py')):
            self.rejected('VERIFIER_LOCATION', self.inspect)

    def test_cli_proposal_is_unapproved_and_readonly(self):
        result = subprocess.run([sys.executable, '-I', '-S', '-X', 'utf8', str(SOURCE),
                                 'propose', '--root', str(self.root), '--baseline-id', 'fixture',
                                 '--baseline-version', 'v1', '--contract', 'acceptance-v1'],
                                capture_output=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('unapproved', json.loads(result.stdout)['approval']['status'])
        self.assertEqual(b'', self.git('status', '--porcelain'))
        self.assertEqual(b'Owner reviewed rules\n', check.file_bytes(self.root, 'AGENTS.md'))
        self.assertIsNone(check.file_bytes(self.root, 'absent'))
        with patch.object(check, 'governed', return_value=False):
            self.rejected('EMPTY_PROTECTION', check.propose, self.root, None, [], 'fixture', '1', ['contract'])

    def test_concurrent_read_and_git_failure_are_not_match(self):
        real_read = Path.read_bytes
        def changing_read(path):
            data = real_read(path)
            path.write_bytes(data + b'concurrent edit')
            return data
        with patch.object(Path, 'read_bytes', changing_read):
            self.rejected('CONCURRENT_CHANGE', check.file_bytes, self.root, 'AGENTS.md')
        self.git('update-ref', '-d', 'HEAD')
        code, result = self.cli()
        self.assertEqual((3, 'GIT_ERROR'), (code, result['code']))

    def test_invalid_schema_hashes_scope_and_approval_claims(self):
        for key, replacement, code in [
                ('schemaVersion', True, 'INVALID_BASELINE'),
                ('contracts', [], 'INVALID_BASELINE'),
                ('contracts', ['x', 'x'], 'INVALID_BASELINE'),
                ('verifier', {'version': 'other'}, 'VERIFIER_MISMATCH'),
                ('scope', {}, 'INVALID_SCOPE'),
                ('repository', {'head': 'x', 'tree': 'x'}, 'INVALID_BASELINE'),
                ('files', {}, 'EMPTY_PROTECTION'),
                ('approval', {'status': 'owner-approved', 'reference': ''}, 'INVALID_BASELINE')]:
            with self.subTest(key=key, replacement=replacement):
                value = copy.deepcopy(self.value)
                value[key] = replacement
                self.save(value)
                self.rejected(code, self.inspect)
        value = copy.deepcopy(self.value)
        value['files']['project/AGENTS.md']['rawSha256'] = 'abc'
        self.save(value)
        self.rejected('INVALID_BASELINE', self.inspect)
        value = copy.deepcopy(self.value)
        value['approval'] = {'status': 'owner-approved', 'reference': 'fixture claim only'}
        self.save(value)
        self.assertFalse(self.inspect()['approvalVerified'])

    def test_duplicate_keys_invalid_json_nonfinite_and_invalid_identifiers(self):
        for data in (b'{"x":1,"x":2}', b'{"x":NaN}', b'\xff', b'['):
            self.rejected('INVALID_BASELINE', check.read_baseline, data)
        for identifier, contracts in [('', ['x']), ('x', []), ('x', ['']), ('x', ['x', 'x'])]:
            self.rejected('INVALID_BASELINE', check.propose, self.root, None, [], identifier, '1', contracts)

    def test_path_traversal_aliases_collisions_and_scope_rejected(self):
        for name in ('../AGENTS.md', '/AGENTS.md', 'a/../b', 'a//b', './b', 'a\\b', 'C:b', '.', ''):
            with self.subTest(name=name):
                self.rejected('PATH_ANOMALY', check.relative, name)
        self.rejected('INVALID_SCOPE', check.snapshot, self.root / 'nested-missing')
        value = copy.deepcopy(self.value)
        value['files']['project/agents.md'] = value['files']['project/AGENTS.md']
        self.save(value)
        self.rejected('PATH_ANOMALY', self.inspect)
        self.rejected('INVALID_SCOPE', check.snapshot, self.root, None, ['unknown/path'])
        # Windows runners use RUNNER~1; containment must compare physical names.
        with patch.object(Path, 'resolve', return_value=self.root) as resolved:
            self.assertEqual(self.root, check.safe(self.directory / 'alias'))
            resolved.assert_called_once_with()
        if os.name == 'nt':
            import ctypes
            buffer = ctypes.create_unicode_buffer(32768)
            length = ctypes.windll.kernel32.GetShortPathNameW(str(self.root), buffer, len(buffer))
            self.assertGreater(length, 0)
            self.assertLess(length, len(buffer))
            self.assertEqual(self.root.resolve(), check.safe(Path(buffer.value)))
        # Deterministic path-alias rejection without privileged Windows symlink creation.
        with patch.object(Path, 'is_symlink', return_value=True):
            self.rejected('PATH_ANOMALY', check.safe, self.root)
        with patch.object(Path, 'stat') as info:
            info.return_value.st_nlink = 2
            with patch.object(Path, 'is_file', return_value=True), patch.object(check, 'safe', side_effect=lambda p: p):
                self.rejected('PATH_ANOMALY', check.file_bytes, self.root, 'AGENTS.md')

    def test_no_candidate_imports_filters_or_hooks_are_executed(self):
        marker = self.directory / 'executed'
        payload = "from pathlib import Path\nPath(" + repr(str(marker)) + ").write_text('BAD')\n"
        (self.root / 'sitecustomize.py').write_text(payload, encoding='utf-8')
        (self.root / 'candidate.py').write_text(payload, encoding='utf-8')
        self.git('config', 'filter.hostile.clean', 'definitely-not-a-command')
        (self.root / '.gitattributes').write_bytes(b'* filter=hostile\n')
        result = self.cli()
        self.assertEqual(2, result[0])  # New governance file, not execution failure.
        self.assertEqual([{'kind': 'unregistered_governance', 'path': 'project/.gitattributes'}], result[1]['findings'])
        self.assertFalse(marker.exists())
        with patch.object(check.shutil, 'which', return_value=str(self.root / 'fake-git')):
            self.rejected('UNTRUSTED_GIT_PATH', check.snapshot, self.root)

    def test_protected_absence_and_policy_changes_bind_raw_state(self):
        state = check.snapshot(self.root, self.policy, ['project/.local/absent.rules'])
        (self.root / '.local').mkdir()
        (self.root / '.local' / 'absent.rules').write_bytes(b'explicit excluded protection')
        after = check.snapshot(self.root, self.policy, ['project/.local/absent.rules'])
        self.assertNotEqual(state['worktree']['rawFilesSha256'], after['worktree']['rawFilesSha256'])
        (self.policy / 'agent-sops' / 'new.md').write_bytes(b'new SOP')
        self.assertIn({'kind': 'unregistered_governance', 'path': 'policy/agent-sops/new.md'}, self.inspect()['findings'])

    def test_git_plumbing_disables_lazy_fetch_and_does_not_invoke_fsmonitor(self):
        self.git('config', 'core.fsmonitor', 'definitely-not-an-existing-monitor')
        real_run = subprocess.run
        calls = []
        def recorded_run(*args, **kwargs):
            self.assertEqual('1', kwargs['env']['GIT_NO_LAZY_FETCH'])
            self.assertEqual('0', kwargs['env']['GIT_TERMINAL_PROMPT'])
            result = real_run(*args, **kwargs)
            self.assertEqual(b'', result.stderr, 'Plumbing attempted an unsupported helper')
            calls.append(args[0])
            return result
        with patch.object(check.subprocess, 'run', side_effect=recorded_run):
            self.assertEqual('MATCH', self.inspect()['result'])
        self.assertTrue(any('cat-file' in command for command in calls))

    def test_worktree_fresh_cli_and_exact_root(self):
        other = self.directory / 'other worktree'
        self.git('worktree', 'add', '-b', 'fixture-worktree', str(other))
        proposal = check.propose(other, None, [], 'worktree', '1', ['contract'])
        self.assertEqual(self.value['repository']['head'], proposal['repository']['head'])
        self.assertNotIn('.git', check.snapshot(other)['worktree']['untrackedPaths'])
        nested = self.root / 'nested'
        nested.mkdir()
        self.rejected('INVALID_SCOPE', check.snapshot, nested)
        self.assertEqual(0, self.cli()[0])

    def test_negative_controls_detect_specific_guard_bypasses(self):
        original_bytes = SOURCE.read_bytes()
        original = SOURCE.read_text(encoding='utf-8')
        mutations = [
            ('file-change', "if current != previous:", 'if False:', 'MATCH'),
            ('discovery', "if name not in files]", 'if False]', 'MATCH'),
            ('baseline-pin', 'or sha(data) != expected_sha:', 'or False:', 'MATCH')]
        observed = []
        for name, before, after, expected_mutant in mutations:
            with self.subTest(control=name):
                self.assertEqual(1, original.count(before))
                mutant = self.directory / (name + '.py')
                mutant.write_text(original.replace(before, after), encoding='utf-8')
                value = copy.deepcopy(self.value)
                # Fixture-only rebind lets this control reach the downstream guard.
                value['verifier']['sha256'] = check.sha(mutant.read_bytes())
                self.save(value)
                target = self.root / ('AGENTS.md' if name == 'file-change' else 'new.rules')
                prior = target.read_bytes() if target.exists() else None
                try:
                    if name != 'baseline-pin':
                        target.write_bytes(b'violation')
                    code, result = self.cli(source=mutant, digest='0' * 64 if name == 'baseline-pin' else None)
                    self.assertEqual((0, expected_mutant, []), (code, result['result'], result['findings']))
                    # Original verifier must reject for exactly the intended reason.
                    self.save()
                    code, result = self.cli(digest='0' * 64 if name == 'baseline-pin' else None)
                    if name == 'baseline-pin':
                        self.assertEqual((3, 'BASELINE_DIGEST_MISMATCH'), (code, result['code']))
                    else:
                        self.assertEqual(2, code)
                        self.assertEqual('modified' if name == 'file-change' else 'unregistered_governance', result['findings'][0]['kind'])
                    observed.append(name)
                finally:
                    if prior is None:
                        target.unlink(missing_ok=True)
                    else:
                        target.write_bytes(prior)
                    self.save()
        self.assertEqual(['file-change', 'discovery', 'baseline-pin'], observed)
        self.assertEqual(original_bytes, SOURCE.read_bytes())
        print('governance-negative-controls: ' + json.dumps(
            {'detected': observed, 'sourceUnchanged': True,
             'verifierSha256': check.sha(original_bytes)}, sort_keys=True))


if __name__ == '__main__':
    unittest.main()
