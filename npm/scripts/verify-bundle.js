'use strict';
const crypto = require('node:crypto');
const { execFileSync } = require('node:child_process');
const { readMembers } = require('./archive');
const sha256 = (b) => crypto.createHash('sha256').update(b).digest('hex');
const FORBIDDEN = /(^|\/)(\.local|\.dune-evidence|\.claude|\.codex|__pycache__|ref|tmp|test)(\/|$)|settings(\.local)?\.json$|hooks\.json$|\.env$|\.pyc$/i;


const templates = ['bin/dune.js', 'bin/dune-npm.js', 'lib/discover.js', 'lib/manifest.js', 'python/dune_entry.py'];
const metadata = ['README.md', 'package.json', 'BUNDLE.json', 'MANIFEST.json'];
const json = obj => Buffer.from(JSON.stringify(obj, null, 2) + '\n');

// Only trusted repository objects supply expected bytes. Never load modules from the target.
function expectedFiles({source, rev, templateRev = rev}) {
  if (typeof source !== 'string' || !source.trim()) throw new Error('missing source checkout');
  const git = (...args) => execFileSync('git', ['--no-replace-objects', '-C', source, ...args],
    {maxBuffer: 8 * 1024 * 1024, stdio: ['ignore', 'pipe', 'pipe']});
  const text = (...args) => git(...args).toString().trim();
  for (const id of [rev, templateRev]) {
    if (typeof id !== 'string' || !/^[0-9a-f]{40}$/.test(id) || text('cat-file', '-t', id) !== 'commit')
      throw new Error('expected a full trusted commit');
  }
  const tree = text('rev-parse', rev + '^{tree}');
  const project = text('show', rev + ':pyproject.toml');
  const version = /^version\s*=\s*"([^"]+)"/m.exec(project)?.[1];
  const requires = /^requires-python\s*=\s*"([^"]+)"/m.exec(project)?.[1];
  if (!version || requires !== '>=3.11') throw new Error('unsupported project metadata');
  const expected = new Map();
  const sources = {};
  for (const line of text('ls-tree', '-r', rev, 'src/dune_hooks/').split('\n')) {
    const match = /^100644 blob ([a-f0-9]{40})\tsrc\/(dune_hooks\/[\w]+\.py)$/.exec(line);
    if (!match) throw new Error('invalid source tree');
    const key = 'python/' + match[2];
    const bytes = git('cat-file', 'blob', match[1]);
    expected.set(key, bytes);
    sources[key] = {sha256: sha256(bytes), gitBlob: match[1]};
  }
  for (const name of ['core', 'cli', '__init__']) {
    if (!expected.has('python/dune_hooks/' + name + '.py')) throw new Error('incomplete revision');
  }
  for (const f of templates) expected.set(f, git('cat-file', 'blob', templateRev + ':npm/' + f));
  const lab = JSON.parse(git('cat-file', 'blob', templateRev + ':npm/package.json'));
  const pkg = { ...lab, version, files: [...lab.files, 'BUNDLE.json'], scripts: undefined, description: `Dune Agent Hooks npm distribution (source ${rev.slice(0, 12)})` };
  expected.set('package.json', json(pkg));
  expected.set('README.md', Buffer.from(`# @gammahh/dune (bundle of Dune ${rev.slice(0, 12)})\n\nBuilt by scripts/bundle.js from a recorded source revision. Provisional, unpublished. See BUNDLE.json.\n`));
  const bundle = {
    schema: 1,
    note: 'Local integrity record only. It is not signed and does not prove who built this package.',
    source: { revision: rev, tree, pyproject: { version, requiresPython: requires }, directory: 'src/dune_hooks' },
    sourceFiles: sources,
    launcher: { origin: 'Dune-NPM-Lab scripts/bundle.js template', files: ['bin/dune.js', 'bin/dune-npm.js', 'lib/discover.js', 'lib/manifest.js', 'python/dune_entry.py'].reduce((o, f) => ({ ...o, [f]: sha256(expected.get(f)) }), {}) },
    excluded: 'everything outside src/dune_hooks/*.py: tests, docs, .local, evidence, settings, hooks',
  };

  expected.set('BUNDLE.json', json(bundle));
  const hashes = {};
  for (const f of [...templates, ...Object.keys(sources)].sort()) hashes[f] = sha256(expected.get(f));
  hashes['BUNDLE.json'] = sha256(expected.get('BUNDLE.json'));
  expected.set('MANIFEST.json', json({baseline: rev, files: hashes}));
  return expected;
}

