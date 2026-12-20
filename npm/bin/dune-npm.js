#!/usr/bin/env node
'use strict';
// Distribution diagnostics only. Read-only: touches no Dune home, agent settings or project.
const path = require('node:path');
const fs = require('node:fs');
const { discover } = require('../lib/discover');
const { verify } = require('../lib/manifest');

const root = path.join(__dirname, '..');
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
const manifest = JSON.parse(fs.readFileSync(path.join(root, 'MANIFEST.json'), 'utf8'));
const cmd = process.argv[2] || 'info';
if (cmd === 'info') {
  const found = discover();
  console.log(JSON.stringify({
    package: pkg.name, packageVersion: pkg.version, baseline: manifest.baseline,
    bundle: fs.existsSync(path.join(root, 'BUNDLE.json')) ? JSON.parse(fs.readFileSync(path.join(root, 'BUNDLE.json'), 'utf8')) : null, installedAt: root,
    node: process.version, python: found.python || null, pythonError: found.error || null,
  }, null, 2));
  process.exit(found.error ? 1 : 0);
} else if (cmd === 'verify') {
  const problems = verify(root);
  console.log(JSON.stringify({ ok: !problems.length, status: problems.length ? 'REJECTED' : 'LOCAL_INTEGRITY', files: Object.keys(manifest.files).length, problems }, null, 2));
  process.exit(problems.length ? 1 : 0);
} else {
  process.stderr.write('usage: dune-npm [info|verify]\n');
  process.exit(2);
}
