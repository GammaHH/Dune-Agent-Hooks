"""Synthetic UAT-00 topology. No live host, trust, approval, checker or package service."""
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import platform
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


def bundle(folder, target='0.4.0-rc.1'):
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
        archive.writestr(prefix + 'METADATA', f'Name: dune-agent-hooks\nVersion: {pep}\nRequires-Python: >=3.11\n')
        archive.writestr(prefix + 'WHEEL', 'Root-Is-Purelib: true\nTag: py3-none-any\n')
    manifest = folder / 'release.json'
    core.save(manifest, {'format': 1, 'platform': sys.platform, 'machine': platform.machine(),
                         'python': list(sys.version_info[:2]), 'expires': int(time.time()) + 300, 'revoked': False,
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
                with self.assertRaisesRegex(ValueError, 'Shadowed'):
                    upgrade.check_launcher()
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
