'use strict';
// Windows: separates launcher behaviour from the cmd.exe / PowerShell / npm-shim layers.
// Runs scripts/shim-matrix.js (probe copy of the package whose Python entry echoes argv as JSON).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const h = require('./helpers');

test('literal argument preservation per invocation method (Windows)', { skip: !h.WIN && 'Windows-only shims' }, () => {
  const r = h.node([path.join(__dirname, '..', 'scripts', 'shim-matrix.js')]);
  assert.equal(r.status, 0, r.stderr);
  const data = JSON.parse(fs.readFileSync(path.join(process.env.DUNE_MATRIX_OUT || require('node:os').tmpdir(), 'windows-args.json'), 'utf8'));
  const bad = (name) => data.results[name].filter((x) => !x.ok).map((x) => x.arg);
  // Launcher: every argument is preserved when no shell is involved.
  assert.deepEqual(bad('node bin/dune.js (spawn, no shell)'), []);
  // PowerShell's own tilde expansion is the only loss on the supported PowerShell routes.
  assert.deepEqual(bad('PowerShell 7 splat -> dune.ps1'), ['~']);
  assert.deepEqual(bad('PowerShell 7 splat -> node bin/dune.js'), ['~']);
  // cmd.exe expands %VAR% on a command line; nothing escapes that for cmd /c.
  assert.deepEqual(bad('dune.cmd via cmd.exe, args wrapped and " escaped as \\"'), ['%PATH%']);
  // These routes are NOT literal-safe: documenting them as unsupported must stay true.
  const unsafe = bad('PowerShell 7 splat -> dune.cmd');
  for (const a of ['^', 'a&b', 'a|b', '<x>', '"q"']) assert.ok(unsafe.includes(a), a);
  assert.ok(bad('dune.cmd via cmd.exe, args unquoted').includes('a b'));
  // Paths containing shell metacharacters work on every supported route.
  for (const row of data.pathResults) assert.deepEqual([row.node, row.powershellPs1, row.cmdQuoted], [true, true, true], row.name);
});
