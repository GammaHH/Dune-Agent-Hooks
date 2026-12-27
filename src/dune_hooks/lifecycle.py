"""Read-only rule lifecycle inspection. Git history is the only history; nothing here writes policy or approvals."""
import ast
import difflib
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat
import subprocess

from . import cli, core, proposals

ADAPTER = '.dune-hook.json'
VALID = 'structurally-valid'
NOT_REGULAR = 'the adapter path is not a regular file: '
MODE_KINDS = {b'120000': 'symbolic link', b'160000': 'gitlink (submodule)', b'40000': 'directory'}
FULL_ID = re.compile('[0-9a-f]{40}|[0-9a-f]{64}')
MAX_COUNT = 500
SOURCE_RULES = ('comments', core.BOUNDARIES) + core.PYTHON_RULES
AGENT_PROOF = 'dune:rule-contracts'


def resolve_commit(root, rev):
    """Full commit ID of one revision. An option-like or unknown revision is refused, never passed to Git."""
    if not isinstance(rev, str) or not rev or rev.startswith('-') or '\x00' in rev or '\n' in rev:
        raise ValueError('Expected a revision, not an option: ' + repr(rev))
    try:
        found = core.git_output(root, 'rev-parse', '--verify', '--end-of-options', rev + '^{commit}')
    except subprocess.CalledProcessError:
        raise ValueError('Unknown revision: ' + rev) from None
    return found.decode('ascii').strip()


def head_commit(root):
    try:
        return resolve_commit(root, 'HEAD')
    except ValueError:
        return None


def is_ancestor(root, commit, descendant):
    try:
        core.git_output(root, 'merge-base', '--is-ancestor', commit, descendant)
    except subprocess.CalledProcessError as error:
        if error.returncode == 1:
            return False
        raise
    return True


def declared_name(name, what):
    """The filesystem-free part of core.project_file: a nonempty project-relative filename declaration."""
    if not isinstance(name, str) or not name or '\x00' in name:
        raise ValueError(f'Dune adapter {what} must be a nonempty project-relative filename')
    posix, windows = PurePosixPath(name), PureWindowsPath(name)
    if (posix.is_absolute() or windows.drive or windows.root
            or '..' in posix.parts or '..' in windows.parts):
        raise ValueError(f'Dune adapter {what} must stay inside the project: ' + name)


def structure(policy):
    """Everything core.adapter checks that needs only the JSON text.

    Whether a declared checker or guidance file exists, whether bases are commits, and
    whether anything was approved are runtime questions that are deliberately not asked here.
    """
    if (not isinstance(policy, dict) or type(policy.get('schemaVersion')) is not int
            or policy['schemaVersion'] != core.ADAPTER_SCHEMA):
        raise ValueError('Unsupported Dune project adapter schema')
    if set(policy) - {'schemaVersion', 'checker', 'timeout', 'guidance', 'rules'}:
        raise ValueError('Unknown Dune adapter fields')
    if 'rules' in policy:
        core.validate_rules(policy['rules'])
    if 'checker' in policy:
        declared_name(policy['checker'], 'checker')
    elif 'rules' not in policy:
        raise ValueError('Dune adapter needs a checker or rules')
    timeout = policy.get('timeout', 45)
    if type(timeout) is not int or not 1 <= timeout <= 50:
        raise ValueError('Dune timeout must be between 1 and 50 seconds')
    names = policy.get('guidance', [])
    if not isinstance(names, list) or any(not isinstance(n, str) for n in names) or len(names) != len(set(names)):
        raise ValueError('Guidance must be a list of unique filenames')
    for name in names:
        declared_name(name, 'guidance')


def invalid(message):
    return {'status': 'invalid', 'sha256': None, 'message': message, 'policy': None}


def regular(mode):
    """Git regular-file modes (100644, 100755 and historical variants)."""
    return mode.startswith(b'100')


def is_link(path):
    """A symbolic link or, on Windows, any reparse point such as a junction."""
    if path.is_symlink():
        return True
    try:
        attributes = getattr(path.lstat(), 'st_file_attributes', 0)
    except OSError:
        return False
    return bool(attributes & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0))


