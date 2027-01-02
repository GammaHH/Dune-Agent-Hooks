"""Signed release discovery against a loopback site. No public network, live host or production key."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

from release_support import SIGNER, Publisher, Site
from test_cli_update import bundle
from test_dune_cli import Dune, cli
from dune_hooks import core, releases, trust, upgrade


class Signed(Dune):
    def setUp(self):
        super().setUp()
        self.publisher, self.wheels = Publisher(self.directory), {}
        self.site = Site()
        self.addCleanup(self.site.close)
        for target, name, value in [(upgrade, 'root', lambda: self.directory / 'slots'),
                                    (upgrade, 'check_launcher', lambda **_: {'test': 'isolated'}),
                                    (trust, 'ROOTS', ((SIGNER, self.publisher.root),)),
                                    (trust, 'API', self.site.url), (trust, 'ORIGINS', (self.site.url,))]:
            override = patch.object(target, name, value)
            override.start()
            self.addCleanup(override.stop)

    def made(self, version='0.5.0', **changes):
        folder = self.directory / ('made-' + version)
        # One wheel per version and test: rebuilding would change its ZIP timestamps.
        if version not in self.wheels:
            folder.mkdir()
            self.wheels[version] = bundle(folder, version)
        return self.publisher.release(self.wheels[version], **changes)

    def publish(self, version='0.5.0', row=None, **changes):
        assets = self.made(version, **changes)
        self.site.publish(version, assets, **(row or {}))
        return assets

    def upgrade(self, *flags, ask=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(['upgrade', *map(str, flags)], ask or (lambda _: self.fail('unexpected prompt')), ask is not None)
        return code, json.loads(out.getvalue()) if out.getvalue().strip() else None, err.getvalue()

    def good(self, *flags, **options):
        code, report, err = self.upgrade(*flags, **options)
        self.assertEqual(code, 0, err)
        return report

    def refused(self, message, *flags, **options):
        code, report, err = self.upgrade(*flags, **options)
        self.assertEqual(code, 1, report)
        self.assertRegex(err, message)
        self.assertIsNone(upgrade.read_pointer())

    def test_complete_cycle(self):
        self.assertEqual(self.good('--check')['decision'], 'NO_RELEASE')
        self.publish()
        report = self.good('--check')
        self.assertFalse(upgrade.root().exists())
        self.assertEqual((report['decision'], report['target'], report['release']['signer']), ('UPDATE', '0.5.0', SIGNER))
        self.assertTrue(any(p.startswith('/asset/') for p in self.site.requests))
        self.refused('plan-id')
        self.refused('not confirmed', ask=lambda _: 'no')
        applied = self.good('--plan-id', report['planId'])
        self.assertEqual(upgrade.probe(upgrade.read_pointer()), '0.5.0')
        self.assertEqual(self.good()['decision'], 'NO_CHANGE')
        self.assertFalse(self.home.exists())
        self.good('--rollback', applied['transaction'])
        self.assertIsNone(upgrade.read_pointer())
        self.assertEqual(self.good(ask=lambda _: 'upgrade')['phase'], 'verified')

    def test_production_build_is_closed(self):
        self.publish()
        before = len(self.site.requests)
        with patch.object(trust, 'ROOTS', ()):
            self.refused('no production release trust root', '--check')
            self.refused('no production release trust root', '--bundle', self.directory)
            with self.assertRaisesRegex(ValueError, 'no production'):
                releases.signer(b'x', b'y')
        self.assertEqual(len(self.site.requests), before)

    def test_shipped_trust(self):
        text = (Path(trust.__file__)).read_text(encoding='utf-8')
        names = {}
        exec(compile(text, 'trust.py', 'exec'), names)
        self.assertEqual((names['PURPOSE'], names['REPOSITORY'], names['API']),
                         ('official', 'GammaHH/Dune-Agent-Hooks', 'https://api.github.com'))
        self.assertTrue(all(o.startswith('https://') for o in names['ORIGINS']))
        self.assertIn('0.4.0-rc.1', names['RESERVED'])
        self.assertNotIn('import', [line.split(' ')[0] for line in text.splitlines()])

    def test_signature_boundaries(self):
        assets = self.publish()
        raw = assets[releases.ENVELOPE]
        name = '/asset/v0.5.0/' + releases.SIGNATURE
        self.publisher.key('stranger')
        for label, signature in [('stranger', self.publisher.sign(raw, 'stranger')),
                                 ('namespace', self.publisher.sign(raw, namespace='other')),
                                 ('other bytes', self.publisher.sign(raw + b' ')), ('garbage', b'not a signature')]:
            with self.subTest(label):
                self.site.files[name] = signature
                self.refused('not from a trusted signer', '--check')
        self.site.files[name] = assets[releases.SIGNATURE]
        # Rotation: the next root works beside the current one, and a removed root stops working.
        following = self.publisher.key('next')
        self.site.files[name] = self.publisher.sign(raw, 'next')
        with patch.object(trust, 'ROOTS', ((SIGNER, self.publisher.root), ('next@dune.test', following))):
            self.assertEqual(self.good('--check')['release']['signer'], 'next@dune.test')
        self.refused('not from a trusted signer', '--check')

    def test_envelope_boundaries(self):
        for label, changes, message in [
                ('purpose', {'purpose': 'test'}, 'this kind of build'), ('repository', {'repository': 'other/repo'}, 'another repository'),
                ('channel', {'channel': 'preview'}, 'channel and version'), ('tag', {'tag': 'v9.9.9'}, 'tag and version'),
                ('kind', {'kind': 'other'}, 'Unsupported'), ('expired', {'expires': 1}, 'expired'),
                ('bootstrap', {'minimumBootstrap': '9.0.0'}, 'newer installer'), ('path', {'wheel': {'name': '../x.whl'}}, 'Unsafe wheel'),
                ('packages', {'packages': []}, 'no package for'), ('self-revoked', {'revoked': ['0.5.0']}, None)]:
            with self.subTest(label):
                self.site.rows.clear()
                self.publish(**changes)
                if message:
                    self.refused(message, '--check')
                else:
                    self.assertEqual(self.good('--check')['decision'], 'NO_RELEASE')
                    self.refused('revoked', '--check', '--version', '0.5.0')
        made = self.made()
        item = core.strict_json(made[releases.ENVELOPE].decode())['packages'][0]
        for label, change, message in [('architecture', {'machine': 'other'}, 'no package for'),
                                       ('wheel', {'sha256': '0' * 64}, 'Inconsistent')]:
            with self.subTest(label):
                self.site.rows.clear()
                self.publish(packages=[{**item, **change}])
                self.refused(message, '--check')

    def test_wheel_bytes(self):
        assets = self.publish()
        wheel = next(n for n in assets if n.endswith('.whl'))
        self.site.files['/asset/v0.5.0/' + wheel] = b'0' * len(assets[wheel])
        self.refused('not the independently approved', '--check')
        self.site.files['/asset/v0.5.0/' + wheel] = assets[wheel][:-1]
        self.refused('Unexpected wheel size', '--check')

    def test_channels_and_precedence(self):
        self.publish('0.5.0')
        self.publish('0.6.0-rc.1')
        self.publish('0.9.0', row={'draft': True})
        self.publish('0.4.0-rc.1')
        self.site.publish('0.8.0', {'notes.txt': b'unsigned'})
        self.site.publish('nightly', {})
        report = self.good('--check')
        self.assertEqual(report['target'], '0.5.0')
        reasons = {row['tag']: row['reason'] for row in report['release']['ignored']}
        self.assertEqual(reasons, {'v0.6.0-rc.1': 'preview channel only', 'v0.9.0': 'draft', 'v0.4.0-rc.1': 'reserved version',
                                   'v0.8.0': 'no signed envelope', 'vnightly': reasons['vnightly']})
        self.assertEqual(self.good('--check', '--channel', 'preview')['target'], '0.6.0-rc.1')
        self.assertEqual(self.good('--check', '--version', '0.6.0-rc.1')['target'], '0.6.0-rc.1')
        self.assertEqual(self.good('--check', '--version', '0.7.0')['decision'], 'NO_RELEASE')
        # A newer envelope can withdraw an older release, and a broken newest one is never skipped.
        self.publish('0.7.0', revoked=['0.5.0'])
        self.refused('revoked', '--check', '--version', '0.5.0')
        self.site.files['/asset/v0.7.0/' + releases.SIGNATURE] = b'broken'
        self.refused('not from a trusted signer', '--check')

    def test_no_silent_downgrade(self):
        self.publish('0.5.0')
        self.good('--plan-id', self.good('--check')['planId'])
        self.site.rows.clear()
        self.publish('0.4.9')
        report = self.good()
        self.assertEqual((report['decision'], report['installedIsNewer']), ('NO_CHANGE', True))
        code, _, err = self.upgrade('--version', '0.4.9')
        self.assertEqual((code, 'downgrade' in err), (1, True))
        self.site.rows.clear()
        # The same version with a different Core is a broken identity, not an update.
        item = core.strict_json(self.made()[releases.ENVELOPE].decode())['packages'][0]
        self.publish('0.5.0', packages=[{**item, 'core': '0' * 64}])
        code, _, err = self.upgrade('--check')
        self.assertEqual((code, 'different bytes' in err), (1, True))

    def test_stale_plan(self):
        self.publish('0.5.0')
        old = self.good('--check')['planId']
        self.site.rows.clear()
        self.publish('0.5.0', commit='b' * 40)
        self.refused('plan-id', '--plan-id', old)
        self.publish('0.5.1')
        self.refused('plan-id', '--plan-id', old)
        self.refused('Use --channel', '--check', '--channel', 'stable', '--pin', '0' * 64)
        self.refused('separately', '--status', '--channel', 'stable')

    def test_drift_between_plan_and_switch(self):
        self.publish()
        plan = self.good('--check')['planId']
        real = upgrade.plan
        calls = []

        def drifting(args):
            calls.append(1)
            if len(calls) == 2:
                args.release = {**args.release, 'envelope': '0' * 64}
            return real(args)
        with patch.object(upgrade, 'plan', drifting):
            self.refused('plan drift', '--plan-id', plan)

    def test_network_faults(self):
        self.publish()

        def answer(code, headers=(), body=b''):
            def send(handler):
                handler.send_response(code)
                for name, value in headers:
                    handler.send_header(name, value)
                handler.end_headers()
                handler.wfile.write(body)
                return True
            return send
        for label, fault, message in [
                ('limited', answer(403, [('X-RateLimit-Remaining', '0')]), 'rate limit'), ('throttled', answer(429), 'rate limit'),
                ('forbidden', answer(403), 'HTTP 403'), ('server', answer(500), 'HTTP 500'),
                ('interrupted', answer(200, [('Content-Length', '100')], b'[]'), 'interrupted'),
                ('huge', answer(200, [('Content-Length', str(1 << 40))]), 'larger'),
                ('redirect', answer(302, [('Location', 'http://192.0.2.1/x')]), 'outside the allowed origins')]:
            with self.subTest(label):
                self.site.fault = fault
                self.refused(message, '--check')
        import threading
        release = threading.Event()
        self.site.fault = lambda handler: release.wait(5) or True
        with patch.object(releases, 'TIMEOUT', 0.2):
            self.refused('timed out', '--check')
        release.set()
        self.site.fault = None
        with patch.object(trust, 'API', 'http://127.0.0.1:1'), patch.object(trust, 'ORIGINS', ('http://127.0.0.1:1',)):
            self.refused('unreachable', '--check')
        with patch.object(releases.tempfile, 'TemporaryDirectory', side_effect=PermissionError(13, 'simulated')):
            self.refused('simulated', '--check')

    def test_offline_bundle(self):
        folder = self.directory / 'bundle'
        folder.mkdir()
        assets = self.made()
        for name, data in assets.items():
            (folder / name).write_bytes(data)
        report = self.good('--check', '--bundle', folder)
        self.assertFalse(self.site.requests)
        self.good('--bundle', folder, '--plan-id', report['planId'])
        self.assertEqual(upgrade.probe(upgrade.read_pointer()), '0.5.0')
        (folder / releases.SIGNATURE).unlink()
        code, _, err = self.upgrade('--check', '--bundle', folder)
        self.assertEqual(code, 1, err)


class Verifier(Dune):
    def test_path_is_never_consulted(self):
        planted = self.directory / ('ssh-keygen.exe' if os.name == 'nt' else 'ssh-keygen')
        planted.write_bytes(b'inert')
        with patch.dict(os.environ, PATH=str(self.directory), SystemRoot=str(self.directory)):
            self.assertNotEqual(Path(releases.verifier()).parent, self.directory)
        with patch.object(Path, 'is_file', return_value=False), self.assertRaisesRegex(ValueError, 'OpenSSH Client'):
            releases.verifier()

    def test_source_checkout_refuses(self):
        proc = subprocess.run([os.sys.executable, '-m', 'dune_hooks', 'upgrade', '--check'], capture_output=True, text=True,
                              env={**os.environ, 'PYTHONPATH': str(Path(core.__file__).parents[1])}, timeout=30)
        self.assertNotEqual(proc.returncode, 0)
