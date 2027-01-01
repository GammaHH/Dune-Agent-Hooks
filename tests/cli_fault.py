"""Injected only into the temporary interpreter of the installed-entry test."""
import os
from pathlib import Path
import sys


def arm():
    import signal
    import json
    from dune_hooks import core
    limit = int(os.environ['DUNE_TEST_STEP'])
    trace = Path(os.environ['DUNE_TEST_TRACE'])
    count = 0

    def wrap(owner, name):
        real = getattr(owner, name)

        def write(*args, **kwargs):
            nonlocal count
            count += 1
            label = name
            if name == 'atomic_bytes':
                label += ':' + args[0].name
                if args[0].name == 'phase.json':
                    label += ':' + json.loads(args[1])
            with trace.open('a', encoding='utf8') as f:
                print(label, file=f)
            if count == limit or (limit == 0 and label == 'atomic_bytes:active.json'):
                mode = os.environ.get('DUNE_TEST_FAULT', 'kill')
                if mode == 'int':
                    raise KeyboardInterrupt
                if mode != 'kill':
                    raise OSError(int(mode), 'injected ' + label)
                if os.name == 'nt':
                    import ctypes
                    ctypes.windll.kernel32.TerminateProcess(ctypes.c_void_p(-1), 77)
                else:
                    os.kill(os.getpid(), signal.SIGKILL)
                raise RuntimeError('termination failed')
            return real(*args, **kwargs)

        setattr(owner, name, write)

    wrap(core, 'atomic_bytes')
    for op in ('mkdir', 'rename', 'replace', 'unlink', 'fsync'):
        wrap(os, op)


if os.environ.get('DUNE_TEST_STEP') and Path(sys.argv[0]).stem.lower() == 'dune':
    arm()
