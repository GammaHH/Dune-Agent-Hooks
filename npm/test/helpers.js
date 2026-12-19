'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');

const LAB = path.join(__dirname, '..');
const PKG = process.env.DUNE_PKG_ROOT || LAB; // negative controls point this at a mutated copy
const REF = process.env.DUNE_REF_ROOT || path.join(LAB, 'ref'); // checkout/archive of the Dune revision the package was built from
const VERSION = JSON.parse(fs.readFileSync(path.join(PKG, 'package.json'), 'utf8')).version;
const BASELINE = JSON.parse(fs.readFileSync(path.join(PKG, 'MANIFEST.json'), 'utf8')).baseline;
const WIN = process.platform === 'win32';
const NPM_CLI = [path.join(path.dirname(process.execPath), 'node_modules', 'npm', 'bin', 'npm-cli.js'),
  path.join(path.dirname(process.execPath), '..', 'lib', 'node_modules', 'npm', 'bin', 'npm-cli.js')].find((p) => fs.existsSync(p));

const PYTHON = WIN ? 'python' : 'python3';

function sha256(file) { return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex'); }

// A sandbox with its own HOME, agent homes, Dune home, npm cache and prefix. Paths deliberately
// contain a space and non-ASCII characters.
function sandbox(label = 'sb') {
  const root = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), `dune npm ${label} 中文 `));
  const dirs = { root, home: path.join(root, 'user home'), dune: path.join(root, 'dune home'), claude: path.join(root, 'user home', '.claude'),
    codex: path.join(root, 'user home', '.codex'), prefix: path.join(root, 'npm prefix 前綴'), cache: path.join(root, 'npm cache') };
  for (const d of [dirs.home, dirs.claude, dirs.codex, dirs.prefix, dirs.cache]) fs.mkdirSync(d, { recursive: true });
  const env = { ...process.env, HOME: dirs.home, USERPROFILE: dirs.home, CLAUDE_CONFIG_DIR: dirs.claude, CODEX_HOME: dirs.codex,
    npm_config_cache: dirs.cache, npm_config_userconfig: path.join(root, 'npmrc'), npm_config_globalconfig: path.join(root, 'gnpmrc'),
    npm_config_update_notifier: 'false', npm_config_audit: 'false', npm_config_fund: 'false' };
  delete env.DUNE_PYTHON;
  delete env.PYTHONDONTWRITEBYTECODE; // bytecode behaviour must come from the launcher's -B, not the environment
  return { ...dirs, env, cleanup() { fs.rmSync(root, { recursive: true, force: true }); } };
}

function run(command, args, options = {}) {
  const r = spawnSync(command, args, { encoding: 'utf8', windowsHide: true, ...options });
  return { status: r.status, signal: r.signal, stdout: r.stdout || '', stderr: r.stderr || '', error: r.error };
}

function node(args, options) { return run(process.execPath, args, options); }
function npm(sb, args, options = {}) { return node([NPM_CLI, ...args], { env: sb.env, ...options }); }

function launcher(args, options = {}) { return node([path.join(PKG, 'bin', 'dune.js'), ...args], options); }

// Runs an installed shim the way a user shell would (npm's .cmd needs its own cmd.exe child on Windows).
function shim(sb, name, args, options = {}) {
  if (!WIN) return run(path.join(sb.prefix, 'bin', name), args, { env: sb.env, ...options });
  const quoted = args.map((a) => `"${a}"`).join(' ');
  return run('cmd.exe', ['/d', '/s', '/c', `""${path.join(sb.prefix, name + '.cmd')}" ${quoted}"`],
    { env: sb.env, windowsVerbatimArguments: true, ...options });
}

function pack(dir, outDir) {
  fs.mkdirSync(outDir, { recursive: true });
  const r = node([NPM_CLI, 'pack', dir, '--json', '--pack-destination', outDir], { env: { ...process.env, npm_config_update_notifier: 'false' } });
  if (r.status !== 0) throw new Error('npm pack failed: ' + r.stderr);
  const info = JSON.parse(r.stdout)[0];
  return { ...info, file: path.join(outDir, info.filename) };
}

function installGlobal(sb, tarball) {
  const r = npm(sb, ['install', '-g', '--prefix', sb.prefix, tarball]);
  if (r.status !== 0) throw new Error('npm install failed: ' + r.stderr);
  return r;
}

function installedRoot(sb) {
  return WIN ? path.join(sb.prefix, 'node_modules', '@gammahh', 'dune') : path.join(sb.prefix, 'lib', 'node_modules', '@gammahh', 'dune');
}

// Copy of the package with an arbitrary edit (for upgrade variants and negative controls).
function variant(edit) {
  const copy = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), 'dune-variant-'));
  for (const f of ['bin', 'lib', 'python', 'package.json', 'MANIFEST.json']) fs.cpSync(path.join(PKG, f), path.join(copy, f), { recursive: true, filter: (s) => !s.includes('__pycache__') });
  edit(copy);
  return copy;
}

// Hash of every file under dirs (live-settings and deployed-state guards).
function treeHash(...dirs) {
  const h = crypto.createHash('sha256');
  const walk = (p) => {
    if (!fs.existsSync(p)) { h.update('absent:' + p); return; }
    const st = fs.statSync(p);
    if (st.isDirectory()) for (const n of fs.readdirSync(p).sort()) walk(path.join(p, n));
    else { h.update(p); h.update(fs.readFileSync(p)); }
  };
  dirs.forEach(walk);
  return h.digest('hex');
}

function liveGuard() {
  const files = [path.join(os.homedir(), '.claude', 'settings.json'), path.join(os.homedir(), '.codex', 'hooks.json'),
    path.join(os.homedir(), '.codex', 'config.toml'), path.join(os.homedir(), '.dune-hooks')];
  const before = treeHash(...files);
  return () => treeHash(...files) === before;
}

// Synthetic governed project: git repo with one Python file and a Dune adapter.
function project(sb, name = 'proj 專案 with space') {
  const dir = path.join(sb.root, name);
  fs.mkdirSync(dir, { recursive: true });
  const git = (...a) => { const r = run('git', ['-c', 'core.autocrlf=false', '-c', 'user.email=t@example.invalid', '-c', 'user.name=t', ...a], { cwd: dir }); if (r.status) throw new Error(r.stderr); };
  git('init', '-q');
  fs.writeFileSync(path.join(dir, 'a.py'), 'x = 1\n');
  git('add', '.'); git('commit', '-qm', 'init');
  return { dir, git };
}

// tar on PATH may be GNU tar (reads "C:\\x" as host:path) or bsdtar (no --force-local).
function extractTgz(tgz, to) {
  fs.mkdirSync(to, { recursive: true });
  const tar = WIN ? path.join(process.env.SystemRoot, 'System32', 'tar.exe') : 'tar';
  const r = spawnSync(tar, ['-xzf', '-'], { cwd: to, input: fs.readFileSync(tgz), encoding: 'utf8' });
  if (r.status !== 0) throw new Error('extract failed: ' + (r.error || r.stderr));
  return true;
}

module.exports = { REF, VERSION, BASELINE, extractTgz, PYTHON, LAB, PKG, WIN, NPM_CLI, sandbox, run, node, npm, launcher, shim, pack, installGlobal, installedRoot, variant, treeHash, liveGuard, project, sha256 };
