"""rc.4 characterization. Isolated Git and home fixtures only."""
import json
from pathlib import Path
import subprocess
import sys

from support import Fixture, CORE
from test_seed import ROOT


class Behavior(Fixture):
    def invoke(self, source=None, invalid=False):
        core = source or ROOT / 'src/dune_hooks/core.py'
        value = self.payload(last_assistant_message='marker', session_id='session', turn_id='turn',
                             stop_hook_active=False)
        raw = json.dumps(value).encode()
        if invalid:
            raw = raw.replace(b'"marker"', b'"\xff"')
        command = [sys.executable, '-I', '-B', '-X', 'utf8', str(core), 'run', '--agent', 'claude',
                   '--home', str(self.home), '--core-sha', CORE.digest(core.read_bytes())]
        run = subprocess.run(command, input=raw, capture_output=True, timeout=30, check=True)
        return json.loads(run.stdout)

    def test_invalid_wire_is_not_a_governed_pass(self):
        self.write_checker('print("{}")')
        self.approve_both()
        self.assertEqual(self.invoke(), {})
        self.assertIs(self.invoke(invalid=True).get('continue'), False)
        folder = self.home.with_name(self.home.name + '-receipts')
        self.assertEqual(sorted(CORE.read_json(f)['decision'] for f in folder.glob('*.json')),
                         ['INCOMPLETE', 'PASS'])

    def comments(self):
        self.git('add', 'checker.py')
        self.git('-c', 'user.name=t', '-c', 'user.email=t@example.org', '-c', 'commit.gpgsign=false',
                 'commit', '-m', 'base')
        base = self.git('rev-parse', 'HEAD').stdout.strip()
        self.write_checker('print("{}")', rules={'comments': {'base': base}})
        self.approve_both()

    def test_no_analyzer_is_a_coverage_notice(self):
        self.comments()
        (self.repo / 'example.js').write_bytes(b'// fixture\nlet value = 1;\n')
        response = self.invoke()
        self.assertIn('Dune did not check comments in ', response['systemMessage'])
        receipt, = self.home.with_name(self.home.name + '-receipts').glob('*.json')
        self.assertEqual(CORE.read_json(receipt)['decision'], 'PASS')

    def test_parser_exhaustion_cannot_silently_pass(self):
        self.comments()
        (self.repo / 'deep.py').write_bytes(b'x=' + b'-' * 100000 + b'1\n')
        result = self.invoke()
        self.assertTrue(result.get('continue') is False or
                        (result.get('decision') == 'block' and 'deep.py' in result['reason']))
