"""Offline rc.4 observer. Match a complete receipt delta without granting native acceptance."""
import argparse
from collections import Counter
from datetime import timezone
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat

_spec = importlib.util.spec_from_file_location('strict_rc4', Path(__file__).with_name('verify_decision.py'))
strict = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(strict)

IDS = ('turn_id', 'prompt_id', 'agent_id')
HOST = {'hook_event_name', 'session_id', *IDS, 'stop_hook_active'}
PINS = {'agent', 'root', 'coreSha256', 'proofSha256'}
REQUIRED = {'eventId', 'session_id', 'hook_event_name', 'start', 'end', 'exit', 'observation', *PINS}
FIELDS = {'schemaVersion', 'invocation', 'agent', 'coreVersion', 'host', 'startedAt', 'finishedAt',
          'coreSha256', 'responseSha256', 'decision'}
OUTCOMES = {'PASS', 'SKIP_NOT_APPLICABLE', 'REMEDIATE', 'STOP', 'INCOMPLETE'}
INVALID = (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError)
MAX_BYTES = 4 * 1024 * 1024
MAX_RECEIPTS = 4096


def require(ok, reason='invalid evidence'):
    if not ok:
        raise ValueError(reason)


def reject_constant(_):
    raise ValueError('invalid constant')


def decode(raw):
    obj = json.loads(raw.decode('utf8'), object_pairs_hook=strict.unique, parse_constant=reject_constant)
    require(type(obj) is dict)
    return obj


def path_check(path, directory=False):
    """Use private, quiescent local snapshots. Never resolve links to validate them."""
    require('..' not in path.parts and not str(path).startswith(('\\\\', '//')))
    if os.name == 'nt':
        require(all(':' not in part and part == part.rstrip(' .') and not PureWindowsPath(part).is_reserved()
                    for part in path.parts if part != path.anchor))
    path = path.absolute()
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        require(not stat.S_ISLNK(info.st_mode)
                and not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        if directory or part != path:
            require(stat.S_ISDIR(info.st_mode))
        else:
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= MAX_BYTES)
    return info


def read(path):
    before = path_check(path)
    with path.open('rb') as stream:
        require(os.path.samestat(before, os.fstat(stream.fileno())))
        data = stream.read(MAX_BYTES + 1)
    after = path_check(path)
    require(os.path.samestat(before, after) and before.st_mtime_ns == after.st_mtime_ns
            and len(data) == before.st_size == after.st_size)
    return data


def token(value, length=64):
    return type(value) is str and bool(re.fullmatch('[a-f0-9]{%d}' % length, value))


def text(value):
    return type(value) is str and bool(value.strip()) and value.isprintable()


def root(value):
    return text(value) and (value.startswith('/') or PureWindowsPath(value).is_absolute())


def stamp(value):
    """Offset-aware nanoseconds. Never widen a window or truncate a sub-microsecond tie."""
    require(type(value) is str)
    match = re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.(\d{1,9}))?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)', value)
    require(match, 'INVALID_TIME')
    utc = strict.timestamp(value).astimezone(timezone.utc)
    seconds = (utc.toordinal() - 719163) * 86400 + utc.hour * 3600 + utc.minute * 60 + utc.second
    return (seconds * 10**9
            + int((match[1] or '').ljust(9, '0')))


def reason(value):
    return type(value) is str and any(c.isprintable() and not c.isspace() for c in value)


def lineage(event, folder):
    """First-generation child only. An independently reviewed sidecar binds a specific child turn."""
    if event['agent'] != 'codex' or event['hook_event_name'] != 'SubagentStop':
        require('lineage' not in event)
        return
    require(token(event.get('lineage')), 'LINEAGE_REQUIRED')
    raw = read(folder / (event['eventId'] + '.lineage'))
    require(sha256(raw).hexdigest() == event['lineage'], 'LINEAGE_HASH')
    link = decode(raw)
    require(set(link) == {'rootSession', 'parentThread', 'childThread', 'turnId', 'agentId',
                          'validFrom', 'validUntil', 'sourceSha256'})
    require(token(link['sourceSha256']) and link['rootSession'] == link['parentThread'] == event['session_id']
            and link['childThread'] == link['agentId'] == event['agent_id'] != link['parentThread']
            and link['turnId'] == event['turn_id']
            and stamp(link['validFrom']) <= stamp(event['start']) <= stamp(event['end']) <= stamp(link['validUntil']),
            'LINEAGE_MISMATCH')


def identity(row):
    require(row['hook_event_name'] in ('Stop', 'SubagentStop') and text(row['session_id']))
    for key in IDS:
        if key in row:
            require(text(row[key]))
    require(type(row.get('stop_hook_active', False)) is bool)


