"""Private, offline evidence intake. No host launch, instrumented command, trust or policy writes."""
import argparse
from base64 import b64decode, b64encode
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import time

spec = importlib.util.spec_from_file_location('rc4_observer', Path(__file__).with_name('observe_decisions.py'))
obs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(obs)
require = obs.require
LANES = ('native-codex', 'native-claude', 't3-codex', 't3-claude')
VERSION = 1


def digest(raw):
    return sha256(raw).hexdigest()


def identity(msg, agent):
    """Match the actual synchronous hook, never a task completion or a model message."""
    if agent == 'codex':
        require(msg.get('subtype') not in ('hook_started', 'hook_response'))
        if msg.get('method') not in ('hook/started', 'hook/completed'):
            return None
        p = msg['params']
        r = p['run']
        kind = r['eventName'].lower() if type(r['eventName']) is str else ''
        require(kind)
        if kind not in ('stop', 'subagentstop'):
            return None
        key = (p['threadId'], p['turnId'], r['id'], kind)
        first = msg['method'] == 'hook/started'
        if first:
            require(r['status'] == 'running')
    else:
        require(msg.get('method') not in ('hook/started', 'hook/completed'))
        if msg.get('subtype') not in ('hook_started', 'hook_response'):
            return None
        require(obs.text(msg['hook_event']))
        if msg['hook_event'] not in ('Stop', 'SubagentStop'):
            return None
        key = (msg['session_id'], msg['hook_id'], msg['hook_event'])
        first = msg['subtype'] == 'hook_started'
    require(all(obs.text(value) for value in key))
    return key, first


def collect(stream, lane, host_version, runtime_version, now=None, retained=None, client=None):
    """Only record the selected host notifications, preserving the entire exact line."""
    require(lane in LANES and obs.text(host_version) and obs.text(runtime_version))
    now = now or (lambda: datetime.now(timezone.utc).isoformat(timespec='microseconds'))
    lines = []
    data = dict(schemaVersion=VERSION, toolSha256=digest(Path(__file__).read_bytes()), lane=lane,
                hostVersion=host_version, runtimeVersion=runtime_version, timeSource='reader-utc-us',
                clockResolutionSeconds=time.get_clock_info('time').resolution, notifications=lines)
    if retained is not None:
        retained.update(data)
    if client:
        require(lane == 'native-codex')
        client.begin()
    total = 0
    while True:
        raw = stream.readline(obs.MAX_BYTES + 1)
        arrived = now()
        if not raw:
            break
        require(len(raw) <= obs.MAX_BYTES and raw.endswith(b'\n'))
        if identity(obs.decode(raw), lane.split('-')[1]) is not None:
            total += len(raw)
            require(len(lines) < 512 and total < 2 * 1024 * 1024)
            lines.append(dict(arrived=arrived, sha256=digest(raw), line=b64encode(raw).decode('ascii')))
        if client:
            client.observe(obs.decode(raw), raw, arrived)
    list(pairs(data))
    return data


def record(stream, lane, host_version, runtime_version, *, client=None, now=None):
    """Keep accepted lines for diagnostics even if framing, transport or pairing fails."""
    retained = {}
    try:
        data = collect(stream, lane, host_version, runtime_version, now, retained, client)
        if client:
            data['provider'] = client.finish()
        return data
    except obs.INVALID + (AttributeError, KeyboardInterrupt):
        return {**retained, 'status': 'INCOMPLETE', 'nativeAcceptance': 'UNVERIFIED',
                'problems': ['INTERRUPTED_OR_INVALID_STREAM']}


def child_source(message):
    """Use the app-server v2 SessionSource, not the internal protocol enum."""
    thread = message['params']['thread']
    source = thread.get('source')
    parent = thread.get('parentThreadId')
    if type(source) is dict:
        require('subagent' not in source)
        if 'subAgent' in source:
            kind = source['subAgent']
            if kind in ('review', 'compact', 'memory_consolidation') or (
                    type(kind) is dict and set(kind) == {'other'} and obs.text(kind['other'])):
                # Auxiliary threads are never evidence of a spawned child, even with a parent.
                return thread['id'], None
            require(type(kind) is dict and set(kind) == {'thread_spawn'})
            spawn = kind['thread_spawn']
            require(type(spawn['depth']) is int and spawn['depth'] == 1)
            require(obs.text(spawn['parent_thread_id']))
            require(parent is None or parent == spawn['parent_thread_id'])
            parent = spawn['parent_thread_id']
    return thread['id'], parent


