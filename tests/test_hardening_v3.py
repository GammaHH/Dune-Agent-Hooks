"""Hardening V3. All approvals, executable paths and transaction faults are fixtures."""
import json
import os
import shutil
from pathlib import Path
import sys
from unittest.mock import patch

from support import released
from test_dune_cli import Dune, cli

core = cli.core


class Updates(Dune):
    def preview(self):
        return json.loads(self.ok('update', '--check', '--all'))

    def test_partial_preview_retains_healthy_projects_and_refuses_partial_batch(self):
        broken = self.make_repo(self.directory / 'damaged')
        older = self.directory / 'old.py'
        older.write_bytes(released('0.2.2'))
        for root in (broken, self.repo):
            self.init(root)
            self.ok('approve', '--agent', 'claude', '--project', root, answers=['approve'])
            with patch.object(core, '__file__', str(older)):
                self.ok('install', '--agent', 'claude', '--project', root)
        manifest = self.home / 'installation.json'
        approvals = self.home / 'approvals.json'
        good = self.repo / '.claude/settings.local.json'
        watched = [manifest, approvals, good]
        before = {str(p): p.read_bytes() for p in watched}
        for path, data in ((broken / '.git/HEAD', b'broken'),
                           (broken / '.claude/settings.local.json', b'{'),
                           (broken / '.claude/settings.local.json', b'{}')):
            original = path.read_bytes()
            try:
                path.write_bytes(data)
                # The outer byte planner also reports damage. Require the original
                # diagnostic producer to signal a partial preview on its own.
                targets = core.registered(self.home, reporting=True)
                diagnostic = cli.update_check(self.home, *targets, all_scopes=True)
                self.assertIs(diagnostic.get('previewComplete'), False)
                self.assertTrue(any(str(broken) in issue for issue in diagnostic['issues']))
                self.assertEqual({str(p): p.read_bytes() for p in watched}, before)
                result = self.preview()
                self.assertIs(result.get('previewComplete'), False)
                self.assertTrue(any(str(broken) in i for i in result['issues']))
                rows = {item['scope']: item for item in result['scopes']}
                self.assertTrue(rows['claude project ' + str(self.repo)]['updateAvailable'])
                self.assertFalse(rows['claude project ' + str(broken)]['updateAvailable'])
                status, _, message = self.dune('update', '--all')
                self.assertEqual(status, 1)
                if data == b'{':
                    self.assertIn(str(path), message)
                self.assertEqual({str(p): p.read_bytes() for p in watched}, before)
            finally:
                path.write_bytes(original)
        broken.rename(self.directory / 'preserved')
        result = self.preview()
        self.assertFalse(result['previewComplete'])
        rows = {p['root']: p for p in result['projects']}
        self.assertIn('error', rows[str(broken)])
        self.assertEqual(rows[str(self.repo)]['approval']['claude'], 'current')
        self.assertEqual(rows[str(self.repo)]['adapterSha256'], core.digest((self.repo / '.dune-hook.json').read_bytes()))
        self.assertTrue(json.loads(self.ok('update', '--agent', 'claude', '--project', self.repo))['changed'])
        self.assertEqual(approvals.read_bytes(), before[str(approvals)])
        self.assertFalse(self.preview()['previewComplete'])

    def test_malformed_approval_isolated_and_database_damage_reported(self):
        self.init()
        self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        db = self.home / 'approvals.json'
        core.save(db, {'claude:' + str(self.repo): []})
        self.assertFalse(self.preview()['previewComplete'])
        core.save(db, [])
        status, out, err = self.dune('update', '--check', '--all')
        self.assertEqual((status, out), (1, ''))
        self.assertIn('Invalid approvals', err)
        self.assertEqual(core.read_json(db), [])

    def test_shared_json_failure_keeps_cli_evidence_without_certifying_installations(self):
        self.home.mkdir()
        path = self.home / 'installation.json'
        for raw in (b'{', b'[]', b'{"agents":{},"guidance":false}'):
            path.write_bytes(raw)
            code, out, _ = self.dune('diagnose', '--all')
            self.assertEqual(code, 1)
            report = json.loads(out)
            self.assertFalse(report['overviewComplete'])
            self.assertTrue(report['installationIssues'])
            self.assertEqual(report['cli']['running']['coreSha256'], core.digest(Path(core.__file__).read_bytes()))
            self.assertNotIn('agents', report)
            self.assertEqual(path.read_bytes(), raw)

    def test_interpreter_drift_disabled_and_forged_pin_never_intact(self):
        target = self.directory / 'detached-python'
        target.write_bytes(b'fixture executable that is never invoked')
        target.chmod(0o755)
        with patch.object(sys, 'executable', str(target)):
            core.install(self.home, 'install', self.codex, self.claude)
        result = self.preview()
        self.assertTrue(result.get('nativeReviewRequired'))
        self.assertTrue(all('interpreter' in s['action'] for s in result['scopes']))
        overview = core.diagnose(self.home)
        self.assertEqual(list(overview['interpreterMatchesCli'].values()), [False, False])
        self.assertTrue(all('interpreterMatchesCli' not in row for row in overview['agents'].values()))
        target.unlink()
        self.assertFalse(self.preview()['previewComplete'])
        report = core.diagnose(self.home)
        for value in report['agents'].values():
            self.assertFalse(value['definitionsIntact'])
            self.assertFalse(value['interpreterPresent'])
        self.ok('update', '--all')
        self.assertTrue(self.preview()['previewComplete'])
        file = self.codex / 'hooks.json'
        original = core.read_json(file)
        core.save(file, {**original, 'disableAllHooks': True})
        self.assertFalse(core.diagnose(self.home)['agents']['codex']['definitionsIntact'])
        self.assertTrue(json.loads(self.ok('diagnose', '--all'))['installationIssues'])
        self.assertFalse(self.preview()['previewComplete'])
        manifest = self.home / 'installation.json'
        state = core.read_json(manifest)
        handler = state['agents']['codex']['handler']
        handler['commandWindows'] += ' --changed'
        for event in core.EVENTS:
            original['hooks'][event][0]['hooks'][0] = handler
        core.save(file, original)
        core.save(manifest, state)
        self.assertFalse(core.diagnose(self.home)['agents']['codex']['definitionsIntact'])
        self.assertEqual(self.dune('update', '--all')[0], 1)
        self.assertEqual(core.read_json(file), original)

    def test_legacy_coexistence_requires_owner_review(self):
        file = self.codex / 'hooks.json'
        command = 'python "' + str(self.codex / 'dune/core.py') + '" run --agent codex'
        unknown = {'hooks': [{'type': 'command', 'command': command}]}
        core.save(file, {'hooks': {'Stop': [unknown]}})
        original = file.read_bytes()
        with patch.object(cli, 'agent_home', return_value=self.codex):
            report = json.loads(self.ok('diagnose', '--all'))
            self.assertTrue(any('Unregistered codex' in item for item in report['installationIssues']))
            preview = self.preview()
            self.assertFalse(preview['previewComplete'])
            self.assertTrue(any('Unregistered codex' in item for item in preview['issues']))
        self.assertTrue(core.diagnose(self.home, self.codex)['agents']['codex']['otherDuneDefinition'])
        with self.assertRaisesRegex(ValueError, 'Unowned Dune'):
            core.install(self.home, 'install', self.codex)
        self.assertEqual(file.read_bytes(), original)
        self.assertFalse((self.home / 'installation.json').exists())

    def test_package_version_mismatch_and_no_override_for_lost_pin(self):
        pip = {'kind': 'pip', 'name': 'dune-agent-hooks', 'version': core.VERSION.replace('-rc.', 'rc')}
        self.assertTrue(cli.aligned_distribution(pip))
        with patch.object(cli, 'distribution', return_value={**pip, 'version': '0.1.0'}):
            self.assertFalse(cli.path_report()['running']['packageAligned'])
            self.assertEqual(self.dune('install', '--agent', 'claude', '--global', '--agent-home', self.claude)[0], 1)
        self.assertFalse((self.home / 'installation.json').exists())
        old = self.directory / 'old.py'
        old.write_bytes(released('0.1.0'))
        with patch.object(core, '__file__', str(old)):
            core.install(self.home, 'install', self.codex)
        path = Path(core.read_json(self.home / 'installation.json')['agents']['codex']['core'])
        path.unlink()
        sha = core.digest(Path(core.__file__).read_bytes())
        with self.assertRaisesRegex(ValueError, 'missing'):
            core.install(self.home, 'update', self.codex, accept_core=sha)
        self.assertFalse(path.exists())

    def test_occupied_file_recovery_and_interrupted_restore(self):
        file = self.codex / 'hooks.json'
        core.save(file, {'independent': 'preserve'})
        original = file.read_bytes()
        real = core.atomic_bytes

        def occupied(path, data):
            if path == file:
                raise PermissionError('occupied')
            real(path, data)

        with patch.object(core, 'atomic_bytes', side_effect=occupied):
            with self.assertRaises(PermissionError) as problem:
                core.install(self.home, 'install', self.codex, self.claude)
        pending, = self.preview()['recoveryRequired']
        backup = Path(pending['backup'])
        self.assertIn(str(backup), str(problem.exception))
        self.assertIn('dune restore', str(problem.exception))
        self.assertFalse((self.home / 'operation.lock').exists())
        self.assertEqual(file.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, 'Recover interrupted'):
            core.install(self.home, 'install', self.codex, self.claude)
        alternate = Path(str(backup).swapcase()) if os.name == 'nt' else backup
        self.assertTrue(core.same_home(str(backup), alternate))
        core.restore(alternate, self.home, self.codex, self.claude)
        installed = core.install(self.home, 'install', self.codex, self.claude)
        backup = Path(installed['backup'])
        with patch.object(core, 'atomic_bytes', side_effect=occupied), self.assertRaises(PermissionError):
            core.restore(backup, self.home, self.codex, self.claude)
        self.assertEqual(core.read_json(backup / 'restore.json')['phase'], 'prepared')
        self.assertEqual(core.diagnose(self.home)['recoveryRequired'][0]['backup'], str(backup))
        self.assertFalse(self.preview()['previewComplete'])
        with self.assertRaisesRegex(ValueError, 'Recover interrupted'):
            core.install(self.home, 'install', self.codex)
        alternate = Path(str(self.home).swapcase()) if os.name == 'nt' else self.home
        core.restore(backup, alternate, self.codex, self.claude)
        core.restore(backup, self.home, self.codex, self.claude)
        self.assertEqual(file.read_bytes(), original)
        self.assertEqual(core.diagnose(self.home)['recoveryRequired'], [])
        self.assertFalse((self.home / 'operation.lock').exists())

    def test_home_identity_preserves_case_and_refuses_a_copied_home(self):
        homes = [self.home]
        if os.name == 'nt':
            homes.append(Path(str(self.home).swapcase()))
        for index, installed in enumerate(homes):
            alternate = homes[-1 - index]
            result = core.install(installed, 'install', self.codex, self.claude)
            config = self.codex / 'hooks.json'
            commands = config.read_bytes()
            report = core.diagnose(alternate)
            self.assertEqual(report['recoveryRequired'], [])
            self.assertTrue(all(v['definitionsIntact'] for v in report['agents'].values()))
            self.assertFalse(core.install(alternate, 'update', self.codex, self.claude)['changed'])
            self.assertEqual(config.read_bytes(), commands)
            copy = self.directory / f'other-{index}'
            shutil.copytree(installed, copy)
            other = core.diagnose(copy)
            self.assertTrue(other['recoveryRequired'])
            self.assertFalse(other['agents']['codex']['definitionsIntact'])
            with self.assertRaises(ValueError):
                core.install(copy, 'update', self.codex, self.claude)
            self.assertEqual(config.read_bytes(), commands)
            core.restore(Path(result['backup']), alternate, self.codex, self.claude)
            self.assertFalse(config.exists())

    def test_stale_cli_cannot_expand_a_newer_installation(self):
        core.install(self.home, 'install', self.codex)
        manifest = self.home / 'installation.json'
        before = manifest.read_bytes()
        old = self.directory / 'old.py'
        old.write_bytes(released('0.1.0'))
        with patch.object(core, '__file__', str(old)), self.assertRaisesRegex(ValueError, 'Refusing to downgrade'):
            core.install(self.home, 'install', claude_home=self.claude, accept_core=core.digest(old.read_bytes()))
        self.assertEqual(manifest.read_bytes(), before)
        self.assertFalse((self.claude / 'settings.json').exists())

    def test_lock_visibility_and_last_write_verification(self):
        file = self.home / 'installation.json'
        real = core.atomic_bytes

        def changed(path, data):
            real(path, data)
            if path == file:
                file.write_bytes(b'{}')

        with core.locked(self.home):
            self.assertTrue(self.preview()['operationLockPresent'])
            self.assertTrue(core.diagnose(self.home)['operationLockPresent'])
            with self.assertRaises(FileExistsError):
                core.install(self.home, 'install', self.codex)
        with patch.object(core, 'atomic_bytes', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'Post-write verification'):
                core.install(self.home, 'install', self.codex)
        backup = Path(core.recovery_state(self.home)[0]['backup'])
        with self.assertRaisesRegex(ValueError, 'Independent edit'):
            core.restore(backup, self.home, self.codex)
        self.assertEqual(file.read_bytes(), b'{}')
