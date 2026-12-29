"""Observe the JSON boundary in disposable homes. No installed agent is invoked."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

from support import CORE, Fixture
from test_dune_cli import Dune


class StopGate(Fixture):
    def args_for(self, agent):
        return ['run', '--agent', agent, '--codex-home', str(self.codex), '--core-sha',
                CORE.digest(Path(CORE.__file__).read_bytes())]

    def host(self, agent='claude', event='Stop', **fields):
        result = self.cli(*self.args_for(agent), payload=self.payload(hook_event_name=event, **fields))
        return json.loads(result.stdout)

    def incomplete(self, reply, reason):
        self.assertIs(reply.get('continue'), False, reply)
        self.assertIn(reason, reply['stopReason'])
        self.assertIn('incomplete', reply['systemMessage'])
        self.assertNotIn('decision', reply)

    def test_both_agents_and_events_bound_policy_and_recheck_after_repair(self):
        plain = self.directory / 'plain'
        plain.mkdir()
        for agent in CORE.AGENTS:
            for event in CORE.EVENTS:
                with self.subTest(agent=agent, event=event):
                    self.assertEqual(self.host(agent, event, cwd=str(plain)), {})
                    self.assertEqual(self.host(agent, event)['decision'], 'block')
                    self.incomplete(self.host(agent, event, stop_hook_active=True), 'remains blocked')
        self.write_checker('print("{}")\n')
        for agent in CORE.AGENTS:
            self.incomplete(self.host(agent), 'approval')
        self.approve_both()
        for agent in CORE.AGENTS:
            self.assertEqual(self.host(agent), {})

    def test_misplaced_adapter_recovery_preserves_outer_governance(self):
        inner = self.repo / 'inner'
        inner.mkdir()
        stray = inner / '.dune-hook.json'
        stray.write_bytes(b'{}')
        for event in CORE.EVENTS:
            reply = self.host(event=event, cwd=str(inner))
            self.incomplete(reply, 'misplaced')
            self.assertNotIn('release --project', reply['stopReason'])
        stray.rename(self.directory / 'preserved.json')
        self.assertEqual(self.host(cwd=str(inner))['decision'], 'block')

    def test_absorbed_submodule_and_directory_alias_enforce_both_events(self):
        module = self.repo / 'nested'
        self.git('init', str(module))
        for name in ('.dune-hook.json', 'checker.py'):
            (module / name).write_bytes((self.repo / name).read_bytes())
        self.git('add', '.', root=module)
        self.git('-c', 'user.name=t', '-c', 'user.email=t@example.org', '-c', 'commit.gpgsign=false',
                 'commit', '-m', 'module', root=module)
        (self.repo / '.gitmodules').write_bytes(b'[submodule "nested"]\n\tpath = nested\n\turl = ./nested\n')
        self.git('add', '.gitmodules', 'nested')
        self.git('submodule', 'absorbgitdirs', '--', 'nested')
        self.assertTrue((module / '.git').is_file())
        self.assertTrue(self.git('ls-files', '--stage', 'nested').stdout.startswith('160000 '))
        alias = self.directory / 'alias'
        if os.name == 'nt':
            # Keep shell metacharacters from the parent directory out of the command.
            subprocess.run([os.environ['COMSPEC'], '/d', '/c', 'mklink', '/J', 'alias', 'nested'],
                           cwd=self.repo, timeout=15, check=True, capture_output=True)
            alias = self.repo / 'alias'
            self.addCleanup(alias.rmdir)
        else:
            alias.symlink_to(module, target_is_directory=True)
        self.assertEqual(alias.resolve(), module)
        self.trust(module)
        self.incomplete(self.host(cwd=str(alias)), 'approval')
        self.approve_both(module)
        for path in (module, alias):
            for agent in CORE.AGENTS:
                for event in CORE.EVENTS:
                    self.assertEqual(self.host(agent, event, cwd=str(path))['decision'], 'block')
        (module / 'checker.py').write_bytes(b'print("{}")\n')
        self.incomplete(self.host(cwd=str(alias)), 'approval')
        self.approve_both(module)
        self.assertEqual(self.host(cwd=str(alias)), {})

    def test_deep_json_and_unexpected_validator_failure_are_terminal(self):
        # CPython's recursion boundary varies across runtimes and stack sizes.
        deep = b'[' * 100000 + b']' * 100000
        for file in (self.repo / '.dune-hook.json', self.home / 'approvals.json'):
            original = file.read_bytes()
            file.write_bytes(deep)
            try:
                for event in CORE.EVENTS:
                    self.incomplete(self.host(event=event), 'repair')
            finally:
                file.write_bytes(original)
        self.write_checker('print("[" * 100000 + "]" * 100000)\n')
        self.approve_both()
        for event in CORE.EVENTS:
            self.incomplete(self.host('codex', event), 'repair')
        with (patch.object(CORE, 'dispatch', side_effect=RuntimeError('check failed')),
              patch('sys.stdin', io.StringIO(json.dumps(self.payload()))),
              contextlib.redirect_stdout(io.StringIO()) as stream):
            self.assertEqual(CORE.main([*self.args_for('claude'), '--home', str(self.home)]), 0)
            self.incomplete(json.loads(stream.getvalue()), 'repair')

    def test_deep_comments_parse_error_is_a_finding(self):
        self.git('add', 'checker.py')
        self.git('-c', 'user.name=t', '-c', 'user.email=t@example.org', '-c', 'commit.gpgsign=false',
                 'commit', '-m', 'base')
        base = self.git('rev-parse', 'HEAD').stdout.strip()
        self.write_checker('print("{}")\n', rules={'comments': {'base': base}})
        self.approve_both()
        file = self.repo / 'deep.py'
        file.write_bytes(b'# new\nx = ' + b'1+' * 30000 + b'1\n')
        for event in CORE.EVENTS:
            reply = self.host(event=event)
            self.assertEqual(reply.get('decision'), 'block', reply)
            self.assertIn('deep.py', reply['reason'])
            self.assertIn('cannot parse', reply['reason'])
        file.write_bytes(b'x = 1\n')
        self.assertEqual(self.host(), {})

    def test_corrupt_metadata_is_incomplete_until_repaired(self):
        self.write_checker('from pathlib import Path\nPath("ran").touch()\nprint("{}")\n')
        self.approve_both()
        approvals = (self.home / 'approvals.json').read_bytes()
        for name in ('HEAD', 'config'):
            file = self.repo / '.git' / name
            original = file.read_bytes()
            file.write_bytes(b'[broken\n')
            try:
                for agent, event in [('codex', 'Stop'), ('claude', 'SubagentStop')]:
                    for active in (False, True):
                        self.incomplete(self.host(agent, event, stop_hook_active=active), 'metadata')
                self.assertFalse((self.repo / 'ran').exists())
                self.assertEqual(file.read_bytes(), b'[broken\n')
            finally:
                file.write_bytes(original)
        self.assertEqual((self.home / 'approvals.json').read_bytes(), approvals)
        self.assertEqual(self.host(), {})
        self.assertTrue((self.repo / 'ran').exists())

    def test_approved_root_lost_inside_an_outer_checkout_never_falls_through(self):
        self.git('init', root=self.directory)
        child = self.repo / 'subdir'
        child.mkdir()
        self.assertEqual(self.host(cwd=str(child))['decision'], 'block')
        (self.repo / '.git').rename(self.repo / 'saved-metadata')
        (self.repo / '.dune-hook.json').unlink()
        self.incomplete(self.host(cwd=str(child)), 'governed')
        refused = self.cli('release', '--project', self.repo, check=False)
        self.assertEqual(refused.returncode, 1)
        self.assertIn('exact', refused.stdout)
        (self.repo / 'saved-metadata').rename(self.repo / '.git')
        self.cli('release', '--project', self.repo)
        self.assertEqual(self.host(cwd=str(child)), {})

    def test_unknown_identity_is_not_a_nonproject(self):
        other = self.directory / 'unknown'
        self.incomplete(self.host(cwd=str(other)), 'identity')
        other.mkdir()
        (other / '.git').write_text('gitdir: ./missing\n', encoding='utf-8')
        self.incomplete(self.host(cwd=str(other)), 'metadata')
        (other / '.git').unlink()
        (other / '.dune-hook.json').write_text('{}', encoding='utf-8')
        self.incomplete(self.host(cwd=str(other)), 'governed')
        (other / '.dune-hook.json').unlink()
        with patch.dict(os.environ, {'GIT_DIR': str(self.repo / '.git')}):
            self.incomplete(self.host(cwd=str(other)), 'identity')
        with patch.object(CORE, 'project_root', return_value=self.directory):
            self.incomplete(self.dispatch(), 'identity')
        with patch.object(CORE, 'read_git', return_value=subprocess.CompletedProcess(['git'], 0, '', '')):
            self.incomplete(self.dispatch(), 'invalid worktree root')

    def test_missing_tool_timeout_and_unexpected_exit_never_request_continuation(self):
        with patch.dict(os.environ, {'PATH': str(self.directory / 'empty')}):
            self.incomplete(self.host(), 'PATH')
        for error, reason in [(subprocess.TimeoutExpired('git', 5), 'timed out'),
                              (PermissionError('denied'), 'denied'),
                              (subprocess.CalledProcessError(7, 'git'), 'exit 7'),
                              (KeyboardInterrupt(), 'interrupted')]:
            with (patch.object(CORE, 'read_git', side_effect=error),
                  patch('sys.stdin', io.StringIO(json.dumps(self.payload()))),
                  contextlib.redirect_stdout(io.StringIO()) as stream):
                self.assertEqual(CORE.main([*self.args_for('codex'), '--home', str(self.home)]), 0)
                self.incomplete(json.loads(stream.getvalue()), reason)
        self.assertEqual(self.host()['decision'], 'block')

    def test_checker_failure_and_timeout_have_recovery_messages(self):
        for agent, code, reason in [('codex', 'raise SystemExit(2)', 'nonzero'),
                                    ('claude', 'import time\ntime.sleep(4)', 'timed out')]:
            self.write_checker(code, timeout=1)
            self.approve_both()
            reply = self.host(agent)
            self.incomplete(reply, reason)
            self.assertIn('repair', reply['stopReason'])

    def test_bare_layouts_skip_only_without_governance_and_worktrees_still_run(self):
        bare = self.directory / 'bare'
        self.git('init', '--bare', str(bare))
        self.assertEqual(self.host(cwd=str(bare)), {})
        container = self.directory / 'container'
        container.mkdir()
        self.git('init', '--bare', str(container / '.bare'))
        (container / '.git').write_text('gitdir: ./.bare\n', encoding='utf-8')
        self.assertEqual(self.host(cwd=str(container)), {})
        (container / '.dune-hook.json').write_text('{}', encoding='utf-8')
        self.incomplete(self.host(cwd=str(container)), 'bare')
        self.git('add', 'checker.py', '.dune-hook.json')
        self.git('-c', 'user.name=t', '-c', 'user.email=test@example.org', '-c', 'commit.gpgsign=false',
                 'commit', '-m', 'fixture')
        linked = self.directory / 'linked'
        self.git('worktree', 'add', '--detach', str(linked))
        self.approve_both(linked)
        self.assertEqual(self.host(cwd=str(linked))['decision'], 'block')
        (self.repo / '.dune-hook.json').unlink()
        (self.repo / '.git').rename(self.repo / 'saved-metadata')
        self.git('init', '--bare', str(self.repo / '.bare'), root=self.directory)
        (self.repo / '.git').write_text('gitdir: ./.bare\n', encoding='utf-8')
        self.incomplete(self.host(), 'bare')

    def test_warning_and_fatal_are_distinct_from_other_git_failures(self):
        plain = self.directory / 'plain'
        plain.mkdir()
        result = subprocess.CompletedProcess(['git'], 128, '', 'warning: example\nfatal: not a git repository\n')
        with patch.object(CORE, 'read_git', return_value=result):
            self.assertEqual(self.dispatch(cwd=str(plain)), {})
            result.stderr = 'fatal: broken config\n'
            self.incomplete(self.dispatch(cwd=str(plain)), 'metadata')
        mismatch = subprocess.CompletedProcess(['git'], 0, str(self.directory) + '\n', '')
        with patch.object(CORE, 'read_git', return_value=mismatch), self.assertRaisesRegex(ValueError, 'different root'):
            CORE.project_root(self.repo)

    def test_orphaned_approval_needs_owner_release_on_exact_path(self):
        (self.repo / '.git').rename(self.repo / 'saved-metadata')
        (self.repo / '.dune-hook.json').unlink()
        self.incomplete(self.host(), 'governed')
        before = (self.home / 'approvals.json').read_bytes()
        self.incomplete(self.host(), 'governed')
        self.assertEqual(before, (self.home / 'approvals.json').read_bytes())
        released = self.cli('release', '--project', self.repo, check=False)
        self.assertEqual(released.returncode, 0, released.stdout)
        self.assertEqual(sorted(json.loads(released.stdout)['released']), ['claude', 'codex'])
        self.assertEqual(self.host(), {})


class OwnerRecovery(Dune):
    def test_explicit_inner_release_and_remove_cannot_select_the_outer_checkout(self):
        self.init()
        self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        self.ok('install', '--agent', 'claude', '--project', self.repo)
        inner = self.make_repo(self.repo / 'inner')
        self.init(inner)
        self.ok('approve', '--agent', 'claude', '--project', inner, answers=['approve'])
        self.ok('install', '--agent', 'claude', '--project', inner)
        (inner / '.git').rename(inner / 'backup')
        files = [self.home / 'approvals.json', self.home / 'installation.json',
                 self.repo / 'CLAUDE.md', inner / 'CLAUDE.md']
        before = [f.read_bytes() for f in files]
        for args in [('remove', '--agent', 'claude'), ('release',)]:
            result = self.dune(*args, '--project', inner)
            self.assertEqual(result[0], 1, result)
            self.assertIn('exact', result[2])
            self.assertEqual([f.read_bytes() for f in files], before)
        (inner / 'backup').rename(inner / '.git')
        parent = self.approvals()['claude:' + str(self.repo)]
        self.ok('remove', '--agent', 'claude', '--project', inner)
        self.ok('release', '--project', inner)
        self.assertEqual(self.approvals(), {'claude:' + str(self.repo): parent})
        self.assertEqual(files[2].read_bytes(), before[2])
