'use strict';
// Install -> deploy Core -> approve -> upgrade -> uninstall, all in isolated prefixes and agent homes.
// The three layers stay separate: npm package, Core deployment (<dune home>/releases), project approval.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const h = require('./helpers');
const { compute } = require(path.join(h.PKG, 'lib', 'manifest'));

const sb = h.sandbox('lifecycle');
const guard = h.liveGuard();
test.after(() => sb.cleanup());
const out = path.join(sb.root, 'tarballs');

function variantPack(version, coreVersion) {
  const dir = h.variant((d) => {
    const p = path.join(d, 'package.json');
    const j = JSON.parse(fs.readFileSync(p, 'utf8'));
    j.version = version;
    fs.writeFileSync(p, JSON.stringify(j, null, 2));
    if (coreVersion) {
      const c = path.join(d, 'python', 'dune_hooks');
      for (const f of ['core.py', '__init__.py']) {
        const file = path.join(c, f);
        fs.writeFileSync(file, fs.readFileSync(file, 'utf8').replace(`'${h.VERSION}'`, `'${coreVersion}'`));
      }
    }
    fs.writeFileSync(path.join(d, 'MANIFEST.json'), JSON.stringify({ baseline: 'variant', files: compute(d) }, null, 2));
  });
  const packed = h.pack(dir, path.join(out, version));
  fs.rmSync(dir, { recursive: true, force: true });
  return packed;
}

const A = h.pack(h.PKG, path.join(out, 'a'));
const B = variantPack('0.3.0', null); // npm-only change
const C = variantPack('0.4.0-poc', '0.4.0-poc'); // simulated future Core inside the package
const proj = h.project(sb);
const dune = (args, opts) => h.shim(sb, 'dune', [...args, '--home', sb.dune], { cwd: proj.dir, ...opts });

function hookCommand() {
  const settings = JSON.parse(fs.readFileSync(path.join(sb.claude, 'settings.json'), 'utf8'));
  const hook = settings.hooks.Stop[0].hooks[0];
  return [hook.command, ...hook.args];
}
function runHook() {
  const [cmd, ...args] = hookCommand();
  const event = JSON.stringify({ hook_event_name: 'Stop', cwd: proj.dir, session_id: 's1', transcript_path: '' });
  const r = h.run(cmd, args, { input: event, cwd: proj.dir, env: sb.env });
  return { status: r.status, stdout: r.stdout.trim() };
}
const snapshot = () => h.treeHash(sb.dune, sb.claude, sb.codex);
const releases = () => fs.readdirSync(path.join(sb.dune, 'releases')).sort();
let baseline;

test('npm install -g: no Dune state is created and the shim runs', () => {
  const before = snapshot();
  h.installGlobal(sb, A.file);
  assert.equal(snapshot(), before, 'npm install must not create Dune home or agent settings');
  assert.equal(fs.existsSync(sb.dune), false);
  const r = h.shim(sb, 'dune', ['--version']);
  assert.equal(r.status, 0, r.stderr);
  assert.equal(r.stdout.trim(), h.VERSION);
  assert.equal(h.shim(sb, 'dune', ['rules']).status, 0);
  assert.equal(h.shim(sb, 'dune', ['diagnose', '--home', sb.dune, '--project', proj.dir]).status, 0);
});

test('shim forwards Unicode and spaced arguments and the exit code', () => {
  const r = h.shim(sb, 'dune', ['中文 x']);
  assert.equal(r.status, 2);
  assert.ok(r.stderr.includes('中文 x'));
  assert.equal(h.shim(sb, 'dune', ['diagnose', '--project', path.join(sb.root, 'nope 無')]).status, 1);
});

test('Core deployment and project approval are explicit, separate steps', () => {
  let r = dune(['install', '--agent', 'claude', '--global']);
  assert.equal(r.status, 0, r.stderr);
  assert.equal(releases().length, 1);
  const deployed = path.join(sb.dune, 'releases', releases()[0], 'core.py');
  const original = h.sha256(deployed);
  r = dune(['init', '--write'], { input: '' });
  assert.equal(r.status, 0, r.stderr);
  require('./contract')('deployed', () => assert.equal(h.sha256(deployed), original));
  // Non-interactive approval is refused through the shim too.
  r = dune(['approve', '--agent', 'claude'], { input: 'approve\n' });
  assert.notEqual(r.status, 0);
  assert.match(r.stderr, /Approval needs an interactive terminal/);
  assert.equal(JSON.parse(dune(['diagnose']).stdout).project.approved.claude, false);
  // Approval fixture: the pinned Core's own approve, as the project owner would, not Node.
  const core = path.join(sb.dune, 'releases', releases()[0], 'core.py');
  const sha = h.sha256(path.join(proj.dir, '.dune-hook.json'));
  r = h.run(h.PYTHON, ['-X', 'utf8', core, 'approve', '--home', sb.dune, '--agent', 'claude', '--project', proj.dir, '--adapter-sha', sha], { env: sb.env });
  assert.equal(r.status, 0, r.stderr);
  assert.equal(JSON.parse(dune(['diagnose']).stdout).project.approved.claude, true);
  const clean = runHook();
  assert.deepEqual(clean, { status: 0, stdout: '{}' });
  fs.appendFileSync(path.join(proj.dir, 'a.py'), '# a new comment\n');
  const blocked = runHook();
  assert.match(blocked.stdout, /block/);
  baseline = { state: snapshot(), blocked, release: releases()[0], coreHash: h.sha256(core) };
});

