"""Deterministic contract tests. No model, agent runtime or approval grant."""
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

from test_dune_cli import Dune, ROOT, cli
from dune_hooks import proposals

SPEC = importlib.util.spec_from_file_location('build_skill', ROOT / 'tools/build_dune_skill.py')
BUILDER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILDER)


class Proposals(Dune):
    def setUp(self):
        super().setUp()
        self.base = self.git('rev-parse', 'HEAD')
        self.current = {'schemaVersion': 1, 'rules': {'comments': {'base': self.base}}}
        self.save(self.current)

    def save(self, value):
        (self.repo / '.dune-hook.json').write_text(json.dumps(value), encoding='utf-8')

    def live(self):
        return proposals.discover(self.repo, self.home)

    def proposal(self, action='add', name='restrictedDelays', value=None):
        live = self.live()
        old = live['policy']
        if value is None and action != 'remove':
            value = {'base': self.base}
        after = copy.deepcopy(old)
        if action == 'remove':
            previous = after['rules'].pop(name)
            effective = previous
            if not after['rules']:
                after.pop('rules')
        else:
            after.setdefault('rules', {})[name] = value
            effective = value
        return {
            'schemaVersion': 1, 'originalRequirement': 'Review synchronous delays in source',
            'objective': 'Make new confirmed delays reviewable', 'action': action,
            'rule': name, 'analyzer': 'builtin', 'ruleContract': live['capabilities'][name]['contract'],
            'language': proposals.LANGUAGES[name],
            'include': effective.get('include', ['*']) if name in ('comments', *cli.core.PYTHON_RULES) else [],
            'exclude': effective.get('exclude', []) if name in ('comments', *cli.core.PYTHON_RULES) else [],
            'approvedBaseline': effective.get('base') if name in ('comments', *cli.core.PYTHON_RULES) else None,
            'behavior': proposals.BEHAVIOR[name], 'proposedConfiguration': value,
            'previousPolicy': old, 'proposedPolicy': after, 'compatibility': 'Policy edits need reapproval',
            'positiveExamples': [{'source': 'import time\ntime.sleep(1)', 'expected': 'violation'}],
            'negativeControls': [{'mutation': 'ignore imported aliases', 'expectedFailure': 'alias fixture fails'}],
            'limitations': ['Dynamic lookup remains unsupported'], 'requiredApproval': True,
            'project': str(self.repo), 'adapterDigest': live['adapterDigest'],
            'capabilitiesDigest': live['capabilitiesDigest'], 'changeReasons': {}}

    def review(self, proposal):
        return proposals.review(self.repo, self.home, proposal)

    def test_discovery_commands(self):
        with patch.object(cli, 'main', wraps=cli.main) as spy:
            live = self.live()
        self.assertEqual(len(spy.call_args_list), 5)
        self.assertEqual([x['command'] for x in live['commands']], [
            ['dune', 'rules'], ['dune', 'diagnose'], ['dune', 'check', '--mode', 'inventory'],
            ['dune', 'check'], ['dune', 'check', '--mode', 'staged']])
        self.assertEqual(len(live['capabilities']), 6)
        self.assertFalse(live['projectProgramsExecuted'])
        self.assertFalse(self.home.exists())

    def test_discovery_advisory_and_unsupported(self):
        live = self.live()
        self.assertEqual(live['capabilities']['exceptionHandlers']['advisoryOnlyPatterns'],
                         ['continue-only', 'return-None-only'])
        self.assertFalse(live['capabilities']['restrictedDelays']['selected'])
        self.assertNotIn('complexity', live['capabilities'])

    def test_discovery_failure(self):
        with patch.object(cli, 'main', return_value=1):
            with self.assertRaisesRegex(ValueError, 'discovery failed'):
                self.live()

    def inject(self, index, code, output, diagnostic=''):
        original = cli.main
        calls = iter(range(5))

        def run(argv, **kwargs):
            if next(calls) != index:
                return original(argv, **kwargs)
            sys.stdout.write(output)
            sys.stderr.write(diagnostic)
            return code

        return patch.object(cli, 'main', side_effect=run)

    def test_discovery_complete(self):
        live = self.live()
        self.assertEqual(live['completeness'], 'complete')
        for name in cli.core.PYTHON_RULES:
            self.assertTrue(live['capabilities'][name]['advisoryOnlyPatterns'])

    def test_missing_adapter_requires_init(self):
        proposal = self.proposal()
        (self.repo / '.dune-hook.json').unlink()
        self.assertEqual(self.live()['completeness'], 'needs-init')
        with self.assertRaisesRegex(ValueError, 'dune init'):
            self.review(proposal)

    def test_valid_violations_remain_reviewable(self):
        self.write('src/change.py', '# new comment\n')
        self.git('add', 'src/change.py')
        live = self.review(self.proposal())['discovery']
        self.assertEqual(live['completeness'], 'complete')
        self.assertEqual([(x['exitCode'], x['status']) for x in live['commands'][2:]],
                         [(0, 'violations'), (1, 'violations'), (1, 'violations')])

    def test_diagnose_failure_blocks_review(self):
        proposal = self.unsupported()
        output = json.dumps(self.live()['commands'][1]['result'])
        with self.inject(1, 1, output, 'diagnosis failed'):
            with self.assertRaisesRegex(ValueError, 'diagnose-failed.*diagnosis failed'):
                self.review(proposal)

    def test_malformed_inspection(self):
        for index, output in ((1, '{}'), (2, '{'), (3, ''), (4, 'null')):
            with self.subTest(index=index), self.inject(index, 0, output):
                live = self.live()
                self.assertEqual(live['completeness'], 'incomplete')
                self.assertIn(live['commands'][index]['status'], ('invalid-json', 'invalid-report'))

    def test_empty_catalog(self):
        with self.inject(0, 0, '{"rules": {}}'):
            with self.assertRaisesRegex(ValueError, 'discovery failed'):
                self.live()

    def test_check_failure_blocks_review(self):
        proposal = self.proposal()
        with self.inject(4, 1, '', 'fatal: git index unavailable'):
            with self.assertRaisesRegex(ValueError, 'Incomplete discovery.*staged.*git index unavailable'):
                self.review(proposal)

    def test_unexpected_check_exit(self):
        report = self.live()['commands'][3]['result']
        with self.inject(3, 1, json.dumps(report)):
            live = self.live()
            self.assertEqual(live['commands'][3]['status'], 'unexpected-exit')
            self.assertEqual(live['completeness'], 'incomplete')

    def test_wrong_mode_or_partial_report(self):
        report = self.live()['commands'][2]['result']
        with self.inject(4, 0, json.dumps(report)):
            self.assertEqual(self.live()['completeness'], 'incomplete')
        report['rules'].clear()
        with self.inject(2, 0, json.dumps(report)):
            self.assertEqual(self.live()['completeness'], 'incomplete')

    def test_git_acquisition_error_is_not_violation(self):
        report = self.live()['commands'][4]['result']
        report['rules']['comments']['violations'] = [
            cli.core.violation('comments', 'a.py', 'cannot read index blob (git failed)', scope='staged')]
        with self.inject(4, 1, json.dumps(report)):
            live = self.live()
            self.assertEqual(live['commands'][4]['status'], 'inspection-failed')
            self.assertEqual(live['completeness'], 'incomplete')

    def test_git_exception_preserves_diagnostic(self):
        with patch.object(cli, 'cmd_check', side_effect=subprocess.SubprocessError('git failed')):
            with patch.dict(cli.COMMANDS, check=cli.cmd_check):
                live = self.live()
        self.assertEqual(live['completeness'], 'incomplete')
        self.assertIn('git failed', live['commands'][3]['diagnostic'])

    def test_previous_json_types(self):
        proposal = self.proposal()
        for value in (True, 1.0):
            proposal['previousPolicy']['schemaVersion'] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'Previous policy'):
                self.review(proposal)

    def test_proposed_json_types(self):
        self.current['timeout'] = 1
        self.save(self.current)
        proposal = self.proposal()
        for field, value in (('schemaVersion', True), ('timeout', 1.0)):
            mutated = copy.deepcopy(proposal)
            mutated['proposedPolicy'][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'Only the named rule'):
                self.review(mutated)

    def test_unsupported_json_types(self):
        proposal = self.unsupported()
        for value in (True, 1.0):
            proposal['proposedPolicy'] = dict(proposal['previousPolicy'], schemaVersion=value)
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'Unsupported'):
                self.review(proposal)

    def test_configuration_json_equality(self):
        self.assertTrue(proposals.same_json({'b': [1], 'a': False}, {'a': False, 'b': [1]}))
        for value in (True, 1.0):
            self.assertFalse(proposals.same_json({'items': [1]}, {'items': [value]}))
        self.assertFalse(proposals.same_json([1, 2], [2, 1]))

    def test_policy_key_order(self):
        proposal = self.proposal()
        for key in ('previousPolicy', 'proposedPolicy'):
            proposal[key] = dict(reversed(list(proposal[key].items())))
        result = self.review(proposal)
        self.assertTrue(result['contractValid'])
        self.assertIn('restrictedDelays', result['diff'])

    def test_add_readonly(self):
        proposal = self.proposal()
        before = {p: p.read_bytes() for p in self.repo.rglob('*') if p.is_file()}
        result = self.review(proposal)
        self.assertTrue(result['contractValid'])
        self.assertTrue(result['enforceable'])
        self.assertFalse(result['configurationApplied'])
        self.assertFalse(result['approvalGranted'])
        self.assertFalse(result['interpretationVerified'])
        self.assertIn('+    "restrictedDelays"', result['diff'])
        self.assertEqual(before, {p: p.read_bytes() for p in self.repo.rglob('*') if p.is_file()})
        self.assertFalse(self.home.exists())

    def test_cli_review(self):
        path = self.directory / 'proposal.json'
        path.write_text(json.dumps(self.proposal()), encoding='utf-8')
        code, output, error = self.dune('policy', 'review', '--project', self.repo, '--proposal', path)
        self.assertEqual(code, 0, error)
        self.assertFalse(json.loads(output)['approvalGranted'])
        code, output, error = self.dune('policy', 'discover', '--project', self.repo)
        self.assertEqual(code, 0, error)
        self.assertEqual(json.loads(output)['writes'], 'none')

    def test_invalid_fields(self):
        for changes in ({'extra': True}, {'schemaVersion': True}, {'originalRequirement': ''},
                        {'requiredApproval': False}, {'positiveExamples': []}, {'negativeControls': []},
                        {'limitations': []}, {'action': 'apply'}, {'ruleContract': True}):
            proposal = self.proposal()
            proposal.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.review(proposal)

    def test_advisory_request_not_blocking_translation(self):
        proposal = self.proposal()
        proposal['behavior'] = 'advisory-only'
        with self.assertRaisesRegex(ValueError, 'behavior'):
            self.review(proposal)

    def test_unavailable_contract(self):
        proposal = self.proposal()
        proposal['ruleContract'] = 99
        with self.assertRaisesRegex(ValueError, 'contract'):
            self.review(proposal)

    def test_wrong_language(self):
        proposal = self.proposal()
        proposal['language'] = 'Go'
        with self.assertRaisesRegex(ValueError, 'language'):
            self.review(proposal)

    def test_stale_adapter(self):
        proposal = self.proposal()
        path = self.repo / '.dune-hook.json'
        path.write_bytes(path.read_bytes() + b'\n')
        with self.assertRaisesRegex(ValueError, 'Stale'):
            self.review(proposal)

    def test_stale_catalog(self):
        proposal = self.proposal()
        proposal['capabilitiesDigest'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'capability'):
            self.review(proposal)

    def test_stale_previous_policy(self):
        proposal = self.proposal()
        proposal['previousPolicy']['timeout'] = 20
        with self.assertRaisesRegex(ValueError, 'Previous policy'):
            self.review(proposal)

    def test_other_rules_preserved(self):
        proposal = self.proposal()
        proposal['proposedPolicy']['rules'].pop('comments')
        with self.assertRaisesRegex(ValueError, 'Only the named rule'):
            self.review(proposal)

    def test_checker_preserved(self):
        proposal = self.proposal()
        proposal['proposedPolicy']['checker'] = 'new.py'
        with self.assertRaisesRegex(ValueError, 'Only the named rule'):
            self.review(proposal)

    def test_modify_explicit_scope_reason(self):
        self.current['rules']['restrictedDelays'] = {'base': self.base, 'exclude': ['wrappers/*']}
        self.save(self.current)
        proposal = self.proposal('modify', value={'base': self.base, 'exclude': ['*']})
        with self.assertRaisesRegex(ValueError, 'exclude'):
            self.review(proposal)
        proposal['changeReasons'] = {'exclude': 'Owner requested advisory guidance only; enforcement scope removed'}
        result = self.review(proposal)
        self.assertIn('exclude', result['explicitReviewReasons'])

    def test_baseline_never_reset(self):
        self.current['rules']['restrictedDelays'] = {'base': self.base}
        self.save(self.current)
        self.write('new.txt', 'change')
        self.commit()
        updated = self.git('rev-parse', 'HEAD')
        proposal = self.proposal('modify', value={'base': updated})
        with self.assertRaisesRegex(ValueError, 'base'):
            self.review(proposal)
        self.assertEqual(self.adapter()['rules']['restrictedDelays']['base'], self.base)

    def test_remove(self):
        self.current['rules']['restrictedDelays'] = {'base': self.base}
        self.save(self.current)
        proposal = self.proposal('remove')
        with self.assertRaisesRegex(ValueError, 'remove'):
            self.review(proposal)
        proposal['changeReasons'] = {'remove': 'Explicitly replace policy in separate approved increment'}
        self.assertTrue(self.review(proposal)['enforceable'])
        self.assertIn('restrictedDelays', self.adapter()['rules'])

    def test_last_removal(self):
        proposal = self.proposal('remove', 'comments')
        proposal['changeReasons'] = {'remove': 'Explicitly stop governance'}
        with self.assertRaisesRegex(ValueError, 'release'):
            self.review(proposal)

    def test_missing_base(self):
        proposal = self.proposal(value={'base': '0' * 40})
        with self.assertRaisesRegex(ValueError, 'baseline'):
            self.review(proposal)

    def test_scope_metadata(self):
        proposal = self.proposal()
        proposal['exclude'] = ['*']
        with self.assertRaisesRegex(ValueError, 'metadata'):
            self.review(proposal)

    def unsupported(self):
        proposal = self.proposal()
        proposal.update(action='unsupported', rule='importBoundaries', analyzer='Existing linter candidate, verify rule support',
                        ruleContract=None, language='Python', include=[], exclude=[], approvedBaseline=None,
                        behavior='unsupported', proposedConfiguration=None, proposedPolicy=proposal['previousPolicy'])
        return proposal

    def test_unsupported(self):
        result = self.review(self.unsupported())
        self.assertFalse(result['enforceable'])
        self.assertFalse(result['configurationApplied'])
        self.assertIn('Review a deterministic implementation', result['next'])

    def test_unsupported_cannot_activate(self):
        proposal = self.unsupported()
        proposal['proposedPolicy'] = {'schemaVersion': 1, 'rules': {}}
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            self.review(proposal)

    def test_prospective_findings(self):
        self.write('src/new.py', 'import time\ntime.sleep(1)\nif flag: time = obj\ntime.sleep(1)')
        result = self.review(self.proposal())
        self.assertEqual(len(result['prospective']['violations']), 1)
        self.assertEqual(len(result['prospective']['advisories']), 1)
        self.assertFalse((self.repo / 'ran.txt').exists())

    def test_no_automatic_activation(self):
        before = (self.repo / '.dune-hook.json').read_bytes()
        self.live()
        self.review(self.proposal())
        self.assertEqual((self.repo / '.dune-hook.json').read_bytes(), before)
        self.assertFalse((self.home / 'approvals.json').exists())

    def test_missing_adapter(self):
        (self.repo / '.dune-hook.json').unlink()
        live = self.live()
        self.assertIsNone(live['adapterDigest'])
        self.assertTrue(all(not c['selected'] for c in live['capabilities'].values()))

    def test_pin_configuration(self):
        value = {'README.md': cli.core.digest((self.repo / 'README.md').read_bytes())}
        result = self.review(self.proposal(name='sha256', value=value))
        self.assertTrue(result['enforceable'])
        self.assertEqual(result['prospective']['violations'], [])

    def test_evidence_never_runs(self):
        value = [{'record': 'evidence.json', 'covers': ['src/*'], 'command': ['python', 'tests/test_app.py']}]
        result = self.review(self.proposal(name='evidence', value=value))
        self.assertIn('fresh approval-bound', result['prospective']['evidenceStatus'])
        self.assertFalse((self.repo / 'ran.txt').exists())

    def test_custom_checker_never_runs(self):
        self.write('checker.py', 'raise RuntimeError("must not run")\n')
        self.current['checker'] = 'checker.py'
        self.save(self.current)
        self.assertTrue(self.review(self.proposal())['contractValid'])

    def test_noop_and_wrong_action(self):
        with self.assertRaises(ValueError):
            self.review(self.proposal('add', 'comments', {'base': self.base}))
        with self.assertRaises(ValueError):
            self.review(self.proposal('modify'))

    def test_snapshot_change(self):
        actual = proposals.identity
        count = 0
        def altered(root):
            nonlocal count
            count += 1
            result = actual(root)
            if count > 1:
                result['indexDigest'] = 'changed'
            return result
        with patch.object(proposals, 'identity', side_effect=altered):
            with self.assertRaisesRegex(ValueError, 'changed during discovery'):
                self.live()


