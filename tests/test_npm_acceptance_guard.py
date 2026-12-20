"""The Core identity guard of the Stage 4 npm acceptance (npm/scripts/accept.py `check_core`).

Stage 4 compared the bundled Core with the fixed Stage 5 base for every candidate, which can never hold for a candidate that
is allowed to change Core (Stage 6 and later). CTO decision: keep the historical baseline verification for a baseline
payload, and verify the Core of a current candidate against the exact trusted candidate revision, without relaxing the
provenance, manifest or integrity checks. These tests use small temporary Git repositories, so they need neither Node nor the
real history (CI checks out one commit). Fixtures: `core.py` bodies are one-line placeholders written by `Repo.commit`.
"""
import ast
import hashlib
import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('npm_accept', ROOT / 'npm' / 'scripts' / 'accept.py')
accept = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(accept)

BASE_CORE = b"VERSION = '0.1.0'\n# stage 5 core\n"
CANDIDATE_CORE = b"VERSION = '0.1.0'\n# stage 6 core, changed\n"


class Repo(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix='dune-guard-'))
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.git('init', '-q', '-b', 'main')
        self.base = self.commit(BASE_CORE)
        self.candidate = self.commit(CANDIDATE_CORE)
        self.same = self.commit(CANDIDATE_CORE, 'a commit that leaves Core alone')

    def git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false',
                               '-C', str(self.directory), *args], check=True, capture_output=True).stdout.decode().strip()

    def commit(self, core, message='core'):
        path = self.directory / 'src' / 'dune_hooks' / 'core.py'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(core)
        (self.directory / 'note.txt').write_text(message + str(len(list(self.directory.iterdir()))), encoding='utf-8')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def accepted(self, core, rev, **extra):
        try:
            self.guard(core, rev, **extra)
        except ValueError as error:
            self.fail(f'the guard refused a payload it must accept: {error}')

    def guard(self, core, rev, **extra):
        parameters = {'base': self.base, 'base_sha256': hashlib.sha256(BASE_CORE).hexdigest(), 'cwd': self.directory}
        parameters.update(extra)
        return accept.check_core(core, rev, **parameters)


class CandidateCore(Repo):
    def test_a_candidate_that_changes_core_is_verified_against_its_own_revision(self):
        self.accepted(CANDIDATE_CORE, self.candidate)
        self.accepted(CANDIDATE_CORE, self.same)

    def test_the_bundle_must_carry_the_exact_core_of_the_candidate_revision(self):
        for label, core in {'trailing newline': CANDIDATE_CORE + b'\n', 'one byte': CANDIDATE_CORE.replace(b'changed', b'chenged'),
                            'empty': b'', 'crlf': CANDIDATE_CORE.replace(b'\n', b'\r\n'), 'truncated': CANDIDATE_CORE[:-1],
                            'bom': b'\xef\xbb\xbf' + CANDIDATE_CORE}.items():
            with self.subTest(core=label):
                with self.assertRaisesRegex(ValueError, 'Core differs from the candidate revision'):
                    self.guard(core, self.candidate)

    def test_the_baseline_core_is_not_accepted_for_a_candidate_that_changed_core(self):
        with self.assertRaisesRegex(ValueError, 'Core differs from the candidate revision'):
            self.guard(BASE_CORE, self.candidate)

    def test_another_commits_core_is_not_accepted(self):
        with self.assertRaisesRegex(ValueError, 'Core differs from the candidate revision'):
            self.guard(CANDIDATE_CORE, self.base)

    def test_the_revision_must_be_a_full_lowercase_commit_id(self):
        for label, rev in {'ref name': 'HEAD', 'branch': 'main', 'short id': self.candidate[:12], 'empty': '',
                           'uppercase': self.candidate.upper(), 'forty-one characters': self.candidate + '0', 'none': None,
                           'range': self.candidate + '^'}.items():
            with self.subTest(revision=label):
                with self.assertRaisesRegex(ValueError, 'full commit id'):
                    self.guard(CANDIDATE_CORE, rev)

    def test_a_revision_that_does_not_exist_is_refused(self):
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            self.guard(CANDIDATE_CORE, '0' * 40)


class HistoricalBaseline(Repo):
    def test_the_baseline_payload_is_accepted_with_the_baseline_core(self):
        self.accepted(BASE_CORE, self.base)

    def test_the_baseline_payload_with_any_other_core_is_refused(self):
        for label, core in {'candidate core': CANDIDATE_CORE, 'one byte': BASE_CORE.replace(b'5', b'6'), 'empty': b''}.items():
            with self.subTest(core=label):
                with self.assertRaises(ValueError):
                    self.guard(core, self.base)

    def test_the_baseline_is_also_held_to_its_pinned_digest(self):
        with self.assertRaisesRegex(ValueError, 'Core changed'):
            self.guard(BASE_CORE, self.base, base_sha256=hashlib.sha256(CANDIDATE_CORE).hexdigest())

    def test_the_real_pin_is_a_sha256_of_the_stage_5_baseline(self):
        self.assertRegex(accept.BASE_CORE_SHA256, r'^[0-9a-f]{64}$')
        self.assertRegex(accept.BASE, r'^[0-9a-f]{40}$')
        self.assertEqual(accept.BASE, '1533db21281fa97ee6bdf9cf4f64d515dfad7d55')
        self.assertEqual(accept.BASE_CORE_SHA256, 'cd13cf1cf487d5a51e35ec288451e8cc39e1380027d1b5d554c2a55e7eb1bc31')


class Wiring(unittest.TestCase):
    def test_audit_applies_the_guard_to_the_payload_revision_and_not_to_the_fixed_base(self):
        tree = ast.parse((ROOT / 'npm' / 'scripts' / 'accept.py').read_text(encoding='utf-8'))
        audit = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'audit')
        calls = [node for node in ast.walk(audit) if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'check_core']
        self.assertEqual(len(calls), 1)
        self.assertEqual([ast.unparse(a) for a in calls[0].args], ["files['python/dune_hooks/core.py']", 'rev'])
        self.assertNotIn('BASE', {n.id for n in ast.walk(audit) if isinstance(n, ast.Name)},
                         'the fixed base must not be compared unconditionally inside audit')

    def test_the_other_integrity_checks_of_audit_are_still_in_place(self):
        text = (ROOT / 'npm' / 'scripts' / 'accept.py').read_text(encoding='utf-8')
        for fragment in ("require(bundle['source']['revision'] == manifest['baseline'] == rev, 'revision')",
                         "require(bundle['source']['tree'] == git('rev-parse', rev + '^{tree}').decode().strip(), 'tree')",
                         "require(manifest['files'] == {f: digest(files[f]) for f in expected}, 'manifest')",
                         "require(files[name] == git('cat-file', 'blob', blob), path)",
                         "require(bundle['sourceFiles'][name] == {'sha256': digest(files[name]), 'gitBlob': blob}, blob)",
                         "require(files[name] == git('show', template_rev + ':npm/' + name), name)"):
            with self.subTest(check=fragment[:60]):
                self.assertIn(fragment, text)

    def test_the_rule_is_documented(self):
        text = (ROOT / 'docs' / 'npm.md').read_text(encoding='utf-8')
        self.assertIn('Core identity of a candidate', text)
        self.assertIn('exact candidate revision', text)
        self.assertIn('historical Stage 5 baseline', text)


if __name__ == '__main__':
    unittest.main()
