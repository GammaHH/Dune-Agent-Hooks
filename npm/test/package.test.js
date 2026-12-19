'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const h = require('./helpers');
const contract = require('./contract');
const { verify } = require(path.join(h.PKG, 'lib', 'manifest'));

const OFFICIAL = [process.env.DUNE_SOURCE, 'D:\\Dune-Agent-Hooks', '/mnt/d/Dune-Agent-Hooks'].filter(Boolean).find((p) => fs.existsSync(path.join(p, '.git')));
const sb = h.sandbox('package');
test.after(() => sb.cleanup());
const packed = h.pack(h.PKG, path.join(sb.root, 'out'));
const manifest = JSON.parse(fs.readFileSync(path.join(h.PKG, 'MANIFEST.json'), 'utf8'));
const pkg = JSON.parse(fs.readFileSync(path.join(h.PKG, 'package.json'), 'utf8'));

test('tarball contains exactly the allowed files and nothing else', () => {
  const files = packed.files.map((f) => f.path).sort();
  const expected = ['MANIFEST.json', 'README.md', 'package.json', ...Object.keys(manifest.files)].sort();
  contract('inventory', () => assert.deepEqual(files, expected));
  assert.ok(!files.some((f) => /^(ref|tmp|out|test|docs|scripts|\.git)\//.test(f) || f.endsWith('.pyc')));
});

test('no lifecycle scripts and no dependencies of any kind', () => {
  const lifecycle = ['preinstall', 'install', 'postinstall', 'prepublish', 'preprepare', 'prepare', 'postprepare',
    'preuninstall', 'uninstall', 'postuninstall', 'prepack', 'postpack'];
  for (const name of lifecycle) contract('script-' + name, () => assert.equal(pkg.scripts && pkg.scripts[name], undefined, name));
  for (const key of ['dependencies', 'optionalDependencies', 'peerDependencies', 'bundleDependencies', 'devDependencies']) contract('dep-' + key, () => assert.equal(pkg[key], undefined, key));
  assert.equal(pkg.gypfile, undefined);
  assert.deepEqual(Object.keys(pkg.bin).sort(), ['dune', 'dune-npm']);
});

test('bundled Python is byte-identical to the recorded baseline (git blobs, else the reference archive)', () => {
  const ref = path.join(h.REF, 'src', 'dune_hooks');
  const shipped = fs.readdirSync(path.join(h.PKG, 'python', 'dune_hooks')).filter((n) => n.endsWith('.py'));
  assert.ok(shipped.length >= 3);
  for (const f of shipped) {
    // A Windows checkout may rewrite line endings (autocrlf), so prefer the committed blob over a working file.
    const blob = OFFICIAL && require('node:child_process').spawnSync('git', ['-C', OFFICIAL, 'cat-file', 'blob', `${manifest.baseline}:src/dune_hooks/${f}`]);
    const expected = blob && blob.status === 0 ? crypto.createHash('sha256').update(blob.stdout).digest('hex') : h.sha256(path.join(ref, f));
    contract('hash-' + f, () => assert.equal(h.sha256(path.join(h.PKG, 'python', 'dune_hooks', f)), expected, f));
  }
  assert.match(manifest.baseline, /^[0-9a-f]{40}$/);
});

test('baseline archive matches the reference commit blobs (read-only git)', { skip: !OFFICIAL }, () => {
  for (const f of ['core.py', 'cli.py', '__init__.py']) {
    const r = require('node:child_process').spawnSync('git', ['-C', OFFICIAL, 'cat-file', 'blob', `${manifest.baseline}:src/dune_hooks/${f}`]);
    assert.equal(r.status, 0);
    const blob = crypto.createHash('sha256').update(r.stdout).digest('hex');
    assert.equal(h.sha256(path.join(h.REF, 'src', 'dune_hooks', f)), blob, f);
  }
});

test('tarball integrity: sha512 and sha1 match npm pack metadata; packing is deterministic', () => {
  const bytes = fs.readFileSync(packed.file);
  assert.equal('sha512-' + crypto.createHash('sha512').update(bytes).digest('base64'), packed.integrity);
  assert.equal(crypto.createHash('sha1').update(bytes).digest('hex'), packed.shasum);
  const again = h.pack(h.PKG, path.join(sb.root, 'out2'));
  assert.equal(again.integrity, packed.integrity);
});

test('MANIFEST.json matches the files in the package', () => {
  assert.deepEqual(verify(h.PKG), []);
});

test('installed package verifies, and tampering is detected by dune-npm verify', () => {
  h.installGlobal(sb, packed.file);
  const root = h.installedRoot(sb);
  const ok = h.shim(sb, 'dune-npm', ['verify']);
  assert.equal(ok.status, 0, ok.stdout + ok.stderr);
  assert.equal(JSON.parse(ok.stdout).ok, true);
  fs.appendFileSync(path.join(root, 'python', 'dune_hooks', 'core.py'), '\n# tampered\n');
  const bad = h.shim(sb, 'dune-npm', ['verify']);
  contract('tamper', () => assert.equal(bad.status, 1));
  assert.match(JSON.parse(bad.stdout).problems[0], /changed: python\/dune_hooks\/core\.py/);
  fs.writeFileSync(path.join(root, 'python', 'extra.py'), '');
  assert.ok(JSON.parse(h.shim(sb, 'dune-npm', ['verify']).stdout).problems.includes('unexpected: python/extra.py'));
});

test('dune-npm info reports package, baseline and interpreter without side effects', () => {
  const before = h.treeHash(sb.dune, sb.claude, sb.codex);
  const r = h.shim(sb, 'dune-npm', ['info']);
  assert.equal(r.status, 0, r.stderr);
  const info = JSON.parse(r.stdout);
  assert.equal(info.packageVersion, h.VERSION);
  assert.equal(info.baseline, h.BASELINE);
  assert.match(info.python.version, /^3\.1\d/);
  assert.equal(h.treeHash(sb.dune, sb.claude, sb.codex), before);
  assert.equal(h.shim(sb, 'dune-npm', ['bogus']).status, 2);
});
