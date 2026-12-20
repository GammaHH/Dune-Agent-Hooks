'use strict';
const fs = require('node:fs');
const { AssertionError } = require('node:assert');

// A receipt is emitted only at the selected assertion, never by a suite-level exit handler.
module.exports = function contract(id, assertion) {
  if (process.env.DUNE_ASSERTION_ID !== id) return assertion();
  const receipt = process.env.DUNE_ASSERTION_RECEIPT;
  try {
    assertion();
  } catch (error) {
    if (error instanceof AssertionError) {
      fs.appendFileSync(receipt, id + ':failed\n');
      error.message = '[contract:' + id + '] ' + error.message;
    }
    throw error;
  }
  fs.appendFileSync(receipt, id + ':passed\n');
};