def parse(data):
    """Classify adapter bytes: absent, invalid (with the reason) or valid."""
    if data is None:
        return {'status': 'absent', 'sha256': None, 'message': None, 'policy': None}
    if isinstance(data, str):
        return invalid(NOT_REGULAR + data)
    result = {'sha256': core.digest(data), 'policy': None}
    try:
        policy = core.strict_json(data.decode('utf-8-sig'))
        structure(policy)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        return {**result, 'status': 'invalid', 'message': str(error)}
    return {**result, 'status': VALID, 'message': None, 'policy': policy}


def git_batch(root, specs):
    """(type, bytes) of each object spec, or None when missing, from one git process."""
    request = ''.join(spec + '\n' for spec in specs).encode('ascii')
    try:
        output = core.read_git(root, 'cat-file', '--batch', input=request, timeout=60, check=True).stdout
    except subprocess.CalledProcessError as error:
        raise core.object_problem(core.clone_mode(root), 'policy objects') from error
    found, position = [], 0
    for spec in specs:
        end = output.index(b'\n', position)
        header = output[position:end].split()
        position = end + 1
        if len(header) == 2 and header[1] == b'missing':
            found.append(None)
            continue
        if len(header) != 3:
            raise ValueError('Unexpected git cat-file output for ' + spec)
        size = int(header[2])
        found.append((header[1], output[position:position + size]))
        position += size + 1
    return found


def tree_entry(tree, name, width):
    """(mode, object id) of one exact entry name in a raw Git tree, or None."""
    position = 0
    while position < len(tree):
        space = tree.index(b' ', position)
        end = tree.index(b'\0', space)
        found = tree[space + 1:end]
        oid = tree[end + 1:end + 1 + width]
        if found == name:
            return tree[position:space], oid.hex()
        position = end + 1 + width
    return None


