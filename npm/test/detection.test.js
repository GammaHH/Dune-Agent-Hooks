'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { classify } = require('../scripts/detection');
test('mutation evidence requires a clean baseline and the intended assertion', () => {
  const event = { name: 'contract', message:'[contract:expected] failed', pass: false, code: 'ERR_ASSERTION', kind: 'testCodeFailure' };
  const failure = { receipt:'expected:failed', status: 1, stdout: JSON.stringify([event]) };
  const pass = { receipt:'expected:passed', status: 0, stdout: JSON.stringify([{ name: 'contract', pass: true }]) };
  assert.equal(classify(pass, 'contract', true, 'expected'), 'PASS');
  assert.equal(classify(failure, 'contract', true, 'expected'), 'ERROR');
  assert.equal(classify(failure, 'contract', false, 'expected'), 'DETECTED');
  for (const change of [{signal:'SIGTERM'}, {error:'ENOENT'}, {status:null}, {status:2}, {stdout:'truncated'},
    {receipt:''}, {receipt:'other:failed'}, ...[[{...event, message:'unrelated assertion in same test'}], [], [event, event], [{...event, skip:true}], [{...event, name:'other'}],
      [{...event, code:'ENOENT'}], [{...event, kind:'hookFailed'}]].map(rows => ({stdout: JSON.stringify(rows)}))]) {
    assert.equal(classify({...failure, ...change}, 'contract', false, 'expected'), 'ERROR');
  }
});
