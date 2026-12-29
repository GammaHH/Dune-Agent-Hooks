"""Hardening V3 follow-up regressions. All approvals, executables and transaction faults are fixtures."""
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

from test_dune_cli import Dune, cli

core = cli.core


class RecoveryAndInterpreter(Dune):
    def interrupted(self, action, *targets):
        """Leave a real `prepared` journal: the last write of the transaction fails."""
        real, last = core.atomic_bytes, self.home / 'installation.json'

        def stop(path, data):
            if path == last:
                raise PermissionError('occupied')
            real(path, data)

        with patch.object(core, 'atomic_bytes', side_effect=stop), self.assertRaises(PermissionError):
            core.install(self.home, action, *targets)

    def test_restore_refuses_while_a_different_transaction_is_pending(self):
        done = Path(core.install(self.home, 'install', self.codex)['backup'])
        self.interrupted('install', None, self.claude)
        pending = Path(core.recovery_state(self.home)[0]['backup'])
        self.assertNotEqual(done, pending)
        spellings = [done] + ([Path(str(done).swapcase())] if os.name == 'nt' else [])
        watched = [self.codex / 'hooks.json', self.claude / 'settings.json', self.home / 'installation.json',
                   done / 'restore.json', pending / 'restore.json']
        before = [core.snapshot(p) for p in watched]
        for spelling in spellings:
            with self.assertRaisesRegex(ValueError, 'Recover interrupted transaction before writing'):
                core.restore(spelling, self.home, self.codex, self.claude)
            self.assertEqual([core.snapshot(p) for p in watched], before)
        core.restore(pending, self.home, self.codex, self.claude)  # control: its own journal is recoverable
        core.restore(done, self.home, self.codex, self.claude)
        self.assertEqual(core.recovery_state(self.home), [])

    def test_another_interpreter_is_an_installation_issue_for_each_scope(self):
        self.init()
        core.install(self.home, 'install', self.codex, claude_projects=[self.repo])
        other = self.directory / 'other-python'
        other.write_bytes(b'fixture, never started')
        other.chmod(0o755)
        same = json.loads(self.ok('diagnose', '--all'))
        self.assertEqual(same['installationIssues'], [])
        with patch.object(sys, 'executable', str(other)):
            drift = json.loads(self.ok('diagnose', '--all'))
        for view in ('agents', 'claudeProjects'):
            self.assertEqual(same[view], drift[view])
        issues = [i for i in drift['installationIssues'] if 'review the native hook, interpreter' in i]
        self.assertEqual(sorted(i.split(': review')[0] for i in issues), sorted(['codex', str(self.repo)]))

    def test_restore_verifies_the_last_write_and_never_reuses_a_restored_backup_over_an_edit(self):
        backup = Path(core.install(self.home, 'install', self.codex)['backup'])
        file, real = self.codex / 'hooks.json', core.snapshot
        unlink, state = Path.unlink, {'removed': False}

        def removed(path, *args, **kwargs):
            unlink(path, *args, **kwargs)
            state['removed'] = state['removed'] or path == file

        def drift(path):
            return b'drift' if state['removed'] and path == file else real(path)

        with patch.object(Path, 'unlink', removed), patch.object(core, 'snapshot', side_effect=drift):
            with self.assertRaisesRegex(ValueError, 'Rollback verification failed'):
                core.restore(backup, self.home, self.codex)
        self.assertEqual(core.read_json(backup / 'restore.json')['phase'], 'prepared')
        core.restore(backup, self.home, self.codex)
        core.install(self.home, 'install', self.codex)  # Same bytes again: a used backup must not claim to restore them.
        with self.assertRaisesRegex(ValueError, 'Independent edit'):
            core.restore(backup, self.home, self.codex)

    def test_every_writer_waits_for_a_pending_transaction(self):
        self.init()
        self.interrupted('install', self.codex)
        database = self.home / 'approvals.json'
        status, _, message = self.dune('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        self.assertEqual((status, database.exists()), (1, False))
        self.assertIn('Recover interrupted transaction', message)

    def test_a_managed_hook_of_another_home_is_a_competing_definition(self):
        core.install(self.directory / 'another home', 'install', self.codex)
        before = (self.codex / 'hooks.json').read_bytes()
        with self.assertRaisesRegex(ValueError, 'Unowned Dune definition'):
            core.install(self.home, 'install', self.codex)
        self.assertEqual((self.codex / 'hooks.json').read_bytes(), before)

    def test_lock_module_version_and_unknown_approval_key_are_reported(self):
        import dune_hooks
        core.install(self.home, 'install', self.codex)
        with core.locked(self.home):
            self.assertFalse(json.loads(self.ok('update', '--check', '--all'))['previewComplete'])
        with patch.object(dune_hooks, '__version__', '0.0.1'):
            self.assertEqual(self.dune('update', '--all')[0], 1)
        core.save(self.home / 'approvals.json', {'other:relative': {}})
        report = json.loads(self.ok('update', '--check', '--all'))
        self.assertIn('Invalid approval key', ' '.join(report['issues']))
