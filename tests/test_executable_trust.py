"""Acceptance remediation wave 2, Track A: DAH-A-01 (which Node runs), DAH-A-02 (`.cts` await using), DAH-A-03 (script
module format) and the approval compatibility of the analyzer contract bump to 3.

Everything here is synthetic and harmless: executables are empty placeholder files that are only looked up, and the
project-local "node" that must never run only writes a marker file. Nothing installs a dependency, runs a model or a native
agent, or touches live settings. The real-parser classes need the pinned parser (`npm ci --ignore-scripts` in
tests/parsers) and fail, never skip, without it.
"""
import contextlib
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_analyzers as base
import test_remediation as remediation
from test_lifecycle import link_directory
from dune_hooks import cli, core

SEPARATOR = os.pathsep
PIN = base.PIN
BASE_SHA = '0123456789abcdef0123456789abcdef01234567'
PIN_B = {'js-family': {'parser': '@babel/parser', 'sha256': 'ab' * 32}}
PLAIN = {'schemaVersion': 1, 'rules': {'comments': {'base': BASE_SHA}}}
SELECTED = {'schemaVersion': 1, 'rules': {'comments': {'base': BASE_SHA, 'analyzers': PIN_B}}}

# Proofs of the two fixed adapters above as computed by the unmodified `2dcdf40` (analyzer contract 2). They are written
# down here, not recomputed, so the compatibility claims below do not depend on the code under test. The evidence log is
# `.local/a01/proof-compatibility-before-after.log` of the remediation.
BEFORE = {
    'plain': {'.dune-hook.json': '7f86bc98b11a67249c6524919223bbbdedbeb5c6d6778b87447493b72c84762d',
              'dune:rule-contracts': '9816f75df1f841f7160f18e4998b2a32a2ff1f5036750cf76bedb2f3568377fd'},
    'selected': {'.dune-hook.json': 'a2106a10b811e58da1a30499db61b52f74d528a7cb7ff8c633c97852045b7893',
                 'dune:rule-contracts': '1c4038fb083844d91a86a41a496629e7698f5183279bf994d9b7a521407cb861'},
}
CONTRACTS_THREE = '70aaecf16ece641d0733c1a6863e8570405f7996011f4150758b5b07277ec260'


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


