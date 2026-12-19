'use strict';
// Negative controls: each mutation breaks one guarantee in a COPY of the package. The named suite
// must then fail; a mutation that the suite does not detect is itself a failure of this run.
// Nothing here touches the real user settings; the real files are hashed before and after.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { compute } = require('../lib/manifest');

const LAB = path.join(__dirname, '..');
const PKG = process.env.DUNE_PKG_ROOT || LAB; // the built bundle under test
const SETTINGS = [path.join(os.homedir(), '.claude', 'settings.json'), path.join(os.homedir(), '.codex', 'hooks.json'), path.join(os.homedir(), '.dune-hooks')];
const hashLive = () => require('node:crypto').createHash('sha256').update(SETTINGS.map((p) => { try { return fs.statSync(p).isDirectory() ? 'dir:' + fs.readdirSync(p).join() : fs.readFileSync(p); } catch { return 'absent'; } }).join('|')).digest('hex');

const edit = (file, from, to) => (dir) => {
  const p = path.join(dir, file);
  const s = fs.readFileSync(p, 'utf8');
  if (!s.includes(from)) throw new Error(`mutation anchor missing in ${file}: ${from}`);
  fs.writeFileSync(p, s.replace(from, to));
};
const pkgJson = (fn) => (dir) => { const p = path.join(dir, 'package.json'); const j = JSON.parse(fs.readFileSync(p, 'utf8')); fn(j); fs.writeFileSync(p, JSON.stringify(j, null, 2)); };

const CONTROLS = [
  // forwarding and exit codes
  ['arguments dropped', 'launcher', edit('bin/dune.js', '...process.argv.slice(2)', '')],
  ['arguments mangled by a shell', 'launcher', edit('bin/dune.js', "{ stdio: 'inherit' }", "{ stdio: 'inherit', shell: true }")],
  ['exit code always 0', 'launcher', edit('bin/dune.js', 'process.exit(status)', 'process.exit(0)')],
  ['exit code collapsed to 1', 'launcher', edit('bin/dune.js', 'process.exit(status)', 'process.exit(status ? 1 : 0)')],
  ['stdin not forwarded', 'launcher', edit('bin/dune.js', "{ stdio: 'inherit' }", "{ stdio: ['ignore', 'inherit', 'inherit'] }")],
  ['stderr merged into stdout', 'launcher', edit('bin/dune.js', "{ stdio: 'inherit' }", "{ stdio: [0, 1, 1] }")],
  ['UTF-8 mode dropped', 'launcher', edit('bin/dune.js', "'-X', 'utf8', ", '')],
  // interpreter discovery
  ['Python 3.10 accepted', 'launcher', edit('lib/discover.js', 'const MIN = [3, 11]', 'const MIN = [3, 10]')],
  ['version never checked', 'launcher', edit('lib/discover.js', 'result.ok && supported(result.version, min)', 'result.ok')],
  ['missing Python exits 1 instead of 127', 'launcher', edit('lib/discover.js', 'code: 127', 'code: 1')],
  ['DUNE_PYTHON silently falls back', 'launcher', edit('lib/discover.js', 'if (Object.hasOwn(env, \'DUNE_PYTHON\'))', 'if (false)')],
  ['non-Python accepted as interpreter', 'launcher', (d) => { edit('lib/discover.js', 'r.error || r.status !== 0', 'false')(d); edit('lib/discover.js', 'const info = parse(r.stdout);', 'const info = { version: [3, 12, 0], executable: "x" };')(d); }],
  // approval
  ['approval forced interactive (piped input approves)', 'launcher', edit('python/dune_entry.py', 'main(sys.argv[1:])', 'main(sys.argv[1:], interactive=True)')],
  // distribution safety
  ['bytecode written into the installed package', 'launcher', edit('bin/dune.js', "'-B', ", '')],
  ['launcher writes agent settings', 'launcher', edit('bin/dune.js', "const found = discover();", "require('node:fs').mkdirSync(require('node:path').join(os.homedir(), '.claude'), { recursive: true }); require('node:fs').appendFileSync(require('node:path').join(os.homedir(), '.claude', 'settings.json'), '{}');\nconst found = discover();")],
  ['launcher rewrites a deployed Core release', 'lifecycle', edit('bin/dune.js', "const found = discover();", "{ const i = process.argv.indexOf('--home'); if (i > 0) { const rel = require('node:path').join(process.argv[i + 1], 'releases'); if (require('node:fs').existsSync(rel)) for (const d of require('node:fs').readdirSync(rel)) require('node:fs').appendFileSync(require('node:path').join(rel, d, 'core.py'), '\\n'); } }\nconst found = discover();")],
  ['postinstall script added', 'package', pkgJson((j) => { j.scripts = { ...j.scripts, postinstall: 'node -e 0' }; })],
  ['runtime dependency added', 'package', pkgJson((j) => { j.dependencies = { left: '1.0.0' }; })],
  ['bundled Core modified', 'package', edit('python/dune_hooks/core.py', 'VERSION =', '# x\nVERSION =')],
  ['integrity check always passes', 'package', edit('lib/manifest.js', 'return problems;', 'return [];')],
  ['stray file packed', 'package', (dir) => fs.writeFileSync(path.join(dir, 'python', 'leftover.py'), '')],
  ['child loses custom exit', 'remediation', edit('bin/dune.js', 'process.exit(status)', 'process.exit(status === 42 ? 1 : status)')],
  ['explicit relative executable', 'remediation', edit('lib/discover.js', 'if (!path.isAbsolute(file)', 'if (!path.isAbsolute(file)) return true; if (!path.isAbsolute(file)')],
];
if (process.platform !== 'win32') CONTROLS.push(['parent drops cancellation', 'remediation',
  edit('bin/dune.js', 'result.kill(signal)', 'void signal')]);

