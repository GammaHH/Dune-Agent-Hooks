import copy
import json
from pathlib import Path
from unittest.mock import patch

from support import CORE, LEGACY, Fixture


class Installation(Fixture):
    def test_missing_manifest_does_not_claim_or_duplicate_existing_definitions(self):
        self.install()
        (self.home / 'installation.json').unlink()
        before = (self.codex / 'hooks.json').read_bytes()
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual((self.codex / 'hooks.json').read_bytes(), before)

    def test_shared_core_and_idempotent_update(self):
        result = self.install()
        self.assertTrue(Path(result['backup']).is_dir())
        state = CORE.read_json(self.home / 'installation.json')['agents']
        self.assertEqual(state['codex']['core'], state['claude']['core'])
        paths = [self.codex / 'hooks.json', self.claude / 'settings.json', self.home / 'installation.json']
        before = {p: p.read_bytes() for p in paths}
        self.assertFalse(self.install('update')['changed'])
        self.assertEqual(before, {p: p.read_bytes() for p in paths})
        self.assertEqual(state['claude']['handler']['onFailure'], 'block')
        self.assertIsInstance(state['claude']['handler']['args'], list)

    def test_unrelated_hooks_metadata_and_vendor_trust_preserved(self):
        original = {'trusted_hash': 'fixture opaque vendor field', 'theme': 'fixture',
                    'hooks': {'OtherEvent': [{'matcher': 'x', 'hooks': [{'command': 'other'}]}],
                              'Stop': [{'matcher': 'fixture', 'hooks': [{'command': 'other', 'trusted_hash': 'opaque'}]}]}}
        for path in [self.codex / 'hooks.json', self.claude / 'settings.json']:
            CORE.save(path, original)
        trust = (self.codex / 'config.toml').read_bytes()
        self.install()
        self.install('remove')
        for path in [self.codex / 'hooks.json', self.claude / 'settings.json']:
            self.assertEqual(CORE.read_json(path), {**original, 'hooks': {**original['hooks'], 'SubagentStop': []}})
        self.assertEqual((self.codex / 'config.toml').read_bytes(), trust)

    def test_remove_preserves_other_agent_shared_core_and_is_idempotent(self):
        self.install()
        state = CORE.read_json(self.home / 'installation.json')['agents']
        CORE.install(self.home, 'remove', self.codex)
        self.assertTrue(Path(state['claude']['core']).exists())
        self.assertEqual(CORE.read_json(self.claude / 'settings.json')['hooks']['Stop'][0]['hooks'][0], state['claude']['handler'])
        self.assertFalse(CORE.install(self.home, 'remove', self.codex)['changed'])

    def test_owned_duplicates_deduplicate_unknown_commands_survive(self):
        self.install()
        path = self.codex / 'hooks.json'
        value = CORE.read_json(path)
        owned = copy.deepcopy(value['hooks']['Stop'][0])
        value['hooks']['Stop'] += [owned, {'hooks': [{'command': 'unknown dune/core.py --core-sha'}]}]
        CORE.save(path, value)
        self.install('update')
        groups = CORE.read_json(path)['hooks']['Stop']
        self.assertEqual(sum(g == owned for g in groups), 1)
        self.assertIn('unknown', json.dumps(groups))

    def test_owned_independent_handler_or_group_edit_is_not_clobbered(self):
        self.install()
        path = self.codex / 'hooks.json'
        initial = CORE.read_json(path)
        for edit in ['handler', 'group']:
            value = copy.deepcopy(initial)
            if edit == 'handler':
                value['hooks']['Stop'][0]['hooks'][0]['timeout'] = 1
            else:
                value['hooks']['Stop'][0]['enabled'] = False
            CORE.save(path, value)
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                self.install('update')
            self.assertEqual(path.read_bytes(), before)

    def test_corrupt_core_and_wrong_home_are_rejected(self):
        self.install()
        path = Path(CORE.read_json(self.home / 'installation.json')['agents']['codex']['core'])
        original = path.read_bytes()
        path.write_bytes(original + b'\n# tamper\n')
        with self.assertRaises(ValueError):
            self.install('update')
        path.write_bytes(original)
        with self.assertRaises(ValueError):
            CORE.install(self.home, 'update', self.directory / 'wrong home')

    def test_settings_invalid_shapes_actions_and_home_selection(self):
        for value in [None, [], {'hooks': []}, {'hooks': {'Stop': {}}}, {'hooks': {'Stop': [None]}},
                      {'hooks': {'Stop': [{'hooks': [False]}]}}]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                CORE.settings(value)
        self.assertEqual(CORE.settings({'hooks': {'Stop': []}}), {'hooks': {'Stop': []}})
        with self.assertRaises(ValueError):
            CORE.install(self.home, 'install')
        with self.assertRaises(ValueError):
            self.install('unknown')
        with self.assertRaises(ValueError):
            CORE.handler(self.home / 'core.py', self.home, self.codex, 'unknown')

    def test_malformed_manifests_and_missing_diagnostic_project_rejected(self):
        CORE.save(self.home / 'installation.json', [])
        with self.assertRaises(ValueError):
            self.install()
        with self.assertRaises(ValueError):
            CORE.diagnose(self.home, self.codex)
        (self.home / 'installation.json').unlink()
        with self.assertRaises(ValueError):
            CORE.diagnose(self.home, project=self.directory)

    def test_remove_handlers_preserves_empty_groups_and_does_not_mutate_input(self):
        value = {'metadata': 'fixture', 'hooks': {'Stop': [{'hooks': []}, {'matcher': 'x', 'hooks': [{'command': 'keep'}, LEGACY]}]}}
        before = copy.deepcopy(value)
        result = CORE.remove_handlers(value, CORE.legacy)
        self.assertEqual(value, before)
        self.assertEqual(result['hooks']['Stop'], [{'hooks': []}, {'matcher': 'x', 'hooks': [{'command': 'keep'}]}])

    def test_explicit_selective_migration_and_restore(self):
        unknown = {'command': 'unknown dune-comments.py'}
        original = {'hooks': {'Stop': [{'matcher': 'x', 'hooks': [LEGACY, unknown, {'command': 'other'}]}]}}
        path = self.repo / '.codex/hooks.json'
        CORE.save(path, original)
        sha = CORE.digest(CORE.encode(LEGACY))
        with self.assertRaises(ValueError):
            self.install(projects=[self.repo], legacy_hashes=[sha], native_review_confirmed=True)
        self.install()
        for kwargs in [{}, {'legacy_hashes': [sha]}, {'legacy_hashes': ['wrong'], 'native_review_confirmed': True}]:
            with self.assertRaises(ValueError):
                self.install(projects=[self.repo], **kwargs)
            self.assertEqual(CORE.read_json(path), original)
        result = self.install(projects=[self.repo], legacy_hashes=[sha], native_review_confirmed=True)
        self.assertEqual(CORE.read_json(path)['hooks']['Stop'][0]['hooks'], [unknown, {'command': 'other'}])
        CORE.restore(Path(result['backup']), self.home, self.codex, self.claude, [self.repo])
        self.assertEqual(CORE.read_json(path), original)

    def test_disabled_global_or_missing_codex_scope_refuses_migration(self):
        self.install()
        path = self.codex / 'hooks.json'
        value = CORE.read_json(path)
        value['disableAllHooks'] = True
        CORE.save(path, value)
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            self.install(projects=[self.repo], legacy_hashes=['placeholder'], native_review_confirmed=True)
        self.assertEqual(path.read_bytes(), before)
        with self.assertRaises(ValueError):
            CORE.install(self.home, 'update', claude_home=self.claude, projects=[self.repo],
                         legacy_hashes=['placeholder'], native_review_confirmed=True)

    def test_diagnostics_distinguish_native_state_from_definition_proof(self):
        self.install()
        CORE.save(self.repo / '.codex/hooks.json', {'hooks': {'Stop': [{'hooks': [{**LEGACY, 'enabled': False}]}]}})
        value = CORE.diagnose(self.home, self.codex, self.claude, self.repo)
        self.assertEqual(value['project']['legacyDeclarations'], 1)
        self.assertTrue(value['project']['approved']['claude'])
        self.assertTrue(value['agents']['codex']['definitionsIntact'])
        self.assertIn('cannot attest', value['nativeTrust'])
        path = self.claude / 'settings.json'
        config = CORE.read_json(path)
        config['disableAllHooks'] = True
        config['hooks']['Stop'] = []
        CORE.save(path, config)
        diag = CORE.diagnose(self.home, self.codex, self.claude)['agents']['claude']
        self.assertTrue(diag['disableAllHooks'])
        self.assertFalse(diag['definitionsIntact'])


