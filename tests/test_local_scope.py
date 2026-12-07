"""Per-machine Claude project scope across multiple projects and Git worktrees."""
from pathlib import Path
import shutil

from support import CORE, ROOT, Fixture

IGNORE = '.claude/settings.local.json\n'


class LocalScope(Fixture):
    def setUp(self):
        super().setUp()
        self.git('config', 'user.name', 'fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        (self.repo / '.gitignore').write_text(IGNORE, encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-m', 'fixture')
        self.tree = self.directory / 'tree 雪'
        self.git('worktree', 'add', '--detach', str(self.tree))
        self.other = self.directory / 'other'
        self.other.mkdir()
        self.git('init', root=self.other)
        (self.other / '.gitignore').write_text(IGNORE, encoding='utf-8')
        self.roots = [self.repo, self.tree, self.other]

    def local(self, action='install', roots=None):
        return CORE.install(self.home, action, claude_projects=self.roots if roots is None else roots)

    def path(self, root):
        return root / '.claude/settings.local.json'

    def intact(self, root):
        value = CORE.diagnose(self.home, claude_projects=[root])
        return value['claudeProjects'][str(root)]['definitionsIntact']

    def test_projects_and_worktrees_register_idempotently_and_remove_independently(self):
        original = {'permissions': {'allow': ['Bash(git status)']}}
        CORE.save(self.path(self.repo), original)
        self.local()
        self.assertEqual(sorted(CORE.read_json(self.home / 'installation.json')['claudeProjects']),
                         sorted(map(str, self.roots)))
        self.assertTrue(all(self.intact(r) for r in self.roots))
        self.assertEqual(CORE.read_json(self.path(self.repo))['permissions'], original['permissions'])
        self.assertFalse(any((r / '.claude/settings.json').exists() for r in self.roots))
        self.assertFalse(self.local('update', self.roots + [self.repo])['changed'])
        before = self.path(self.tree).read_bytes()
        self.local('remove', [self.repo])
        self.assertEqual(self.path(self.tree).read_bytes(), before)
        self.assertFalse(self.intact(self.repo))
        self.local('remove')
        self.assertNotIn('claudeProjects', CORE.read_json(self.home / 'installation.json'))

    def test_registration_does_not_carry_approval_between_worktrees(self):
        self.local()
        reason = CORE.dispatch(self.payload(), self.home, 'claude')['reason']
        self.assertEqual(reason, 'fixture violation')
        response = CORE.dispatch(self.payload(cwd=str(self.tree)), self.home, 'claude')
        self.assertIn('requires explicit adapter approval', response['stopReason'])

    def test_user_scope_and_local_scope_share_one_manifest(self):
        CORE.install(self.home, 'install', claude_home=self.claude)
        self.local()
        user = (self.claude / 'settings.json').read_bytes()
        self.local('remove')
        self.assertEqual((self.claude / 'settings.json').read_bytes(), user)
        self.assertIn('claude', CORE.read_json(self.home / 'installation.json')['agents'])

    def test_unignored_tracked_nested_and_non_git_roots_rejected_without_writes(self):
        nested = self.repo / 'nested'
        nested.mkdir()
        plain = self.directory / 'plain'
        plain.mkdir()
        for bad in [nested, plain, self.directory / 'absent']:
            with self.subTest(bad=bad.name), self.assertRaisesRegex(ValueError, 'exact Git/worktree root'):
                self.local(roots=[self.repo, bad])
        (self.other / '.gitignore').write_text('!' + IGNORE, encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Git-ignored'):
            self.local()
        CORE.save(self.path(self.tree), {})
        self.git('add', '-f', '.claude/settings.local.json', root=self.tree)
        with self.assertRaisesRegex(ValueError, 'Git-ignored'):
            self.local(roots=[self.repo, self.tree])
        self.assertFalse(self.path(self.repo).exists())
        self.assertFalse((self.home / 'installation.json').exists())

    def test_edited_registration_refused_and_deleted_worktree_removable(self):
        self.local()
        config = CORE.read_json(self.path(self.other))
        config['hooks']['Stop'] = []
        CORE.save(self.path(self.other), config)
        with self.assertRaisesRegex(ValueError, 'Owned hook'):
            self.local('remove', [self.other])
        shutil.rmtree(self.tree)
        self.local('remove', [self.tree])
        self.assertNotIn(str(self.tree), CORE.read_json(self.home / 'installation.json')['claudeProjects'])

    def test_cli_install_diagnose_and_restore_require_explicit_scope(self):
        flags = [x for root in self.roots for x in ('--claude-project', root)]
        result = CORE.strict_json(self.cli('install', *flags).stdout)
        self.assertIn('definitionsIntact', self.cli('diagnose', *flags).stdout)
        backup = Path(result['backup'])
        with self.assertRaisesRegex(ValueError, 'outside explicit operation scope'):
            CORE.restore(backup, self.home, claude_projects=[self.repo])
        self.cli('restore', '--backup', backup, *flags)
        self.assertFalse(any(self.path(r).exists() for r in self.roots))
        self.assertFalse((self.home / 'installation.json').exists())

    def overview(self):
        return CORE.strict_json(self.cli('diagnose').stdout)

    def test_overview_lists_every_scope_with_independent_approval_states(self):
        CORE.install(self.home, 'install', claude_home=self.claude)
        self.local()
        value = self.overview()
        entries = value['claudeProjects']
        self.assertTrue(value['agents']['claude']['definitionsIntact'])
        self.assertEqual(sorted(entries), sorted(map(str, self.roots)))
        self.assertEqual([entries[str(r)]['approval'] for r in self.roots],
                         ['current', 'missing', 'not-applicable'])
        self.assertFalse(any(e['updateAvailable'] for e in entries.values()))
        (self.repo / 'checker.py').write_text('print("{}")\n', encoding='utf-8')
        value = self.overview()
        self.assertEqual(value['claudeProjects'][str(self.repo)]['approval'], 'stale')
        self.assertIn({'agent': 'codex', 'root': str(self.repo), 'approval': 'stale'}, value['approvals'])

    def test_overview_reports_broken_scopes_without_failing_or_writing(self):
        self.local()
        self.path(self.other).write_text('not json', encoding='utf-8')
        (self.repo / '.dune-hook.json').write_text('{}', encoding='utf-8')
        shutil.rmtree(self.tree)
        manifest = (self.home / 'installation.json').read_bytes()
        entries = self.overview()['claudeProjects']
        self.assertIn('error', entries[str(self.other)])
        self.assertFalse(entries[str(self.other)]['definitionsIntact'])
        self.assertEqual(entries[str(self.repo)]['adapter'], 'invalid')
        self.assertEqual(entries[str(self.tree)]['adapter'], 'unavailable')
        self.assertFalse(entries[str(self.tree)]['definitionsIntact'])
        self.assertEqual((self.home / 'installation.json').read_bytes(), manifest)

    def test_update_registered_covers_every_scope_and_rejects_other_use(self):
        CORE.install(self.home, 'install', claude_home=self.claude)
        self.local()
        older = self.directory / 'older.py'
        older.write_bytes((ROOT / 'src/dune_hooks/core.py').read_bytes() + b'# newer\n')
        self.cli('update', '--registered', core=older)
        value = self.overview()
        self.assertTrue(value['agents']['claude']['updateAvailable'])
        self.assertTrue(all(e['updateAvailable'] for e in value['claudeProjects'].values()))
        self.cli('update', '--registered')
        value = self.overview()
        self.assertTrue(all(e['definitionsIntact'] and not e['updateAvailable']
                            for e in value['claudeProjects'].values()))
        before = (self.home / 'installation.json').read_bytes()
        for args in (['install', '--registered'], ['remove', '--registered'],
                     ['update', '--registered', '--claude-project', self.repo]):
            with self.subTest(args=args[:2]):
                result = self.cli(*args, check=False)
                self.assertEqual(result.returncode, 1)
                self.assertIn('applies only to update', result.stdout)
        shutil.rmtree(self.tree)
        result = self.cli('update', '--registered', check=False)
        self.assertIn('exact Git/worktree root', result.stdout)
        self.assertEqual((self.home / 'installation.json').read_bytes(), before)