class Places(unittest.TestCase):
    """A project, a trusted system directory outside it, and helpers that make harmless placeholder executables."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix='dune-trust-')).resolve()
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.root = self.base / 'project'
        self.root.mkdir()
        self.outside = self.base / 'system' / 'bin'
        self.trusted = self.node(self.outside)

    @staticmethod
    def node(folder, name=None, executable=True):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (name or core.NODE_NAMES[0])
        path.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
        path.chmod(0o755 if executable else 0o644)
        return path

    @staticmethod
    def search(*entries):
        return SEPARATOR.join(str(entry) for entry in entries)

    def real(self, path):
        return os.path.normcase(os.path.realpath(path))

    def found(self, search):
        return core.trusted_node(self.root, search)

    def assertTrusted(self, search, expected=None):
        path, reason = self.found(search)
        self.assertIsNone(reason)
        self.assertEqual(self.real(path), self.real(expected or self.trusted))

    def assertRefused(self, search, mention=None):
        path, reason = self.found(search)
        self.assertIsNone(path, path)
        self.assertIn('no trusted node executable was found', reason)
        if mention:
            self.assertIn(mention, reason)

    @contextlib.contextmanager
    def working_in(self, folder):
        before = os.getcwd()
        os.chdir(folder)
        try:
            yield
        finally:
            os.chdir(before)


class TrustedNode(Places):
    """DAH-A-01: the first PATH entry that is not project territory wins; nothing project-local is ever a candidate."""

    def test_the_first_trusted_directory_wins_and_the_real_path_is_returned(self):
        other = self.base / 'other'
        self.node(other)
        path, reason = self.found(self.search(self.outside, other))
        self.assertEqual((reason, self.real(path)), (None, self.real(self.trusted)))
        self.assertTrue(os.path.isabs(path))
        self.assertEqual(self.real(self.found(self.search(other, self.outside))[0]), self.real(other / core.NODE_NAMES[0]))

    def test_an_absolute_entry_inside_the_project_is_refused_and_a_later_one_is_used(self):
        self.node(self.root / 'bin')
        self.node(self.root)
        for entry in (self.root / 'bin', self.root):
            with self.subTest(entry=str(entry)):
                self.assertTrusted(self.search(entry, self.outside))
                self.assertRefused(self.search(entry), 'inside the project')
        self.assertRefused(self.search(self.root / 'bin', self.root, self.base / 'missing'), 'inside the project')

    def test_empty_relative_and_working_directory_entries_are_never_searched(self):
        self.node(self.root)
        self.node(self.root / 'bin')
        relative = ['', '.', 'bin', '..', os.curdir + os.sep, os.path.join('bin', ''), '\\project\\bin', 'C:bin']
        with self.working_in(self.root):
            self.assertRefused(self.search(*relative))
            self.assertTrusted(self.search(*relative, self.outside))
            with mock.patch.dict(os.environ, {'PATH': self.search(*relative)}):
                self.assertIsNone(core.trusted_node(self.root)[0])
            with mock.patch.dict(os.environ, {'PATH': self.search(*relative, self.outside)}):
                self.assertEqual(self.real(core.trusted_node(self.root)[0]), self.real(self.trusted))

    def test_a_relative_or_empty_entry_is_ignored_even_when_the_working_directory_is_a_trusted_place(self):
        # With the project as the working directory the project check would refuse these anyway; here nothing but the
        # rule "relative and empty entries are not searched" can keep a perfectly good node in the working directory out.
        relative = ['', '.', os.curdir + os.sep, os.path.join('.', '')]
        with self.working_in(self.outside):
            self.assertRefused(self.search(*relative))
            self.assertRefused('')
            self.assertTrusted(self.search(*relative, self.outside))

    def test_a_windows_rooted_entry_without_a_drive_is_not_a_fixed_place(self):
        rooted = os.path.splitdrive(str(self.outside))[1]
        with self.working_in(self.base):
            if os.name == 'nt':
                self.assertNotEqual(rooted, str(self.outside))
                self.assertRefused(self.search(rooted))
            else:
                self.assertEqual(rooted, str(self.outside), 'on POSIX a rooted entry is an absolute one')
                self.assertTrusted(self.search(rooted))

    def test_the_working_directory_is_not_searched_when_the_entry_list_is_empty(self):
        self.node(self.root)
        with self.working_in(self.root):
            self.assertRefused('')
            self.assertRefused(SEPARATOR)

    def test_a_link_from_outside_into_the_project_is_refused(self):
        self.node(self.root / 'bin')
        alias = self.base / 'system' / 'alias'
        link_directory(alias, self.root / 'bin')
        self.assertRefused(self.search(alias), 'inside the project')
        self.assertTrusted(self.search(alias, self.outside))
        root_alias = self.base / 'system' / 'rootalias'
        self.node(self.root)
        link_directory(root_alias, self.root)
        self.assertRefused(self.search(root_alias))

    def test_a_node_file_link_that_leads_into_the_project_is_refused_where_file_links_exist(self):
        local = self.node(self.root / 'bin')
        folder = self.base / 'system' / 'filelink'
        folder.mkdir(parents=True)
        try:
            os.symlink(local, folder / core.NODE_NAMES[0])
        except OSError:
            if os.name != 'nt':
                raise
            # A Windows file symlink needs a privilege; the reparse-point rule is covered by the junction tests.
            return
        self.assertRefused(self.search(folder))
        self.assertTrusted(self.search(folder, self.outside))

    def test_an_entry_written_inside_the_project_is_refused_even_when_it_links_elsewhere(self):
        pointer = self.root / 'pointer'
        link_directory(pointer, self.outside)
        self.assertRefused(self.search(pointer), 'inside the project')
        self.assertTrusted(self.search(pointer, self.outside))

    def test_a_link_to_another_trusted_place_is_accepted_and_the_resolved_path_is_used(self):
        alias = self.base / 'system' / 'alias'
        link_directory(alias, self.outside)
        path, reason = self.found(self.search(alias))
        self.assertEqual((reason, self.real(path)), (None, self.real(self.trusted)))
        self.assertNotIn('alias', os.path.normcase(path))

    def test_the_project_check_ignores_case_where_the_file_system_does(self):
        self.node(self.root / 'bin')
        spelled = Path(str(self.root / 'bin').upper()) if os.name == 'nt' else self.root / 'bin'
        self.assertRefused(self.search(spelled), 'inside the project')

    def test_only_a_real_node_executable_qualifies(self):
        for label, folder, name, executable in (('not executable', self.base / 'a', core.NODE_NAMES[0], False),
                                                 ('windows scripts', self.base / 'b', 'node.cmd', True),
                                                 ('batch file', self.base / 'c', 'node.bat', True),
                                                 ('wrong name', self.base / 'd', 'nodejs', True)):
            if label == 'not executable' and os.name == 'nt':
                continue  # there is no executable bit; Windows qualifies by the node.exe name alone
            with self.subTest(label=label):
                self.node(folder, name, executable)
                self.assertRefused(self.search(folder))
        directory = self.base / 'e'
        (directory / core.NODE_NAMES[0]).mkdir(parents=True)
        self.assertRefused(self.search(directory))

    def test_discovery_only_looks_files_up_and_never_starts_anything(self):
        def tripped(name):
            def sentinel(*args, **kwargs):
                raise AssertionError(f'discovery called {name}')
            return sentinel
        self.node(self.root)
        home = self.base / 'home'
        with mock.patch.object(core.subprocess, 'Popen', tripped('Popen')), mock.patch.object(subprocess, 'run', tripped('run')), \
                mock.patch.object(os, 'system', tripped('os.system')), mock.patch.object(core.shutil, 'which', tripped('shutil.which')), \
                mock.patch.dict(os.environ, {'PATH': self.search(self.root, self.outside)}):
            self.assertEqual(self.real(core.trusted_node(self.root)[0]), self.real(self.trusted))
            report = cli.analyzer_report(self.root, home)
        self.assertEqual(report['node']['available'], True)
        self.assertEqual(self.real(report['node']['path']), self.real(self.trusted))
        self.assertIsNone(report['node']['message'])
        self.assertEqual((report['executed'], report['writes'], report['approvalGranted']), ('no project-controlled program', 'none', False))
        self.assertFalse(home.exists())

    def test_the_discovery_report_says_why_a_project_local_node_is_not_available(self):
        self.node(self.root)
        with mock.patch.dict(os.environ, {'PATH': self.search(self.root)}):
            report = cli.analyzer_report(self.root, self.base / 'home')
        self.assertEqual((report['node']['available'], report['node']['path']), (False, None))
        self.assertIn('inside the project', report['node']['message'])

    def test_a_project_that_is_only_missing_node_gives_a_plain_reason(self):
        path, reason = self.found(self.search(self.base / 'nowhere'))
        self.assertIsNone(path)
        self.assertNotIn('only candidate', reason)


def shadow(folder, marker):
    """The harmless stand-in for a hostile project-local node: if it ever ran it would leave `marker`."""
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        (folder / 'node.cmd').write_text(f'@echo off\r\necho ran> "{marker}"\r\nexit /b 7\r\n', encoding='utf-8')
        (folder / 'node.exe').write_bytes(b'placeholder, never executed')
    else:
        script = folder / 'node'
        script.write_text(f'#!/bin/sh\necho ran > "{marker}"\nexit 7\n', encoding='utf-8')
        script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class FailClosed(Places):
    """A missing or project-only Node is `unavailable`, never started, never a pass."""

    def run_it(self, search, cwd=None):
        files = [('0', 'a.js', '// c\n')]
        environment = {'PATH': search}
        with mock.patch.dict(os.environ, environment), self.working_in(cwd or self.root):
            os.environ.pop('NoDefaultCurrentDirectoryInExePath', None)
            return core.run_analyzer(self.root, 'js-family', PIN, 'comments', files, core.time.monotonic() + 30)

    def test_a_project_local_node_that_is_the_only_one_is_never_started(self):
        marker = self.base / 'marker.txt'
        shadow(self.root, marker)
        for label, search in (('absolute project entry', self.search(self.root)), ('relative entries', self.search('', '.', 'bin')),
                              ('mixed', self.search('', '.', self.root, self.root / 'bin'))):
            with self.subTest(label=label):
                result = self.run_it(search)
                self.assertEqual(result['status'], 'unavailable', result)
                self.assertIn('no trusted node executable was found', result['message'])
                self.assertFalse(marker.exists(), 'the project-local node ran')

    def test_no_process_is_started_when_no_trusted_node_exists(self):
        def tripped(*args, **kwargs):
            raise AssertionError('a process was started')
        with mock.patch.object(core.subprocess, 'Popen', tripped):
            result = self.run_it(self.search(self.base / 'nowhere'))
        self.assertEqual(result['status'], 'unavailable', result)

    def test_the_command_for_a_missing_node_is_refused_before_the_parser_is_read(self):
        with mock.patch.dict(os.environ, {'PATH': self.search(self.base / 'nowhere')}), \
                self.assertRaises(core.AnalyzerProblem) as raised:
            core.analyzer_command(self.root, 'js-family', PIN, str(self.base))
        self.assertEqual(raised.exception.status, 'unavailable')


class ShadowedNode(remediation.RealParser):
    """The end-to-end form of DAH-A-01 with the real node and the pinned parser: a project-local node is ignored."""

    def test_a_project_local_node_cannot_shadow_the_real_one_and_the_analysis_succeeds(self):
        marker = self.directory / 'marker.txt'
        shadow(self.repo, marker)
        original = os.environ.get('PATH', '')
        with mock.patch.dict(os.environ, {'PATH': SEPARATOR.join(['', '.', str(self.repo / 'bin'), original])}):
            os.environ.pop('NoDefaultCurrentDirectoryInExePath', None)
            before = os.getcwd()
            os.chdir(self.repo)
            try:
                trusted, reason = core.trusted_node(self.repo)
                result = core.run_analyzer(self.repo, 'js-family', self.pins, 'comments', [('0', 'a.js', '// c\nconst x = 1;\n')],
                                           core.time.monotonic() + 60)
            finally:
                os.chdir(before)
        self.assertIsNone(reason)
        self.assertEqual(result['status'], 'ok', result)
        self.assertFalse(marker.exists(), 'the project-local node ran')
        self.assertFalse(os.path.normcase(os.path.realpath(trusted)).startswith(os.path.normcase(os.path.realpath(self.repo))))

    def test_the_command_runs_the_resolved_executable_and_a_cjs_script(self):
        captured = []
        genuine = core.analyzer_command

        def spy(*args):
            command, parser = genuine(*args)
            captured.append(command)
            return command, parser
        with mock.patch.object(core, 'analyzer_command', spy):
            self.assertEqual(self.analyze('a.js', '// c\n')['status'], 'ok')
        self.assertEqual(os.path.normcase(captured[0][0]), os.path.normcase(core.trusted_node(self.repo)[0]))
        self.assertTrue(captured[0][-1].endswith('analyzer.cjs'), captured[0])


class AwaitUsing(remediation.RealParser):
    """DAH-A-02: `await using` is a top-level await in a .cts file, in any block, but fine inside a function."""

    TOP = remediation.CtsContract.TOP

    def test_top_level_await_using_is_rejected_in_cts_with_the_named_reason(self):
        for label, text in (('declaration', 'await using r = open();\nexport = r;\n'),
                            ('top-level block', '{ await using r = foo(); }\nexport = 1;\n'),
                            ('nested block', 'if (a) { await using r = foo(); }\n'),
                            ('loop head', 'for (await using r of source) { r; }\n'),
                            ('after other code', 'const a = 1;\nawait using r = open();\nexport = a;\n')):
            with self.subTest(label=label):
                item = self.analyze('a.cts', text)
                self.assertEqual((item['status'], item.get('message')), ('parse-error', self.TOP))

    def test_await_using_inside_any_function_is_accepted_in_cts(self):
        for text in ('async function f() { await using r = open(); }\nexport = f;\n',
                     'const f = async () => { { await using r = open(); } };\nexport = f;\n',
                     'class C { async m() { await using r = open(); } }\nexport = C;\n',
                     'async function f() { for (await using r of source) { r; } }\nexport = f;\n'):
            with self.subTest(text=text):
                self.assertEqual(self.analyze('a.cts', text + '// c\n')['status'], 'ok')

    def test_a_synchronous_using_declaration_is_not_a_top_level_await(self):
        self.assertEqual(self.analyze('a.cts', 'using r = open();\nexport = r;\n')['status'], 'ok')

    def test_the_other_extensions_keep_top_level_await_using(self):
        text = 'await using r = open();\nexport {};\n'
        for name in ('a.mts', 'a.mjs', 'a.ts'):
            with self.subTest(name=name):
                self.assertEqual(self.analyze(name, text)['status'], 'ok')

    def test_the_scan_reports_await_using_in_cts_as_an_unparsable_file(self):
        rule = self.adapter_with(self.pins)
        rule['base'] = self.base
        self.write('lib/new.cts', 'await using r = open();\n// c\n')
        self.write('lib/fine.cts', 'async function f() { await using r = open(); }\n')
        found, _, _ = self.scan(rule)
        self.assertEqual(self.text(found), [f'lib/new.cts: comments: cannot parse ({self.TOP}); fix the file'])


class ModuleFormat(remediation.RealParser):
    """DAH-A-03: the analyzer script is CommonJS whatever package.json says above the temporary directory."""

    def under(self, declaration, depth=1):
        folder = self.directory / 'ancestors'
        for number in range(depth):
            folder = folder / f'level{number}'
        folder.mkdir(parents=True)
        if declaration is not None:
            (self.directory / 'ancestors' / 'package.json').write_text(declaration, encoding='utf-8')
        return folder

    def test_a_module_package_above_the_temporary_directory_does_not_break_the_analysis(self):
        for label, declaration, depth in (('module', '{"type":"module"}', 1), ('module far above', '{"type":"module"}', 4),
                                          ('commonjs', '{"type":"commonjs"}', 1), ('no type', '{}', 1)):
            with self.subTest(label=label):
                shutil.rmtree(self.directory / 'ancestors', ignore_errors=True)
                folder = self.under(declaration, depth)
                with mock.patch.object(tempfile, 'tempdir', str(folder)):
                    item = self.analyze('a.js', '// a comment\nconst value = 1;\n')
                self.assertEqual(item['status'], 'ok')
                self.assertEqual([span['kind'] for span in item['comments']], ['comment'])

    def test_the_script_file_is_named_cjs(self):
        names = []
        genuine = core.analyzer_command

        def spy(root, name, pins, workdir):
            command, parser = genuine(root, name, pins, workdir)
            names.append(Path(command[-1]).name)
            return command, parser
        with mock.patch.object(core, 'analyzer_command', spy):
            self.assertEqual(self.analyze('a.js', '// c\n')['status'], 'ok')
        self.assertEqual(names, ['analyzer.cjs'])


class ContractThree(base.Analyzers):
    """Approval compatibility of analyzer contract 3: contract 1 and 2 approvals are stale; adapters without analyzers are not."""

    def write_adapter(self, value):
        (self.repo / '.dune-hook.json').write_bytes(core.encode(value))

    def store(self, proof, agent='claude'):
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / 'approvals.json').write_bytes(core.encode({f'{agent}:{self.repo}': proof}))
        return (self.home / 'approvals.json').read_bytes()

    def test_the_contract_digests_are_the_hash_of_hand_written_bytes(self):
        self.assertEqual(sha('{\n  "comments": 2\n}\n'), BEFORE['plain']['dune:rule-contracts'])
        self.assertEqual(sha('{\n  "comments": 2,\n  "analyzer:js-family": 2\n}\n'), BEFORE['selected']['dune:rule-contracts'])
        self.assertEqual(sha('{\n  "comments": 2,\n  "analyzer:js-family": 3\n}\n'), CONTRACTS_THREE)
        self.assertNotEqual(CONTRACTS_THREE, BEFORE['selected']['dune:rule-contracts'])

    def test_an_adapter_without_analyzers_keeps_the_exact_proof_it_had_before(self):
        self.write_adapter(PLAIN)
        proof = core.adapter_snapshot(self.repo).proof
        self.assertEqual(proof, BEFORE['plain'])
        self.store(BEFORE['plain'])
        self.assertEqual(cli.approval_reason(self.home, self.repo, 'claude', proof), 'current')
        self.assertTrue(core.approved(self.home, self.repo, 'claude', proof))

    def test_an_adapter_with_the_pack_changes_only_its_contract_digest(self):
        self.write_adapter(SELECTED)
        proof = core.adapter_snapshot(self.repo).proof
        self.assertEqual(proof['.dune-hook.json'], BEFORE['selected']['.dune-hook.json'])
        self.assertEqual(proof, {'.dune-hook.json': BEFORE['selected']['.dune-hook.json'], 'dune:rule-contracts': CONTRACTS_THREE})

    def test_a_contract_two_approval_is_stale_and_every_read_leaves_the_store_untouched(self):
        self.write_adapter(SELECTED)
        proof = core.adapter_snapshot(self.repo).proof
        stored = self.store(BEFORE['selected'])
        self.assertEqual(cli.approval_reason(self.home, self.repo, 'claude', proof), 'stale: rule contract changed')
        self.assertFalse(core.approved(self.home, self.repo, 'claude', proof))
        code, out, err = self.dune('policy', 'analyzers', '--project', self.repo)
        self.assertEqual((code, json.loads(out)['authorization']['claude']), (0, 'stale: rule contract changed'), err)
        self.assertEqual((self.home / 'approvals.json').read_bytes(), stored, 'discovery must not touch the approval store')

    def test_a_stale_contract_two_approval_runs_no_analyzer_until_the_adapter_is_approved_again(self):
        self.synthetic('ok')
        self.adapter_with()
        self.write('lib/new.js', '// added\n')
        with mock.patch.dict(core.ANALYZERS['js-family'], {'contract': 2}):
            old = core.adapter(self.repo)[3]
        stored = self.store(old)
        self.assertEqual(cli.approval_reason(self.home, self.repo, 'claude', core.adapter(self.repo)[3]), 'stale: rule contract changed')
        result = self.stop()
        self.assertIn('requires explicit adapter approval', result['stopReason'])
        self.assertEqual(self.calls, [])
        code, _, err = self.dune('check', '--project', self.repo, '--analyzers')
        self.assertEqual(code, 1)
        self.assertIn('must be approved first', err)
        self.assertEqual(self.calls, [])
        self.assertEqual((self.home / 'approvals.json').read_bytes(), stored)
        self.approve()
        self.assertEqual(cli.approval_reason(self.home, self.repo, 'claude', core.adapter(self.repo)[3]), 'current')
        self.assertEqual(self.stop().get('decision'), 'block')
        self.assertEqual(self.calls, ['ok'])

    def test_the_contract_is_three_in_the_catalog_the_report_and_the_table(self):
        self.assertEqual(core.ANALYZERS['js-family']['contract'], 3)
        self.assertEqual(core.ANALYZER_PROTOCOL, 1)
        self.assertEqual({name: item['contract'] for name, item in core.RULES.items()},
                         {'exceptionHandlers': 1, 'restrictedDelays': 1, 'restrictedApis': 1, 'comments': 2, 'dependencyBoundaries': 1,
                          'sha256': 1, 'evidence': 1})
        self.assertEqual(core.ADAPTER_SCHEMA, 1)


class Documentation(unittest.TestCase):
    def read(self, name):
        return (Path(__file__).resolve().parents[1] / name).read_text(encoding='utf-8')

    def test_node_trust_is_documented_as_an_external_assumption_with_its_limits_and_debt(self):
        text = self.read('docs/analyzers.md')
        self.assertIn('hold a genuine Node is an **external deployment assumption** that Dune does not verify or sandbox', text)
        for phrase in ('core.trusted_node', 'NoDefaultCurrentDirectoryInExePath',
                       'node.exe', 'analyzer.cjs', 'technical debt', 'hard links', 'never starts a candidate',
                       'await using'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_the_approval_compatibility_decision_and_its_evidence_are_documented(self):
        text = self.read('docs/analyzers.md')
        for phrase in ('1c4038fb', '70aaecf1', '7f86bc98', '9816f75d', 'contract 1 or 2', 'Nothing clears or'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        self.assertIn('analyzer contract 3', self.read('docs/cli.md'))


if __name__ == '__main__':
    unittest.main()
