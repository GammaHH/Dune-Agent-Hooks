'use strict';
// Build-time bundler: turns ONE specified, full-SHA official Dune revision into an inspectable npm package.
//   node scripts/bundle.js --source <dune git checkout> --rev <40-hex commit> --out <empty-or-new dir> [--no-pack]
// The official repository is only read through git plumbing (rev-parse, ls-tree, cat-file); no checkout,
// no worktree, no write. Anything not under src/dune_hooks/*.py is never copied.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');

const LAB = path.join(__dirname, '..');
const arg = (name) => { const i = process.argv.indexOf(name); return i > 0 ? process.argv[i + 1] : undefined; };
const fail = (m) => { console.error('bundle: ' + m); process.exit(1); };

const source = arg('--source'), rev = arg('--rev'), out = arg('--out');
if (!source || !rev || !out) fail('usage: --source <repo> --rev <40-hex> --out <dir>');
if (!/^[0-9a-f]{40}$/.test(rev)) fail('--rev must be a full 40-character commit id (no branch, tag or abbreviation)');
const git = (...a) => { const r = spawnSync('git', ['-C', source, ...a], { maxBuffer: 1 << 28 }); if (r.status !== 0) fail(`git ${a.join(' ')}: ${r.stderr}`); return r.stdout; };
const text = (...a) => git(...a).toString('utf8').trim();

if (text('rev-parse', '--verify', `${rev}^{commit}`) !== rev) fail('revision does not resolve to itself');
const tree = text('rev-parse', `${rev}^{tree}`);
const pyproject = git('show', `${rev}:pyproject.toml`).toString('utf8');
const version = /^version\s*=\s*"([^"]+)"/m.exec(pyproject)?.[1];
const requires = /^requires-python\s*=\s*"([^"]+)"/m.exec(pyproject)?.[1];
if (!version) fail('pyproject.toml has no version');
if (requires !== '>=3.11') fail(`unexpected requires-python ${requires}; the launcher gates on 3.11`);

// Complete package: every blob under src/dune_hooks. Unknown file types stop the build (fail closed).
const entries = git('ls-tree', '-r', '-z', rev, 'src/dune_hooks').toString('utf8').split('\0').filter(Boolean).map((l) => {
  const m = /^(\d+) blob ([0-9a-f]{40})\t(.+)$/.exec(l);
  if (!m) fail('unexpected tree entry: ' + l);
  return { mode: m[1], blob: m[2], name: m[3].slice('src/dune_hooks/'.length) };
});
if (!entries.length) fail('no src/dune_hooks in that revision');
const FORBIDDEN = /(^|\/)(\.local|\.dune-evidence|\.claude|\.codex|__pycache__)(\/|$)|settings(\.local)?\.json$|hooks\.json$|\.env$|\.pyc$/i;
for (const e of entries) {
  if (e.mode !== '100644') fail(`non-regular file mode ${e.mode}: ${e.name}`);
  if (e.name.includes('/')) fail(`nested path not expected (review needed): ${e.name}`);
  if (FORBIDDEN.test(e.name)) fail(`forbidden path: ${e.name}`);
  if (!e.name.endsWith('.py')) fail(`unreviewed file type in the Python package: ${e.name}`);
}
if (!entries.some((e) => e.name === 'cli.py') || !entries.some((e) => e.name === 'core.py') || !entries.some((e) => e.name === '__init__.py')) fail('package is incomplete (core.py, cli.py, __init__.py required)');

if (fs.existsSync(out) && fs.readdirSync(out).length) fail('--out must be empty or absent');
fs.mkdirSync(path.join(out, 'python', 'dune_hooks'), { recursive: true });
const sha256 = (b) => crypto.createHash('sha256').update(b).digest('hex');
const sources = {};
for (const e of entries) {
  const bytes = git('cat-file', 'blob', e.blob);
  const blobSha1 = crypto.createHash('sha1').update(Buffer.concat([Buffer.from(`blob ${bytes.length}\0`), bytes])).digest('hex');
  if (blobSha1 !== e.blob) fail(`byte consistency: ${e.name} does not hash to its git blob id`);
  fs.writeFileSync(path.join(out, 'python', 'dune_hooks', e.name), bytes);
  sources['python/dune_hooks/' + e.name] = { sha256: sha256(bytes), gitBlob: e.blob };
}
const coreVersion = /^VERSION = '([^']+)'/m.exec(fs.readFileSync(path.join(out, 'python', 'dune_hooks', 'core.py'), 'utf8'))?.[1];
if (coreVersion !== version) fail(`core.VERSION ${coreVersion} differs from pyproject version ${version}`);