const TOOL_CONTROLS = [
  ['source omits package metadata', edit('scripts/verify-bundle.js', 'if (!data?.get(name)?.equals(bytes))', "if (name !== 'package.json' && !data?.get(name)?.equals(bytes))")],
  ['archive accepts hardlink', edit('scripts/archive.js', 'header[156] === 48', '[48,49].includes(header[156])')],
  ['bundler accepts abbreviated or symbolic revisions', (d) => { edit('scripts/bundle.js', "if (!/^[0-9a-f]{40}$/.test(rev))", 'if (false)')(d); edit('scripts/bundle.js', "if (text('rev-parse', '--verify', `${rev}^{commit}`) !== rev)", 'if (false)')(d); }],
  ['bundler writes altered bytes', edit('scripts/bundle.js', "fs.writeFileSync(path.join(out, 'python', 'dune_hooks', e.name), bytes);", "fs.writeFileSync(path.join(out, 'python', 'dune_hooks', e.name), Buffer.concat([bytes, Buffer.from('\\n')]));")],
  ['bundler ships unreviewed file types', edit('scripts/bundle.js', "if (!e.name.endsWith('.py')) fail(`unreviewed file type in the Python package: ${e.name}`);", '')],
  ['bundler copies private evidence', edit('scripts/bundle.js', "console.log(`bundled", "if (fs.existsSync(path.join(source, '.local'))) fs.cpSync(path.join(source, '.local'), path.join(out, '.local'), { recursive: true });\nconsole.log(`bundled")],
  ['bundler skips the completeness check', edit('scripts/bundle.js', "!entries.some((e) => e.name === 'cli.py') ||", 'false ||')],
  ['bundler ignores Core/pyproject version skew', edit('scripts/bundle.js', 'if (coreVersion !== version)', 'if (false)')],
  ['verify-bundle ignores files outside the manifest', edit('scripts/verify-bundle.js', 'if (!(f in manifest.files) && !unmanifested.has(f))', 'if (false)')],
  ['verify-bundle ignores forbidden paths', edit('scripts/verify-bundle.js', 'if (FORBIDDEN.test(f))', 'if (false)')],
  ['verify-bundle ignores CR in launcher files', edit('scripts/verify-bundle.js', '.includes(13)) problems.push', '.includes(999)) problems.push')],
  ['verify-bundle provenance always passes', edit('scripts/verify-bundle.js', 'ok: !pp.length, revision', 'ok: true, revision')],
];
const { check } = require('./detection');
const targets = {
  "arguments dropped": ["argument vector stays literal","argv"],
  "arguments mangled by a shell": ["argument vector stays literal","argv"],
  "exit code always 0": ["exit codes propagate: 0, 1 (runtime failure) and 2 (usage)","usage"],
  "exit code collapsed to 1": ["exit codes propagate: 0, 1 (runtime failure) and 2 (usage)","usage"],
  "stdin not forwarded": ["stdin payload reaches Python unchanged","stdin"],
  "stderr merged into stdout": ["stdout and stderr stay separate streams","stderr"],
  "UTF-8 mode dropped": ["launcher requests explicit UTF-8 even with a UTF-8 system locale","utf8"],
  "Python 3.10 accepted": ["discovery: unsupported versions are rejected (3.10, 2.7) and 3.11/3.12/4.0 accepted","min-3.10.14"],
  "version never checked": ["discovery: unsupported versions are rejected (3.10, 2.7) and 3.11/3.12/4.0 accepted","min-3.10.14"],
  "missing Python exits 1 instead of 127": ["missing Python: exit 127 with an actionable message","missing"],
  "DUNE_PYTHON silently falls back": ["DUNE_PYTHON is exact: a bad value fails with 127 and never falls back","fallback"],
  "non-Python accepted as interpreter": ["DUNE_PYTHON pointing at a non-Python program is rejected, not run","notPython"],
  "approval forced interactive (piped input approves)": ["stdin is forwarded: non-interactive approval is refused and changes nothing","pipe"],
  "bytecode written into the installed package": ["running dune writes nothing into the installed package (no bytecode)","bytecode"],
  "launcher writes agent settings": ["read-only commands leave the Dune home and agent homes untouched","settings"],
  "launcher rewrites a deployed Core release": ["Core deployment and project approval are explicit, separate steps","deployed"],
  "postinstall script added": ["no lifecycle scripts and no dependencies of any kind","script-postinstall"],
  "runtime dependency added": ["no lifecycle scripts and no dependencies of any kind","dep-dependencies"],
  "bundled Core modified": ["bundled Python is byte-identical to the recorded baseline (git blobs, else the reference archive)","hash-core.py"],
  "integrity check always passes": ["installed package verifies, and tampering is detected by dune-npm verify","tamper"],
  "stray file packed": ["tarball contains exactly the allowed files and nothing else","inventory"],
  "bundler accepts abbreviated or symbolic revisions": ["bundler refuses unsafe inputs (abbreviated or symbolic revision, unknown commit, non-empty output)","revision-c0e48501eef6"],
  "bundler writes altered bytes": ["the Stage 2A bundle is byte-identical to the accepted PoC Python","poc-__init__.py"],
  "bundler ships unreviewed file types": ["fail closed: unreviewed file types, forbidden or nested names, incomplete package, version skew","reject-data file inside the package"],
  "bundler copies private evidence": ["private files, evidence and settings in the source repository are never bundled","private"],
  "bundler skips the completeness check": ["fail closed: unreviewed file types, forbidden or nested names, incomplete package, version skew","reject-package without cli.py"],
  "bundler ignores Core/pyproject version skew": ["fail closed: unreviewed file types, forbidden or nested names, incomplete package, version skew","reject-core VERSION differs from pyproject"],
  "verify-bundle ignores files outside the manifest": ["missing, modified and extra bundled files are detected","extra"],
  "verify-bundle ignores forbidden paths": ["missing, modified and extra bundled files are detected","forbidden"],
  "verify-bundle ignores CR in launcher files": ["launcher files in a bundle are LF even if the template checkout used CRLF","crlf"],
  "verify-bundle provenance always passes": ["a self-consistent forgery passes local integrity but fails provenance (an unsigned manifest proves no authenticity)","provenance"],
  "source omits package metadata": ["trusted revision required and no local downgrade","source-package.json"],
  "archive accepts hardlink": ["archive rejects ambiguous names and unsupported structure before use","type-1"],
  "child loses custom exit": ["direct child completion preserves normal and interrupted exit codes","child-code"],
  "parent drops cancellation": ["direct child completion preserves normal and interrupted exit codes","forward-SIGTERM"],
  "explicit relative executable": ["explicit interpreter and PATH trust boundaries","explicit-path"]
};
const baselines = new Set();
function detect(name, suite, env) {
  const [target, id] = targets[name];
  if (!target) throw new Error('Unmapped mutation: ' + name);
  if (!baselines.has(id)) {
    if (check(suite, target, process.env, true, id) !== 'PASS') throw new Error('Baseline: ' + target);
    baselines.add(id);
  }
  const detected = check(suite, target, env, false, id) === 'DETECTED';
  results.push({name, detected, by: [id, target]});
  console.log(detected ? 'confirmed' : 'ERROR', name);
}
const before = hashLive();
const results = [];
for (const [name, suite, mutate] of CONTROLS) {
  const dir = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), 'dune-control-'));
  try {
    for (const f of ['bin', 'lib', 'python', 'package.json', 'MANIFEST.json', 'README.md', 'BUNDLE.json']) if (fs.existsSync(path.join(PKG, f))) fs.cpSync(path.join(PKG, f), path.join(dir, f), { recursive: true, filter: (s) => !s.includes('__pycache__') });
    mutate(dir);
    // Keep MANIFEST consistent so the behaviour tests, not the stale manifest, must catch it
    // (package-integrity controls deliberately leave it as the mutation made it).
    if (!['bundled Core modified', 'stray file packed', 'integrity check always passes'].includes(name)) {
      fs.writeFileSync(path.join(dir, 'MANIFEST.json'), JSON.stringify({ baseline: JSON.parse(fs.readFileSync(path.join(PKG, 'MANIFEST.json'), 'utf8')).baseline, files: compute(dir) }, null, 2));
    }
    detect(name, suite, { ...process.env, DUNE_PKG_ROOT: dir });
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
}
for (const [name, mutate] of TOOL_CONTROLS) {
  const dir = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), 'dune-tool-control-'));
  try {
    for (const f of ['bin', 'lib', 'scripts', 'package.json', 'python/dune_entry.py']) fs.cpSync(path.join(LAB, f), path.join(dir, f), { recursive: true, filter: (x) => !x.includes('__pycache__') });
    mutate(dir);
    detect(name, /^(source omits|archive accepts)/.test(name) ? 'remediation' : 'bundle', { ...process.env, DUNE_TOOLS_ROOT: path.join(dir, 'scripts') });
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
}
const live = hashLive() === before;
for (const r of results) console.log(`${r.na ? 'N/A (Windows) ' : r.detected ? 'DETECTED     ' : 'NOT DETECTED '} ${r.name}${r.by.length ? '  <- ' + r.by.join('; ') : ''}`);
const missed = results.filter((r) => !r.detected).length;
console.log(`\ncontrols: ${results.length}, detected: ${results.filter((r) => r.detected && !r.na).length}, not applicable on this platform: ${results.filter((r) => r.na).length}, missed: ${missed}; live settings unchanged: ${live}`);
process.exit(missed || !live ? 1 : 0);