function verifyBundle(target, options = {}) {
  const requested = Object.keys(options).length > 0;
  const problems = [];
  let data;
  try {
    data = readMembers(target);
    const files = [...data.keys()];
    const manifest = JSON.parse(data.get('MANIFEST.json'));
    const bundle = JSON.parse(data.get('BUNDLE.json'));
    const unmanifested = new Set(['MANIFEST.json', 'package.json', 'README.md']);
    for (const f of files) {
      if (!(f in manifest.files) && !unmanifested.has(f)) problems.push('not covered by manifest: ' + f);
      if (FORBIDDEN.test(f)) problems.push('forbidden path shipped: ' + f);
      if (!templates.includes(f) && !metadata.includes(f) && !/^python\/dune_hooks\/(?:__init__|__main__|cli|core|proposals|lifecycle|updates|upgrade|releases|trust)\.py$/.test(f)) problems.push('unexpected: ' + f);
      if (templates.includes(f) && data.get(f).includes(13)) problems.push('CR in launcher file: ' + f);
    }
    // Historical bundles predate both modules. The unified CLI needs the pair.
    const required = ['__init__', '__main__', 'cli', 'core'];
    const updateModules = ['updates', 'upgrade'];
    if (updateModules.some(n => data.has('python/dune_hooks/' + n + '.py'))) {
      required.push('proposals', 'lifecycle', ...updateModules);
    }
    // Signed discovery is never usable, or reviewable, without its trust anchors.
    const releaseModules = ['releases', 'trust'];
    if (releaseModules.some(n => data.has('python/dune_hooks/' + n + '.py'))) required.push(...releaseModules);
    for (const f of [...metadata, ...templates, ...required.map(n => 'python/dune_hooks/' + n + '.py'), ...Object.keys(manifest.files), ...Object.keys(bundle.sourceFiles)]) {
      if (!data.has(f)) problems.push('missing: ' + f);
    }
    for (const f of files.filter(f => !unmanifested.has(f))) {
      if (sha256(data.get(f)) !== manifest.files[f]) problems.push('changed: ' + f);
      if (f.startsWith('python/dune_hooks/') && sha256(data.get(f)) !== bundle.sourceFiles[f]?.sha256)
        problems.push('BUNDLE.json hash differs: ' + f);
    }
    if (bundle.schema !== 1 || !/^[a-f0-9]{40}$/.test(manifest.baseline) || bundle.source.revision !== manifest.baseline)
      problems.push('invalid bundle revision');
  } catch (e) { problems.push(e.message); }
  const local = {ok: !problems.length, problems, files: data?.size || 0};
  let provenance = null;
  if (requested) {
    const pp = [...problems];
    try {
      const expected = expectedFiles(options);
      if (data?.size !== expected.size) pp.push('inventory differs');
      for (const [name, bytes] of expected) {
        if (!data?.get(name)?.equals(bytes)) pp.push('bytes differ from revision: ' + name);
      }
    } catch (e) { pp.push(e.message); }
    provenance = { ok: !pp.length, revision: options.rev, templates: options.templateRev || options.rev, problems: pp };
  }
  const ok = local.ok && (!requested || provenance?.ok === true);
  return {ok, status: !ok ? 'REJECTED' : requested ? 'SOURCE_VERIFIED' : 'LOCAL_INTEGRITY', local, provenance};
}

function parse(args) {
  const options = {};
  const flags = new Map([['--source','source'], ['--rev','rev'], ['--template-rev','templateRev']]);
  for (let i = 0; i < args.length; i += 2) {
    const key = flags.get(args[i]), value = args[i + 1];
    if (!key || key in options || !value?.trim() || value.startsWith('--')) throw new Error('unknown, duplicate or incomplete option');
    options[key] = value;
  }
  if (args.length && (!options.source || !options.rev)) throw new Error('--source and --rev required together');
  return options;
}
module.exports = {verifyBundle, parse};
if (require.main === module) {
  try {
    if (!process.argv[2] || process.argv[2].startsWith('--')) throw new Error('target required');
    const r = verifyBundle(process.argv[2], parse(process.argv.slice(3)));
    console.log(JSON.stringify(r, null, 2));
    process.exitCode = r.ok ? 0 : 1;
  } catch (e) { console.error(e.message); process.exitCode = 1; }
}
