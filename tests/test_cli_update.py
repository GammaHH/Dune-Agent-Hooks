"""Synthetic UAT-00 topology. No live host, trust, approval, checker or package service."""
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import shlex
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch
import zipfile

from support import released
from test_dune_cli import Dune, cli
from dune_hooks import core, updates, upgrade


class Plans(Dune):
    def setUp(self):
        super().setUp()
        self.scope = ['--agent', 'codex', '--global', '--agent-home', self.codex]
        self.settings = self.codex / 'hooks.json'
        self.state = self.home / 'installation.json'
        # Use fixture-only pins. The production allowlist must never contain test code.
        for name, value in [('KNOWN_LEGACY', core.digest(b'# isolated Dune legacy dispatcher v1\n')),
                            ('MANAGED', {core.digest(b'# portable comments and syntax fixture\n'): ['comments', 'syntax']}),
                            ('CUSTOM', {core.digest(b'# project-specific policy fixture\n')})]:
            override = patch.object(updates, name, value)
            override.start()
            self.addCleanup(override.stop)

    def files(self):
        return {p: p.read_bytes() for root in (self.home, self.codex, self.claude, self.repo)
                for p in root.rglob('*') if p.is_file() and '.git' not in p.parts}

    def preview(self, *flags, action='update'):
        before = self.files()
        report = json.loads(self.ok(action, '--check', *flags))
        self.assertEqual(before, self.files())
        return report

    def rejected(self, *args):
        before = self.files()
        code, _, err = self.dune(*args)
        self.assertEqual(code, 1, err)
        self.assertEqual(self.files(), before)
        self.assertTrue(err)

    def old(self, version='0.1.0'):
        previous = self.directory / 'old.py'
        previous.write_bytes(released(version))
        with patch.object(core, '__file__', str(previous)):
            core.install(self.home, 'install', claude_home=self.claude)
        state = core.read_json(self.state)
        core.save(self.state, dict(state, schemaVersion=1))

    def legacy(self, known=True):
        source = self.codex / 'dune/core.py'
        handler = {'type': 'command', 'timeout': 60, 'command': 'python ' + str(source) + ' run --core-sha ' + 'a' * 64}
        if known:
            core.atomic_bytes(source, b'# isolated Dune legacy dispatcher v1\n')
            handler['command'] = shlex.join([sys.executable, '-I', str(source), 'run', '--agent', 'codex',
                                             '--core-sha', core.digest(source.read_bytes())])
        core.save(self.settings, {'hooks': {e: [{'hooks': [handler]}] for e in core.EVENTS}})

    def test_history_evidence(self):
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        self.settings.write_bytes(b'{"hooks":{}}\n')
        backup = Path(json.loads(self.ok('install', *self.scope))['backup'])
        self.ok('restore', *self.scope, '--backup', backup)
        journal = backup / 'restore.json'
        data = core.read_json(journal)
        image, = backup.glob('*.bin')
        original = image.read_bytes()

        def inspect():
            before = self.files()
            inv = json.loads(self.ok('inventory'))
            rec = json.loads(self.ok('recovery', '--backup', backup))
            self.assertEqual(self.files(), before)
            return inv, rec

        for case in ('valid', 'corrupt', 'missing', 'truncated', 'extra', 'unrecorded', 'valid-again'):
            with self.subTest(case=case):
                core.save(journal, data)
                image.write_bytes(original)
                extra = backup / '0.bin'
                if case == 'corrupt':
                    image.write_bytes(b'incomplete backup evidence')
                elif case == 'missing':
                    image.unlink()
                elif case in ('truncated', 'unrecorded'):
                    core.save(journal, dict(data, files=data['files'][:1]))
                    if case == 'unrecorded':
                        image.unlink()
                elif case == 'extra':
                    extra.write_bytes(b'unexpected')
                inv, rec = inspect()
                if extra.exists():
                    extra.unlink()
                damaged = not case.startswith('valid')
                self.assertTrue(inv['remnantHistoryCheckAttempted'])
                self.assertEqual(rec['phase'], 'restored')
                self.assertEqual(bool(inv['issues']), damaged)
                self.assertEqual(bool(rec['issues']), damaged)
                self.assertEqual(rec['manualReview'], damaged)
                self.assertEqual(rec['rollbackPreimagesIntact'], not damaged)
                self.assertEqual(rec['canContinue'], not damaged)
                self.assertEqual('Already restored' in rec['next'], not damaged)

    def test_history_before_restore(self):
        backup = Path(json.loads(self.ok('install', *self.scope))['backup'])
        journal = backup / 'restore.json'
        full = core.read_json(journal)
        self.assertFalse(list(backup.glob('*.bin')))
        for phase in ('complete', 'prepared'):
            for keep in (1, 2, 3):
                with self.subTest(phase=phase, keep=keep):
                    core.save(journal, dict(full, phase=phase, files=full['files'][:keep]))
                    before = self.files()
                    rec = json.loads(self.ok('recovery', '--backup', backup))
                    self.assertEqual(before, self.files())
                    self.assertEqual(rec['phase'], phase)
                    self.assertEqual(rec['manualReview'], keep != 3)
                    self.assertEqual(rec['rollbackPreimagesIntact'], keep == 3)
                    self.assertEqual('Use dune restore' in rec['next'], keep == 3)
        core.save(journal, dict(full, home=str(self.directory)))
        self.rejected('recovery', '--backup', backup)
        core.save(journal, dict(full, schemaVersion=99))
        self.rejected('recovery', '--backup', backup)
        core.save(journal, full)
        # A later repair of just a missing Core is valid history, but by
        # itself cannot prove the scope for a rollback recommendation.
        pin = Path(full['files'][0]['path'])
        pin.unlink()
        repair = json.loads(self.ok('install', *self.scope))['backup']
        self.assertEqual(len(core.read_json(Path(repair) / 'restore.json')['files']), 1)
        self.assertFalse(json.loads(self.ok('inventory'))['issues'])
        self.assertTrue(updates.recovery(self.home, Path(repair))['manualReview'])

    def test_history_without_preimages(self):
        backup = Path(json.loads(self.ok('install', *self.scope))['backup'])
        self.ok('restore', *self.scope, '--backup', backup)
        self.assertEqual(list(backup.glob('*.bin')), [])
        journal = backup / 'restore.json'
        valid = core.read_json(journal)
        for keep in (1, 2):
            core.save(journal, dict(valid, files=valid['files'][:keep]))
            self.assertTrue(json.loads(self.ok('inventory'))['issues'])
            self.assertTrue(updates.recovery(self.home, backup)['manualReview'])
        core.save(journal, valid)
        self.assertFalse(json.loads(self.ok('inventory'))['issues'])
        self.assertFalse(updates.recovery(self.home, backup)['manualReview'])
        self.ok('install', *self.scope)
        report = updates.recovery(self.home, backup)
        self.assertFalse(report['manualReview'], report)
        self.assertTrue(all(row['state'] == 'superseded' for row in report['files']))
        self.settings.write_bytes(b'{}')
        self.assertTrue(updates.recovery(self.home, backup)['manualReview'])

    def test_restore_inventory(self):
        installed = json.loads(self.ok('install', *self.scope))
        self.ok('restore', *self.scope, '--backup', installed['backup'])
        folder, = (self.home / 'releases').iterdir()
        self.assertEqual(list(folder.iterdir()), [])
        before = self.files()
        self.assertEqual(json.loads(self.ok('inventory'))['issues'], [])
        self.assertEqual(before, self.files())
        self.assertIn(str(self.settings), installed['rollbackPrecaution'])
        self.assertEqual(self.preview(*self.scope)['scopes'][0]['decision'], 'CREATE')
        self.assertFalse(self.preview('--all')['scopes'])
        for name in ('foreign', 'a' * 64):
            other = folder.with_name(name)
            other.mkdir()
            self.assertTrue(json.loads(self.ok('inventory'))['issues'])
            other.rmdir()
        unknown = folder / 'unknown'
        unknown.write_bytes(b'keep')
        self.assertTrue(json.loads(self.ok('inventory'))['issues'])
        self.assertEqual(unknown.read_bytes(), b'keep')
        unknown.unlink()
        journal = Path(installed['backup']) / 'restore.json'
        data = core.read_json(journal)
        damaged = dict(data, files=data['files'] * 2)
        core.save(journal, damaged)
        self.assertTrue(json.loads(self.ok('inventory'))['issues'])
        data['phase'] = 'complete'
        core.save(journal, data)
        self.assertTrue(json.loads(self.ok('inventory'))['issues'])
        data['phase'] = 'restored'
        core.save(journal, data)
        self.ok('install', *self.scope)
        self.ok('install', '--agent', 'claude', '--global', '--agent-home', self.claude)
        (folder / 'core.py').unlink()
        report = json.loads(self.ok('inventory'))
        self.assertTrue(any(str(folder) in i for i in report['issues']))
        self.assertEqual(sum(h['status'] == 'BLOCKED' for h in report['hooks']), 2)

    def test_superseded_remnant(self):
        installed = json.loads(self.ok('install', *self.scope))
        self.ok('restore', *self.scope, '--backup', installed['backup'])
        self.ok('install', *self.scope)
        path = Path(core.read_json(self.state)['agents']['codex']['core'])
        self.ok('remove', *self.scope)
        self.assertTrue(path.is_file())
        path.unlink()
        report = json.loads(self.ok('inventory'))
        self.assertTrue(any(str(path) in issue for issue in report['issues']))

    def test_restore_scope_warning(self):
        self.ok('install', *self.scope)
        scope = ['--agent', 'claude', '--global', '--agent-home', self.claude]
        result = json.loads(self.ok('install', *scope))
        rc, out, warning = self.dune('restore', *scope, '--backup', result['backup'])
        self.assertEqual(rc, 0, warning)
        self.assertEqual(json.loads(out)['restored'], result['backup'])
        for text in ('claude', str(self.claude), str(self.codex), 'shared', core.digest(Path(core.__file__).read_bytes())):
            self.assertIn(text, warning)
        self.assertTrue(self.settings.exists())
        self.assertIn('Close all Codex and Claude sessions', warning)
        self.assertEqual(updates.restore_warning(self.home, result['backup']), updates.REVIEW)
        single = json.loads(self.ok('remove', *self.scope))
        self.assertIn('Close all codex sessions', single['rollbackPrecaution'])
        self.assertIn(str(self.settings), single['rollbackPrecaution'])

    def test_recovery_advice(self):
        backup = json.loads(self.ok('install', *self.scope))['backup']
        def advice():
            return json.loads(self.ok('recovery', '--backup', backup))['next']
        self.assertIn('dune restore', advice())
        self.ok('restore', *self.scope, '--backup', backup)
        self.assertNotIn('dune restore', advice())
        self.assertIn('restored', advice())
        self.settings.write_text('{}', encoding='utf8')
        self.assertIn('review', advice())

    def test_empty_explicit_preview_requires_exact_create(self):
        p = self.preview(*self.scope)
        self.assertEqual([s['decision'] for s in p['scopes']], ['CREATE'])
        self.assertEqual({Path(f['path']).name for f in p['files']}, {'core.py', 'hooks.json', 'installation.json'})
        self.assertTrue(all(i['decision'] == 'CREATE' for i in p['files']))
        self.rejected('update', *self.scope)
        self.assertFalse(self.home.exists())
        self.rejected('update', *self.scope, '--plan-id', '0' * 64)
        result = json.loads(self.ok('update', *self.scope, '--plan-id', p['planId']))
        self.assertEqual(result['files'], p['files'])
        for item in p['files']:
            self.assertEqual(core.digest(Path(item['path']).read_bytes()), item['after'])
        self.assertEqual(self.preview(*self.scope)['scopes'][0]['decision'], 'NO_CHANGE')
        self.rejected('update', *self.scope, '--plan-id', p['planId'])
        self.assertFalse(json.loads(self.ok('update', *self.scope))['changed'])

    def test_unregistered_blocks_every_batch_write(self):
        self.old()
        self.legacy(False)
        with patch.dict(os.environ, CODEX_HOME=str(self.codex)):
            p = self.preview('--all')
            self.assertFalse(p['previewComplete'])
            self.assertIsNone(p['planId'])
            self.assertTrue(any(row['decision'] == 'MIGRATION_REQUIRED' for row in p['scopes']))
            self.assertTrue(any('Unregistered codex' in issue for issue in p['issues']))
            self.rejected('update', '--all')
            self.assertEqual(core.read_json(self.state)['schemaVersion'], 1)
            self.assertEqual(self.preview(*self.scope)['scopes'][0]['decision'], 'MIGRATION_REQUIRED')
            self.rejected('migrate', *self.scope, '--plan-id', '0' * 64)
            self.assertTrue(json.loads(self.ok('update', '--agent', 'claude', '--global',
                                               '--agent-home', self.claude))['changed'])

    def test_lock_and_under_lock_replanning(self):
        self.old()
        with core.locked(self.home):
            self.rejected('update', '--all')
        real = core.locked
        original = self.state.read_bytes()

        @contextmanager
        def writer(home):
            with real(home):
                self.state.write_bytes(original + b' ')
                yield

        with patch.object(core, 'locked', writer):
            self.assertEqual(self.dune('update', '--all')[0], 1)
        self.assertEqual(self.state.read_bytes(), original + b' ')
        self.assertEqual(len(list((self.home / 'backups').iterdir())), 1)

    def test_preview_bound_to_bytes_permissions_targets_and_version(self):
        self.old()
        p = self.preview('--all')
        for file in (self.state, self.claude / 'settings.json'):
            body = file.read_bytes()
            file.write_bytes(body + b'\n')
            self.rejected('update', '--all', '--plan-id', p['planId'])
            file.write_bytes(body)
        mode = self.state.stat().st_mode
        try:
            self.state.chmod(0o444)
            self.rejected('update', '--all', '--plan-id', p['planId'])
        finally:
            self.state.chmod(mode)
        changed = self.directory / 'changed.py'
        changed.write_bytes(released('9.0.0'))
        with patch.object(core, '__file__', str(changed)):
            self.rejected('update', '--all', '--plan-id', p['planId'])
        self.rejected('update', *self.scope, '--plan-id', p['planId'])
        self.assertEqual(core.read_json(self.state)['schemaVersion'], 1)

    def test_exact_repair_and_duplicate_refusal(self):
        self.ok('install', *self.scope)
        pin = Path(core.read_json(self.state)['agents']['codex']['core'])
        pin.unlink()
        p = self.preview('--all')
        self.assertEqual(p['scopes'][0]['decision'], 'REPAIR')
        self.ok('update', '--all', '--plan-id', p['planId'])
        self.assertEqual(pin.read_bytes(), Path(core.__file__).read_bytes())
        data = core.read_json(self.settings)
        data['hooks']['Stop'] *= 2
        core.save(self.settings, data)
        self.rejected('update', '--all')

    def test_known_takeover_requires_review_preserves_order_and_rolls_back(self):
        self.old()
        self.legacy()
        other = {'hooks': [{'command': 'fixture unrelated', 'type': 'command'}]}
        config = core.read_json(self.settings)
        for event in core.EVENTS:
            config['hooks'][event].append(other)
        core.save(self.settings, config)
        before = self.files()
        plan = self.preview(*self.scope, action='migrate')
        self.assertTrue(plan['planComplete'], plan)
        self.rejected('migrate', *self.scope)
        result = json.loads(self.ok('migrate', *self.scope, '--plan-id', plan['planId']))
        self.assertTrue(result['trustReviewRequired'])
        for event in core.EVENTS:
            groups = core.read_json(self.settings)['hooks'][event]
            self.assertEqual(len(groups), 2)
            self.assertEqual(groups[1], other)
        self.assertEqual((self.codex / 'dune/core.py').read_bytes(), before[self.codex / 'dune/core.py'])
        self.assertFalse((self.home / 'approvals.json').exists())
        self.assertNotIn('config.toml', [p.name for p in self.files()])
        self.ok('restore', *self.scope, '--backup', result['backup'])
        self.assertEqual({p: p.read_bytes() for p in before}, before)

    def test_registered_migration_and_damaged_legacy_refused(self):
        self.old()
        flags = ['--agent', 'claude', '--global', '--agent-home', self.claude]
        plan = self.preview(*flags, action='migrate')
        self.assertEqual(plan['scopes'][0]['decision'], 'UPDATE')
        self.ok('migrate', *flags, '--plan-id', plan['planId'])
        self.assertEqual(core.read_json(self.state)['schemaVersion'], 2)
        self.legacy()
        before = self.preview(*self.scope, action='migrate')
        config = core.read_json(self.settings)
        config['hooks'].pop('SubagentStop')
        core.save(self.settings, config)
        self.rejected('migrate', *self.scope, '--plan-id', before['planId'])
        self.legacy()
        (self.codex / 'dune/core.py').write_bytes(b'unknown')
        self.assertFalse(self.preview(*self.scope, action='migrate')['planComplete'])

    def test_synthetic_topology_and_project_ownership(self):
        self.old()
        self.legacy()
        for suffix in (b'\n', b'\n\n'):
            data = released('0.1.0') + suffix
            core.atomic_bytes(self.home / 'releases' / core.digest(data) / 'core.py', data)
        roots = []
        for i in range(10):
            root = self.directory / ('scope-' + str(i))
            root.mkdir()
            self.git('init', root=root)
            roots.extend(['--inspect-root', root])
            data = b'# portable comments and syntax fixture\n' if i < 8 else b'# project-specific policy fixture\n'
            core.atomic_bytes(root / 'checker.py', data)
            core.save(root / '.dune-hook.json', {'schemaVersion': 1, 'checker': 'checker.py'})
        with patch.object(cli, 'launchers', return_value=[]), patch.object(cli.shutil, 'which', return_value=None):
            snapshot = json.loads(self.ok('inventory', '--codex-home', self.codex, *roots))
        self.assertFalse(snapshot['cli']['onPath'])
        self.assertEqual(len(snapshot['releases']), 3)
        self.assertEqual(sum(p['checkerOwner'] == 'DUNE Managed' for p in snapshot['projects']), 8)
        self.assertEqual(sum(p['checkerOwner'] == 'Project Custom' for p in snapshot['projects']), 2)
        self.assertTrue(any(s['status'] == 'MIGRATION_REQUIRED' for s in snapshot['hooks']))
        known = self.preview(*self.scope, *roots, action='migrate')
        self.assertTrue(known['planComplete'])
        marker = self.directory / 'not-run'
        (root / 'checker.py').write_text(f'open({str(marker)!r},"w").close()')
        self.rejected('migrate', *self.scope, *roots, '--plan-id', known['planId'])
        self.assertFalse(marker.exists())
        self.assertFalse(self.preview(*self.scope, *roots, action='migrate')['planComplete'])

    def test_new_guidance_consent(self):
        self.ok('install', *self.scope)
        for existing in (False, True):
            root = self.make_repo(self.directory / str(existing))
            core.save(root / '.dune-hook.json', {'schemaVersion': 1, 'rules': {
                'sha256': {'README.md': core.digest((root / 'README.md').read_bytes())}}})
            doc = root / 'AGENTS.md'
            if existing:
                doc.write_bytes(b'# mine\n')
            flags = ['--agent', 'codex', '--project', root]
            p = self.preview(*flags)
            self.assertEqual(p['scopes'][0]['decision'], 'CREATE')
            self.assertTrue(p['requiresPlanId'])
            before = core.snapshot(doc)
            self.rejected('update', *flags)
            self.rejected('update', *flags, '--plan-id', 'bad')
            self.assertEqual(core.snapshot(doc), before)
            self.ok('update', *flags, '--plan-id', p['planId'])
            self.assertTrue(doc.read_bytes().startswith(before or b''))
            self.assertFalse(self.preview(*flags)['requiresPlanId'])

    def test_matching_unregistered_document(self):
        flags = ['--agent', 'claude', '--project', self.repo]
        self.ok('install', *flags)
        core.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {
            'sha256': {'README.md': core.digest((self.repo / 'README.md').read_bytes())}}})
        doc = self.repo / 'CLAUDE.md'
        doc.write_bytes((core.guidance_block(self.repo) + '\n').encode())
        before = doc.read_bytes()
        plan = self.preview('--all')
        self.assertTrue(plan['requiresPlanId'])
        self.assertIn('CREATE', plan['summary'])
        self.rejected('update', '--all')
        self.ok('update', '--all', '--plan-id', plan['planId'])
        self.assertEqual(before, doc.read_bytes())
        self.assertIn(str(doc), core.read_json(self.state)['guidance'])

    def test_legacy_system_python(self):
        python = self.directory / 'Python312/python.exe'
        core.atomic_bytes(python, b'never executed')
        self.codex = self.directory / 'profile'
        self.settings = self.codex / 'hooks.json'
        source = self.codex / 'dune/core.py'
        core.atomic_bytes(source, b'# isolated Dune legacy dispatcher v1\n')
        handler = {'type': 'command', 'timeout': 60,
                   'command': f'{python} -X utf8 {source} run --core-sha {updates.KNOWN_LEGACY}'}
        self.scope[-1] = self.codex
        with patch.object(sys, '_base_executable', str(python)), patch.object(updates, 'WINDOWS', True, create=True):
            for extra in ({'args': []}, {'commandWindows': 'other'}, {}):
                core.save(self.settings, {'hooks': {e: [{'hooks': [{**handler, **extra}]}] for e in core.EVENTS}})
                plan = self.preview(*self.scope, action='migrate')
                self.assertEqual(plan['planComplete'], not extra, plan['blockers'])
            before = self.settings.read_bytes()
            self.assertEqual(plan['scopes'][0]['interpreterBefore'], str(python))
            result = json.loads(self.ok('migrate', *self.scope, '--plan-id', plan['planId']))
            self.ok('restore', *self.scope, '--backup', result['backup'])
            self.assertEqual(self.settings.read_bytes(), before)

    def test_new_claude_document(self):
        flags = ['--agent', 'claude', '--project', self.repo]
        self.ok('install', *flags)
        core.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {
            'sha256': {'README.md': core.digest((self.repo / 'README.md').read_bytes())}}})
        p = self.preview('--all')
        self.assertIn('CREATE', p['summary'])
        self.assertTrue(p['requiresPlanId'])
        self.rejected('update', '--all')
        self.ok('update', '--all', '--plan-id', p['planId'])
        self.assertTrue((self.repo / 'CLAUDE.md').is_file())

    def test_approved_custom_checker(self):
        self.old()
        checker = self.repo / 'custom.py'
        checker.write_bytes(b'raise RuntimeError("must never run")\n')
        adapter = self.repo / '.dune-hook.json'
        core.save(adapter, {'schemaVersion': 1, 'checker': checker.name})
        core.approve(self.home, self.repo, 'claude', core.digest(adapter.read_bytes()), core.digest(checker.read_bytes()))
        approval = self.home / 'approvals.json'
        original = [f.read_bytes() for f in (checker, adapter, approval)]
        self.assertTrue(json.loads(self.ok('update', '--all'))['changed'])
        flags = ['--agent', 'claude', '--project', self.repo]
        self.ok('install', *flags)
        self.ok('update', *flags)
        self.assertFalse(self.preview(*flags, action='migrate')['planComplete'])
        self.assertEqual([f.read_bytes() for f in (checker, adapter, approval)], original)
        self.assertEqual(self.preview(*flags)['projects'][0]['approval']['claude'], 'current')
        records = core.read_json(approval)
        records[core.approval_key(self.repo, 'claude')]['dune:rule-contracts'] = {'old': 1}
        core.save(approval, records)
        stale = approval.read_bytes()
        self.assertEqual(self.preview(*flags)['projects'][0]['approval']['claude'], 'stale: rule contract changed')
        self.ok('update', *flags)
        self.assertEqual(approval.read_bytes(), stale)

    def test_disabled_and_default_profile(self):
        core.save(self.settings, {'disableAllHooks': True})
        disabled = self.preview(*self.scope)
        self.assertFalse(disabled['planComplete'])
        self.assertIsNone(disabled['planId'])
        self.assertIn('Hooks are disabled: ' + str(self.settings), disabled['blockers'])
        self.rejected('update', *self.scope)
        self.old()
        f = self.claude / 'settings.json'
        original = core.read_json(f)
        core.save(f, dict(original, disableAllHooks=True))
        self.assertTrue(any('disabled' in b for b in self.preview('--all')['blockers']))
        core.save(f, original)
        core.save(cli.agent_home('claude') / f.name, original)
        self.assertTrue(any('Unregistered claude' in b for b in self.preview('--all')['blockers']))
        self.rejected('update', '--all')

    def test_bootstrap_registered_refuses(self):
        self.old()
        self.legacy(False)
        before = self.files()
        with patch.dict(os.environ, CODEX_HOME=str(self.codex)), patch('sys.stdout', new_callable=io.StringIO) as err:
            self.assertEqual(core.main(['update', '--registered', '--home', str(self.home)]), 1)
            self.assertIn('dune update', err.getvalue())
        self.assertEqual(self.files(), before)

    def test_mixed_repair_and_migrate_all(self):
        self.old()
        self.ok('install', *self.scope)
        self.assertIn('Migrate one named scope at a time', self.preview('--all', action='migrate')['blockers'])
        Path(core.read_json(self.state)['agents']['codex']['core']).unlink()
        self.assertIn('Incomplete mixed batch. Preview the repair separately.', self.preview('--all')['blockers'])

    def test_project_competition_and_missing_adapter(self):
        self.legacy()
        flags = [*self.scope, '--inspect-root', self.repo]
        self.assertTrue(any('Adapter missing' in x for x in self.preview(*flags, action='migrate')['blockers']))
        core.save(self.repo / '.codex/hooks.json', core.read_json(self.settings))
        self.assertTrue(any('competing' in x for x in self.preview(*flags, action='migrate')['blockers']))

    def test_predecessor_profile(self):
        from pathlib import PureWindowsPath
        source = PureWindowsPath(r'Z:\profile\.codex\dune\core.py')
        python = PureWindowsPath(r'Z:\system\Python312\python.exe')
        pin = 'b' * 64
        handler = updates.predecessor(source, pin, python)
        self.assertEqual(handler, {'type': 'command', 'timeout': 60,
                                   'command': f'{python} -X utf8 {source} run --core-sha {pin}'})
        self.assertEqual(updates.legacy_python(handler), str(python))
        self.assertIsNone(updates.predecessor(source, pin, PureWindowsPath('Python312/python.exe')))
        self.assertIsNone(updates.predecessor(source, pin, python.with_name('other.exe')))
        self.legacy()
        plan = self.preview(*self.scope, action='migrate')
        self.assertIn('--inspect-root', plan['coverage'])
        self.assertEqual(plan['scopes'][0]['interpreterAfter'], sys.executable)
        self.assertIn('venv', plan['scopes'][0]['interpreterWarning'])
        for extra in ({'args': []}, {'commandWindows': 'other'}):
            config = core.read_json(self.settings)
            config['hooks']['Stop'][0]['hooks'][0].update(extra)
            self.assertIsNone(updates.legacy_source(self.settings, 'codex', config))

    def test_legacy_digest_and_group(self):
        self.legacy()
        config = core.read_json(self.settings)
        config['hooks']['Stop'] *= 2
        self.assertIsNone(updates.legacy_source(self.settings, 'codex', config))
        self.assertIsNone(updates.legacy_source(self.settings, 'codex',
                          {'hooks': {e: [config['hooks'][e][0], {'hooks': config['hooks'][e][0]['hooks'],
                                                                  'matcher': '*'}] for e in core.EVENTS}}))
        with patch.object(updates, 'KNOWN_LEGACY', 'f' * 64):
            self.assertIsNone(updates.legacy_source(self.settings, 'codex', core.read_json(self.settings)))

    def test_adoption_is_plan_only(self):
        self.legacy()
        config = core.read_json(self.settings)
        adoption = updates.legacy_source(self.settings, 'codex', config)
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'separate verified'):
            core.install(self.home, 'update', self.codex, adoption=adoption)
        core.install(self.home, 'update', self.codex, adoption=adoption, plan_only=True)
        self.assertEqual(before, self.files())
        config['hooks']['Stop'] *= 2
        core.save(self.settings, config)
        # Isolate the cardinality check from the later competitor check.
        with patch.object(core, 'other_dune', return_value=False), self.assertRaisesRegex(ValueError, 'ambiguous'):
            core.install(self.home, 'update', self.codex, adoption=adoption, plan_only=True)
        config['hooks']['Stop'][1] = {'hooks': [dict(adoption[1], timeout=40)]}
        core.save(self.settings, config)
        with self.assertRaisesRegex(ValueError, 'Competing'):
            core.install(self.home, 'update', self.codex, adoption=adoption, plan_only=True)

    def test_accept_core_bound(self):
        self.old()
        p = self.preview('--all')
        self.assertNotEqual(p['planId'], self.preview('--all', '--accept-core', p['availableCore'])['planId'])
        with patch.object(updates, 'token', wraps=updates.token) as digest:
            self.preview('--all')
            inputs = digest.call_args.args[0]
            self.assertIn(str(self.state), inputs[3] or {})
            self.assertEqual(inputs[-1], sys.executable)
        with patch.object(updates, 'writable', side_effect=PermissionError('read-only destination')):
            self.assertIn('read-only destination', self.preview('--all')['blockers'])

    def test_interrupted_update_inspection_and_interrupted_restore(self):
        self.old()
        initial = self.files()
        real = core.atomic_bytes
        settings = self.claude / 'settings.json'

        def interrupt(path, data):
            if path == self.state:
                raise KeyboardInterrupt
            real(path, data)

        with patch.object(core, 'atomic_bytes', interrupt):
            self.assertEqual(self.dune('update', '--all')[0], 1)
        backup = core.recovery_state(self.home)[0]['backup']
        status = json.loads(self.ok('recovery', '--backup', backup))
        self.assertEqual(status['phase'], 'prepared')
        self.assertEqual({r['state'] for r in status['files']}, {'before', 'after'})
        self.assertFalse(status['canContinue'])
        self.rejected('update', '--all')

        def fail(path, data):
            if path == settings:
                raise OSError(28, 'simulated disk full')
            real(path, data)

        with patch.object(core, 'atomic_bytes', fail):
            self.assertEqual(self.dune('restore', '--all', '--backup', backup)[0], 1)
        self.assertEqual(updates.recovery(self.home, Path(backup))['phase'], 'prepared')
        for _ in range(2):
            self.ok('restore', '--all', '--backup', backup)
        self.assertEqual({p: p.read_bytes() for p in initial}, initial)

    def test_missing_or_corrupt_backup_and_post_update_edits(self):
        self.old()
        result = json.loads(self.ok('update', '--all'))
        directory = Path(result['backup'])
        saved = next(directory.glob('*.bin'))
        data = saved.read_bytes()
        for bad in (None, b'wrong'):
            if bad is None:
                saved.unlink()
            else:
                saved.write_bytes(bad)
            self.assertTrue(updates.recovery(self.home, directory)['manualReview'])
            self.rejected('restore', '--all', '--backup', directory)
        saved.write_bytes(data)
        self.state.write_bytes(self.state.read_bytes() + b' ')
        self.rejected('restore', '--all', '--backup', directory)


