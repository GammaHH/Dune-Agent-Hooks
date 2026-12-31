"""Synthetic evidence with independent observer pins. No saved host transcripts."""
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_seed import ROOT
from support import Fixture

TOOL = ROOT / 'tools/observe_decisions.py'
spec = importlib.util.spec_from_file_location('observer_rc4', TOOL)
obs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(obs)
A = 'a' * 32
B = 'b' * 32
CORE_PIN = '1' * 64
PROOF = '2' * 64
START = '2026-03-01T08:00:00+08:00'
END = '2026-03-01T00:00:03Z'
PATH = '/project/雪 空格'


def wire(value):
    return (json.dumps(value, ensure_ascii=False) + '\n').encode()


def digest(data):
    return sha256(data).hexdigest()


class Batch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve() / '案例 λ'
        self.delta = self.base / 'delta'
        self.delta.mkdir(parents=True)
        self.trace = self.base / 'observer.json'
        self.file = self.delta / (A + '.json')
        self.host = dict(session_id='s', turn_id='t', hook_event_name='Stop', stop_hook_active=False)
        self.request = json.dumps(dict(self.host, cwd=PATH), indent=2, ensure_ascii=False).encode() + b'\n'
        self.response = b'{}\n'
        (self.base / 'one.request').write_bytes(self.request.replace(b'\n', b'\r\n'))
        (self.base / 'one.response').write_bytes(self.response)
        self.event = dict(eventId='one', agent='codex', root=PATH, exit=0, observation='completed',
                          start=START, end=END, coreSha256=CORE_PIN, proofSha256=PROOF, **self.host,
                          request=digest((self.base / 'one.request').read_bytes()), response=digest(self.response))
        self.row = dict(schemaVersion=1, invocation=A, agent='codex', host=self.host, root=PATH,
                        coreVersion='0.3.0-rc.4', startedAt='2026-03-01T00:00:01Z',
                        finishedAt='2026-03-01T00:00:02+00:00', coreSha256=CORE_PIN, proofSha256=PROOF,
                        responseSha256=digest(self.response), inputSha256=digest(self.request),
                        checkerExecuted=True, rules=[], decision='PASS')

    def run_batch(self, rows=None, events=None, **changes):
        for path in self.delta.iterdir():
            path.unlink()
        after = {}
        for row in rows if rows is not None else [self.row]:
            data = wire(row)
            key = row['invocation']
            (self.delta / (key + '.json')).write_bytes(data)
            after[key] = digest(data)
        batch = dict(schemaVersion=1, history=[], before={}, after=after,
                     events=[self.event] if events is None else events)
        self.trace.write_bytes(wire({**batch, **changes}))
        return obs.correlate(self.trace, self.delta)

    def command(self, trace=None, delta=None, code=1):
        p = subprocess.run([sys.executable, '-I', '-B', str(TOOL), 'correlate',
                            str(trace or self.trace), str(delta or self.delta)], capture_output=True, timeout=10)
        self.assertEqual(p.returncode, code, p.stderr)
        data = json.loads(p.stdout)
        self.assertEqual(data['nativeAcceptance'], 'UNVERIFIED')
        self.assertNotIn('session_id": "s"', p.stdout.decode())
        return data

    def reject(self, *args, **kwargs):
        data = self.run_batch(*args, **kwargs)
        self.assertEqual(data['status'], 'INCOMPLETE')
        self.assertTrue(data['problems'])
        for item in data['events']:
            self.assertEqual(item['correlatedDecision'], 'INCOMPLETE')
        return data

    def test_crlf_unicode_offsets_and_observer_bytes(self):
        self.run_batch()
        self.assertEqual(obs.snapshot(self.delta), {A: digest(self.file.read_bytes())})
        data = self.command(code=0)
        self.assertEqual(data['events'][0]['correlatedDecision'], 'PASS')
        self.assertEqual(data['events'][0]['coverage'], 'UNKNOWN')
        self.reject([dict(self.row, inputSha256='3' * 64)])
        self.reject([dict(self.row, responseSha256='4' * 64)])
        self.reject([dict(self.row, inputSha256=digest(wire(json.loads(self.request))))])
        (self.base / 'one.request').write_bytes(wire(json.loads(self.request)))
        self.command()

    def test_scope_and_clock(self):
        for key, value in [('agent', 'claude'), ('root', '/other'), ('coreSha256', '0' * 64),
                           ('proofSha256', '3' * 64), ('finishedAt', '2026-03-01T00:00:05Z'),
                           ('finishedAt', START), ('startedAt', '2026-03-01T00:00:01'),
                           ('coreVersion', '0.3.0-rc.3'), ('decision', 'SKIP_NOT_APPLICABLE'),
                           ('checkerExecuted', 1), ('schemaVersion', True), ('rules', [42])]:
            with self.subTest(key=key, value=value):
                self.reject([{**self.row, key: value}])
        for change in [dict(exit=1), dict(exit=False), dict(start=END), dict(root='relative'),
                       dict(session_id=''), dict(observation='blocked'), dict(eventId='../outside')]:
            self.reject(events=[{**self.event, **change}])

    def test_optional_identifiers_and_event_identity(self):
        for change in [dict(session_id='other'), dict(turn_id='other'), dict(hook_event_name='SubagentStop'),
                       dict(stop_hook_active=1), dict(session_id=1), dict(agent_id=[]), dict(prompt_id='')]:
            self.reject([dict(self.row, host={**self.host, **change})])
        event = self.limited()
        for key in ('turn_id', 'session_id'):
            self.reject(events=[{k: v for k, v in event.items() if k != key}])
        for key in ('prompt_id', 'agent_id'):
            link = wire(dict(rootSession='s', parentThread='s', childThread='expected', turnId='t',
                             agentId='expected', validFrom=START, validUntil=END, sourceSha256='a' * 64))
            (self.base / 'one.lineage').write_bytes(link)
            e = {**event, key: 'expected', 'hook_event_name': 'SubagentStop',
                 'agent_id': 'expected', 'lineage': digest(link)}
            row = dict(self.row, host={**self.host, key: 'expected', 'hook_event_name': 'SubagentStop',
                                      'agent_id': 'expected'})
            self.assertEqual(self.run_batch([row], [e])['status'], 'LIMITED')
            self.reject([row], [{**e, key: 'different'}])

    def limited(self):
        return {k: v for k, v in self.event.items() if k not in ('response', 'request')}

    def test_ambiguous_replay_and_deltas(self):
        a = self.row
        b = dict(a, invocation=B, startedAt='2026-03-01T00:00:01.1Z')
        for rows in ([a, b], [b, a]):
            result = self.reject(rows)
            self.assertEqual(result['events'][0]['correlation'], 'AMBIGUOUS')
            self.assertEqual(len(result['receipts']), 2)
        self.assertIn('REPLAY', self.reject(history=[A])['problems'])
        self.reject(before={A: digest(wire(a))})
        self.reject(before={B: digest(wire(b))})
        self.reject(after={})
        self.reject(after={A: '9' * 64})
        self.assertEqual(self.reject(after={A: digest(wire(a)), B: digest(wire(b))})['missing'], [B])
        self.reject([])
        self.reject(events=[self.event, self.event])
        self.reject(events=[self.event, dict(self.limited(), eventId='two')])
        other = dict(b, host=dict(self.host, session_id='unrelated'))
        result = self.reject([a, other])
        self.assertEqual(result['events'][0]['excluded'][B], 'OTHER_SESSION')
        self.assertIn('UNPAIRED_RECEIPT', result['problems'])
        skip = dict(b, decision='SKIP_NOT_APPLICABLE')
        for key in ('proofSha256', 'rules', 'checkerExecuted'):
            del skip[key]
        self.assertEqual(self.reject([a, skip])['events'][0]['correlation'], 'AMBIGUOUS')

    def test_concurrent_governed_and_ungoverned(self):
        second = dict(self.limited(), eventId='two', session_id='other', proofSha256=None)
        skip = dict(self.row, invocation=B, decision='SKIP_NOT_APPLICABLE', host=dict(self.host, session_id='other'))
        for k in ('proofSha256', 'rules', 'checkerExecuted'):
            del skip[k]
        report = self.run_batch([skip, self.row], [self.event, second])
        self.assertEqual(report['status'], 'LIMITED')
        self.assertEqual([x['candidates'] for x in report['events']], [[A], [B]])
        self.assertEqual(report['events'][0]['correlatedDecision'], 'INCOMPLETE')
        self.assertEqual(report['receipts'][1]['recordedDecision'], 'SKIP_NOT_APPLICABLE')
        self.reject([skip], [dict(second, proofSha256=PROOF)])
        self.reject([self.row], [dict(self.limited(), proofSha256=None)])

    def test_codex_completed_never_implies_pass(self):
        event = dict(eventId='one', agent='codex', root=PATH, coreSha256=CORE_PIN, proofSha256=PROOF,
                     exit=None, start=START, end=END, native={'method': 'hook/completed', 'params': {
                         'threadId': 's', 'turnId': 't', 'run': {'eventName': 'stop', 'status': 'completed'}}})
        self.run_batch(events=[event])
        record = self.command(code=2)['events'][0]
        self.assertEqual(record['correlation'], 'IDENTITY_ONLY')
        self.assertEqual(record['correlatedDecision'], 'INCOMPLETE')
        self.assertTrue({'response', 'request', 'exit', 'stop_hook_active'} <= set(record['unverified']))
        self.reject(events=[dict(event, turn_id='other')])
        self.reject(events=[dict(event, exit=5)])
        self.reject(events=[dict(event, native={})])
        event['native']['params']['run']['status'] = 'blocked'
        self.reject(events=[event])

    def test_claude_native_two_stops(self):
        rows, events = [], []
        for i, (status, output) in enumerate([('REMEDIATE', {'decision': 'block', 'reason': '雪'}),
                                               ('STOP', {'continue': False, 'stopReason': '再次拒絕'})]):
            response = wire(output)
            native = dict(subtype='hook_response', session_id='s', hook_event='Stop', written_at=END,
                          stdout=response.decode(), exit_code=0)
            events.append(dict(eventId=str(i), agent='claude', start=START, end=END, native=native,
                               observation='unknown', coreSha256=CORE_PIN, proofSha256=PROOF, root=PATH))
            rows.append(dict(self.row, agent='claude', invocation=(B, A)[i], decision=status,
                             responseSha256=digest(response), host=dict(hook_event_name='Stop', session_id='s',
                                                                       prompt_id='p', stop_hook_active=bool(i))))
        data = self.run_batch(rows, events)
        self.assertEqual(data['status'], 'LIMITED')
        self.assertEqual([x['candidates'] for x in data['events']], [[B], [A]])
        self.assertTrue(all(x['correlation'] == 'RESPONSE_MATCHED' and 'stdout' in x['verified']
                            and 'response' in x['unverified'] for x in data['events']))
        self.reject(rows, [events[0], dict(events[0], eventId='different')])
        self.reject([dict(rows[0], decision='STOP')], [events[0]])
        self.reject([rows[1]], [dict(events[1], observation='blocked')])
        self.reject([rows[0]], [dict(events[0], native=dict(events[0]['native'], exit_code=1))])
        self.reject([rows[0]], [dict(events[0], native=dict(events[0]['native'], written_at=START))])
        self.reject([rows[0]], [dict(events[0], native=dict(events[0]['native'], stdout='{}\n'))])

    def test_response_and_coverage(self):
        for output, expected in [({'systemMessage': 'Dune did not check comments in 1 changed file(s): x'}, 'LIMITED'),
                                 ({'systemMessage': 'advisory'}, 'NOTICE'), ({}, 'UNKNOWN')]:
            response = wire(output)
            (self.base / 'one.response').write_bytes(response)
            data = self.run_batch([dict(self.row, responseSha256=digest(response))],
                                  [dict(self.event, response=digest(response))])
            self.assertEqual(data['events'][0]['coverage'], expected)
            self.assertEqual(data['nativeAcceptance'], 'UNVERIFIED')
        for output in [b'{"continue":false}', b'{"continue":1}', b'{"decision":"block"}',
                       b'{"continue":false,"continue":true}', b'{"systemMessage":false}', b'\xff']:
            (self.base / 'one.response').write_bytes(output)
            self.reject([dict(self.row, responseSha256=digest(output))], [dict(self.event, response=digest(output))])

    def test_malformed_and_filename(self):
        for raw in [b'\xff', b'{', b'{"a":0,"a":1}', b'{"x":NaN}', b'[]', b'{}', b'['*100000]:
            self.run_batch()
            self.trace.write_bytes(raw)
            self.command()
            self.run_batch()
            self.file.write_bytes(raw)
            self.command()
        self.run_batch()
        self.file.rename(self.delta / (B + '.json'))
        self.assertIn('FILENAME_MISMATCH', self.command()['problems'])
        self.run_batch()
        self.trace.unlink()
        self.command()

    def test_unsafe_paths(self):
        self.run_batch()
        self.command(trace=self.base / 'delta' / '..' / 'observer.json')
        copy = self.base / 'copy'
        os.link(self.trace, copy)
        self.command(trace=copy)
        copy.unlink()
        # The Windows reparse attribute applies to both symlinks and junctions.
        with patch.object(Path, 'lstat', return_value=type('Junction', (), {
                'st_mode': 0o040755, 'st_file_attributes': 0x400})()):
            with self.assertRaises(ValueError):
                obs.path_check(self.delta, True)
        if os.name != 'nt':
            copy.symlink_to(self.delta, target_is_directory=True)
            self.command(delta=copy)
            copy.unlink()
            self.file.rename(copy)
            self.file.symlink_to(copy)
            self.command()


