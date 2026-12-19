#!/usr/bin/env node
'use strict';
// Thin launcher: finds Python 3.11+, runs the bundled, unmodified Dune Python CLI and forwards
// arguments, stdio and the exit code. It holds no Dune logic and writes nothing.
const path = require('node:path');
const os = require('node:os');
const { spawnSync } = require('node:child_process');
const { discover } = require('../lib/discover');

const found = discover();
if (found.error) {
  process.stderr.write(found.error + '\n');
  process.exit(found.code);
}
const entry = path.join(__dirname, '..', 'python', 'dune_entry.py');
const { command, args } = found.python;
const result = spawnSync(command, [...args, '-X', 'utf8', '-B', entry, ...process.argv.slice(2)], { stdio: 'inherit' });
if (result.error) {
  process.stderr.write(`dune: could not start ${command}: ${result.error.message}\n`);
  process.exit(127);
}
if (result.signal) process.exit(128 + (os.constants.signals[result.signal] || 1));
process.exit(result.status);
