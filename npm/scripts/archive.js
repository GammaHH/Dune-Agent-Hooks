'use strict';
// The npm pack profile is intentionally narrower than general-purpose tar.
const fs = require('node:fs');
const path = require('node:path');
const { gunzipSync } = require('node:zlib');
const MiB = 1024 * 1024;
const limits = { compressed: 2 * MiB, expanded: 8 * MiB, member: MiB, count: 64 };
function requireValid(ok, reason) { if (!ok) throw new Error(reason); }

function readMembers(target) {
  const files = new Map();
  const names = new Set();
  let total = 0;
  function add(key, bytes) {
    requireValid(/^[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*\.[A-Za-z0-9]+$/.test(key), 'invalid member name');
    requireValid(!names.has(key.toLowerCase()), 'duplicate member');
    names.add(key.toLowerCase());
    total += bytes.length;
    requireValid(files.size < limits.count && total <= limits.expanded && bytes.length <= limits.member, 'member limit');
    files.set(key, bytes);
  }
  function walk(dir, prefix = '') {
    for (const entry of fs.readdirSync(dir, {withFileTypes: true})) {
      const name = prefix + entry.name;
      const full = path.join(dir, entry.name);
      const st = fs.lstatSync(full);
      if (st.isDirectory()) {
        requireValid(['bin', 'lib', 'python', 'python/dune_hooks'].includes(name), 'unexpected directory');
        walk(full, name + '/');
      } else {
        requireValid(st.isFile() && st.nlink === 1 && st.size <= limits.member, 'invalid local file');
        add(name, fs.readFileSync(full));
      }
    }
  }
  const stat = fs.lstatSync(target);
  if (stat.isDirectory()) { walk(target); return files; }
  requireValid(stat.isFile() && stat.size <= limits.compressed, 'compressed limit or invalid file');
  const tar = gunzipSync(fs.readFileSync(target), {maxOutputLength: limits.expanded});
  requireValid(tar.length % 512 === 0, 'partial block');
  let i = 0;
  while (i + 512 <= tar.length) {
    const header = tar.subarray(i, i + 512);
    if (!header.some(Boolean)) {
      requireValid(i + 1024 <= tar.length && !tar.subarray(i).some(Boolean), 'invalid trailer');
      return files;
    }
    const octal = (start, length) => {
      const field = header.toString('latin1', start, start + length);
      requireValid(/^[0-7]+[ \0]*$/.test(field), 'invalid octal');
      return parseInt(field, 8);
    };
    const sum = header.reduce((s, b, k) => s + (k >= 148 && k < 156 ? 32 : b), 0);
    requireValid(sum === octal(148, 8), 'checksum');
    requireValid(header[156] === 48 && !header.subarray(157, 257).some(Boolean), 'unsupported type');
    requireValid(header.toString('latin1', 257, 265) === 'ustar\x0000' &&
      !header.subarray(345).some(Boolean), 'unsupported header');
    const end = header.indexOf(0);
    requireValid(end > 0 && end < 100 && !header.subarray(end, 100).some(Boolean), 'ambiguous name');
    const raw = header.toString('latin1', 0, end);
    requireValid(raw.startsWith('package/'), 'unexpected root');
    const name = raw.slice(8);
    const mode = octal(100, 8);
    requireValid(mode === 0o644, 'unexpected permissions');
    const size = octal(124, 12);
    i += 512;
    const next = i + Math.ceil(size / 512) * 512;
    requireValid(next <= tar.length && !tar.subarray(i + size, next).some(Boolean), 'invalid data padding');
    add(name, tar.subarray(i, i + size));
    i = next;
  }
  throw new Error('missing trailer');
}
module.exports = { readMembers, limits };
