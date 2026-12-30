"""Independent input and output correlation, with no authority to grant native acceptance."""
from datetime import datetime, timezone
import importlib.util
import json
import subprocess
import sys

from test_seed import ROOT
from support import Fixture, CORE

TOOL = ROOT / 'tools/verify_decision.py'
spec = importlib.util.spec_from_file_location('verify_decision', TOOL)
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


class Correlation(Fixture):
    def test_live_fixture_and_negative_controls(self):
        self.write_checker("print('{}')")
        self.approve_both()
        core = CORE
        self.install()
        payload = self.payload(session_id='session', turn_id='invocation', stop_hook_active=False)
        trace = dict(start=datetime.now(timezone.utc).isoformat(), agent='codex', root=str(self.repo),
                     coreSha256=core.digest((ROOT / 'src/dune_hooks/core.py').read_bytes()),
                     proofSha256=core.digest(core.encode(core.adapter(self.repo)[3])), exit=0)
        actual = self.cli('run', '--codex-home', self.codex, '--core-sha', trace['coreSha256'], payload=payload)
        trace['end'] = datetime.now(timezone.utc).isoformat()
        delta = self.home.with_name(self.home.name + '-receipts')
        receipt, = delta.glob('*.json')
        item = core.read_json(receipt)
        request, response = json.dumps(payload).encode(), actual.stdout.encode()
        check = verifier.correlate
        self.assertEqual(check(trace, [item], request, response), 'PASS')
        for rows in ([], [item, item], [None], [{}]):
            self.assertEqual(check(trace, rows, request, response), 'INCOMPLETE')
        for changes in [dict(agent='claude'), dict(root='other'), dict(coreSha256='0'*64),
                        dict(proofSha256='1'*64), dict(exit=1), dict(start='2100-01-01T00:00:00+00:00')]:
            self.assertEqual(check({**trace, **changes}, [item], request, response), 'INCOMPLETE', changes)
        for changes in [dict(host={}), dict(checkerExecuted=False), dict(schemaVersion=True),
                        dict(decision='STOP'), dict(decision='SKIP_NOT_APPLICABLE'), dict(invocation='')]:
            self.assertEqual(check(trace, [{**item, **changes}], request, response), 'INCOMPLETE', changes)
        self.assertEqual(check(trace, [item], request, b'{}'), 'INCOMPLETE')
        self.assertEqual(check(trace, [item], request.replace(b'invocation', b'other'), response), 'INCOMPLETE')
        args = []
        for name, data in [('trace', json.dumps(trace).encode()), ('request', request), ('response', response)]:
            file = self.directory / name
            file.write_bytes(data)
            args.append(str(file))
        result = subprocess.run([sys.executable, '-I', str(TOOL), *args, str(delta)], check=True,
                                capture_output=True, timeout=15)
        self.assertEqual(json.loads(result.stdout), {'correlatedDecision': 'PASS', 'nativeAcceptance': 'unverified'})
