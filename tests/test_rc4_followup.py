# Adapted from the independent rc.4 review. No native profiles are used.
"""Follow-up regressions for the rc.4 decision receipts and offline verifier. Isolated fixtures only."""
from datetime import datetime, timedelta, timezone
import json
import os
import subprocess
import sys
from pathlib import Path

from support import CORE, Fixture
from test_decision_correlation import TOOL, verifier

BLOCK = 'print(\'{"decision":"block","reason":"V"}\')'
KEYS = {'schemaVersion', 'invocation', 'agent', 'host', 'coreVersion', 'coreSha256', 'startedAt', 'finishedAt',
        'inputSha256', 'responseSha256', 'decision', 'root', 'proofSha256', 'checkerExecuted', 'rules'}


class ReceiptFollowup(Fixture):
    def setUp(self):
        super().setUp()
        self.install()
        entry = CORE.read_json(self.home / 'installation.json')['agents']['claude']
        self.command = [entry['handler']['command'], *entry['handler']['args']]
        self.core = entry['core']
        self.store = self.home.with_name(self.home.name + '-receipts')

    def stop(self, checker, **fields):
        self.write_checker(checker)
        self.approve_both()
        before = set(self.store.glob('*'))
        request = json.dumps(self.payload(**{'session_id': 's', 'prompt_id': 'p', 'stop_hook_active': False, **fields})).encode()
        start = datetime.now(timezone.utc)
        result = subprocess.run(self.command, input=request, capture_output=True, timeout=20, check=True)
        response = result.stdout
        file, = set(self.store.glob('*')) - before
        trace = dict(agent='claude', root=str(self.repo), exit=result.returncode, start=start.isoformat(),
                     end=datetime.now(timezone.utc).isoformat(), coreSha256=CORE.digest(Path(self.core).read_bytes()),
                     proofSha256=CORE.digest(CORE.encode(CORE.adapter(self.repo)[3])))
        return trace, CORE.read_json(file), request, response, file

    def test_a_checker_that_ends_the_turn_is_never_a_pass(self):
        for reply in ('{"continue":false}', '{"continue":false,"decision":"block","reason":"V"}'):
            self.assertEqual(self.stop(f"print('{reply}')")[1]['decision'], 'INCOMPLETE', reply)

    def test_receipt_is_private_and_holds_only_the_documented_fields(self):
        _, item, _, _, file = self.stop('print("{}")', hook_event_name='SubagentStop', agent_id='a',
                                        last_assistant_message='private text', transcript_path='/private text')
        self.assertEqual(set(item), KEYS)
        self.assertEqual(set(item['host']), {'hook_event_name', 'session_id', 'prompt_id', 'agent_id', 'stop_hook_active'})
        self.assertNotIn('private text', file.read_text(encoding='utf-8'))
        if os.name != 'nt':
            self.assertEqual((self.store.stat().st_mode & 0o777, file.stat().st_mode & 0o777), (0o700, 0o600))

    def test_verifier_accepts_each_outcome_and_rejects_its_near_miss(self):
        check = verifier.correlate
        for checker, active, outcome in (('print("{}")', False, 'PASS'), (BLOCK, False, 'REMEDIATE'), (BLOCK, True, 'STOP')):
            trace, item, request, response, _ = self.stop(checker, stop_hook_active=active, last_assistant_message='one')
            self.assertEqual(check(trace, [item], request, response), outcome)
            self.assertEqual(check(trace, [item], request.replace(b'one', b'two'), response), 'INCOMPLETE')
            early = (datetime.fromisoformat(item['finishedAt']) - timedelta(microseconds=1)).isoformat()
            self.assertEqual(check({**trace, 'end': early}, [item], request, response), 'INCOMPLETE')
            for other in {'PASS', 'REMEDIATE', 'STOP', 'SKIP_NOT_APPLICABLE'} - {outcome}:
                self.assertEqual(check(trace, [{**item, 'decision': other}], request, response), 'INCOMPLETE', other)
        nameless = json.dumps(dict(json.loads(request), prompt_id=' ')).encode()
        forged = {**item, 'host': {**item['host'], 'prompt_id': ' '}, 'inputSha256': CORE.digest(nameless)}
        self.assertEqual(check(trace, [forged], nameless, response), 'INCOMPLETE')

    def test_verifier_command_needs_exactly_one_receipt_and_reports_by_exit_code(self):
        trace, _, request, response, file = self.stop('print("{}")')
        paths = []
        for name, data in (('trace', json.dumps(trace).encode()), ('request', request), ('response', response)):
            paths.append(self.directory / name)
            paths[-1].write_bytes(data)
        run = lambda: subprocess.run([sys.executable, '-I', str(TOOL), *map(str, paths), str(self.store)], capture_output=True, timeout=15)
        self.assertEqual(run().returncode, 0)
        CORE.save(self.store / ('0' * 32 + '.json'), {**CORE.read_json(file), 'invocation': '0' * 32})  # Valid on its own.
        result = run()
        self.assertEqual((result.returncode, json.loads(result.stdout)['correlatedDecision']), (1, 'INCOMPLETE'))

    def test_dispatch_marks_terminal_before_persistence(self):
        self.write_checker('print(\'{"continue":false}\')')
        self.approve_both()
        state = {'decision': 'INCOMPLETE'}
        self.assertIs(CORE.dispatch(self.payload(), self.home, 'claude', audit=state)['continue'], False)
        self.assertEqual(state['decision'], 'INCOMPLETE')

    def test_creation_mode_even_with_restrictive_umask(self):
        # Capture the requested mode as well as testing actual POSIX permissions.
        from unittest.mock import patch
        modes = []
        mkdir = Path.mkdir

        def capture(path, mode=0o777, parents=False, exist_ok=False):
            if path == self.store:
                modes.append(mode)
            return mkdir(path, mode, parents, exist_ok)

        with patch.object(Path, 'mkdir', capture):
            CORE.decision_receipt(self.home, 'claude', {}, {}, b'{}\n', datetime.now(timezone.utc).isoformat())
        self.assertEqual(modes[0], 0o700)

    def test_one_legacy_scope_left_by_remove_keeps_schema(self):
        state = self.home / 'installation.json'
        CORE.save(state, dict(CORE.read_json(state), schemaVersion=1))
        CORE.install(self.home, 'remove', self.codex)
        remaining = CORE.read_json(state)
        self.assertEqual(set(remaining['agents']), {'claude'})
        self.assertEqual(remaining['schemaVersion'], 1)

    def test_host_id_independent_of_request_digest_and_stop_shape(self):
        trace, item, request, response, _ = self.stop(BLOCK, stop_hook_active=True)
        self.assertEqual(verifier.correlate(trace, [item], request, response), 'STOP')
        altered = dict(item, host=dict(item['host'], session_id='other'))
        self.assertEqual(verifier.correlate(trace, [altered], request, response), 'INCOMPLETE')
        for wire in [b'{}', b'{"continue":true,"stopReason":"V"}', b'{"continue":false}']:
            row = dict(item, responseSha256=CORE.digest(wire))
            self.assertEqual(verifier.correlate(trace, [row], request, wire), 'INCOMPLETE')

    def test_failure_to_persist_still_blocks(self):
        self.store.write_text('occupied', encoding='utf-8')
        result = subprocess.run(self.command, input=json.dumps(self.payload()).encode(),
                                capture_output=True, timeout=20, check=True)
        self.assertIn(b'evidence incomplete', result.stderr)
        self.assertEqual(json.loads(result.stdout).get('decision'), 'block')
        self.assertEqual(self.store.read_bytes(), b'occupied')

    def test_cached_guard_checks_bytes_before_execution(self):
        Path(self.core).write_bytes(b'print("{}")\n')
        result = subprocess.run(self.command, input=b'{}', capture_output=True, timeout=20, check=True)
        reply = json.loads(result.stdout)
        self.assertIs(reply.get('continue'), False)
        self.assertIn('Core missing or changed', reply.get('stopReason', ''))
        self.assertFalse(self.store.exists())
