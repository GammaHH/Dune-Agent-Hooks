'use strict';
// Build-time bundling from recorded official revisions, local integrity vs provenance, Stage 3 commands
// through the packaged CLI, and npm/pip coexistence. The official repository is only READ via git.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const h = require('./helpers');
const contract = require('./contract');
const TOOLS = process.env.DUNE_TOOLS_ROOT || path.join(__dirname, '..', 'scripts'); // negative controls aim this at a mutated copy
const { verifyBundle } = require(path.join(TOOLS, 'verify-bundle'));

const STAGE2A = 'e7e3739aede374cf6a5ad2b26a115593d213b7f1';
const STAGE3 = 'c0e48501eef69f29b417d5ff42177847d19fdb33';
const SOURCE = [process.env.DUNE_SOURCE, 'D:\\Dune-Agent-Hooks', '/mnt/d/Dune-Agent-Hooks'].filter(Boolean).find((p) => fs.existsSync(path.join(p, '.git')));
const skip = SOURCE ? false : 'official checkout not available (set DUNE_SOURCE); read-only git access required';
const sb = h.sandbox('bundle');
test.after(() => sb.cleanup());
const bundler = path.join(TOOLS, 'bundle.js');
const build = (rev, name, source = SOURCE) => {
  const out = path.join(sb.root, 'b-' + name);
  const r = h.node([bundler, '--source', source, '--rev', rev, '--out', out]);
  const sha = /sha256 ([0-9a-f]{64})/.exec(r.stdout);
  return { ...r, out, sha: sha && sha[1], tgz: path.join(out + '-tarball', fs.readdirSync(out + '-tarball').find((f) => f.endsWith('.tgz')) || 'none.tgz') };
};
let b2, b3;

test('bundler builds both revisions; tarballs are deterministic', { skip }, () => {
  b2 = build(STAGE2A, 'two'); b3 = build(STAGE3, 'three');
  for (const b of [b2, b3]) assert.equal(b.status, 0, b.stderr);
  const again = build(STAGE3, 'three-again');
  assert.equal(again.sha, b3.sha);
  assert.notEqual(b2.sha, b3.sha);
});

test('the Stage 2A bundle is byte-identical to the accepted PoC Python', { skip }, () => {
  // Preserved PoC digests from Dune-NPM-Lab 77423bc, checked without an ignored Lab fixture.
  const expected = {
    '__init__.py': '00e193e4d72f6606e74ec1daae9e098bd737ba905259493a091993d75a548ef7',
    '__main__.py': '889f673c2145e28095264339dbb3be024859a0bd7242435c479850567be2fd49',
    'cli.py': '03f3e6b86eafc8b2c6b1189593d931f55b19fe7ae70bb156b83a2b6600bfa07e',
    'core.py': '1625c6352f7e4c252f46c8f2651512cc45eef38420b35598dff606949dd2882a',
  };
  const dir = path.join(b2.out, 'python', 'dune_hooks');
  assert.deepEqual(fs.readdirSync(dir).sort(), Object.keys(expected).sort());
  for (const [file, sha] of Object.entries(expected)) contract('poc-' + file, () => assert.equal(h.sha256(path.join(dir, file)), sha, file));
});