def blobs(root, commits):
    """Adapter bytes at each commit: bytes, None when absent, or a text reason when not a regular file.

    The exact root entry name and its Git mode are read from the commit's tree, so a symbolic link
    (mode 120000), gitlink, directory or look-alike name is never interpreted as adapter JSON.
    """
    commits = list(dict.fromkeys(commits))
    if not commits:
        return {}
    entries = {}
    for commit, tree in zip(commits, git_batch(root, [f'{commit}^{{tree}}' for commit in commits])):
        if tree is None:
            raise core.object_problem(core.clone_mode(root), 'policy tree for ' + commit[:12])
        if tree[0] != b'tree':
            raise ValueError('Not a commit with a tree: ' + commit)
        entries[commit] = tree_entry(tree[1], ADAPTER.encode(), len(commit) // 2)
    wanted = sorted({entry[1] for entry in entries.values() if entry and regular(entry[0])})
    contents = dict(zip(wanted, git_batch(root, wanted))) if wanted else {}
    result = {}
    for commit, entry in entries.items():
        if entry is None:
            result[commit] = None
        elif not regular(entry[0]):
            result[commit] = MODE_KINDS.get(entry[0], 'mode ' + entry[0].decode('ascii'))
        else:
            blob = contents[entry[1]]
            if blob is None:
                raise core.object_problem(core.clone_mode(root), 'policy blob for ' + commit[:12])
            result[commit] = blob[1] if blob[0] == b'blob' else 'not a blob object'
    return result


def adapter_at(root, commit):
    return parse(blobs(root, [commit])[commit])


def worktree_state(root):
    path = root / ADAPTER
    if is_link(path):
        return parse('symbolic link or reparse point')
    if not path.exists():
        return parse(None)
    if path.is_dir():
        return parse('directory')
    try:
        return parse(core.project_file(root, ADAPTER).read_bytes())
    except (OSError, ValueError) as error:
        return invalid(str(error))


def index_state(root):
    """The index entry named exactly ADAPTER. Descendants of a directory of that name are not the adapter."""
    found = []
    for item in core.git_output(root, 'ls-files', '--stage', '-z', '--', ':(literal)' + ADAPTER).split(b'\0'):
        if item:
            meta, name = item.split(b'\t', 1)
            mode, oid, stage = meta.split()
            found.append((name, mode, oid.decode('ascii'), stage))
    if not found:
        return parse(None)
    exact = [entry for entry in found if entry[0] == ADAPTER.encode()]
    if not exact:
        return parse('directory')
    if len(exact) != len(found) or len(exact) != 1 or exact[0][3] != b'0':
        return invalid('unmerged or ambiguous index entry')
    _, mode, oid, _ = exact[0]
    if not regular(mode):
        return parse(MODE_KINDS.get(mode, 'mode ' + mode.decode('ascii')))
    return parse(core.git_output(root, 'cat-file', 'blob', oid))


def summary(state):
    return {**{key: state[key] for key in ('status', 'sha256', 'message')}, 'validation': 'structure-only'}


def rule_digest(value):
    return core.digest(proposals.encoded(value).encode('utf-8'))


def rule_digests(state):
    return {name: rule_digest(value) for name, value in state['policy'].get('rules', {}).items()} if state['policy'] else {}


def walk(root, max_count):
    """Commits that touched the adapter path (Git's default history simplification), newest first."""
    head = head_commit(root)
    if head is None:
        return []
    log = core.git_output(root, 'log', f'--max-count={max_count}', '--format=%H%x1f%P%x1f%cI%x1f%s%x1e', head, '--', ':(literal)' + ADAPTER)
    entries = []
    for record in log.decode('utf-8', 'replace').split('\x1e'):
        if record.strip():
            commit, parents, date, subject = record.strip('\n').split('\x1f', 3)
            entries.append({'commit': commit, 'parents': parents.split(), 'date': date, 'subject': subject})
    states = blobs(root, [entry['commit'] for entry in entries])
    for entry in entries:
        entry['state'] = parse(states[entry['commit']])
    return entries


def change_kind(before, after):
    if before is None and after is None:
        return 'unchanged'
    if before is None:
        return 'added'
    if after is None:
        return 'removed'
    return 'unchanged' if proposals.same_json(before, after) else 'modified'


def history(root, rule=None, max_count=50):
    if type(max_count) is not int or not 1 <= max_count <= MAX_COUNT:
        raise ValueError(f'max-count must be an integer from 1 to {MAX_COUNT}')
    if rule is not None and rule not in core.RULES:
        raise ValueError('Unknown rule: ' + str(rule))
    entries = walk(root, max_count)
    scanned = len(entries)
    parents = [entry['parents'][0] for entry in entries if entry['parents']]
    older = blobs(root, sorted(set(parents))) if rule is not None else {}
    listed = []
    for entry in entries:
        state = entry['state']
        item = {'commit': entry['commit'], 'parents': entry['parents'], 'date': entry['date'],
                'subject': entry['subject'], 'adapter': summary(state), 'rules': rule_digests(state)}
        if rule is not None:
            previous = parse(older[entry['parents'][0]]) if entry['parents'] else parse(None)
            item['ruleChange'] = change_kind(
                (previous['policy'] or {}).get('rules', {}).get(rule) if previous['policy'] else None,
                state['policy'].get('rules', {}).get(rule) if state['policy'] else None)
            if 'invalid' in (state['status'], previous['status']):
                item['ruleChange'] = 'unknown'
            if item['ruleChange'] == 'unchanged':
                continue
        listed.append(item)
    return {'project': str(root), 'head': head_commit(root), 'adapterPath': ADAPTER, 'rule': rule,
            'maxCount': max_count, 'scanned': scanned, 'mayBeTruncated': scanned == max_count,
            'entries': listed, 'workingTree': summary(worktree_state(root)), 'index': summary(index_state(root)),
            'limits': 'Git history of one path with default simplification; renames, shallow clones and rewritten history are not followed',
            'writes': 'none', 'approvalGranted': False}


def verify_history(root, commit, rule):
    """A named historical configuration: full ID, existing commit, ancestor of HEAD, valid adapter."""
    if not isinstance(commit, str) or not FULL_ID.fullmatch(commit):
        raise ValueError('history.commit must be a full lowercase commit ID')
    if resolve_commit(root, commit) != commit:
        raise ValueError('history.commit must name a commit exactly')
    head = head_commit(root)
    if head is None or not is_ancestor(root, commit, head):
        raise ValueError('history.commit is not an ancestor of HEAD')
    state = adapter_at(root, commit)
    if state['status'] != VALID:
        raise ValueError(f'The adapter at {commit[:12]} is {state["status"]}' +
                         (': ' + state['message'] if state['message'] else ''))
    return {'commit': commit, 'adapterSha256': state['sha256'], 'policy': state['policy'],
            'configuration': state['policy'].get('rules', {}).get(rule)}


def last_selected(root, rule):
    """Newest committed configuration of a rule, within the scanned window, else None."""
    for entry in walk(root, MAX_COUNT):
        if entry['state']['status'] == VALID and rule in entry['state']['policy'].get('rules', {}):
            return entry['state']['policy']['rules'][rule]
    return None


def field_changes(before, after):
    changes = []
    for key in sorted(set(before) | set(after)):
        if key in before and key in after and proposals.same_json(before[key], after[key]):
            continue
        item = {'field': key}
        if key in before:
            item['before'] = before[key]
        if key in after:
            item['after'] = after[key]
        changes.append(item)
    return changes


def signals(name, before, after):
    """Informational review hints. They never gate anything and infer no glob containment."""
    found = []
    if before is None or after is None:
        return [{'rule': name, 'signal': 'rule-added' if before is None else 'rule-removed'}]
    if name in SOURCE_RULES:
        if before.get('base') != after.get('base'):
            found.append(('base-changed', 'the approved baseline differs'))
        if before.get('include', ['*']) != after.get('include', ['*']):
            found.append(('include-changed', 'scope patterns differ; containment is not inferred'))
        if set(after.get('exclude', [])) - set(before.get('exclude', [])):
            found.append(('exclude-added', 'new exclusion patterns'))
        if name == 'restrictedApis' and set(before.get('apis', core.PYTHON_APIS)) - set(after.get('apis', core.PYTHON_APIS)):
            found.append(('apis-removed', 'a restricted API is no longer selected'))
        if name == 'comments' and before.get('onUnchecked', 'report') == 'block' and after.get('onUnchecked', 'report') == 'report':
            found.append(('on-unchecked-relaxed', 'unchecked languages no longer block'))
        if name in ('comments', core.BOUNDARIES) and not proposals.same_json(before.get('analyzers'), after.get('analyzers')):
            found.append(('analyzers-changed', 'selected analyzers or their parser pin differ; a selected analyzer executes a project parser file'))
    elif name == 'sha256':
        if set(before) - set(after):
            found.append(('pins-removed', 'files are no longer pinned'))
        if any(before[key] != after[key] for key in set(before) & set(after)):
            found.append(('pins-changed', 'a pinned digest differs'))
    else:
        found.append(('evidence-changed', 'evidence commands or coverage differ'))
    return [{'rule': name, 'signal': signal, 'detail': detail} for signal, detail in found]


def policy_of(root, rev):
    """State of the working tree (rev None) or of one commit."""
    if rev is None:
        state, label = worktree_state(root), 'working tree'
    else:
        commit = resolve_commit(root, rev)
        state, label = adapter_at(root, commit), commit
    if state['status'] == 'invalid':
        raise ValueError(f'Cannot compare: the adapter at {label} is invalid: {state["message"]}')
    return label, state


def compare(root, from_rev, to_rev=None):
    old_label, old = policy_of(root, from_rev)
    new_label, new = policy_of(root, to_rev)
    before, after = old['policy'] or {}, new['policy'] or {}
    rules, hints = {}, []
    for name in sorted(set(before.get('rules', {})) | set(after.get('rules', {}))):
        old_rule, new_rule = before.get('rules', {}).get(name), after.get('rules', {}).get(name)
        kind = change_kind(old_rule, new_rule)
        if kind == 'unchanged':
            continue
        rules[name] = {'change': kind, 'fields': field_changes(old_rule, new_rule) if kind == 'modified' and
                       isinstance(old_rule, dict) and isinstance(new_rule, dict) else []}
        hints += signals(name, old_rule, new_rule)
    other = field_changes({k: v for k, v in before.items() if k != 'rules'}, {k: v for k, v in after.items() if k != 'rules'})
    diff = ''.join(difflib.unified_diff(proposals.encoded(before).splitlines(True), proposals.encoded(after).splitlines(True),
                                        fromfile=old_label + '/' + ADAPTER, tofile=new_label + '/' + ADAPTER))
    return {'project': str(root), 'from': {'revision': old_label, **summary(old)},
            'to': {'revision': new_label, **summary(new)}, 'identical': not rules and not other,
            'rules': rules, 'otherFields': other, 'reviewSignals': hints, 'diff': diff,
            'writes': 'none', 'approvalGranted': False, 'historicalApprovalApplies': False}


def parse_core(data):
    """Rule contracts and adapter schema of a Core from its source text. Nothing is imported or run."""
    contracts, schema = None, None
    for node in ast.parse(data).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
            if target == 'ADAPTER_SCHEMA' and isinstance(node.value, ast.Constant) and type(node.value.value) is int:
                schema = node.value.value
            if target == 'RULES' and isinstance(node.value, ast.Dict):
                contracts = {}
                for key, value in zip(node.value.keys, node.value.values):
                    if not (isinstance(key, ast.Constant) and isinstance(key.value, str) and isinstance(value, ast.Dict)):
                        raise ValueError('RULES is not a literal table')
                    numbers = [v.value for k, v in zip(value.keys, value.values) if isinstance(k, ast.Constant)
                               and k.value == 'contract' and isinstance(v, ast.Constant) and type(v.value) is int]
                    if len(numbers) != 1:
                        raise ValueError('Rule contract is not a literal integer')
                    contracts[key.value] = numbers[0]
    if contracts is None or schema is None:
        raise ValueError('Core does not declare literal rule contracts and adapter schema')
    return contracts, schema


def parse_analyzers(data):
    """Analyzer contracts a Core declares (ANALYZERS literal), or {} when it predates analyzers."""
    for node in ast.parse(data).body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == 'ANALYZERS'):
            if not isinstance(node.value, ast.Dict):
                raise ValueError('ANALYZERS is not a literal table')
            found = {}
            for key, value in zip(node.value.keys, node.value.values):
                if not (isinstance(key, ast.Constant) and isinstance(key.value, str) and isinstance(value, ast.Dict)):
                    raise ValueError('ANALYZERS is not a literal table')
                numbers = [v.value for k, v in zip(value.keys, value.values) if isinstance(k, ast.Constant)
                           and k.value == 'contract' and isinstance(v, ast.Constant) and type(v.value) is int]
                if len(numbers) != 1:
                    raise ValueError('Analyzer contract is not a literal integer')
                found[key.value] = numbers[0]
            return found
    return {}


