'use strict';
// Investigates literal argument preservation per invocation method on Windows.
// A PROBE copy of the package replaces only python/dune_entry.py with a JSON echo of sys.argv[1:];
// bin/dune.js, lib/ and the npm-generated shims are the real, unmodified ones.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const h = require('../test/helpers');

if (!h.WIN) { console.error('Windows only'); process.exit(2); }
const sb = h.sandbox('shim');
const probe = h.variant((d) => fs.writeFileSync(path.join(d, 'python', 'dune_entry.py'), 'import json, sys\nprint(json.dumps(sys.argv[1:]))\n'));
const tgz = h.pack(probe, path.join(sb.root, 'out'));
h.installGlobal(sb, tgz.file);
const shimCmd = path.join(sb.prefix, 'dune.cmd');
const shimPs1 = path.join(sb.prefix, 'dune.ps1');
const shimSh = path.join(sb.prefix, 'dune');

const CASES = [
  'plain', 'a b', '  lead and trail  ', '中文 路徑', 'caf\u00e9 \u{1F600}', '100%', '%PATH%', '%%', '%1', '^', 'a^b', '^^', 'a&b', 'a&&b', 'a|b', '<x>', '(x)', '!x!', 'a;b', 'a,b', 'a=b',
  '"q"', 'say "hi"', 'say ""hi""', "it's", '`tick`', '$HOME', '$(x)', '', '--', '-x', '/c', 'C:\\dir\\', 'C:\\dir with space\\', 'C:\\dir with space\\"', 'back\\\\slash', '*', '?', '@x', '#x', '~',
];
const methods = {
  'node bin/dune.js (spawn, no shell)': (args) => h.run(process.execPath, [path.join(installed(), 'bin', 'dune.js'), ...args], { env: sb.env }),
  'dune.cmd via cmd.exe, args wrapped in "…"': (args) => cmd(args.map((a) => `"${a}"`).join(' ')),
  'dune.cmd via cmd.exe, args wrapped and " escaped as \\"': (args) => cmd(args.map((a) => `"${a.replace(/(\\*)"/g, '$1$1\\"').replace(/(\\+)$/, '$1$1')}"`).join(' ')),
  'dune.cmd via cmd.exe, args unquoted': (args) => cmd(args.join(' ')),
  'PowerShell 7 splat -> dune.cmd': (args) => ps(`& '${shimCmd}' @list`, args),
  'PowerShell 7 splat -> dune.ps1': (args) => ps(`& '${shimPs1}' @list`, args),
  'PowerShell 7 splat -> node bin/dune.js': (args) => ps(`& '${process.execPath}' '${path.join(installed(), 'bin', 'dune.js')}' @list`, args),
};
function installed() { return h.installedRoot(sb); }
function cmd(line) {
  return h.run('cmd.exe', ['/d', '/s', '/c', `""${shimCmd}" ${line}"`], { env: sb.env, windowsVerbatimArguments: true });
}
function ps(body, args) {
  const f = path.join(sb.root, 'args.json');
  fs.writeFileSync(f, JSON.stringify(args));
  // @(...) keeps a single-element or empty list an array. ConvertFrom-Json on PS 7 unwraps, so force it.
  const script = `$list = @(Get-Content -Raw -Encoding utf8 '${f}' | ConvertFrom-Json); ${body}`;
  return h.run('pwsh', ['-NoProfile', '-NonInteractive', '-Command', script], { env: sb.env });
}
function decode(r) { try { return JSON.parse(r.stdout.trim()); } catch { return null; } }

const results = {};
for (const [name, fn] of Object.entries(methods)) {
  results[name] = CASES.map((arg) => {
    const r = fn([arg]);
    const got = decode(r);
    const ok = Array.isArray(got) && got.length === 1 && got[0] === arg;
    return { arg, ok, got: got === null ? `<<no JSON; exit ${r.status}; ${(r.stderr || r.stdout).trim().split(/\r?\n/)[0]}>>` : got };
  });
}
// Paths with shell metacharacters, through the REAL package (separate install) with --project.
const real = h.sandbox('shim-real');
h.installGlobal(real, h.pack(h.PKG, path.join(real.root, 'out')).file);
const pathResults = [];
for (const name of ['p&q', 'p^q', 'p%x%q', 'p(1) !', "p'q", 'p,q;r=s', '中 文 &']) {
  const proj = h.project(real, name);
  const expected = fs.realpathSync(proj.dir);
  const viaNode = h.run(process.execPath, [path.join(h.installedRoot(real), 'bin', 'dune.js'), 'diagnose', '--home', real.dune, '--project', proj.dir], { env: real.env });
  const viaPs = (() => { const f = path.join(real.root, 'a.json'); fs.writeFileSync(f, JSON.stringify(['diagnose', '--home', real.dune, '--project', proj.dir]));
    return h.run('pwsh', ['-NoProfile', '-Command', `$l = @(Get-Content -Raw -Encoding utf8 '${f}' | ConvertFrom-Json); & '${path.join(real.prefix, 'dune.ps1')}' @l`], { env: real.env }); })();
  const viaCmd = h.run('cmd.exe', ['/d', '/s', '/c', `""${path.join(real.prefix, 'dune.cmd')}" diagnose --home "${real.dune}" --project "${proj.dir}""`], { env: real.env, windowsVerbatimArguments: true });
  const root = (r) => { try { return JSON.parse(r.stdout).project.root === expected; } catch { return false; } };
  pathResults.push({ name, node: root(viaNode), powershellPs1: root(viaPs), cmdQuoted: root(viaCmd) });
}
fs.writeFileSync(path.join(process.env.DUNE_MATRIX_OUT || require('node:os').tmpdir(), 'windows-args.json'), JSON.stringify({ node: process.version, os: os.release(), cases: CASES, results, pathResults }, null, 2));
const lines = ['| Method | Preserved | Failed arguments |', '| --- | --- | --- |'];
for (const [name, rows] of Object.entries(results)) {
  const bad = rows.filter((r) => !r.ok);
  lines.push(`| ${name} | ${rows.length - bad.length}/${rows.length} | ${bad.map((b) => '`' + JSON.stringify(b.arg) + '`').join(' ') || '-'} |`);
}
lines.push('', '| Project path | node bin/dune.js | dune.ps1 from PowerShell | dune.cmd, quoted, cmd.exe |', '| --- | --- | --- | --- |');
for (const p of pathResults) lines.push(`| \`${p.name}\` | ${p.node} | ${p.powershellPs1} | ${p.cmdQuoted} |`);
console.log(lines.join('\n'));
sb.cleanup(); real.cleanup(); fs.rmSync(probe, { recursive: true, force: true });
