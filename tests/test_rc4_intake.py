"""Exercise the transport and the second review's failure modes without starting hosts."""
import ast
import io
import json
import subprocess
import sys
import unittest

import test_rc4_capture as capture
import test_rc4_limited as prior
from test_rc4_observer import A, START, END, PATH, digest, wire

cap = capture.cap


class Output(io.BytesIO):
    def close(self):
        self.sent = list(map(json.loads, self.getvalue().splitlines()))
        super().close()


class Intake(unittest.TestCase):
    setUp = capture.base.Batch.setUp
    run_batch = capture.base.Batch.run_batch
    reject = capture.base.Batch.reject
    limited = capture.base.Batch.limited
    lines = capture.Capture.lines
    collect = capture.Capture.collect
    codex = prior.Limited.codex
    claude = prior.Limited.claude
    child = prior.Limited.child

    def test_preserve_partial(self):
        a, b = map(wire, self.lines('codex'))
        for bad in (b'private text\n', b'\n', b'x' * (cap.obs.MAX_BYTES + 1), b'{}', a):
            output = cap.record(io.BytesIO(a+b+bad), 'native-codex', 'v', 'r')
            self.assertEqual(output.get('status'), 'INCOMPLETE')
            self.assertEqual(output['nativeAcceptance'], 'UNVERIFIED')
            items = output['notifications']
            self.assertEqual([cap.b64decode(x['line']) for x in items[:2]], [a, b])
            self.assertTrue(all(cap.obs.stamp(x['arrived']) and x['sha256'] == digest(cap.b64decode(x['line']))
                                for x in items))
            self.assertEqual(len(items), 3 if bad == a else 2)
            with self.assertRaises(ValueError):
                list(cap.pairs(output))
            index = self.base / 'index'
            index.write_bytes(wire(output))
            policy = {k: output[k] for k in ('hostVersion', 'runtimeVersion', 'lane', 'toolSha256')}
            policy.update(captureSha256=digest(index.read_bytes()), bindings=[{}])
            self.trace.write_bytes(wire(policy))
            with self.assertRaisesRegex(ValueError, 'INCOMPLETE_CAPTURE'):
                cap.prepare(index, self.trace)
        result = subprocess.run([sys.executable, '-I', '-B', str(capture.TOOL), 'record',
                                 'native-codex', 'v', 'r'], input=a+b+b'private text\n',
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(b'private text', result.stdout+result.stderr)
        self.assertEqual(len(json.loads(result.stdout)['notifications']), 2)

        class Interrupt(io.BytesIO):
            def readline(self, n):
                line = super().readline(n)
                if not line:
                    raise KeyboardInterrupt
                return line
        try:
            data = cap.record(Interrupt(a), 'native-codex', 'v', 'r')
        except KeyboardInterrupt:
            self.fail('interrupted input must preserve the first raw notification')
        self.assertEqual(data.get('status'), 'INCOMPLETE')
        self.assertEqual(data['notifications'][0]['sha256'], digest(a))

    def test_operator_recipe(self):
        # Parse, never execute, the human-only session example.
        doc = (capture.ROOT / 'docs/rc4-evidence.md').read_text('utf8')
        code = doc.split("$client = @'\n", 1)[1].split("\n'@", 1)[0]
        tree = ast.parse(code)
        self.assertIn('cap.CodexClient', code)
        self.assertIn('cap.record(p.stdout', code)
        self.assertIn('"--include-hook-events"', code)
        self.assertIn('"stdio://"', code)
        self.assertFalse(any(k.arg in ('text', 'encoding', 'shell', 'universal_newlines')
                             for k in ast.walk(tree) if isinstance(k, ast.keyword)))
        self.assertIn('唯一的同步 Hook', doc)

    def test_duplex(self):
        startup = [dict(id=1, result={}), dict(id=2, result=dict(thread=dict(id='s', cwd=PATH))),
                   dict(id=3, result=dict(turn=dict(id='t')))]
        finish = dict(method='turn/completed', params=dict(threadId='s', turn=dict(id='t', status='completed')))
        pair = self.lines('codex')

        def run(messages):
            source = io.BytesIO(b''.join(map(wire, messages)))
            sink = Output()
            client = cap.CodexClient(sink, PATH, 'synthetic')
            data = cap.record(source, 'native-codex', 'host', 'runtime', client=client)
            if not sink.closed:
                sink.close()
            return data, sink.sent

        out, sent = run(startup + pair + [finish])
        self.assertEqual([x['method'] for x in sent], ['initialize', 'initialized', 'thread/start', 'turn/start'])
        self.assertEqual(sent[2]['params'], {'cwd': PATH})
        self.assertEqual(sent[3]['params'], {'threadId': 's', 'input': [{'type': 'text', 'text': 'synthetic'}]})
        self.assertEqual(out['provider']['turnCompletion'], 'completed')
        self.assertEqual([x['sha256'] for x in out['notifications']], [digest(wire(m)) for m in pair])
        self.assertNotIn('synthetic', json.dumps(out))
        for bad in ([], [dict(id=4, method='item/commandExecution/requestApproval')],
                    [dict(id=2, error={})], [dict(finish, params=dict(threadId='s', turn=dict(id='t', status='failed')))]):
            data, sent = run(startup + pair + bad)
            self.assertEqual(data.get('status'), 'INCOMPLETE')
            self.assertEqual(len(sent), 4)
            self.assertEqual(len(data['notifications']), 2)
        data, sent = run(startup[:1]+[dict(id=2, result=dict(thread=dict(id='s', cwd='/other')))])
        self.assertEqual(data.get('status'), 'INCOMPLETE')
        self.assertEqual(len(sent), 3)
        child = self.lines('codex')
        for msg in child:
            msg['params'].update(threadId='child', turnId='other')
            msg['params']['run'].update(eventName='subagentStop')
        thread = dict(id='child', source=dict(subAgent=dict(thread_spawn=dict(parent_thread_id='s', depth=1))))
        evidence = dict(method='thread/started', params=dict(thread=thread))
        end = dict(method='turn/completed', params=dict(threadId='child', turn=dict(id='other', status='completed')))
        out, _ = run(startup+[evidence]+child+[end]+pair+[finish])
        self.assertIn('provider', out)
        self.assertEqual(out['provider']['children']['child']['sourceSha256'], digest(wire(evidence)))
        self.assertNotIn('thread_spawn', json.dumps(out))
        thread['parentThreadId'] = 'unrelated'
        for stream in (child+[end], [evidence]+child+[end]):
            self.assertEqual(run(startup+stream+[finish])[0].get('status'), 'INCOMPLETE')

    def simulate(self, events, lane='native-codex'):
        sink = Output()
        client = cap.CodexClient(sink, PATH, 'fixture')
        stream = io.BytesIO(b''.join(map(wire, events)))
        times = iter('2026-02-28T23:59:%02dZ' % i for i in range(45, 60))
        result = cap.record(stream, lane, 'host', 'runtime', now=times.__next__, client=client)
        closed = sink.closed
        if not closed:
            sink.close()
        return result, closed

    def scenario(self):
        setup = [dict(id=1, result={}), dict(id=2, result=dict(thread=dict(id='s', cwd=PATH))),
                 dict(id=3, result=dict(turn=dict(id='t')))]
        start = dict(method='thread/started', params=dict(thread=dict(id='c', parentThreadId=None, turns=[],
                     source=dict(subAgent=dict(thread_spawn=dict(parent_thread_id='s', depth=1))))))
        child = self.lines('codex')
        for msg in child:
            msg['params'].update(threadId='c', turnId='other')
            msg['params']['run'].update(eventName='subagentStop')
        end = dict(method='turn/completed', params=dict(threadId='c', turn=dict(id='other', status='completed')))
        finish = dict(method='turn/completed', params=dict(threadId='s', turn=dict(id='t', status='completed')))
        return setup, start, child, end, finish

    def test_turn_guards(self):
        setup, start, pair, end, finish = self.scenario()
        stop = self.lines('codex')
        normal = setup+stop+[finish]
        data, closed = self.simulate(normal)
        self.assertTrue(closed)
        self.assertEqual(data['provider']['turnId'], 't')
        for first in (dict(setup[0], id=True), dict(setup[0], id=9), dict(setup[0], error={}),
                      dict(setup[0], method='item/fileChange/requestApproval')):
            self.assertEqual(self.simulate([first]+normal[1:])[0].get('status'), 'INCOMPLETE')
        for tid, turn in [('s', 'wrong'), ('other', 't')]:
            wrong = dict(finish, params=dict(threadId=tid, turn=dict(id=turn, status='completed')))
            self.assertEqual(self.simulate(setup+stop+[wrong])[0].get('status'), 'INCOMPLETE')
            changed = [dict(m, params=dict(m['params'], threadId=tid, turnId=turn)) for m in stop]
            self.assertEqual(self.simulate(setup+changed+[finish])[0].get('status'), 'INCOMPLETE')
        for stream in (setup+[finish], normal+[finish], setup+[start, start]+pair+[end, finish],
                       setup+[start]+pair+[finish], setup+pair+[end, finish]):
            self.assertEqual(self.simulate(stream)[0].get('status'), 'INCOMPLETE')
        other, _ = self.simulate(setup+self.lines('claude')+[finish], 'native-claude')
        self.assertEqual(other.get('status'), 'INCOMPLETE')
        with self.assertRaises(ValueError):
            cap.collect(io.BytesIO(b''.join(map(wire, self.lines('claude')))), 'native-claude', 'v', 'r',
                        client=cap.CodexClient(Output(), PATH, 'x'))
        with self.assertRaises(ValueError):
            cap.CodexClient(Output(), PATH, 'x').observe(
                dict(method='thread/started', params=dict(thread=dict(id='c', parentThreadId='c'))), b'{}\n', START)
        empty = cap.CodexClient(Output(), PATH, 'x')
        empty.done = True
        with self.assertRaises(ValueError):
            empty.finish()

    def test_source_and_end(self):
        setup, start, pair, end, finish = self.scenario()

        def capture(thread, done=end):
            first = dict(start, params=dict(thread=thread))
            return self.simulate(setup+[first]+pair+[done, finish])[0]
        thread = start['params']['thread']
        for accepted in [thread, dict(thread, parentThreadId='s'), dict(id='c', parentThreadId='s')]:
            accepted_result = capture(accepted)
            self.assertIn('provider', accepted_result)
            self.assertEqual(accepted_result['provider']['children']['c']['parent'], 's')
        for rejected in [dict(thread, parentThreadId='other'), dict(thread, preview='private-text'),
                         dict(thread, turns=[{'items': ['private-text']}]), dict(id='c', parentThreadId='wrong'),
                         dict(id='c', source={'subagent': thread['source']['subAgent']}),
                         dict(thread, source=dict(subAgent=dict(thread_spawn=dict(parent_thread_id='s', depth=2))))]:
            result = capture(rejected)
            self.assertEqual(result.get('status'), 'INCOMPLETE')
            self.assertNotIn('private-text', json.dumps(result))
        for change in [dict(items=['private-text']), dict(id='other-turn'), dict(status='failed')]:
            result = capture(thread, dict(end, params=dict(threadId='c', turn=dict(end['params']['turn'], **change))))
            self.assertEqual(result.get('status'), 'INCOMPLETE')
            self.assertNotIn('private-text', json.dumps(result))

    def test_server_boundaries(self):
        setup, start, pair, end, finish = self.scenario()
        extra = dict(environments=None, extra=None, attachedToThreadId=None, canAcceptDirectInput=True,
                     daybreakEnabled=None, daybreakProgramPropagationEnrolled=None)
        reply = dict(type='agentMessage', id='i', text='fixture 測試', phase=None,
                     moderation=None, delivery=None, questions=None, memoryCitation=None)
        for stamped, fields, summary in [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 1)]:
            thread = dict(start['params']['thread'], **(extra if fields else {}))
            turn = dict(end['params']['turn'], items=[reply] if summary else [],
                        itemsView='summary' if summary else 'notLoaded')
            a = dict(start, params=dict(thread=thread))
            b = dict(end, params=dict(threadId='c', turn=turn))
            events = [a]+pair+[b]+self.lines('codex')+[finish]
            if stamped:
                for i, event in enumerate(events):
                    event['emittedAtMs'] = 1767110400000+i
            data, closed = self.simulate(setup+events)
            self.assertTrue(closed)
            self.assertIn('provider', data)
            record = data['provider']['children']['c']
            for item, original in [(record['start'], a), (record['ends']['other'], b)]:
                self.assertEqual(cap.b64decode(item['line']), wire(original))
                self.assertEqual(item['sha256'], digest(wire(original)))
            self.assertEqual(record['ends']['other']['arrived'], '2026-02-28T23:59:51Z')
        self.assertEqual(self.simulate(setup+events[1:])[0].get('status'), 'INCOMPLETE')

    def test_auxiliary_source(self):
        setup, start, pair, end, finish = self.scenario()
        for source in ('review', 'compact', 'memory_consolidation', {'other': 'fixture'}):
            thread = dict(id='c', parentThreadId='s', source=dict(subAgent=source))
            begin = setup+[dict(start, params=dict(thread=thread))]
            data, _ = self.simulate(begin+self.lines('codex')+[finish])
            self.assertIn('provider', data)
            self.assertEqual(data['provider']['children'], {})
            self.assertEqual(self.simulate(begin+pair+[end, finish])[0].get('status'), 'INCOMPLETE')
        child = start['params']['thread']
        for value in (True, 0, 2):
            kind = dict(thread_spawn=dict(parent_thread_id='s', depth=value))
            with self.assertRaises(ValueError):
                cap.child_source(dict(start, params=dict(thread=dict(child, source=dict(subAgent=kind)))))
        child['source']['subAgent']['thread_spawn']['parent_thread_id'] = ''
        with self.assertRaises(ValueError):
            cap.child_source(start)

    def test_boundary_rejections(self):
        setup, start, pair, end, finish = self.scenario()
        for item in (start, end):
            for bad in (dict(item, emittedAtMs=True), dict(item, emittedAtMs='1'), dict(item, history=[]),
                        dict(item, params=dict(item['params'], prompt='private'))):
                with self.assertRaises(ValueError):
                    cap.boundary(bad, wire(bad), START)
            with self.assertRaises(ValueError):
                cap.boundary(item, wire(item)+b'\n', START)
        for edit in (dict(other=[]), dict(extra={'prompt': 'private'}), dict(canAcceptDirectInput=1)):
            bad = dict(start, params=dict(thread=dict(start['params']['thread'], **edit)))
            with self.assertRaises(ValueError):
                cap.boundary(bad, wire(bad), START)
        reply = dict(type='agentMessage', id='i', text='fixture')
        for edit in (dict(items=[reply, reply]), dict(items=[dict(reply, type='userMessage')]),
                     dict(items=[dict(reply, text=0)]), dict(items=[dict(reply, history=[])]),
                     dict(items=[dict(reply, memoryCitation={'entries': []})]), dict(items=None),
                     dict(itemsView='full'), dict(error={'reason': 'private'}), dict(unknown=None)):
            turn = dict(end['params']['turn'], itemsView='summary', items=[reply])
            turn.update(edit)
            bad = dict(end, params=dict(threadId='c', turn=turn))
            with self.assertRaises(ValueError):
                cap.boundary(bad, wire(bad), START)
        for events in ([start]+pair+[end, end], [start]+pair+[end, finish, end]):
            self.assertEqual(self.simulate(setup+events)[0].get('status'), 'INCOMPLETE')

    def test_subagent_plan_is_held(self):
        for name in ('rc4-evidence.md', 'rc4-windows-uat.md'):
            doc = (capture.ROOT / 'docs' / name).read_text('utf8')
            self.assertIn('S01、S02 不得執行', doc)
            self.assertIn('thread/started', doc)

    def test_recomputable_lineage(self):
        setup, start, pair, end, finish = self.scenario()
        data, _ = self.simulate(setup+[start]+pair+[end, finish])
        self.assertIn('provider', data)
        record = data['provider']['children']['c']
        last = record['ends']['other']
        self.assertEqual(cap.b64decode(record['start']['line']), wire(start))
        self.assertEqual(cap.b64decode(last['line']), wire(end))
        sidecar = dict(rootSession='s', parentThread='s', childThread='c', agentId='c', turnId='other',
                       validFrom=record['start']['arrived'], validUntil=last['arrived'], sourceSha256=digest(wire(start)))
        index = self.base/'index'
        s, e = data['notifications']
        binding = {k: self.event[k] for k in ('root', 'coreSha256', 'proofSha256', 'eventId')}
        binding.update(session_id='s', startSha256=s['sha256'], endSha256=e['sha256'])
        pins = {k: data[k] for k in ('lane', 'hostVersion', 'runtimeVersion', 'toolSha256')}

        def check(source, attachment):
            index.write_bytes(wire(source))
            (self.base/'one.lineage').write_bytes(wire(attachment))
            event = dict(binding, lineage=digest(wire(attachment)))
            self.trace.write_bytes(wire(dict(pins, captureSha256=digest(index.read_bytes()), bindings=[event],
                                             before={}, after={}, history=[])))
            return cap.prepare(index, self.trace)
        self.assertEqual(check(data, sidecar)['events'][0]['session_id'], 's')
        for target, key in ((record, 'parent'), (record, 'sourceSha256'), (data['provider'], 'rootThread')):
            original = target[key]
            target[key] = 'f'*64
            with self.assertRaises(ValueError):
                check(data, sidecar)
            target[key] = original
        saved = last.copy()
        for p in [dict(end['params'], threadId='s'), dict(threadId='c', turn=dict(id='t', status='completed'))]:
            other = dict(end, params=p)
            last.update(cap.boundary(other, wire(other), saved['arrived']))
            with self.assertRaises(ValueError):
                check(data, sidecar)
            last.update(saved)
        last['sha256'] = 'f'*64
        with self.assertRaises(ValueError):
            check(data, sidecar)
        last.update(saved)
        for edit in (dict(validFrom='2026-02-28T23:00:00Z'), dict(validUntil=END), dict(sourceSha256='f'*64)):
            with self.assertRaises(ValueError):
                check(data, dict(sidecar, **edit))
        for item in (record['start'], last):
            original = item['line']
            item['line'] = cap.b64encode(b'{}\n').decode()
            with self.assertRaises((ValueError, KeyError)):
                check(data, sidecar)
            item['line'] = original
        self.assertEqual(check(data, sidecar)['events'][0]['session_id'], 's')

    def test_wire_pins(self):
        pins = {k: self.event[k] for k in (*cap.obs.PINS, *self.host, 'observation', 'start', 'end')}
        pins.update(history=[], lane='t3-codex', invocation=A)
        trace = {k: self.event[k] for k in (*cap.obs.PINS, 'exit', 'start', 'end')}
        self.file.write_bytes(wire(self.row))
        for name, raw in [('request.json', self.request), ('response.bin', self.response),
                          ('trace.json', wire(trace)), ('before.json', wire({})),
                          ('after.json', wire({self.file.name: digest(self.file.read_bytes())}))]:
            (self.base/name).write_bytes(raw)
        self.assertEqual(cap.wire(self.base, pins)['status'], 'STRICT_CORRELATION_ONLY')
        for change in [dict(exit=1), dict(start='2026-02-28T00:00:00Z'), dict(root='/other')]:
            (self.base/'trace.json').write_bytes(wire(dict(trace, **change)))
            with self.assertRaises(ValueError):
                cap.wire(self.base, pins)
        (self.base/'trace.json').write_bytes(wire(trace))
        for change in [dict(cwd='/other'), dict(hook_event_name='SubagentStop'), dict(stop_hook_active=True)]:
            (self.base/'request.json').write_bytes(wire(dict(json.loads(self.request), **change)))
            with self.assertRaises(ValueError):
                cap.wire(self.base, pins)

    def test_binding(self):
        a, b = self.lines('codex')
        second = self.lines('codex')
        for item in second:
            item['params']['run']['id'] = 'another'
        a['params']['run']['status'] = 'completed'
        with self.assertRaises(ValueError):
            self.collect('native-codex', [a, b])
        a['params']['run']['status'] = 'running'
        data = self.collect('native-codex', [a, b, *second])
        index = self.base / 'index'
        index.write_bytes(wire(data))
        items = data['notifications']
        event = {k: self.event[k] for k in ('root', 'coreSha256', 'proofSha256', 'eventId')}
        one, two = [dict(event, startSha256=s['sha256'], endSha256=e['sha256'])
                    for s, e in (items[:2], items[2:])]
        two['eventId'] = 'two'
        pins = {k: data[k] for k in ('lane', 'hostVersion', 'runtimeVersion', 'toolSha256')}
        pins.update(captureSha256=digest(index.read_bytes()), before={}, after={}, history=[])
        # Use a later independent interval for the second pair.
        items[3]['arrived'] = '2026-03-01T00:00:04Z'
        index.write_bytes(wire(data))
        pins['captureSha256'] = digest(index.read_bytes())

        def bind(*events):
            self.trace.write_bytes(wire(dict(pins, bindings=list(events))))
            return cap.prepare(index, self.trace)
        self.assertEqual(len(bind(one, two)['events']), 2)
        for bad in ([dict(one, startSha256='8'*64), two], [one], [dict(one, exit=0), two],
                    [one, dict(two, eventId='ONE')], [one, two, dict(two, eventId='extra')]):
            with self.assertRaises((ValueError, KeyError)):
                bind(*bad)
        items[0]['arrived'], items[1]['arrived'] = END, START
        with self.assertRaises(ValueError):
            list(cap.pairs(data))
        items[0]['arrived'], items[1]['arrived'] = START, END
        items[0]['sha256'] = '0'*64
        with self.assertRaises(ValueError):
            list(cap.pairs(data))

    def test_child_and_clock(self):
        row, _ = self.child()
        self.reject([row], [self.child(validFrom=END)[1]])
        row, event = self.child('s')
        self.reject([row], [event])
        self.reject(events=[dict(self.codex(), lineage='a'*64)])
        event = self.codex()
        run = event['native']['params']['run']
        run.update(startedAt=1772323201, completedAt=1772323200)
        with self.assertRaises(ValueError):
            cap.obs.from_native(event)
        run.update(startedAt=1772323200, completedAt=1772323200)
        self.reject([dict(self.row, startedAt='2026-03-01T00:00:01Z', finishedAt='2026-03-01T00:00:01Z')], [event])
        self.reject(events=[self.codex(outerCompletion=dict(turn='failed'))])

    def test_outcome_and_format(self):
        row, event = self.claude({})
        for status in ('cancelled', 'error', None, 0, 'unknown'):
            self.reject([row], [dict(event, native=dict(event['native'], outcome=status))])
        ok = dict(event, native=dict(event['native'], outcome='success'))
        self.assertEqual(self.run_batch([row], [ok])['status'], 'LIMITED')
        for text in ('👩\u200d💻 修正', 'a\u200bb', '\x1b[31mred\x1b[0m', '\ufeff測試\u00ad'):
            row, event = self.claude(dict(decision='block', reason=text), 'REMEDIATE')
            self.assertEqual(self.run_batch([row], [event])['status'], 'LIMITED')
        for blank in ('\u200d', '\ufeff \n', ' \r\n'):
            row, event = self.claude(dict(decision='block', reason=blank), 'REMEDIATE')
            self.reject([row], [event])