def validate_receipt(row, key):
    require(FIELDS <= row.keys() <= FIELDS | {'root', 'proofSha256', 'checkerExecuted', 'rules', 'inputSha256'})
    require(type(row['schemaVersion']) is int and row['schemaVersion'] == 1)
    require(row['invocation'] == key and token(key, 32) and row['coreVersion'] == '0.3.0-rc.4')
    require(row['agent'] in ('claude', 'codex') and row['decision'] in OUTCOMES)
    require(stamp(row['startedAt']) <= stamp(row['finishedAt']))
    require(token(row['responseSha256']) and token(row['coreSha256']))
    host = row['host']
    require(type(host) is dict and host.keys() <= HOST)
    identity(host)
    require(root(row['root']) and token(row['inputSha256']))
    if 'proofSha256' in row:
        require(token(row['proofSha256']))
    if 'rules' in row or 'checkerExecuted' in row:
        require(type(row['checkerExecuted']) is bool and type(row['rules']) is list
                and all(text(name) for name in row['rules']) and sorted(set(row['rules'])) == row['rules'])
    result = row['decision']
    if result == 'SKIP_NOT_APPLICABLE':
        require(not {'proofSha256', 'checkerExecuted', 'rules'}.intersection(row))
    elif result != 'INCOMPLETE':
        require('proofSha256' in row and (row['checkerExecuted'] or row['rules']))
        if result in ('REMEDIATE', 'STOP'):
            require(host.get('stop_hook_active', False) == (result == 'STOP'))


def from_native(event):
    """Consume one captured event, never synthesize a request or infer an active flag."""
    if 'native' not in event:
        return event
    event = event.copy()
    source = event.pop('native')
    require(type(source) is dict)
    if event['agent'] == 'codex':
        require(source['method'] == 'hook/completed')
        params = source['params']
        run = params['run']
        outcome = {'completed': 'completed', 'blocked': 'blocked', 'stopped': 'stopped'}[run['status']]
        fields = dict(session_id=params['threadId'], turn_id=params['turnId'], observation=outcome,
                      hook_event_name={'stop': 'Stop', 'subagentstop': 'SubagentStop'}[str(run['eventName']).lower()])
        if fields['hook_event_name'] == 'SubagentStop':
            fields['agent_id'] = fields.pop('session_id')
        for k in ('startedAt', 'completedAt'):
            if k in run:
                require(type(run[k]) is int, 'INVALID_TIME')
        if 'completedAt' in run and 'startedAt' in run:
            require(run['startedAt'] <= run['completedAt'], 'INVALID_TIME')
        if 'exitCode' in run:
            fields['exit'] = run['exitCode']
    else:
        require(event['agent'] == 'claude' and source['subtype'] == 'hook_response')
        require(source.get('outcome', 'success') == 'success', 'OUTCOME_CONFLICT')
        require(stamp(event['start']) <= stamp(source['written_at']) <= stamp(event['end']))
        event['end'] = source['written_at']
        fields = dict(session_id=source['session_id'], hook_event_name=source['hook_event'])
        if 'exit_code' in source:
            fields['exit'] = source['exit_code']
        require(type(source['stdout']) is str and 'response' not in event)
        fields['stdout'] = source['stdout'].encode('utf8')
        for name in (*IDS, 'stop_hook_active'):
            if name in source:
                fields[name] = source[name]
    for name, value in fields.items():
        if name in event and not (name == 'exit' and event[name] is None):
            require(type(event[name]) is type(value) and event[name] == value)
        event[name] = value
    return event


