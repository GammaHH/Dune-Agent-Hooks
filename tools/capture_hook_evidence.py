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


def collect(stream, lane, host_version, runtime_version, now=None):
    """Only record the selected host notifications, preserving the entire exact line."""
    require(lane in LANES and obs.text(host_version) and obs.text(runtime_version))
    now = now or (lambda: datetime.now(timezone.utc).isoformat(timespec='microseconds'))
    lines = []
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
    data = dict(schemaVersion=VERSION, toolSha256=digest(Path(__file__).read_bytes()), lane=lane,
                hostVersion=host_version, runtimeVersion=runtime_version, timeSource='reader-utc-us',
                clockResolutionSeconds=time.get_clock_info('time').resolution, notifications=lines)
    list(pairs(data))
    return data


def pairs(data):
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
        obs.observer(row, pins.parent)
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
    record = commands.add_parser('record')
    record.add_argument('lane', choices=LANES)
    record.add_argument('host_version')
    record.add_argument('runtime_version')
    for name in ('prepare', 'wire'):
        command = commands.add_parser(name)
        command.add_argument('source', type=Path)
        command.add_argument('pins', type=Path)
    args = parser.parse_args()
    try:
        if args.action == 'record':
            result = collect(sys.stdin.buffer, args.lane, args.host_version, args.runtime_version)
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
