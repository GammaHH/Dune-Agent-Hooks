"""Development lab tests: no vendor runtimes, live homes or real project inputs."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('native_lab', ROOT / 'tools/native_acceptance_lab.py')
LAB = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LAB)


class NativeLab(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='dune-lab-test-')
        self.addCleanup(temporary.cleanup)
        self.parent = Path(temporary.name).resolve()
        self.directory = self.parent / "lab 雪 ' $DUNE ; & `"

    def test_prepare_binds_core_and_both_agents_without_native_trust(self):
        result = LAB.prepare(self.directory)
        self.assertEqual(result['nativeLifecycle'], 'unverified')
        self.assertTrue(result['pinnedInputsIntact'])
        self.assertTrue(result['duneApprovalRequired'])
        self.assertEqual(result['settingsChangedSincePreparation'], [])
        self.assertTrue(all(v['definitionsIntact'] for v in result['definitions'].values()))
        for name in ['codex/config.toml', 'common/approvals.json']:
            self.assertFalse((self.directory / name).exists())
        manifest = LAB.CORE.read_json(self.directory / 'lab.json')
        self.assertFalse(manifest['runtimeLaunchedByPreparer'])
        self.assertTrue(all(v is None for v in manifest['settingsBeforeInstall'].values()))
        self.assertEqual(manifest['coreSha256'], LAB.CORE.digest(Path(LAB.CORE.__file__).read_bytes()))
        self.assertNotIn('trusted_hash', (self.directory / 'codex/hooks.json').read_text(encoding='utf-8'))

    def test_existing_directory_and_missing_parent_rejected_without_writes(self):
        self.directory.mkdir()
        marker = self.directory / 'settings.json'
        marker.write_text('independent edits', encoding='utf-8')
        for path in [self.directory, self.parent / 'missing/child']:
            with self.assertRaises(ValueError):
                LAB.prepare(path)
        self.assertEqual(marker.read_text(encoding='utf-8'), 'independent edits')
        self.assertEqual(list(self.directory.iterdir()), [marker])

    def test_missing_git_and_failed_init_preserve_evidence(self):
        with patch.object(LAB.shutil, 'which', return_value=None), self.assertRaises(ValueError):
            LAB.prepare(self.directory)
        self.assertFalse(self.directory.exists())
        failed = subprocess.CompletedProcess(['git'], 4, 'fixture output', 'fixture error')
        with patch.object(LAB.subprocess, 'run', return_value=failed), self.assertRaises(ValueError):
            LAB.prepare(self.directory)
        value = LAB.CORE.read_json(self.directory / 'git-init.result.json')
        self.assertTrue(value['completed'])
        self.assertEqual(value['exitCode'], 4)
        self.assertIn('fixture error', (self.directory / 'git-init.stderr.log').read_text())

    def test_git_timeout_is_incomplete_and_not_retried(self):
        with patch.object(LAB.subprocess, 'run', side_effect=subprocess.TimeoutExpired('git', 15)) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                LAB.prepare(self.directory)
        self.assertEqual(run.call_count, 1)
        value = LAB.CORE.read_json(self.directory / 'git-init.result.json')
        self.assertFalse(value['completed'])
        self.assertIsNone(value['exitCode'])

    def test_changed_pinned_inputs_rejected(self):
        LAB.prepare(self.directory)
        manifest = LAB.CORE.read_json(self.directory / 'lab.json')
        for name in manifest['pinnedFiles']:
            path = self.directory / name
            original = path.read_bytes()
            try:
                path.write_bytes(original + b'\n# changed\n')
                with self.assertRaises(ValueError):
                    LAB.inspect(self.directory)
            finally:
                path.write_bytes(original)

    def test_manifest_path_escape_missing_pins_and_invalid_baseline_rejected(self):
        LAB.prepare(self.directory)
        path = self.directory / 'lab.json'
        original = path.read_bytes()
        for change in [{'core': '../outside.py'}, {'pinnedFiles': {}}, {'settingsAfterInstall': {}},
                       {'schemaVersion': True}, {'coreVersion': 'unknown'}]:
            value = json.loads(original)
            value.update(change)
            LAB.CORE.save(path, value)
            with self.assertRaises(ValueError):
                LAB.inspect(self.directory)
        path.write_bytes(original)
        self.assertTrue(LAB.inspect(self.directory)['pinnedInputsIntact'])

    def test_settings_changes_reported_and_never_repaired_or_trusted(self):
        LAB.prepare(self.directory)
        settings = self.directory / 'claude/settings.json'
        settings.write_bytes(settings.read_bytes() + b'\n')
        trust = self.directory / 'codex/config.toml'
        trust.write_text('# fixture independent user edit\n', encoding='utf-8')
        before = {p: p.read_bytes() for p in [settings, trust]}
        result = LAB.inspect(self.directory)
        self.assertEqual(set(result['settingsChangedSincePreparation']), {'claude/settings.json', 'codex/config.toml'})
        self.assertEqual(result['nativeLifecycle'], 'unverified')
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_manifest_cannot_claim_native_execution_or_forge_dune_approval(self):
        LAB.prepare(self.directory)
        path = self.directory / 'lab.json'
        value = LAB.CORE.read_json(path)
        value['nativeLifecycle'] = 'passed'
        LAB.CORE.save(path, value)
        LAB.CORE.save(self.directory / 'common/approvals.json', {'unrelated': {}})
        result = LAB.inspect(self.directory)
        self.assertEqual(result['nativeLifecycle'], 'unverified')
        self.assertTrue(result['duneApprovalRequired'])
        self.assertEqual(result['duneApprovals'], {'codex': False, 'claude': False})

    def test_fixture_checker_both_agents_and_invalid_verdict(self):
        LAB.prepare(self.directory)
        project = self.directory / 'project'
        for agent in ['codex', 'claude']:
            for verdict in ['block', 'allow', 'invalid']:
                LAB.CORE.save(project / 'verdict.json', verdict)
                result = subprocess.run([sys.executable, '-I', '-X', 'utf8', str(project / 'checker.py'), '--agent', agent],
                                        capture_output=True, text=True, encoding='utf-8', timeout=10)
                if verdict == 'invalid':
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('Fixture verdict must be allow or block', result.stderr)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    expected = 'block' if verdict == 'block' else None
                    self.assertEqual(json.loads(result.stdout).get('decision'), expected)
        self.assertEqual(LAB.inspect(self.directory)['nativeLifecycle'], 'unverified')

    def test_cli_prepare_inspect_and_rejection_json(self):
        for action, expected_exit in [('prepare', 0), ('inspect', 0), ('prepare', 1)]:
            result = subprocess.run([sys.executable, '-I', '-X', 'utf8', str(ROOT / 'tools/native_acceptance_lab.py'),
                                     action, '--directory', str(self.directory)],
                                    capture_output=True, text=True, encoding='utf-8', timeout=20)
            response = json.loads(result.stdout)
            self.assertEqual(response['nativeLifecycle'], 'unverified')
            self.assertEqual(result.returncode, expected_exit)
            if expected_exit:
                self.assertIn('error', response)
            if action == 'inspect':
                self.assertTrue(response['pinnedInputsIntact'])
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(LAB.main(['inspect', '--directory', str(self.parent / 'missing')]), 1)
        self.assertEqual(json.loads(output.getvalue())['nativeLifecycle'], 'unverified')
