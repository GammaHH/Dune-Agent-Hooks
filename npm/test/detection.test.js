'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { classify } = require('../scripts/detection');
test('mutation evidence requires a clean baseline and the intended assertion', () => {
  const event = { name: 'contract', pass: false, code: 'ERR_ASSERTION', kind: 'testCodeFailure' };
  const failure = { status: 1, stdout: JSON.stringify([event]) };
  const pass = { status: 0, stdout: JSON.stringify([{ name: 'contract', pass: true }]) };
  assert.equal(classify(pass, 'contract', true), 'PASS');
  assert.equal(classify(failure, 'contract', true), 'ERROR');
  assert.equal(classify(failure, 'contract', false), 'DETECTED');
  for (const change of [{signal:'SIGTERM'}, {error:'ENOENT'}, {status:null}, {status:2}, {stdout:'truncated'},
    ...[[], [event, event], [{...event, skip:true}], [{...event, name:'other'}],
      [{...event, code:'ENOENT'}], [{...event, kind:'hookFailed'}]].map(rows => ({stdout: JSON.stringify(rows)}))]) {
    assert.equal(classify({...failure, ...change}, 'contract', false), 'ERROR');
  }
});
