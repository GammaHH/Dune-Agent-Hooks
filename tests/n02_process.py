"""Deterministic races between test-owned installed CLI processes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
import subprocess


# Pause after real selection. In child mode start the actual forwarding path
# without a parent lock, as if the parent died immediately after spawning.
ACTOR = r"""
import sys
from pathlib import Path
from dune_hooks import cli, upgrade

def pause():
    print('ready', flush=True)
    if sys.stdin.readline().strip() != 'resume':
        raise RuntimeError('barrier closed')

mode = sys.argv[1]
if mode == 'writer':
    try:
        with upgrade.writer_lock():
            pause()
    except BlockingIOError as exc:
        print(exc, file=sys.stderr)
        sys.exit(19)
elif mode == 'dispatch':
    # active_slot already returned None. Pause *inside* bootstrap dispatch
    # to catch a lock that covers selection but ends before the first write.
    original = cli.COMMANDS['install']
    def install(*args, **kwargs):
        pause()
        return original(*args, **kwargs)
    cli.COMMANDS['install'] = install
    sys.exit(cli.main(sys.argv[2:]))
elif mode == 'select':
    original = upgrade.active_slot
    def selected(*args, **kwargs):
        value = original(*args, **kwargs)
        pause()
        return value
    upgrade.active_slot = selected
    sys.exit(cli.main(sys.argv[2:]))
else:
    if mode == 'child':
        upgrade.FORWARD = '''
import sys
class Barrier:
    def find_spec(self, name, path=None, target=None):
        if name == 'dune_hooks':
            print('ready', flush=True)
            if sys.stdin.readline().strip() != 'resume':
                raise RuntimeError('barrier closed')
sys.meta_path.insert(0, Barrier())
''' + upgrade.FORWARD
    sys.exit(upgrade.forward(Path(sys.argv[2]), sys.argv[3:]))
"""


def actor(dune, *args):
    python = dune.with_name('python.exe' if os.name == 'nt' else 'python')
    return [python, '-I', '-B', '-c', ACTOR, *args]


@contextmanager
def paused(dune, *args):
    with subprocess.Popen(actor(dune, *args), text=True, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            with ThreadPoolExecutor(1) as pool:
                try:
                    line = pool.submit(process.stdout.readline).result(timeout=30)
                except TimeoutError:
                    process.kill()
                    raise
            if line.strip() != 'ready':
                raise RuntimeError((line, process.communicate(timeout=10)))
            yield
            out, err = process.communicate('resume\n', timeout=45)
            if process.returncode:
                raise RuntimeError((process.returncode, out, err))
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


def invoke(dune, *args, env=None):
    return subprocess.run([dune, *args], capture_output=True, text=True, timeout=45, env=env)


def success(dune, *args):
    proc = invoke(dune, *args)
    if proc.returncode:
        raise RuntimeError((args, proc.returncode, proc.stderr))
    return proc.stdout.strip()


def planned(dune, bundle):
    flags = ['upgrade', '--version', bundle.version, '--manifest', bundle.manifest,
             '--pin', bundle.pin, '--wheel', bundle.wheel]
    return [*flags, '--plan-id', json.loads(success(dune, *flags, '--check'))['planId']]