class Artifacts(Dune):
    def test_generated_consistency(self):
        expected = BUILDER.artifacts()
        self.assertEqual(len(expected), 5)
        for path, content in expected.items():
            self.assertTrue(path.is_file(), str(path))
            self.assertEqual(path.read_bytes(), content, str(path))

    def test_platform_invocation(self):
        files = BUILDER.artifacts()
        codex = ROOT / 'skills/platforms/codex/dune'
        claude = ROOT / 'skills/platforms/claude/dune'
        self.assertIn(b'allow_implicit_invocation: false', files[codex / 'agents/openai.yaml'])
        self.assertNotIn(b'disable-model-invocation', files[codex / 'SKILL.md'])
        self.assertIn(b'disable-model-invocation: true', files[claude / 'SKILL.md'])

    def test_canonical_invocation_boundary(self):
        source = (ROOT / 'skills/dune/SKILL.md').read_text(encoding='utf-8')
        self.assertIn('only when explicitly invoked', source)
        self.assertIn('Structural validity does not prove', source)
        self.assertIn('dune approve', source)
        self.assertNotIn('context: fork', source)

    def test_no_live_install(self):
        before = {p: p.read_bytes() for p in self.directory.rglob('*') if p.is_file()}
        BUILDER.artifacts()
        self.assertEqual(before, {p: p.read_bytes() for p in self.directory.rglob('*') if p.is_file()})
        self.assertFalse(self.home.exists())
