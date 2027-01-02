"""Windows installer logic with a fake PATH store. The registry, real profile and real PATH are never touched."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from test_cli_update import bundle
from test_seed import ROOT
from dune_hooks import core

spec = importlib.util.spec_from_file_location('setup_dune', ROOT / 'tools/windows/setup_dune.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class Store:
    def __init__(self, text='', kind=2, system=''):
        self.text, self.kind, self.system = text, kind, system

    def read(self):
        return self.text, self.kind

    def write(self, text, kind):
        self.text, self.kind = text, kind

    def machine(self):
        return self.system


def installable(folder, version):
    """A wheel pip accepts, from the same inert bundle as the upgrade tests."""
    folder.mkdir(parents=True, exist_ok=True)
    made = bundle(folder, version)
    pep = version.replace('-rc.', 'rc')
    prefix = f'dune_agent_hooks-{pep}.dist-info/'
    wheel = folder / f'dune_agent_hooks-{pep}-py3-none-any.whl'
    made.wheel.replace(wheel)
    with zipfile.ZipFile(wheel, 'a') as archive:
        archive.writestr(prefix + 'entry_points.txt', '[console_scripts]\ndune = dune_hooks.cli:main\n')
        archive.writestr(prefix + 'RECORD', ''.join(n + ',,\n' for n in archive.namelist()) + prefix + 'RECORD,,\n')
    made.wheel = wheel
    meta = core.read_json(made.manifest)
    core.save(made.manifest, {**meta, 'size': wheel.stat().st_size, 'sha256': core.digest(wheel.read_bytes())})
    made.pin = core.digest(made.manifest.read_bytes())
    return made


class Folder(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='dune-setup-')
        self.addCleanup(temporary.cleanup)
        # A space and non-ASCII text, as in a real profile folder.
        self.base = Path(temporary.name).resolve() / '測試 user'
        self.app = self.base / 'Programs/Dune'
        self.profile = self.base / 'profile'
        self.profile.mkdir(parents=True)


class Registration(Folder):
    def test_path_is_appended_once_and_removed_exactly(self):
        target = self.app / 'bin'
        for text in ('', r'%USERPROFILE%\x;C:\Tools\\', 'C:\\a;;C:\\b;'):
            store = Store(text)
            self.assertTrue(setup.add_path(store, target))
            self.assertEqual(store.text.split(';')[-1], str(target))
            self.assertEqual(store.kind, 2)
            for variant in (str(target), str(target) + os.sep, '"' + str(target) + '"'):
                self.assertFalse(setup.add_path(Store(variant), target))
            setup.remove_path(store, target)
            self.assertEqual(store.text, text.rstrip(';'))
        store = Store('C:\\a;C:\\b')
        setup.remove_path(store, target)
        self.assertEqual(store.text, 'C:\\a;C:\\b')

    def test_other_commands_are_reported_in_order(self):
        for name in ('one', 'two'):
            (self.base / name).mkdir()
            (self.base / name / 'dune.exe').write_bytes(b'inert')
        store = Store(f'{self.app / "bin"};{self.base / "one"};{self.base / "missing"}', system=str(self.base / 'two'))
        self.assertEqual(setup.others(store, self.app / 'bin'),
                         [str(self.base / 'two/dune.exe'), str(self.base / 'one/dune.exe')])

    def test_versions_are_ordered(self):
        order = ['0.3.0-rc.4', '0.3.0-rc.10', '0.3.0', '0.10.0']
        self.assertEqual(sorted(reversed(order), key=setup.key), order)

    def tree(self):
        for name in ('0.5.0', '0.6.0'):
            (self.app / 'versions' / name / 'cli').mkdir(parents=True)
        (self.app / 'bin').mkdir()
        (self.app / 'bin/dune.exe').write_bytes(b'inert')
        setup.write(self.app / 'active.json', {'version': '0.6.0', 'directory': '0.6.0'})

    def remove(self, environment=None):
        return setup.uninstall(self.app, self.store, self.profile, environment or {})

    def test_uninstall_keeps_hook_interpreters(self):
        self.tree()
        self.store = Store('C:\\a;' + str(self.app / 'bin'))
        interpreter = str(self.app / 'versions/0.5.0/cli/Scripts/python.exe')
        for place, environment in [(self.profile / '.codex/hooks.json', {}), (self.base / 'other/hooks.json', {'CODEX_HOME': str(self.base / 'other')}),
                                   (self.profile / '.claude/settings.json', {})]:
            with self.subTest(place=place.name):
                core.save(place, {'hooks': {'Stop': [{'hooks': [{'command': f'"{interpreter.upper()}" -I core.py'}]}]}})
                result = self.remove(environment)
                self.assertEqual(result['remove'], [str(self.app / 'versions/0.6.0')])
                self.assertEqual(result['retained'], [str(self.app / 'versions/0.5.0')])
                place.unlink()
        self.assertIn('diagnose --all', (self.app / 'RETAINED.txt').read_text(encoding='utf-8'))
        self.assertEqual(self.store.text, 'C:\\a')
        self.assertFalse((self.app / 'bin/dune.exe').exists())
        self.assertEqual(len(self.remove()['remove']), 2)

    def test_uninstall_reads_registered_projects_and_fails_closed(self):
        self.tree()
        self.store = Store()
        project = self.base / 'project'
        core.save(self.profile / '.dune-hooks/installation.json', {'claudeProjects': {str(project): {}}})
        result = self.remove()
        self.assertEqual((result['remove'], len(result['retained'])), ([], 2))
        core.save(project / '.claude/settings.local.json', {'x': [(self.app / 'versions/0.6.0/cli/Scripts/python.exe').as_posix()]})
        self.assertEqual(self.remove()['retained'], [str(self.app / 'versions/0.6.0')])
        (project / '.claude/settings.local.json').write_text('{damaged')
        self.assertEqual(self.remove()['remove'], [])


@unittest.skipUnless(os.name == 'nt', 'Windows launcher, junction and file-in-use behaviour')
class Lifecycle(Folder):
    def setUp(self):
        super().setUp()
        self.store = Store('C:\\existing')
        isolated = patch.dict(os.environ, USERPROFILE=str(self.profile), HOME=str(self.profile), PATH=os.environ['SystemRoot'])
        isolated.start()
        self.addCleanup(isolated.stop)
        for name in ('CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'PYTHONPATH'):
            os.environ.pop(name, None)
        self.dune = self.app / 'bin/dune.exe'

    def payload(self, version, name=None):
        import _winapi
        folder = self.app / 'versions' / (name or version)
        folder.mkdir(parents=True)
        _winapi.CreateJunction(sys.base_prefix, str(folder / 'runtime'))
        self.addCleanup(lambda: (folder / 'runtime').exists() and os.rmdir(folder / 'runtime'))
        return installable(self.base / ('wheel-' + version), version)

    def setup(self, action, version=None, *, made=None, code=0, **options):
        flags = [action, '--app', str(self.app), '--result', str(self.base / 'result.txt')]
        if version:
            flags += ['--id', version]
        if made:
            flags += ['--version', version, '--wheel', str(made.wheel)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(Path, 'home', return_value=self.profile):
            self.assertEqual(setup.main(flags, self.store), code, out.getvalue())
        return json.loads(out.getvalue())

    def run_dune(self, *args, code=0, launcher=None):
        proc = subprocess.run([launcher or self.dune, *map(str, args)], capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(proc.returncode, code, proc.stderr)
        return proc.stdout.strip()

    def switch(self, made):
        flags = ['upgrade', '--version', made.version, '--manifest', made.manifest, '--pin', made.pin, '--wheel', made.wheel]
        plan = json.loads(self.run_dune(*flags, '--check'))
        self.assertEqual(Path(plan['launcher']['launcher']), self.dune)
        return json.loads(self.run_dune(*flags, '--plan-id', plan['planId']))['transaction']

    def test_install_upgrade_own_slots_and_uninstall(self):
        first = self.payload('0.5.0')
        report = self.setup('install', '0.5.0', made=first)
        self.assertEqual((report['environment'], report['activation'], report['pathAdded'], report['otherDune']),
                         ('created', 'ACTIVE', True, []))
        self.assertEqual(self.run_dune('--version'), '0.5.0')
        state = self.profile / '.dune-hooks'
        self.run_dune('install', '--agent', 'codex', '--global')
        hooks = self.profile / '.codex/hooks.json'
        deployed = {p: p.read_bytes() for p in (hooks, state / 'installation.json')}
        self.assertIn('0.5.0', hooks.read_text(encoding='utf-8'))

        # The managed slot moves ahead of the installer. An older installer must not take over.
        ahead = installable(self.base / 'wheel-ahead', '0.7.0')
        transaction = self.switch(ahead)
        self.assertEqual(self.run_dune('--version'), '0.7.0')
        again = self.setup('install', '0.5.0', made=first)
        self.assertEqual((again['environment'], again['activation'], again['pathAdded']), ('reused', 'ACTIVE', False))
        self.assertEqual(self.run_dune('--version'), '0.7.0')
        second = self.payload('0.6.0')
        kept = self.setup('install', '0.6.0', made=second)
        self.assertEqual(kept['activation'], 'KEPT_CURRENT')
        self.assertIn('newer', kept['reason'])
        self.assertEqual(self.run_dune('--version'), '0.7.0')

        # Rolling the slot back lets the same installer activate its version.
        self.run_dune('upgrade', '--rollback', transaction)
        self.assertEqual(self.setup('install', '0.6.0', made=second)['activation'], 'ACTIVE')
        self.assertEqual(self.run_dune('--version'), '0.6.0')
        self.assertEqual(json.loads(self.run_dune('upgrade', '--status'))['transactions'], [])
        self.assertEqual(deployed, {p: p.read_bytes() for p in deployed})
        self.assertEqual(self.setup('activate', '0.5.0')['previous'], '0.6.0')
        self.assertEqual(self.run_dune('--version'), '0.5.0')
        self.setup('activate', '0.6.0')

        result = self.setup('uninstall')
        self.assertEqual([Path(p).name for p in result['remove']], ['0.6.0'])
        self.assertEqual(self.store.text, 'C:\\existing')
        self.assertEqual(deployed, {p: p.read_bytes() for p in deployed})
        raw = (self.base / 'result.txt').read_bytes()
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        self.assertEqual(raw.decode('utf-8-sig'), result['remove'][0])
        retained = self.app / 'versions/0.5.0/cli/Scripts/dune.exe'
        self.assertEqual(self.run_dune('--version', launcher=retained), '0.5.0')
        # Once the hooks are removed with the retained command, nothing holds the runtime any more.
        self.run_dune('remove', '--agent', 'codex', '--global', launcher=retained)
        self.assertEqual([Path(p).name for p in self.setup('uninstall')['remove']], ['0.5.0', '0.6.0'])
        self.assertFalse((self.app / 'RETAINED.txt').exists())

    def test_interruptions(self):
        made = self.payload('0.5.0')
        # An interrupted preparation leaves no marker, so the next run starts over.
        with patch.object(setup, 'write', side_effect=OSError('simulated full disk')):
            self.assertIn('simulated', self.setup('install', '0.5.0', made=made, code=1)['error'])
        self.assertFalse(self.dune.exists())
        self.assertEqual(self.store.text, 'C:\\existing')
        self.setup('install', '0.5.0', made=made)
        newer = self.payload('0.6.0')
        # A launcher that does not start is withdrawn.
        real = setup.run

        def broken(*command, **options):
            if command[0] == self.dune and command[1:] == ('--version',) and setup.read(
                    self.app / 'versions/0.6.0/cli/dune-launcher.json'):
                return 1, '', 'simulated'
            return real(*command, **options)
        with patch.object(setup, 'run', broken):
            self.assertIn('restored', self.setup('install', '0.6.0', made=newer, code=1)['error'])
        self.assertEqual(self.run_dune('--version'), '0.5.0')
        # A pending CLI transaction or an active writer keeps the current version.
        prefix = self.app / 'versions/0.5.0/cli'
        lock = prefix / '.dune-cli/operation.lock'
        lock.parent.mkdir()
        lock.write_bytes(b'')
        self.assertIn('interrupted', self.setup('install', '0.6.0', made=newer).get('reason', ''))
        lock.unlink()
        with setup.writer(prefix):
            self.assertIn('interrupted', self.setup('install', '0.6.0', made=newer).get('reason', ''))
            self.assertIn('writing', self.setup('uninstall', code=1)['error'])
        self.assertTrue(self.dune.exists())
        self.assertEqual(self.setup('install', '0.6.0', made=newer)['activation'], 'ACTIVE')

    def test_replaces_a_running_launcher(self):
        self.setup('install', '0.5.0', made=self.payload('0.5.0'))
        newer = self.payload('0.6.0')
        with self.dune.open('rb'), subprocess.Popen([self.dune, '--version'], stdout=subprocess.PIPE) as running:
            running.stdout.read()
        import _winapi
        handle = _winapi.CreateFile(str(self.dune), _winapi.GENERIC_READ, 1 | 4, 0, 3, 0, 0)
        try:
            self.assertEqual(self.setup('install', '0.6.0', made=newer)['activation'], 'ACTIVE')
        finally:
            _winapi.CloseHandle(handle)
        self.assertEqual(self.run_dune('--version'), '0.6.0')

    def test_planted_launcher_record_is_not_trusted(self):
        from dune_hooks import upgrade
        prefix = self.base / 'venv'
        expected, copy = prefix / 'Scripts/dune.exe', self.base / 'bin/dune.exe'
        for path in (expected, copy):
            core.atomic_bytes(path, b'inert launcher')
        with patch.object(sys, 'prefix', str(prefix)):
            self.assertIsNone(upgrade.managed_launcher(expected))
            setup.write(prefix / 'dune-launcher.json', {'launcher': str(copy)})
            self.assertEqual(upgrade.managed_launcher(expected), copy)
            copy.write_bytes(b'inert launcheR')
            self.assertIsNone(upgrade.managed_launcher(expected))
            copy.unlink()
            self.assertIsNone(upgrade.managed_launcher(expected))


if __name__ == '__main__':
    unittest.main()
