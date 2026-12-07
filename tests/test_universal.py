"""Built-in rules and generated agent guidance, configured only through the adapter."""
from pathlib import Path
import sys

from support import CORE, Fixture

COMMENT = 'comments: remove'


class Project(Fixture):
    def setUp(self):
        super().setUp()
        self.git('config', 'user.name', 'fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'core.autocrlf', 'false')
        (self.repo / 'checker.py').unlink()
        self.put('.gitignore', '.claude/settings.local.json\nevidence.json\n')
        self.put('app.py', '# legacy comment\nvalue = 1\n')
        self.put('pinned.txt', 'frozen\n')
        self.configure({'comments': {}})
        self.git('add', '.')
        self.git('commit', '-m', 'fixture')

    def put(self, name, text):
        (self.repo / name).write_bytes(text.encode('utf-8'))

    def configure(self, rules, approve=True, **extra):
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1, 'rules': rules, **extra})
        if approve:
            self.approve()

    def approve(self, checker=None):
        for agent in CORE.AGENTS:
            CORE.approve(self.home, self.repo, agent, CORE.digest((self.repo / '.dune-hook.json').read_bytes()),
                         checker)

    def stop(self, **extra):
        return self.dispatch('claude', **extra)


class Rules(Project):
    def test_unchanged_legacy_lines_pass_silently_and_new_comments_are_located(self):
        self.assertEqual(self.stop(), {})
        self.put('app.py', '# legacy comment\nvalue = "# text"\n')
        self.assertEqual(self.stop(), {})
        self.put('app.py', '# legacy comment\nvalue = 1  # patch\n')
        self.put('new.py', '#!/usr/bin/env python\ndef f():\n    """why"""\n')
        response = self.stop()
        self.assertEqual(response['decision'], 'block')
        self.assertIn('app.py:2: ' + COMMENT, response['reason'])
        self.assertIn('new.py:3: ' + COMMENT, response['reason'])
        self.assertNotIn('app.py:1:', response['reason'])
        self.assertNotIn('new.py:1:', response['reason'])
        self.assertIn('remains blocked', self.stop(stop_hook_active=True)['stopReason'])

    def test_java_go_strings_directives_and_pattern_scope(self):
        self.put('A.java', 'class A { String u = "http://x"; char c = \'"\'; String t = """\n// no\n"""; }\n')
        self.put('b.go', '//go:build linux\nvar s = `/* no */`\n')
        self.assertEqual(self.stop(), {})
        self.put('A.java', 'class A {\n/* a\n b */ }\n')
        self.put('b.go', 'var s = 1 // why\n')
        reason = self.stop()['reason']
        self.assertIn('A.java:2: ', reason)
        self.assertIn('b.go:1: ', reason)
        self.configure({'comments': {'include': ['src/*'], 'exclude': ['*.go']}})
        self.assertEqual(self.stop(), {})

    def test_unparseable_python_and_output_are_bounded(self):
        self.put('bad.py', 'def (\n')
        self.assertIn('bad.py: comments: cannot parse', self.stop()['reason'])
        self.put('bad.py', '# x\n' * 30)
        reason = self.stop()['reason']
        self.assertIn('and 10 more', reason)
        self.assertEqual(reason.count(COMMENT), 20)

    def test_pinned_sha_detects_change_and_deletion(self):
        pin = CORE.digest((self.repo / 'pinned.txt').read_bytes())
        self.configure({'sha256': {'pinned.txt': pin}})
        self.assertEqual(self.stop(), {})
        self.put('pinned.txt', 'thawed\n')
        self.assertIn('pinned.txt: sha256: got', self.stop()['reason'])
        (self.repo / 'pinned.txt').unlink()
        self.assertIn('pinned file missing', self.stop()['reason'])

    def test_evidence_must_be_complete_successful_and_current(self):
        entry = {'record': 'evidence.json', 'covers': ['*.py'],
                 'command': [sys.executable, '-c', 'import app, sys; sys.exit(app.value != 1)']}
        self.configure({'evidence': [entry]})
        reason = self.stop()['reason']
        self.assertIn('evidence: missing', reason)
        self.assertIn('record --home', reason)
        self.cli('record', '--agent', 'claude', '--project', self.repo)
        self.assertEqual(self.stop(), {})
        self.put('extra.py', 'other = 2\n')
        self.assertIn('stale for 1 file(s): extra.py', self.stop().get('reason', ''))
        self.put('app.py', 'value = 2\n')
        result = self.cli('record', '--agent', 'claude', '--project', self.repo, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn('failed (exitCode 1)', self.stop()['reason'])
        value = CORE.read_json(self.repo / 'evidence.json')
        CORE.save(self.repo / 'evidence.json', {**value, 'completed': False, 'exitCode': 0})
        self.assertIn('did not complete', self.stop()['reason'])

    def test_record_requires_approval(self):
        entry = {'record': 'evidence.json', 'covers': ['*.py'],
                 'command': [sys.executable, '-c', 'open("ran", "w")']}
        self.configure({'evidence': [entry]}, approve=False)
        result = self.cli('record', '--agent', 'claude', '--project', self.repo, check=False)
        self.assertIn('requires current Dune approval', result.stdout)
        self.assertFalse((self.repo / 'ran').exists())
        self.assertIn('requires explicit adapter approval', self.stop()['stopReason'])

    def test_custom_checker_combines_with_rules(self):
        self.put('own.py', 'print(\'{"decision":"block","reason":"own violation"}\')\n')
        self.configure({'comments': {}}, approve=False, checker='own.py')
        with self.assertRaisesRegex(ValueError, 'Review hashes'):
            self.approve()
        self.approve(CORE.digest((self.repo / 'own.py').read_bytes()))
        self.put('app.py', '# legacy comment\nvalue = 1  # patch\n')
        reason = self.stop()['reason']
        self.assertIn(COMMENT, reason)
        self.assertIn('own violation', reason)

    def test_invalid_rules_and_missing_checker_rejected(self):
        for rules in ({}, {'lint': {}}, {'comments': {'include': 'x'}}, {'sha256': {'../x': 'a' * 64}},
                      {'sha256': {'x': 'abc'}}, {'evidence': [{'record': 'e.json'}]}):
            with self.subTest(rules=rules):
                self.configure(rules, approve=False)
                with self.assertRaises(ValueError):
                    CORE.adapter(self.repo)
        CORE.save(self.repo / '.dune-hook.json', {'schemaVersion': 1})
        with self.assertRaises(ValueError):
            CORE.adapter(self.repo)


class Guidance(Project):
    def local(self, action='install'):
        return CORE.install(self.home, action, claude_projects=[self.repo])

    def document(self, name='CLAUDE.md'):
        return (self.repo / name).read_bytes()

    def state(self):
        return CORE.diagnose(self.home)['guidance'][str(self.repo / 'CLAUDE.md')]

    def test_preserves_existing_bytes_through_repeat_install_and_remove(self):
        for original in (b'# Mine\r\nkeep\r\n', b'no newline', b'\xef\xbb\xbfbom\n'):
            with self.subTest(original=original):
                (self.repo / 'CLAUDE.md').write_bytes(original)
                self.local()
                self.assertTrue(self.document().startswith(original))
                self.assertIn(b'No new comments', self.document())
                self.assertFalse(self.local()['changed'])
                self.assertEqual(self.state(), 'current')
                self.local('remove')
                self.assertEqual(self.document(), original)
        (self.repo / 'CLAUDE.md').unlink()
        self.local()
        self.local('remove')
        self.assertFalse((self.repo / 'CLAUDE.md').exists())

    def test_rule_change_is_reported_updated_and_never_reapproved(self):
        self.put('CLAUDE.md', 'Mine\n')
        self.configure({'comments': {}}, guidance=['CLAUDE.md'])
        result = self.local()
        self.assertEqual(result['approvalRequired'], [{'agent': 'claude', 'root': str(self.repo), 'approval': 'stale'}])
        self.assertIn('requires explicit adapter approval', self.stop()['stopReason'])
        self.approve()
        self.assertEqual(self.stop(), {})
        approvals = (self.home / 'approvals.json').read_bytes()
        self.configure({'sha256': {'pinned.txt': 'a' * 64}}, approve=False, guidance=['CLAUDE.md'])
        self.assertEqual(self.state(), 'outdated')
        result = self.local('update')
        self.assertEqual(result['approvalRequired'][0]['approval'], 'stale')
        self.assertIn(b'pinned files: pinned.txt', self.document())
        self.assertNotIn(b'No new comments', self.document())
        self.assertEqual((self.home / 'approvals.json').read_bytes(), approvals)

    def test_edited_block_refused_and_install_rolls_back(self):
        (self.repo / 'CLAUDE.md').write_bytes(b'Mine\n')
        backup = Path(self.local()['backup'])
        installed = self.document()
        (self.repo / 'CLAUDE.md').write_bytes(installed.replace(b'No new', b'Any'))
        self.assertEqual(self.state(), 'modified')
        for action in ('update', 'remove'):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, 'block was edited'):
                self.local(action)
        with self.assertRaisesRegex(ValueError, 'Independent edit'):
            CORE.restore(backup, self.home, claude_projects=[self.repo])
        (self.repo / 'CLAUDE.md').write_bytes(installed)
        CORE.restore(backup, self.home, claude_projects=[self.repo])
        self.assertEqual(self.document(), b'Mine\n')
        self.assertFalse((self.repo / '.claude/settings.local.json').exists())

    def test_codex_guidance_requires_hook_and_uses_agents_document(self):
        flags = ['--codex-project', self.repo]
        result = self.cli('install', *flags, check=False)
        self.assertIn('Install the Codex user hook', result.stdout)
        self.assertFalse((self.repo / 'AGENTS.md').exists())
        self.cli('install', '--codex-home', self.codex, *flags)
        self.assertIn(CORE.BEGIN.encode(), self.document('AGENTS.md'))
        self.assertFalse((self.repo / 'CLAUDE.md').exists())
        self.cli('update', '--registered')
        self.cli('remove', *flags)
        self.assertFalse((self.repo / 'AGENTS.md').exists())