def observer(event, folder, wires=None):
    require(type(event) is dict and 'stdout' not in event)
    native = event.get('native')
    event = from_native(event)
    require(REQUIRED <= event.keys() <= REQUIRED | HOST | {'request', 'response', 'stdout', 'lineage', 'outcome', 'outerCompletion'})
    identity(event)
    require(type(event['eventId']) is str and re.fullmatch('[A-Za-z0-9_-]{1,96}', event['eventId']))
    require(event['agent'] in ('claude', 'codex') and root(event['root']))
    require(token(event['coreSha256']) and (event['proofSha256'] is None or token(event['proofSha256'])))
    require(stamp(event['start']) <= stamp(event['end']))
    require(event['exit'] is None or type(event['exit']) is int and event['exit'] == 0)
    require(event['observation'] in ('completed', 'blocked', 'stopped', 'unknown'))
    require(event.get('outcome', 'unknown') in ('allow', 'block', 'stop', 'unknown'))
    outer = event.get('outerCompletion', {})
    require(type(outer) is dict and outer.keys() <= {'task', 'turn', 'tool', 'process'}
            and all(v in ('completed', 'unknown') for v in outer.values()))
    event = event.copy()
    if native is not None and event['agent'] == 'codex':
        run = native['params']['run']
        event['_entries'] = run.get('entries', [])
        require(type(event['_entries']) is list, 'INVALID_ENTRIES')
        event['_times'] = {k: run[k] for k in ('startedAt', 'completedAt') if k in run}
    for side in ('request', 'response', 'stdout'):
        if side in event:
            if side == 'stdout':
                wire = event[side]
            else:
                require(token(event[side]))
                wire = wires[side] if wires is not None else read(folder / (event['eventId'] + '.' + side))
                require(sha256(wire).hexdigest() == event[side])
            event[side] = wire
            obj = decode(wire)
            if side == 'request':
                identity(obj)
                require(all(type(obj.get(k)) is type(event[k]) and obj[k] == event[k] for k in HOST & event.keys()))
                event.update({k: obj[k] for k in HOST & obj.keys()})
            else:
                require(obj.keys() <= {'decision', 'continue', 'reason', 'stopReason', 'systemMessage', 'suppressOutput'})
                for k in obj:
                    require(type(obj[k]) is (bool if k in ('continue', 'suppressOutput') else str))
    if event['agent'] == 'codex':
        require('turn_id' in event)
    else:
        require({'response', 'stdout', 'prompt_id', 'agent_id'} & event.keys())
    lineage(event, folder)
    return event


def entries(directory):
    path_check(directory, True)
    paths = []
    for path in directory.iterdir():
        require(len(paths) < MAX_RECEIPTS)
        paths.append(path)
    return sorted(paths)


def snapshot(directory):
    hashes = {}
    for path in entries(directory):
        key = path.stem
        require(token(key, 32) and path.name == key + '.json')
        data = read(path)
        require(decode(data)['invocation'] == key)
        hashes[key] = sha256(data).hexdigest()
    require(len(hashes) == len(entries(directory)))
    return hashes


def differences(batch):
    require(set(batch) == {'schemaVersion', 'before', 'after', 'history', 'events'})
    require(type(batch['schemaVersion']) is int and batch['schemaVersion'] == 1)
    before, after, history = batch['before'], batch['after'], batch['history']
    for index in (before, after):
        require(type(index) is dict and all(token(k, 32) and token(v) for k, v in index.items()))
    require(type(history) is list and all(token(key, 32) for key in history) and len(history) == len(set(history)))
    require(before.items() <= after.items(), 'changed snapshot')
    return {k: after[k] for k in after.keys() - before.keys()}


def exclude(event, row):
    host = row['host']
    if host['session_id'] != event['session_id']:
        return 'OTHER_SESSION'
    for k in ('agent', 'root', 'coreSha256', 'hook_event_name', *IDS, 'stop_hook_active'):
        if k in event and (host if k in HOST else row).get(k) != event[k]:
            return 'MISMATCH_' + k
    if not (stamp(event['start']) <= stamp(row['startedAt']) <= stamp(row['finishedAt']) <= stamp(event['end'])):
        return 'OUTSIDE_WINDOW'
    for k, field in [('startedAt', 'startedAt'), ('completedAt', 'finishedAt')]:
        if k in event.get('_times', {}):
            bound = event['_times'][k]
            second = stamp(row[field]) // 10**9
            if (k == 'startedAt' and second < bound) or (k == 'completedAt' and second > bound):
                return 'OUTSIDE_HOST_SECONDS'
    # Response bytes can distinguish Claude invocations. Do not use decision, proof
    # or the most convenient host status to break ties.
    response = event.get('response', event.get('stdout'))
    if response is not None and sha256(response).hexdigest() != row['responseSha256']:
        return 'RESPONSE_MISMATCH'
    return None


def coverage(event, response, result):
    notices = []
    if 'systemMessage' in response:
        notices.append(response['systemMessage'])
    for entry in event.get('_entries', []):
        require(type(entry) is dict and text(entry['kind']) and reason(entry['text']), 'INVALID_ENTRIES')
        if entry['kind'] == 'stop':
            require(result == 'STOP', 'OUTCOME_CONFLICT')
        notices.append(entry['text'])
    limits = set()
    for message in notices:
        level = 'LIMITED' if 'Dune did not check comments in ' in message else 'NOTICE'
        if level == 'LIMITED':
            hits = re.findall(r'Dune did not check comments in ([1-9][0-9]{0,8}) changed file\(s\): ([^\r\n]+)', message)
            require(len(hits) == message.count('Dune did not check comments in ')
                    and all(value.strip() for _, value in hits), 'INVALID_NOTICE')
            limits.update(hits)
    require(len(limits) <= 1, 'NOTICE_CONFLICT')
    if limits:
        count, paths = limits.pop()
        return dict(coverage='LIMITED',
                    uncheckedCount=int(count), uncheckedSampleSha256=sha256(paths.encode('utf8')).hexdigest())
    return dict(coverage='NOTICE' if notices else 'UNKNOWN')


