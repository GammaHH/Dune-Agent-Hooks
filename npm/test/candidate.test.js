'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const h = require('./helpers');

test('installed candidate: lifecycle, Schema 1 and Schema 2 are read-only', (t) => {
  const sb = h.sandbox('candidate');
  t.after(() => sb.cleanup());
  h.installGlobal(sb, process.env.DUNE_TARBALL);
  const root = h.installedRoot(sb);
  const info = JSON.parse(h.shim(sb, 'dune-npm', ['info']).stdout);
  assert.equal(info.bundle.source.revision, process.env.DUNE_REVISION);
  assert.equal(h.shim(sb, 'dune-npm', ['verify']).status, 0);
  const p = h.project(sb);
  function head() {
    const r = h.run('git', ['-C', p.dir, 'rev-parse', 'HEAD']);
    assert.equal(r.status, 0, r.stderr);
    return r.stdout.trim();
  }
  const base = head();
  const name = 'restrictedDelays';
  const config = { base };
  const weak = { base, exclude: ['legacy/*'] };
  function commit(value) {
    const rules = { comments: { base } };
    if (value) rules[name] = value;
    fs.writeFileSync(path.join(p.dir, '.dune-hook.json'), JSON.stringify({ schemaVersion: 1, rules }));
    p.git('add', '.'); p.git('commit', '-qm', 'fixture');
    return head();
  }
  const old = commit(weak);
  const strong = commit(config);
  const state = () => h.treeHash(p.dir, sb.dune, sb.claude, sb.codex);
  function policy(args, reject) {
    const before = state();
    const r = h.shim(sb, 'dune', ['policy', ...args, '--project', p.dir, '--home', sb.dune]);
    assert.equal(state(), before, args.join(' '));
    assert.equal(r.status, reject ? 1 : 0, r.stderr + r.stdout);
    if (reject) { assert.match(r.stderr, reject); return; }
    const data = JSON.parse(r.stdout);
    if (args[0] !== 'discover') assert.equal(data.approvalGranted, false);
    if (args[0] !== 'review') assert.equal(data.writes, 'none');
    return data;
  }
  const meta = h.run(h.PYTHON, ['-B', '-c', 'import json,sys;sys.path.insert(0,sys.argv[1]);from dune_hooks import proposals as p;print(json.dumps([p.LANGUAGES,p.BEHAVIOR]))', path.join(root, 'python')], { env: sb.env });
  assert.equal(meta.status, 0, meta.stderr);
  const [LANG, BEHAVIOR] = JSON.parse(meta.stdout);
  function review(action, value, revision, reasons) {
    const live = policy(['discover']);
    const proposal = {
      schemaVersion: revision ? 2 : 1, action, rule: name,
      originalRequirement: 'Review delays', objective: 'Retain policy history',
      analyzer: 'builtin', ruleContract: live.capabilities[name].contract, language: LANG[name],
      include: ['*'], exclude: value?.exclude || [], approvedBaseline: base, behavior: BEHAVIOR[name],
      proposedConfiguration: value, previousPolicy: live.policy, proposedPolicy: structuredClone(live.policy),
      compatibility: 'Needs reapproval', positiveExamples: [{ source: 'import time\ntime.sleep(1)', expected: 'violation' }],
      negativeControls: [{ mutation: 'ignore history', expectedFailure: 'history mismatch' }],
      limitations: ['History only'], requiredApproval: true, project: live.project,
      adapterDigest: live.adapterDigest, capabilitiesDigest: live.capabilitiesDigest,
      changeReasons: Object.fromEntries(reasons.map(k => [k, 'Explicit lifecycle fixture change'])),
    };
    if (revision) proposal.history = { commit: revision };
    if (value) proposal.proposedPolicy.rules[name] = value;
    else delete proposal.proposedPolicy.rules[name];
    const file = path.join(sb.root, 'review.json');
    function check(changes, reject) {
      fs.writeFileSync(file, JSON.stringify({ ...proposal, ...changes }));
      return policy(['review', '--proposal', file], reject);
    }
    const result = check({});
    assert.equal(result.contractValid, true);
    assert.equal(result.configurationApplied, false);
    check({ adapterDigest: '0'.repeat(64) }, /Stale proposal/);
    if (revision) check({ history: { commit: revision.slice(0, 7) } }, /history.commit/);
  }
  policy(['inspect']); policy(['compat']);
  assert.equal(policy(['history']).entries[0].commit, strong);
  policy(['compare', '--from', old]);
  policy(['rollback', '--rule', name, '--from', old]);
  review('disable', null, strong, ['disable']);
  review('rollback', weak, old, ['rollback', 'exclude']);
  commit(null);
  review('restore', config, strong, ['restore']);
  review('add', config, null, []);
  assert.equal(fs.existsSync(sb.dune), false);
});