def same_path(left, right):
    return os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))


def describe_core(home, scope, agent, entry):
    info = {'scope': scope, 'agent': agent, 'core': None, 'sha256': None, 'integrity': 'unknown',
            'contracts': None, 'analyzers': None, 'adapterSchema': None, 'sameAsCli': False, 'relationToCli': None}
    if not isinstance(entry, dict) or not isinstance(entry.get('core'), str):
        return {**info, 'integrity': 'invalid-manifest-entry'}
    path = Path(entry['core'])
    info['core'] = str(path)
    resolved = Path(os.path.realpath(path))
    if (path.name != 'core.py' or not same_path(path.parent.parent, home / 'releases')
            or not same_path(resolved.parent.parent, os.path.realpath(home / 'releases'))):
        return {**info, 'integrity': 'outside-releases'}
    if not path.is_file():
        return {**info, 'integrity': 'missing'}
    data = path.read_bytes()
    info['sha256'] = core.digest(data)
    running = Path(core.__file__).read_bytes()
    info['sameAsCli'] = info['sha256'] == core.digest(running)
    info['relationToCli'] = core.installed_relation(entry, running)
    if info['sha256'] != path.parent.name:
        return {**info, 'integrity': 'tampered'}
    info['integrity'] = 'verified'
    try:
        info['contracts'], info['adapterSchema'] = parse_core(data)
        info['analyzers'] = parse_analyzers(data)
    except (SyntaxError, ValueError, RecursionError) as error:
        info['integrity'] = 'unparseable: ' + str(error)
    return info


