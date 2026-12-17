"""Stage 5 rule lifecycle: read-only history, comparison, compatibility and schema 2 proposals.

Fixtures are isolated Git repositories and synthetic Dune homes. Nothing here runs a model,
a native agent or a project program, and no approval is ever granted except by the typed
`dune approve` fixture step that some tests perform on purpose.
"""
import copy
import json
import os
import re
import subprocess
from unittest.mock import patch

from test_dune_cli import Dune
from test_seed import CORE, ROOT
from dune_hooks import lifecycle, proposals

SOURCE_RULES = ('comments', 'restrictedApis', 'exceptionHandlers', 'restrictedDelays')
REASON = 'Reviewed with the owner for this lifecycle test'


def link_directory(link, target):
    """A directory link without special privileges: symlink, or a junction on Windows."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if os.name != 'nt':
            raise
        subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(link), str(target)],
                       check=True, capture_output=True, timeout=30)


class Fixture(Dune):
    def setUp(self):
        super().setUp()
        self.base = self.git('rev-parse', 'HEAD')

    def commit_rules(self, rules, message='adapter'):
        self.save({'schemaVersion': 1, 'rules': rules} if rules is not None else None)
        self.commit(message)
        return self.git('rev-parse', 'HEAD')

    def save(self, value):
        path = self.repo / '.dune-hook.json'
        if value is None:
            path.unlink()
        else:
            path.write_text(json.dumps(value), encoding='utf-8')

    def chain(self):
        """c1 comments; c2 adds a weaker delay rule; c3 strengthens it; c4 removes it."""
        weak = {'base': self.base, 'exclude': ['legacy/*']}
        strong = {'base': self.base}
        self.c = [self.commit_rules({'comments': {'base': self.base}}, 'c1'),
                  self.commit_rules({'comments': {'base': self.base}, 'restrictedDelays': weak}, 'c2'),
                  self.commit_rules({'comments': {'base': self.base}, 'restrictedDelays': strong}, 'c3'),
                  self.commit_rules({'comments': {'base': self.base}}, 'c4')]
        self.weak, self.strong = weak, strong

    def policy(self, operation, *args):
        code, out, err = self.dune('policy', operation, '--project', self.repo, *args)
        self.assertEqual(code, 0, err + out)
        return json.loads(out)

    def refused(self, operation, *args):
        code, out, err = self.dune('policy', operation, '--project', self.repo, *args)
        self.assertEqual((code, out), (1, ''), err)
        return err

    def tree(self, *roots):
        return {path: path.read_bytes() for root in roots for path in root.rglob('*') if path.is_file()}

    def proposal(self, action, rule, configuration, commit, reasons=None, version=2):
        live = proposals.discover(self.repo, self.home)
        previous = live['policy']
        proposed = copy.deepcopy(previous)
        if configuration is None:
            proposed['rules'].pop(rule)
            if not proposed['rules']:
                proposed.pop('rules')
        else:
            proposed.setdefault('rules', {})[rule] = configuration
        effective = configuration if configuration is not None else previous['rules'][rule]
        source = rule in SOURCE_RULES
        value = {
            'schemaVersion': version, 'originalRequirement': 'Keep delay governance reviewable',
            'objective': 'Manage the lifecycle of one rule', 'action': action, 'rule': rule,
            'analyzer': 'builtin', 'ruleContract': live['capabilities'][rule]['contract'],
            'language': proposals.LANGUAGES[rule],
            'include': effective.get('include', ['*']) if source else [],
            'exclude': effective.get('exclude', []) if source else [],
            'approvedBaseline': effective.get('base') if source else None,
            'behavior': proposals.BEHAVIOR[rule], 'proposedConfiguration': configuration,
            'previousPolicy': previous, 'proposedPolicy': proposed, 'compatibility': 'Edits need reapproval',
            'positiveExamples': [{'source': 'import time\ntime.sleep(1)', 'expected': 'violation'}],
            'negativeControls': [{'mutation': 'ignore history', 'expectedFailure': 'history fixture fails'}],
            'limitations': ['History is evidence of bytes, not intent'], 'requiredApproval': True,
            'project': str(self.repo), 'adapterDigest': live['adapterDigest'],
            'capabilitiesDigest': live['capabilitiesDigest'],
            'changeReasons': {key: REASON for key in (reasons or [])}}
        if version == 2:
            value['history'] = {'commit': commit} if commit else None
        return value

    def review(self, value):
        return proposals.review(self.repo, self.home, value)

    def registered_core(self, text, agent='claude'):
        """Register a synthetic installed Core under the correct release folder name."""
        folder = self.home / 'releases' / CORE.digest(text.encode('utf-8'))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'core.py').write_bytes(text.encode('utf-8'))
        manifest = self.home / 'installation.json'
        state = CORE.read_json(manifest, {'schemaVersion': 1, 'agents': {}})
        state['agents'][agent] = {'path': str(self.directory / 'agent.json'), 'handler': {}, 'core': str(folder / 'core.py')}
        CORE.save(manifest, state)
        return folder / 'core.py'


class History(Fixture):
    def test_history_lists_adapter_commits_newest_first_and_is_read_only(self):
        self.chain()
        before = self.tree(self.repo)
        result = self.policy('history')
        self.assertEqual([e['commit'] for e in result['entries']], self.c[::-1])
        self.assertEqual([e['subject'] for e in result['entries']], ['c4', 'c3', 'c2', 'c1'])
        self.assertEqual(set(result['entries'][1]['rules']), {'comments', 'restrictedDelays'})
        self.assertEqual(result['head'], self.c[3])
        self.assertEqual(result['writes'], 'none')
        self.assertFalse(result['approvalGranted'])
        self.assertEqual(self.tree(self.repo), before)
        self.assertFalse(self.home.exists())

    def test_rule_filter_reports_added_modified_removed_and_skips_the_rest(self):
        self.chain()
        entries = self.policy('history', '--rule', 'restrictedDelays')['entries']
        self.assertEqual([(e['subject'], e['ruleChange']) for e in entries],
                         [('c4', 'removed'), ('c3', 'modified'), ('c2', 'added')])
        comments = self.policy('history', '--rule', 'comments')['entries']
        self.assertEqual([(e['subject'], e['ruleChange']) for e in comments], [('c1', 'added')])

    def test_max_count_boundaries(self):
        self.chain()
        one = self.policy('history', '--max-count', '1')
        self.assertEqual(len(one['entries']), 1)
        self.assertTrue(one['mayBeTruncated'])
        full = self.policy('history', '--max-count', '500')
        self.assertEqual((len(full['entries']), full['mayBeTruncated']), (4, False))
        for value in ('0', '501', '-1'):
            self.assertIn('max-count', self.refused('history', '--max-count', value))
        for value in (True, 1.5, '3'):
            with self.assertRaisesRegex(ValueError, 'max-count'):
                lifecycle.history(self.repo, None, value)
        with self.assertRaisesRegex(ValueError, 'Unknown rule'):
            lifecycle.history(self.repo, 'complexity')

    def test_deleted_invalid_and_unselected_entries_are_reported_not_hidden(self):
        self.chain()
        (self.repo / '.dune-hook.json').write_text('{', encoding='utf-8')
        self.commit('broken')
        self.save(None)
        self.commit('deleted')
        entries = self.policy('history')['entries']
        self.assertEqual([(e['subject'], e['adapter']['status']) for e in entries[:2]],
                         [('deleted', 'absent'), ('broken', 'invalid')])
        self.assertIsNone(entries[0]['adapter']['sha256'])
        self.assertTrue(entries[1]['adapter']['message'])
        self.assertEqual(entries[2]['adapter']['status'], lifecycle.VALID)

    def test_adapter_path_that_is_not_a_file_is_listed_as_invalid(self):
        self.chain()
        (self.repo / '.dune-hook.json').unlink()
        self.write('.dune-hook.json/inner.txt', 'x')
        self.commit('directory')
        entries = self.policy('history')['entries']
        self.assertEqual((entries[0]['subject'], entries[0]['adapter']['status']), ('directory', 'invalid'))
        self.assertIn('not a regular file', entries[0]['adapter']['message'])
        self.assertEqual(entries[1]['adapter']['status'], lifecycle.VALID)
        self.assertEqual(self.policy('history', '--rule', 'comments')['entries'][-1]['subject'], 'c1')

    def test_working_tree_index_and_head_are_separate(self):
        self.chain()
        (self.repo / '.dune-hook.json').write_text(json.dumps({'schemaVersion': 1, 'timeout': 9, 'rules': {
            'comments': {'base': self.base}}}), encoding='utf-8')
        self.git('add', '.dune-hook.json')
        (self.repo / '.dune-hook.json').write_text(json.dumps({'schemaVersion': 1, 'timeout': 8, 'rules': {
            'comments': {'base': self.base}}}), encoding='utf-8')
        result = self.policy('history')
        digests = {result['workingTree']['sha256'], result['index']['sha256'], result['entries'][0]['adapter']['sha256']}
        self.assertEqual(len(digests), 3)

    def test_repository_without_commits(self):
        empty = self.make_repo(self.directory / 'empty', commit=False)
        result = lifecycle.history(empty)
        self.assertEqual((result['entries'], result['head']), ([], None))
        self.assertEqual(lifecycle.last_selected(empty, 'comments'), None)

    def test_deleted_history_entry_status_is_absent(self):
        self.chain()
        self.save(None)
        self.commit('deleted')
        self.assertEqual(lifecycle.walk(self.repo, 5)[0]['state']['status'], 'absent')
        self.assertEqual(lifecycle.parse(None)['status'], 'absent')


class Compare(Fixture):
    def test_commit_to_working_tree_and_between_commits(self):
        self.chain()
        result = self.policy('compare', '--from', self.c[1], '--to', self.c[2])
        self.assertEqual(result['rules']['restrictedDelays']['change'], 'modified')
        self.assertEqual(result['rules']['restrictedDelays']['fields'], [{'field': 'exclude', 'before': ['legacy/*']}])
        self.assertEqual(result['reviewSignals'], [])
        reverse = self.policy('compare', '--from', self.c[2], '--to', self.c[1])
        self.assertEqual([s['signal'] for s in reverse['reviewSignals']], ['exclude-added'])
        self.assertIn('-    "restrictedDelays"', self.policy('compare', '--from', self.c[2])['diff'])
        self.assertEqual(self.policy('compare', '--from', self.c[2])['rules']['restrictedDelays']['change'], 'removed')
        self.assertFalse(result['approvalGranted'])
        self.assertFalse(result['historicalApprovalApplies'])

    def test_identical_and_line_ending_only_differences(self):
        self.chain()
        same = self.policy('compare', '--from', self.c[3])
        self.assertTrue(same['identical'])
        text = (self.repo / '.dune-hook.json').read_bytes()
        (self.repo / '.dune-hook.json').write_bytes(json.dumps(json.loads(text), indent=2).replace('\n', '\r\n').encode())
        crlf = self.policy('compare', '--from', self.c[3])
        self.assertTrue(crlf['identical'])
        self.assertNotEqual(crlf['from']['sha256'], crlf['to']['sha256'])

    def test_comparison_is_type_exact(self):
        self.assertEqual(lifecycle.change_kind({'a': 1}, {'a': 1.0}), 'modified')
        self.assertEqual(lifecycle.change_kind({'a': 1}, {'a': True}), 'modified')
        self.assertEqual(lifecycle.change_kind({'a': [1]}, {'a': [1]}), 'unchanged')
        self.assertEqual(lifecycle.change_kind(None, None), 'unchanged')
        self.assertEqual(lifecycle.field_changes({'a': 1}, {'a': 1.0}), [{'field': 'a', 'before': 1, 'after': 1.0}])

    def test_review_signals_are_informational_hints(self):
        weak = {'base': 'b' * 40, 'include': ['*'], 'exclude': ['x/*'], 'apis': ['eval']}
        strong = {'base': 'a' * 40, 'apis': ['eval', 'exec']}
        names = lambda before, after, rule='restrictedApis': {s['signal'] for s in lifecycle.signals(rule, before, after)}
        self.assertEqual(names(strong, weak), {'base-changed', 'exclude-added', 'apis-removed'})
        self.assertEqual(names(weak, strong), {'base-changed'})
        self.assertEqual(names({'base': 'a' * 40, 'onUnchecked': 'block'}, {'base': 'a' * 40}, 'comments'),
                         {'on-unchecked-relaxed'})
        self.assertEqual(names({'a': 'x' * 64, 'b': 'y' * 64}, {'a': 'z' * 64}, 'sha256'), {'pins-removed', 'pins-changed'})
        self.assertEqual(names({'base': 'a' * 40}, {'base': 'a' * 40, 'include': ['src/*']}, 'comments'), {'include-changed'})
        self.assertEqual(names(None, {'base': 'a' * 40}), {'rule-added'})
        self.assertEqual(names({'base': 'a' * 40}, None), {'rule-removed'})
        self.assertEqual(names([1], [2], 'evidence'), {'evidence-changed'})

    def test_other_adapter_fields_are_reported(self):
        self.chain()
        self.save({'schemaVersion': 1, 'timeout': 9, 'rules': {'comments': {'base': self.base}}})
        result = self.policy('compare', '--from', self.c[3])
        self.assertEqual(result['otherFields'], [{'field': 'timeout', 'after': 9}])
        self.assertFalse(result['identical'])

    def test_rejected_revisions_and_invalid_adapters(self):
        self.chain()
        target = self.directory / 'evil.txt'
        for revision in ('--output=' + str(target), '-n', '', 'no-such-revision', 'HEAD:.dune-hook.json'):
            with self.subTest(revision=revision), self.assertRaises(ValueError):
                lifecycle.compare(self.repo, revision)
        error = self.refused('compare', '--from=--output=' + str(target))
        self.assertIn('not an option', error)
        self.assertFalse(target.exists())
        (self.repo / '.dune-hook.json').write_text(json.dumps({'schemaVersion': 1, 'timeout': 1.0}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'invalid'):
            lifecycle.compare(self.repo, self.c[0])
        self.assertIn('requires --from', self.refused('compare'))

    def test_comparison_is_read_only(self):
        self.chain()
        before = self.tree(self.repo)
        self.policy('compare', '--from', self.c[0], '--to', self.c[3])
        self.assertEqual(self.tree(self.repo), before)
        self.assertFalse(self.home.exists())


class Inspect(Fixture):
    def approve(self, agent='claude'):
        self.ok('approve', '--agent', agent, '--project', self.repo, answers=['approve'])

    def test_supported_selected_committed_and_history_are_distinct(self):
        self.chain()
        self.save({'schemaVersion': 1, 'rules': {'restrictedApis': {'base': self.base}}})
        report = self.policy('inspect')
        rules = report['rules']
        self.assertEqual({n: r['supported'] for n, r in rules.items()},
                         {n: r['contract'] for n, r in CORE.RULES.items()})
        self.assertEqual(rules['restrictedApis']['committedAtHead'], 'selected-not-committed')
        self.assertEqual(rules['comments']['committedAtHead'], 'committed-not-selected')
        self.assertEqual(rules['sha256']['committedAtHead'], 'not-selected')
        self.assertFalse(rules['comments']['selected'])
        self.assertEqual(rules['comments']['lastSelectedInHistory']['commit'], self.c[3])
        past = rules['restrictedDelays']['lastSelectedInHistory']
        self.assertEqual(past['commit'], self.c[2])
        self.assertEqual(past['configurationSha256'], lifecycle.rule_digest(self.strong))
        self.assertNotIn('lastSelectedInHistory', rules['restrictedApis'])
        self.assertFalse(report['approvalGranted'])
        self.assertFalse(report['historicalApprovalApplies'])
        self.assertEqual(report['approval']['claude']['status'], 'missing')

    def test_identical_and_different_configurations(self):
        self.chain()
        self.assertEqual(self.policy('inspect')['rules']['comments']['committedAtHead'], 'identical')
        self.save({'schemaVersion': 1, 'rules': {'comments': {'base': self.base, 'exclude': ['x/*']}}})
        self.assertEqual(self.policy('inspect')['rules']['comments']['committedAtHead'], 'different')

    def test_inspection_is_read_only_and_creates_no_home(self):
        self.chain()
        before = self.tree(self.repo)
        self.policy('inspect')
        self.policy('compat')
        self.assertEqual(self.tree(self.repo), before)
        self.assertFalse(self.home.exists())

    def test_missing_adapter_is_reported(self):
        self.chain()
        self.save(None)
        report = self.policy('inspect')
        self.assertEqual(report['adapter']['workingTree']['status'], 'absent')
        self.assertTrue(all(not r['selected'] for r in report['rules'].values()))
        self.assertTrue(report['approval']['claude']['status'].startswith('unavailable'))

    def test_approval_follows_the_current_proof_never_history(self):
        self.chain()
        self.approve()
        self.assertEqual(self.policy('inspect')['approval']['claude']['status'], 'current')
        state_a = (self.repo / '.dune-hook.json').read_bytes()
        self.save({'schemaVersion': 1, 'timeout': 7, 'rules': {'comments': {'base': self.base}}})
        self.commit('B')
        second = self.git('rev-parse', 'HEAD')
        self.approve()
        (self.repo / '.dune-hook.json').write_bytes(state_a)
        report = self.policy('inspect')['approval']['claude']
        self.assertEqual(report['status'], 'stale: adapter, checker or guidance changed')
        self.assertFalse(report['workingTreeAdapterMatchesRecord'])
        self.assertEqual(report['adapterDigestMatchesHistoryCommit'], second)
        self.assertEqual(self.policy('compat')['cliApproval']['claude'], 'stale: adapter, checker or guidance changed')
        recorded = (self.home / 'approvals.json').read_bytes()
        self.policy('inspect')
        self.policy('history')
        self.assertEqual((self.home / 'approvals.json').read_bytes(), recorded)

    def test_old_approval_bytes_in_history_are_labelled_not_trusted(self):
        self.chain()
        self.approve()
        self.save({'schemaVersion': 1, 'timeout': 7, 'rules': {'comments': {'base': self.base}}})
        report = self.policy('inspect')['approval']['claude']
        self.assertEqual(report['adapterDigestMatchesHistoryCommit'], self.c[3])
        self.assertTrue(report['status'].startswith('stale'))


class Compatibility(Fixture):
    def setUp(self):
        super().setUp()
        self.chain()
        self.save({'schemaVersion': 1, 'rules': {'comments': {'base': self.base}, 'restrictedApis': {'base': self.base}}})
        self.source = (ROOT / 'src/dune_hooks/core.py').read_text(encoding='utf-8')

    def cores(self):
        return {c['scope']: c for c in self.policy('compat')['installedCores']}

    def test_current_core_is_verified_and_matches_cli(self):
        CORE.install(self.home, 'install', None, self.claude)
        info = self.cores()['global claude']
        self.assertEqual((info['integrity'], info['sameAsCli']), ('verified', True))
        self.assertEqual(info['contracts'], {n: r['contract'] for n, r in CORE.RULES.items()})
        self.assertEqual(info['adapterSchema'], CORE.ADAPTER_SCHEMA)

    def test_older_core_changes_the_predicted_proof(self):
        self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        old = self.source.replace("'comments': {'contract': 2,", "'comments': {'contract': 1,", 1)
        self.assertNotEqual(old, self.source)
        self.registered_core(old)
        report = self.policy('compat')
        info = report['installedCores'][0]
        self.assertEqual(info['contracts']['comments'], 1)
        self.assertEqual(info['predictedApproval'], 'stale')
        self.assertEqual(report['cliApproval']['claude'], 'current')
        commands = [step['command'] for step in report['upgradePlan']]
        self.assertEqual(commands[0], 'dune update --check --all')
        self.assertIn('dune update --all', commands)
        self.assertFalse(report['commandsExecuted'])

    def test_core_without_a_selected_rule_is_incompatible(self):
        old = self.source.replace("         'restrictedApis': {'contract': 1, 'modes': MODES},\n", '', 1)
        self.assertNotEqual(old, self.source)
        self.registered_core(old)
        info = self.policy('compat')['installedCores'][0]
        self.assertEqual(info['predictedApproval'], 'incompatible: installed Core does not support restrictedApis')

    def test_tampered_missing_outside_and_unparseable_cores_are_never_compatible(self):
        path = self.registered_core(self.source)
        path.write_bytes(path.read_bytes() + b'\n# tampered\n')
        info = self.policy('compat')['installedCores'][0]
        self.assertEqual((info['integrity'], info['predictedApproval']), ('tampered', 'unknown'))
        self.assertIsNone(info['contracts'])
        path.unlink()
        self.assertEqual(self.policy('compat')['installedCores'][0]['integrity'], 'missing')
        elsewhere = self.directory / 'elsewhere' / 'core.py'
        elsewhere.parent.mkdir()
        elsewhere.write_text(self.source, encoding='utf-8')
        manifest = self.home / 'installation.json'
        state = CORE.read_json(manifest)
        state['agents']['claude']['core'] = str(elsewhere)
        CORE.save(manifest, state)
        self.assertEqual(self.policy('compat')['installedCores'][0]['integrity'], 'outside-releases')
        for text in ('RULES = (', 'ADAPTER_SCHEMA = 1\nRULES = {"a": {"contract": VALUE}}\n', 'VERSION = 1\n'):
            self.registered_core(text)
            info = self.policy('compat')['installedCores'][0]
            self.assertTrue(info['integrity'].startswith('unparseable'), text)
            self.assertEqual(info['predictedApproval'], 'unknown')

    def test_linked_release_folder_is_resolved_not_trusted_lexically(self):
        data = self.source.encode('utf-8')
        digest = CORE.digest(data)
        real = self.directory / 'real' / digest
        real.mkdir(parents=True)
        (real / 'core.py').write_bytes(data)
        (self.home / 'releases').mkdir(parents=True)
        link_directory(self.home / 'releases' / digest, real)
        CORE.save(self.home / 'installation.json', {'schemaVersion': 1, 'agents': {'claude': {
            'path': str(self.directory / 'agent.json'), 'handler': {},
            'core': str(self.home / 'releases' / digest / 'core.py')}}})
        info = self.policy('compat')['installedCores'][0]
        self.assertEqual((info['integrity'], info['predictedApproval']), ('outside-releases', 'unknown'))
        self.assertIsNone(info['contracts'])
        self.assertEqual(lifecycle.parse_core(data)[1], CORE.ADAPTER_SCHEMA)

    def test_unlinked_release_folder_is_verified(self):
        self.registered_core(self.source)
        self.assertEqual(self.policy('compat')['installedCores'][0]['integrity'], 'verified')

    def test_invalid_manifest_is_refused(self):
        self.home.mkdir()
        (self.home / 'installation.json').write_text('[]', encoding='utf-8')
        self.assertIn('Invalid installation manifest', self.refused('compat'))

    def test_upgrade_plan_lists_but_never_runs_commands(self):
        self.registered_core(self.source.replace("'comments': {'contract': 2,", "'comments': {'contract': 1,", 1))
        before = self.tree(self.home)
        plan = self.policy('compat')['upgradePlan']
        self.assertIn('dune approve --agent claude', ' '.join(step['command'] for step in plan))
        self.assertTrue(all(step['authorization'] for step in plan))
        self.assertEqual(self.tree(self.home), before)
        self.assertFalse((self.home / 'approvals.json').exists())

    def test_parse_core_reads_the_real_core(self):
        contracts, schema = lifecycle.parse_core(self.source.encode('utf-8'))
        self.assertEqual(contracts, {n: r['contract'] for n, r in CORE.RULES.items()})
        self.assertEqual(schema, CORE.ADAPTER_SCHEMA)


class Proposals(Fixture):
    def test_schema_one_is_accepted_unchanged_and_has_no_lifecycle_actions(self):
        self.chain()
        value = self.proposal('add', 'restrictedDelays', self.strong, None, version=1)
        self.assertNotIn('history', value)
        self.assertTrue(self.review(value)['enforceable'])
        value = self.proposal('restore', 'restrictedDelays', self.strong, None, version=1)
        with self.assertRaisesRegex(ValueError, 'Unknown proposal action'):
            self.review(value)
        value = self.proposal('add', 'restrictedDelays', self.strong, None, version=1)
        value['history'] = None
        with self.assertRaisesRegex(ValueError, 'schema 1 exactly'):
            self.review(value)

    def test_schema_and_history_shape(self):
        self.chain()
        for version in (3, 0, True, '2', 2.0):
            value = self.proposal('add', 'restrictedDelays', self.strong, None)
            value['schemaVersion'] = version
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, 'Unsupported proposal schema'):
                self.review(value)
        value = self.proposal('add', 'restrictedDelays', self.strong, None)
        value['history'] = {'commit': self.c[2]}
        with self.assertRaisesRegex(ValueError, 'history is valid only'):
            self.review(value)
        missing = self.proposal('restore', 'restrictedDelays', self.strong, None)
        with self.assertRaisesRegex(ValueError, 'exactly history.commit'):
            self.review(missing)
        for extra in ({'commit': self.c[2], 'note': 'x'}, {}, [self.c[2]], 'x'):
            value = self.proposal('restore', 'restrictedDelays', self.strong, self.c[2])
            value['history'] = extra
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, 'exactly history.commit'):
                self.review(value)
        value = self.proposal('add', 'restrictedDelays', self.strong, None)
        del value['history']
        with self.assertRaisesRegex(ValueError, 'schema 2 exactly'):
            self.review(value)

    def test_disable_then_restore_round_trip(self):
        self.chain()
        self.save({'schemaVersion': 1, 'rules': {'comments': {'base': self.base}, 'restrictedDelays': self.strong}})
        self.commit('selected again')
        head = self.git('rev-parse', 'HEAD')
        disable = self.proposal('disable', 'restrictedDelays', None, head, ['disable'])
        result = self.review(disable)
        self.assertEqual(result['lifecycle']['restorePoint'], head)
        self.assertEqual(result['explicitReviewReasons'], {'disable': REASON})
        self.assertFalse(result['approvalGranted'])
        self.assertFalse(result['historicalApprovalApplies'])
        self.assertFalse(result['configurationApplied'])
        self.assertIn('-    "restrictedDelays"', result['diff'])
        self.assertIn('restrictedDelays', self.adapter()['rules'])
        self.save(disable['proposedPolicy'])
        self.commit('disabled')
        restore = self.proposal('restore', 'restrictedDelays', self.strong, head, ['restore'])
        result = self.review(restore)
        self.assertEqual(result['lifecycle']['historyCommit'], head)
        self.assertEqual(result['explicitReviewReasons'], {'restore': REASON})
        self.assertIn('+    "restrictedDelays"', result['diff'])

    def test_disable_requires_reason_head_restore_point_and_committed_rule(self):
        self.chain()
        self.save({'schemaVersion': 1, 'rules': {'comments': {'base': self.base}, 'restrictedDelays': self.strong}})
        self.commit('selected again')
        head = self.git('rev-parse', 'HEAD')
        with self.assertRaisesRegex(ValueError, 'reason required for disable'):
            self.review(self.proposal('disable', 'restrictedDelays', None, head))
        with self.assertRaisesRegex(ValueError, 'committed at HEAD'):
            self.review(self.proposal('disable', 'restrictedDelays', None, self.c[2], ['disable']))
        self.save({'schemaVersion': 1, 'rules': {'comments': {'base': self.base},
                                                 'restrictedDelays': {'base': self.base, 'exclude': ['new/*']}}})
        with self.assertRaisesRegex(ValueError, 'committed at HEAD'):
            self.review(self.proposal('disable', 'restrictedDelays', None, head, ['disable']))
        self.save({'schemaVersion': 1, 'rules': {'comments': {'base': self.base}}})
        value = self.proposal('add', 'restrictedDelays', self.strong, None)
        value.update(action='disable', history={'commit': head}, proposedConfiguration=None)
        with self.assertRaisesRegex(ValueError, 'existing rule'):
            self.review(value)

    def test_disable_of_the_last_rules_only_rule_needs_release_review(self):
        self.commit_rules({'restrictedDelays': {'base': self.base}}, 'only rule')
        head = self.git('rev-parse', 'HEAD')
        with self.assertRaisesRegex(ValueError, 'release'):
            self.review(self.proposal('disable', 'restrictedDelays', None, head, ['disable']))

    def test_restore_must_equal_history_and_target_an_unselected_rule(self):
        self.chain()
        other = {'base': self.base, 'exclude': ['different/*']}
        with self.assertRaisesRegex(ValueError, 'exactly equal the historical'):
            self.review(self.proposal('restore', 'restrictedDelays', other, self.c[2], ['restore', 'exclude']))
        with self.assertRaisesRegex(ValueError, 'does not select this rule'):
            self.review(self.proposal('restore', 'restrictedDelays', self.strong, self.c[0], ['restore']))
        with self.assertRaisesRegex(ValueError, 'reason required for restore'):
            self.review(self.proposal('restore', 'restrictedDelays', self.strong, self.c[2]))
        self.assertTrue(self.review(self.proposal('restore', 'restrictedDelays', self.strong, self.c[2], ['restore']))['enforceable'])
        with self.assertRaisesRegex(ValueError, 'unselected rule'):
            self.review(self.proposal('restore', 'comments', {'base': self.base}, self.c[0], ['restore']))

    def test_restoring_an_older_weaker_configuration_names_each_changed_field(self):
        self.chain()
        value = self.proposal('restore', 'restrictedDelays', self.weak, self.c[1], ['restore'])
        with self.assertRaisesRegex(ValueError, 'reason required for exclude'):
            self.review(value)
        value = self.proposal('restore', 'restrictedDelays', self.weak, self.c[1], ['restore', 'exclude'])
        result = self.review(value)
        self.assertEqual(set(result['explicitReviewReasons']), {'restore', 'exclude'})

    def test_restore_never_moves_the_baseline(self):
        self.chain()
        self.write('later.txt', 'x')
        self.commit_rules({'comments': {'base': self.base}, 'restrictedDelays': {'base': self.git('rev-parse', 'HEAD')}}, 'moved')
        self.commit_rules({'comments': {'base': self.base}}, 'removed again')
        value = self.proposal('restore', 'restrictedDelays', self.strong, self.c[2], ['restore'])
        with self.assertRaisesRegex(ValueError, 'reason required for base'):
            self.review(value)
        self.assertEqual(self.adapter()['rules'], {'comments': {'base': self.base}})

    def test_rollback_modifies_or_removes_to_the_exact_historical_state(self):
        self.chain()
        self.save({'schemaVersion': 1, 'rules': {'comments': {'base': self.base}, 'restrictedDelays': {'base': self.base, 'exclude': ['x/*']}}})
        self.commit('drifted')
        value = self.proposal('rollback', 'restrictedDelays', self.strong, self.c[2], ['rollback'])
        with self.assertRaisesRegex(ValueError, 'reason required for exclude'):
            self.review(value)
        value = self.proposal('rollback', 'restrictedDelays', self.strong, self.c[2], ['rollback', 'exclude'])
        self.assertEqual(set(self.review(value)['explicitReviewReasons']), {'rollback', 'exclude'})
        value = self.proposal('rollback', 'restrictedDelays', None, self.c[0], ['rollback'])
        with self.assertRaisesRegex(ValueError, 'reason required for remove'):
            self.review(value)
        value = self.proposal('rollback', 'restrictedDelays', None, self.c[0], ['rollback', 'remove'])
        self.assertIn('-    "restrictedDelays"', self.review(value)['diff'])
        head = self.git('rev-parse', 'HEAD')
        value = self.proposal('rollback', 'restrictedDelays', {'base': self.base, 'exclude': ['x/*']}, head, ['rollback'])
        with self.assertRaisesRegex(ValueError, 'no rule change'):
            self.review(value)

    def test_rollback_to_absent_state_of_an_absent_rule_is_refused(self):
        self.chain()
        value = self.proposal('add', 'restrictedDelays', self.strong, None)
        value.update(action='rollback', history={'commit': self.c[0]}, proposedConfiguration=None,
                     proposedPolicy=copy.deepcopy(value['previousPolicy']))
        with self.assertRaisesRegex(ValueError, 'already equals'):
            self.review(value)

    def test_history_commit_must_be_a_full_existing_ancestor_commit(self):
        self.chain()
        branch = self.git('branch', '--show-current')
        self.git('checkout', '-b', 'side', self.c[0])
        side = self.commit_rules({'comments': {'base': self.base}, 'restrictedDelays': self.strong}, 'side')
        self.git('checkout', branch)
        self.git('tag', '-a', 'annotated', '-m', 'tag', self.c[2])
        tag = self.git('rev-parse', 'annotated')
        cases = [(side, 'not an ancestor'), (self.c[2][:12], 'full lowercase'), (self.c[2].upper(), 'full lowercase'),
                 ('--output=x', 'full lowercase'), ('0' * 40, 'Unknown revision'), (tag, 'name a commit exactly'),
                 (self.git('rev-parse', 'HEAD^{tree}'), 'Unknown revision')]
        for commit, message in cases:
            value = self.proposal('restore', 'restrictedDelays', self.strong, commit, ['restore'])
            with self.subTest(commit=commit), self.assertRaisesRegex(ValueError, message):
                self.review(value)
        value = self.proposal('restore', 'restrictedDelays', self.strong, self.c[2], ['restore'])
        self.assertTrue(self.review(value)['enforceable'])

    def test_historical_adapter_must_be_valid(self):
        self.chain()
        (self.repo / '.dune-hook.json').write_text('{', encoding='utf-8')
        self.commit('broken')
        broken = self.git('rev-parse', 'HEAD')
        self.save({'schemaVersion': 1, 'rules': {'comments': {'base': self.base}}})
        self.commit('fixed')
        value = self.proposal('restore', 'restrictedDelays', self.strong, broken, ['restore'])
        with self.assertRaisesRegex(ValueError, 'is invalid'):
            self.review(value)

    def test_review_never_writes_policy_or_approvals(self):
        self.chain()
        self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        before = self.tree(self.repo, self.home)
        result = self.review(self.proposal('restore', 'restrictedDelays', self.strong, self.c[2], ['restore']))
        self.assertEqual(self.tree(self.repo, self.home), before)
        self.assertEqual((result['approvalGranted'], result['historicalApprovalApplies'], result['interpretationVerified']),
                         (False, False, False))
        self.assertIn('approved again', result['lifecycle']['approval'])

    def test_schema_two_unsupported_proposal(self):
        self.chain()
        value = self.proposal('add', 'restrictedDelays', self.strong, None)
        value.update(action='unsupported', rule='importBoundaries', analyzer='Existing linter candidate',
                     ruleContract=None, language='Python', include=[], exclude=[], approvedBaseline=None,
                     behavior='unsupported', proposedConfiguration=None, proposedPolicy=value['previousPolicy'])
        result = self.review(value)
        self.assertFalse(result['enforceable'])
        self.assertFalse(result['historicalApprovalApplies'])


class Draft(Fixture):
    def fill(self, draft):
        value = copy.deepcopy(draft['proposal'])
        value.update(originalRequirement='Keep delay governance reviewable', objective='Restore a rule',
                     compatibility='Edits need reapproval',
                     positiveExamples=[{'source': 'import time\ntime.sleep(1)', 'expected': 'violation'}],
                     negativeControls=[{'mutation': 'ignore history', 'expectedFailure': 'fixture fails'}],
                     limitations=['History is evidence of bytes, not intent'],
                     changeReasons={key: REASON for key in draft['requiredChangeReasons']})
        return value

    def test_restore_draft_is_rejected_until_a_human_completes_it(self):
        self.chain()
        draft = self.policy('rollback', '--rule', 'restrictedDelays', '--from', self.c[1])
        self.assertEqual(draft['requiredChangeReasons'], ['restore', 'exclude'])
        self.assertEqual(draft['proposal']['action'], 'restore')
        self.assertEqual(draft['proposal']['history'], {'commit': self.c[1]})
        self.assertEqual(draft['proposal']['schemaVersion'], 2)
        self.assertIn('originalRequirement', draft['requiresHumanText'])
        self.assertFalse(draft['approvalGranted'])
        with self.assertRaises(ValueError):
            proposals.review(self.repo, self.home, draft['proposal'])
        self.assertTrue(proposals.review(self.repo, self.home, self.fill(draft))['enforceable'])

    def test_rollback_draft_modifies_and_removes(self):
        self.chain()
        self.save({'schemaVersion': 1, 'rules': {'comments': {'base': self.base}, 'restrictedDelays': {'base': self.base, 'exclude': ['x/*']}}})
        self.commit('drifted')
        draft = self.policy('rollback', '--rule', 'restrictedDelays', '--from', self.c[2])
        self.assertEqual((draft['proposal']['action'], draft['requiredChangeReasons']), ('rollback', ['rollback', 'exclude']))
        self.assertTrue(proposals.review(self.repo, self.home, self.fill(draft))['enforceable'])
        draft = self.policy('rollback', '--rule', 'restrictedDelays', '--from', self.c[0])
        self.assertEqual(draft['requiredChangeReasons'], ['rollback', 'remove'])
        self.assertIsNone(draft['proposal']['proposedConfiguration'])
        self.assertTrue(proposals.review(self.repo, self.home, self.fill(draft))['enforceable'])

    def test_draft_refuses_noop_unknown_and_missing_inputs(self):
        self.chain()
        self.assertIn('already equals', self.refused('rollback', '--rule', 'restrictedDelays', '--from', self.c[0]))
        self.assertIn('Unknown rule', self.refused('rollback', '--rule', 'complexity', '--from', self.c[0]))
        self.assertIn('requires --rule and --from', self.refused('rollback', '--rule', 'comments'))
        self.assertIn('not an option', self.refused('rollback', '--rule', 'comments', '--from=-x'))

    def test_draft_is_read_only(self):
        self.chain()
        before = self.tree(self.repo)
        self.policy('rollback', '--rule', 'restrictedDelays', '--from', self.c[2])
        self.assertEqual(self.tree(self.repo), before)
        self.assertFalse(self.home.exists())


class Structure(Fixture):
    ACCEPTED = [
        {'schemaVersion': 1, 'checker': 'tools/gone.py'},
        {'schemaVersion': 1, 'checker': 'a.py', 'guidance': ['docs/gone.md'], 'timeout': 50},
        {'schemaVersion': 1, 'rules': {'comments': {'base': 'a' * 40}}, 'guidance': ['x.md', 'y.md'], 'timeout': 1},
        {'schemaVersion': 1, 'checker': 'c.py', 'rules': {'comments': {'base': 'a' * 40}}, 'guidance': []},
    ]
    REJECTED = [
        ({'schemaVersion': 1}, 'checker or rules'),
        ({'schemaVersion': 1, 'timeout': 9}, 'checker or rules'),
        ({'schemaVersion': 1, 'guidance': ['x.md']}, 'checker or rules'),
        ({'schemaVersion': 1, 'rules': {'comments': {'base': 'a' * 40}}, 'guidance': 5}, 'Guidance must be'),
        ({'schemaVersion': 1, 'rules': {'comments': {'base': 'a' * 40}}, 'guidance': 'x.md'}, 'Guidance must be'),
        ({'schemaVersion': 1, 'rules': {'comments': {'base': 'a' * 40}}, 'guidance': ['a.md', 'a.md']}, 'Guidance must be'),
        ({'schemaVersion': 1, 'rules': {'comments': {'base': 'a' * 40}}, 'guidance': [1]}, 'Guidance must be'),
        ({'schemaVersion': 1, 'rules': {'comments': {'base': 'a' * 40}}, 'guidance': ['']}, 'guidance'),
        ({'schemaVersion': 1, 'rules': {'comments': {'base': 'a' * 40}}, 'guidance': ['/abs.md']}, 'guidance'),
        ({'schemaVersion': 1, 'rules': {'comments': {'base': 'a' * 40}}, 'guidance': ['C:\\abs.md']}, 'guidance'),
        ({'schemaVersion': 1, 'rules': {'comments': {'base': 'a' * 40}}, 'guidance': ['..\\up.md']}, 'guidance'),
        ({'schemaVersion': 1, 'rules': {'comments': {'base': 'a' * 40}}, 'guidance': ['d/../../up.md']}, 'guidance'),
        ({'schemaVersion': 1, 'checker': 5}, 'checker'),
        ({'schemaVersion': 1, 'checker': ''}, 'checker'),
        ({'schemaVersion': 1, 'checker': '/abs.py'}, 'checker'),
        ({'schemaVersion': 1, 'checker': '\\rooted.py'}, 'checker'),
        ({'schemaVersion': 1, 'checker': 'D:rel.py'}, 'checker'),
        ({'schemaVersion': 1, 'checker': '../up.py'}, 'checker'),
        ({'schemaVersion': 1, 'checker': 'a\\..\\up.py'}, 'checker'),
        ({'schemaVersion': 1, 'checker': 'a\x00b.py'}, 'checker'),
        ({'schemaVersion': 1, 'checker': None}, 'checker'),
        ({'schemaVersion': 1, 'checker': 'c.py', 'timeout': 0}, 'timeout'),
        ({'schemaVersion': 1, 'checker': 'c.py', 'timeout': 51}, 'timeout'),
        ({'schemaVersion': 1, 'checker': 'c.py', 'timeout': 1.0}, 'timeout'),
        ({'schemaVersion': 1, 'checker': 'c.py', 'timeout': True}, 'timeout'),
        ({'schemaVersion': 1, 'checker': 'c.py', 'extra': 1}, 'Unknown'),
        ({'schemaVersion': 2, 'checker': 'c.py'}, 'schema'),
        ({'schemaVersion': True, 'checker': 'c.py'}, 'schema'),
        ({'schemaVersion': 1, 'rules': {}}, 'rules'),
        ({'schemaVersion': 1, 'rules': {'nonsense': {}}}, 'rules'),
    ]

    def classify(self, value):
        return lifecycle.parse(json.dumps(value).encode('utf-8'))

    def test_every_core_structural_requirement_is_applied_to_history(self):
        for value in self.ACCEPTED:
            with self.subTest(value=value):
                state = self.classify(value)
                self.assertEqual((state['status'], state['message']), (lifecycle.VALID, None))
        for value, message in self.REJECTED:
            with self.subTest(value=value):
                state = self.classify(value)
                self.assertEqual(state['status'], 'invalid')
                self.assertIn(message, state['message'])
                self.assertIsNone(state['policy'])

    def test_structure_agrees_with_the_core_adapter_validator(self):
        """Differential check: with the declared files present the Core accepts exactly what is structurally valid."""
        for index, (value, accepted) in enumerate([(v, True) for v in self.ACCEPTED] + [(v, False) for v, _ in self.REJECTED]):
            root = self.directory / f'differential {index}'
            root.mkdir()
            declared = [value.get('checker')] + (value['guidance'] if isinstance(value.get('guidance'), list) else [])
            for name in declared:
                if isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_./-]*', name) and '..' not in name:
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    (root / name).write_text('x', encoding='utf-8')
            (root / '.dune-hook.json').write_text(json.dumps(value), encoding='utf-8')
            try:
                CORE.adapter(root)
                core_accepts = True
            except (OSError, ValueError, KeyError, TypeError):
                core_accepts = False
            with self.subTest(value=value):
                self.assertEqual(core_accepts, accepted)
                self.assertEqual(self.classify(value)['status'] == lifecycle.VALID, accepted)

    def test_declared_files_need_not_exist_and_validation_scope_is_stated(self):
        self.chain()
        gone = {'schemaVersion': 1, 'checker': 'gone.py', 'guidance': ['gone.md'],
                'rules': {'comments': {'base': self.base}, 'restrictedDelays': self.strong}}
        self.save(gone)
        self.commit('declares files that no longer exist')
        selected = self.git('rev-parse', 'HEAD')
        self.save({'schemaVersion': 1, 'rules': {'comments': {'base': self.base}}})
        self.commit('without them')
        entry = self.policy('history')['entries'][1]
        self.assertEqual((entry['commit'], entry['adapter']['status']), (selected, lifecycle.VALID))
        self.assertEqual(entry['adapter']['validation'], 'structure-only')
        self.assertEqual(lifecycle.verify_history(self.repo, selected, 'restrictedDelays')['configuration'], self.strong)
        result = self.review(self.proposal('restore', 'restrictedDelays', self.strong, selected, ['restore']))
        self.assertTrue(result['enforceable'])
        self.assertFalse((self.repo / 'gone.py').exists())
        for report in (self.policy('inspect')['adapter']['head'], self.policy('compare', '--from', selected)['from'],
                       self.policy('history')['workingTree']):
            self.assertEqual(report['validation'], 'structure-only')

    def test_invalid_historical_structure_cannot_be_restored_from(self):
        self.chain()
        self.save({'schemaVersion': 1, 'guidance': 5, 'rules': {'comments': {'base': self.base},
                                                                 'restrictedDelays': self.strong}})
        self.commit('guidance is an integer')
        broken = self.git('rev-parse', 'HEAD')
        self.save({'schemaVersion': 1, 'rules': {'comments': {'base': self.base}}})
        self.commit('fixed')
        with self.assertRaisesRegex(ValueError, 'is invalid: Guidance must be'):
            lifecycle.verify_history(self.repo, broken, 'restrictedDelays')
        self.assertIn('Guidance must be', self.refused('compare', '--from', broken))
        self.assertEqual(lifecycle.last_selected(self.repo, 'restrictedDelays'), self.strong)
        self.assertEqual(self.policy('history')['entries'][1]['adapter']['status'], 'invalid')


class ObjectKinds(Fixture):
    """Git objects built directly, so symbolic-link privileges are never needed."""

    def setUp(self):
        super().setUp()
        self.chain()
        self.text = json.dumps({'schemaVersion': 1, 'rules': {'comments': {'base': self.base}}})

    def blob(self, text):
        return subprocess.run(['git', '-C', str(self.repo), 'hash-object', '-w', '--stdin'], input=text.encode('utf-8'),
                              capture_output=True, check=True, timeout=30).stdout.decode('ascii').strip()

    def stage(self, mode, oid, name='.dune-hook.json'):
        self.git('update-index', '--add', '--cacheinfo', f'{mode},{oid},{name}')

    def commit_entry(self, mode, text, message):
        self.stage(mode, self.blob(text))
        self.git('commit', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def entry(self, subject):
        return next(e for e in self.policy('history')['entries'] if e['subject'] == subject)

    def test_symbolic_link_target_bytes_are_never_adapter_json(self):
        link = self.commit_entry('120000', self.text, 'link')
        entry = self.entry('link')
        self.assertEqual(entry['adapter']['status'], 'invalid')
        self.assertIn('symbolic link', entry['adapter']['message'])
        self.assertIsNone(entry['adapter']['sha256'])
        self.assertEqual(entry['rules'], {})
        with self.assertRaisesRegex(ValueError, 'is invalid: .*symbolic link'):
            lifecycle.verify_history(self.repo, link, 'comments')
        self.assertIn('symbolic link', self.refused('compare', '--from', link))
        self.assertEqual(lifecycle.last_selected(self.repo, 'comments'), {'base': self.base})
        self.assertEqual(self.policy('inspect')['adapter']['head']['status'], 'invalid')

    def test_executable_regular_file_mode_is_accepted(self):
        self.commit_entry('100755', self.text, 'executable')
        self.assertEqual(self.entry('executable')['adapter']['status'], lifecycle.VALID)

    def test_gitlink_is_not_an_adapter(self):
        self.stage('160000', self.git('rev-parse', 'HEAD'))
        self.git('commit', '-m', 'submodule')
        entry = self.entry('submodule')
        self.assertEqual(entry['adapter']['status'], 'invalid')
        self.assertIn('gitlink', entry['adapter']['message'])

    def test_directory_descendants_are_not_the_adapter_in_any_view(self):
        (self.repo / '.dune-hook.json').unlink()
        self.write('.dune-hook.json/inner.json', self.text)
        self.git('rm', '--cached', '-q', '.dune-hook.json')
        self.git('add', '.dune-hook.json/inner.json')
        index = lifecycle.index_state(self.repo)
        self.assertEqual(index['status'], 'invalid')
        self.assertIn('directory', index['message'])
        self.git('commit', '-m', 'directory adapter')
        views = {'index': index, 'history': self.entry('directory adapter')['adapter'],
                 'working tree': lifecycle.worktree_state(self.repo)}
        for name, state in views.items():
            with self.subTest(view=name):
                self.assertEqual(state['status'], 'invalid')
                self.assertIn('not a regular file: directory', state['message'])
                self.assertIsNone(state['sha256'])
        self.assertEqual(self.policy('inspect')['adapter']['index']['status'], 'invalid')

    def test_look_alike_names_are_not_the_adapter(self):
        self.git('rm', '-q', '.dune-hook.json')
        for name in ('x.dune-hook.json', '.dune-hook.json.bak', 'sub/.dune-hook.json', '.dune-hook.jsonx'):
            self.write(name, self.text)
        self.commit('look-alikes only')
        self.assertEqual(self.entry('look-alikes only')['adapter']['status'], 'absent')
        self.assertEqual(lifecycle.index_state(self.repo)['status'], 'absent')
        self.assertEqual(lifecycle.worktree_state(self.repo)['status'], 'absent')

    def test_working_tree_link_is_refused_and_agrees_with_other_views(self):
        self.commit_entry('120000', self.text, 'link')
        history = self.entry('link')['adapter']
        index = lifecycle.index_state(self.repo)
        target = self.directory / 'target.json'
        target.write_text(self.text, encoding='utf-8')
        (self.repo / '.dune-hook.json').unlink()
        try:
            os.symlink(target, self.repo / '.dune-hook.json')
            real = True
        except OSError:
            self.write('.dune-hook.json', self.text)
            real = False
        if real:
            work = lifecycle.worktree_state(self.repo)
        else:
            with patch.object(lifecycle, 'is_link', return_value=True):
                work = lifecycle.worktree_state(self.repo)
        for name, state in (('history', history), ('index', index), ('working tree', work)):
            with self.subTest(view=name):
                self.assertEqual(state['status'], 'invalid')
                self.assertIn('not a regular file', state['message'])
        self.assertEqual(work['message'], 'the adapter path is not a regular file: symbolic link or reparse point')
        self.assertEqual(history['message'], 'the adapter path is not a regular file: symbolic link')

    def test_inspection_with_a_staged_link_is_invalid_and_read_only(self):
        self.stage('120000', self.blob(self.text))
        before = self.tree(self.repo)
        report = self.policy('inspect')
        self.assertEqual(report['adapter']['index']['status'], 'invalid')
        self.assertFalse(report['adapter']['indexMatchesHead'])
        self.assertEqual(self.tree(self.repo), before)

    def test_unmerged_index_entries_are_ambiguous_not_adapters(self):
        one, two = self.blob(self.text), self.blob(self.text + '\n')
        subprocess.run(['git', '-C', str(self.repo), 'update-index', '--index-info'], check=True, timeout=30,
                       input=f'0 {"0" * 40}\t.dune-hook.json\n100644 {one} 1\t.dune-hook.json\n'
                             f'100644 {two} 2\t.dune-hook.json\n'.encode('ascii'), capture_output=True)
        state = lifecycle.index_state(self.repo)
        self.assertEqual((state['status'], state['message']), ('invalid', 'unmerged or ambiguous index entry'))

    def test_tree_entry_is_an_exact_name_match(self):
        tree = b'100644 a.json\x00' + b'\x01' * 20 + b'100644 .dune-hook.json\x00' + b'\x02' * 20
        self.assertEqual(lifecycle.tree_entry(tree, b'.dune-hook.json', 20), (b'100644', '02' * 20))
        self.assertIsNone(lifecycle.tree_entry(tree, b'dune-hook.json', 20))
        self.assertIsNone(lifecycle.tree_entry(b'', b'.dune-hook.json', 20))
        self.assertTrue(lifecycle.regular(b'100644') and lifecycle.regular(b'100755'))
        self.assertFalse(any(lifecycle.regular(mode) for mode in (b'120000', b'160000', b'40000')))


class Options(Fixture):
    def test_options_belong_to_their_operation(self):
        self.chain()
        for operation, options in (('discover', ('--rule', 'comments')), ('inspect', ('--from', 'HEAD')),
                                   ('history', ('--from', 'HEAD')), ('compare', ('--rule', 'comments', '--from', 'HEAD')),
                                   ('compat', ('--max-count', '3')), ('review', ('--max-count', '3'))):
            with self.subTest(operation=operation):
                self.assertIn('does not accept', self.refused(operation, *options))

