"""Diagnostic boundaries. All Git servers are disposable local directories."""
import json
import os
import subprocess
from unittest.mock import patch

from test_dune_cli import Dune
from dune_hooks import cli, core, lifecycle


def snapshot(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, core.digest(p.read_bytes()) if p.is_file() else None)
            for p in root.rglob('*')}


class Diagnostics(Dune):
    def observe(self, root, *commands):
        trace = self.directory / 'git-trace.json'
        packets = self.directory / 'git-packets'
        before = snapshot(root)
        with patch.dict(os.environ, {'GIT_TRACE2_EVENT': trace.as_posix(), 'GIT_TRACE_PACKET': packets.as_posix()}):
            results = [self.dune(*args, '--project', root, tty=False) for args in commands]
        events = [json.loads(line) for line in trace.read_bytes().splitlines()]
        self.assertTrue(any(item['event'] == 'start' for item in events))
        children = [item['argv'] for item in events if item['event'] == 'child_start']
        self.assertEqual(children, [], 'read-only Git spawned a helper')
        self.assertFalse(packets.exists() and packets.stat().st_size, 'unexpected Git transport traffic')
        self.assertEqual(before, snapshot(root))
        return results

    def test_monitor_never_runs_during_diagnose_init_or_discovery(self):
        marker = self.repo / 'monitor-ran'
        monitor = self.repo / 'monitor.sh'
        monitor.write_bytes(b'#!/bin/sh\nprintf called > monitor-ran\nexit 1\n')
        monitor.chmod(0o755)
        self.git('config', 'core.fsmonitor', monitor.as_posix())
        self.git('ls-files')
        self.assertTrue(marker.is_file(), 'positive control must actually call the fixture monitor')
        marker.unlink()
        results = self.observe(self.repo, ('diagnose',), ('init',), ('policy', 'discover'))
        for code, out, err in results:
            self.assertEqual(code, 0, err)
            self.assertTrue(out)
        self.assertFalse(marker.exists())
        self.assertIs(json.loads(results[0][1])['deployment']['tracking']['tracked'], False)

    def test_promised_tree_is_not_downloaded(self):
        self.init()
        self.commit('policy')
        self.git('config', 'uploadpack.allowFilter', 'true')
        clone = self.directory / 'partial'
        self.git('clone', '--no-local', '--filter=tree:0', '--no-checkout', self.repo.as_uri(), str(clone))
        self.assertTrue(list((clone / '.git/objects/pack').glob('*.promisor')))
        result, = self.observe(clone, ('diagnose',))
        self.assertEqual(result[0], 0, result[2])
        report = json.loads(result[1])['deployment']
        self.assertIsNone(report['tracking']['policyHistoryAvailable'])
        self.assertTrue(any('unknown' in i for i in report['issues']))
        # The local source is reachable and actually has the tree.
        self.assertIn('.dune-hook.json', self.git('ls-tree', '--name-only', 'HEAD', root=clone))

    def test_batch_and_plumbing_share_the_read_only_environment(self):
        real = subprocess.run
        calls = []

        def observe(command, **options):
            calls.append(command)
            self.assertIn('core.fsmonitor=false', command)
            self.assertIn('--no-optional-locks', command)
            self.assertIn('log.showSignature=false', command)
            self.assertEqual(options['env']['GIT_NO_LAZY_FETCH'], '1')
            self.assertEqual(options['env']['GIT_ALLOW_PROTOCOL'], '')
            self.assertEqual(options['env']['GIT_TERMINAL_PROMPT'], '0')
            return real(command, **options)

        with patch.object(core.subprocess, 'run', observe):
            self.assertEqual(core.project_root(self.repo), self.repo)
            self.assertTrue(core.git_names(self.repo, 'ls-files'))
            self.assertEqual(lifecycle.git_batch(self.repo, ['HEAD'])[0][0], b'commit')
            cli.adapter_tracking(self.repo)
            cli.gitignore_update(self.repo)
        self.assertGreaterEqual(len(calls), 8)

    def test_git_failures_preserve_registration_path_and_adapter_diagnostics(self):
        self.init()
        self.ok('install', '--agent', 'claude', '--global', '--agent-home', self.claude)
        self.ok('install', '--agent', 'claude', '--project', self.repo)
        warnings = {'warnings': ['duplicate command'], 'installations': [], 'duplicates': True}
        for name, bad in [('index', b'corrupt index'), ('HEAD', b'9' * 40 + b'\n'), ('HEAD', b'broken\n')]:
            with self.subTest(metadata=name, bad=bad):
                path = self.repo / '.git' / name
                data = path.read_bytes()
                self.addCleanup(path.write_bytes, data)
                path.write_bytes(bad)
                with patch.object(cli, 'path_report', return_value=warnings):
                    code, out, err = self.dune('diagnose', '--project', self.repo)
                self.assertEqual((code, err), (0, ''))
                report = json.loads(out)
                self.assertTrue(report['agents']['claude']['definitionsIntact'])
                self.assertTrue(report['claudeProjects'][str(self.repo)]['definitionsIntact'])
                self.assertEqual(report['cli'], warnings)
                info = report['deployment']
                self.assertIn(info['tracking']['message'], info['issues'])
                self.assertIsNone(info['tracking']['tracked'])
                self.assertIsNone(info['tracking']['policyRollbackAvailable'])
                self.assertIn('unknown', info['tracking']['message'])
                self.assertEqual(path.read_bytes(), bad)
                path.write_bytes(data)

    def test_unrelated_programming_errors_are_not_tracking_failures(self):
        with patch.object(cli, 'adapter_tracking', side_effect=RuntimeError('unrelated')):
            with self.assertRaisesRegex(RuntimeError, 'unrelated'):
                cli.deployment(self.home, self.repo)
