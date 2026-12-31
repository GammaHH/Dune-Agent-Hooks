"""Targeted controls for the LIMITED branch and the rc.4 independent review."""
import unittest
import test_rc4_observer as base

from test_rc4_observer import A, B, START, END, PROOF, digest, wire


class Limited(unittest.TestCase):
    setUp = base.Batch.setUp
    run_batch = base.Batch.run_batch
    limited = base.Batch.limited
    reject = base.Batch.reject
    command = base.Batch.command

    def codex(self, status='completed', event='stop', thread='s', **extra):
        row = self.limited()
        for key in ('session_id', 'turn_id', 'hook_event_name', 'stop_hook_active', 'observation'):
            del row[key]
        run = dict(eventName=event, status=status)
        row.update(exit=None, native=dict(method='hook/completed', params=dict(threadId=thread, turnId='t', run=run)))
        return dict(row, **extra)

    def claude(self, answer, decision='PASS', active=False):
        raw = wire(answer)
        host = dict(session_id='s', prompt_id='p', hook_event_name='Stop', stop_hook_active=active)
        row = dict(self.row, host=host, agent='claude', responseSha256=digest(raw), decision=decision)
        ev = dict(eventId='one', agent='claude', start=START, end=END, observation='unknown',
                  native=dict(subtype='hook_response', session_id='s', hook_event='Stop', written_at=END,
                              stdout=raw.decode(), exit_code=0),
                  root=row['root'], coreSha256=row['coreSha256'], proofSha256=PROOF, exit=None)
        return row, ev

    def test_independent_pins(self):
        ev = self.codex()
        self.assertEqual(self.run_batch(events=[ev])['status'], 'LIMITED')
        for patch in [dict(coreSha256='9' * 64), dict(root='/other'), dict(agent='claude'),
                      dict(host=dict(self.host, hook_event_name='SubagentStop')),
                      dict(host=dict(self.host, session_id='other')), dict(host=dict(self.host, turn_id='other')),
                      dict(startedAt='2026-02-28T00:00:00Z'), dict(finishedAt='2026-03-01T00:00:04Z'),
                      dict(decision='INCOMPLETE'), dict(checkerExecuted=False), dict(proofSha256='5' * 64)]:
            with self.subTest(patch=patch):
                self.reject([{**self.row, **patch}], [ev])
        self.reject(events=[self.codex(status='failed')])
        self.reject(events=[self.codex(session_id='different')])
        self.reject(events=[self.codex(exit=3)])
        self.reject(events=[dict(self.limited(), agent='claude')], rows=[dict(self.row, agent='claude')])
        self.reject(events=[self.codex(proofSha256=None)])
        self.reject(events=[{k: v for k, v in ev.items() if k != 'root'}])
        self.reject(events=[{k: v for k, v in ev.items() if k != 'exit'}])
        self.reject(events=[{k: v for k, v in ev.items() if k != 'native'}])

    def test_delta_invariants(self):
        e = self.codex()
        r = self.row
        result = self.reject(events=[e], before={A: digest(wire(r))})
        self.assertIn('REPLAY', result['problems'])
        self.assertIn('SNAPSHOT_INVALID', self.reject(events=[e], before={B: '0'*64})['problems'])
        self.assertIn('INCOMPLETE_DELTA', self.reject(events=[e], after={A: digest(wire(r)), B: '0'*64})['problems'])
        self.assertIn('DELTA_MISMATCH', self.reject(events=[e], after={A: '9'*64})['problems'])
        self.assertIn('UNMATCHED_EVENT', self.reject([], [e])['problems'])
        self.reject(events=[e], history=[A])
        self.reject([r, dict(r, invocation=B)], [e])
        self.reject([r], [e, dict(e, eventId='two')])
        other = dict(r, invocation=B, host=dict(self.host, session_id='second'))
        self.assertIn('UNPAIRED_RECEIPT', self.reject([r, other], [e])['problems'])
        self.reject([r, other], [e, self.codex(thread='second', eventId='ONE')])
        self.assertEqual(self.run_batch([r, other], [e, self.codex(thread='second', eventId='two')])['status'], 'LIMITED')
        self.run_batch(events=[e])
        self.command(code=2)
        self.file.rename(self.delta / (B + '.json'))
        self.assertIn('FILENAME_MISMATCH', self.command()['problems'])

    def test_shapes(self):
        for decision, active, out in [('PASS', False, {'decision': 'block', 'reason': 'x'}),
                                      ('REMEDIATE', False, {}), ('STOP', True, {}),
                                      ('REMEDIATE', True, {'decision': 'block', 'reason': 'x'}),
                                      ('STOP', False, {'continue': False, 'stopReason': 'x'})]:
            with self.subTest(decision=decision, active=active):
                row, ev = self.claude(out, decision, active)
                self.reject([row], [ev])
        row, ev = self.claude({'systemMessage': 'notice'}, 'SKIP_NOT_APPLICABLE')
        for k in ('proofSha256', 'rules', 'checkerExecuted'):
            del row[k]
        self.reject([row], [dict(ev, proofSha256=None)])
        row, ev = self.claude({})
        self.reject([dict(row, responseSha256='3' * 64)], [ev])
        self.reject([row], [dict(ev, exit=2)])

    def test_reason_bytes(self):
        for reason in ['a\tb', 'a\r\nb', 'a\nb', '全形　空白', '例子\u00a0λ\n第二行', '', '　 \t\n', 7, None]:
            for stop in [False, True]:
                with self.subTest(reason=reason, stop=stop):
                    out = {'continue': False, 'stopReason': reason} if stop else {'decision': 'block', 'reason': reason}
                    row, ev = self.claude(out, 'STOP' if stop else 'REMEDIATE', stop)
                    if not isinstance(reason, str) or not reason.strip():
                        self.reject([row], [ev])
                        continue
                    result = self.run_batch([row], [ev])
                    self.assertEqual(result['status'], 'LIMITED')
                    self.assertEqual(row['responseSha256'], digest(ev['native']['stdout'].encode()))
                    self.reject([row], [dict(ev, native=dict(ev['native'], stdout=ev['native']['stdout']+' '))])
                    response = wire(out)
                    (self.base / 'one.response').write_bytes(response)
                    request = wire(dict(self.host, stop_hook_active=stop))
                    (self.base / 'one.request').write_bytes(request)
                    control = dict(self.row, responseSha256=digest(response), inputSha256=digest(request),
                                   host=dict(self.host, stop_hook_active=stop), decision=row['decision'])
                    event = dict(self.event, response=digest(response), request=digest(request), stop_hook_active=stop)
                    self.assertEqual(self.run_batch([control], [event])['status'], 'STRICT_CORRELATION_ONLY')

    def test_completion_and_conflict(self):
        for active, decision, status, outcome in [(True, 'STOP', 'stopped', 'stop'),
                                                   (False, 'REMEDIATE', 'blocked', 'block')]:
            row = dict(self.row, decision=decision, host=dict(self.host, stop_hook_active=active))
            event = self.codex(status, outerCompletion={k: 'completed' for k in ('process', 'turn', 'task', 'tool')})
            result = self.run_batch([row], [event])
            self.assertEqual(result['status'], 'LIMITED')
            self.assertEqual(result['events'][0]['warnings'], [])
            conflict = self.reject([row], [dict(event, outcome='allow')])
            self.assertEqual(conflict['events'][0]['error'], 'OUTCOME_CONFLICT')
            generic = self.run_batch([row], [self.codex()])
            self.assertIn('COMPLETION_WITH_BLOCK_REVIEW_REQUIRED', generic['events'][0]['warnings'])
            self.assertEqual(generic['events'][0]['correlatedDecision'], 'INCOMPLETE')
            self.assertEqual(self.run_batch([row], [self.codex(outcome=outcome)])['status'], 'LIMITED')
            self.reject([row], [self.codex('blocked' if active else 'stopped')])
        self.reject(events=[self.codex(outcome='block')])

    def test_notice_and_unknown(self):
        msg = 'Dune did not check comments in 7 changed file(s): 私有路徑.js'
        entry = dict(kind='warning', text=msg)
        for entries, expected in [([], 'UNKNOWN'), ([entry], 'LIMITED'), ([dict(kind='warning', text='hi')], 'NOTICE'),
                                  ([entry, dict(entry, text=msg.replace('7', '8'))], None),
                                  ([dict(entry, text=msg.replace('7', 'zero'))], None), ([{}], None),
                                  ([dict(kind='stop', text='stop')], None), ('text', None)]:
            event = self.codex()
            event['native']['params']['run']['entries'] = entries
            if not expected:
                self.reject(events=[event])
            else:
                report = self.run_batch(events=[event])['events'][0]
                self.assertEqual(report['coverage'], expected)
                if expected == 'LIMITED':
                    self.assertEqual(report['uncheckedCount'], 7)
                    self.assertNotIn('私有路徑', str(report))

    def child(self, ident='child', event_id='one', **patch):
        link = dict(rootSession='s', parentThread='s', childThread=ident, turnId='t', agentId=ident,
                    validFrom=START, validUntil=END, sourceSha256='a'*64)
        raw = wire({**link, **patch})
        (self.base / (event_id + '.lineage')).write_bytes(raw)
        ev = self.codex(event='subagentStop', thread=ident, session_id='s', eventId=event_id, lineage=digest(raw))
        row = dict(self.row, host=dict(self.host, hook_event_name='SubagentStop', agent_id=ident))
        return row, ev

    def test_children_and_mixed(self):
        r, e = self.child()
        b, second = self.child('sibling', 'two')
        stop = dict(self.row, invocation='c'*32)
        rows = [r, dict(b, invocation=B), stop]
        events = [second, self.codex(eventId='three'), e]
        report = self.run_batch(rows, events)
        self.assertEqual(report['status'], 'LIMITED')
        self.assertEqual([x['candidates'] for x in report['events']], [[B], ['c'*32], [A]])
        self.reject(rows, events, history=[B])
        self.reject([r], [second])
        self.reject([r], [dict(e, session_id='other')])
        self.reject([r], [{k: v for k, v in e.items() if k != 'session_id'}])
        self.reject([r], [{k: v for k, v in e.items() if k != 'lineage'}])
        self.reject([r], [dict(e, lineage='9'*64)])
        self.reject([dict(r, host=dict(r['host'], session_id='different'))], [e])
        for change in [dict(parentThread='other'), dict(rootSession='other'), dict(agentId='other'),
                       dict(childThread='other'), dict(turnId='other'), dict(validUntil=START)]:
            self.reject([r], [self.child(**change)[1]])

    def test_precision_and_exit(self):
        row, e = self.claude({})
        for code in [True, 0.0, '0', 1, -1]:
            self.reject([row], [dict(e, native=dict(e['native'], exit_code=code))])
        self.assertEqual(self.run_batch([row], [e])['events'][0]['exit'], 0)
        self.reject([row], [dict(e, exit=1)])
        native = dict(e['native'])
        del native['exit_code']
        self.assertIsNone(self.run_batch([row], [dict(e, native=native)])['events'][0]['exit'])
        x = self.codex()
        run = x['native']['params']['run']
        run.update(startedAt=1772323201, completedAt=1772323202)
        self.assertEqual(self.run_batch(events=[x])['status'], 'LIMITED')
        run['startedAt'] += 1
        self.reject(events=[x])
        point = '2026-03-01T00:00:01.'
        one = dict(self.row, startedAt=point+'100000001Z', finishedAt=point+'200000001Z')
        two = dict(one, invocation=B, startedAt=point+'300000001Z', finishedAt=point+'400000001Z')
        ev = self.codex()
        self.reject([one, two], [ev])
        self.reject([one], [dict(ev, end=point+'200000000Z')])
        self.reject([one], [dict(ev, start=point+'100000002Z')])
        self.reject([one], [dict(ev, start='2026-03-01T00:00:01')])
        self.assertEqual(self.run_batch([one, two], [dict(ev, end=point+'200000001Z'),
                         dict(ev, eventId='two', start=point+'300000001Z')])['status'], 'LIMITED')
