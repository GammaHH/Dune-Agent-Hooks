'use strict';
// Launcher behaviour. DUNE_PKG_ROOT lets scripts/negative-controls.js aim this suite at a mutated copy.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const h = require('./helpers');
const contract = require('./contract');
const { discover, parse, supported } = require(path.join(h.PKG, 'lib', 'discover'));

const sb = h.sandbox('launcher');
test.after(() => sb.cleanup());
const opt = (extra = {}) => ({ env: { ...sb.env, ...extra }, cwd: sb.root });
const python = (v) => { const r = h.run('py', [`-${v}`, '-c', 'import sys;print(sys.executable)']); return r.status === 0 ? r.stdout.trim() : null; };

test('version: exit 0, prints the Core version exactly', () => {
  const r = h.launcher(['--version'], opt());
  assert.equal(r.status, 0);
  assert.equal(r.stdout.trim(), h.VERSION);
});

test('arguments are forwarded verbatim (spaces, Unicode, quotes, empty string)', () => {
  for (const arg of ['中文', 'a b', "it's", 'say "hi"', '--', '']) {
    const r = h.launcher([arg], opt());
    assert.equal(r.status, 2, JSON.stringify(arg));
    assert.ok(r.stderr.includes(`invalid choice: `) && r.stderr.includes(arg) || arg === '--' || arg === '', `${JSON.stringify(arg)} -> ${r.stderr}`);
  }
  const r = h.launcher(['rules', '--bogus', '值 x'], opt());
  assert.equal(r.status, 2);
  assert.match(r.stderr, /unrecognized arguments: --bogus 值 x/);
});

test('stdout and stderr stay separate streams', () => {
  const ok = h.launcher(['rules'], opt());
  assert.equal(ok.status, 0);
  assert.equal(ok.stderr, '');
  assert.equal(JSON.parse(ok.stdout).versions.core, h.VERSION);
  const bad = h.launcher(['nonsense'], opt());
  contract('stderr', () => assert.equal(bad.stdout, ''));
  assert.match(bad.stderr, /usage: dune/);
});

test('exit codes propagate: 0, 1 (runtime failure) and 2 (usage)', () => {
  assert.equal(h.launcher(['rules'], opt()).status, 0);
  contract('usage', () => assert.equal(h.launcher(['nonsense'], opt()).status, 2));
  const notGit = fs.mkdtempSync(path.join(sb.root, 'plain '));
  const r = h.launcher(['diagnose', '--home', sb.dune, '--project', notGit], opt());
  assert.equal(r.status, 1, r.stdout + r.stderr);
  assert.match(r.stderr, /^dune: /);
});

test('paths with spaces and Unicode work for --home and --project', () => {
  const p = h.project(sb);
  const r = h.launcher(['diagnose', '--home', sb.dune, '--project', p.dir], opt());
  assert.equal(r.status, 0, r.stderr);
  assert.equal(JSON.parse(r.stdout).project.root, fs.realpathSync(p.dir));
});

test('stdin is forwarded: non-interactive approval is refused and changes nothing', () => {
  const p = h.project(sb, 'approval project');
  const first = h.launcher(['init', '--write', '--project', p.dir, '--home', sb.dune], { ...opt(), input: '' });
  assert.equal(first.status, 0, first.stderr);
  const before = h.treeHash(sb.dune, sb.claude);
  const r = h.launcher(['approve', '--agent', 'claude', '--project', p.dir, '--home', sb.dune], { ...opt(), input: 'approve\n' });
  contract('pipe', () => assert.notEqual(r.status, 0, 'a piped "approve" must not approve'));
  assert.match(r.stderr, /Approval needs an interactive terminal; nothing was approved/);
  assert.equal(h.treeHash(sb.dune, sb.claude), before);
  const d = JSON.parse(h.launcher(['diagnose', '--project', p.dir, '--home', sb.dune], opt()).stdout);
  assert.equal(d.project.approved.claude, false);
});

test('missing Python: exit 127 with an actionable message', () => {
  const bare = { PATH: path.dirname(process.execPath), PATHEXT: process.env.PATHEXT || '' };
  const r = h.launcher(['--version'], { env: { ...sb.env, ...bare }, cwd: sb.root });
  contract('missing', () => assert.equal(r.status, 127, r.stdout + r.stderr));
  assert.match(r.stderr, /Python 3\.11\+ was not found/);
  assert.match(r.stderr, /DUNE_PYTHON/);
  assert.equal(r.stdout, '');
});

test('DUNE_PYTHON is exact: a bad value fails with 127 and never falls back', () => {
  const r = h.launcher(['--version'], opt({ DUNE_PYTHON: path.join(sb.root, 'no such python') }));
  contract('fallback', () => assert.equal(r.status, 127));
  assert.match(r.stderr, /no other interpreter was tried/);
});

test('DUNE_PYTHON pointing at a non-Python program is rejected, not run', () => {
  const r = h.launcher(['--version'], opt({ DUNE_PYTHON: process.execPath }));
  contract('notPython', () => assert.equal(r.status, 127));
});

const current = h.run(h.PYTHON, ['-c', 'import sys; print(sys.executable if sys.version_info[:2] == (3,11) else "")']);
const minimum = current.stdout.trim() || (h.WIN && python('3.11'));
test('minimum boundary: Python 3.11 is accepted', { skip: !minimum && 'needs Python 3.11 matrix entry' }, () => {
  const r = h.launcher(['--version'], opt({ DUNE_PYTHON: minimum }));
  assert.equal(r.status, 0, r.stderr);
  assert.equal(r.stdout.trim(), h.VERSION);
});

