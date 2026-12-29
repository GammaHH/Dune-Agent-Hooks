"""Inventory contract regressions adapted from the independent PR 24 R2 review."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import importlib.util

SCRIPT = Path(__file__).resolve().parents[1] / 'tools' / 'deploy' / 'deployment_inventory.py'


class InventoryFixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.home = self.root / 'home'
        self.old = self.home / 'backups' / 'old'
        self.old.mkdir(parents=True)
        (self.old / 'restore.json').write_text('{}')
        (self.home / 'keep').write_text('a')
        self.policy = {'trees': [str(self.home)], 'files': [str(self.root / 'hook.json')], 'allowFiles': [],
                       'newBackupRoot': str(self.home / 'backups')}

    def run_tool(self, name, before=None, output=None):
        scope = self.root / 'scope.json'
        scope.write_text(json.dumps(self.policy))
        command = [sys.executable, '-I', '-B', str(SCRIPT), str(scope), str(output or self.root / name)]
        if before:
            command += ['--before', str(self.root / before)]
        return subprocess.run(command, capture_output=True, timeout=30).returncode

    def unexpected(self):
        self.assertEqual(self.run_tool('after', 'before'), 3)
        return json.loads((self.root / 'after').read_bytes())['unexpected']


class InventoryGuardTests(InventoryFixture):
    def test_deleted_tree_file_is_unexpected(self):
        self.assertEqual(self.run_tool('before'), 0)
        (self.home / 'keep').unlink()
        self.assertEqual(self.unexpected(), [str(self.home / 'keep')])

    def test_only_new_journaled_backup_sessions_are_allowed(self):
        self.assertEqual(self.run_tool('before'), 0)
        (self.old / '9.bin').write_text('x')
        bare = self.home / 'backups' / 'bare' / '0.bin'
        bare.parent.mkdir()
        bare.write_text('x')
        self.assertCountEqual(self.unexpected(), [str(self.old / '9.bin'), str(bare)])

    def test_permission_must_be_inside_the_measured_scope(self):
        self.policy['allowFiles'] = [str(self.root / 'elsewhere')]
        self.assertEqual(self.run_tool('before'), 1)

    def test_evidence_stays_outside_and_is_never_overwritten(self):
        self.assertEqual(self.run_tool('', output=self.home / 'inside.json'), 1)
        self.assertEqual(self.run_tool('before'), 0)
        self.assertEqual(self.run_tool('before'), 1)

    def test_after_file_is_not_a_baseline(self):
        self.assertEqual(self.run_tool('before'), 0)
        self.assertEqual(self.run_tool('after', 'before'), 0)
        self.assertEqual(self.run_tool('again', 'after'), 1)

    def test_unreadable_vanished_or_linked_files_never_produce_a_result(self):
        spec = importlib.util.spec_from_file_location('inventory_under_test', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        real_open, real_lstat, target = Path.open, Path.lstat, self.home / 'keep'

        def locked(path, *args, **kwargs):
            if path == target:
                raise PermissionError('locked')
            return real_open(path, *args, **kwargs)

        def vanished(path):
            if path == target:
                raise FileNotFoundError(str(path))
            return real_lstat(path)
        with mock.patch.object(Path, 'open', locked), self.assertRaises(PermissionError):
            module.snapshot(self.policy)
        with mock.patch.object(Path, 'lstat', vanished), self.assertRaises(FileNotFoundError):
            module.snapshot(self.policy)
        # Keep the target outside the measured tree, including under a mutated link check.
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'keep').write_bytes(b'x')
        link = self.home / 'link'
        if os.name == 'nt':
            subprocess.run([os.environ['COMSPEC'], '/d', '/c', 'mklink', '/J', str(link), str(outside)],
                           check=True, capture_output=True, timeout=15)
        else:
            os.symlink(outside, link)
        with self.assertRaisesRegex(ValueError, 'link in scope'):
            module.snapshot(self.policy)
        with self.assertRaisesRegex(ValueError, 'linked parent'):
            module.absolute(str(link / 'keep'))


class InventoryWindowTests(InventoryFixture):
    def setUp(self):
        super().setUp()
        spec = importlib.util.spec_from_file_location('inventory_under_test', SCRIPT)
        self.inv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.inv)

    def test_protected_output_and_protected_link_cannot_be_written(self):
        protected = Path(self.policy['files'][0])
        self.assertFalse(protected.exists())
        self.assertEqual(self.run_tool('never', output=protected), 1)
        self.assertFalse(protected.exists())
        protected.write_bytes(b'protected')
        real = self.inv.is_link
        with mock.patch.object(self.inv, 'is_link', side_effect=lambda st:
                               st.st_ino == protected.lstat().st_ino or real(st)):
            with self.assertRaisesRegex(ValueError, 'link in scope'):
                self.inv.snapshot(self.policy)
        self.assertEqual(protected.read_bytes(), b'protected')

    def test_inventory_rejects_unowned_backup_and_odd_paths(self):
        for path, message in ((self.root / 'backups', 'below a measured tree'),
                              (self.home / 'other', 'expected the backups directory')):
            with self.assertRaisesRegex(ValueError, message):
                self.inv.compare({**self.policy, 'newBackupRoot': str(path)}, {}, {})
        for path in ('relative', str(self.home / 'folder' / '..' / 'keep')):
            with self.assertRaisesRegex(ValueError, 'expected absolute path'):
                self.inv.absolute(path)
        with self.assertRaisesRegex(ValueError, 'unexpected type'):
            self.inv.snapshot({**self.policy, 'files': [str(self.old)]})

    def test_only_explicit_change_and_fresh_backup_are_accepted(self):
        allowed = self.home / 'keep'
        self.policy['allowFiles'] = [str(allowed)]
        before = self.inv.snapshot(self.policy)
        allowed.write_text('b')
        session = self.old.parent / 'new'
        session.mkdir()
        journal = session / 'restore.json'
        journal.write_text('{}')
        data = session / '0.bin'
        data.write_bytes(b'original')
        result = self.inv.compare(self.policy, before, self.inv.snapshot(self.policy))
        self.assertTrue(result['withinScope'])
        self.assertEqual(result['unexpected'], [])
        self.assertCountEqual(result['changed'], list(map(str, (allowed, journal, data))))

    def test_loose_file_cannot_inherit_a_journal_from_an_earlier_visit(self):
        # Two measured roots can overlap. Replace a new session between the two real
        # directory reads. The first visit's journal must not authorize a loose file.
        backups = self.old.parent
        self.policy['trees'].append(str(backups))
        before = self.inv.snapshot(self.policy)
        session = backups / 'new'
        session.mkdir()
        journal = session / 'restore.json'
        journal.write_text('{}')
        visits = []
        original = Path.iterdir

        def visit(path):
            if path == backups:
                visits.append(path)
                if len(visits) == 2:
                    session.rename(self.root / 'saved')
                    session.write_bytes(b'loose')
            return original(path)

        with mock.patch.object(Path, 'iterdir', visit):
            after = self.inv.snapshot(self.policy)
        self.assertEqual(len(visits), 2)
        self.assertIn(str(journal), after)
        self.assertIn(str(session), after)
        result = self.inv.compare(self.policy, before, after)
        self.assertEqual(result['unexpected'], [str(session)])
        self.assertFalse(result['withinScope'])


if __name__ == '__main__':
    unittest.main()
