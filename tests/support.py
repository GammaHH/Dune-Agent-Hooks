"""Small source-authored fixtures. Never invoke native agent/model runtimes."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_seed import CORE, ROOT

LEGACY = {'type': 'command', 'command': "python -c \"'git','rev-parse','--show-toplevel'; 'dune-comments.py'; '--agent','codex'\""}
BLOCK = 'import json\nprint(json.dumps({"decision":"block","reason":"fixture violation"}))\n'


def released(version, source=None):
    """Core source that declares another version. Appending bytes alone is not a newer Core."""
    data = source or Path(CORE.__file__).read_bytes()
    anchor = f"VERSION = '{CORE.VERSION}'".encode()
    assert data.count(anchor) == 1
    return data.replace(anchor, f"VERSION = '{version}'".encode())


class Fixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='dune-fixture-')
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.home = self.directory / "common 雪 ' $DUNE ; & ` home"
        self.codex = self.directory / 'codex home'
        self.claude = self.directory / 'claude home'
        self.repo = self.directory / "repo 雪 ' $DUNE ; & `"
        self.repo.mkdir()
        self.git('init')
        self.write_checker(BLOCK)
        self.trust(self.repo)
        self.approve_both()

    def git(self, *args, root=None):
        return subprocess.run(['git', '-C', str(root or self.repo), *args],
                              check=True, capture_output=True, text=True, encoding='utf-8', timeout=15)

    def write_checker(self, source, **extra):
        (self.repo / 'checker.py').write_text(source, encoding='utf-8')
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'checker': 'checker.py', **extra})

    def trust(self, root):
        self.codex.mkdir(exist_ok=True)
        with (self.codex / 'config.toml').open('a', encoding='utf-8') as stream:
            stream.write('\n[projects.' + json.dumps(str(root)) + ']\ntrust_level="trusted"\n')

    def approve_both(self, root=None):
        root = root or self.repo
        for agent in CORE.AGENTS:
            CORE.approve(self.home, root, agent,
                         CORE.digest((root / '.dune-hook.json').read_bytes()),
                         CORE.digest((root / 'checker.py').read_bytes()))

    def payload(self, **extra):
        return {'hook_event_name': 'Stop', 'cwd': str(self.repo), **extra}

    def dispatch(self, agent='codex', **extra):
        return CORE.dispatch(self.payload(**extra), self.home, agent, self.codex)

    def install(self, action='install', **extra):
        return CORE.install(self.home, action, self.codex, self.claude, **extra)

    def cli(self, *args, payload=None, core=None, check=True):
        result = subprocess.run([sys.executable, '-I', '-X', 'utf8', str(core or ROOT / 'src/dune_hooks/core.py'),
                                 *map(str, args), '--home', str(self.home)],
                                input=json.dumps(payload) if payload is not None else None,
                                text=True, encoding='utf-8', capture_output=True, timeout=20)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return result
