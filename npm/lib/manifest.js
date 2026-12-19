'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');

const ROOTS = ['bin', 'lib', 'python'];
const ROOT_FILES = ['BUNDLE.json']; // present only in bundles built from a recorded source revision

function walk(dir, base, out) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => (a.name < b.name ? -1 : 1))) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) { if (entry.name !== '__pycache__') walk(full, base, out); }
    else if (!entry.name.endsWith('.pyc')) out.push(path.relative(base, full).split(path.sep).join('/'));
  }
  return out;
}

function sha256(file) { return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex'); }

function compute(root) {
  const files = {};
  for (const r of ROOTS) for (const rel of walk(path.join(root, r), root, [])) files[rel] = sha256(path.join(root, rel));
  for (const rel of ROOT_FILES) if (fs.existsSync(path.join(root, rel))) files[rel] = sha256(path.join(root, rel));
  return files;
}

// Compares the shipped MANIFEST.json with the files on disk (extra, missing and changed files).
function verify(root) {
  const expected = JSON.parse(fs.readFileSync(path.join(root, 'MANIFEST.json'), 'utf8')).files;
  const actual = compute(root);
  const problems = [];
  for (const f of Object.keys(expected)) {
    if (!(f in actual)) problems.push(`missing: ${f}`);
    else if (actual[f] !== expected[f]) problems.push(`changed: ${f}`);
  }
  for (const f of Object.keys(actual)) if (!(f in expected)) problems.push(`unexpected: ${f}`);
  return problems;
}

module.exports = { compute, verify };
