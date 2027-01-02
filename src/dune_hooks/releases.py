"""Explicit discovery of signed releases. Nothing here runs unless `dune upgrade` asks for it.

A release carries one signed envelope. Its signature is checked by the system
ssh-keygen against the roots in trust.py. The envelope fixes the wheel and the
per-platform manifests, so the existing offline verifier receives a pin that did
not come from the download location.
"""
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from . import core, trust, upgrade

ENVELOPE = 'dune-release.json'
SIGNATURE = ENVELOPE + '.sig'
CHANNELS = ('stable', 'preview')
SMALL = 1024 * 1024
TIMEOUT = 20
DEADLINE = 120
CLOSED = ('This build has no production release trust root. Online and bundle upgrades stay closed. '
          'Use --manifest, --pin and --wheel from an independently approved source')
require = upgrade.require


def verifier():
    """The system ssh-keygen from an administrator-owned folder. PATH is never consulted."""
    if os.name == 'nt':
        import ctypes
        buffer = ctypes.create_unicode_buffer(260)
        require(ctypes.windll.kernel32.GetSystemDirectoryW(buffer, 260), 'Cannot locate the system directory')
        system = Path(buffer.value)
        places = [system / 'OpenSSH/ssh-keygen.exe', Path(system.anchor) / 'Program Files/Git/usr/bin/ssh-keygen.exe']
    else:
        places = [Path('/usr/bin/ssh-keygen')]
    for place in places:
        if place.is_file():
            return str(place)
    raise ValueError('ssh-keygen is required to verify releases. Install the OpenSSH Client'
                     + (' optional feature in Windows Settings' if os.name == 'nt' else ' package'))


def signer(raw, signature):
    """Return the trusted identity that signed raw, or refuse."""
    require(trust.ROOTS, CLOSED)
    tool = verifier()
    with tempfile.TemporaryDirectory(prefix='dune-verify-') as temporary:
        folder = Path(temporary)
        (folder / 'sig').write_bytes(signature)
        for identity, key in trust.ROOTS:
            require(re.fullmatch(r'[a-z0-9.@-]+', identity) and re.fullmatch(r'ssh-ed25519 [A-Za-z0-9+/=]+', key),
                    'Invalid trust root')
            (folder / 'allowed').write_text(f'{identity} namespaces="{trust.NAMESPACE}" {key}\n', encoding='ascii', newline='\n')
            proc = subprocess.run([tool, '-Y', 'verify', '-f', str(folder / 'allowed'), '-I', identity,
                                   '-n', trust.NAMESPACE, '-s', str(folder / 'sig')],
                                  input=raw, capture_output=True, timeout=30)
            if proc.returncode == 0:
                return identity
    raise ValueError('Release signature is not from a trusted signer')


def envelope(raw, signature, tag=None):
    """Authenticate first, then validate every field that later steps rely on."""
    identity = signer(raw, signature)
    data = core.strict_json(raw.decode('utf-8'))
    require(isinstance(data, dict) and core.encode(data) == raw and data.get('format') == 1
            and data.get('kind') == 'dune-release', 'Unsupported release envelope')
    require(data['purpose'] == trust.PURPOSE, 'Release was not issued for this kind of build')
    require(data['repository'] == trust.REPOSITORY, 'Release belongs to another repository')
    key = upgrade.version(data['version'])
    require(data['tag'] == 'v' + data['version'] and tag in (None, data['tag']), 'Release tag and version differ')
    require(data['channel'] == ('preview' if '-rc.' in data['version'] else 'stable'), 'Release channel and version differ')
    require(data['version'] not in trust.RESERVED, 'Reserved historical or synthetic version')
    require(type(data['expires']) is int and type(data['issued']) is int and re.fullmatch('[0-9a-f]{40}', data['commit'])
            and isinstance(data['revoked'], list), 'Incomplete release envelope')
    for item in data['revoked']:
        upgrade.version(item)
    upgrade.version(data['minimumBootstrap'])
    require(re.fullmatch(r'[A-Za-z0-9_.-]+\.whl', data['wheel']['name']), 'Unsafe wheel name')
    return data, identity, key


