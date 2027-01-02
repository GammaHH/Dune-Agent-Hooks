'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const { once } = require('node:events');
const { spawn } = require('node:child_process');
const { gzipSync, gunzipSync } = require('node:zlib');
const h = require('./helpers');
const contract = require('./contract');
const tools = process.env.DUNE_TOOLS_ROOT || path.join(h.LAB, 'scripts');
const { verifyBundle } = require(path.join(tools, 'verify-bundle'));
const { readMembers, limits } = require(path.join(tools, 'archive'));
const { discover, resolveAuto, executable } = require(path.join(h.PKG, 'lib/discover'));
const tgz = process.env.DUNE_TARBALL;
const source = process.env.DUNE_SOURCE;
const rev = process.env.DUNE_REVISION;
const sb = h.sandbox('remediation');
test.after(() => sb.cleanup());

test('candidate update modules are both required and bound to the revision', () => {
  const dir = path.join(sb.root, 'update-modules');
  fs.cpSync(h.PKG, dir, {recursive:true});
  const modules = path.join(dir, 'python', 'dune_hooks');
  const bundlePath = path.join(dir, 'BUNDLE.json');
  const manifestPath = path.join(dir, 'MANIFEST.json');
  const bundleBytes = fs.readFileSync(bundlePath);
  const manifestBytes = fs.readFileSync(manifestPath);
  assert.equal(verifyBundle(dir, {source, rev}).status, 'SOURCE_VERIFIED');
  for (const name of ['updates.py', 'upgrade.py', 'releases.py', 'trust.py']) {
    const file = path.join(modules, name);
    const key = 'python/dune_hooks/' + name;
    const saved = fs.readFileSync(file);
    fs.appendFileSync(file, '\n# modified\n');
    assert.ok(verifyBundle(dir).local.problems.includes('changed: ' + key));
    fs.unlinkSync(file);
    // Remove the entry from both indexes too, so the module pair check must catch it.
    const bundle = JSON.parse(bundleBytes);
    delete bundle.sourceFiles[key];
    fs.writeFileSync(bundlePath, JSON.stringify(bundle));
    const manifest = JSON.parse(manifestBytes);
    delete manifest.files[key];
    manifest.files['BUNDLE.json'] = h.sha256(bundlePath);
    fs.writeFileSync(manifestPath, JSON.stringify(manifest));
    const result = verifyBundle(dir, {source, rev});
    assert.deepEqual(result.local.problems, ['missing: ' + key]);
    assert.equal(result.provenance.ok, false);
    fs.writeFileSync(file, saved);
    fs.writeFileSync(bundlePath, bundleBytes);
    fs.writeFileSync(manifestPath, manifestBytes);
  }
  assert.equal(verifyBundle(dir, {source, rev}).status, 'SOURCE_VERIFIED');
  fs.writeFileSync(path.join(modules, 'upgrades.py'), '');
  assert.ok(verifyBundle(dir).local.problems.includes('unexpected: python/dune_hooks/upgrades.py'));
});

test('trusted revision required and no local downgrade', () => {
  const cli = path.join(tools, 'verify-bundle.js');
  for (const args of [['--source'], ['--source', source], ['--rev', rev], ['--source', '', '--rev', rev],
    ['--source', source, '--rev', 'HEAD'], ['--source', source, '--rev', rev.slice(0, 8)],
    ['--source', source, '--rev', rev, '--source', source], ['--source', path.join(sb.root, 'absent'), '--rev', rev]]) {
    const r = h.node([cli, tgz, ...args]);
    assert.equal(r.status, 1, JSON.stringify(args));
  }
  assert.equal(verifyBundle(tgz).status, 'LOCAL_INTEGRITY');
  assert.equal(verifyBundle(tgz, {source, rev}).status, 'SOURCE_VERIFIED');
  assert.equal(verifyBundle(tgz, {source, rev: '1533db21281fa97ee6bdf9cf4f64d515dfad7d55', templateRev: rev}).ok, false);
  const dir = path.join(sb.root, 'changed');
  fs.cpSync(h.PKG, dir, {recursive:true});
  const manifest = path.join(dir, 'MANIFEST.json');
  const original = fs.readFileSync(manifest);
  for (const name of ['package.json', 'bin/dune.js', 'lib/discover.js', 'python/dune_entry.py', 'README.md']) {
    const file = path.join(dir, name);
    const saved = fs.readFileSync(file);
    if (name === 'package.json') {
      const pkg = JSON.parse(saved);
      pkg.bin.dune = 'bin/dune-npm.js';
      fs.writeFileSync(file, JSON.stringify(pkg));
    } else fs.appendFileSync(file, '\n');
    const m = JSON.parse(original);
    if (m.files[name]) m.files[name] = h.sha256(file);
    fs.writeFileSync(manifest, JSON.stringify(m, null, 2) + '\n');
    const r = verifyBundle(dir, {source, rev});
    assert.equal(r.local.ok, true);
    contract('source-' + name, () => assert.ok(r.provenance.problems.includes('bytes differ from revision: ' + name)));
    assert.equal(r.ok, false);
    fs.writeFileSync(file, saved);
    fs.writeFileSync(manifest, original);
  }
  fs.unlinkSync(path.join(dir, 'BUNDLE.json'));
  assert.equal(verifyBundle(dir, {source, rev}).status, 'REJECTED');
});

