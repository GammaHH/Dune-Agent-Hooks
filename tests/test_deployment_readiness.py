"""Deployment readiness: analyzer enforceability, Core order, duplicate CLIs, Git tracking and output encoding.

Fixtures are temporary Git repositories, fake launchers and edited copies of this Core. No agent runtime, live hook,
real PATH entry or network is used, and the fixture parsers would leave a file behind if anything ever ran them."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_analyzers
from support import released
from test_dune_cli import Dune
from test_lifecycle import Fixture as Proposals
from test_seed import CORE, ROOT
from dune_hooks import cli, core, lifecycle

ZERO = '0' * 64
NODE = ('/fixture/node', None)


class AnalyzerReadiness(Proposals):
    def parser(self, source=None):
        target = self.repo / 'node_modules/@babel/parser'
        if source:
            shutil.copytree(source, target)
        else:
            self.write('node_modules/@babel/parser/package.json', '{"name": "@babel/parser", "version": "7.0.0", "main": "index.js"}')
            self.write('node_modules/@babel/parser/index.js', 'require("fs").writeFileSync("executed.txt", "x")\n')
        return core.parser_report(self.repo)['js-family:@babel/parser']['sha256']

    def judge(self, sha, node=NODE):
        self.commit_rules({'comments': {'base': self.base}}, 'comments')
        pins = {'js-family': {'parser': '@babel/parser', 'sha256': sha}}
        before = {p: p.read_bytes() for p in self.repo.rglob('*') if p.is_file() and '.git' not in p.parts}
        with patch.object(core, 'trusted_node', return_value=node), \
                patch.object(core, 'run_analyzer', side_effect=AssertionError('review must not run an analyzer')), \
                patch.object(core, 'analyzer_command', side_effect=AssertionError('review must not start a parser')):
            result = self.review(self.proposal('modify', 'comments', {'base': self.base, 'analyzers': pins}, None, ['analyzers']))
        self.assertEqual({p: p.read_bytes() for p in self.repo.rglob('*') if p.is_file() and '.git' not in p.parts}, before)
        ready = result['readiness']
        self.assertTrue(result['contractValid'] and result['ruleContractSupported'])
        self.assertTrue(ready['ruleContractSupported'] and ready['proposalSchemaValid'])
        self.assertIs(ready['approvalValid'], False)
        self.assertIs(ready['runtimeEnforcementReady'], False)
        return result, ready

    def refused(self, result, ready, reason):
        self.assertIs(result['enforceable'], False)
        self.assertRegex('; '.join(ready['blockers']), reason)
        self.assertTrue(result['next'].startswith('Not enforceable here'), result['next'])

    def test_missing_parser(self):
        result, ready = self.judge('a' * 64)
        self.refused(result, ready, 'not installed in the project node_modules')
        self.assertEqual((ready['analyzerCapabilityAvailable'], ready['parserPinValid']), (False, None))

    def test_unavailable_analyzer_without_node(self):
        result, ready = self.judge(self.parser(), node=(None, 'no trusted node executable was found'))
        self.refused(result, ready, 'no trusted node')
        self.assertEqual((ready['analyzerCapabilityAvailable'], ready['parserPinValid']), (False, True))

    def test_incorrect_parser_sha256(self):
        self.parser()
        result, ready = self.judge('a' * 64)
        self.refused(result, ready, 'is not the installed parser file')
        self.assertEqual((ready['analyzerCapabilityAvailable'], ready['parserPinValid']), (True, False))

    def test_all_zero_pin_is_never_enforceable(self):
        self.parser()
        result, ready = self.judge(ZERO)
        self.refused(result, ready, 'all zeros')
        self.assertIs(ready['parserPinValid'], False)

    def test_all_zero_pin_without_a_parser_is_invalid_not_unknown(self):
        result, ready = self.judge(ZERO)
        self.refused(result, ready, 'not installed')
        self.assertIs(ready['parserPinValid'], False)

    def test_valid_pinned_parser(self):
        self.assertTrue(test_analyzers.PARSER.is_dir(), 'run `npm ci --ignore-scripts` in tests/parsers first')
        result, ready = self.judge(self.parser(test_analyzers.PARSER))
        self.assertIs(result['enforceable'], True)
        self.assertEqual((ready['analyzerCapabilityAvailable'], ready['parserPinValid'], ready['blockers']), (True, True, []))
        self.assertEqual(ready['analyzers']['js-family']['parserVersion'], '7.29.20')
        self.assertIn('dune approve for each agent', ready['pending'])

    def test_unsupported_analyzer_is_rejected(self):
        self.commit_rules({'comments': {'base': self.base}}, 'comments')
        for pins in ({'eslint': {'parser': 'eslint', 'sha256': 'a' * 64}}, {'js-family': {'parser': 'acorn', 'sha256': 'a' * 64}}):
            with self.subTest(pins=pins), self.assertRaisesRegex(ValueError, 'must select known analyzers|needs parser'):
                self.review(self.proposal('modify', 'comments', {'base': self.base, 'analyzers': pins}, None, ['analyzers']))

    def test_a_rule_without_analyzers_has_no_analyzer_answers(self):
        self.commit_rules({'comments': {'base': self.base}}, 'comments')
        result = self.review(self.proposal('add', 'restrictedDelays', {'base': self.base}, None))
        self.assertIs(result['enforceable'], True)
        ready = result['readiness']
        self.assertEqual((ready['analyzerCapabilityAvailable'], ready['parserPinValid'], ready['blockers']), (None, None, []))

    def test_the_approval_text_warns_about_an_unusable_pin(self):
        self.commit_rules({'comments': {'base': self.base, 'analyzers': {'js-family': {'parser': '@babel/parser', 'sha256': ZERO}}}}, 'pin')
        self.assertIn('WARNING analyzer js-family cannot run here', cli.describe(self.repo, 'claude', self.home)[0])


class CoreOrder(Dune):
    def setUp(self):
        super().setUp()
        self.scope = ['--agent', 'claude', '--global', '--agent-home', self.claude]
        self.current = Path(CORE.__file__).read_bytes()

    def using(self, data):
        path = self.directory / (CORE.digest(data)[:12] + '.py')
        path.write_bytes(data)
        return patch.object(cli.core, '__file__', str(path))

    def deployed(self):
        return {p: p.read_bytes() for folder in (self.home, self.claude) for p in folder.rglob('*') if p.is_file()}

    def fewer(self, data):
        line = b"         'dependencyBoundaries': {'contract': 1, 'modes': MODES, 'onUnresolved': UNCHECKED_POLICIES},\n"
        self.assertEqual(data.count(line), 1)
        return data.replace(line, b'')

    def test_invalid_project_entry_cannot_be_overwritten(self):
        for invalid in (None, {}, [], {'path': 'incomplete'}):
            CORE.save(self.home / 'installation.json', {'schemaVersion': 1, 'agents': {},
                                                       'claudeProjects': {str(self.repo): invalid}})
            for action in ('install', 'update', 'remove'):
                with self.subTest(action=action, entry=invalid):
                    before = self.deployed()
                    code, _, err = self.dune(action, '--agent', 'claude', '--project', self.repo)
                    self.assertEqual(code, 1)
                    self.assertIn('Invalid entry in installation manifest', err)
                    self.assertIn('manual', err)
                    self.assertEqual(before, self.deployed())
                    self.assertFalse((self.repo / '.claude/settings.local.json').exists())

    def test_reporting_isolates_bad_registrations_without_authorizing_writes(self):
        self.ok('install', *self.scope)
        file = self.home / 'installation.json'
        state = json.loads(file.read_bytes())
        other = str(self.directory / 'other')
        for invalid in ({}, {k: v for k, v in state['agents']['claude'].items() if k != 'handler'}):
            with self.subTest(invalid=invalid):
                state['claudeProjects'] = {other: invalid}
                state['agents']['codex'] = None
                CORE.save(file, state)
                before = self.deployed()
                affected = {'global codex', 'claude project ' + other}
                explicit = core.diagnose(self.home, codex_home=self.codex)
                self.assertEqual(explicit['agents']['codex'].get('coreStatus'), 'invalid-registration')
                for args in (('diagnose', '--project', self.repo), ('diagnose', '--all')):
                    report = json.loads(self.ok(*args))
                    self.assertTrue(report['agents']['claude']['definitionsIntact'])
                    self.assertEqual(set(report.get('invalidRegistrations', [])), affected)
                    self.assertEqual(report['agents']['codex'].get('coreStatus'), 'invalid-registration')
                    self.assertIn('cli', report)
                self.assertEqual(report['claudeProjects'][other].get('coreStatus'), 'invalid-registration')
                preview = json.loads(self.ok('update', '--check', '--all'))
                rows = {item['scope']: item for item in preview['scopes']}
                self.assertEqual(set(rows), affected | {'global claude'})
                self.assertEqual(rows['global claude']['coreStatus'], 'verified')
                for scope in affected:
                    self.assertEqual(rows[scope].get('coreStatus'), 'invalid-registration')
                    self.assertFalse(rows[scope]['updateAvailable'])
                code, _, err = self.dune('update', '--all')
                self.assertEqual(code, 1)
                self.assertIn('global codex', err)
                self.assertEqual(before, self.deployed())

    def test_project_only_damage_stops_batch_enumeration_before_install(self):
        self.ok('install', *self.scope)
        manifest = self.home / 'installation.json'
        state = json.loads(manifest.read_bytes())
        state['claudeProjects'] = {str(self.repo): {}}
        CORE.save(manifest, state)
        before = self.deployed()
        # The planner can independently reject this entry. Check the enumeration
        # boundary itself so a later guard cannot mask a broken registration gate.
        with self.assertRaisesRegex(ValueError, 'Invalid installation manifest entry for claude project'):
            core.registered(self.home)
        self.assertEqual(before, self.deployed())
        with patch.object(core, 'install', wraps=core.install) as install:
            code, _, err = self.dune('update', '--all')
            self.assertEqual(code, 1)
            install.assert_not_called()
            self.assertIn('claude project ' + str(self.repo), err)
        self.assertEqual(before, self.deployed())

    def test_digest_prefix_is_not_consent(self):
        self.ok('install', *self.scope)
        candidate = self.current + b'\n# new candidate\n'
        sha = CORE.digest(candidate)
        before = self.deployed()
        with self.using(candidate):
            for action in ('install', 'update'):
                for value in (sha[:12], sha[:63] + ('0' if sha[-1] != '0' else '1')):
                    with self.subTest(action=action, value=value):
                        code, _, err = self.dune(action, *self.scope, '--accept-core', value)
                        self.assertEqual(code, 1)
                        self.assertIn('unordered', err)
                        self.assertEqual(before, self.deployed())
            self.assertTrue(json.loads(self.ok('update', *self.scope, '--accept-core', sha))['changed'])

    def test_modified_parseable_core_is_not_an_upgrade(self):
        self.ok('install', *self.scope)
        entry = json.loads((self.home / 'installation.json').read_bytes())['agents']['claude']
        altered = released('0.1.0')
        self.assertEqual(core.core_relation(altered, self.current), 'upgrade')
        Path(entry['core']).write_bytes(altered)
        before = self.deployed()
        self.assertEqual(core.installed_relation(entry, self.current), 'unordered')
        state = json.loads(self.ok('diagnose', '--all'))['agents']['claude']
        self.assertEqual((state['coreStatus'], state['coreRelation'], state['coreHashValid']),
                         ('modified', 'unordered', False))
        preview = json.loads(self.ok('update', '--check', '--all'))['scopes'][0]
        self.assertEqual((preview['coreStatus'], preview['updateAvailable']), ('modified', False))
        self.assertIn('Immutable core modified', self.dune('update', *self.scope)[2])
        self.assertEqual(before, self.deployed())

    def test_different_bytes_alone_are_never_newer(self):
        other = self.current + b'\n# other bytes\n'
        for old, new in ((self.current, other), (other, self.current)):
            self.assertEqual(core.core_relation(old, new), 'unordered')
        self.assertEqual(core.core_relation(self.current, self.current), 'current')

    def test_a_lower_version_or_fewer_contracts_is_a_downgrade(self):
        older, smaller = released('0.1.0'), self.fewer(self.current)
        for other in (older, smaller, self.fewer(older)):
            self.assertEqual(core.core_relation(self.current, other), 'downgrade')
            self.assertEqual(core.core_relation(other, self.current), 'upgrade')

    def test_a_newer_version_that_loses_a_contract_is_divergent(self):
        self.assertEqual(core.core_relation(self.current, self.fewer(released('9.0.0'))), 'divergent')

    def test_versions_compare_as_numbers_and_prereleases_precede_their_release(self):
        order = ['0.2.0-alpha', '0.2.0-alpha.2', '0.2.0-alpha.10', '0.2.0-rc.1', '0.2.0', '0.2.1',
                 '0.2.2-rc.1', '0.2.2-rc.10', '0.2.2', '0.3.0-rc.1', '0.3.0-rc.2', '0.3.0-rc.3', '0.3.0', '0.10.0', '1.0.0']
        self.assertEqual(sorted(reversed(order), key=core.release_key), order)
        for bad in ('1.0', 'v1.0.0', '1.0.0+local', '', None, 1):
            self.assertIsNone(core.release_key(bad), bad)

    def test_an_unreadable_core_cannot_be_ordered(self):
        for data in (b'not python (', b'VERSION = make()\n', b'\xff\xfe', b"VERSION = '9.0.0'\nRULES = {'a': {}}\n"):
            self.assertEqual(core.core_relation(self.current, data), 'unordered', data)

    def test_incomplete_and_malformed_declarations_are_unordered(self):
        for data in (None, b"VERSION='0.1.0'\n", b"VERSION='0.1.0'\nRULES={1:{'contract':1}}\n",
                     self.current + b"\nVERSION='0.1.0'\n", self.current.replace(b"ADAPTER_SCHEMA = 1", b"ADAPTER_SCHEMA = 0")):
            self.assertEqual(core.core_relation(data, self.current), 'unordered')

    def test_matching_release_directory_does_not_prove_integrity(self):
        self.ok('install', *self.scope)
        record = json.loads((self.home / 'installation.json').read_bytes())['agents']['claude']
        path = Path(record['core'])
        self.assertEqual(core.installed_relation(record, self.current), 'current')
        for data in (None, b'not the registered bytes'):
            if data is None:
                path.unlink()
            else:
                path.write_bytes(data)
            self.assertEqual(core.installed_relation(record, self.current), 'unordered')
            item = json.loads(self.ok('update', '--check', '--all'))['scopes'][0]
            self.assertEqual((item['relation'], item['updateAvailable']), ('unordered', False))
            status = json.loads(self.ok('diagnose', '--all'))['agents']['claude']
            self.assertEqual((status['coreRelation'], status['coreHashValid']), ('unordered', False))
            expected = 'missing' if data is None else 'modified'
            self.assertEqual((item['coreStatus'], status['coreStatus']), (expected, expected))
            self.assertNotIn('--accept-core', item['action'])
            self.assertIn('exact missing target' if data is None else 'manually', item['action'])
            if data is None:
                with self.using(self.current + b'\n'):
                    other = json.loads(self.ok('update', '--check', '--all'))['scopes'][0]
                    self.assertIn('manually', other['action'])
            with self.assertRaisesRegex(ValueError, expected + '.*Automatic recovery unsupported'):
                core.check_replacement(record, self.current, None)

    def test_repair_only_the_missing_registered_target(self):
        self.ok('install', *self.scope)
        record = json.loads((self.home / 'installation.json').read_bytes())['agents']['claude']
        path = Path(record['core'])
        for command in ('update', 'install'):
            path.unlink()
            before = self.deployed()
            with self.using(self.current + b'\n'):
                code, _, err = self.dune(command, *self.scope)
                self.assertEqual(code, 1)
                self.assertIn('unordered', err)
                self.assertEqual(before, self.deployed())
            self.ok(command, *self.scope)
            self.assertEqual(path.read_bytes(), self.current)
        path.write_bytes(b'altered')
        before = self.deployed()
        code, _, err = self.dune('update', *self.scope, '--accept-core', CORE.digest(self.current))
        self.assertEqual(code, 1)
        self.assertIn('Immutable core modified', err)
        self.assertEqual(before, self.deployed())

    def test_invalid_entries_cannot_create_an_installation(self):
        for invalid in (None, {}, []):
            CORE.save(self.home / 'installation.json', {'schemaVersion': 1, 'agents': {'claude': invalid}})
            before = self.deployed()
            for action in ('install', 'update'):
                code, _, err = self.dune(action, *self.scope)
                self.assertEqual(code, 1)
                self.assertIn('Invalid entry in installation manifest', err)
                self.assertEqual(before, self.deployed())

    def test_invalid_registration_never_counts_as_current_or_upgrade(self):
        for invalid in (None, {}, {'core': None}, {'core': ''}):
            self.assertEqual(core.installed_relation(invalid, self.current), 'unordered')
            with self.assertRaises(ValueError):
                core.check_replacement(invalid, self.current, core.digest(self.current))
            CORE.save(self.home / 'installation.json', {'schemaVersion': 1, 'agents': {'claude': invalid}})
            code, out, err = self.dune('update', '--check', *self.scope)
            self.assertEqual(code, 1)
            self.assertFalse(out)
            self.assertIn('Invalid installation manifest', err)

    def test_divergent_requires_candidate_digest_for_install_and_update(self):
        self.ok('install', *self.scope)
        next_core = self.fewer(released('9.0.0'))
        before = self.deployed()
        with self.using(next_core):
            for command in ('install', 'update'):
                for extra in ([], ['--accept-core', CORE.digest(self.current)]):
                    code, _, err = self.dune(command, *self.scope, *extra)
                    self.assertEqual(code, 1)
                    self.assertIn('divergent', err)
            self.assertEqual(before, self.deployed())
            self.assertTrue(json.loads(self.ok('install', *self.scope, '--accept-core', CORE.digest(next_core)))['changed'])

    def test_mixed_order_does_not_offer_batch_update(self):
        self.init()
        for agent, folder, version in (('claude', self.claude, '0.1.0'), ('codex', self.codex, '9.0.0')):
            with self.using(released(version)):
                self.ok('install', '--agent', agent, '--global', '--agent-home', folder)
        report = lifecycle.compat(self.repo, self.home)
        self.assertCountEqual([c['relationToCli'] for c in report['installedCores']], ['upgrade', 'downgrade'])
        self.assertNotIn('dune update --all', [step['command'] for step in report['upgradePlan']])
        before = self.deployed()
        self.assertEqual(self.dune('update', '--all')[0], 1)
        self.assertEqual(self.deployed(), before)

    def test_update_refuses_a_downgrade_and_writes_nothing(self):
        self.ok('install', *self.scope)
        before, older = self.deployed(), released('0.1.0')
        with self.using(older):
            for command in ('update', 'install'):
                for extra in ([], ['--accept-core', CORE.digest(older)]):
                    code, _, err = self.dune(command, *self.scope, *extra)
                    self.assertEqual(code, 1)
                    self.assertIn('Refusing to downgrade', err)
            self.assertEqual(self.dune('update', '--all')[0], 1)
        self.assertEqual(self.deployed(), before)

    def test_an_unordered_core_needs_its_exact_hash(self):
        self.ok('install', *self.scope)
        before, other = self.deployed(), self.current + b'\n# other bytes\n'
        with self.using(other):
            for extra in ([], ['--accept-core', ZERO]):
                code, _, err = self.dune('update', *self.scope, *extra)
                self.assertEqual(code, 1)
                self.assertIn('Different bytes do not make a Core newer', err)
            self.assertEqual(self.deployed(), before)
            self.assertTrue(json.loads(self.ok('update', *self.scope, '--accept-core', CORE.digest(other)))['changed'])

    def test_preview_never_offers_an_older_core(self):
        self.ok('install', *self.scope)
        for data, relation in ((released('0.1.0'), 'downgrade'), (self.current + b'\n#\n', 'unordered')):
            with self.subTest(relation=relation), self.using(data):
                preview = json.loads(self.ok('update', '--check', '--all'))
                scope, = preview['scopes']
                self.assertEqual((scope['relation'], scope['updateAvailable'], preview['nativeReviewRequired']), (relation, False, False))
                self.assertEqual(scope['installedVersion'], CORE.VERSION)
                self.assertIn('refused', scope['action'])
                entry = json.loads(self.ok('diagnose', '--all'))['agents']['claude']
                self.assertEqual((entry['coreRelation'], entry['updateAvailable']), (relation, False))

    def test_the_upgrade_plan_never_recommends_a_downgrade(self):
        self.init()
        self.ok('install', *self.scope)
        for data, offered in ((released('0.1.0'), False), (released('9.0.0'), True)):
            with self.subTest(offered=offered), self.using(data):
                plan = lifecycle.compat(self.repo, self.home)['upgradePlan']
                self.assertEqual('dune update --all' in [step['command'] for step in plan], offered)
                self.assertEqual(any('refused' in step['effect'] for step in plan), not offered)


class Installations(Dune):
    def install_fake(self, name, data, npm=False):
        windows = os.name == 'nt'
        prefix = self.directory / name
        folder = prefix if npm and windows else prefix / ('Scripts' if windows else 'bin')
        site = ((prefix if windows else prefix / 'lib') / 'node_modules/@gammahh/dune/python' if npm else
                prefix / ('Lib/site-packages' if windows else 'lib/python3.11/site-packages'))
        (site / 'dune_hooks').mkdir(parents=True)
        if data is not None:
            (site / 'dune_hooks/core.py').write_bytes(data)
        folder.mkdir(parents=True, exist_ok=True)
        launcher = folder / ('dune.cmd' if windows and npm else 'dune.exe' if windows else 'dune')
        launcher.write_bytes(b'never executed')
        launcher.chmod(0o755)
        return folder, launcher

    def report(self, *folders):
        with patch.dict(os.environ, {'PATH': os.pathsep.join(map(str, folders))}):
            return cli.path_report()

    def test_duplicates_are_listed_in_path_order_with_their_identity(self):
        old, new = released('0.1.0'), released('9.0.0')
        (a, first), (b, second), (c, third) = (self.install_fake('old 舊', old), self.install_fake('new', new, npm=True),
                                               self.install_fake('same', Path(CORE.__file__).read_bytes()))
        report = self.report(a, b, a, 'relative', c)
        self.assertEqual([(i['command'], i['version'], i['coreSha256'], i['comparedWithThisCli']) for i in report['installations']], [
            (str(first), '0.1.0', CORE.digest(old), 'older'), (str(second), '9.0.0', CORE.digest(new), 'newer'),
            (str(third), CORE.VERSION, CORE.digest(Path(CORE.__file__).read_bytes()), 'same')])
        self.assertTrue(report['duplicates'])
        text = '\n'.join(report['warnings'])
        self.assertIn('3 dune commands are on PATH', text)
        self.assertIn('is not this CLI (older', text)
        self.assertIn('keeps its own behaviour', text)

    def test_one_matching_command_has_no_warning(self):
        folder, _ = self.install_fake('same', Path(CORE.__file__).read_bytes())
        report = self.report(folder)
        self.assertEqual((report['duplicates'], report['warnings']), (False, []))

    def test_an_unidentified_command_is_reported_not_guessed(self):
        folder, launcher = self.install_fake('empty', None)
        item, = self.report(folder)['installations']
        self.assertEqual((item['command'], item['version'], item['comparedWithThisCli']), (str(launcher), None, 'unresolved'))

    def test_the_running_cli_reports_its_absolute_identity(self):
        running = self.report()['running']
        self.assertEqual((running['version'], running['coreSha256']), (CORE.VERSION, CORE.digest(Path(CORE.__file__).read_bytes())))
        for key in ('core', 'interpreter', 'launcher'):
            self.assertTrue(Path(running[key]).is_absolute(), key)
        self.assertIn(running['distribution']['kind'], ('source', 'pip', 'npm'))


class Tracking(Dune):
    def state(self):
        return cli.adapter_tracking(self.repo)

    def check_ignored(self, source, pattern):
        ignore = {p: p.read_bytes() for p in self.repo.rglob('.gitignore')}
        preview = self.ok('init', '--project', self.repo, '--skip', 'evidence', tty=False)
        self.assertRegex(preview, r'WARNING git: \.dune-hook\.json is ignored by ')
        self.assertIn(f'`{pattern}`', preview)
        self.assertFalse((self.repo / '.dune-hook.json').exists())
        written = json.loads(self.init(None, '--skip', 'evidence').splitlines()[-1])['tracking']
        self.assertEqual((written['ignored'], written['tracked'], written['policyHistoryAvailable'], written['policyRollbackAvailable']),
                         (True, False, False, False))
        self.assertTrue(written['ignoreRule']['source'].replace('\\', '/').endswith(source), written)
        self.assertEqual(written['ignoreRule']['pattern'], pattern)
        self.assertEqual({p: p.read_bytes() for p in self.repo.rglob('.gitignore')}, ignore, 'ignore files are never edited for the adapter')
        return written

    def test_root_wildcard_with_its_rule_and_source(self):
        self.write('.gitignore', '# deny by default\n/*\n!/src/\n!/.gitignore\n')
        self.assertEqual(self.check_ignored('.gitignore', '/*')['ignoreRule']['line'], 2)
        self.assertTrue(json.loads(self.ok('diagnose', '--project', self.repo))['deployment']['tracking']['ignored'])

    def test_git_exclude(self):
        (self.repo / '.git/info').mkdir(exist_ok=True)
        (self.repo / '.git/info/exclude').write_text('.dune-*\n', encoding='utf-8')
        self.check_ignored('.git/info/exclude', '.dune-*')

    def test_nested_gitignore_does_not_reach_the_root_adapter(self):
        self.write('src/.gitignore', '*\n')
        state = self.state()
        self.assertEqual((state['ignored'], state['ignoreRule']), (False, None))

    def test_an_exception_after_a_wildcard_keeps_the_adapter_trackable(self):
        self.write('.gitignore', '/*\n!/.dune-hook.json\n')
        state = self.state()
        self.assertEqual((state['ignored'], state['ignoreRule']), (False, None))

    def test_untracked_then_staged_then_committed(self):
        self.assertIn('git: .dune-hook.json is not tracked by Git yet', self.init())
        self.assertFalse(self.state()['tracked'])
        self.git('add', '.dune-hook.json')
        state = self.state()
        self.assertEqual((state['tracked'], state['committedAtHead'], state['policyHistoryAvailable']), (True, False, False))
        self.commit('adapter')
        state = self.state()
        self.assertEqual((state['tracked'], state['committedAtHead'], state['policyHistoryAvailable'], state['policyRollbackAvailable']),
                         (True, True, True, True))
        self.assertEqual(len(lifecycle.history(self.repo)['entries']), 1)

    def test_tracked_adapter_that_matches_a_pattern(self):
        self.write('.gitignore', '/.dune-hook.json\n')
        self.init()
        self.git('add', '-f', '.dune-hook.json')
        self.commit('forced')
        state = self.state()
        self.assertEqual((state['tracked'], state['ignored'], state['policyHistoryAvailable']), (True, False, True))
        self.assertEqual(state['ignoreRule']['pattern'], '/.dune-hook.json')
        self.assertIn('tracked although', state['message'])

    def test_tracking_errors_are_not_untracked_or_missing_history(self):
        real = subprocess.run
        for operation in ('ls-files', 'rev-parse', 'ls-tree', 'log'):
            def fail_one(cmd, **options):
                if operation in cmd:
                    return subprocess.CompletedProcess(cmd, 128, b'', b'unavailable')
                return real(cmd, **options)
            with self.subTest(operation=operation), patch.object(cli.subprocess, 'run', fail_one):
                with self.assertRaisesRegex(ValueError, 'unknown'):
                    self.state()

    def test_diagnose_reports_tracking_before_adapter_creation(self):
        self.write('.gitignore', '/.dune-hook.json\n')
        deployment = json.loads(self.ok('diagnose', '--project', self.repo))['deployment']
        self.assertEqual(deployment['adapter'], 'absent')
        self.assertTrue(deployment['tracking']['ignored'])

    def test_a_repository_without_commits(self):
        fresh = self.make_repo(self.directory / 'fresh', commit=False)
        state = cli.adapter_tracking(fresh)
        self.assertEqual((state['tracked'], state['committedAtHead'], state['policyHistoryAvailable']), (False, False, False))


TEXT = '禁止新增註解。功蓋許 🚀'


class Encoding(Dune):
    """Real child processes: only a redirected stream shows what a reader receives."""
    ENVIRONMENTS = {'nothing set': {}, 'cp950 host': {'PYTHONIOENCODING': 'cp950'}, 'ascii host': {'PYTHONIOENCODING': 'ascii'},
                    'utf-8 mode': {'PYTHONUTF8': '1'}, 'C locale': {'LC_ALL': 'C'}}

    def setUp(self):
        super().setUp()
        self.named = self.make_repo(self.directory / '專案 功蓋許')
        CORE.save(self.named / '.dune-hook.json', {'schemaVersion': 1, 'rules': {'sha256': {'README.md': ZERO}}})

    def environment(self, extra):
        base = {k: v for k, v in os.environ.items() if k not in ('PYTHONUTF8', 'PYTHONIOENCODING')}
        return {**base, 'PYTHONPATH': str(ROOT / 'src'), **extra}

    def run_cli(self, extra, *args):
        return subprocess.run([sys.executable, '-m', 'dune_hooks.cli', *map(str, args), '--home', str(self.home)], cwd=self.directory,
                              env=self.environment(extra), capture_output=True, stdin=subprocess.DEVNULL, timeout=60)

    def proposal(self):
        from dune_hooks import proposals
        live = proposals.discover(self.named, self.home)
        value = {'schemaVersion': 1, 'originalRequirement': TEXT, 'objective': TEXT, 'action': 'unsupported', 'rule': 'java-check',
                 'analyzer': '候選工具', 'ruleContract': None, 'language': 'Java', 'include': [], 'exclude': [],
                 'approvedBaseline': None, 'behavior': 'unsupported', 'proposedConfiguration': None, 'previousPolicy': live['policy'],
                 'proposedPolicy': live['policy'], 'compatibility': 'none', 'positiveExamples': [{'source': 'x', 'expected': 'unsupported'}],
                 'negativeControls': [{'mutation': 'x', 'expectedFailure': 'y'}], 'limitations': ['x'], 'requiredApproval': True,
                 'project': str(self.named), 'adapterDigest': live['adapterDigest'], 'capabilitiesDigest': live['capabilitiesDigest'],
                 'changeReasons': {}}
        path = self.directory / 'proposal.json'
        CORE.save(path, value)
        return path

    def test_both_console_entry_points_redirect_json_and_errors(self):
        for module in ('core', 'cli'):
            for encoding in ('cp950', 'cp1252', 'ascii', 'utf-8', 'utf-16'):
                with self.subTest(module=module, encoding=encoding):
                    def invoke(*args):
                        entry = f'from dune_hooks.{module} import main; raise SystemExit(main())'
                        return subprocess.run([sys.executable, '-B', '-c', entry, 'diagnose', '--home', str(self.home),
                                               *map(str, args)], env=self.environment({'PYTHONIOENCODING': encoding}),
                                              cwd=self.directory, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
                    result = invoke('--project', self.named)
                    self.assertEqual((result.returncode, result.stderr), (0, b''))
                    self.assertTrue(result.stdout.isascii())
                    self.assertEqual(json.loads(result.stdout.decode('utf-8'))['project']['root'], str(self.named))
                    bad = invoke('--專案錯誤')
                    self.assertEqual((bad.returncode, bad.stdout), (2, b''))
                    self.assertIn('專案錯誤'.encode('utf-8'), bad.stderr)
                    self.assertIn('專案錯誤', bad.stderr.decode('utf-8'))
                    error = invoke('--project', self.named / '不存在')
                    self.assertEqual(error.returncode, 1)
                    if module == 'core':
                        self.assertEqual(error.stderr, b'')
                        self.assertIn('No Git project', str(json.loads(error.stdout.decode('utf-8'))))
                    else:
                        self.assertEqual(error.stdout, b'')
                        self.assertIn('不存在', error.stderr.decode('utf-8'))

    def test_json_is_ascii_safe_utf8_in_every_environment(self):
        path = self.proposal()
        for label, extra in self.ENVIRONMENTS.items():
            with self.subTest(environment=label):
                result = self.run_cli(extra, 'policy', 'review', '--project', self.named, '--proposal', path)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(result.stdout.isascii(), 'any host code page must decode the document identically')
                value = json.loads(result.stdout.decode('utf-8'))
                self.assertEqual((value['missingCapability'], value['discovery']['project']), (TEXT, str(self.named)))

    def test_text_output_is_utf8_in_every_environment(self):
        other = self.make_repo(self.directory / '預覽 許')
        for label, extra in self.ENVIRONMENTS.items():
            with self.subTest(environment=label):
                result = self.run_cli(extra, 'init', '--project', other, '--write', '--skip', 'evidence')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(str(other), result.stdout.decode('utf-8', 'replace'))
                failed = self.run_cli(extra, 'diagnose', '--project', self.directory / '不存在')
                self.assertEqual(failed.returncode, 1)
                self.assertIn('不存在', failed.stderr.decode('utf-8', 'replace'))
                (other / '.dune-hook.json').unlink()

    def test_redirected_error_is_separate_from_json(self):
        for encoding in ('cp950', 'utf-8'):
            proc = self.run_cli({'PYTHONIOENCODING': encoding}, 'diagnose', '--project', self.named / '不存在')
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(proc.stdout, b'')
            self.assertTrue(proc.stderr.decode('utf-8').strip())

    def test_python_text_capture_with_the_host_code_page(self):
        for encoding in ('utf-8', 'cp950', 'cp1252'):
            with self.subTest(reader=encoding):
                out = self.run_cli({}, 'diagnose', '--project', self.named).stdout.decode(encoding)
                self.assertEqual(json.loads(out)['project']['root'], str(self.named))

    @unittest.skipUnless(shutil.which('pwsh'), 'PowerShell 7 required')
    def test_powershell_pipeline_with_a_cp950_reader(self):
        script = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::GetEncoding(950); "
                  "$v = & $env:FIX_PYTHON -m dune_hooks.cli diagnose --project $env:FIX_REPO --home $env:FIX_HOME | ConvertFrom-Json; "
                  "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($v.project.root))")
        extra = {'FIX_PYTHON': sys.executable, 'FIX_REPO': str(self.named), 'FIX_HOME': str(self.home)}
        # A hidden console of its own, so the code page of the console running the tests is never changed.
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        result = subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command', script], env=self.environment(extra),
                                capture_output=True, stdin=subprocess.DEVNULL, timeout=60, creationflags=flags)
        self.assertEqual(result.returncode, 0, result.stderr)
        import base64
        self.assertEqual(base64.b64decode(result.stdout.strip()).decode('utf-8'), str(self.named))


if __name__ == '__main__':
    unittest.main()
