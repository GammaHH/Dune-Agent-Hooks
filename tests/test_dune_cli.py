"""`dune` front end: isolated Git fixtures, real core, no agent runtimes or live settings."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from support import released
from test_seed import CORE, ROOT

sys.path.insert(0, str(ROOT / 'src'))
from dune_hooks import cli  # noqa: E402

TEST_SOURCE = ('import pathlib\nimport unittest\npathlib.Path("ran.txt").write_text("x")\n'
               'class T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n')
ENTRY = 'import sys; sys.path.insert(0, sys.argv[1]); from dune_hooks.cli import main; sys.exit(main(sys.argv[2:]))'
IGNORE = '__pycache__/\nran.txt\n.claude/settings.local.json\n'


class Dune(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='dune-cli-')
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        sandbox = self.directory / 'user profile'
        environment = patch.dict(os.environ, {'HOME': str(sandbox), 'USERPROFILE': str(sandbox),
                                              'CODEX_HOME': str(sandbox / '.codex'),
                                              'CLAUDE_CONFIG_DIR': str(sandbox / '.claude')})
        environment.start()
        self.addCleanup(environment.stop)
        self.home = self.directory / 'dune home'
        self.codex = self.directory / 'codex home'
        self.claude = self.directory / 'claude home'
        self.repo = self.make_repo(self.directory / 'repo')

    def git(self, *args, root=None):
        return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com',
                               '-c', 'commit.gpgsign=false', '-C', str(root or self.repo), *args],
                              check=True, capture_output=True, text=True, encoding='utf-8', timeout=30).stdout.strip()

    def commit(self, message='change', root=None):
        self.git('add', '-A', root=root)
        self.git('commit', '-m', message, root=root)

    def write(self, name, text, root=None):
        path = (root or self.repo) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))

    def make_repo(self, path, commit=True):
        path.mkdir()
        self.git('init', root=path)
        self.write('src/app.py', 'def f():\n    return 1\n', path)
        self.write('tests/test_app.py', TEST_SOURCE, path)
        self.write('pyproject.toml', '[project]\nname = "demo"\n', path)
        self.write('CONTRIBUTING.md', 'Rules\n', path)
        self.write('README.md', 'Demo\n', path)
        self.write('.gitignore', IGNORE, path)
        if commit:
            self.commit('first', path)
        return path

    def dune(self, *args, answers=(), tty=True, home=None):
        queue = list(answers)

        def ask(prompt):
            self.assertTrue(queue, 'unexpected prompt: ' + prompt)
            return queue.pop(0)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main([*map(str, args), '--home', str(home or self.home)], ask=ask, interactive=tty)
        self.assertEqual(queue, [], 'unused answers')
        return code, out.getvalue(), err.getvalue()

    def record(self, root, agent='claude', home=None, cwd=None):
        result = subprocess.run([sys.executable, '-I', '-c', ENTRY, str(ROOT / 'src'), 'record', '--agent', agent,
                                 '--project', str(root), '--home', str(home or self.home)], cwd=cwd,
                                capture_output=True, text=True, encoding='utf-8', timeout=120, stdin=subprocess.DEVNULL)
        return result.returncode, result.stdout, result.stderr

    def ok(self, *args, **kwargs):
        code, out, err = self.dune(*args, **kwargs)
        self.assertEqual(code, 0, err + out)
        return out

    def init(self, root=None, *extra):
        return self.ok('init', '--project', root or self.repo, '--write', *extra)

    def adapter(self, root=None):
        return CORE.read_json((root or self.repo) / '.dune-hook.json')

    def approvals(self, home=None):
        return CORE.read_json((home or self.home) / 'approvals.json', {})


class Init(Dune):
    def test_preview_is_read_only_deterministic_and_discloses_unsupported_languages(self):
        self.write('web/app.ts', 'export const a = 1;\n')
        self.commit('ts')
        before = self.git('status', '--porcelain')
        first = self.ok('init', '--project', self.repo, tty=False)
        self.assertEqual(first, self.ok('init', '--project', self.repo, tty=False))
        self.assertIn('Preview only', first)
        self.assertIn('NOT enforced (unsupported languages): .ts x1', first)
        self.assertFalse((self.repo / '.dune-hook.json').exists())
        self.assertEqual(self.git('status', '--porcelain'), before)
        self.assertFalse((self.repo / 'ran.txt').exists())
        self.assertFalse(self.home.exists())

    def test_confirmed_write_is_valid_pinned_and_never_executes_or_approves(self):
        self.write('web/app.ts', 'export const a = 1;\n')
        self.commit('ts')
        head = self.git('rev-parse', 'HEAD')
        out = self.ok('init', '--project', self.repo, answers=['write'])
        rules = self.adapter()['rules']
        CORE.validate_rules(rules)
        CORE.adapter(self.repo)
        self.assertEqual(rules['comments'], {'base': head, 'include': ['*.py', '*.ts']})
        pins = rules['sha256']
        self.assertEqual(set(pins), {'CONTRIBUTING.md', 'pyproject.toml', 'tests/test_app.py'})
        self.assertEqual(pins['pyproject.toml'], CORE.digest((self.repo / 'pyproject.toml').read_bytes()))
        entry = rules['evidence'][0]
        self.assertEqual(entry['command'], ['python', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py'])
        self.assertEqual(entry['covers'], ['src/*', 'tests/*', 'web/*', 'pyproject.toml'])
        self.assertTrue(entry['record'].startswith('.dune-evidence/'))
        self.assertIn('.dune-evidence/', (self.repo / '.gitignore').read_text(encoding='utf-8'))
        CORE.record_path(self.repo, entry['record'])
        self.assertFalse((self.repo / 'ran.txt').exists())
        self.assertFalse((self.home / 'approvals.json').exists())
        self.assertIn('"approved": false', out)

    def test_managed_and_circular_files_are_never_pinned(self):
        self.write('AGENTS.md', 'guide\n')
        self.write('CLAUDE.md', 'guide\n')
        self.commit('guides')
        self.init()
        pins = self.adapter()['rules']['sha256']
        for name in ('AGENTS.md', 'CLAUDE.md', '.dune-hook.json', '.gitignore', 'README.md'):
            self.assertNotIn(name, pins)
        code, _, err = self.dune('init', '--project', self.directory / 'none')
        self.assertEqual(code, 1)
        other = self.make_repo(self.directory / 'other')
        code, out, err = self.dune('init', '--project', other, '--pin', 'AGENTS.md', '--write')
        self.assertEqual((code, (other / '.dune-hook.json').exists()), (0, True))
        self.write('AGENTS.md', 'x\n', other)
        code, _, err = self.dune('init', '--project', self.make_repo(self.directory / 'third'),
                                 '--pin', '.gitignore', '--write')
        self.assertEqual(code, 1)
        self.assertIn('circular', err)

    def test_existing_adapter_is_never_overwritten_and_wrong_confirmation_writes_nothing(self):
        code, _, _ = self.dune('init', '--project', self.repo, answers=['yes'])
        self.assertEqual(code, 1)
        self.assertFalse((self.repo / '.dune-hook.json').exists())
        self.init()
        before = (self.repo / '.dune-hook.json').read_bytes()
        for flags in ((), ('--write',)):
            code, _, err = self.dune('init', '--project', self.repo, *flags)
            self.assertEqual(code, 1)
            self.assertIn('never overwrites', err)
        self.assertEqual((self.repo / '.dune-hook.json').read_bytes(), before)

    def test_repeated_init_in_a_fresh_clone_of_an_initialised_project_refuses(self):
        self.init()
        self.commit('adapter')
        clone = self.directory / 'clone'
        self.git('clone', str(self.repo), str(clone), root=self.directory)
        code, _, err = self.dune('init', '--project', clone, '--write')
        self.assertEqual(code, 1)
        self.assertIn('never overwrites', err)

    def test_closed_input_neither_writes_nor_approves(self):
        def closed(prompt):
            raise EOFError
        for command in (('init', '--project', self.repo), ):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main([*map(str, command), '--home', str(self.home)], ask=closed, interactive=True)
            self.assertEqual(code, 1)
            self.assertIn('nothing was changed', err.getvalue())
        self.assertFalse((self.repo / '.dune-hook.json').exists())
        self.init()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(['approve', '--agent', 'claude', '--project', str(self.repo), '--home', str(self.home)],
                            ask=closed, interactive=True)
        self.assertEqual(code, 1)
        self.assertFalse((self.home / 'approvals.json').exists())

    def test_pending_rules_are_not_enabled_and_unready_projects_write_nothing(self):
        bare = self.directory / 'bare'
        bare.mkdir()
        self.git('init', root=bare)
        self.write('only.ts', 'export {}\n', bare)
        self.write('README.md', 'x\n', bare)
        code, out, _ = self.dune('init', '--project', bare, '--write')
        self.assertEqual(code, 1)
        self.assertIn('comments: no supported language', out)
        self.assertIn('No rule is ready', out)
        self.assertFalse((bare / '.dune-hook.json').exists())
        fresh = self.make_repo(self.directory / 'nocommit', commit=False)
        out = self.ok('init', '--project', fresh, '--write')
        self.assertIn('comments: no commit yet', out)
        self.assertNotIn('comments', self.adapter(fresh)['rules'])
        self.assertIn('sha256', self.adapter(fresh)['rules'])

    def test_unreliable_evidence_is_pending_not_enabled(self):
        project = self.make_repo(self.directory / 'node', commit=False)
        shutil.rmtree(project / 'tests')
        self.write('package.json', json.dumps({'scripts': {'test': 'echo "Error: no test specified" && exit 1'}}), project)
        self.write('src/main.js', 'export {}\n', project)
        self.commit('node', project)
        out = self.ok('init', '--project', project, '--write')
        self.assertIn('no reliable acceptance command found', out)
        self.assertNotIn('evidence', self.adapter(project)['rules'])
        self.write('package.json', json.dumps({'scripts': {'test': 'vitest run', 'build': 'vite build'}}), project)
        self.commit('scripts', project)
        (project / '.dune-hook.json').unlink()
        self.ok('init', '--project', project, '--write')
        commands = [e['command'] for e in self.adapter(project)['rules']['evidence']]
        self.assertEqual(commands, [['npm', 'test'], ['npm', 'run', 'build']])

    def test_nested_package_json_yields_prefixed_drafts_that_are_never_run(self):
        project = self.make_repo(self.directory / 'pub', commit=False)
        self.write('frontend/package.json', json.dumps({'scripts': {'test': 'vitest run', 'build': 'vite build', 'dev': 'x'}}), project)
        self.write('frontend/src/main.js', 'export {}\n', project)
        self.write('frontend/node_modules/dep/package.json', '{"scripts": {"test": "x"}}', project)
        self.write('.gitignore', IGNORE + 'node_modules/\n', project)
        self.commit('pub', project)
        out = self.ok('init', '--project', project, '--write')
        entries = self.adapter(project)['rules']['evidence']
        self.assertEqual([e['command'] for e in entries],
                         [['python', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py'],
                          ['npm', '--prefix', 'frontend', 'test'], ['npm', '--prefix', 'frontend', 'run', 'build']])
        self.assertIn('frontend/*', entries[0]['covers'])
        self.assertIn('npm --prefix frontend run build', out)
        self.assertFalse((project / 'ran.txt').exists())
        self.assertFalse((project / '.dune-evidence').exists())

    def test_command_count_boundary_is_disclosed(self):
        project = self.make_repo(self.directory / 'many', commit=False)
        for index in range(4):
            self.write(f'app{index}/package.json', json.dumps({'scripts': {'test': 't', 'build': 'b'}}), project)
            self.write(f'app{index}/src/a.js', 'export {}\n', project)
        self.commit('many', project)
        out = self.ok('init', '--project', project, '--write')
        self.assertEqual(len(self.adapter(project)['rules']['evidence']), 6)
        self.assertIn('more than 6 commands; not proposed', out)

    def test_ambiguous_python_runner_and_acceptance_scripts(self):
        project = self.make_repo(self.directory / 'ambiguous', commit=False)
        self.write('tests/test_b.py', 'import pytest\n', project)
        self.write('tools/check_acceptance.py', 'print(1)\n', project)
        self.write('tools/Run-Regression.ps1', 'x\n', project)
        self.commit('mixed', project)
        out = self.ok('init', '--project', project, '--write')
        self.assertIn('Python test runner is ambiguous', out)
        self.assertIn('acceptance candidates need a manual command: tools/Run-Regression.ps1', out)
        entries = self.adapter(project)['rules']['evidence']
        self.assertEqual([e['command'] for e in entries], [['python', 'tools/check_acceptance.py']])

    def test_user_can_adjust_scope_and_crlf_is_warned(self):
        self.write('docs/spec.txt', 'x\r\ny\r\n')
        self.commit('crlf')
        out = self.ok('init', '--project', self.repo, '--skip', 'evidence', '--pin', 'docs/spec.txt',
                      '--unpin', 'CONTRIBUTING.md', '--comments-exclude', 'tests/*', '--write')
        rules = self.adapter()['rules']
        self.assertNotIn('evidence', rules)
        self.assertEqual(rules['comments']['exclude'], ['tests/*'])
        self.assertIn('docs/spec.txt', rules['sha256'])
        self.assertNotIn('CONTRIBUTING.md', rules['sha256'])
        self.assertIn('docs/spec.txt has CRLF endings', out)
        self.assertEqual((self.repo / '.gitignore').read_text(encoding='utf-8'), IGNORE)

    def test_default_project_is_the_current_worktree_root(self):
        nested = self.repo / 'src'
        previous = Path.cwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(nested)
        self.ok('init', '--write')
        self.assertTrue((self.repo / '.dune-hook.json').is_file())
        self.assertFalse((nested / '.dune-hook.json').exists())

    def test_worktree_root_is_detected_and_non_git_is_rejected(self):
        self.git('worktree', 'add', str(self.directory / 'wt'), '-b', 'side')
        self.ok('init', '--project', self.directory / 'wt' / 'src', '--write')
        self.assertTrue((self.directory / 'wt' / '.dune-hook.json').is_file())
        plain = self.directory / 'plain'
        plain.mkdir()
        code, _, err = self.dune('init', '--project', plain, '--write')
        self.assertEqual(code, 1)
        self.assertIn('Not inside a Git', err)


class Approval(Dune):
    def setUp(self):
        super().setUp()
        self.init()

    def test_shows_what_is_approved_and_requires_typed_confirmation(self):
        code, out, _ = self.dune('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        self.assertEqual(code, 0)
        adapter_sha = CORE.digest((self.repo / '.dune-hook.json').read_bytes())
        self.assertIn(adapter_sha, out)
        self.assertIn('python -m unittest discover', out)
        self.assertIn('pyproject.toml', out)
        self.assertIn('base ' + self.adapter()['rules']['comments']['base'], out)
        self.assertEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'current')
        self.assertEqual(CORE.governance(self.home, self.repo, 'codex')['approval'], 'missing')

    def test_no_terminal_or_wrong_answer_never_approves(self):
        code, out, err = self.dune('approve', '--agent', 'claude', '--project', self.repo, tty=False)
        self.assertEqual(code, 1)
        self.assertIn('interactive terminal', err)
        self.assertIn(CORE.digest((self.repo / '.dune-hook.json').read_bytes()), out)
        for answer in ('', 'y', 'yes', 'APPROVE now'):
            code, _, _ = self.dune('approve', '--agent', 'claude', '--project', self.repo, answers=[answer])
            self.assertEqual(code, 1)
        self.assertFalse((self.home / 'approvals.json').exists())

    def test_install_update_and_init_never_approve_and_edits_make_approval_stale(self):
        self.ok('install', '--agent', 'claude', '--project', self.repo)
        self.ok('update', '--all')
        self.assertFalse((self.home / 'approvals.json').exists())
        self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        rules = self.adapter()
        rules['rules']['sha256']['CONTRIBUTING.md'] = '0' * 64
        CORE.save(self.repo / '.dune-hook.json', rules)
        self.assertEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'stale')
        code, out, _ = self.dune('approve', '--agent', 'claude', '--project', self.repo, answers=['no'])
        self.assertIn('status now: stale', out)
        self.assertIn('WARNING CONTRIBUTING.md: sha256', out)
        self.assertEqual(code, 1)

    def test_record_runs_commands_only_after_approval_and_satisfies_the_rules(self):
        code, _, err = self.record(self.repo)
        self.assertEqual(code, 1)
        self.assertIn('requires current Dune approval', err)
        self.assertFalse((self.repo / 'ran.txt').exists())
        self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        code, out, err = self.record(self.repo)
        self.assertEqual((code, json.loads(out)['recorded']), (0, {self.adapter()['rules']['evidence'][0]['record']: 0}), err)
        self.assertTrue((self.repo / 'ran.txt').is_file())
        found, _ = CORE.check_rules(self.repo, self.adapter()['rules'], self.home, 'claude')
        self.assertEqual([item for item in found if not item.startswith('.dune-hook.json')], [])
        self.assertEqual(self.record(self.repo, 'codex')[0], 1)

    def test_every_proof_file_must_still_match_the_review_after_confirmation(self):
        project = self.make_repo(self.directory / 'reviewed')
        self.write('checker.py', 'import json\nprint(json.dumps({}))\n', project)
        self.write('GUIDE.md', 'guide\n', project)
        CORE.save(project / '.dune-hook.json', {'schemaVersion': 1, 'checker': 'checker.py', 'guidance': ['GUIDE.md']})
        self.commit('reviewed', project)
        edits = {'guidance': ('GUIDE.md', 'edited guidance\n'), 'checker': ('checker.py', 'raise SystemExit(0)\n'),
                 'adapter': ('.dune-hook.json', '{"schemaVersion": 1, "checker": "checker.py", "guidance": ["GUIDE.md"], "timeout": 9}\n')}
        for label, (name, text) in edits.items():
            def swap(prompt, name=name, text=text):
                (project / name).write_text(text, encoding='utf-8')
                return 'approve'
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(['approve', '--agent', 'claude', '--project', str(project), '--home', str(self.home)],
                                ask=swap, interactive=True)
            self.assertEqual(code, 1, label)
            self.assertIn('changed after the review', err.getvalue(), label)
            self.assertFalse((self.home / 'approvals.json').exists(), label)
            self.git('checkout', '--', '.', root=project)
        self.ok('approve', '--agent', 'claude', '--project', project, answers=['approve'])
        self.assertEqual(CORE.governance(self.home, project, 'claude')['approval'], 'current')

    def test_release_ends_governance_explicitly(self):
        self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        self.assertEqual(json.loads(self.ok('release', '--project', self.repo))['released'], ['claude'])
        self.assertEqual(self.approvals(), {})


class Scope(Dune):
    def install(self, *extra):
        return self.ok('install', *extra)

    def test_scope_must_be_explicit_and_never_registers_both_agents(self):
        for args in ([], ['--agent', 'claude'], ['--global'], ['--project'], ['--agent', 'claude', '--agent-home', self.claude]):
            code, _, err = self.dune('install', *args)
            self.assertEqual(code, 1, args)
            self.assertFalse((self.home / 'installation.json').exists())
        with self.assertRaises(SystemExit):
            self.dune('install', '--agent', 'claude', '--global', '--project', self.repo)
        self.assertFalse((self.home / 'installation.json').exists())
        self.assertTrue(str(cli.agent_home('claude')).startswith(str(self.directory)))
        self.assertFalse(cli.agent_home('claude').exists() or cli.agent_home('codex').exists())

    def test_default_agent_homes_resolve_inside_the_sandbox_never_the_real_profile(self):
        self.install('--agent', 'claude', '--global')
        self.install('--agent', 'codex', '--global')
        for agent, name in (('claude', 'settings.json'), ('codex', 'hooks.json')):
            written = cli.agent_home(agent) / name
            self.assertTrue(written.is_relative_to(self.directory / 'user profile'))
            self.assertIn(json.dumps(str(self.home))[1:-1], written.read_text(encoding='utf-8'))
        state = CORE.read_json(self.home / 'installation.json')
        for entry in state['agents'].values():
            self.assertTrue(Path(entry['path']).is_relative_to(self.directory))

    def test_claude_project_scope_touches_only_that_project(self):
        other = self.make_repo(self.directory / 'other')
        self.install('--agent', 'claude', '--project', self.repo)
        state = CORE.read_json(self.home / 'installation.json')
        self.assertEqual(list(state['claudeProjects']), [str(self.repo)])
        self.assertNotIn('agents', {k: v for k, v in state.items() if v})
        self.assertTrue((self.repo / '.claude/settings.local.json').is_file())
        self.assertFalse((other / '.claude').exists())
        self.assertFalse(self.codex.exists() or self.claude.exists())

    def test_codex_global_install_update_remove_restore_round_trip(self):
        installed = json.loads(self.install('--agent', 'codex', '--global', '--agent-home', self.codex))
        self.assertTrue(installed['changed'])
        state = CORE.read_json(self.home / 'installation.json')
        self.assertEqual(list(state['agents']), ['codex'])
        self.assertFalse(self.claude.exists())
        self.assertTrue(CORE.digest(Path(state['agents']['codex']['core']).read_bytes()) in state['agents']['codex']['core'])
        self.assertFalse(json.loads(self.ok('update', '--agent', 'codex', '--global', '--agent-home', self.codex))['changed'])
        self.assertFalse(json.loads(self.ok('update', '--all'))['changed'])
        removed = json.loads(self.ok('remove', '--agent', 'codex', '--global', '--agent-home', self.codex))
        self.assertEqual(CORE.read_json(self.home / 'installation.json')['agents'], {})
        self.ok('restore', '--agent', 'codex', '--global', '--agent-home', self.codex, '--backup', removed['backup'])
        self.assertEqual(list(CORE.read_json(self.home / 'installation.json')['agents']), ['codex'])

    def test_all_requires_a_registry_and_excludes_other_targets(self):
        code, _, err = self.dune('update', '--all')
        self.assertEqual(code, 1)
        self.install('--agent', 'claude', '--global', '--agent-home', self.claude)
        code, _, err = self.dune('update', '--all', '--agent', 'claude')
        self.assertEqual(code, 1)
        self.assertIn('--all takes no other target', err)

    def test_codex_project_guidance_needs_the_user_hook_first(self):
        self.init()
        code, _, err = self.dune('install', '--agent', 'codex', '--project', self.repo)
        self.assertEqual(code, 1)
        self.assertIn('Install the Codex user hook', err)
        self.install('--agent', 'codex', '--global', '--agent-home', self.codex)
        result = json.loads(self.install('--agent', 'codex', '--project', self.repo))
        self.assertIn('dune-hooks:begin', (self.repo / 'AGENTS.md').read_text(encoding='utf-8'))
        self.assertEqual(result['approvalRequired'][0]['approval'], 'missing')

    def test_remove_of_a_deleted_worktree_clears_its_registration(self):
        self.git('worktree', 'add', str(self.directory / 'wt'), '-b', 'side')
        self.install('--agent', 'claude', '--project', self.directory / 'wt')
        self.git('worktree', 'remove', '--force', str(self.directory / 'wt'))
        self.ok('remove', '--agent', 'claude', '--project', self.directory / 'wt')
        self.assertNotIn('claudeProjects', CORE.read_json(self.home / 'installation.json'))


class CrossMachine(Dune):
    def setUp(self):
        super().setUp()
        self.init()
        self.commit('adapter')
        self.other_home = self.directory / 'second home'

    def clone(self, name, *flags):
        target = self.directory / name
        self.git('clone', '-c', 'core.autocrlf=false', *flags, self.repo.as_uri() if flags else str(self.repo),
                 str(target), root=self.directory)
        return target

    def diagnose(self, root, home=None):
        return json.loads(self.ok('diagnose', '--project', root, home=home or self.other_home))['deployment']

    def test_new_machine_deploys_with_install_approve_record_and_shares_no_trust(self):
        self.ok('install', '--agent', 'claude', '--project', self.repo)
        self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        self.assertEqual(self.record(self.repo)[0], 0)
        clone = self.clone('clone')
        before = self.diagnose(clone)
        self.assertEqual(before['approval'], {'codex': 'missing', 'claude': 'missing'})
        self.assertTrue(any('evidence' in i for i in before['issues']))
        self.assertFalse((clone / '.dune-evidence').exists())
        self.ok('install', '--agent', 'claude', '--project', clone, home=self.other_home)
        self.assertIn('dune approve --agent claude', self.diagnose(clone)['next'])
        self.ok('approve', '--agent', 'claude', '--project', clone, answers=['approve'], home=self.other_home)
        self.assertIn('dune record --agent claude', self.diagnose(clone)['next'])
        self.assertEqual(self.record(clone, home=self.other_home)[0], 0)
        after = self.diagnose(clone)
        self.assertEqual((after['issues'], after['next']), ([], []))
        self.assertEqual(self.adapter(clone), self.adapter())
        self.assertNotIn(str(clone), json.dumps(self.approvals()))
        self.assertNotIn(str(self.repo), json.dumps(self.approvals(self.other_home)))

    def test_shallow_history_is_diagnosed_and_blocks_approval(self):
        self.write('later.txt', 'x\n')
        self.commit('later')
        shallow = self.clone('shallow', '--depth', '1')
        issues = self.diagnose(shallow)['issues']
        self.assertTrue(any('comments base' in i and 'git fetch --unshallow' in i for i in issues), issues)
        code, _, err = self.dune('approve', '--agent', 'claude', '--project', shallow,
                                 answers=['approve'], home=self.other_home)
        self.assertEqual(code, 1)
        self.assertIn('not a commit in this repository', err)
        self.assertFalse((self.other_home / 'approvals.json').exists())

    def test_crlf_changed_and_missing_pins_are_distinguished(self):
        clone = self.clone('clone')
        path = clone / 'tests/test_app.py'
        path.write_bytes(path.read_bytes().replace(b'\n', b'\r\n'))
        (clone / 'CONTRIBUTING.md').write_text('edited\n', encoding='utf-8')
        (clone / 'pyproject.toml').unlink()
        issues = '\n'.join(self.diagnose(clone)['issues'])
        self.assertIn('tests/test_app.py: sha256 differs only by line endings', issues)
        self.assertIn('CONTRIBUTING.md: sha256 changed', issues)
        self.assertIn('pyproject.toml: sha256 missing', issues)

    def test_missing_dependencies_are_named(self):
        config = self.adapter(self.repo)
        config['rules']['evidence'][0]['command'] = ['dune-no-such-tool']
        CORE.save(self.repo / '.dune-hook.json', config)
        issues = '\n'.join(self.diagnose(self.repo)['issues'])
        self.assertIn('dependency missing: `dune-no-such-tool` is not found on PATH', issues)
        config['rules']['evidence'][0]['command'] = ['npm', 'test']
        CORE.save(self.repo / '.dune-hook.json', config)
        self.write('package.json', '{}')
        with patch('dune_hooks.cli.shutil.which', return_value='/bin/npm'):
            self.assertIn('node_modules is absent', '\n'.join(self.diagnose(self.repo)['issues']))
        (self.repo / 'node_modules').mkdir()
        with patch('dune_hooks.cli.shutil.which', return_value='/bin/npm'):
            self.assertNotIn('node_modules', '\n'.join(self.diagnose(self.repo)['issues']))

    def test_diagnose_overview_and_path_report(self):
        self.ok('install', '--agent', 'claude', '--global', '--agent-home', self.claude)
        overview = json.loads(self.ok('diagnose', '--all'))
        self.assertTrue(overview['agents']['claude']['definitionsIntact'])
        self.assertNotIn('deployment', overview)
        with patch('dune_hooks.cli.shutil.which', return_value=None):
            report = json.loads(self.ok('diagnose', '--project', self.repo))['cli']
        self.assertFalse(report['onPath'])
        self.assertIn('hint', report)
        with patch('dune_hooks.cli.shutil.which', return_value='C:/x/dune.exe'):
            self.assertTrue(json.loads(self.ok('diagnose', '--project', self.repo))['cli']['onPath'])

    def test_unconfigured_project_reports_absent(self):
        other = self.make_repo(self.directory / 'plain')
        self.assertEqual(self.diagnose(other)['adapter'], 'absent')


class Entrypoints(Dune):
    def test_version_defaults_and_declared_scripts(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            cli.main(['--version'])
        self.assertEqual((stop.exception.code, out.getvalue().strip()), (0, CORE.VERSION))
        self.assertEqual(cli.default_home(), Path.home() / '.dune-hooks')
        with patch.dict(os.environ, {'CODEX_HOME': str(self.codex)}):
            self.assertEqual(cli.agent_home('codex'), self.codex)
        import tomllib
        scripts = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']['scripts']
        self.assertEqual(scripts, {'dune-hooks': 'dune_hooks.core:main', 'dune': 'dune_hooks.cli:main'})

    def test_real_process_entry_does_not_need_the_source_checkout_layout(self):
        result = subprocess.run([sys.executable, '-I', '-c', ENTRY, str(ROOT / 'src'), 'diagnose', '--project', str(self.repo),
                                 '--home', str(self.home)],
                                capture_output=True, text=True, encoding='utf-8', timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['deployment']['adapter'], 'absent')
        closed = subprocess.run([sys.executable, '-I', '-c', ENTRY, str(ROOT / 'src'), 'init', '--project',
                                 str(self.repo), '--home', str(self.home)],
                                capture_output=True, text=True, encoding='utf-8', timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual(closed.returncode in (0, 1), True, closed.stderr)
        self.assertFalse((self.repo / '.dune-hook.json').exists())

    def test_evidence_command_resolves_like_a_shell_would(self):
        tools = self.directory / 'tools'
        tools.mkdir()
        windows = os.name == 'nt'
        name = 'fixture-tool.cmd' if windows else 'fixture-tool'
        (tools / name).write_text('@echo off\r\necho ok > tool-ran.txt\r\n' if windows else '#!/bin/sh\necho ok > tool-ran.txt\n')
        (tools / name).chmod(0o755)
        project = self.make_repo(self.directory / 'shim')
        CORE.save(project / '.dune-hook.json', {'schemaVersion': 1, 'rules': {'evidence': [
            {'record': '.dune-evidence/t.json', 'covers': ['src/*'], 'command': ['fixture-tool']}]}})
        self.write('.gitignore', IGNORE + '.dune-evidence/\ntool-ran.txt\n', project)
        CORE.approve(self.home, project, 'claude', CORE.digest((project / '.dune-hook.json').read_bytes()), None)
        with patch.dict(os.environ, {'PATH': str(tools) + os.pathsep + os.environ['PATH']}):
            code, out, err = self.record(project)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)['recorded'], {'.dune-evidence/t.json': 0})
        self.assertTrue((project / 'tool-ran.txt').is_file())

    @unittest.skipUnless(shutil.which('pwsh'), 'PowerShell 7 required')
    def test_powershell_installer_diagnoses_path_without_installing(self):
        result = subprocess.run(['pwsh', '-NoProfile', '-File', str(ROOT / 'tools/Install-Dune.ps1'), '-CheckOnly'],
                                capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(set(report), {'python', 'pythonVersion', 'scriptsDirectory', 'scriptsDirectoryOnPath',
                                       'dune', 'fix'})
        self.assertTrue(report['scriptsDirectory'])


class Updates(Dune):
    def newer_core(self):
        path = self.directory / 'newer-core.py'
        path.write_bytes(released('9.0.0'))
        return patch.object(cli.core, '__file__', str(path))

    def snapshot(self, *paths):
        return {str(p): (p.read_bytes() if p.exists() else None) for p in paths}

    def test_rules_lists_scope_and_contract_versions(self):
        report = json.loads(self.ok('rules'))
        self.assertEqual(report['versions']['adapterSchema'], 1)
        self.assertEqual(report['versions']['ruleContracts'], {'comments': 2, 'restrictedApis': 1, 'exceptionHandlers': 1, 'restrictedDelays': 1, 'dependencyBoundaries': 1, 'sha256': 1, 'evidence': 1})
        self.assertEqual(report['versions']['core'], CORE.VERSION)
        self.assertEqual(report['versions']['coreSha256'], CORE.digest(Path(CORE.__file__).read_bytes()))
        self.assertEqual(set(report['rules']), {'comments', 'restrictedApis', 'exceptionHandlers', 'restrictedDelays', 'dependencyBoundaries', 'sha256', 'evidence'})
        self.assertIn('.py', report['rules']['comments']['enforced'])
        self.assertIn('.ts', report['rules']['comments']['reportedOnly'])
        self.assertIn('re-approval', report['changePolicy'])
        self.assertEqual(json.loads(self.ok('diagnose', '--all'))['versions'], report['versions'])

    def test_update_check_is_read_only_and_reports_affected_scope(self):
        self.init()
        self.ok('install', '--agent', 'claude', '--global', '--agent-home', self.claude)
        self.ok('install', '--agent', 'claude', '--project', self.repo)
        self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        watched = [self.home / 'installation.json', self.home / 'approvals.json', self.claude / 'settings.json',
                   self.repo / '.claude/settings.local.json', self.repo / 'CLAUDE.md']
        before, backups = self.snapshot(*watched), sorted(p.name for p in (self.home / 'backups').iterdir())
        current = json.loads(self.ok('update', '--check', '--all'))
        self.assertIs(current.get('nativeReviewRequired'), False, current)
        with self.newer_core():
            preview = json.loads(self.ok('update', '--check', '--all'))
        self.assertTrue(preview['nativeReviewRequired'])
        self.assertTrue(all(s['updateAvailable'] for s in preview['scopes']), preview['scopes'])
        self.assertEqual(len(preview['scopes']), 2)
        project = preview['projects'][0]
        self.assertEqual((project['adapter'], project['approval']['claude'], project['reapprovalRequired']),
                         ('compatible', 'current', []))
        self.assertEqual(preview['writes'], 'none (read-only preview)')
        self.assertEqual(self.snapshot(*watched), before)
        self.assertEqual(sorted(p.name for p in (self.home / 'backups').iterdir()), backups)
        self.assertFalse((self.home / 'operation.lock').exists())
        code, _, err = self.dune('update', '--check')
        self.assertEqual(code, 1)

    def test_batch_update_has_one_backup_and_a_complete_rollback(self):
        self.init()
        self.ok('install', '--agent', 'claude', '--global', '--agent-home', self.claude)
        self.ok('install', '--agent', 'claude', '--project', self.repo)
        watched = [self.home / 'installation.json', self.claude / 'settings.json',
                   self.repo / '.claude/settings.local.json', self.repo / 'CLAUDE.md']
        before = self.snapshot(*watched)
        with self.newer_core():
            result = json.loads(self.ok('update', '--all'))
        self.assertTrue(result['changed'])
        self.assertTrue(result['rollback'].startswith('dune restore --all --backup'))
        self.assertIn('Close all Codex and Claude sessions', result['rollbackPrecaution'])
        changed = self.snapshot(*watched)
        self.assertNotEqual(changed[str(watched[1])], before[str(watched[1])])
        self.assertNotEqual(changed[str(watched[2])], before[str(watched[2])])
        self.ok('restore', '--all', '--backup', result['backup'])
        self.assertEqual(self.snapshot(*watched), before)
        code, _, err = self.dune('restore', '--all', '--backup', result['backup'], '--agent', 'claude')
        self.assertEqual(code, 1)

    def test_rule_contract_change_requires_reapproval_only_for_adapters_using_it(self):
        with patch.dict(CORE.RULES['comments'], contract=1), patch.dict(cli.core.RULES['comments'], contract=1):
            self.check_contract_migration()

    def check_contract_migration(self):
        self.init()
        self.ok('install', '--agent', 'claude', '--project', self.repo)
        self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve'])
        baseline = CORE.adapter(self.repo)[3]
        self.assertNotIn('dune:rule-contracts', baseline)
        self.assertEqual(self.approvals()[f'claude:{self.repo}'], baseline)
        with patch.dict(CORE.RULES['comments'], {'contract': 2}), patch.dict(cli.core.RULES['comments'], {'contract': 2}):
            self.assertIn('dune:rule-contracts', CORE.adapter(self.repo)[3])
            self.assertEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'stale')
            preview = json.loads(self.ok('update', '--check', '--all'))
            self.assertEqual(preview['projects'][0]['reapprovalRequired'], ['claude'])
            self.assertEqual(preview['projects'][0]['approval']['claude'], 'stale: rule contract changed')
            self.assertIn('rule contracts: {\'comments\': 2', self.ok('approve', '--agent', 'claude', '--project', self.repo, answers=['approve']))
            self.assertEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'current')
        self.assertEqual(CORE.governance(self.home, self.repo, 'claude')['approval'], 'stale')
        other = self.make_repo(self.directory / 'pins-only')
        self.ok('init', '--project', other, '--write', '--skip', 'comments', '--skip', 'evidence')
        self.ok('approve', '--agent', 'claude', '--project', other, answers=['approve'])
        with patch.dict(CORE.RULES['comments'], {'contract': 3}):
            self.assertEqual(CORE.governance(self.home, other, 'claude')['approval'], 'current')

    def test_adapter_compatibility_is_diagnosed_before_updating(self):
        self.init()
        self.ok('install', '--agent', 'claude', '--project', self.repo)
        config = self.adapter()
        for label, change in (('schema', {'schemaVersion': 2}), ('rule', {'rules': {'future': {}}})):
            CORE.save(self.repo / '.dune-hook.json', {**config, **change})
            project = json.loads(self.ok('update', '--check', '--all'))['projects'][0]
            self.assertTrue(project['adapter'].startswith('incompatible:'), label)
            self.assertNotIn('approval', project)
        CORE.save(self.repo / '.dune-hook.json', config)
        self.assertEqual(json.loads(self.ok('update', '--check', '--all'))['projects'][0]['adapter'], 'compatible')


class Executables(Dune):
    def setUp(self):
        super().setUp()
        self.bin = '.venv/Scripts' if os.name == 'nt' else '.venv/bin'
        self.command = [f'{self.bin}/fixturetool']
        self.script = self.repo / self.bin / ('fixturetool.cmd' if os.name == 'nt' else 'fixturetool')
        self.script.parent.mkdir(parents=True)
        self.script.write_text('@echo off\r\necho project > tool-ran.txt\r\n' if os.name == 'nt'
                               else '#!/bin/sh\necho project > tool-ran.txt\n')
        self.script.chmod(0o755)
        self.write('.gitignore', IGNORE + '.venv/\n.dune-evidence/\ntool-ran.txt\n')
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': {'evidence': [
            {'record': '.dune-evidence/t.json', 'covers': ['src/*'], 'command': self.command}]}})
        self.commit('adapter')
        self.elsewhere = self.directory / 'elsewhere'
        (self.elsewhere / self.bin).mkdir(parents=True)

    def test_project_relative_executable_is_found_from_any_directory(self):
        previous = Path.cwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(self.elsewhere)
        issues = json.loads(self.ok('diagnose', '--project', self.repo))['deployment']['issues']
        self.assertFalse([i for i in issues if 'dependency' in i], issues)

    def test_missing_project_executable_is_named_with_its_location(self):
        self.script.unlink()
        issues = '\n'.join(json.loads(self.ok('diagnose', '--project', self.repo))['deployment']['issues'])
        self.assertIn(f'dependency missing: `{self.command[0]}` is not found under the project', issues)

    def test_record_runs_the_project_executable_never_one_in_the_callers_directory(self):
        decoy = self.elsewhere / self.bin / self.script.name
        decoy.write_text(self.script.read_text().replace('project', 'decoy').replace('tool-ran', 'decoy-ran'))
        decoy.chmod(0o755)
        CORE.approve(self.home, self.repo, 'claude', CORE.digest((self.repo / '.dune-hook.json').read_bytes()), None)
        code, out, err = self.record(self.repo, cwd=self.elsewhere)
        self.assertEqual(code, 0, err)
        self.assertTrue((self.repo / 'tool-ran.txt').is_file())
        self.assertFalse((self.elsewhere / 'decoy-ran.txt').exists() or (self.repo / 'decoy-ran.txt').exists())

    def test_nested_package_dependencies_are_checked_in_their_own_folder(self):
        config = self.adapter()
        config['rules']['evidence'][0]['command'] = ['npm', '--prefix', 'frontend', 'run', 'build']
        CORE.save(self.repo / '.dune-hook.json', config)
        self.write('frontend/package.json', '{}')
        with patch('dune_hooks.cli.core.shutil.which', return_value='npm'):
            issues = '\n'.join(json.loads(self.ok('diagnose', '--project', self.repo))['deployment']['issues'])
            self.assertIn('dependency missing: frontend/node_modules is absent', issues)
            (self.repo / 'frontend/node_modules').mkdir()
            issues = '\n'.join(json.loads(self.ok('diagnose', '--project', self.repo))['deployment']['issues'])
            self.assertNotIn('node_modules', issues)


class Packaging(Dune):
    def run_tool(self, args, cwd, env=None, check=True):
        result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding='utf-8', timeout=300,
                                stdin=subprocess.DEVNULL)
        if check:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_pip_installed_dune_runs_outside_the_checkout_in_an_isolated_venv(self):
        source = self.directory / 'package source'
        source.mkdir()
        shutil.copy(ROOT / 'pyproject.toml', source / 'pyproject.toml')
        shutil.copy(ROOT / 'README.md', source / 'README.md')
        shutil.copytree(ROOT / 'src', source / 'src', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        venv = self.directory / 'isolated venv'
        windows = os.name == 'nt'
        self.run_tool([sys.executable, '-m', 'venv', str(venv)], self.directory)
        bindir = venv / ('Scripts' if windows else 'bin')
        python = bindir / ('python.exe' if windows else 'python')
        self.run_tool([str(python), '-m', 'pip', 'install', '--disable-pip-version-check', '--quiet', str(source)],
                      self.directory)
        shutil.rmtree(source)
        dune = bindir / ('dune.exe' if windows else 'dune')
        self.assertTrue(dune.is_file())
        elsewhere = self.directory / 'elsewhere'
        elsewhere.mkdir()
        plain = [p for p in os.environ['PATH'].split(os.pathsep) if p and not shutil.which('dune', path=p)]
        outside = {**os.environ, 'PATH': os.pathsep.join(plain)}
        inside = {**os.environ, 'PATH': os.pathsep.join([str(bindir), *plain])}
        home = ['--home', str(self.home)]

        def dune_json(*args, env=outside):
            return json.loads(self.run_tool([str(dune), *args, *home], elsewhere, env).stdout)

        self.assertEqual(self.run_tool([str(dune), '--version'], elsewhere, outside).stdout.strip(), CORE.VERSION)
        location = self.run_tool([str(python), '-c', 'import dune_hooks.cli as c; print(c.__file__)'], elsewhere).stdout
        self.assertTrue(Path(location.strip()).is_relative_to(venv))
        self.assertFalse(Path(location.strip()).is_relative_to(ROOT))
        report = dune_json('diagnose', '--all')
        self.assertFalse(report['cli']['onPath'])
        self.assertIn(str(bindir), report['cli']['scriptsDirectories'])
        self.assertTrue(dune_json('diagnose', '--all', env=inside)['cli']['onPath'])
        self.assertEqual(json.loads(self.run_tool([str(dune), 'diagnose', '--all', *home], elsewhere, inside).stdout)['cli']['command'],
                         shutil.which('dune', path=str(bindir)))
        self.assertEqual(dune_json('rules')['versions']['ruleContracts']['comments'], 2)
        agent = ['--agent', 'claude', '--global', '--agent-home', str(self.claude)]
        installed = dune_json('install', *agent)
        self.assertTrue(installed['changed'])
        state = CORE.read_json(self.home / 'installation.json')
        self.assertEqual(Path(state['agents']['claude']['core']).parent.parent.parent, self.home)
        self.assertFalse(dune_json('update', *agent)['changed'])
        self.assertFalse(dune_json('update', '--all')['changed'])
        self.assertFalse(dune_json('update', '--check', '--all')['nativeReviewRequired'])
        self.assertTrue(dune_json('diagnose', '--all')['agents']['claude']['definitionsIntact'])
        self.assertEqual(dune_json('diagnose', '--project', str(self.repo))['deployment']['adapter'], 'absent')
        self.assertTrue(dune_json('remove', *agent)['changed'])
        self.assertEqual(CORE.read_json(self.home / 'installation.json')['agents'], {})
        self.assertFalse(Path.home().joinpath('.dune-hooks').exists())


if __name__ == '__main__':
    unittest.main()
