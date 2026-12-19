'use strict';
// Real pseudo-terminal acceptance (POSIX). Synthetic agent homes and a disposable project only.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const h = require('./helpers');

const sb = h.sandbox('tty');
test.after(() => sb.cleanup());
const driver = path.join(__dirname, 'pty_driver.py');
const skip = h.WIN ? 'needs a POSIX pseudo-terminal; Windows is covered by acceptance/manual-windows.md' : false;

function fixture(name) {
  const p = h.project(sb, name);
  const dune = (args, o = {}) => h.launcher([...args, '--home', sb.dune], { env: sb.env, cwd: p.dir, ...o });
  const ini = dune(['init', '--write'], { input: '' }); assert.equal(ini.status, 0, name + ini.stderr);
  return { p, dune, state: () => h.treeHash(sb.dune, sb.claude, sb.codex), approved: () => JSON.parse(dune(['diagnose']).stdout).project.approved.claude };
}
function typed(f, keys) {
  const r = h.run(h.PYTHON, [driver, 'Type "approve" to approve', JSON.stringify(keys).replace(/\\u000d/g, '\\r').replace(/\\u0003/g, '\\x03').replace(/\\u0004/g, '\\x04'), '--',
    process.execPath, path.join(h.PKG, 'bin', 'dune.js'), 'approve', '--agent', 'claude', '--home', sb.dune], { env: sb.env, cwd: f.p.dir });
  assert.equal(r.status, 0, r.stderr);
  return JSON.parse(r.stdout);
}

test('typed "approve" on a real terminal approves the disposable project', { skip }, () => {
  const f = fixture('tty approve');
  assert.equal(f.approved(), false);
  const r = typed(f, 'approve\r');
  assert.equal(r.promptSeen, true, r.output);
  assert.equal(r.exit, 0, r.output);
  assert.equal(f.approved(), true);
});

test('a wrong confirmation (yes / Approve / empty) does not approve', { skip }, () => {
  for (const word of ['yes\r', 'Approve\r', '\r', 'approve now\r']) {
    const f = fixture('tty wrong ' + (word.trim() || 'empty'));
    const before = f.state();
    const r = typed(f, word);
    assert.equal(r.promptSeen, true);
    assert.equal(r.exit, 1, JSON.stringify(word) + r.output);
    assert.match(r.output, /Not approved\./);
    assert.equal(f.approved(), false);
    assert.equal(f.state(), before);
  }
});

test('Ctrl-C and Ctrl-D at the prompt cancel and preserve state', { skip }, () => {
  for (const key of ['\x03', '\x04']) {
    const f = fixture('tty cancel ' + (key === '\x03' ? 'c' : 'd'));
    const before = f.state();
    const r = typed(f, key);
    assert.equal(r.promptSeen, true);
    assert.notEqual(r.exit, 0, r.output);
    assert.equal(f.approved(), false);
    assert.equal(f.state(), before);
  }
});

test('piped input cannot approve even when it types the right word, and no prompt appears', { skip }, () => {
  const f = fixture('tty piped');
  const before = f.state();
  const r = f.dune(['approve', '--agent', 'claude'], { input: 'approve\n' });
  assert.notEqual(r.status, 0);
  assert.match(r.stderr, /Approval needs an interactive terminal/);
  assert.ok(!r.stdout.includes('Type "approve"'));
  assert.equal(f.state(), before);
});

test('the launcher does not fabricate a TTY: stdin is a TTY under a pty and is not one when piped', { skip }, () => {
  const probe = 'import sys;print("TTY" if sys.stdin.isatty() else "PIPE")';
  const under = h.run(h.PYTHON, [driver, 'NEVER', "''", '--', h.PYTHON, '-c', probe], { env: sb.env });
  assert.match(JSON.parse(under.stdout).output, /TTY/);
  const piped = h.run(h.PYTHON, ['-c', probe], { env: sb.env, input: '' });
  assert.match(piped.stdout, /PIPE/);
  // The launcher itself never allocates a terminal: its source has no pty/tty/conpty/script/winpty use.
  const src = fs.readFileSync(path.join(h.PKG, 'bin', 'dune.js'), 'utf8') + fs.readFileSync(path.join(h.PKG, 'lib', 'discover.js'), 'utf8');
  assert.doesNotMatch(src, /\b(pty|node-pty|winpty|conpty|isatty|setRawMode)\b/i);
});