class Pinning(Fixture):
    """Exercise the installed rc.4 command and host-shaped synthetic observations."""
    def test_exact_and_limited_with_isolated_install(self):
        from datetime import datetime, timezone
        import shlex
        from support import CORE

        self.write_checker('print("{}")')
        self.approve_both()
        self.install()
        delta = self.home.with_name(self.home.name + '-receipts')
        trace = self.directory / 'observer.json'
        spec = CORE.read_json(self.home / 'installation.json')['agents']['codex']['handler']
        command = shlex.split(spec['command'])
        common = dict(eventId='wire', agent='codex', root=str(self.repo),
                      coreSha256=digest((ROOT / 'src/dune_hooks/core.py').read_bytes()),
                      proofSha256=CORE.digest(CORE.encode(CORE.adapter(self.repo)[3])))
        request = wire(self.payload(session_id='fixture', turn_id='turn', stop_hook_active=False))
        begin = datetime.now(timezone.utc).isoformat()
        run = subprocess.run(command, input=request, check=True, capture_output=True, timeout=20)
        end = datetime.now(timezone.utc).isoformat()
        self.assertEqual(run.stdout, b'{}\n')
        observed = dict(common, start=begin, end=end, exit=None, native={
            'method': 'hook/completed', 'params': {'threadId': 'fixture', 'turnId': 'turn',
                                                   'run': {'eventName': 'stop', 'status': 'completed'}}})
        batch = dict(schemaVersion=1, before={}, after=obs.snapshot(delta), history=[], events=[observed])
        trace.write_bytes(wire(batch))
        partial = obs.correlate(trace, delta)
        self.assertEqual(partial['status'], 'LIMITED')
        self.assertEqual(partial['events'][0]['correlatedDecision'], 'INCOMPLETE')
        self.assertEqual(partial['receipts'][0]['recordedDecision'], 'PASS')
        (self.directory / 'wire.request').write_bytes(request)
        (self.directory / 'wire.response').write_bytes(run.stdout)
        observed.update(request=digest(request), response=digest(run.stdout), exit=run.returncode)
        trace.write_bytes(wire(batch))
        full = obs.correlate(trace, delta)
        self.assertEqual(full['status'], 'STRICT_CORRELATION_ONLY')
        self.assertEqual(full['nativeAcceptance'], 'UNVERIFIED')
        self.assertEqual(full['events'][0]['correlatedDecision'], 'PASS')