test('bundle is complete: every file of src/dune_hooks at the revision, nothing else from the repository', { skip }, () => {
  const tree = h.run('git', ['-C', SOURCE, 'ls-tree', '--name-only', STAGE3, 'src/dune_hooks/']).stdout.split(/\r?\n/).filter(Boolean).map((p) => path.basename(p)).sort();
  const shipped = fs.readdirSync(path.join(b3.out, 'python', 'dune_hooks')).sort();
  assert.deepEqual(shipped, tree);
  assert.ok(shipped.includes('proposals.py'));
  const all = JSON.parse(fs.readFileSync(path.join(b3.out + '-tarball', 'bundle-report.json'), 'utf8')).files;
  assert.ok(!all.some((f) => /^(tests|docs|tools|skills|\.github|\.local)\//.test(f) || /settings|hooks\.json/.test(f)), all.join());
  const bundle = JSON.parse(fs.readFileSync(path.join(b3.out, 'BUNDLE.json'), 'utf8'));
  assert.equal(bundle.source.revision, STAGE3);
  assert.match(bundle.source.tree, /^[0-9a-f]{40}$/);
  for (const rec of Object.values(bundle.sourceFiles)) { assert.match(rec.sha256, /^[0-9a-f]{64}$/); assert.match(rec.gitBlob, /^[0-9a-f]{40}$/); }
});

test('local integrity and provenance both pass for the genuine bundles', { skip }, () => {
  for (const b of [b2, b3]) {
    const r = verifyBundle(b.tgz, { source: SOURCE, rev: b === b2 ? STAGE2A : STAGE3, templateRev: process.env.DUNE_REVISION });
    assert.deepEqual(r.local.problems, []);
    assert.deepEqual(r.provenance.problems, []);
  }
});

test('bundler refuses unsafe inputs (abbreviated or symbolic revision, unknown commit, non-empty output)', { skip }, () => {
  for (const rev of [STAGE3.slice(0, 12), 'main', 'HEAD', '0'.repeat(40)]) {
    const r = h.node([bundler, '--source', SOURCE, '--rev', rev, '--out', path.join(sb.root, 'bad-' + rev.slice(0, 6)), '--no-pack']);
    contract('revision-' + rev, () => assert.notEqual(r.status, 0, rev));
  }
  const r = h.node([bundler, '--source', SOURCE, '--rev', STAGE3, '--out', b3.out, '--no-pack']);
  assert.notEqual(r.status, 0);
  assert.match(r.stderr, /empty or absent/);
});

function syntheticSource(extra = {}, { version = '9.9.9', core } = {}) {
  const dir = path.join(sb.root, 'synthetic-' + Math.random().toString(36).slice(2));
  fs.mkdirSync(path.join(dir, 'src', 'dune_hooks'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'pyproject.toml'), `[project]\nversion = "${version}"\nrequires-python = ">=3.11"\n`);
  fs.writeFileSync(path.join(dir, 'src', 'dune_hooks', '__init__.py'), '');
  fs.writeFileSync(path.join(dir, 'src', 'dune_hooks', 'core.py'), core || "VERSION = '9.9.9'\n");
  fs.writeFileSync(path.join(dir, 'src', 'dune_hooks', 'cli.py'), '');
  fs.mkdirSync(path.join(dir, '.local', 'incident'), { recursive: true });
  fs.writeFileSync(path.join(dir, '.local', 'incident', 'claude-settings.json'), '{"secret":1}');
  fs.writeFileSync(path.join(dir, 'tests.py'), 'x');
  for (const [f, c] of Object.entries(extra)) { if (c === null) { fs.rmSync(path.join(dir, f)); continue; } fs.mkdirSync(path.dirname(path.join(dir, f)), { recursive: true }); fs.writeFileSync(path.join(dir, f), c); }
  const run = (...a) => { const r = h.run('git', ['-c', 'user.email=t@example.invalid', '-c', 'user.name=t', '-c', 'core.autocrlf=false', '-C', dir, ...a]); if (r.status) throw new Error(r.stderr); return r.stdout.trim(); };
  run('init', '-q'); run('add', '-A'); run('commit', '-qm', 'x');
  return { dir, rev: run('rev-parse', 'HEAD') };
}
const bundleOf = (s, name) => { const out = path.join(sb.root, 'syn-' + name); return { out, ...h.node([bundler, '--source', s.dir, '--rev', s.rev, '--out', out, '--no-pack']) }; };

test('private files, evidence and settings in the source repository are never bundled', () => {
  const s = syntheticSource();
  const r = bundleOf(s, 'ok');
  assert.equal(r.status, 0, r.stderr);
  const files = fs.readdirSync(r.out, { recursive: true }).map((f) => f.split(path.sep).join('/'));
  contract('private', () => assert.ok(!files.some((f) => /\.local|settings|tests\.py/.test(f)), files.join()));
});

test('fail closed: unreviewed file types, forbidden or nested names, incomplete package, version skew', () => {
  const cases = {
    'settings.json inside the package': [{ 'src/dune_hooks/settings.json': '{}' }, {}, /unreviewed file type|forbidden/],
    'data file inside the package': [{ 'src/dune_hooks/data.json': '{}' }, {}, /unreviewed file type/],
    'nested directory': [{ 'src/dune_hooks/sub/x.py': '' }, {}, /nested path/],
    'env file': [{ 'src/dune_hooks/.env': 'K=V' }, {}, /forbidden|unreviewed/],
    'package without cli.py': [{ 'src/dune_hooks/cli.py': null }, {}, /incomplete/],
    'core VERSION differs from pyproject': [{}, { core: "VERSION = '1.0.0'\n" }, /differs from pyproject/],
  };
  for (const [name, [extra, opts, pattern]] of Object.entries(cases)) {
    const r = bundleOf(syntheticSource(extra, opts), name.replace(/\W+/g, '-'));
    contract('reject-' + name, () => assert.notEqual(r.status, 0, name));
    assert.match(r.stderr, pattern, name);
  }
});

const temps = [];
test.after(() => temps.forEach((d) => fs.rmSync(d, { recursive: true, force: true })));
function extract(tgz) {
  // ASCII-only destination: GNU tar on Windows mangles non-ASCII extraction targets.
  const to = fs.mkdtempSync(path.join(fs.realpathSync(require('node:os').tmpdir()), 'dune-x-'));
  temps.push(to);
  assert.ok(h.extractTgz(tgz, to));
  return path.join(to, 'package');
}

test('missing, modified and extra bundled files are detected', { skip }, () => {
  const mutate = (name, fn) => { const dir = extract(b3.tgz); fn(dir); return verifyBundle(dir, { source: SOURCE, rev: STAGE3, templateRev: process.env.DUNE_REVISION }); };
  assert.match(mutate('missing', (d) => fs.rmSync(path.join(d, 'python', 'dune_hooks', 'proposals.py'))).local.problems.join(), /missing: python\/dune_hooks\/proposals\.py/);
  assert.match(mutate('modified', (d) => fs.appendFileSync(path.join(d, 'python', 'dune_hooks', 'cli.py'), '#')).local.problems.join(), /changed: python\/dune_hooks\/cli\.py/);
  contract('extra', () => assert.match(mutate('extra', (d) => fs.writeFileSync(path.join(d, 'python', 'dune_hooks', 'evil.py'), '')).local.problems.join(), /not covered by manifest: python\/dune_hooks\/evil\.py/));
  assert.match(mutate('extra-root', (d) => fs.writeFileSync(path.join(d, 'lib', 'x.js'), '')).local.problems.join(), /not covered by manifest: lib\/x\.js/);
  contract('forbidden', () => assert.match(mutate('forbidden', (d) => fs.writeFileSync(path.join(d, 'settings.json'), '{}')).local.problems.join(), /forbidden path shipped: settings\.json/));
});

test('a self-consistent forgery passes local integrity but fails provenance (an unsigned manifest proves no authenticity)', { skip }, () => {
  const dir = extract(b3.tgz);
  const core = path.join(dir, 'python', 'dune_hooks', 'core.py');
  fs.appendFileSync(core, '\n# attacker line\n');
  // The attacker also regenerates every hash record.
  const { compute } = require(path.join(dir, 'lib', 'manifest'));
  const bundleFile = path.join(dir, 'BUNDLE.json');
  const bundle = JSON.parse(fs.readFileSync(bundleFile, 'utf8'));
  bundle.sourceFiles['python/dune_hooks/core.py'].sha256 = h.sha256(core);
  fs.writeFileSync(bundleFile, JSON.stringify(bundle, null, 2));
  fs.writeFileSync(path.join(dir, 'MANIFEST.json'), JSON.stringify({ baseline: bundle.source.revision, files: compute(dir) }, null, 2));
  const r = verifyBundle(dir, { source: SOURCE, rev: STAGE3, templateRev: process.env.DUNE_REVISION });
  assert.deepEqual(r.local.problems, [], 'local integrity is satisfied by a coherent forgery');
  contract('provenance', () => assert.equal(r.provenance.ok, false));
  assert.match(r.provenance.problems.join(), /bytes differ from revision: python\/dune_hooks\/core\.py/);
  const verifyBin = h.node([path.join(dir, 'bin', 'dune-npm.js'), 'verify']);
  assert.equal(verifyBin.status, 0, 'the installed dune-npm verify cannot see this either');
});

test('Stage 3: dune policy discover and policy review through the installed package', { skip }, () => {
  h.installGlobal(sb, b3.tgz);
  const dune = (args, o = {}) => h.shim(sb, 'dune', args, { ...o });
  assert.equal(dune(['--version']).stdout.trim(), JSON.parse(fs.readFileSync(path.join(b3.out, 'package.json'), 'utf8')).version);
  assert.equal(JSON.parse(h.shim(sb, 'dune-npm', ['info']).stdout).bundle.source.revision, STAGE3);
  const p = h.project(sb, 'policy 專案');
  const base = p.git ? h.run('git', ['-C', p.dir, 'rev-parse', 'HEAD']).stdout.trim() : '';
  fs.writeFileSync(path.join(p.dir, '.dune-hook.json'), JSON.stringify({ schemaVersion: 1, rules: { comments: { base } } }));
  const before = h.treeHash(p.dir, sb.dune, sb.claude, sb.codex);
  const disc = dune(['policy', 'discover', '--project', p.dir, '--home', sb.dune]);
  assert.equal(disc.status, 0, disc.stderr);
  const live = JSON.parse(disc.stdout);
  assert.equal(live.completeness, 'complete');
  assert.equal(live.writes, 'none');
  const info = h.run(h.PYTHON, ['-X', 'utf8', '-c', 'import json,sys;sys.path.insert(0,sys.argv[1]);from dune_hooks import proposals as p;print(json.dumps([p.LANGUAGES,p.BEHAVIOR]))', path.join(h.installedRoot(sb), 'python')]);
  const [LANG, BEHAVIOR] = JSON.parse(info.stdout);
  const name = 'restrictedDelays';
  assert.ok(live.capabilities[name], 'Stage 3 catalog exposes restrictedDelays');
  const value = { base };
  const proposal = {
    schemaVersion: 1, originalRequirement: 'Review synchronous delays in source', objective: 'Make new confirmed delays reviewable', action: 'add', rule: name,
    analyzer: 'builtin', ruleContract: live.capabilities[name].contract, language: LANG[name], include: ['*'], exclude: [], approvedBaseline: base, behavior: BEHAVIOR[name],
    proposedConfiguration: value, previousPolicy: live.policy, proposedPolicy: { ...live.policy, rules: { ...live.policy.rules, [name]: value } },
    compatibility: 'Policy edits need reapproval', positiveExamples: [{ source: 'import time\ntime.sleep(1)', expected: 'violation' }],
    negativeControls: [{ mutation: 'ignore imported aliases', expectedFailure: 'alias fixture fails' }], limitations: ['Dynamic lookup remains unsupported'],
    requiredApproval: true, project: live.project, adapterDigest: live.adapterDigest, capabilitiesDigest: live.capabilitiesDigest, changeReasons: {},
  };
  const file = path.join(sb.root, 'proposal.json');
  fs.writeFileSync(file, JSON.stringify(proposal));
  const rev = dune(['policy', 'review', '--project', p.dir, '--proposal', file, '--home', sb.dune]);
  assert.equal(rev.status, 0, rev.stderr + rev.stdout);
  const result = JSON.parse(rev.stdout);
  assert.equal(result.contractValid, true);
  assert.equal(result.configurationApplied, false);
  assert.equal(result.approvalGranted, false);
  assert.equal(result.interpretationVerified, false);
  assert.match(result.diff, /restrictedDelays/);
  // Stale binding is rejected, and nothing was written anywhere.
  fs.writeFileSync(file, JSON.stringify({ ...proposal, adapterDigest: '0'.repeat(64) }));
  assert.notEqual(dune(['policy', 'review', '--project', p.dir, '--proposal', file, '--home', sb.dune]).status, 0);
  assert.equal(h.treeHash(p.dir, sb.dune, sb.claude, sb.codex), before, 'discover/review are read-only');
  assert.equal(fs.existsSync(sb.dune), false);
  assert.equal(dune(['policy', 'review', '--project', p.dir, '--home', sb.dune]).status !== 0, true, 'review needs a proposal');
});

test('npm and pip CLIs: PATH order decides; equal Core is interchangeable, a skewed one is reported, not replaced', { skip }, () => {
  const venv = path.join(sb.root, 'venv bundle 環境');
  assert.equal(h.run(h.PYTHON, ['-m', 'venv', venv]).status, 0);
  const bin = path.join(venv, h.WIN ? 'Scripts' : 'bin');
  const py = path.join(bin, h.WIN ? 'python.exe' : 'python');
  // pip installs an export (git archive) of the Stage 2A revision of the official project.
  const exported = fs.mkdtempSync(path.join(fs.realpathSync(require('node:os').tmpdir()), 'dune-s2a-'));
  temps.push(exported);
  const archive = require('node:child_process').spawnSync('git', ['-C', SOURCE, 'archive', '--format=tar', STAGE2A]);
  assert.equal(archive.status, 0);
  fs.writeFileSync(path.join(exported, 'a.tar'), archive.stdout);
  assert.equal(h.run('tar', ['-xf', 'a.tar'], { cwd: exported }).status, 0);
  fs.rmSync(path.join(exported, 'a.tar'));
  const pip = h.run(py, ['-m', 'pip', 'install', '--disable-pip-version-check', '--quiet', exported], { env: sb.env });
  assert.equal(pip.status, 0, pip.stderr);
  // The pip venv path contains Unicode even on an ANSI Windows console.
  const probe = h.shim(sb, 'dune-npm', ['info'], {env: {...sb.env, DUNE_PYTHON: py, PYTHONIOENCODING: 'ascii'}});
  assert.equal(probe.status, 0, probe.stderr);
  assert.equal(fs.realpathSync(JSON.parse(probe.stdout).python.executable), fs.realpathSync(py));
  const npmBin = h.WIN ? sb.prefix : path.join(sb.prefix, 'bin');
  // Resolve bare `dune` the way a shell does. Stage 3 (npm) lists `policy`; Stage 2A (pip) does not.
  const resolved = (dirs) => {
    const env = { ...sb.env, PYTHONIOENCODING: 'utf-8', PATH: [...dirs, path.dirname(process.execPath), ...(h.WIN ? [path.join(process.env.SystemRoot, 'System32')] : ['/usr/bin', '/bin'])].join(path.delimiter) };
    const r = h.WIN ? h.run('cmd.exe', ['/d', '/c', 'dune --help'], { env }) : h.run('sh', ['-c', 'dune --help'], { env });
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stdout, /usage: dune/);
    return /policy/.test(r.stdout) ? 'npm-stage3' : 'pip-stage2a';
  };
  assert.equal(resolved([npmBin, bin]), 'npm-stage3');
  assert.equal(resolved([bin, npmBin]), 'pip-stage2a');
  // Deploy a Core with the pip (Stage 2A) CLI, then inspect with the npm (Stage 3) CLI.
  const p = h.project(sb, 'coexist');
  const pipDune = path.join(bin, h.WIN ? 'dune.exe' : 'dune');
  const installed = h.run(pipDune, ['install', '--agent', 'claude', '--global', '--home', sb.dune],
    { env: {...sb.env, PYTHONIOENCODING: 'utf-8'}, cwd: p.dir });
  assert.equal(installed.status, 0, installed.stderr);
  const snap = h.treeHash(sb.dune, sb.claude);
  const diag = JSON.parse(h.shim(sb, 'dune', ['diagnose', '--home', sb.dune, '--project', p.dir], { cwd: p.dir }).stdout);
  assert.equal(diag.agents.claude.coreHashValid, true);
  assert.equal(diag.agents.claude.updateAvailable, true, 'an older version with fewer contracts is reported as an available update');
  assert.equal(diag.agents.claude.coreRelation, 'upgrade');
  assert.equal(h.treeHash(sb.dune, sb.claude), snap, 'reporting never replaces the deployed Core');
});

test('explicit DUNE_PYTHON is honoured, reported, and may contain spaces and Unicode', { skip }, () => {
  const real = h.run(h.PYTHON, ['-c', 'import sys;print(sys.executable)']).stdout.trim();
  const env = { ...sb.env, DUNE_PYTHON: real };
  const info = JSON.parse(h.shim(sb, 'dune-npm', ['info'], { env }).stdout);
  assert.equal(info.python.label, 'DUNE_PYTHON');
  assert.equal(h.shim(sb, 'dune', ['--version'], { env }).stdout.trim(), JSON.parse(fs.readFileSync(path.join(b3.out, 'package.json'), 'utf8')).version);
  if (!h.WIN) {
    const link = path.join(sb.root, 'py 蛇 link');
    fs.symlinkSync(real, link);
    assert.equal(h.shim(sb, 'dune', ['--version'], { env: { ...sb.env, DUNE_PYTHON: link } }).status, 0);
  }
  assert.equal(h.shim(sb, 'dune', ['--version'], { env: { ...sb.env, DUNE_PYTHON: path.join(sb.root, 'missing') } }).status, 127);
});

test('Stage 3 hooks survive upgrade and uninstall of the package', { skip }, () => {
  const p = h.project(sb, 'survive');
  const dune = (args, o = {}) => h.shim(sb, 'dune', [...args, '--home', path.join(sb.root, 'survive home')], { cwd: p.dir, ...o });
  assert.equal(dune(['install', '--agent', 'claude', '--global']).status, 0);
  assert.equal(dune(['init', '--write'], { input: '' }).status, 0);
  const home = path.join(sb.root, 'survive home');
  const core = path.join(home, 'releases', fs.readdirSync(path.join(home, 'releases'))[0], 'core.py');
  const sha = h.sha256(path.join(p.dir, '.dune-hook.json'));
  assert.equal(h.run(h.PYTHON, ['-X', 'utf8', core, 'approve', '--home', home, '--agent', 'claude', '--project', p.dir, '--adapter-sha', sha], { env: sb.env }).status, 0);
  const hook = () => { const s = JSON.parse(fs.readFileSync(path.join(sb.claude, 'settings.json'), 'utf8')).hooks.Stop.flatMap((g) => g.hooks).find((x) => x.args.includes(home)); return h.run(s.command, s.args, { input: JSON.stringify({ hook_event_name: 'Stop', cwd: p.dir, session_id: 's', transcript_path: '' }), cwd: p.dir, env: sb.env }); };
  fs.appendFileSync(path.join(p.dir, 'a.py'), '# new comment\n');
  const blocked = hook();
  assert.match(blocked.stdout, /block/);
  const snap = h.treeHash(home, sb.claude);
  h.installGlobal(sb, b2.tgz); // "upgrade" (different bundle) of the package
  assert.equal(h.treeHash(home, sb.claude), snap);
  assert.equal(hook().stdout, blocked.stdout);
  assert.equal(h.npm(sb, ['uninstall', '-g', '--prefix', sb.prefix, '@gammahh/dune']).status, 0);
  assert.equal(h.treeHash(home, sb.claude), snap);
  assert.equal(hook().stdout, blocked.stdout);
});

test('launcher files in a bundle are LF even if the template checkout used CRLF', { skip }, () => {
  const files = ['bin/dune.js', 'bin/dune-npm.js', 'lib/discover.js', 'lib/manifest.js', 'python/dune_entry.py'];
  for (const f of files) assert.equal(fs.readFileSync(path.join(b3.out, f)).includes(13), false, f);
  const dir = extract(b3.tgz);
  fs.writeFileSync(path.join(dir, 'bin', 'dune.js'), fs.readFileSync(path.join(dir, 'bin', 'dune.js'), 'utf8').replace(/\n/g, '\r\n'));
  contract('crlf', () => assert.match(verifyBundle(dir).local.problems.join(), /CR in launcher file/));
});