def assess(event, row):
    host = row['host']
    result = row['decision']
    require(row.get('proofSha256') == event['proofSha256'] and result != 'INCOMPLETE')
    verified = PINS | {'hook_event_name', 'session_id', 'interval', 'snapshot', 'filename'}
    verified |= HOST & event.keys()
    if event['exit'] == 0:
        verified.add('exit')
    response = {}
    if 'lineage' in event:
        verified.add('lineageBinding')
    if 'request' in event:
        request = event['request']
        normalized = request.decode('utf8').replace('\r\n', '\n').replace('\r', '\n').encode()
        require(sha256(normalized).hexdigest() == row['inputSha256'])
        require({k: event[k] for k in HOST & event.keys()} == host)
        verified.add('request')
    if 'response' in event or 'stdout' in event:
        wire = event.get('response', event.get('stdout'))
        response = decode(wire)
        if result == 'PASS':
            require(response.keys() <= {'continue', 'systemMessage', 'suppressOutput'}
                    and response.get('continue', True) is True)
        elif result == 'SKIP_NOT_APPLICABLE':
            require(not response)
        elif result == 'REMEDIATE':
            require(response.get('decision') == 'block' and reason(response.get('reason'))
                    and response.get('continue', True) is True)
        elif result == 'STOP':
            require(response.get('continue') is False and reason(response.get('stopReason')))
        verified.add('response' if 'response' in event else 'stdout')
    # Generic completion has no decision semantics. An explicit terminal or
    # blocking observation must agree with the recorded outcome.
    if event['observation'] in ('stopped', 'blocked'):
        require(result == {'stopped': 'STOP', 'blocked': 'REMEDIATE'}[event['observation']])
        verified.add('hostOutcome')
    outcome = event.get('outcome', 'unknown')
    if outcome != 'unknown':
        require(result in {'allow': ('PASS', 'SKIP_NOT_APPLICABLE'), 'block': ('REMEDIATE',),
                           'stop': ('STOP',)}[outcome], 'OUTCOME_CONFLICT')
        verified.add('hostOutcome')
    warnings = []
    if event['observation'] == 'completed' and result in ('STOP', 'REMEDIATE') and 'hostOutcome' not in verified:
        warnings.append('COMPLETION_WITH_BLOCK_REVIEW_REQUIRED')
    if {'exit', 'request', 'response'} <= verified:
        require(strict.correlate(event, [row], event['request'], event['response']) == result)
        confidence = 'STRICT'
    else:
        confidence = 'RESPONSE_MATCHED' if {'response', 'stdout'} & verified else 'IDENTITY_ONLY'
    missing = {'request', 'response', 'exit', 'hostOutcome', 'stop_hook_active', *IDS} - verified
    return dict(correlation=confidence, verified=sorted(verified), unverified=sorted(missing),
                warnings=warnings, nativeAcceptance='UNVERIFIED', **coverage(event, response, result))


def diagnostic(exc):
    known = {'INVALID_TIME', 'INVALID_NOTICE', 'NOTICE_CONFLICT', 'INVALID_ENTRIES', 'OUTCOME_CONFLICT',
             'LINEAGE_REQUIRED', 'LINEAGE_MISMATCH', 'LINEAGE_HASH', 'INVALID_EXIT', 'EXIT_CONFLICT'}
    return str(exc) if type(exc) is ValueError and str(exc) in known else 'INVALID_EVIDENCE'


def correlate(trace, directory):
    return correlate_batch(decode(read(trace)), directory, trace.parent)


