#!/usr/bin/env node
'use strict';
// Thin launcher: finds Python 3.11+, runs the bundled, unmodified Dune Python CLI and forwards
// arguments, stdio and the exit code. It holds no Dune logic and writes nothing.
const path = require('node:path');
const os = require('node:os');
const { spawn } = require('node:child_process');
const { discover } = require('../lib/discover');

const found = discover();
if (found.error) {
  process.stderr.write(found.error + '\n');
  process.exit(found.code);
}
const entry = path.join(__dirname, '..', 'python', 'dune_entry.py');
const { command, args } = found.python;
const result = spawn(command, [...args, '-X', 'utf8', '-B', entry, ...process.argv.slice(2)], { stdio: 'inherit' });
// Only the direct child is managed. Windows Ctrl+C goes to the shared console.
let interrupted;
const signals = process.platform === 'win32' ? ['SIGINT'] : ['SIGINT', 'SIGTERM', 'SIGHUP'];
function cancel(signal) {
  interrupted ||= signal;
  if (process.platform !== 'win32') result.kill(signal);
}
for (const signal of signals) process.on(signal, cancel);
result.once('error', error => {
  process.stderr.write('dune: Python process error: ' + error.message + '\n');
  process.exitCode = 127;
});
result.once('close', (status, signal) => {
  for (const name of signals) process.off(name, cancel);
  if (process.exitCode === 127) return;
  const reason = interrupted || signal;
  if (reason) process.exit(128 + (os.constants.signals[reason] || 1));
  process.exit(status);
});