def final_summary(turn):
    """Only the optional single final assistant reply can accompany the private end record."""
    items = turn.get('items', [])
    if type(items) is not list:
        return False
    if not items:
        return True
    if len(items) != 1 or turn.get('itemsView') != 'summary':
        return False
    item = items[0]
    return (type(item) is dict and item.get('type') == 'agentMessage'
            and obs.text(item.get('id')) and type(item.get('text')) is str
            and item.keys() <= {'type', 'id', 'text', 'phase', 'memoryCitation', 'moderation', 'delivery', 'questions'}
            and item.get('phase') in (None, 'final_answer', 'finalAnswer')
            and item.get('memoryCitation') is None and item.get('questions') in (None, []))


def boundary(message, raw, arrived):
    """Preserve a whole line from a private fixture. Never retain a thread history."""
    require(type(message.get('emittedAtMs', 0)) is int)
    require(set(message) <= {'method', 'params', 'jsonrpc', 'emittedAtMs'} and raw.endswith(b'\n') and raw.count(b'\n') == 1)
    p = message['params']
    if message['method'] == 'thread/started':
        t = p['thread']
        require(set(p) == {'thread'} and not t.get('preview') and not t.get('turns'))
        require(t.keys() <= set(('id sessionId forkedFromId parentThreadId preview ephemeral section '
                                'sectionEnteredAt projectId historyMode modelProvider model reasoningEffort '
                                'createdAt updatedAt recencyAt status path cwd cliVersion originator source '
                                'threadSource agentNickname agentRole gitInfo name turns environments extra '
                                'attachedToThreadId canAcceptDirectInput daybreakEnabled '
                                'daybreakProgramPropagationEnrolled').split()))
        require(t.get('extra') in (None, {}) and type(t.get('environments')) in (type(None), list))
        require(t.get('attachedToThreadId') is None or obs.text(t['attachedToThreadId']))
        require(all(t.get(k) is None or type(t[k]) is bool for k in
                    ('canAcceptDirectInput', 'daybreakEnabled', 'daybreakProgramPropagationEnrolled')))
    else:
        require(message['method'] == 'turn/completed' and set(p) == {'threadId', 'turn'})
        t = p['turn']
        require(t['status'] == 'completed' and final_summary(t) and t.get('error') is None
                and t.keys() <= set(('id clientTurnId rootTurnId items itemsView status '
                                     'error startedAt completedAt durationMs').split()))
    return dict(arrived=arrived, sha256=digest(raw), line=b64encode(raw).decode('ascii'))


def check_child(index, event, folder):
    """Recompute both raw digests, verify the sidecar and bind only this child's turn."""
    provider = index['provider']
    child = event['agent_id']
    turn = event['turn_id']
    record = provider['children'][child]
    first = record['start']
    last = record['ends'][turn]
    for item, method in ((first, 'thread/started'), (last, 'turn/completed')):
        raw = b64decode(item['line'], validate=True)
        msg = obs.decode(raw)
        require(msg['method'] == method and boundary(msg, raw, item['arrived']) == item)
        if method == 'thread/started':
            require(child_source(msg) == (child, event['session_id']))
        else:
            p = msg['params']
            require(p['threadId'] == child and p['turn']['id'] == turn)
    link = obs.decode(obs.read(folder / (event['eventId'] + '.lineage')))
    require(provider['rootThread'] == record['parent'] == event['session_id']
            and record['sourceSha256'] == first['sha256'] == link['sourceSha256']
            and link['validFrom'] == first['arrived'] and link['validUntil'] == last['arrived'])


