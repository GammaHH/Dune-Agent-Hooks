"""Diagnostic boundaries. All Git servers are disposable local directories."""
import json
import os
from pathlib import Path
import sys
import subprocess
from unittest.mock import patch

from test_dune_cli import Dune
from dune_hooks import cli, core, lifecycle, proposals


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

    def test_git_selection_ignores_checkout_cwd_and_relative_entries(self):
        binary = 'git.exe' if os.name == 'nt' else 'git'
        nested = self.repo / 'subdir'
        cwd = self.directory / 'cwd'
        tools = self.directory / 'tools'
        for folder in (nested, cwd, tools, self.repo):
            folder.mkdir(exist_ok=True)
            fake = folder / binary
            fake.write_bytes(b'never executed')
            fake.chmod(0o755)
        unsafe = os.pathsep.join(['', '.', 'relative', str(cwd), str(self.repo), str(nested)])
        with patch.object(os, 'getcwd', return_value=str(cwd)), patch.object(subprocess, 'run') as called:
            with patch.dict(os.environ, {'PATH': unsafe}):
                with self.assertRaises(FileNotFoundError):
                    core.read_git(nested, 'rev-parse', '--show-toplevel')
                called.assert_not_called()
            with patch.dict(os.environ, {'PATH': unsafe + os.pathsep + str(tools)}):
                core.read_git(nested, 'rev-parse', '--show-toplevel')
                self.assertEqual(called.call_args.args[0][0], str((tools / binary).resolve()))
        with patch.dict(os.environ, {'PATH': str(self.repo)}):
            data = json.loads(self.ok('diagnose', '--project', nested))
            self.assertIsNone(data['deployment']['tracking']['tracked'])
            self.assertIn('No eligible Git', data['deployment']['tracking']['message'])

    def test_git_selection_checks_both_sides_of_a_directory_link(self):
        nested = self.repo / 'nested'
        nested.mkdir()
        alias = self.directory / 'alias'
        if os.name == 'nt':
            subprocess.run([os.environ['COMSPEC'], '/d', '/c', 'mklink', '/J', str(alias), str(nested)],
                           check=True, capture_output=True, timeout=15)
            self.addCleanup(alias.rmdir)
        else:
            alias.symlink_to(nested, target_is_directory=True)
            self.addCleanup(alias.unlink)
        self.assertEqual(alias.resolve(), nested)
        binary = 'git.exe' if os.name == 'nt' else 'git'
        outside = self.directory / 'trusted'
        inside = self.repo / 'tools'
        for folder in (inside, outside):
            folder.mkdir()
            fixture = folder / binary
            fixture.write_bytes(b'lookup only')
            fixture.chmod(0o755)
        search = os.pathsep.join([str(inside), str(outside)])
        with patch.object(subprocess, 'run') as run:
            for start in (nested, alias):
                with self.subTest(start=start):
                    self.assertEqual(core.trusted_git(start, search), str((outside / binary).resolve()))
                    with self.assertRaises(FileNotFoundError):
                        core.trusted_git(start, str(inside))
            run.assert_not_called()

    def test_outside_repository_stop_allows_git_in_a_child_directory(self):
        # This is an isolated installed Core. Make the only Git on the child's PATH
        # reachable through a subdirectory of a non-repository, as in a user profile.
        self.ok('install', '--agent', 'claude', '--global', '--agent-home', self.claude)
        entry = json.loads((self.home / 'installation.json').read_bytes())['agents']['claude']
        target = Path(entry['core'])
        cwd = self.directory / 'outside'
        cwd.mkdir()
        tools = cwd / 'bin'
        real = Path(core.trusted_git(self.repo))
        if os.name == 'nt':
            subprocess.run([os.environ['COMSPEC'], '/d', '/c', 'mklink', '/J', str(tools), str(real.parent)],
                           capture_output=True, check=True, timeout=15)
            self.addCleanup(tools.rmdir)
        else:
            tools.symlink_to(real.parent, target_is_directory=True)
            self.addCleanup(tools.unlink)
        for event in ('Stop', 'SubagentStop'):
            with self.subTest(event=event):
                result = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(target), 'run',
                                         '--home', str(self.home), '--agent', 'claude', '--core-sha', target.parent.name],
                                        input=json.dumps({'cwd': str(cwd), 'hook_event_name': event}).encode(),
                                        cwd=cwd, env={**os.environ, 'PATH': str(tools)}, capture_output=True, timeout=30)
                self.assertEqual((result.returncode, result.stderr), (0, b''))
                self.assertEqual(json.loads(result.stdout), {})
        # A real checkout at that same path must still exclude tools located inside it.
        self.git('init', '-q', root=cwd)
        with self.assertRaises(FileNotFoundError):
            core.trusted_git(cwd, str(tools))

    def test_wrong_root_does_not_redirect_diagnostics(self):
        with patch.object(core, 'project_root', return_value=self.directory):
            report = json.loads(self.ok('diagnose', '--project', self.repo))
        self.assertEqual(report['deployment']['root'], str(self.repo))
        self.assertIn('different root', report['deployment']['tracking']['message'])
        self.assertIsNone(report['deployment']['tracking']['tracked'])

    def test_ignore_probe_failure_cannot_authorize_a_write(self):
        error = subprocess.CompletedProcess(['git'], 128, stderr=b'broken index')
        with patch.object(core, 'read_git', return_value=error):
            with self.assertRaisesRegex(ValueError, 'Evidence ignore status unknown: broken index'):
                cli.gitignore_update(self.repo)

    def test_unknown_tracking_is_an_incomplete_discovery_report(self):
        deployment = {'root': str(self.repo), 'adapter': 'valid', 'issues': [], 'tracking': {'tracked': False}}
        data = {'deployment': deployment, 'agents': {}, 'versions': {}}
        result = {'exitCode': 0, 'result': data}
        self.assertEqual(proposals.inspection_status(['diagnose'], result, self.repo, {}), 'success')
        deployment['tracking'] = cli.tracking_unknown('broken index')
        self.assertEqual(proposals.inspection_status(['diagnose'], result, self.repo, {}), 'invalid-report')

    def test_unrelated_programming_errors_are_not_tracking_failures(self):
        with patch.object(cli, 'adapter_tracking', side_effect=RuntimeError('unrelated')):
            with self.assertRaisesRegex(RuntimeError, 'unrelated'):
                cli.deployment(self.home, self.repo)
