"""Synthetic signed releases. Keys are generated per test and never leave the temporary directory."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import threading
import time

import test_dune_cli  # noqa: F401  (adds src to sys.path)
from dune_hooks import core, releases, trust

SIGNER = 'release@dune.test'


class Publisher:
    def __init__(self, folder):
        self.folder = Path(folder) / 'publisher'
        self.folder.mkdir()
        self.root = self.key('current')

    def key(self, name):
        path = self.folder / name
        subprocess.run([releases.verifier(), '-q', '-t', 'ed25519', '-N', '', '-C', 'dune-test', '-f', str(path)],
                       check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        return ' '.join(path.with_suffix('.pub').read_text().split()[:2])

    def sign(self, raw, name='current', namespace=None):
        target = self.folder / 'payload'
        target.write_bytes(raw)
        target.with_suffix('.sig').unlink(missing_ok=True)
        subprocess.run([releases.verifier(), '-Y', 'sign', '-f', str(self.folder / name), '-n',
                        namespace or trust.NAMESPACE, str(target)],
                       check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        return target.with_suffix('.sig').read_bytes()

    def release(self, made, **changes):
        """made comes from test_cli_update.bundle: an inert wheel with its per-platform manifest."""
        item = core.read_json(made.manifest)
        data = dict(format=1, kind='dune-release', purpose=trust.PURPOSE, repository=trust.REPOSITORY,
                    version=made.version, tag='v' + made.version, channel='preview' if '-rc.' in made.version else 'stable',
                    commit='a' * 40, issued=int(time.time()), expires=item['expires'], minimumBootstrap='0.3.0-rc.4',
                    revoked=[], wheel={'name': f'dune_agent_hooks-{made.version}.whl', 'size': item['size'],
                                       'sha256': item['sha256']}, packages=[item])
        data.update(changes)
        raw = core.encode(data)
        return {releases.ENVELOPE: raw, releases.SIGNATURE: self.sign(raw), data['wheel']['name']: made.wheel.read_bytes()}


class Site:
    """A loopback stand-in for the GitHub release API and its asset redirects."""
    def __init__(self):
        self.rows, self.files, self.requests, self.fault = [], {}, [], None
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                site.requests.append(self.path)
                if site.fault and site.fault(self):
                    return
                if self.path.startswith('/repos/'):
                    data = json.dumps(site.rows).encode()
                elif self.path.startswith('/moved/'):
                    self.send_response(302)
                    self.send_header('Location', self.path.replace('/moved/', '/asset/'))
                    self.end_headers()
                    return
                else:
                    data = site.files[self.path]
                self.send_response(200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def publish(self, version, assets, **row):
        urls = []
        for name, data in assets.items():
            self.files[f'/asset/v{version}/{name}'] = data
            urls.append({'name': name, 'browser_download_url': f'{self.url}/moved/v{version}/{name}'})
        entry = {'tag_name': 'v' + version, 'draft': False, 'prerelease': '-rc.' in version, 'assets': urls, **row}
        self.rows.append(entry)
        return entry