def installed_cores(home, root):
    state = core.read_json(home / 'installation.json', {'agents': {}})
    if (not isinstance(state, dict) or not isinstance(state.get('agents'), dict)
            or not isinstance(state.get('claudeProjects', {}), dict)):
        raise ValueError('Invalid installation manifest')
    found = [describe_core(home, 'global ' + agent, agent, entry) for agent, entry in sorted(state['agents'].items())]
    local = state.get('claudeProjects', {}).get(str(root))
    if local is not None:
        found.append(describe_core(home, 'claude project ' + str(root), 'claude', local))
    return found


def current_proof(root):
    try:
        return core.adapter(root)[3], None
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        return None, str(error)


def predicted(info, policy, proof, recorded):
    """Approval status the installed Core would compute from the current adapter. Field syntax is not evaluated."""
    if info['contracts'] is None or info['integrity'] != 'verified':
        return 'unknown'
    selected = policy.get('rules', {})
    missing = sorted(set(selected) - set(info['contracts']))
    if missing:
        return 'incompatible: installed Core does not support ' + ', '.join(missing)
    if info['adapterSchema'] != policy['schemaVersion']:
        return 'incompatible: adapter schema differs'
    wanted = {}
    for owner in ('comments', core.BOUNDARIES):
        pins = selected[owner].get('analyzers') if isinstance(selected.get(owner), dict) else None
        wanted.update(pins if isinstance(pins, dict) else {})
    unsupported = sorted(set(wanted) - set(info['analyzers'] or {}))
    if unsupported:
        return 'incompatible: installed Core does not support analyzers ' + ', '.join(unsupported)
    expected = {k: v for k, v in proof.items() if k != AGENT_PROOF}
    advanced = {name: info['contracts'][name] for name in selected if info['contracts'][name] > 1}
    advanced.update({'analyzer:' + name: info['analyzers'][name] for name in wanted})
    if advanced:
        expected[AGENT_PROOF] = core.digest(core.encode(advanced))
    if recorded is None:
        return 'missing'
    return 'current' if recorded == expected else 'stale'


