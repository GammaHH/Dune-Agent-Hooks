'use strict';
// Python 3.11+ discovery. Pure Node, no dependencies. Never installs anything.
const { spawnSync } = require('node:child_process');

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
  if (env.DUNE_PYTHON) return { explicit: true, list: [{ label: 'DUNE_PYTHON', command: env.DUNE_PYTHON, args: [] }] };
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
    const result = probe(candidate);
    if (result.ok && supported(result.version, min)) {
      return { python: { command: candidate.command, args: candidate.args, version: result.version.join('.'), executable: result.executable, label: candidate.label }, tried };
    }
    tried.push({ label: candidate.label, rejected: result.ok ? `Python ${result.version.join('.')} is older than ${min.join('.')}` : `not usable (${result.reason})` });
  }
  const need = `Python ${min.join('.')}+`;
  const lines = tried.map((t) => `  - ${t.label}: ${t.rejected}`).join('\n');
  const fix = explicit ? `DUNE_PYTHON is set, so no other interpreter was tried. Unset it or point it at ${need}.`
    : `Install ${need} or set DUNE_PYTHON to its full path.`;
  return { error: `dune: ${need} was not found.\n${lines}\n${fix}`, code: 127, tried };
}

module.exports = { discover, parse, supported, MIN, PROBE };