class Recovery(Fixture):
    def test_rollback_restores_exact_bytes_absence_and_is_repeatable(self):
        path = self.codex / 'hooks.json'
        original = b'{ "theme": "fixture" }\n'
        path.write_bytes(original)
        result = self.install()
        CORE.restore(Path(result['backup']), self.home, self.codex, self.claude)
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse((self.claude / 'settings.json').exists())
        CORE.restore(Path(result['backup']), self.home, self.codex, self.claude)
        self.assertEqual(path.read_bytes(), original)

    def test_independent_edit_refuses_entire_rollback_before_writes(self):
        result = self.install()
        path = self.codex / 'hooks.json'
        path.write_bytes(path.read_bytes() + b'\n')
        before = (self.claude / 'settings.json').read_bytes()
        with self.assertRaises(ValueError):
            CORE.restore(Path(result['backup']), self.home, self.codex, self.claude)
        self.assertEqual((self.claude / 'settings.json').read_bytes(), before)
        self.assertTrue((self.home / 'installation.json').exists())

    def test_scope_and_corrupt_backup_rejected(self):
        CORE.save(self.codex / 'hooks.json', {'fixture': True})
        result = self.install()
        directory = Path(result['backup'])
        with self.assertRaises(ValueError):
            CORE.restore(directory, self.home)
        with self.assertRaises(ValueError):
            CORE.restore(self.directory, self.home, self.codex, self.claude)
        journal = CORE.read_json(directory / 'restore.json')
        entry = next(e for e in journal['files'] if e['before'] is not None)
        (directory / entry['backup']).write_bytes(b'corrupt')
        with self.assertRaises(ValueError):
            CORE.restore(directory, self.home, self.codex, self.claude)

    def test_forged_backup_paths_and_names_rejected(self):
        result = self.install()
        directory = Path(result['backup'])
        path = directory / 'restore.json'
        original = CORE.read_json(path)
        for change in [{'path': str(self.directory / 'outside.txt')}, {'backup': '../escape.bin'}]:
            journal = copy.deepcopy(original)
            journal['files'][0].update(change)
            CORE.save(path, journal)
            with self.assertRaises(ValueError):
                CORE.restore(directory, self.home, self.codex, self.claude)

    def test_interrupted_install_recoverable_and_lock_released(self):
        original = CORE.atomic_bytes
        def fail(path, content):
            if path == self.claude / 'settings.json':
                raise OSError('simulated interrupted write')
            return original(path, content)
        with patch.object(CORE, 'atomic_bytes', side_effect=fail), self.assertRaises(OSError):
            self.install()
        self.assertFalse((self.home / 'operation.lock').exists())
        with self.assertRaises(ValueError):
            self.install()
        directory = next(p.parent for p in (self.home / 'backups').glob('*/restore.json')
                         if CORE.read_json(p)['phase'] == 'prepared')
        CORE.restore(directory, self.home, self.codex, self.claude)
        self.assertFalse((self.codex / 'hooks.json').exists())
        self.assertFalse((self.claude / 'settings.json').exists())

    def test_duplicate_target_concurrent_edit_atomic_failure_and_lock(self):
        path = self.home / 'approvals.json'
        with self.assertRaises(ValueError):
            CORE.transaction(self.home, [(path, b'x'), (path, b'y')])
        with self.assertRaises(ValueError):
            CORE.transaction(self.home, [(path, b'x')], {path: b'independent old value'})
        before = path.read_bytes()
        with patch.object(CORE.os, 'replace', side_effect=OSError('fixture')), self.assertRaises(OSError):
            CORE.atomic_bytes(path, b'changed')
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(path.parent.glob('.approvals.json.*')), [])
        with CORE.locked(self.home):
            with self.assertRaises(FileExistsError):
                with CORE.locked(self.home):
                    self.fail('second writer acquired lock')
        self.assertFalse((self.home / 'operation.lock').exists())

    def test_symlink_ancestors_refused_without_privileged_symlink_creation(self):
        original = Path.is_symlink
        with patch.object(Path, 'is_symlink', lambda p: p == self.home or original(p)):
            with self.assertRaises(ValueError):
                CORE.safe_path(self.home / 'file')
