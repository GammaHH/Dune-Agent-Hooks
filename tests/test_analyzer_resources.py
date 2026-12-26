"""Permanent regression: analyzer subprocess pipes are released by their readers, deterministically.

Each trigger is established by an explicit handshake, never by a fixed sleep:
  * the analyzer waits (bounded) for the descendant's ready file before it acts;
  * the descendant keeps the inherited stdout/stderr open until the test writes its gate file;
  * the trigger is checked at the moment exchange() returns: the descendant is ready, still alive, and both pipes
    are still open, which means the readers are past the grace deadline.
Cleanup is then verified directly: the descendant exits, every reader and feed thread finishes, and the pipe
streams are closed. Garbage collection and ResourceWarning are never the success criterion.

Negative controls prove the trigger checks fail when a precondition is missing, and a mutation of core.py with the
reader cleanup removed proves the cleanup checks detect the original leak.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from dune_hooks import core  # noqa: E402

REAL_POPEN = subprocess.Popen
REAL_THREAD = threading.Thread
GRACE_SECONDS = 0.2
READY_WAIT = 10       # analyzer's bound while waiting for the descendant (negative controls use less)
WAIT = 15             # bound for every wait in the test
CLEANUP_WAIT = 5      # bound for the cleanup evidence after the gate opens
DESCENDANT_BOUND = 30 # the descendant never outlives this, even if the test is interrupted

DESCENDANT = '''import os, sys, time
mode = sys.argv[1]
ready, gate, done = {ready!r}, {gate!r}, {done!r}
if mode == 'close-early':
    os.close(1)
    os.close(2)
if mode != 'silent':
    with open(ready, 'w') as handle:
        handle.write(str(os.getpid()))
deadline = time.monotonic() + {bound!r}
while not os.path.exists(gate) and time.monotonic() < deadline:
    time.sleep(0.02)
with open(done, 'w') as handle:
    handle.write('done')
'''

ANALYZER = '''import os, subprocess, sys, time
mode, action, delay = {mode!r}, {action!r}, {delay!r}
ready, desc = {ready!r}, {desc!r}
time.sleep(delay)
if mode != 'none':
    subprocess.Popen([sys.executable, desc, mode])
deadline = time.monotonic() + {ready_wait!r}
while not os.path.exists(ready):
    if time.monotonic() > deadline:
        sys.exit(3)
    time.sleep(0.02)
if action == 'exit':
    sys.exit(0)
if action == 'overflow':
    sys.stdout.write('x' * 4096)
    sys.stdout.flush()
time.sleep(60)
'''


def wait_until(predicate, bound):
    deadline = time.monotonic() + bound
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class Recorder(REAL_POPEN):
    """Popen that remembers the analyzer process so its pipes can be inspected after the run."""
    processes = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        Recorder.processes.append(self)


class RecordedThread(REAL_THREAD):
    """Thread that remembers the reader and feed threads of an exchange."""
    readers = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if getattr(kwargs.get('target'), '__name__', '') in ('pump', 'feed'):
            RecordedThread.readers.append(self)


def mutant_core():
    """core.py with the reader cleanup removed: the original defect, reproduced by mutation."""
    text = Path(core.__file__).read_text(encoding='utf-8')
    mutated, count = re.subn(r"        finally:\n            # The reader owns its pipe.*?\n                pass\n",
                             '', text, count=1, flags=re.S)
    if count != 1:
        raise AssertionError('reader cleanup block not found: the mutation was not applied')
    module = types.ModuleType('dune_core_mutant')
    module.__file__ = core.__file__
    exec(compile(mutated, 'dune_core_mutant', 'exec'), module.__dict__)
    module.ANALYZER_LIMITS = core.ANALYZER_LIMITS
    return module


class PipeLifecycle(unittest.TestCase):
    def setUp(self):
        limits = patch.dict(core.ANALYZER_LIMITS, {'grace': GRACE_SECONDS, 'seconds': 20, 'output': 1024})
        limits.start()
        self.addCleanup(limits.stop)
        self.tmp = Path(tempfile.mkdtemp(prefix='analyzer-resource-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.ready = self.tmp / 'ready'
        self.gate = self.tmp / 'gate'
        self.done = self.tmp / 'done'
        self.descendant = self.tmp / 'descendant.py'
        self.analyzer = self.tmp / 'analyzer.py'
        self.procs_before = list(Recorder.processes)
        self.addCleanup(self.stop_leftovers)

    def stop_leftovers(self):
        """Always open the gate and kill any analyzer this test started, so nothing outlives the test."""
        self.gate.touch()
        for proc in Recorder.processes:
            if proc not in self.procs_before and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=WAIT)

    def write_scripts(self, mode, action, delay, ready_wait, pregate):
        self.descendant.write_text(DESCENDANT.format(ready=str(self.ready), gate=str(self.gate),
                                                     done=str(self.done), bound=DESCENDANT_BOUND), encoding='utf-8')
        self.analyzer.write_text(ANALYZER.format(mode=mode, action=action, delay=delay, ready=str(self.ready),
                                                 desc=str(self.descendant), ready_wait=ready_wait), encoding='utf-8')
        if pregate:
            self.gate.touch()

    def run_scenario(self, mode='hold', action='exit', delay=0, ready_wait=READY_WAIT, module=core,
                     timeout=WAIT, interrupt=False, pregate=False):
        """Run one exchange and capture the state at the moment it returns."""
        self.write_scripts(mode, action, delay, ready_wait, pregate)
        command = [sys.executable, str(self.analyzer)]
        recorded_threads = RecordedThread.readers
        del recorded_threads[:]
        del Recorder.processes[:]
        started = time.monotonic()
        result = None
        interrupted = False
        with patch.object(subprocess, 'Popen', Recorder), patch.object(threading, 'Thread', RecordedThread):
            if interrupt:
                calls = []
                real_wait = REAL_POPEN.wait

                def interrupt_once(process, timeout=None):
                    calls.append(timeout)
                    if len(calls) > 1:
                        return real_wait(process, timeout=timeout)
                    # Interrupt only after the descendant is ready, so the abort happens with the pipes held.
                    wait_until(self.ready.exists, WAIT)
                    try:
                        real_wait(process, timeout=0.2)
                    except subprocess.TimeoutExpired:
                        pass
                    raise KeyboardInterrupt

                with patch.object(Recorder, 'wait', interrupt_once):
                    try:
                        result = module.exchange(command, b'', None, dict(os.environ), timeout)
                    except KeyboardInterrupt:
                        interrupted = True
            else:
                result = module.exchange(command, b'', None, dict(os.environ), timeout)
        proc = Recorder.processes[-1] if Recorder.processes else None
        return {
            'result': result,
            'interrupted': interrupted,
            'elapsed': time.monotonic() - started,
            'proc': proc,
            'threads': list(recorded_threads),
            'ready_at_return': self.ready.exists(),
            'gate_at_return': self.gate.exists(),
            'streams_closed_at_return': bool(proc and proc.stdout.closed and proc.stderr.closed),
        }

    def trigger_problems(self, ev):
        """Unmet preconditions at the moment exchange() returned. Empty means the defect trigger was established."""
        problems = []
        if ev['proc'] is None:
            problems.append('analyzer never started')
        if not ev['ready_at_return']:
            problems.append('descendant never reported ready')
        if ev['gate_at_return']:
            problems.append('descendant exited before grace deadline')
        if ev['streams_closed_at_return']:
            problems.append('pipes released before grace deadline')
        return problems

    def cleanup_problems(self, ev):
        """Direct cleanup evidence after the gate opens. Empty means the resources were released."""
        problems = []
        self.gate.touch()
        if not wait_until(self.done.exists, CLEANUP_WAIT):
            problems.append('descendant did not exit')
        if not wait_until(lambda: all(not t.is_alive() for t in ev['threads']), CLEANUP_WAIT):
            problems.append('reader or feed thread still alive')
        proc = ev['proc']
        streams = {'stdin': proc.stdin, 'stdout': proc.stdout, 'stderr': proc.stderr}
        if not wait_until(lambda: all(s.closed for s in streams.values()), CLEANUP_WAIT):
            open_names = sorted(name for name, s in streams.items() if not s.closed)
            problems.append('stream not closed: ' + ', '.join(open_names))
        if proc.poll() is None:
            problems.append('analyzer still running')
        return problems

    # Positive controls: each original path, with the trigger proven and the cleanup verified.

    def test_normal_exit_releases_pipes_held_by_a_descendant(self):
        ev = self.run_scenario()
        self.assertEqual(self.trigger_problems(ev), [])
        self.assertEqual((ev['result'].status, ev['result'].returncode), ('exited', 0))
        self.assertEqual(self.cleanup_problems(ev), [])

    def test_timeout_releases_pipes_and_keeps_the_status(self):
        ev = self.run_scenario(action='hang', timeout=3)
        self.assertEqual(self.trigger_problems(ev), [])
        self.assertEqual(ev['result'].status, 'timeout')
        self.assertEqual(self.cleanup_problems(ev), [])

    def test_output_overflow_releases_pipes_and_keeps_the_status(self):
        ev = self.run_scenario(action='overflow')
        self.assertEqual(self.trigger_problems(ev), [])
        self.assertEqual(ev['result'].status, 'overflow')
        self.assertEqual(self.cleanup_problems(ev), [])

    def test_an_abort_releases_pipes_and_propagates_unchanged(self):
        ev = self.run_scenario(action='hang', interrupt=True)
        self.assertTrue(ev['interrupted'], 'the abort must propagate KeyboardInterrupt unchanged')
        self.assertEqual(self.trigger_problems(ev), [])
        self.assertEqual(self.cleanup_problems(ev), [])

    # Delayed analyzer start: the handshake is waited for, not assumed by a fixed sleep.

    def test_a_delayed_analyzer_start_is_waited_for_not_assumed(self):
        ev = self.run_scenario(delay=1.0)
        self.assertGreaterEqual(ev['elapsed'], 1.0)
        self.assertEqual(self.trigger_problems(ev), [])
        self.assertEqual(self.cleanup_problems(ev), [])

    # Negative controls: a missing precondition must be reported, never a false pass.

    def assert_trigger_fails(self, ev, expected):
        problems = self.trigger_problems(ev)
        self.assertTrue(problems, 'a missing precondition must not pass')
        self.assertIn(expected, problems)

    def test_negative_descendant_not_started_is_reported(self):
        ev = self.run_scenario(mode='none', ready_wait=2)
        self.assertEqual(ev['result'].returncode, 3)
        self.assert_trigger_fails(ev, 'descendant never reported ready')

    def test_negative_readiness_not_delivered_is_reported(self):
        ev = self.run_scenario(mode='silent', ready_wait=2)
        self.assertEqual(ev['result'].returncode, 3)
        self.assert_trigger_fails(ev, 'descendant never reported ready')

    def test_negative_grace_deadline_not_entered_is_reported(self):
        ev = self.run_scenario(pregate=True)
        self.assert_trigger_fails(ev, 'descendant exited before grace deadline')
        self.assertEqual(self.cleanup_problems(ev), [])

    def test_negative_pipes_closed_early_is_reported(self):
        ev = self.run_scenario(mode='close-early', ready_wait=5)
        self.assert_trigger_fails(ev, 'pipes released before grace deadline')
        self.assertEqual(self.cleanup_problems(ev), [])

    # Mutation: the reader cleanup removed. The same trigger must reproduce, and cleanup must detect the leak.

    def test_mutation_without_reader_cleanup_is_detected(self):
        ev = self.run_scenario(module=mutant_core())
        # Close only after measuring and asserting the deliberately broken reader cleanup.
        self.addCleanup(ev['proc'].stdout.close)
        self.addCleanup(ev['proc'].stderr.close)
        self.assertEqual(self.trigger_problems(ev), [])
        problems = self.cleanup_problems(ev)
        self.assertIn('stream not closed: stderr, stdout', problems)


if __name__ == '__main__':
    unittest.main()