def recorded_proofs(home, root):
    value = core.read_json(home / 'approvals.json', {})
    if not isinstance(value, dict):
        raise ValueError('Invalid approvals database')
    return {agent: value.get(core.approval_key(root, agent)) for agent in core.AGENTS}


def inspect(root, home):
    head = head_commit(root)
    work, index = worktree_state(root), index_state(root)
    committed = adapter_at(root, head) if head else parse(None)
    entries = walk(root, MAX_COUNT)
    policy = work['policy']
    selected = policy.get('rules', {}) if policy else {}
    at_head = committed['policy'].get('rules', {}) if committed['policy'] else None
    rules = {}
    for name, rule in core.RULES.items():
        if at_head is None:
            where = 'unavailable'
        elif name in selected and name in at_head:
            where = 'identical' if proposals.same_json(selected[name], at_head[name]) else 'different'
        else:
            where = ('selected-not-committed' if name in selected else
                     'committed-not-selected' if name in at_head else 'not-selected')
        item = {'supported': rule['contract'], 'selected': name in selected,
                'configuration': selected.get(name), 'committedAtHead': where}
        if name not in selected:
            past = next((e for e in entries if e['state']['status'] == VALID
                         and name in e['state']['policy'].get('rules', {})), None)
            item['lastSelectedInHistory'] = None if past is None else {
                'commit': past['commit'], 'date': past['date'],
                'configurationSha256': rule_digest(past['state']['policy']['rules'][name])}
        rules[name] = item
    proof, problem = current_proof(root)
    recorded = recorded_proofs(home, root)
    approval = {}
    for agent in core.AGENTS:
        item = {'status': 'unavailable: ' + str(problem) if proof is None else cli.approval_reason(home, root, agent, proof),
                'recordedAdapterSha256': (recorded[agent] or {}).get(ADAPTER) if isinstance(recorded[agent], dict) else None}
        digest = item['recordedAdapterSha256']
        item['workingTreeAdapterMatchesRecord'] = digest is not None and digest == work['sha256']
        found = next((e['commit'] for e in entries if digest and e['state']['sha256'] == digest), None)
        item['adapterDigestMatchesHistoryCommit'] = found
        approval[agent] = item
    return {'project': str(root), 'head': head,
            'versions': cli.versions(),
            'adapter': {'workingTree': summary(work), 'index': summary(index), 'head': summary(committed),
                        'workingTreeMatchesHead': work['sha256'] == committed['sha256'],
                        'indexMatchesHead': index['sha256'] == committed['sha256']},
            'rules': rules, 'approval': approval,
            'installedCores': installed_cores(home, root),
            'meaning': {'supported': 'highest contract the running Core implements',
                        'selected': 'rule present in the working-tree adapter',
                        'approved': 'the Core proof recorded per root and agent; Git history never grants it',
                        'installed': 'Core copies recorded in installation.json, integrity-checked and statically parsed',
                        'history': 'committed adapter versions; a removal is not distinguishable from a disable'},
            'writes': 'none', 'approvalGranted': False, 'historicalApprovalApplies': False}


