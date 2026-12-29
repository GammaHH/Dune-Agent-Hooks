"""Offline correlation only. Supply one captured host invocation and its isolated receipt delta."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re


def timestamp(value):
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError('timestamp without offset')
    return instant


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate field')
    return result


def correlate(trace, receipts, request, response):
    """Trace pins and time bounds must come from an independent observer, never the receipt."""
    try:
        if len(receipts) != 1 or trace['exit'] != 0 or type(trace['exit']) is not int:
            return 'INCOMPLETE'
        item, = receipts
        if (type(item['schemaVersion']) is not int or item['schemaVersion'] != 1
                or not re.fullmatch('[0-9a-f]{32}', item['invocation'])
                or not (timestamp(trace['start']) <= timestamp(item['startedAt'])
                        <= timestamp(item['finishedAt']) <= timestamp(trace['end']))):
            return 'INCOMPLETE'
        if trace['agent'] not in ('codex', 'claude') or trace['agent'] != item['agent']:
            return 'INCOMPLETE'
        host = item['host']
        data = json.loads(request.decode('utf-8'), object_pairs_hook=unique)
        result = json.loads(response.decode('utf-8'), object_pairs_hook=unique)
        if not isinstance(result, dict) or not isinstance(data, dict) or not isinstance(host, dict):
            return 'INCOMPLETE'
        if (not isinstance(host['session_id'], str) or not host['session_id'].strip()
                or host['hook_event_name'] not in ('Stop', 'SubagentStop')
                or not any(isinstance(host.get(key), str) and host[key].strip()
                           for key in ('turn_id', 'prompt_id', 'agent_id'))
                or type(host.get('stop_hook_active', False)) is not bool):
            return 'INCOMPLETE'
        expected = {k: data[k] for k in ('hook_event_name', 'session_id', 'turn_id', 'prompt_id',
                                         'agent_id', 'stop_hook_active') if k in data}
        text = request.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
        if (json.dumps(host, sort_keys=True) != json.dumps(expected, sort_keys=True)
                or item['inputSha256'] != hashlib.sha256(text.encode()).hexdigest()
                or item['responseSha256'] != hashlib.sha256(response).hexdigest()
                or not re.fullmatch('[0-9a-f]{64}', trace['coreSha256'])
                or trace['coreSha256'] != item['coreSha256']
                or not trace['root'] or trace['root'] != item['root']):
            return 'INCOMPLETE'
        outcome = item['decision']
        if outcome == 'SKIP_NOT_APPLICABLE':
            if not result and trace['proofSha256'] is None and 'proofSha256' not in item:
                return outcome
            return 'INCOMPLETE'
        if (not re.fullmatch('[0-9a-f]{64}', trace['proofSha256'])
                or trace['proofSha256'] != item['proofSha256']
                or not (item['checkerExecuted'] is True or isinstance(item['rules'], list) and item['rules'])):
            return 'INCOMPLETE'
        if outcome == 'PASS' and set(result) <= {'continue', 'systemMessage', 'suppressOutput'}:
            if result.get('continue', True) is True:
                return outcome
        if (outcome == 'REMEDIATE' and not host.get('stop_hook_active') and result.get('decision') == 'block'
                and result.get('continue', True) is True and result.get('reason')):
            return outcome
        if (outcome == 'STOP' and host.get('stop_hook_active') and result.get('continue') is False
                and result.get('stopReason')):
            return outcome
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
        pass
    return 'INCOMPLETE'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('trace', 'request', 'response', 'delta'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        paths = list(args.delta.iterdir())
        if len(paths) != 1 or paths[0].is_symlink():
            raise ValueError('expected exactly one new receipt')
        item = json.loads(paths[0].read_bytes(), object_pairs_hook=unique)
        if paths[0].name != item['invocation'] + '.json':
            raise ValueError('wrong invocation')
        trace = json.loads(args.trace.read_bytes(), object_pairs_hook=unique)
        decision = correlate(trace, [item], args.request.read_bytes(), args.response.read_bytes())
    except (KeyError, OSError, TypeError, ValueError, RecursionError):
        decision = 'INCOMPLETE'
    print(json.dumps({'correlatedDecision': decision, 'nativeAcceptance': 'unverified'}))
    return int(decision == 'INCOMPLETE')


if __name__ == '__main__':
    raise SystemExit(main())