class CodexClient:
    """One synchronous stdio conversation on HH-supplied pipes. Never grant requests."""
    def __init__(self, writer, directory, prompt):
        require(obs.root(directory) and obs.text(prompt))
        self.writer = writer
        self.directory = directory
        self.prompt = prompt
        self.pending = 1
        self.done = False
        self.thread = self.turn = None
        self.children = {}
        self.boundary_bytes = 0
        self.notifications = []

    def send(self, method, params, number=None):
        message = dict(method=method, params=params)
        if number is not None:
            message['id'] = number
        self.writer.write(json.dumps(message, allow_nan=False).encode() + b'\n')
        self.writer.flush()

    def begin(self):
        self.send('initialize', dict(clientInfo=dict(name='dune_evidence', version='1.0.0')), 1)

    def observe(self, message, raw, arrived):
        if 'id' in message:
            # Server requests, including permission questions, are never acknowledged.
            require('method' not in message and 'error' not in message and self.pending
                    and type(message['id']) is int and message['id'] == self.pending)
            result = message['result']
            require(type(result) is dict)
            if self.pending == 1:
                self.send('initialized', {})
                self.send('thread/start', dict(cwd=self.directory), 2)
                self.pending = 2
            elif self.pending == 2:
                self.thread = result['thread']['id']
                require(obs.text(self.thread) and result['thread']['cwd'] == self.directory)
                self.send('turn/start', dict(threadId=self.thread,
                                             input=[dict(type='text', text=self.prompt)]), 3)
                self.pending = 3
            else:
                self.turn = result['turn']['id']
                require(obs.text(self.turn))
                self.pending = None
            return
        method = message.get('method')
        if method == 'thread/started':
            child, parent = child_source(message)
            if parent is not None:
                require(obs.text(parent) and obs.text(child) and parent != child
                        and child not in self.children and len(self.children) < 256)
                self.boundary_bytes += len(raw)
                require(self.boundary_bytes <= 512 * 1024)
                self.children[child] = dict(parent=parent, sourceSha256=digest(raw),
                                            start=boundary(message, raw, arrived), ends={})
        elif method == 'hook/completed':
            p = message['params']
            if p['run']['eventName'].lower() in ('stop', 'subagentstop'):
                self.notifications.append((p['threadId'], p['turnId'], p['run']['eventName'].lower()))
        elif method == 'turn/completed':
            p = message['params']
            if p['threadId'] == self.thread:
                require(self.turn and p['turn']['id'] == self.turn and p['turn']['status'] == 'completed'
                        and not self.done)
                self.done = True
                self.writer.close()
            elif p['threadId'] in self.children:
                ends = self.children[p['threadId']]['ends']
                tid = p['turn']['id']
                self.boundary_bytes += len(raw)
                require(obs.text(tid) and tid not in ends and self.boundary_bytes <= 512 * 1024)
                ends[tid] = boundary(message, raw, arrived)

    def finish(self):
        require(self.done and self.notifications)
        for thread, turn, event in self.notifications:
            if event == 'stop':
                require((thread, turn) == (self.thread, self.turn))
            else:
                require(self.children[thread]['parent'] == self.thread)
                require(turn in self.children[thread]['ends'])
        return dict(rootThread=self.thread, turnId=self.turn, children=self.children,
                    turnCompletion='completed')


def pairs(data):
    require('status' not in data and 'problems' not in data, 'INCOMPLETE_CAPTURE')
    require(type(data['schemaVersion']) is int and data['schemaVersion'] == VERSION
            and data['lane'] in LANES and data['timeSource'] == 'reader-utc-us'
            and obs.text(data['hostVersion']) and obs.text(data['runtimeVersion'])
            and type(data['clockResolutionSeconds']) in (int, float) and 0 < data['clockResolutionSeconds'] <= 1
            and obs.token(data['toolSha256']) and type(data['notifications']) is list
            and 0 < len(data['notifications']) <= 512)
    active = {}
    previous = None
    for item in data['notifications']:
        raw = b64decode(item['line'], validate=True)
        require(digest(raw) == item['sha256'] and raw.endswith(b'\n') and raw.count(b'\n') == 1)
        event = obs.decode(raw)
        key, first = identity(event, data['lane'].split('-')[1])
        mark = obs.stamp(item['arrived'])
        require(previous is None or previous <= mark)
        previous = mark
        if first:
            require(key not in active)
            active[key] = item
        else:
            start = active.pop(key)
            yield start, item, event
    require(not active)


def prepare(index, pins):
    """Bind an independently reviewed start/end pair and external pins to every event."""
    raw = obs.read(index)
    data = obs.decode(raw)
    policy = obs.decode(obs.read(pins))
    require(policy['captureSha256'] == digest(raw) and policy['lane'] == data['lane'])
    require(all(policy[k] == data[k] for k in ('toolSha256', 'hostVersion', 'runtimeVersion')))
    specs = policy['bindings']
    require(type(specs) is list and 0 < len(specs) <= 256)
    events = []
    for (first, last, event), binding in zip(pairs(data), specs, strict=True):
        # Preserve coarsely timed raw notifications, but never invent a usable interval.
        require(obs.stamp(first['arrived']) < obs.stamp(last['arrived']), 'INSUFFICIENT_RESOLUTION')
        require(set(binding) <= {'startSha256', 'endSha256', 'eventId', 'root', 'coreSha256', 'proofSha256',
                                 'session_id', 'lineage', 'turn_id', 'prompt_id', 'agent_id', 'outerCompletion',
                                 'stop_hook_active', 'outcome', 'observation'})
        row = dict(binding)
        require(row.pop('startSha256') == first['sha256'] and row.pop('endSha256') == last['sha256'])
        agent = data['lane'].split('-')[1]
        if agent == 'claude':
            row.setdefault('observation', 'unknown')
        row.update(native=event, start=first['arrived'], end=last['arrived'], exit=None, agent=agent)
        observed = obs.observer(row, pins.parent)
        if 'provider' in data and observed['hook_event_name'] == 'SubagentStop':
            require(agent == 'codex' and data['lane'] == 'native-codex')
            check_child(data, observed, pins.parent)
        events.append(row)
    require(len({r['eventId'].casefold() for r in events}) == len(events))
    batch = dict(schemaVersion=1, events=events, before=policy['before'], after=policy['after'],
                 history=policy['history'])
    obs.differences(batch)
    return batch