test('upgrade to a newer npm package leaves deployment, approval and hooks untouched', () => {
  h.installGlobal(sb, B.file);
  assert.equal(h.shim(sb, 'dune', ['--version']).stdout.trim(), h.VERSION);
  assert.equal(JSON.parse(h.shim(sb, 'dune-npm', ['info']).stdout).packageVersion, '0.3.0');
  assert.equal(snapshot(), baseline.state);
  assert.deepEqual(runHook(), baseline.blocked);
  const refused = dune(['update', '--agent', 'claude', '--global']);
  assert.equal(refused.status, 1);
  assert.match(refused.stderr, /Package, CLI or Core versions differ/);
  assert.equal(snapshot(), baseline.state, 'mixed version update must leave deployment unchanged');
});

test('upgrade to a package with a newer Core does not update any deployed Core', () => {
  h.installGlobal(sb, C.file);
  assert.equal(h.shim(sb, 'dune', ['--version']).stdout.trim(), '0.4.0-poc');
  assert.equal(snapshot(), baseline.state, 'package upgrade must not touch Dune home or agent settings');
  assert.deepEqual(releases(), [baseline.release]);
  assert.deepEqual(runHook(), baseline.blocked, 'the hash-pinned old Core keeps enforcing');
  const diag = JSON.parse(dune(['diagnose']).stdout);
  assert.equal(diag.agents.claude.updateAvailable, true);
  assert.equal(diag.agents.claude.coreHashValid, true);
  const check = dune(['update', '--check', '--agent', 'claude', '--global']);
  assert.equal(check.status, 0, check.stderr);
  assert.equal(snapshot(), baseline.state, 'update --check is read-only');
});

test('npm uninstall removes only the package; hooks and approvals keep working', () => {
  const r = h.npm(sb, ['uninstall', '-g', '--prefix', sb.prefix, '@gammahh/dune']);
  assert.equal(r.status, 0, r.stderr);
  assert.equal(fs.existsSync(h.installedRoot(sb)), false);
  assert.equal(fs.existsSync(path.join(sb.prefix, h.WIN ? 'dune.cmd' : 'bin/dune')), false);
  assert.equal(snapshot(), baseline.state);
  assert.deepEqual(runHook(), baseline.blocked);
});

test('explicit update after reinstall adds a release and never rewrites the old one', () => {
  h.installGlobal(sb, C.file);
  const oldCore = path.join(sb.dune, 'releases', baseline.release, 'core.py');
  const r = dune(['update', '--agent', 'claude', '--global']);
  assert.equal(r.status, 0, r.stderr);
  assert.equal(releases().length, 2);
  assert.equal(h.sha256(oldCore), baseline.coreHash);
  assert.ok(JSON.parse(r.stdout).rollback);
});

test('coexists with the pip-installed CLI: same Core, same rules, same deployment view', () => {
  h.installGlobal(sb, A.file);
  const venv = path.join(sb.root, 'venv 環境');
  const py = process.platform === 'win32' ? path.join(venv, 'Scripts', 'python.exe') : path.join(venv, 'bin', 'python');
  assert.equal(h.run(h.PYTHON, ['-m', 'venv', venv]).status, 0);
  const pip = h.run(py, ['-m', 'pip', 'install', '--disable-pip-version-check', '--quiet', h.REF], { env: sb.env });
  assert.equal(pip.status, 0, pip.stderr);
  const pipDune = path.join(venv, process.platform === 'win32' ? 'Scripts' : 'bin', process.platform === 'win32' ? 'dune.exe' : 'dune');
  const mine = h.shim(sb, 'dune', ['rules']);
  const theirs = h.run(pipDune, ['rules'], { env: sb.env });
  assert.equal(theirs.status, 0, theirs.stderr);
  assert.equal(mine.stdout, theirs.stdout, 'identical rules and Core SHA-256');
  assert.equal(h.shim(sb, 'dune', ['--version']).stdout, h.run(pipDune, ['--version'], { env: sb.env }).stdout);
  const view = (cmd, args) => {
    const r = cmd === 'npm' ? h.shim(sb, 'dune', args, { cwd: proj.dir }) :
      h.run(pipDune, args, { cwd: proj.dir, env: { ...sb.env, PYTHONIOENCODING: 'utf-8' } });
    assert.equal(r.status, 0, r.stderr);
    const report = JSON.parse(r.stdout);
    assert.deepEqual(Object.values(report.interpreterMatchesCli), [cmd === 'npm']);
    return report.agents;
  };
  assert.deepEqual(view('npm', ['diagnose', '--home', sb.dune]), view('pip', ['diagnose', '--home', sb.dune]));
});

test('the real user settings, Codex hooks and ~/.dune-hooks were never touched', () => {
  assert.equal(guard(), true);
});