def compat(root, home):
    proof, problem = current_proof(root)
    work = worktree_state(root)
    cores = installed_cores(home, root)
    recorded = recorded_proofs(home, root)
    for info in cores:
        info['predictedApproval'] = 'unavailable' if proof is None else predicted(
            info, work['policy'], proof, recorded[info['agent']])
    plan = [{'order': 1, 'command': 'dune update --check --all', 'effect': 'read-only preview', 'authorization': 'none'}]
    if (any(info['relationToCli'] == 'upgrade' for info in cores)
            and all(info['relationToCli'] in ('current', 'upgrade') for info in cores)):
        plan.append({'order': 2, 'command': 'dune update --all', 'effect': 'installs the CLI Core and changes hook definitions',
                     'authorization': 'explicit; native hook review follows'})
    for info in cores:
        if info['relationToCli'] in ('downgrade', 'divergent', 'unordered'):
            plan.append({'order': len(plan) + 1, 'command': None, 'effect': f"{info['scope']}: {cli.UPDATE_ACTIONS[info['relationToCli']]}",
                         'authorization': 'explicit; nothing is replaced automatically'})
    pending = sorted({agent for agent in core.AGENTS for status in [
        'unavailable' if proof is None else cli.approval_reason(home, root, agent, proof)] if status != 'current'})
    for agent in pending:
        plan.append({'order': len(plan) + 1, 'command': f'dune approve --agent {agent} --project "{root}"',
                     'effect': 'typed human approval of the exact current proof', 'authorization': 'human, interactive'})
    return {'project': str(root), 'versions': cli.versions(),
            'adapter': summary(work) if proof is not None else {**summary(work), 'message': problem},
            'installedCores': cores,
            'cliApproval': {agent: 'unavailable' if proof is None else cli.approval_reason(home, root, agent, proof)
                            for agent in core.AGENTS},
            'upgradePlan': plan,
            'limits': 'predictions cover rule names, contract numbers and schema; field-level syntax of an older Core is not evaluated',
            'writes': 'none', 'approvalGranted': False, 'commandsExecuted': False}


def rollback_draft(root, home, rule, rev):
    """A schema 2 proposal skeleton for review. Human text is left empty so review rejects it until filled."""
    if rule not in core.RULES:
        raise ValueError('Unknown rule: ' + str(rule))
    commit = resolve_commit(root, rev)
    target = verify_history(root, commit, rule)
    live = proposals.discover(root, home)
    if live['completeness'] != 'complete':
        raise ValueError('Incomplete discovery; inspect dune policy discover before drafting')
    policy = live['policy']
    current = policy.get('rules', {}).get(rule)
    wanted = target['configuration']
    if proposals.same_json(current, wanted):
        raise ValueError('The rule already equals its configuration at ' + commit[:12])
    action = 'restore' if current is None else 'rollback'
    proposed = proposals.apply_rule(policy, rule, wanted)
    effective = wanted if wanted is not None else current
    reasons = [action] + (['remove'] if wanted is None else [])
    if wanted is not None:
        base = current if current is not None else last_selected(root, rule)
        if base is not None and not proposals.same_json(base, wanted):
            reasons += proposals.field_risks(rule, base, wanted)
    source = rule in SOURCE_RULES
    draft = {'schemaVersion': 2, 'originalRequirement': '', 'objective': '', 'action': action, 'rule': rule,
             'analyzer': 'builtin', 'ruleContract': live['capabilities'][rule]['contract'],
             'language': proposals.LANGUAGES[rule],
             'include': effective.get('include', ['*']) if source else [],
             'exclude': effective.get('exclude', []) if source else [],
             'approvedBaseline': effective.get('base') if source else None,
             'behavior': proposals.BEHAVIOR[rule], 'proposedConfiguration': wanted,
             'previousPolicy': policy, 'proposedPolicy': proposed, 'compatibility': '',
             'positiveExamples': [], 'negativeControls': [], 'limitations': [], 'requiredApproval': True,
             'project': str(root), 'adapterDigest': live['adapterDigest'],
             'capabilitiesDigest': live['capabilitiesDigest'], 'changeReasons': {},
             'history': {'commit': commit}}
    return {'proposal': draft,
            'requiresHumanText': ['originalRequirement', 'objective', 'compatibility', 'positiveExamples',
                                  'negativeControls', 'limitations', 'changeReasons'],
            'requiredChangeReasons': list(dict.fromkeys(reasons)),
            'next': 'Complete the text fields, then run dune policy review; nothing is applied or approved',
            'writes': 'none', 'approvalGranted': False, 'historicalApprovalApplies': False}