def inventory(path):
    result = {}
    for filename, value in obs.decode(obs.read(path)).items():
        key = filename[:-5]
        require(obs.token(key, 32) and filename == key + '.json' and obs.token(value))
        result[key] = value
    return result


def wire(folder, pins):
    """Import an existing private T3-style wire recording. Never invoke its observer or verifier."""
    trace = obs.decode(obs.read(folder / 'trace.json'))
    require(type(pins) is dict and pins['lane'] in LANES and pins['lane'].endswith('-' + trace['agent']))
    require(all(pins[k] == trace[k] for k in obs.PINS))
    require(type(trace['exit']) is int and trace['exit'] == 0)
    require(obs.stamp(pins['start']) <= obs.stamp(trace['start']) <= obs.stamp(trace['end']) <= obs.stamp(pins['end']))
    request = obs.read(folder / 'request.json')
    response = obs.read(folder / 'response.bin')
    host = obs.decode(request)
    require(pins['root'] == host['cwd'] and pins['session_id'] == host['session_id'])
    require(pins['hook_event_name'] == host['hook_event_name'] == 'Stop')
    key = 'turn_id' if trace['agent'] == 'codex' else 'prompt_id'
    require(obs.text(pins[key]) and pins[key] == host[key])
    require(type(pins['stop_hook_active']) is bool and pins['stop_hook_active'] is host['stop_hook_active'])
    before = inventory(folder / 'before.json')
    after = inventory(folder / 'after.json')
    if 'invocation' in pins:
        require(after.keys() - before.keys() == {pins['invocation']})
    row = {k: pins[k] for k in (*obs.PINS, 'session_id', key, 'hook_event_name', 'stop_hook_active')}
    row.update(eventId='wire', start=trace['start'], end=trace['end'], exit=trace['exit'],
               observation=pins['observation'], request=digest(request), response=digest(response),
               outerCompletion=pins.get('outerCompletion', {}), outcome=pins.get('outcome', 'unknown'))
    batch = dict(schemaVersion=1, events=[row], before=before, after=after, history=pins['history'])
    result = obs.correlate_batch(batch, folder / 'delta', folder, dict(request=request, response=response))
    result['evidence'] = dict(requestSha256=row['request'], responseSha256=row['response'],
                              traceSha256=digest(obs.read(folder / 'trace.json')), lane=pins['lane'],
                              source='ARCHIVED_WIRE', toolSha256=digest(Path(__file__).read_bytes()))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action')
    reader = commands.add_parser('record')
    reader.add_argument('lane', choices=LANES)
    reader.add_argument('host_version')
    reader.add_argument('runtime_version')
    for name in ('prepare', 'wire'):
        command = commands.add_parser(name)
        command.add_argument('source', type=Path)
        command.add_argument('pins', type=Path)
    args = parser.parse_args()
    try:
        if args.action == 'record':
            result = record(sys.stdin.buffer, args.lane, args.host_version, args.runtime_version)
        elif args.action == 'prepare':
            result = prepare(args.source, args.pins)
        elif args.action == 'wire':
            result = wire(args.source, obs.decode(obs.read(args.pins)))
        else:
            result = dict(mode='PLAN', inputs=LANES, nativeAcceptance='UNVERIFIED', launchesHost=False)
    except obs.INVALID + (AttributeError,):
        result = dict(status='INCOMPLETE', nativeAcceptance='UNVERIFIED', problems=['INVALID_OR_MISSING_EVIDENCE'])
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return {'INCOMPLETE': 1, 'LIMITED': 2}.get(result.get('status'), 0)


if __name__ == '__main__':
    raise SystemExit(main())
