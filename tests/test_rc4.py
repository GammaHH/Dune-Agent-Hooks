"""rc.4 runs actual isolated registrations. No model, host profile or live approval."""
import json
import shlex
import subprocess
import unittest
import sys
import shutil
from pathlib import Path
from unittest.mock import patch

from support import Fixture, CORE, released
from test_dune_cli import Dune, cli


class Receipts(Fixture):
    def setUp(self):
        super().setUp()
        self.receipts = self.home.with_name(self.home.name + '-receipts')
        self.backup = Path(self.install()['backup'])
        self.entries = CORE.read_json(self.home / 'installation.json')['agents']

    def invoke(self, agent, payload, receipt=True):
        handler = self.entries[agent]['handler']
        args = shlex.split(handler['command']) if agent == 'codex' else [handler['command'], *handler['args']]
        previous = set(self.receipts.glob('*.json'))
        data = json.dumps(payload).encode()
        p = subprocess.run(args, input=data, capture_output=True, timeout=20)
        self.assertEqual(p.returncode, 0, p.stderr)
        value = json.loads(p.stdout)
        added = set(self.receipts.glob('*.json')) - previous
        if not receipt:
            self.assertFalse(added)
            return value, p.stderr
        self.assertEqual(len(added), 1, p.stderr)
        file = added.pop()
        item = CORE.read_json(file)
        self.assertEqual(item['invocation'], file.stem)
        self.assertEqual(item['coreSha256'], Path(self.entries[agent]['core']).parent.name)
        self.assertEqual(item['agent'], agent)
        self.assertEqual(item['inputSha256'], CORE.digest(data))
        self.assertEqual(item['responseSha256'], CORE.digest(p.stdout))
        self.assertLessEqual(item['startedAt'], item['finishedAt'])
        self.assertNotIn('private text', file.read_text(encoding='utf8'))
        return value, item

    def test_distinguish_pass_and_skip(self):
        self.write_checker("print('{}')")
        self.approve_both()
        plain = self.directory / 'plain'
        plain.mkdir()
        self.git('init', root=plain)
        for agent in CORE.AGENTS:
            for event in CORE.EVENTS:
                payload = self.payload(hook_event_name=event, session_id='s', turn_id='t', prompt='private text')
                ok, passed = self.invoke(agent, payload)
                empty, skipped = self.invoke(agent, dict(payload, cwd=str(plain)))
                self.assertEqual((ok, empty), ({}, {}))
                self.assertEqual((passed['decision'], skipped['decision']), ('PASS', 'SKIP_NOT_APPLICABLE'))
                self.assertTrue(passed['checkerExecuted'])
                self.assertEqual(passed['proofSha256'], CORE.digest(CORE.encode(CORE.adapter(self.repo)[3])))
                self.assertNotIn('proofSha256', skipped)
                self.assertEqual(passed['root'], str(self.repo))
                self.assertEqual(passed['host'], dict(session_id='s', turn_id='t', hook_event_name=event))
        self.assertEqual(len(list(self.receipts.glob('*.json'))), 8)

    def test_terminal_and_incomplete(self):
        self.write_checker('import json\nprint(json.dumps({"decision":"block","reason":"雪 private text"}))')
        self.approve_both()
        for agent in CORE.AGENTS:
            for active, decision in [(False, 'REMEDIATE'), (True, 'STOP')]:
                value, item = self.invoke(agent, self.payload(stop_hook_active=active))
                self.assertEqual(item['decision'], decision)
                self.assertIn('雪', value['stopReason' if active else 'reason'])
        self.write_checker("print('{}')")
        for payload in [self.payload(), {}, None]:
            value, item = self.invoke('codex', payload)
            self.assertIs(value['continue'], False)
            self.assertEqual(item['decision'], 'INCOMPLETE')

    def test_storage_failure_never_grants_pass(self):
        self.receipts.write_text('occupied', encoding='utf8')
        value, err = self.invoke('codex', self.payload(), receipt=False)
        self.assertEqual(value['decision'], 'block')
        self.assertIn(b'evidence incomplete', err)
        self.assertEqual(self.receipts.read_bytes(), b'occupied')

    @unittest.skipUnless(sys.platform == 'win32', 'Windows command registration')
    def test_powershell_registration_and_recovery(self):
        handler = self.entries['codex']['handler']
        args = [shutil.which('pwsh.exe'), '-NoProfile', '-NonInteractive', '-Command', handler['commandWindows']]
        for rollback in (False, True):
            if rollback:
                CORE.restore(self.backup, self.home, self.codex, self.claude)
            p = subprocess.run(args, input=json.dumps(self.payload()).encode(), capture_output=True, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr)
            answer = json.loads(p.stdout)
            if rollback:
                self.assertIs(answer['continue'], False)
            else:
                self.assertEqual(answer['decision'], 'block')

    def test_cached_handler_after_rollback(self):
        CORE.restore(self.backup, self.home, self.codex, self.claude)
        path = Path(self.entries['codex']['core'])
        self.assertFalse(path.exists())
        for agent in CORE.AGENTS:
            value, _ = self.invoke(agent, self.payload(), receipt=False)
            self.assertIs(value['continue'], False)
            self.assertIn('Core missing', value['stopReason'])
        path.write_text("print('{}')", encoding='utf8')
        value, _ = self.invoke('codex', self.payload(), receipt=False)
        self.assertIs(value['continue'], False)


