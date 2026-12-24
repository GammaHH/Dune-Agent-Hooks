"""Permanent regression: analyzer subprocess pipes are released, never left to the garbage collector.

A descendant that outlives its analyzer and keeps stdout/stderr open holds the reader threads past the grace
period. Before the fix the pipes were closed only by garbage collection, which raised ResourceWarning. Each test
here asserts that no ResourceWarning is raised once the descendant exits, on the normal, timeout, overflow and
abort paths, and that the status contract is unchanged.
"""
import gc
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from dune_hooks import core  # noqa: E402

# A grandchild started by the analyzer inherits its stdout and stderr and outlives the grace period.
DESCENDANT_SECONDS = 2
GRACE_SECONDS = 0.2
CHILD_TEMPLATE = (
    'import subprocess, sys; '
    'subprocess.Popen([sys.executable, "-c", "import time; time.sleep(%s)"])'
)


def descendant_command(extra=''):
    """The analyzer command: start a pipe-holding descendant, then run `extra` in the analyzer itself."""
    code = CHILD_TEMPLATE % DESCENDANT_SECONDS + ('; ' + extra if extra else '')
    return [sys.executable, '-c', code]


class PipeLifecycle(unittest.TestCase):
    def setUp(self):
        self.limits = patch.dict(core.ANALYZER_LIMITS, {'grace': GRACE_SECONDS, 'seconds': 20, 'output': 1024})
        self.limits.start()
        self.addCleanup(self.limits.stop)

    def run_exchange(self, command, timeout=10):
        """Run one exchange and return (result, ResourceWarnings raised once the descendant has exited)."""
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter('always', ResourceWarning)
            result = core.exchange(command, b'', None, dict(os.environ), timeout)
            # Wait for the descendant to exit, then force collection so any unreleased pipe is reported now.
            time.sleep(DESCENDANT_SECONDS + 1.5)
            gc.collect()
        leaks = [str(w.message) for w in seen if issubclass(w.category, ResourceWarning)]
        return result, leaks

    def test_normal_exit_releases_pipes_held_by_a_descendant(self):
        result, leaks = self.run_exchange(descendant_command())
        self.assertEqual((result.status, result.returncode), ('exited', 0))
        self.assertEqual(leaks, [])

    def test_timeout_releases_pipes_and_keeps_the_status(self):
        command = descendant_command('import time; time.sleep(30)')
        result, leaks = self.run_exchange(command, timeout=1)
        self.assertEqual(result.status, 'timeout')
        self.assertEqual(leaks, [])

    def test_output_overflow_releases_pipes_and_keeps_the_status(self):
        command = descendant_command("import sys; sys.stdout.write('x' * 4096); sys.stdout.flush(); "
                                     "import time; time.sleep(30)")
        result, leaks = self.run_exchange(command, timeout=10)
        self.assertEqual(result.status, 'overflow')
        self.assertEqual(leaks, [])

    def test_an_abort_releases_pipes_and_propagates_unchanged(self):
        real_wait = subprocess.Popen.wait
        calls = []

        def interrupt_once(process, timeout=None):
            calls.append(timeout)
            if len(calls) == 1:
                # Let the analyzer start its descendant before the interrupt; otherwise it is killed first.
                try:
                    real_wait(process, timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass
                raise KeyboardInterrupt
            return real_wait(process, timeout=timeout)

        with patch.object(subprocess.Popen, 'wait', interrupt_once):
            with warnings.catch_warnings(record=True) as seen:
                warnings.simplefilter('always', ResourceWarning)
                # Catch without keeping the exception: a live traceback would pin the pipes during collection.
                try:
                    core.exchange(descendant_command('import time; time.sleep(30)'), b'', None, dict(os.environ), 10)
                except KeyboardInterrupt:
                    pass
                else:
                    self.fail('the abort must propagate KeyboardInterrupt unchanged')
                time.sleep(DESCENDANT_SECONDS + 1.5)
                gc.collect()
        leaks = [str(w.message) for w in seen if issubclass(w.category, ResourceWarning)]
        self.assertEqual(leaks, [])


if __name__ == '__main__':
    unittest.main()