def bundle(folder, target='0.4.0-rc.1', *, lifetime=300):
    """Build an inert local wheel envelope around only the reviewed Python package."""
    pep = target.replace('-rc.', 'rc')
    prefix = f'dune_agent_hooks-{pep}.dist-info/'
    wheel = folder / 'release.whl'
    modules = {f'dune_hooks/{p.name}': p.read_bytes() for p in Path(cli.__file__).parent.glob('*.py')}
    for name in ('core.py', '__init__.py'):
        key = 'dune_hooks/' + name
        modules[key] = modules[key].replace(core.VERSION.encode(), target.encode())
    with zipfile.ZipFile(wheel, 'w') as archive:
        for name, data in modules.items():
            archive.writestr(name, data)
        archive.writestr(prefix + 'METADATA', f'Metadata-Version: 2.1\nName: dune-agent-hooks\nVersion: {pep}\nRequires-Python: >=3.11\n')
        archive.writestr(prefix + 'WHEEL', 'Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
    manifest = folder / 'release.json'
    core.save(manifest, {'format': 1, 'platform': sys.platform, 'machine': platform.machine(),
                         'python': list(sys.version_info[:2]), 'expires': int(time.time()) + lifetime, 'revoked': False,
                         'size': wheel.stat().st_size, 'sha256': core.digest(wheel.read_bytes()), 'version': target,
                         'core': core.digest(modules['dune_hooks/core.py'])})
    return SimpleNamespace(version=target, pin=core.digest(manifest.read_bytes()), manifest=manifest, wheel=wheel,
                           status=False, check=True, plan_id=None, rollback=None)


class Launcher(Dune):
    def test_pip_wrapper_and_path_shadowing(self):
        prefix = self.directory / 'dedicated'
        exe = prefix / ('Scripts/dune.exe' if os.name == 'nt' else 'bin/dune')
        core.atomic_bytes(exe, b'inert wrapper')
        exe.chmod(0o755)
        argv0 = exe.with_suffix('') if os.name == 'nt' else exe
        pip = {'kind': 'pip', 'version': core.VERSION.replace('-rc.', 'rc')}
        with (patch.object(sys, 'prefix', str(prefix)), patch.object(sys, 'argv', [str(argv0)]),
              patch.object(sys, 'orig_argv', [sys.executable, str(exe)]),
              patch.object(cli, 'distribution', return_value=pip), patch.dict(os.environ, PATH=str(exe.parent))):
            self.assertEqual(upgrade.check_launcher()['launcher'], str(exe))
            with patch.object(cli, 'launchers', return_value=[self.directory / 'other', exe]):
                with patch('sys.stderr', new_callable=io.StringIO) as warning:
                    self.assertEqual(upgrade.check_launcher()['launcher'], str(exe))
                    self.assertIn('Shadowed PATH', warning.getvalue())
            with patch.object(sys, 'argv', [str(self.directory / 'other')]):
                with self.assertRaisesRegex(ValueError, 'Shadowed'):
                    upgrade.check_launcher()


class Slots(Dune):
    def setUp(self):
        super().setUp()
        fake = patch.object(upgrade, 'root', return_value=self.directory / 'slots')
        fake.start()
        self.addCleanup(fake.stop)
        launcher = patch.object(upgrade, 'check_launcher', return_value={'test': 'isolated'})
        launcher.start()
        self.addCleanup(launcher.stop)
        self.args = bundle(self.directory)
        self.before = upgrade.plan(self.args)[0]
        self.args.plan_id = self.before['planId']
        self.args.check = False

    def apply(self):
        from contextlib import redirect_stdout
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(upgrade.run(self.args), 0)
        return json.loads(output.getvalue())

    def test_slot_switch_reprobe_repeat_and_rollback(self):
        self.assertFalse(upgrade.root().exists())
        r = self.apply()
        self.assertEqual(upgrade.probe(upgrade.read_pointer()), self.args.version)
        self.assertEqual(upgrade.plan(self.args)[0]['decision'], 'NO_CHANGE')
        self.assertFalse(self.home.exists())
        for _ in range(2):
            self.assertEqual(upgrade.restore(r['transaction'])['version'], core.VERSION)
        self.assertIsNone(upgrade.read_pointer())

    def test_independent_trust_platform_expiry_and_unordered_package(self):
        original = core.read_json(self.args.manifest)
        for key, bad in [('platform', 'other'), ('revoked', True), ('expires', 1), ('version', '9.9.9'),
                         ('python', [0, 0]), ('machine', 'other'), ('core', '0' * 64)]:
            core.save(self.args.manifest, {**original, key: bad})
            self.args.pin = core.digest(self.args.manifest.read_bytes())
            with self.assertRaises(ValueError):
                upgrade.plan(self.args)
        core.save(self.args.manifest, original)
        self.args.pin = '0' * 64
        with self.assertRaisesRegex(ValueError, 'Unapproved'):
            upgrade.plan(self.args)
        self.args.pin = core.digest(self.args.manifest.read_bytes())
        # A structurally valid wheel with the wrong digest isolates the pin check.
        core.save(self.args.manifest, {**original, 'sha256': '0' * 64})
        self.args.pin = core.digest(self.args.manifest.read_bytes())
        with self.assertRaisesRegex(ValueError, 'approved artifact'):
            upgrade.plan(self.args)
        core.save(self.args.manifest, original)
        self.args.pin = core.digest(self.args.manifest.read_bytes())
        self.args.wheel.write_bytes(b'0' * original['size'])
        with self.assertRaisesRegex(ValueError, 'approved artifact'):
            upgrade.plan(self.args)
        self.assertFalse(upgrade.root().exists())

    def test_precedence_and_downgrade(self):
        for bad in ('0.1.0', core.VERSION):
            with self.assertRaises(ValueError):
                upgrade.plan(bundle(self.directory, bad))
        order = ['0.3.0-rc.4', '0.3.0-rc.10', '0.3.0', '0.4.0-rc.1', '0.4.0']
        self.assertEqual(sorted(reversed(order), key=upgrade.version), order)
        for bad in ('main', '1.0', '1.0.0-rc.', '0.2.0-rc.01'):
            with self.assertRaises(ValueError):
                upgrade.version(bad)

    def test_preparation_failure_and_occupied_marker(self):
        real = core.atomic_bytes
        for step in ('cli.py', 'active.json'):
            def fault(path, data):
                if path.name == step:
                    raise PermissionError(13, 'simulated Windows file in use')
                real(path, data)
            with patch.object(core, 'atomic_bytes', fault), self.assertRaisesRegex(ValueError, 'restored'):
                self.apply()
            self.assertIsNone(upgrade.read_pointer())
            self.assertTrue(upgrade.status()['canContinue'])

    def test_probe_failure_after_switch(self):
        real = upgrade.probe

        def fail_when_live(record):
            if record and record == upgrade.read_pointer():
                raise ValueError('incorrect effective slot')
            return real(record)

        with patch.object(upgrade, 'probe', fail_when_live), self.assertRaisesRegex(ValueError, 'restored'):
            self.apply()
        self.assertIsNone(upgrade.read_pointer())

    def test_interruption_drift_backup_and_recovery(self):
        real = core.save

        def crash(path, data):
            if data == 'switched':
                raise KeyboardInterrupt
            real(path, data)

        with patch.object(core, 'save', crash), self.assertRaises(KeyboardInterrupt):
            self.apply()
        tx, = upgrade.status()['pending']
        with self.assertRaises(ValueError):
            self.apply()
        marker = upgrade.root() / 'active.json'
        original = marker.read_bytes()
        marker.write_bytes(original + b' ')
        with self.assertRaises(ValueError):
            upgrade.restore(tx)
        marker.write_bytes(original)
        backup = upgrade.root() / 'transactions' / tx / 'backup.json'
        content = backup.read_bytes()
        backup.write_bytes(core.encode({**core.read_json(backup), 'nonce': 'tampered'}))
        with self.assertRaises(ValueError):
            upgrade.restore(tx)
        self.assertTrue(upgrade.status()['manualReview'])
        backup.write_bytes(content)
        self.assertEqual(upgrade.restore(tx)['phase'], 'restored')

    def test_wheel_boundaries(self):
        original = self.args.wheel.read_bytes()
        for issue, message in [('payload', 'Unexpected executable'), ('dependency', 'dependencies'),
                               ('core', 'Mismatched bundled Core'), ('expansion', 'excessive expansion')]:
            with self.subTest(issue=issue):
                meta = core.read_json(self.args.manifest)
                with zipfile.ZipFile(io.BytesIO(original)) as src, zipfile.ZipFile(
                        self.args.wheel, 'w', compression=zipfile.ZIP_DEFLATED) as dst:
                    for name in src.namelist():
                        data = src.read(name)
                        if issue == 'dependency' and name.endswith('/METADATA'):
                            data += b'Requires-Dist: unrelated\n'
                        if issue == 'core' and name == 'dune_hooks/core.py':
                            data = data.replace(self.args.version.encode(), b'0.4.9')
                            meta['core'] = core.digest(data)
                        dst.writestr(name, data)
                    if issue == 'payload':
                        dst.writestr('unexpected.pth', b'# inert')
                    if issue == 'expansion':
                        dst.writestr('dune_hooks/extra.py', b' ' * upgrade.LIMIT)
                raw = self.args.wheel.read_bytes()
                core.save(self.args.manifest, dict(meta, size=len(raw), sha256=core.digest(raw)))
                self.args.pin = core.digest(self.args.manifest.read_bytes())
                with self.assertRaisesRegex(ValueError, message):
                    upgrade.package(self.args)

    def test_consent_and_drift(self):
        self.args.plan_id = None
        with self.assertRaisesRegex(ValueError, 'plan-id'):
            self.apply()
        self.args.plan_id = self.before['planId']
        report, *rest = upgrade.plan(self.args)
        with patch.object(upgrade, 'plan', side_effect=[(report, *rest), ({}, *rest)]):
            with self.assertRaisesRegex(ValueError, 'Upgrade plan drift'):
                self.apply()
        self.assertIsNone(upgrade.read_pointer())

    def test_slot_and_bootstrap_binding(self):
        self.apply()
        record = upgrade.read_pointer()
        slot = upgrade.verify(record)
        with patch.object(sys, 'base_prefix', 'system'):
            with patch.object(upgrade, 'bootstrap_id', return_value='other'):
                with self.assertRaisesRegex(ValueError, 'bootstrap changed'):
                    upgrade.active_slot()
            with upgrade.writer_lock():
                self.assertTrue(upgrade.status()['writer'])
                with self.assertRaises(BlockingIOError):
                    with upgrade.writer_lock():
                        self.fail('second writer')
                with self.assertRaisesRegex(ValueError, 'Interrupted'):
                    upgrade.active_slot()
                self.assertEqual(upgrade.active_slot(recovery=True), slot)
        with patch.object(upgrade.subprocess, 'run', side_effect=[
                SimpleNamespace(stdout=b'[]'), SimpleNamespace(stdout=self.args.version.encode())]):
            with self.assertRaisesRegex(ValueError, 'identity mismatch'):
                upgrade.probe(record)
        (slot / 'dune_hooks/extra.py').write_bytes(b'# inert')
        with self.assertRaisesRegex(ValueError, 'integrity'):
            upgrade.verify(record)

    def test_rollback_binding(self):
        tx = self.apply()['transaction']
        record = upgrade.read_pointer()
        with self.assertRaisesRegex(ValueError, 'Independent edit'):
            upgrade.change_pointer(None, record)
        with patch.object(upgrade, 'status', return_value={'pending': ['other']}):
            with self.assertRaisesRegex(ValueError, 'Different interrupted'):
                upgrade.run(SimpleNamespace(rollback=tx, status=False, check=False, version=None,
                                            pin=None, manifest=None, wheel=None, plan_id=None))
        upgrade.restore(tx)
        self.apply()
        with self.assertRaisesRegex(ValueError, 'Refusing reuse'):
            upgrade.restore(tx)

    def test_history_damage(self):
        first = self.apply()['transaction']
        old = upgrade.verify(upgrade.read_pointer())
        self.args = bundle(self.directory, '0.5.0')
        self.args.plan_id = upgrade.plan(self.args)[0]['planId']
        self.args.check = False
        second = self.apply()['transaction']
        shutil.rmtree(old)
        (upgrade.root() / 'transactions' / first / 'backup.json').write_bytes(b'broken')
        self.assertTrue(upgrade.status()['canContinue'])
        self.assertEqual(upgrade.probe(upgrade.read_pointer()), '0.5.0')
        with self.assertRaisesRegex(ValueError, 'Rollback target unavailable'):
            upgrade.restore(second)
        self.args = bundle(self.directory, '0.6.0')
        self.args.plan_id = upgrade.plan(self.args)[0]['planId']
        self.args.check = False
        third = self.apply()['transaction']
        upgrade.restore(third)
        (upgrade.root() / 'transactions' / third / 'backup.json').write_bytes(b'broken')
        self.assertTrue(upgrade.status()['canContinue'])

    def test_draft_faults(self):
        real = core.atomic_bytes
        for name in ('backup.json', 'phase.json'):
            for error in (OSError(28, 'full'), PermissionError(13, 'denied'), OSError(16, 'busy'), KeyboardInterrupt()):
                def fault(path, data):
                    if path.name == name:
                        raise error
                    real(path, data)
                with patch.object(core, 'atomic_bytes', fault), self.assertRaises(type(error)):
                    self.apply()
                self.assertTrue(upgrade.status()['canContinue'])
                self.assertIsNone(upgrade.read_pointer())
        self.assertEqual(self.apply()['phase'], 'verified')


    def test_all_write_errors(self):
        # Run the same fault injector as the real executable. Keep probes local
        # here to exercise every file/phase without spawning a VM per probe.
        import cli_fault
        from contextlib import ExitStack
        saved = self.directory / 'before'
        root = upgrade.root()
        trace = self.directory / 'fault-trace'
        operations = [(core, 'atomic_bytes')] + [(os, name) for name in
                                                ('mkdir', 'rename', 'replace', 'unlink', 'fsync')]

        def checked(record):
            upgrade.verify(record)
            return record['version'] if record else core.VERSION

        def exercise(action, versions):
            if saved.exists():
                shutil.rmtree(saved)
            if root.exists():
                shutil.copytree(root, saved)
            for mode in ('28', '13', '16', 'int'):
                for n in range(1, 150):
                    if root.exists():
                        shutil.rmtree(root)
                    if saved.exists():
                        shutil.copytree(saved, root)
                    trace.write_bytes(b'')
                    try:
                        with ExitStack() as stack:
                            for obj, key in operations:
                                stack.enter_context(patch.object(obj, key, getattr(obj, key)))
                            stack.enter_context(patch.dict(os.environ, DUNE_TEST_STEP=str(n),
                                                          DUNE_TEST_TRACE=str(trace), DUNE_TEST_FAULT=mode))
                            cli_fault.arm()
                            value = action()
                    except (ValueError, OSError, KeyboardInterrupt) as exc:
                        if mode == 'int':
                            self.assertIsInstance(exc, KeyboardInterrupt)
                        else:
                            self.assertIn('injected', str(exc))
                    else:
                        steps = trace.read_text(encoding='utf8').splitlines()
                        if len(steps) >= n:
                            # pathlib accepts a failed mkdir(exist_ok=True) for an existing directory.
                            self.assertEqual(steps[n-1], 'mkdir')
                            self.assertEqual(checked(upgrade.read_pointer()), value.get('version', self.args.version))
                            continue
                        self.assertEqual(n - 1, len(steps))
                        self.assertGreater(n, 6)
                        break
                    self.assertIn(checked(upgrade.read_pointer()), versions)
                    status = upgrade.status()
                    self.assertFalse(status['writer'])
                    self.assertFalse(status['manualReview'])
                    for tx in status['pending']:
                        upgrade.restore(tx)
                    self.assertIn(checked(upgrade.read_pointer()), versions)
                    self.assertTrue(upgrade.status()['canContinue'])
                else:
                    self.fail('unbounded write sequence')
            return value

        with patch.object(upgrade, 'probe', checked):
            exercise(self.apply, (core.VERSION, self.args.version))
            self.args = bundle(self.directory, '0.5.0')
            self.args.plan_id = upgrade.plan(self.args)[0]['planId']
            self.args.check = False
            versions = ('0.4.0-rc.1', '0.5.0')
            switched = exercise(self.apply, versions)
            exercise(lambda: upgrade.restore(switched['transaction']), versions)

    def test_readers_and_writer(self):
        self.apply()
        with upgrade.writer_lock(inspect=True):
            self.assertFalse(upgrade.status()['writer'])
        with upgrade.writer_lock():
            self.assertTrue(upgrade.status()['writer'])

    def test_closed_history_phase(self):
        first = self.apply()['transaction']
        self.args = bundle(self.directory, '0.5.0')
        self.args.plan_id = upgrade.plan(self.args)[0]['planId']
        self.args.check = False
        second = self.apply()['transaction']
        old = upgrade.root() / 'transactions' / first
        (old / 'phase.json').unlink()
        self.assertTrue(upgrade.status()['canContinue'])
        self.assertEqual(upgrade.probe(upgrade.read_pointer()), '0.5.0')
        (old / 'phase.json').write_bytes(b'invalid')
        self.assertTrue(upgrade.status()['canContinue'])
        upgrade.restore(second)
        (upgrade.root() / 'transactions' / second / 'phase.json').unlink()
        self.assertTrue(upgrade.status()['canContinue'])
        with self.assertRaisesRegex(ValueError, 'phase'):
            upgrade.restore(second)

    def test_effective_probe(self):
        self.apply()
        record = upgrade.read_pointer()
        real = subprocess.run

        def wrong_version(cmd, **kwargs):
            if cmd[-1] == '--version':
                return SimpleNamespace(stdout=b'0.0.1\n')
            return real(cmd, **kwargs)

        with patch.object(upgrade.subprocess, 'run', wrong_version):
            with self.assertRaisesRegex(ValueError, 'Effective version mismatch'):
                upgrade.probe(record)


class Installed(Dune):
    def setUp(self):
        super().setUp()
        isolated = patch.dict(os.environ)
        isolated.start()
        self.addCleanup(isolated.stop)
        os.environ.pop('PYTHONPATH', None)

    def install_entry(self):
        # Build the bootstrap from this checkout, including a mutant when under test.
        venv = self.directory / 'dedicated'
        subprocess.run([sys.executable, '-I', '-m', 'venv', venv], check=True, capture_output=True, timeout=90)
        binary = venv / ('Scripts' if os.name == 'nt' else 'bin')
        python = binary / ('python.exe' if os.name == 'nt' else 'python')
        dune = binary / ('dune.exe' if os.name == 'nt' else 'dune')
        pep = core.VERSION.replace('-rc.', 'rc')
        stem = 'dune_agent_hooks-' + pep
        wheel = self.directory / (stem + '-py3-none-any.whl')
        prefix = stem + '.dist-info/'
        base = bundle(self.directory, core.VERSION)
        base.wheel.rename(wheel)
        with zipfile.ZipFile(wheel, 'a') as archive:
            archive.writestr(prefix + 'entry_points.txt', '[console_scripts]\ndune = dune_hooks.cli:main\n')
            archive.writestr(prefix + 'RECORD', ''.join(n + ',,\n' for n in archive.namelist()) + prefix + 'RECORD,,\n')
        subprocess.run([python, '-I', '-m', 'pip', '--isolated', 'install', '--no-index', '--no-deps', wheel],
                       capture_output=True, check=True, timeout=60)

        return dune

    def test_uat_cycle(self):
        dune = self.install_entry()
        home = ['--home', self.home]
        scope = ['--agent', 'codex', '--global', '--agent-home', self.codex, *home]
        def run(*args):
            proc = subprocess.run([dune, *args], capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)

        a = bundle(self.directory)
        flags = ['upgrade', '--version', a.version, '--manifest', a.manifest, '--pin', a.pin, '--wheel', a.wheel]
        base = core.digest(Path(core.__file__).read_bytes())
        target = core.read_json(a.manifest)['core']
        run('install', *scope)
        manifest = self.home / 'installation.json'
        originals = {p: core.digest(p.read_bytes()) for p in
                     (manifest, self.codex / 'hooks.json', Path(core.read_json(manifest)['agents']['codex']['core']))}
        self.assertFalse(run('update', *scope)['changed'])

        stages = []

        def stage(label, version, sha):
            inventory = run('inventory', *home)
            running = inventory['cli']['running']
            pinned = Path(core.read_json(self.home / 'installation.json')['agents']['codex']['core'])
            self.assertEqual(core.digest(pinned.read_bytes()), sha)
            self.assertEqual(running['version'], version)
            self.assertEqual(running['coreSha256'], base if version == core.VERSION else target)
            plans = [run('update', '--check', *s) for s in (scope, ['--all', *home])]
            for plan in plans:
                self.assertTrue(plan['planComplete'], plan['issues'])
                self.assertEqual(plan['availableCore'], running['coreSha256'])
                self.assertEqual(plan['scopes'][0]['decision'], 'UPDATE' if running['coreSha256'] != sha else 'NO_CHANGE')
            if os.environ.get('DUNE_UAT_TRACE'):
                print(json.dumps([label, running, sha, inventory['issues'], plans[0]['summary'], plans[1]['summary']]))
            stages.append((label, version, sha, inventory, running))
            return plans[0]

        stage('base', core.VERSION, base)
        tx = run(*flags, '--plan-id', run(*flags, '--check')['planId'])['transaction']
        plan = stage('CLI upgraded', a.version, base)
        active, = run('upgrade', '--status')['transactions']
        self.assertTrue(active['canRollback'])
        self.assertIn(tx, active['rollback'])
        from n02_process import paused
        with paused(dune, 'writer'):
            self.assertIn('agents', run('diagnose', '--all', *home))
            locked, = run('upgrade', '--status')['transactions']
            self.assertFalse(locked['canRollback'])
            self.assertIsNone(locked['rollback'])
        # A synthetic argv[0] under python -c is not the installed launcher.
        python = dune.with_name('python.exe' if os.name == 'nt' else 'python')
        code = 'import sys; from dune_hooks import cli; sys.argv.pop(0); sys.exit(cli.main())'
        other = subprocess.run([python, '-I', '-c', code, dune, 'inventory', *home],
                               capture_output=True, text=True, timeout=30)
        self.assertEqual(other.returncode, 0, other.stderr)
        unknown = json.loads(other.stdout)['cli']['running']
        self.assertIsNone(unknown['launcher'])
        self.assertNotIn('bootstrapDistribution', unknown)
        self.assertNotEqual(unknown['distribution']['kind'], 'managed-slot')
        result = run('update', *scope, '--plan-id', plan['planId'])
        self.assertIn('Close all codex sessions', result['rollbackPrecaution'])
        self.assertIn(base, result['rollbackPrecaution'])
        self.assertIn(target, result['rollbackPrecaution'])
        for f in plan['files']:
            self.assertEqual(core.fingerprint(core.snapshot(Path(f['path']))), f['after'])
        stage('hooks upgraded', a.version, target)
        run('restore', *scope, '--backup', result['backup'])
        stage('hooks restored', a.version, base)
        run('upgrade', '--rollback', tx)
        stage('CLI restored', core.VERSION, base)
        self.assertEqual(originals, {p: core.digest(p.read_bytes()) for p in originals})
        self.assertFalse(run('recovery', '--backup', result['backup'], *home)['manualReview'])
        record, = run('upgrade', '--status')['transactions']
        self.assertEqual(record['phase'], 'restored')
        self.assertFalse(record['canRollback'])
        self.assertIsNone(record['rollback'])
        for label, version, sha, inventory, running in stages:
            with self.subTest(stage=label, check='inventory'):
                self.assertEqual(inventory['issues'], [])
                self.assertEqual({r['sha256'] for r in inventory['releases'] if r['references']}, {sha})
                expected = {base, target} if label == 'hooks upgraded' else {base}
                self.assertEqual({r['sha256'] for r in inventory['releases']}, expected)
            if version == a.version:
                with self.subTest(stage=label, check='launcher'):
                    self.assertEqual(Path(running['launcher']), dune)
                with self.subTest(stage=label, check='identity'):
                    self.assertEqual(running['distribution']['kind'], 'managed-slot')
                    self.assertEqual(running['distribution']['version'], version)
                    self.assertEqual(running['bootstrapDistribution']['kind'], 'pip')
                    self.assertEqual(running['bootstrapDistribution']['version'], core.VERSION.replace('-rc.', 'rc'))
            else:
                self.assertEqual(running['distribution']['kind'], 'pip')

    def test_real_entry(self):
        dune = self.install_entry()

        def invoke(*args):
            proc = subprocess.run([dune, *args], capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout.strip()

        self.assertEqual(invoke('--version'), core.VERSION)
        a = bundle(self.directory)
        flags = ['upgrade', '--version', a.version, '--manifest', a.manifest, '--pin', a.pin, '--wheel', a.wheel]
        plan = json.loads(invoke(*flags, '--check'))
        result = json.loads(invoke(*flags, '--plan-id', plan['planId']))
        self.assertEqual(invoke('--version'), a.version)
        scope = ['--agent', 'codex', '--global', '--agent-home', self.codex, '--home', self.home]
        backup = json.loads(invoke('install', *scope))['backup']
        phase = dune.parent.parent / '.dune-cli/transactions' / result['transaction'] / 'phase.json'
        core.save(phase, 'switched')
        self.assertEqual(invoke('--version'), a.version)
        self.assertIn('agents', json.loads(invoke('diagnose', '--all', '--home', self.home)))
        self.assertEqual(json.loads(invoke('recovery', '--home', self.home, '--backup', backup))['phase'], 'complete')
        invoke('restore', *scope, '--backup', backup)
        self.assertFalse((self.codex / 'hooks.json').exists())
        fake = self.directory / dune.name
        marker = self.directory / 'executed'
        fake.write_text('#!/bin/sh\ntouch "' + str(marker) + '"\n', encoding='utf8')
        fake.chmod(0o755)
        before = fake.read_bytes()
        with patch.dict(os.environ, PATH=str(self.directory) + os.pathsep + os.environ['PATH']):
            proc = subprocess.run([dune, 'upgrade', '--rollback', result['transaction']],
                                  capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('Shadowed PATH', proc.stderr)
        self.assertEqual(fake.read_bytes(), before)
        self.assertFalse(marker.exists())
        self.assertEqual(invoke('--version'), core.VERSION)

    def arm_faults(self, env):
        site = (env / 'Lib' if os.name == 'nt' else env / 'lib' / ('python%d.%d' % sys.version_info[:2])) / 'site-packages'
        shutil.copyfile(Path(__file__).with_name('cli_fault.py'), site / 'cli_fault.py')
        (site / 'controlled.pth').write_bytes(b'import cli_fault\n')

    def test_first_pending(self):
        from n02_process import invoke, paused, planned, success
        dune = self.install_entry()
        env = dune.parent.parent
        state = env / '.dune-cli'
        scope = ['--agent', 'codex', '--global', '--agent-home', self.codex, '--home', self.home]
        backup = json.loads(success(dune, 'install', *scope))['backup']
        self.assertFalse(state.exists())
        with paused(dune, 'writer'):
            self.assertTrue(json.loads(success(dune, 'upgrade', '--status'))['writer'])
            self.assertEqual(success(dune, '--version'), core.VERSION)
            self.assertIn('agents', json.loads(success(dune, 'diagnose', '--all', '--home', self.home)))
            self.assertEqual(json.loads(success(dune, 'recovery', '--home', self.home,
                                                '--backup', backup))['phase'], 'complete')
            restore = invoke(dune, 'restore', *scope, '--backup', backup)
            self.assertEqual(restore.returncode, 1)
            self.assertIn('writer busy', restore.stderr)
            self.assertTrue((self.codex / 'hooks.json').exists())

        self.arm_faults(env)
        flags = planned(dune, bundle(self.directory))
        trace = self.directory / 'trace'
        killed = invoke(dune, *flags, env=dict(os.environ, DUNE_TEST_STEP='0',
                        DUNE_TEST_TRACE=str(trace), DUNE_TEST_FAULT='kill'))
        self.assertEqual(killed.returncode, 77 if os.name == 'nt' else -9, killed.stderr)
        self.assertEqual(trace.read_text(encoding='utf8').splitlines()[-1], 'atomic_bytes:active.json')
        self.assertFalse((state / 'active.json').exists())
        report = json.loads(success(dune, 'upgrade', '--status'))
        self.assertFalse(report['writer'])
        self.assertFalse(report['canContinue'])
        tx, = report['pending']
        self.assertEqual(success(dune, '--version'), core.VERSION)
        dest = self.directory / 'fresh'
        fresh = ['--agent', 'codex', '--global', '--agent-home', dest / 'codex', '--home', dest / 'home']
        for command in (['update', '--check'], ['install']):
            result = invoke(dune, *command, *fresh)
            self.assertEqual(result.returncode, 1, command)
            self.assertIn('Interrupted or concurrent', result.stderr)
            self.assertFalse(dest.exists())
        success(dune, 'restore', *scope, '--backup', backup)
        self.assertFalse((self.codex / 'hooks.json').exists())
        success(dune, 'upgrade', '--rollback', tx)
        self.assertTrue(json.loads(success(dune, 'upgrade', '--status'))['canContinue'])
        success(dune, 'install', *fresh)
        success(dune, *flags)
        self.assertEqual(success(dune, '--version'), '0.4.0-rc.1')

    def test_interleavings(self):
        from n02_process import actor, invoke, paused, planned, success
        dune = self.install_entry()
        state = dune.parent.parent / '.dune-cli'

        def scope(name):
            dest = self.directory / name
            return ['--agent', 'codex', '--global', '--agent-home', dest / 'codex', '--home', dest / 'home']

        def excluded(name):
            with paused(dune, 'writer'):
                for args in (['update', '--check'], ['install']):
                    result = invoke(dune, *args, *scope(name))
                    self.assertEqual(result.returncode, 1)
                    self.assertIn('writer busy', result.stderr)
                    self.assertFalse((self.directory / name).exists())

        # Run before any writer creates writer.guard. Only the venv anchor
        # can serialize the first install against the first upgrade.
        a = bundle(self.directory)
        flags = planned(dune, a)
        self.assertFalse(state.exists())
        with paused(dune, 'dispatch', 'install', *scope('bootstrap')):
            self.assertFalse(state.exists())
            self.assertFalse((self.directory / 'bootstrap').exists())
            attempt = invoke(dune, *flags)
            self.assertEqual(attempt.returncode, 1, 'first upgrade during bootstrap dispatch')
            self.assertIn('CLI writer busy', attempt.stderr)
            self.assertFalse((state / 'active.json').exists())
        installed = list((self.directory / 'bootstrap').rglob('core.py'))
        self.assertEqual([core.digest(p.read_bytes()) for p in installed],
                         [core.digest(Path(core.__file__).read_bytes())])
        self.assertEqual(success(dune, '--version'), core.VERSION)
        excluded('first')
        tx = json.loads(success(dune, *flags))['transaction']
        excluded('active')
        pointer = (state / 'active.json').read_bytes()
        slot = state / 'slots' / json.loads(pointer)['slot']
        expected = json.loads(a.manifest.read_bytes())['core']
        rollback = ['upgrade', '--rollback', tx]
        for case in ('A', 'B', 'C', 'child'):
            mode = ['child', slot] if case == 'child' else ['select']
            with paused(dune, *mode, 'install', *scope(case)):
                self.assertFalse((self.directory / case).exists())
                if case == 'A':
                    attempt = subprocess.run(actor(dune, 'writer'), input='resume\n',
                                             capture_output=True, text=True, timeout=30)
                    self.assertEqual(attempt.returncode, 19, case)
                    self.assertIn('CLI writer busy', attempt.stderr)
                elif case in ('B', 'child'):
                    attempt = invoke(dune, *rollback)
                    self.assertEqual(attempt.returncode, 1, case)
                    self.assertIn('CLI writer busy', attempt.stderr)
                else:
                    # Shared readers can enter while the first operation waits.
                    success(dune, 'update', '--check', *scope('parallel'))
            self.assertEqual((state / 'active.json').read_bytes(), pointer)
            self.assertEqual(success(dune, '--version'), a.version)
            installed = list((self.directory / case).rglob('core.py'))
            self.assertEqual([core.digest(p.read_bytes()) for p in installed], [expected])
        success(dune, *rollback)
        self.assertEqual(success(dune, '--version'), core.VERSION)
        # A parent killed before its child acquires the lock may leave a stale request.
        stale = subprocess.run(actor(dune, 'stale', slot, 'install', *scope('stale')),
                               capture_output=True, text=True, timeout=45)
        self.assertEqual(stale.returncode, 1)
        self.assertIn('selection changed', stale.stderr)
        self.assertFalse((self.directory / 'stale').exists())

    def test_kill_at_every_publication(self):
        dune = self.install_entry()
        env = dune.parent.parent
        self.arm_faults(env)
        state = env / '.dune-cli'

        def call(*args):
            proc = subprocess.run([dune, *args], capture_output=True, text=True, timeout=45)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout.strip()

        def upgrade_to(version):
            a = bundle(self.directory, version, lifetime=1800)
            flags = ['upgrade', '--version', version, '--manifest', a.manifest,
                     '--pin', a.pin, '--wheel', a.wheel]
            return [*flags, '--plan-id', json.loads(call(*flags, '--check'))['planId']]

        call(*upgrade_to('0.4.0'))
        saved = self.directory / 'saved'
        shutil.copytree(state, saved)
        flags = upgrade_to('0.5.0')
        trace = self.directory / 'trace'
        seen = set()
        deadline = time.monotonic() + 1500
        for n in range(1, 130):
            self.assertLess(time.monotonic(), deadline, 'fault campaign exceeded 25 minutes')
            shutil.rmtree(state)
            shutil.copytree(saved, state)
            trace.write_bytes(b'')
            proc = subprocess.run([dune, *flags], env=dict(os.environ, DUNE_TEST_STEP=str(n),
                                  DUNE_TEST_TRACE=str(trace), DUNE_TEST_FAULT='kill'),
                                  capture_output=True, timeout=45)
            steps = trace.read_text(encoding='utf8').splitlines()
            if proc.returncode == 0:
                self.assertEqual(n - 1, len(steps))
                break
            self.assertEqual(proc.returncode, 77 if os.name == 'nt' else -9, proc.stderr)
            self.assertEqual(len(steps), n)
            seen.add(steps[-1])
            status = json.loads(call('upgrade', '--status'))
            self.assertFalse(status['writer'])
            self.assertIn(call('--version'), ('0.4.0', '0.5.0'))
            for tx in status['pending']:
                call('upgrade', '--rollback', tx)
            self.assertEqual(call('--version'), '0.4.0')
            self.assertTrue(json.loads(call('upgrade', '--status'))['canContinue'])
        else:
            self.fail('unbounded write sequence')
        self.assertTrue({'rename', 'atomic_bytes:backup.json', 'atomic_bytes:active.json',
                         'atomic_bytes:phase.json:verified'} <= seen, seen)