class Manifest(Dune):
    def test_promote_and_restore_legacy(self):
        core = cli.core
        core.install(self.home, 'install', self.codex)
        file = self.home / 'installation.json'
        state = core.read_json(file)
        self.assertEqual(state['schemaVersion'], 2)
        state['schemaVersion'] = 1
        core.save(file, state)
        prior = file.read_bytes()
        backup = Path(core.install(self.home, 'update', self.codex)['backup'])
        self.assertEqual(core.read_json(file)['schemaVersion'], 2)
        self.assertFalse(core.install(self.home, 'update', self.codex)['changed'])
        core.restore(backup, self.home, self.codex)
        self.assertEqual(file.read_bytes(), prior)
        for invalid in [True, 1.0, '2', 3]:
            core.save(file, dict(state, schemaVersion=invalid))
            with self.assertRaisesRegex(ValueError, 'manifest'):
                core.install(self.home, 'install', None, self.claude)
            self.assertFalse((self.claude / 'settings.json').exists())

    def test_legacy_command_downgrade_warning(self):
        core = cli.core
        old = released('0.3.0-rc.3', Path(core.__file__).read_bytes())
        with patch.object(Path, 'read_bytes', autospec=True, side_effect=self.reader(old)):
            core.install(self.home, 'install', self.codex)
        state = core.read_json(self.home / 'installation.json')
        entry = state['agents']['codex']
        path = Path(entry['path'])
        target = Path(entry['core'])
        legacy = core.pinned_handler(target, self.home, self.codex, 'codex', target.parent.name,
                                     sys.executable, legacy_command=True)
        entry['handler'] = legacy
        core.save(path, {'hooks': {e: [{'hooks': [legacy]}] for e in core.EVENTS}})
        core.save(self.home / 'installation.json', dict(state, schemaVersion=1))
        report = json.loads(self.ok('diagnose', '--all'))
        detail = report['agents']['codex']
        self.assertTrue(detail['bindingValid'])
        self.assertEqual(detail['nativeTrustStatus'], 'unverified')
        self.assertIn('Possible downgrade', str(report['installationIssues']))
        self.assertIn('Legacy schema 1', str(report['installationIssues']))
        core.install(self.home, 'update', self.codex)
        self.assertEqual(json.loads(self.ok('diagnose', '--all'))['installationIssues'], [])

    @staticmethod
    def reader(old):
        orig = Path.read_bytes
        return lambda p: old if p == Path(cli.core.__file__) else orig(p)
