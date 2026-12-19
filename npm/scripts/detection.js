'use strict';
// Each run selects just the named regression and its fixture dependencies.
const path = require('node:path');
const { spawnSync } = require('node:child_process');

function classify(run, target, baseline, id) {
  if (run.error || run.signal || run.status !== (baseline ? 0 : 1)) return 'ERROR';
  let events;
  try { events = JSON.parse(run.stdout); } catch { return 'ERROR'; }
  if (!Array.isArray(events) || events.some(e => !e || e.skip || e.todo)) return 'ERROR';
  const hits = events.filter(e => e.name === target);
  const failures = events.filter(e => !e.pass);
  if (!id || run.receipt !== id + (baseline ? ':passed' : ':failed') || hits.length !== 1) return 'ERROR';
  if (baseline) return failures.length === 0 ? 'PASS' : 'ERROR';
  return failures.length === 1 && hits[0] === failures[0] &&
    hits[0].message?.startsWith('[contract:' + id + '] ') && hits[0].code === 'ERR_ASSERTION' && hits[0].kind === 'testCodeFailure' ? 'DETECTED' : 'ERROR';
}

function check(suite, target, env, baseline, id) {
  const fs = require('node:fs');
  const dir = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'contract-'));
  const receipt = path.join(dir, 'receipt');
  env = {...env, DUNE_ASSERTION_ID:id, DUNE_ASSERTION_RECEIPT:receipt};
  const names = [target];
  if (suite === 'bundle') names.push('bundler builds both revisions; tarballs are deterministic');
  if (suite === 'lifecycle') names.push('npm install -g: no Dune state is created and the shim runs');
  const pattern = names.map(s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
  const run = spawnSync(process.execPath, ['--test', '--test-reporter', require('node:url').pathToFileURL(path.join(__dirname, 'events.js')).href,
    '--test-name-pattern', '^(?:' + pattern + ')$', path.join(__dirname, '../test', suite + '.test.js')],
  { env, encoding: 'utf8', timeout: 180000 });
  run.receipt = fs.existsSync(receipt) ? fs.readFileSync(receipt, 'utf8').trim() : '';
  fs.rmSync(dir, {recursive:true,force:true});
  const result = classify(run, target, baseline, id);
  if (result === 'ERROR') console.error({ target, baseline, ...run, output: undefined });
  return result;
}
module.exports = { classify, check };
