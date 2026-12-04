import contextlib
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from unittest.mock import patch

from support import CORE, Fixture


class Cli(Fixture):
    def test_real_upgrade_preserves_old_release_and_rolls_back(self):
        self.install()
        before = CORE.read_json(self.home / 'installation.json')
        updated_source = self.directory / 'updated-core.py'
        updated_source.write_bytes(Path(CORE.__file__).read_bytes() + b'\n# fixture upgrade\n')
        result = self.cli('update', '--codex-home', self.codex, '--claude-home', self.claude, core=updated_source)
        backup = json.loads(result.stdout)['backup']
        after = CORE.read_json(self.home / 'installation.json')
        self.assertNotEqual(before['agents']['codex']['handler'], after['agents']['codex']['handler'])
        self.assertTrue(Path(before['agents']['codex']['core']).exists())
        self.cli('restore', '--backup', backup, '--codex-home', self.codex, '--claude-home', self.claude)
        self.assertEqual(CORE.read_json(self.home / 'installation.json'), before)

    def test_upgrade_cannot_remove_legacy_before_new_native_review(self):
        self.install()
        updated_source = self.directory / 'updated-core.py'
        updated_source.write_bytes(Path(CORE.__file__).read_bytes() + b'\n# fixture upgrade\n')
        before = (self.codex / 'hooks.json').read_bytes()
        result = self.cli('update', '--codex-home', self.codex, '--project', self.repo,
                          '--native-review-confirmed', '--legacy-handler-sha', 'placeholder', core=updated_source, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn('separate legacy migration', json.loads(result.stdout)['stopReason'])
        self.assertEqual((self.codex / 'hooks.json').read_bytes(), before)

    def test_cli_install_update_diagnose_remove_restore_and_version(self):
        result = self.cli('install', '--codex-home', self.codex, '--claude-home', self.claude)
        backup = json.loads(result.stdout)['backup']
        updated = self.cli('update', '--codex-home', self.codex, '--claude-home', self.claude)
        self.assertFalse(json.loads(updated.stdout)['changed'])
        diag = self.cli('diagnose', '--codex-home', self.codex, '--claude-home', self.claude, '--project', self.repo)
        self.assertTrue(json.loads(diag.stdout)['agents']['codex']['definitionsIntact'])
        removed = self.cli('remove', '--codex-home', self.codex, '--claude-home', self.claude)
        self.cli('restore', '--backup', json.loads(removed.stdout)['backup'], '--codex-home', self.codex, '--claude-home', self.claude)
        self.cli('restore', '--backup', backup, '--codex-home', self.codex, '--claude-home', self.claude)
        self.assertEqual(self.cli('--version').stdout.strip(), '0.1.0')

    def test_cli_approval_and_errors(self):
        result = self.cli('approve', '--agent', 'claude', '--project', self.repo,
                          '--adapter-sha', CORE.digest((self.repo / '.dune-hook.json').read_bytes()),
                          '--checker-sha', CORE.digest((self.repo / 'checker.py').read_bytes()))
        self.assertEqual(json.loads(result.stdout)['agent'], 'claude')
        for args in [('restore',), ('approve',), ('approve', '--project', self.repo),
                     ('diagnose', '--project', self.repo, '--project', self.repo), ('install',)]:
            result = self.cli(*args, check=False)
            self.assertEqual(result.returncode, 1)
            self.assertFalse(json.loads(result.stdout)['continue'])

    def test_full_hash_guard_and_both_agents_fresh_processes(self):
        self.install()
        state = CORE.read_json(self.home / 'installation.json')['agents']
        for agent in CORE.AGENTS:
            core = Path(state[agent]['core'])
            sha = CORE.digest(core.read_bytes())
            args = ['run', '--agent', agent, '--codex-home', self.codex]
            response = json.loads(self.cli(*args, '--core-sha', sha, core=core, payload=self.payload()).stdout)
            self.assertEqual(response['decision'], 'block')
            for bad in ['wrong', sha[:12], sha.upper(), sha + '0']:
                response = json.loads(self.cli(*args, '--core-sha', bad, core=core, payload=self.payload()).stdout)
                self.assertFalse(response.get('continue', True))
            core.write_bytes(core.read_bytes() + b'\n# changed core\n')
            response = json.loads(self.cli(*args, '--core-sha', sha, core=core, payload=self.payload()).stdout)
            self.assertFalse(response.get('continue', True))
            core.write_bytes(Path(CORE.__file__).read_bytes())

    def test_worktrees_other_repos_nested_cwd_and_root_specific_approval(self):
        self.git('add', '.')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-m', 'fixture')
        worktree = self.directory / 'worktree 雪'
        self.git('worktree', 'add', '--detach', str(worktree))
        other = self.directory / 'another repo'
        other.mkdir()
        self.git('init', root=other)
        self.trust(worktree)
        self.assertFalse(self.dispatch('claude', cwd=str(worktree))['continue'])
        self.approve_both(worktree)
        for root in [self.repo, worktree]:
            nested = root / 'nested'
            nested.mkdir()
            for agent in CORE.AGENTS:
                result = self.cli('run', '--agent', agent, '--codex-home', self.codex,
                                  '--core-sha', CORE.digest(Path(CORE.__file__).read_bytes()), payload=self.payload(cwd=str(nested)))
                self.assertEqual(json.loads(result.stdout)['decision'], 'block')
        result = self.cli('run', '--agent', 'claude', '--core-sha', CORE.digest(Path(CORE.__file__).read_bytes()), payload=self.payload(cwd=str(other)))
        self.assertEqual(json.loads(result.stdout), {})

    def test_windows_override_runs_in_pwsh_with_metacharacters(self):
        self.install()
        handler = CORE.read_json(self.home / 'installation.json')['agents']['codex']['handler']
        result = subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', handler['commandWindows']],
                                input=json.dumps(self.payload()), text=True, encoding='utf-8', capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['decision'], 'block')
        self.assertEqual(CORE.ps_quote("a'b"), "'a''b'")

    def test_posix_shell_and_claude_exec_form(self):
        self.install()
        state = CORE.read_json(self.home / 'installation.json')['agents']
        codex = state['codex']['handler']
        # Real sh on Linux; POSIX argv reconstruction on Windows (no sh required).
        command = shlex.split(codex['command']) if os.name == 'nt' else ['/bin/sh', '-c', codex['command']]
        claude = state['claude']['handler']
        for argv in [command, [claude['command'], *claude['args']]]:
            result = subprocess.run(argv, input=json.dumps(self.payload()), text=True, encoding='utf-8', capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['decision'], 'block')

    def test_parser_error_and_run_without_codex_home(self):
        result = self.cli('run', '--core-sha', CORE.digest(Path(CORE.__file__).read_bytes()), payload=self.payload())
        self.assertFalse(json.loads(result.stdout)['continue'])
        result = self.cli('run', '--agent', 'unknown', check=False)
        self.assertEqual(result.returncode, 2)

    def test_management_interrupt_returns_nonzero_json(self):
        with patch.object(CORE, 'diagnose', side_effect=KeyboardInterrupt()), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(CORE.main(['diagnose', '--home', str(self.home)]), 1)
        self.assertFalse(json.loads(output.getvalue())['continue'])

    def test_package_entry_point(self):
        env = os.environ.copy()
        env['PYTHONPATH'] = str(Path(CORE.__file__).parents[1])
        result = subprocess.run([sys.executable, '-m', 'dune_hooks', '--version'], env=env,
                                capture_output=True, text=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), CORE.VERSION)