test('archive rejects ambiguous names and unsupported structure before use', () => {
  const raw = gunzipSync(fs.readFileSync(tgz));
  const file = path.join(sb.root, 'fixture.tgz');
  function header(name, type = '0') {
    const bytes = Buffer.from(raw);
    bytes.fill(0, 0, 100);
    bytes.write(name, 0);
    bytes.write(type, 156);
    bytes.fill(32, 148, 156);
    const sum = bytes.subarray(0,512).reduce((a,b) => a+b,0);
    bytes.write(sum.toString(8).padStart(6,'0') + '\0 ', 148);
    return bytes;
  }
  const first = raw.toString('latin1', 0, raw.indexOf(0));
  const second = 'package/' + [...readMembers(tgz).keys()][1];
  for (const name of ['package/../note.txt', '/package/a.py', 'package/C:/a.py', 'other/a.py',
    'package/a\\b.py', 'package/lib//b.js', 'package/x\0x.js', second, second.toUpperCase()]) {
    fs.writeFileSync(file, gzipSync(header(name)));
    assert.throws(() => readMembers(file), /member|root|ambiguous/);
  }
  for (const type of ['1','2','5','x','L','3']) {
    fs.writeFileSync(file, gzipSync(header(first, type)));
    contract('type-' + type, () => assert.throws(() => readMembers(file), /unsupported type/));
  }
  fs.writeFileSync(file, gzipSync(header('package/extra.js')));
  assert.equal(verifyBundle(file).ok, false);
  fs.writeFileSync(file, gzipSync(raw.subarray(0, -1024)));
  assert.throws(() => readMembers(file), /trailer/);
  fs.writeFileSync(file, gzipSync(Buffer.alloc(limits.expanded + 1)));
  assert.throws(() => readMembers(file), {code:'ERR_BUFFER_TOO_LARGE'});
  fs.writeFileSync(file, Buffer.alloc(limits.compressed + 1));
  assert.throws(() => readMembers(file), /compressed limit/);
});

test('explicit interpreter and PATH trust boundaries', () => {
  const exe = h.WIN ? 'python.exe' : 'python3';
  const dir = path.join(sb.root, 'cwd');
  fs.mkdirSync(dir);
  const marker = path.join(dir, exe);
  fs.writeFileSync(marker, '', {mode:0o755});
  const cwd = process.cwd();
  try {
    process.chdir(dir);
    assert.equal(resolveAuto('python' + (h.WIN ? '' : '3'), { PATH: ['.', '', dir].join(path.delimiter) }), null);
    contract('explicit-path', () => assert.equal(executable('./' + exe), false));
    const result = discover({env:{DUNE_PYTHON: './' + exe, PATH: process.env.PATH}});
    contract('explicit', () => assert.match(result.tried[0].rejected, /absolute executable/));
    assert.equal(result.code, 127);
    assert.equal(discover({env:{...process.env, DUNE_PYTHON:''}}).code, 127);
    assert.equal(discover({env:{DUNE_PYTHON:dir}}).code, 127);
    assert.equal(discover({env:{PATH:dir}}).code, 127);
  } finally { process.chdir(cwd); }
  const chosen = discover().python;
  assert.ok(path.isAbsolute(chosen.command));
  assert.deepEqual(chosen.args, []);
});

test('direct child completion preserves normal and interrupted exit codes', {timeout:30000}, async () => {
  const dir = h.variant(d => fs.writeFileSync(path.join(d, 'python', 'dune_entry.py'), [
    'import os,sys,time,signal',
    'if sys.argv[1]=="normal": sys.exit(42)',
    'if sys.argv[1]=="self": os.kill(os.getpid(),signal.SIGTERM)',
    'def stop(sig, frame):',
    '    print("released",flush=True)',
    '    sys.exit(0)',
    'signal.signal(signal.SIGTERM,stop)',
    'signal.signal(signal.SIGINT,stop)',
    'print(os.getpid(),flush=True)',
    'time.sleep(8)',
  ].join('\n')));
  const entry = path.join(dir, 'bin', 'dune.js');
  try {
    const r = h.node([entry, 'normal'], {env:sb.env});
    assert.ifError(r.error);
    assert.equal(r.signal, null);
    contract('child-code', () => assert.equal(r.status, 42, r.stderr));
    const self = h.node([entry, 'self'], {env:sb.env});
    assert.equal(self.status, h.WIN ? 15 : 143);
    if (h.WIN) return; // TerminateProcess cannot be intercepted by a Node listener.
    for (const signal of ['SIGTERM','SIGINT']) {
      const proc = spawn(process.execPath, [entry, 'wait'], {env:sb.env});
      const closed = once(proc, 'close');
      const [line] = await once(proc.stdout, 'data');
      const pid = Number(line.toString().trim());
      assert.ok(Number.isSafeInteger(pid) && pid > 1);
      let output = '';
      proc.stdout.on('data', data => { output += data; });
      proc.kill(signal);
      const [code, reason] = await closed;
      assert.equal(reason, null);
      contract('forward-' + signal, () => assert.equal(output.trim(), 'released'));
      assert.equal(code, signal === 'SIGTERM' ? 143 : 130);
      assert.throws(() => process.kill(pid, 0), {code:'ESRCH'});
    }
  } finally { fs.rmSync(dir, {recursive:true,force:true}); }
});
