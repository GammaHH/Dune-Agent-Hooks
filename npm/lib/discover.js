'use strict';
// Python 3.11+ discovery. Pure Node, no dependencies. Never installs anything.
const { spawnSync } = require('node:child_process');

const fs = require('node:fs');
const path = require('node:path');

function executable(file) {
  if (!path.isAbsolute(file) || (process.platform === 'win32' && !/^[a-z]:[\\/].*\.exe$/i.test(file))) return false;
  try {
    fs.accessSync(file, fs.constants.X_OK);
    return fs.statSync(file).isFile();
  } catch { return false; }
}

// Trust comes from the caller's PATH, never implicit current-directory lookup.
function projectRoot(cwd) {
  for (let dir = cwd; ; dir = path.dirname(dir)) {
    if (fs.existsSync(path.join(dir, '.git')) || fs.existsSync(path.join(dir, '.dune-hook.json'))) return dir;
    if (path.dirname(dir) === dir) return cwd;
  }
}
function outside(file, root) {
  const rel = path.relative(root, file);
  return path.isAbsolute(rel) || rel === '..' || rel.startsWith('..' + path.sep);
}
function resolveAuto(name, env) {
  const cwd = fs.realpathSync(process.cwd());
  const root = projectRoot(cwd);
  const key = Object.keys(env).find(k => process.platform === 'win32' ? k.toUpperCase() === 'PATH' : k === 'PATH');
  for (const dir of (env[key] || '').split(path.delimiter)) {
    if (!path.isAbsolute(dir)) continue;
    const file = path.join(dir, process.platform === 'win32' ? name + '.exe' : name);
    if (!executable(file) || !outside(file, root)) continue;
    try {
      const real = fs.realpathSync(file);
      if (outside(real, root) && outside(fs.realpathSync(path.dirname(file)), root)) return file;
    } catch { continue; }
  }
  return null;
}

const MIN = [3, 11];
const PROBE = 'import sys;print("%d.%d.%d|%s" % (sys.version_info[0],sys.version_info[1],sys.version_info[2],sys.executable))';

function parse(text) {
  const m = /^(\d+)\.(\d+)\.(\d+)\|(.*)$/m.exec(String(text || ''));
  return m ? { version: [Number(m[1]), Number(m[2]), Number(m[3])], executable: m[4].trim() } : null;
}

function supported(version, min = MIN) {
  return version[0] > min[0] || (version[0] === min[0] && version[1] >= min[1]);
}

function probeReal(candidate) {
  const r = spawnSync(candidate.command, [...candidate.args, '-c', PROBE], {
    // Python prints its own executable path. A legacy code page can reject that path.
    env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
    encoding: 'utf8', timeout: 15000, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  });
  if (r.error || r.status !== 0) return { ok: false, reason: r.error ? r.error.code || r.error.message : `exit ${r.status}` };
  const info = parse(r.stdout);
  return info ? { ok: true, ...info } : { ok: false, reason: 'unrecognised output' };
}

function candidates(env, platform) {
  if (Object.hasOwn(env, 'DUNE_PYTHON')) return { explicit: true, list: [{ label: 'DUNE_PYTHON', command: env.DUNE_PYTHON, args: [] }] };
  const list = [];
  if (platform === 'win32') {
    for (const v of ['-3.13', '-3.12', '-3.11', '-3']) list.push({ label: `py ${v}`, command: 'py', args: [v] });
    list.push({ label: 'python', command: 'python', args: [] }, { label: 'python3', command: 'python3', args: [] });
  } else {
    list.push({ label: 'python3', command: 'python3', args: [] }, { label: 'python', command: 'python', args: [] });
  }
  return { explicit: false, list };
}

// Returns { python, tried } or { error, code, tried }.
// DUNE_PYTHON is exact: when set it is the only candidate (no silent fallback).
function discover({ env = process.env, platform = process.platform, probe = probeReal, min = MIN } = {}) {
  const { explicit, list } = candidates(env, platform);
  const tried = [];
  for (const candidate of list) {
    const mock = probe !== probeReal;
    const command = mock || explicit ? candidate.command : resolveAuto(candidate.command, env);
    if (!mock && (!command || !executable(command))) {
      tried.push({ label: candidate.label, rejected: 'expected an absolute executable path' });
      continue;
    }
    const result = probe({ ...candidate, command });
    if (result.ok && supported(result.version, min)) {
      // Resolve py.exe selectors once. Direct executables retain their absolute invocation
      // path (including venv symlinks), even if the probe reports another sys.executable.
      const selected = candidate.args.length ? result.executable : command;
      if (!mock && candidate.args.length && (!executable(selected) ||
          !outside(fs.realpathSync(selected), projectRoot(fs.realpathSync(process.cwd()))))) continue;
      return { python: { command: selected, args: [], version: result.version.join('.'), executable: result.executable, label: candidate.label }, tried };
    }
    tried.push({ label: candidate.label, rejected: result.ok ? `Python ${result.version.join('.')} is older than ${min.join('.')}` : `not usable (${result.reason})` });
  }
  const need = `Python ${min.join('.')}+`;
  const lines = tried.map((t) => `  - ${t.label}: ${t.rejected}`).join('\n');
  const fix = explicit ? `DUNE_PYTHON is set, so no other interpreter was tried. Unset it or point it at ${need}.`
    : `Install ${need} or set DUNE_PYTHON to its full path.`;
  return { error: `dune: ${need} was not found.\n${lines}\n${fix}`, code: 127, tried };
}

module.exports = { discover, parse, supported, MIN, PROBE, executable, resolveAuto };