test('discovery: unsupported versions are rejected (3.10, 2.7) and 3.11/3.12/4.0 accepted', () => {
  const fake = (version) => () => ({ ok: true, version, executable: 'fake' });
  const env = { PATH: '' };
  for (const v of [[3, 10, 14], [2, 7, 18], [3, 0, 0]]) {
    const r = discover({ env, probe: fake(v) });
    contract('min-' + v.join('.'), () => assert.equal(r.code, 127, v.join('.')));
    assert.match(r.error, /older than 3\.11/);
  }
  for (const v of [[3, 11, 0], [3, 12, 4], [4, 0, 0]]) assert.ok(discover({ env, probe: fake(v) }).python, v.join('.'));
  assert.equal(supported([3, 11, 0]), true);
  assert.equal(supported([3, 10, 99]), false);
});

test('discovery: skips unusable candidates (Store stub) and uses the next', () => {
  let n = 0;
  const probe = () => (n++ === 0 ? { ok: false, reason: 'exit 9009' } : { ok: true, version: [3, 12, 1], executable: 'x' });
  const r = discover({ env: {}, platform: 'win32', probe });
  assert.ok(r.python);
  assert.equal(r.tried.length, 1);
  assert.deepEqual(parse('3.12.1|C:\\Py\\python.exe'), { version: [3, 12, 1], executable: 'C:\\Py\\python.exe' });
  assert.equal(parse('garbage'), null);
});

test('running dune writes nothing into the installed package (no bytecode)', () => {
  h.launcher(['rules'], opt());
  const found = [];
  (function walk(d) { for (const e of fs.readdirSync(d, { withFileTypes: true })) { const f = path.join(d, e.name); if (e.isDirectory()) walk(f); else if (f.endsWith('.pyc')) found.push(f); } })(h.PKG);
  contract('bytecode', () => assert.deepEqual(found.filter((f) => !f.includes(`${path.sep}ref${path.sep}`)), []));
});

test('read-only commands leave the Dune home and agent homes untouched', () => {
  const before = h.treeHash(sb.dune, sb.claude, sb.codex);
  for (const args of [['--version'], ['rules'], ['diagnose', '--home', sb.dune], ['update', '--check', '--all', '--home', sb.dune]]) h.launcher(args, opt());
  contract('settings', () => assert.equal(h.treeHash(sb.dune, sb.claude, sb.codex), before));
});

// POSIX only: real executable stand-ins give end-to-end evidence for the version gate.
const fake = (name, version, real) => {
  const file = path.join(sb.root, name);
  const body = real
    ? `#!/bin/sh\nexec "${real}" "$@"\n`
    : `#!/bin/sh\nprintf '${version}|/fake/${name}\\n'\n`;
  fs.writeFileSync(file, body, { mode: 0o755 });
  return file;
};
const realPython = h.WIN ? null : h.run('sh', ['-c', 'command -v python3']).stdout.trim();

test('POSIX end-to-end: a real executable reporting Python 3.10 is rejected with 127', { skip: h.WIN }, () => {
  const r = h.launcher(['--version'], opt({ DUNE_PYTHON: fake('py310', '3.10.14') }));
  assert.equal(r.status, 127);
  assert.match(r.stderr, /Python 3\.10\.14 is older than 3\.11/);
  assert.equal(r.stdout, '');
});

test('POSIX end-to-end: an executable reporting exactly 3.11.0 is accepted and used', { skip: h.WIN }, () => {
  const marker = fake('py311', '3.11.0');
  // Probe answers 3.11.0 for -c; for the real run it must delegate: use a wrapper that does both.
  fs.writeFileSync(marker, `#!/bin/sh\ncase "$1" in -c) printf '3.11.0|/fake/py311\\n';; *) exec "${realPython}" "$@";; esac\n`, { mode: 0o755 });
  const r = h.launcher(['--version'], opt({ DUNE_PYTHON: marker }));
  assert.equal(r.status, 0, r.stderr);
  assert.equal(r.stdout.trim(), h.VERSION);
});


test('stdin payload reaches Python unchanged', () => {
  const dir = h.variant(d => fs.writeFileSync(path.join(d, 'python', 'dune_entry.py'),
    'import sys\nprint(sys.stdin.read() if sys.stdin else "absent")\n'));
  try {
    const r = h.node([path.join(dir, 'bin', 'dune.js')], { ...opt(), input: 'probe42' });
    assert.equal(r.status, 0, r.stderr);
    contract('stdin', () => assert.equal(r.stdout.trim(), 'probe42'));
  } finally { fs.rmSync(dir, {recursive: true, force: true}); }
});

test('launcher requests explicit UTF-8 even with a UTF-8 system locale', () => {
  const dir = h.variant(d => fs.writeFileSync(path.join(d, 'python', 'dune_entry.py'),
    'import sys\nprint(sys._xoptions.get("utf8", "missing"))\n'));
  try {
    const r = h.node([path.join(dir, 'bin', 'dune.js')], opt());
    assert.equal(r.status, 0, r.stderr);
    contract('utf8', () => assert.equal(r.stdout.trim(), 'True'));
  } finally { fs.rmSync(dir, {recursive: true, force: true}); }
});

test('argument vector stays literal', () => {
  const dir = h.variant(d => fs.writeFileSync(path.join(d, 'python', 'dune_entry.py'),
    'import sys,json\nprint(json.dumps(sys.argv[1:]))\n'));
  try {
    const r = h.node([path.join(dir, 'bin', 'dune.js'), 'one two', ''], opt());
    assert.ifError(r.error);
    assert.equal(r.signal, null);
    contract('argv', () => assert.deepEqual([r.status, r.stdout.trim()], [0, '["one two", ""]']));
  } finally { fs.rmSync(dir, {recursive:true,force:true}); }
});