def correlate_batch(batch, directory, folder, wires=None):
    if wires is not None:
        require(len(batch['events']) == 1)
    require(type(batch.get('events')) is list and 0 < len(batch['events']) <= 256)
    result = dict(status='INCOMPLETE', nativeAcceptance='UNVERIFIED', events=[], receipts=[], problems=[])
    problems = result['problems']
    try:
        expected = differences(batch)
    except INVALID:
        problems.append('SNAPSHOT_INVALID')
        expected = {}
    records = {}
    for path in entries(directory):
        key = path.stem
        info = dict(index=len(result['receipts']), invocation=key if token(key, 32) else None,
                    recordedDecision='UNKNOWN', status='INVALID')
        result['receipts'].append(info)
        try:
            row_bytes = read(path)
            row = decode(row_bytes)
            if type(row.get('decision')) is str and row['decision'] in OUTCOMES:
                info['recordedDecision'] = row['decision']
            if not token(key, 32) or path.name != key + '.json' or key != row.get('invocation'):
                info['status'] = 'FILENAME_MISMATCH'
            elif key in batch.get('history', []) or key in batch.get('before', {}):
                info['status'] = 'REPLAY'
            elif expected.get(key) != sha256(row_bytes).hexdigest():
                info['status'] = 'DELTA_MISMATCH'
            else:
                validate_receipt(row, key)
                records[key] = row
                info['status'] = 'UNPAIRED'
        except INVALID:
            pass
        if info['status'] != 'UNPAIRED':
            problems.append(info['status'])
    if records.keys() != expected.keys():
        problems.append('INCOMPLETE_DELTA')
    result['missing'] = sorted(expected.keys() - records.keys())
    checked = []
    claims = Counter()
    ids = set()
    for i, raw in enumerate(batch['events']):
        info = dict(index=i, correlation='INCOMPLETE', verified=[], unverified=['all'],
                    nativeAcceptance='UNVERIFIED', candidates=[], excluded={}, coverage='UNKNOWN')
        result['events'].append(info)
        try:
            event = observer(raw, folder, wires)
            info.update(eventId=event['eventId'], observation=event['observation'],
                        outerCompletion=event.get('outerCompletion', {}), outcome=event.get('outcome', 'unknown'),
                        hostSeconds=event.get('_times', {}), exit=event['exit'])
            key = event['eventId'].casefold()
            require(key not in ids)
            ids.add(key)
            for ref, row in records.items():
                reason = exclude(event, row)
                if reason:
                    info['excluded'][ref] = reason
                else:
                    info['candidates'].append(ref)
            claims.update(info['candidates'])
            checked.append((event, info))
        except INVALID as exc:
            info['error'] = diagnostic(exc)
            if type(raw) is dict:
                if raw.get('exit') is not None and (type(raw['exit']) is not int or raw['exit'] != 0):
                    info['error'] = 'INVALID_EXIT'
                if type(raw.get('native')) is dict and raw['native'].get('exit_code') is not None:
                    code = raw['native']['exit_code']
                    if type(code) is not int or code != 0:
                        info['error'] = 'INVALID_EXIT' if raw.get('exit') is None else 'EXIT_CONFLICT'
            problems.append('INVALID_OR_DUPLICATE_EVENT')
    matched = set()
    for event, info in checked:
        options = info['candidates']
        if not options:
            problems.append('UNMATCHED_EVENT')
        elif len(options) != 1 or claims[options[0]] != 1:
            info['correlation'] = 'AMBIGUOUS'
            problems.append('AMBIGUOUS')
        else:
            key = options[0]
            try:
                info.update(assess(event, records[key]))
                matched.add(key)
            except INVALID as exc:
                info['error'] = diagnostic(exc)
                problems.append('INCONSISTENT_EVIDENCE')
    for info in result['receipts']:
        if info['invocation'] in matched and info['status'] == 'UNPAIRED':
            info['status'] = 'PAIRED'
        elif info['status'] == 'UNPAIRED':
            problems.append('UNPAIRED_RECEIPT')
    if not problems and all(x['correlation'] == 'STRICT' for x in result['events']):
        result['status'] = 'STRICT_CORRELATION_ONLY'
    elif not problems:
        result['status'] = 'LIMITED'
    # A partial or ambiguous batch never exports a usable positive verdict.
    for info in result['events']:
        info['correlatedDecision'] = (records[info['candidates'][0]]['decision']
                                      if result['status'] == 'STRICT_CORRELATION_ONLY' else 'INCOMPLETE')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('snapshot').add_argument('directory', type=Path)
    match = commands.add_parser('correlate')
    match.add_argument('trace', type=Path)
    match.add_argument('delta', type=Path)
    args = parser.parse_args()
    try:
        if args.action == 'snapshot':
            print(json.dumps(snapshot(args.directory), sort_keys=True))
            return 0
        report = correlate(args.trace, args.delta)
    except INVALID:
        report = dict(status='INCOMPLETE', nativeAcceptance='UNVERIFIED', problems=['INVALID_INPUT'])
    print(json.dumps(report, sort_keys=True))
    return {'STRICT_CORRELATION_ONLY': 0, 'LIMITED': 2}.get(report['status'], 1)


if __name__ == '__main__':
    raise SystemExit(main())
