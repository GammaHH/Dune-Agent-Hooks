'use strict';
// Verifies a bundle (directory or .tgz). LOCAL checks need nothing else. PROVENANCE checks need
// --source <official checkout>: they re-read the recorded revision's git blobs and compare bytes.
// A self-contained manifest can only prove the files are internally consistent; it cannot prove
// who built them. Only the --source comparison (or a signature, not implemented) addresses that.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');

const sha256 = (b) => crypto.createHash('sha256').update(b).digest('hex');
const FORBIDDEN = /(^|\/)(\.local|\.dune-evidence|\.claude|\.codex|__pycache__|ref|tmp|test)(\/|$)|settings(\.local)?\.json$|hooks\.json$|\.env$|\.pyc$/i;

function listFiles(dir) {
  const out = [];
  (function walk(d) { for (const e of fs.readdirSync(d, { withFileTypes: true })) { const f = path.join(d, e.name); e.isDirectory() ? walk(f) : out.push(path.relative(dir, f).split(path.sep).join('/')); } })(dir);
  return out.sort();
}

function verifyBundle(target, { source } = {}) {
  let dir = target, temp = null;
  if (fs.statSync(target).isFile()) {
    temp = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), 'dune-verify-'));
    // Pass bytes and a native cwd so tar never decodes Windows paths through the active code page.
    const tar = process.platform === 'win32' ? path.join(process.env.SystemRoot, 'System32', 'tar.exe') : 'tar';
    const r = spawnSync(tar, ['-xzf', '-'], { cwd: temp, input: fs.readFileSync(target), encoding: 'utf8' });
    if (r.status !== 0) {
      fs.rmSync(temp, { recursive: true, force: true });
      return { local: { ok: false, problems: ['cannot extract tarball: ' + (r.error || r.stderr)] }, provenance: null };
    }
    dir = path.join(temp, 'package');
  }
  try {
    const problems = [];
    const manifest = JSON.parse(fs.readFileSync(path.join(dir, 'MANIFEST.json'), 'utf8'));
    const bundle = fs.existsSync(path.join(dir, 'BUNDLE.json')) ? JSON.parse(fs.readFileSync(path.join(dir, 'BUNDLE.json'), 'utf8')) : null;
    const files = listFiles(dir);
    const unmanifested = new Set(['MANIFEST.json', 'package.json', 'README.md']);
    // Coverage: every shipped file is either hashed in the manifest or one of three named metadata files.
    for (const f of files) if (!(f in manifest.files) && !unmanifested.has(f)) problems.push(`not covered by manifest: ${f}`);
    for (const [f, h] of Object.entries(manifest.files)) {
      if (!fs.existsSync(path.join(dir, f))) problems.push(`missing: ${f}`);
      else if (sha256(fs.readFileSync(path.join(dir, f))) !== h) problems.push(`changed: ${f}`);
    }
    for (const f of files) if (FORBIDDEN.test(f)) problems.push(`forbidden path shipped: ${f}`);
    for (const f of files.filter((x) => /^(bin|lib)\//.test(x) || x === 'python/dune_entry.py')) if (fs.readFileSync(path.join(dir, f)).includes(13)) problems.push(`CR in launcher file (npm rewrites it on install): ${f}`);
    if (bundle) {
      for (const [f, rec] of Object.entries(bundle.sourceFiles)) {
        if (!fs.existsSync(path.join(dir, f))) problems.push(`BUNDLE.json lists missing file: ${f}`);
        else if (sha256(fs.readFileSync(path.join(dir, f))) !== rec.sha256) problems.push(`BUNDLE.json hash differs: ${f}`);
      }
      for (const f of files.filter((x) => x.startsWith('python/dune_hooks/'))) if (!(f in bundle.sourceFiles)) problems.push(`python file not recorded in BUNDLE.json: ${f}`);
      if (manifest.baseline !== bundle.source.revision) problems.push('MANIFEST baseline differs from BUNDLE source revision');
    }
    const result = { local: { ok: !problems.length, files: files.length, problems }, provenance: null };
    if (source && bundle) {
      const pp = [];
      const git = (...a) => spawnSync('git', ['-C', source, ...a]);
      const rev = bundle.source.revision;
      if (git('rev-parse', '--verify', `${rev}^{commit}`).stdout.toString().trim() !== rev) pp.push('revision not found in source repository');
      else {
        if (git('rev-parse', `${rev}^{tree}`).stdout.toString().trim() !== bundle.source.tree) pp.push('recorded tree differs from the revision');
        for (const [f, rec] of Object.entries(bundle.sourceFiles)) {
          const blob = git('cat-file', 'blob', `${rev}:src/dune_hooks/${f.split('/').pop()}`);
          if (blob.status !== 0) pp.push(`not in revision: ${f}`);
          else if (!fs.existsSync(path.join(dir, f))) pp.push(`missing from bundle: ${f}`);
          else if (sha256(blob.stdout) !== sha256(fs.readFileSync(path.join(dir, f)))) pp.push(`bytes differ from revision: ${f}`);
        }
        const tree = git('ls-tree', '-r', '--name-only', rev, 'src/dune_hooks').stdout.toString().split('\n').filter(Boolean);
        for (const t of tree) if (!(`python/dune_hooks/${t.split('/').pop()}` in bundle.sourceFiles)) pp.push(`revision file absent from bundle: ${t}`);
      }
      result.provenance = { ok: !pp.length, revision: rev, problems: pp };
    }
    return result;
  } finally { if (temp) fs.rmSync(temp, { recursive: true, force: true }); }
}

module.exports = { verifyBundle };
if (require.main === module) {
  const i = process.argv.indexOf('--source');
  const r = verifyBundle(process.argv[2], { source: i > 0 ? process.argv[i + 1] : undefined });
  console.log(JSON.stringify(r, null, 2));
  process.exit(r.local.ok && (!r.provenance || r.provenance.ok) ? 0 : 1);
}
