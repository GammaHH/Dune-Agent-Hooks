"""Offline, synthetic wire and stream inputs. No provider process or real trust."""
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

import test_rc4_observer as base
from test_rc4_observer import A, B, START, END, ROOT, digest, wire

TOOL = ROOT / 'tools/capture_hook_evidence.py'
spec = importlib.util.spec_from_file_location('capture', TOOL)
cap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cap)


class Capture(unittest.TestCase):
    setUp = base.Batch.setUp
    run_batch = base.Batch.run_batch

    def lines(self, agent):
        if agent == 'codex':
            def msg(stage, status):
                return dict(method='hook/'+stage, params=dict(threadId='s', turnId='t',
                            run=dict(id='run1', status=status, eventName='stop', entries=[])))
            return [msg('started', 'running'), msg('completed', 'completed')]
        first = dict(subtype='hook_started', hook_id='id', session_id='s', hook_event='Stop')
        return [first, dict(first, subtype='hook_response', written_at=END, exit_code=0, stdout='{}\n')]

    def collect(self, lane, lines):
        raw = b''.join(wire(m).replace(b'\n', b'\r\n') for m in lines)
        return cap.collect(io.BytesIO(raw), lane, 'fixture', 'demo',
                           now=iter([START, END, END, END, END, END]).__next__)

    def test_four_lanes_raw_roundtrip(self):
        for lane in cap.LANES:
            agent = lane.split('-')[1]
            messages = self.lines(agent)
            data = self.collect(lane, messages)
            self.assertEqual(len(data['notifications']), 2)
            self.assertEqual(data['notifications'][0]['sha256'], digest(wire(messages[0]).replace(b'\n', b'\r\n')))
            index = self.base / 'index'
            index.write_bytes(wire(data))
            pins = {k: data[k] for k in ('lane', 'hostVersion', 'runtimeVersion', 'toolSha256')}
            event = {k: self.event[k] for k in ('root', 'coreSha256', 'proofSha256', 'eventId')}
            start, end = data['notifications']
            event.update(startSha256=start['sha256'], endSha256=end['sha256'])
            row = dict(self.row, agent=agent)
            if agent == 'claude':
                row['host'] = dict(session_id='s', prompt_id='p', hook_event_name='Stop')
            self.file.write_bytes(wire(row))
            pins.update(captureSha256=digest(index.read_bytes()), bindings=[event], history=[], before={},
                        after={A: digest(self.file.read_bytes())})
            path = self.base / 'pins'
            path.write_bytes(wire(pins))
            batch = cap.prepare(index, path)
            self.trace.write_bytes(wire(batch))
            report = cap.obs.correlate(self.trace, self.delta)
            self.assertEqual(report['status'], 'LIMITED')
            self.assertEqual(report['events'][0]['correlatedDecision'], 'INCOMPLETE')
            coarse = json.loads(wire(data))
            coarse['notifications'][0]['arrived'] = END
            index.write_bytes(wire(coarse))
            path.write_bytes(wire(dict(pins, captureSha256=digest(index.read_bytes()))))
            with self.assertRaisesRegex(ValueError, 'INSUFFICIENT_RESOLUTION'):
                cap.prepare(index, path)
            index.write_bytes(wire(data))
            for change in [dict(hostVersion='other'), dict(captureSha256='3'*64), dict(lane='unknown'),
                           dict(bindings=[]), dict(bindings=[dict(event, endSha256='8'*64)])]:
                path.write_bytes(wire(dict(pins, **change)))
                with self.assertRaises(ValueError):
                    cap.prepare(index, path)
            end['line'] = start['line']
            with self.assertRaises(ValueError):
                list(cap.pairs(data))

    def test_reject_incomplete_or_cross_host(self):
        a, b = self.lines('codex')
        other = self.lines('claude')
        for messages in [[a], [b], [a, a, b], [a, b, b], [dict(method='turn/completed')],
                         [a, other[1]], other, [a, dict(b, params=dict(b['params'], threadId='wrong'))]]:
            with self.assertRaises((ValueError, KeyError)):
                self.collect('native-codex', messages)
        with self.assertRaises(ValueError):
            cap.collect(io.BytesIO(b'{"x":1,"x":2}\n'), 'native-codex', 'a', 'b')
        p = subprocess.run([sys.executable, '-I', '-B', str(TOOL)], capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 0)
        self.assertFalse(json.loads(p.stdout)['launchesHost'])
        p = subprocess.run([sys.executable, '-I', '-B', str(TOOL), 'record', 'native-codex', 'test', 'direct'],
                           input=wire(a)+wire({'private': 'not-retained'})+wire(b), capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(len(json.loads(p.stdout)['notifications']), 2)
        self.assertNotIn(b'not-retained', p.stdout)

    def test_wire_rejects_false_admissions(self):
        root = self.base
        pins = {k: self.event[k] for k in (*cap.obs.PINS, *self.host, 'observation', 'start', 'end')}
        pins.update(history=[], lane='t3-codex', invocation=A)
        trace = {k: self.event[k] for k in (*cap.obs.PINS, 'exit', 'start', 'end')}
        for n, data in [('request.json', self.request), ('response.bin', self.response),
                        ('trace.json', wire(trace)), ('before.json', wire({})),
                        ('correlation.json', wire({'correlatedDecision': 'PASS'}))]:
            (root / n).write_bytes(data)

        def stage(row):
            self.file.write_bytes(wire(row))
            (root / 'after.json').write_bytes(wire({self.file.name: digest(self.file.read_bytes())}))
        stage(self.row)
        self.assertEqual(cap.wire(root, pins)['events'][0]['correlatedDecision'], 'PASS')
        for change in [dict(root='/wrong'), dict(responseSha256='0'*64), dict(invocation=B),
                       dict(proofSha256='0'*64), dict(inputSha256='8'*64)]:
            stage(dict(self.row, **change))
            self.assertEqual(cap.wire(root, pins)['status'], 'INCOMPLETE')
        stage(self.row)
        for change in [dict(invocation=B), dict(lane='t3-claude'), dict(session_id='wrong'), dict(turn_id='other'),
                       dict(stop_hook_active=0), dict(coreSha256='f'*64)]:
            with self.assertRaises(ValueError):
                cap.wire(root, dict(pins, **change))
        (root / 'pins.json').write_bytes(wire(pins))
        for failure in [False, True]:
            if failure:
                self.file.unlink()
            p = subprocess.run([sys.executable, '-I', '-B', str(TOOL), 'wire', str(root), str(root/'pins.json')],
                               capture_output=True, timeout=10)
            self.assertEqual(p.returncode, int(failure))
            self.assertEqual(json.loads(p.stdout)['nativeAcceptance'], 'UNVERIFIED')


class Plan(unittest.TestCase):
    def test_subagent_separate(self):
        pwsh = shutil.which('pwsh')
        if not pwsh:
            self.skipTest('PowerShell 7 required')
        kit = ROOT / 'tools/deploy/Prepare-Rc4Uat.ps1'
        for args, count in [([], 8), (['-Machine', 'LAB-4050', '-Agent', 'claude'], 2)]:
            p = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-File', str(kit), '-SubagentStop', *args],
                               capture_output=True, timeout=25)
            self.assertEqual(p.returncode, 0, p.stderr)
            data = json.loads(p.stdout)
            self.assertIs(data['authorizedToExecute'], False)
            cases = data['cases']
            self.assertEqual(len(cases), count)
            self.assertEqual({r['case']['id'] for r in cases}, {'S01', 'S02'})
            self.assertEqual(len({(r['machine'], r['agent'], r['case']['id']) for r in cases}), count)
            self.assertTrue(all(r['status'] == 'NOT RUN' and r['event'] == 'SubagentStop'
                                and r['humanAcceptance'] == 'INSUFFICIENT_EVIDENCE' for r in cases))