def check_origin(url):
    parts = urllib.parse.urlsplit(url)
    require(f'{parts.scheme}://{parts.netloc}' in trust.ORIGINS, 'Refusing download outside the allowed origins')
    return url


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_origin(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    request = urllib.request.Request(check_origin(url), headers={'User-Agent': 'dune-cli', 'Accept': (
        'application/vnd.github+json' if url.startswith(trust.API + '/') else 'application/octet-stream')})
    started = time.monotonic()
    try:
        with urllib.request.build_opener(Redirects).open(request, timeout=TIMEOUT) as response:
            declared = response.headers.get('Content-Length')
            require(declared is None or int(declared) <= limit, 'Download is larger than allowed')
            data = bytearray()
            while chunk := response.read(65536):
                data += chunk
                require(len(data) <= limit, 'Download is larger than allowed')
                require(time.monotonic() - started < DEADLINE, 'Download exceeded its time limit')
            require(declared is None or len(data) == int(declared), 'Download was interrupted')
            return bytes(data)
    except urllib.error.HTTPError as error:
        if error.code == 429 or error.code == 403 and error.headers.get('X-RateLimit-Remaining') == '0':
            raise ValueError('Release source rate limit reached. Retry later') from error
        raise ValueError(f'Release source answered HTTP {error.code}') from error
    except http.client.HTTPException as error:
        raise ValueError('Download was interrupted') from error
    except TimeoutError as error:
        raise ValueError('Release source timed out') from error
    except urllib.error.URLError as error:
        raise ValueError(f'Release source unreachable: {error.reason}') from error


def listed(channel, wanted):
    """Published candidates, newest first. Drafts, foreign tags and unsigned releases are reported, not used."""
    rows = json.loads(fetch(f'{trust.API}/repos/{trust.REPOSITORY}/releases?per_page=50', 8 * SMALL))
    require(isinstance(rows, list), 'Unexpected release list')
    found, ignored = [], []
    for row in rows:
        tag = row['tag_name']
        number = tag[1:]
        try:
            require(tag.startswith('v'), 'foreign tag')
            key = upgrade.version(number)
            require(not row['draft'], 'draft')
            require(number not in trust.RESERVED, 'reserved version')
            require(channel == 'preview' or not (row['prerelease'] or '-rc.' in number), 'preview channel only')
            assets = {a['name']: a['browser_download_url'] for a in row['assets']}
            require(ENVELOPE in assets and SIGNATURE in assets, 'no signed envelope')
            if wanted is None or key >= upgrade.version(wanted):
                found.append((key, tag, assets))
        except ValueError as error:
            ignored.append({'tag': tag, 'reason': str(error)})
    return sorted(found, key=lambda row: row[0], reverse=True), ignored


def select(channel, wanted):
    """Walk down from the newest release. A bad signature stops the search instead of hiding behind an older release."""
    found, ignored = listed(channel, wanted)
    revoked = set()
    for _, tag, assets in found:
        raw = fetch(assets[ENVELOPE], SMALL)
        data, identity, _ = envelope(raw, fetch(assets[SIGNATURE], SMALL), tag)
        revoked.update(data['revoked'])
        if data['version'] in revoked:
            require(data['version'] != wanted, 'Requested release was revoked')
            ignored.append({'tag': tag, 'reason': 'revoked'})
        elif wanted in (None, data['version']):
            return (raw, data, identity, lambda: fetch(assets[data['wheel']['name']], upgrade.LIMIT)), ignored
    return None, ignored


def offline(folder, wanted):
    folder = core.safe_path(folder)
    raw = core.safe_path(folder / ENVELOPE).read_bytes()
    data, identity, _ = envelope(raw, core.safe_path(folder / SIGNATURE).read_bytes())
    require(data['version'] not in data['revoked'], 'Release was revoked')
    require(wanted in (None, data['version']), 'Bundle holds a different version')
    return (raw, data, identity, core.safe_path(folder / data['wheel']['name']).read_bytes), []


def package(data):
    machine = platform.machine()
    for item in data['packages']:
        if (item['platform'], item['machine'], item['python']) == (sys.platform, machine, list(sys.version_info[:2])):
            require(item['version'] == data['version'] and item['expires'] == data['expires']
                    and item['sha256'] == data['wheel']['sha256'], 'Inconsistent release envelope')
            return item
    raise ValueError(f'Release {data["version"]} has no package for {sys.platform} {machine} '
                     f'Python {sys.version_info[0]}.{sys.version_info[1]}')


@contextmanager
def resolved(args):
    """Yield a finished report, or fill args with verified temporary files for the offline planner."""
    wanted, channel = args.version, args.channel or 'stable'
    if wanted:
        upgrade.version(wanted)
        channel = args.channel or ('preview' if '-rc.' in wanted else 'stable')
    require(trust.ROOTS, CLOSED)
    source = 'bundle ' + str(args.bundle) if args.bundle else 'https://github.com/' + trust.REPOSITORY + '/releases'
    before = upgrade.read_pointer()
    upgrade.verify(before)
    current = before['version'] if before else core.VERSION
    report = {'current': current, 'source': source, 'channel': channel, 'deployedCore': 'unchanged'}
    choice, ignored = offline(args.bundle, wanted) if args.bundle else select(channel, wanted)
    report['ignored'] = ignored
    if choice is None:
        yield {**report, 'decision': 'NO_RELEASE', 'next': 'No applicable signed release. Nothing was changed.'}
        return
    raw, data, identity, wheel = choice
    require(data['expires'] > time.time(), 'Release envelope has expired. Ask the publisher for a renewed one')
    report.update(target=data['version'])
    order = upgrade.version(data['version']), upgrade.version(current)
    if order[0] < order[1]:
        require(wanted is None, 'Refusing CLI downgrade. Use dune upgrade --rollback for a recorded switch')
    item = package(data)
    if order[0] <= order[1]:
        active = before['files']['dune_hooks/core.py'] if before else core.digest(Path(core.__file__).read_bytes())
        require(order[0] < order[1] or active == item['core'], 'Same version with different bytes. Inspect this installation')
        yield {**report, 'decision': 'NO_CHANGE', 'installedIsNewer': order[0] < order[1]}
        return
    require(upgrade.version(core.VERSION) >= upgrade.version(data['minimumBootstrap']),
            f'This release needs a newer installer ({data["minimumBootstrap"]} or later). Run the current Dune installer')
    with tempfile.TemporaryDirectory(prefix='dune-release-') as temporary:
        folder = Path(temporary).resolve()
        args.version = data['version']
        args.wheel, args.manifest = folder / data['wheel']['name'], folder / 'manifest.json'
        args.manifest.write_bytes(core.encode(item))
        args.pin = core.digest(core.encode(item))
        args.wheel.write_bytes(wheel())
        args.release = {'source': source, 'channel': channel, 'tag': data['tag'], 'commit': data['commit'],
                        'envelope': core.digest(raw), 'signer': identity, 'expires': data['expires'],
                        'bytes': item['size'], 'ignored': ignored}
        yield None