// Launcher layer comes from this lab, byte for byte.
// Launcher text files are normalised to LF: a Windows checkout may have CRLF, and npm itself rewrites CRLF in
// shebang bin files at install time, which would make the installed bytes differ from the manifest.
const lf = (from, to) => { fs.mkdirSync(path.dirname(to), { recursive: true }); fs.writeFileSync(to, fs.readFileSync(from, 'utf8').replace(/\r\n/g, '\n')); };
for (const f of ['bin', 'lib']) for (const n of fs.readdirSync(path.join(LAB, f))) lf(path.join(LAB, f, n), path.join(out, f, n));
lf(path.join(LAB, 'python', 'dune_entry.py'), path.join(out, 'python', 'dune_entry.py'));
fs.writeFileSync(path.join(out, 'README.md'), `# @gammahh/dune (bundle of Dune ${rev.slice(0, 12)})\n\nBuilt by scripts/bundle.js from a recorded source revision. Provisional, unpublished. See BUNDLE.json.\n`);
const lab = JSON.parse(fs.readFileSync(path.join(LAB, 'package.json'), 'utf8'));
const pkg = { ...lab, version, files: [...lab.files, 'BUNDLE.json'], scripts: undefined, description: `Dune Agent Hooks npm distribution (source ${rev.slice(0, 12)})` };
delete pkg.scripts;
fs.writeFileSync(path.join(out, 'package.json'), JSON.stringify(pkg, null, 2) + '\n');

const { compute } = require(path.join(out, 'lib', 'manifest'));
const bundle = {
  schema: 1,
  note: 'Local integrity record only. It is not signed and does not prove who built this package.',
  source: { revision: rev, tree, pyproject: { version, requiresPython: requires }, directory: 'src/dune_hooks' },
  sourceFiles: sources,
  launcher: { origin: 'Dune-NPM-Lab scripts/bundle.js template', files: ['bin/dune.js', 'bin/dune-npm.js', 'lib/discover.js', 'lib/manifest.js', 'python/dune_entry.py'].reduce((o, f) => ({ ...o, [f]: sha256(fs.readFileSync(path.join(out, f))) }), {}) },
  excluded: 'everything outside src/dune_hooks/*.py: tests, docs, .local, evidence, settings, hooks',
};
fs.writeFileSync(path.join(out, 'BUNDLE.json'), JSON.stringify(bundle, null, 2) + '\n');
fs.writeFileSync(path.join(out, 'MANIFEST.json'), JSON.stringify({ baseline: rev, files: compute(out) }, null, 2) + '\n');
console.log(`bundled ${entries.length} Python files from ${rev} (tree ${tree}), version ${version}`);

if (!process.argv.includes('--no-pack')) {
  const npmCli = [path.join(path.dirname(process.execPath), 'node_modules', 'npm', 'bin', 'npm-cli.js'), path.join(path.dirname(process.execPath), '..', 'lib', 'node_modules', 'npm', 'bin', 'npm-cli.js')].find(fs.existsSync);
  const dist = path.join(out, '..', path.basename(out) + '-tarball');
  fs.mkdirSync(dist, { recursive: true });
  const r = spawnSync(process.execPath, [npmCli, 'pack', out, '--json', '--pack-destination', dist], { encoding: 'utf8' });
  if (r.status !== 0) fail('npm pack: ' + r.stderr);
  const info = JSON.parse(r.stdout)[0];
  const file = path.join(dist, info.filename);
  const report = { npm: require(path.join(path.dirname(npmCli), '..', 'package.json')).version, tarball: file, sha256: sha256(fs.readFileSync(file)), integrity: info.integrity, shasum: info.shasum, size: info.size, files: info.files.map((f) => f.path), sourceRevision: rev, sourceTree: tree };
  fs.writeFileSync(path.join(dist, 'bundle-report.json'), JSON.stringify(report, null, 2) + '\n');
  console.log(`tarball ${file}\nsha256 ${report.sha256}`);
}
