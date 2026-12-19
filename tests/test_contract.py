import contextlib
import io
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from support import BLOCK, CORE, LEGACY, Fixture


class Contract(Fixture):
    def test_unknown_contract_fields_rejected(self):
        self.write_checker('print(\'{"unknown":1}\')\n')
        self.approve_both()
        with self.assertRaises(ValueError):
            self.dispatch()

    def test_both_agents_events_continuation_and_agent_argument(self):
        for agent in CORE.AGENTS:
            for event in CORE.EVENTS:
                self.assertEqual(self.dispatch(agent, hook_event_name=event)['decision'], 'block')
                self.assertFalse(self.dispatch(agent, hook_event_name=event, stop_hook_active=True)['continue'])
        self.write_checker('import sys,json\nprint(json.dumps({"systemMessage":sys.argv[-1]}))\n')
        self.approve_both()
        for agent in CORE.AGENTS:
            self.assertEqual(self.dispatch(agent), {'systemMessage': agent})
        self.write_checker('print("{}")\n')
        self.approve_both()
        self.assertEqual(self.dispatch(), {})

    def test_missing_approval_never_executes_checker(self):
        (self.home / 'approvals.json').unlink()
        for agent in CORE.AGENTS:
            with patch.object(CORE.subprocess, 'run', wraps=subprocess.run) as run:
                self.assertFalse(self.dispatch(agent).get('continue', True))
                self.assertEqual(run.call_count, 1)  # Git only

    def test_codex_trust_and_per_agent_dune_approval_are_separate(self):
        (self.codex / 'config.toml').unlink()
        self.assertIn('trust', self.dispatch()['stopReason'])
        self.assertEqual(self.dispatch('claude')['decision'], 'block')
        values = CORE.read_json(self.home / 'approvals.json')
        del values[CORE.approval_key(self.repo, 'claude')]
        CORE.save(self.home / 'approvals.json', values)
        self.assertFalse(self.dispatch('claude')['continue'])
        with self.assertRaises(ValueError):
            CORE.approval_key(self.repo, 'other')

    def test_approval_requires_hashes_and_exact_git_root(self):
        for root in [self.repo, self.directory]:
            with self.assertRaises(ValueError):
                CORE.approve(self.home, root, 'claude', 'wrong', 'wrong')
        nested = self.repo / 'nested'
        nested.mkdir()
        with self.assertRaises(ValueError):
            CORE.approve(self.home, nested, 'claude', 'wrong', 'wrong')

    def test_source_and_guidance_changes_revoke_approval(self):
        (self.repo / 'rules.txt').write_text('rules', encoding='utf-8')
        self.write_checker(BLOCK, guidance=['rules.txt'])
        self.approve_both()
        self.assertIn(str(self.repo / 'rules.txt'), self.dispatch()['reason'])
        for name in ['rules.txt', 'checker.py', '.dune-hook.json']:
            target = self.repo / name
            original = target.read_bytes()
            target.write_bytes(original + b' ')
            try:
                self.assertFalse(self.dispatch()['continue'])
            finally:
                target.write_bytes(original)

    def test_disabled_untrusted_and_unknown_legacy_never_skip_global(self):
        for handler in [LEGACY, {**LEGACY, 'enabled': False}, {**LEGACY, 'trusted': False},
                        {'command': 'unknown legacy handler', 'enabled': False}]:
            local = {'hooks': {e: [{'hooks': [handler]}] for e in CORE.EVENTS}}
            CORE.save(self.repo / '.codex/hooks.json', local)
            for event in CORE.EVENTS:
                self.assertEqual(self.dispatch(hook_event_name=event).get('decision'), 'block')
                self.assertFalse(self.dispatch(hook_event_name=event, stop_hook_active=True)['continue'])
            self.assertEqual(CORE.read_json(self.repo / '.codex/hooks.json'), local)

    def test_legacy_cannot_turn_unapproved_or_malformed_project_into_success(self):
        CORE.save(self.repo / '.codex/hooks.json', {'hooks': {'Stop': [{'hooks': [{**LEGACY, 'enabled': False}]}]}})
        (self.home / 'approvals.json').unlink()
        self.assertFalse(self.dispatch().get('continue', True))
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 99})
        with self.assertRaises(ValueError):
            self.dispatch()

    def test_malformed_native_trust_and_approval_data_are_not_success(self):
        (self.codex / 'config.toml').write_text('projects=[]\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.dispatch()
        CORE.save(self.home / 'approvals.json', [])
        self.assertFalse(self.dispatch('claude').get('continue', True))
        with self.assertRaises(ValueError):
            CORE.approve(self.home, self.repo, 'claude',
                         CORE.digest((self.repo / '.dune-hook.json').read_bytes()),
                         CORE.digest((self.repo / 'checker.py').read_bytes()))

    def test_adapter_invalid_shapes_paths_and_timeout_boundaries(self):
        base = {'schemaVersion': 1, 'checker': 'checker.py'}
        invalid = [None, [], {}, {**base, 'schemaVersion': True}, {**base, 'extra': 1},
                   *[{**base, 'checker': n} for n in [None, '', '../checker.py', str(self.repo / 'checker.py'),
                       'C:\\escape.py', '\\escape.py', 'missing.py', 'checker.py\x00']],
                   *[{**base, 'timeout': n} for n in [True, 0, 51, 1.5, '1']],
                   *[{**base, 'guidance': n} for n in ['rules', [None], ['checker.py', 'checker.py'], ['../rules']]]]
        for value in invalid:
            with self.subTest(adapter=value):
                CORE.save(self.repo / '.dune-hook.json', value)
                with self.assertRaises(ValueError):
                    CORE.adapter(self.repo)
        for seconds in [1, 50]:
            CORE.save(self.repo / '.dune-hook.json', {**base, 'timeout': seconds})
            self.assertEqual(CORE.adapter(self.repo)[1], seconds)

    def test_resolved_source_escape_rejected_without_symlink_privilege(self):
        outside = self.directory / 'outside.py'
        outside.write_text('print("{}")', encoding='utf-8')
        link = self.repo / 'link.py'
        original = Path.resolve
        with patch.object(Path, 'resolve', lambda p, *a, **k: outside if p == link else original(p, *a, **k)):
            with self.assertRaises(ValueError):
                CORE.project_file(self.repo, 'link.py')

    def test_invalid_output_never_becomes_success(self):
        outputs = ['null', '[]', 'true', '', '{}\n{}', '{"decision":"block","decision":"allow"}',
                   '{"continue":NaN}', '{"decision":"allow"}', '{"decision":"block"}',
                   '{"decision":"block","reason":" "}', '{"continue":0}', '{"reason":"x"}',
                   '{"systemMessage":null}', '{"suppressOutput":1}', '{"unknown":1}']
        for output in outputs:
            with self.subTest(output=output):
                self.write_checker('import sys\nsys.stdout.write(' + repr(output) + ')\n')
                self.approve_both()
                with self.assertRaises(ValueError):
                    self.dispatch()

    def test_nonzero_with_valid_json_fails_and_stderr_alone_is_diagnostic(self):
        for exit_code in [3, 0]:
            self.write_checker('import sys\nprint("{}")\nprint("warning",file=sys.stderr)\nsys.exit(' + str(exit_code) + ')\n')
            self.approve_both()
            stream = io.StringIO()
            with contextlib.redirect_stderr(stream):
                if exit_code:
                    with self.assertRaises(ValueError):
                        self.dispatch()
                else:
                    self.assertEqual(self.dispatch(), {})
            self.assertIn('warning', stream.getvalue())

    def test_real_timeout_is_incomplete_through_cli(self):
        self.write_checker('import time\ntime.sleep(4)\nprint("{}")\n', timeout=1)
        self.approve_both()
        response = json.loads(self.cli('run', '--agent', 'claude', '--core-sha',
                                      CORE.digest(Path(CORE.__file__).read_bytes()), payload=self.payload()).stdout)
        self.assertFalse(response['continue'])
        self.assertIn('timed out', response['stopReason'])

    def test_manual_interrupt_and_malformed_input_are_incomplete(self):
        argv = ['run', '--home', str(self.home), '--agent', 'claude', '--core-sha', CORE.digest(Path(CORE.__file__).read_bytes())]
        for error in [KeyboardInterrupt(), OSError('fixture'), ValueError('fixture')]:
            with patch.object(CORE, 'dispatch', side_effect=error), patch('sys.stdin', io.StringIO(json.dumps(self.payload()))), contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(CORE.main(argv), 0)
            self.assertFalse(json.loads(output.getvalue())['continue'])
        for payload in [[], {}, self.payload(cwd='relative'), self.payload(stop_hook_active='false'), self.payload(hook_event_name='Other')]:
            with self.assertRaises(ValueError):
                CORE.dispatch(payload, self.home)
        self.assertEqual(self.dispatch(hook_event_name='Interrupt'), {})

    def test_unconfigured_and_non_git_pass(self):
        (self.home / 'approvals.json').unlink()
        (self.repo / '.dune-hook.json').unlink()
        self.assertEqual(self.dispatch(), {})
        self.assertEqual(self.dispatch(cwd=str(self.directory)), {})

    def test_concurrent_source_change_is_incomplete(self):
        values = CORE.adapter_snapshot(self.repo)
        with patch.object(CORE, 'adapter_snapshot', side_effect=[values, values._replace(proof={'changed': 'hash'})]):
            with self.assertRaises(ValueError):
                self.dispatch()

    def test_duplicate_json_keys_and_nonfinite_numbers_rejected(self):
        for text in ['{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}', '{"x":-Infinity}']:
            with self.assertRaises(ValueError):
                CORE.strict_json(text)
        self.assertEqual(CORE.strict_json('{"x":1}'), {'x': 1})
