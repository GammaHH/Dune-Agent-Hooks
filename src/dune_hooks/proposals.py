"""Read-only policy proposal discovery and review. Never grants approval or applies policy."""
import contextlib
import copy
import difflib
import io
import json

from . import core


FIELDS = {'schemaVersion', 'originalRequirement', 'objective', 'action', 'rule', 'analyzer',
          'ruleContract', 'language', 'include', 'exclude', 'approvedBaseline', 'behavior',
          'proposedConfiguration', 'previousPolicy', 'proposedPolicy', 'compatibility',
          'positiveExamples', 'negativeControls', 'limitations', 'requiredApproval',
          'project', 'adapterDigest', 'capabilitiesDigest', 'changeReasons'}
ACTIONS = ('add', 'modify', 'remove', 'unsupported')
BEHAVIOR = {'comments': 'blocking', 'restrictedApis': 'blocking-with-advisories',
            'exceptionHandlers': 'blocking-with-advisories', 'restrictedDelays': 'blocking-with-advisories',
            'sha256': 'blocking', 'evidence': 'blocking'}
LANGUAGES = {'comments': 'Python, Java, Go', 'restrictedApis': 'Python', 'exceptionHandlers': 'Python',
             'restrictedDelays': 'Python', 'sha256': 'files', 'evidence': 'commands'}


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n'


def adapter_bytes(root):
    path = root / '.dune-hook.json'
    if not path.exists():
        return None
    return core.project_file(root, '.dune-hook.json').read_bytes()


def identity(root):
    data = adapter_bytes(root)
    return {'adapterDigest': core.digest(data) if data is not None else None,
            'head': core.git_output(root, 'rev-parse', 'HEAD').decode().strip(),
            'indexDigest': core.digest(core.git_output(root, 'ls-files', '--stage', '-z'))}


def discover(root, home):
    """Run the actual CLI's five existing read-only entry points in this interpreter."""
    from . import cli
    before = identity(root)
    commands = [('rules',), ('diagnose',), ('check', '--mode', 'inventory'),
                ('check',), ('check', '--mode', 'staged')]
    results = []
    for command in commands:
        argv = [*command, '--home', str(home)]
        if command[0] != 'rules':
            argv += ['--project', str(root)]
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = cli.main(argv, interactive=False)
        try:
            data = core.strict_json(stdout.getvalue())
        except (ValueError, TypeError):
            data = None
        results.append({'command': ['dune', *command], 'exitCode': code,
                        'result': data, 'diagnostic': stderr.getvalue()})
    catalog = results[0]['result']
    if results[0]['exitCode'] != 0 or not isinstance(catalog, dict) or not isinstance(catalog.get('rules'), dict):
        raise ValueError('Live dune rules capability discovery failed')
    policy = core.read_json(root / '.dune-hook.json', None)
    selected = policy.get('rules', {}) if isinstance(policy, dict) else {}
    capabilities = {
        name: {'available': True, 'configurable': True, 'selected': name in selected,
               'contract': rule['contract'], 'modes': rule['modes'],
               'advisoryOnlyPatterns': rule.get('advisories', [])}
        for name, rule in catalog['rules'].items()}
    if identity(root) != before:
        raise ValueError('Project configuration or snapshot changed during discovery')
    return {'schemaVersion': 1, 'project': str(root), **before,
            'capabilitiesDigest': core.digest(encoded(catalog).encode()),
            'capabilities': capabilities, 'commands': results,
            'policy': policy, 'writes': 'none', 'projectProgramsExecuted': False,
            'interpretationVerified': False}


def text(value):
    return isinstance(value, str) and bool(value.strip())


def examples(value, required):
    return (isinstance(value, list) and bool(value) and
            all(isinstance(item, dict) and set(item) == required
                and all(text(v) for v in item.values()) for item in value))


def review(root, home, proposal):
    if not isinstance(proposal, dict) or set(proposal) != FIELDS:
        raise ValueError('Proposal fields must match schema 1 exactly')
    if type(proposal['schemaVersion']) is not int or proposal['schemaVersion'] != 1:
        raise ValueError('Unsupported proposal schema')
    for field in ('originalRequirement', 'objective', 'rule', 'analyzer', 'language', 'behavior', 'compatibility'):
        if not text(proposal[field]):
            raise ValueError('Proposal requires nonempty ' + field)
    if proposal['requiredApproval'] is not True:
        raise ValueError('Human approval must be required')
    if proposal['action'] not in ACTIONS:
        raise ValueError('Unknown proposal action')
    if not examples(proposal['positiveExamples'], {'source', 'expected'}):
        raise ValueError('Provide positive regression examples')
    if any(item['expected'] not in ('allow', 'violation', 'advisory', 'unsupported')
           for item in proposal['positiveExamples']):
        raise ValueError('Unknown example outcome')
    if not examples(proposal['negativeControls'], {'mutation', 'expectedFailure'}):
        raise ValueError('Provide negative controls')
    if not core.strings(proposal['limitations']):
        raise ValueError('Provide explicit limitations')
    if not isinstance(proposal['changeReasons'], dict) or any(
            not text(k) or not text(v) for k, v in proposal['changeReasons'].items()):
        raise ValueError('Change reasons must be a text map')
    for key in ('include', 'exclude'):
        if not isinstance(proposal[key], list) or any(not text(v) for v in proposal[key]):
            raise ValueError('Scope metadata must contain text patterns')
    live = discover(root, home)
    if proposal['project'] != str(root) or proposal['adapterDigest'] != live['adapterDigest']:
        raise ValueError('Stale proposal project or adapter digest')
    if proposal['capabilitiesDigest'] != live['capabilitiesDigest']:
        raise ValueError('Stale proposal capability catalog')
    if proposal['previousPolicy'] != live['policy']:
        raise ValueError('Previous policy differs from the current adapter')
    before = live['policy']
    if not isinstance(before, dict):
        raise ValueError('Review requires an existing valid adapter; review dune init separately')
    core.adapter(root)
    name, action = proposal['rule'], proposal['action']
    previous = before.get('rules', {}).get(name)
    after = copy.deepcopy(before)
    risks = []
    if action == 'unsupported':
        if (proposal['ruleContract'] is not None or proposal['behavior'] != 'unsupported'
                or proposal['proposedConfiguration'] is not None or proposal['proposedPolicy'] != before):
            raise ValueError('Unsupported proposals cannot claim enforcement or change policy')
        if name in live['capabilities'] and proposal['analyzer'] == 'builtin':
            raise ValueError('Describe the unsupported requirement without mislabeling a live rule')
        return {'contractValid': True, 'enforceable': False, 'interpretationVerified': False,
                'configurationApplied': False, 'approvalGranted': False,
                'missingCapability': proposal['objective'], 'candidateAnalyzer': proposal['analyzer'],
                'diff': '', 'discovery': live, 'next': 'Review a deterministic implementation separately'}
    if name not in live['capabilities'] or name not in BEHAVIOR or proposal['analyzer'] != 'builtin':
        raise ValueError('Available built-in implementation required')
    if type(proposal['ruleContract']) is not int or proposal['ruleContract'] != live['capabilities'][name]['contract']:
        raise ValueError('Requested rule contract is unavailable')
    if proposal['behavior'] != BEHAVIOR[name] or proposal['language'] != LANGUAGES[name]:
        raise ValueError('Requested language or behavior differs from the built-in implementation')
    configuration = proposal['proposedConfiguration']
    if action == 'add' and previous is not None:
        raise ValueError('Add requires an unselected rule')
    if action in ('modify', 'remove') and previous is None:
        raise ValueError('Modify/remove requires an existing rule')
    if action == 'remove':
        if configuration is not None:
            raise ValueError('Remove requires null proposedConfiguration')
        after['rules'].pop(name)
        if not after['rules']:
            after.pop('rules')
        risks.append('remove')
    else:
        if configuration == previous:
            raise ValueError('Proposal makes no rule change')
        after.setdefault('rules', {})[name] = configuration
        if previous is not None:
            if isinstance(previous, dict) and isinstance(configuration, dict) and name in core.PYTHON_RULES + ('comments',):
                for field in ('base', 'include', 'exclude', 'apis', 'onUnchecked'):
                    if previous.get(field) != configuration.get(field):
                        risks.append(field)
            else:
                risks.append('configuration')
    if proposal['proposedPolicy'] != after:
        raise ValueError('Only the named rule may change; preserve checker, guidance and other rules')
    if 'rules' not in after and 'checker' not in after:
        raise ValueError('Last rules-only removal needs a separate explicit dune release review')
    if 'rules' in after:
        core.validate_rules(after['rules'])
    effective = previous if action == 'remove' else configuration
    source_rule = name in core.PYTHON_RULES + ('comments',)
    if source_rule:
        if (proposal['include'] != effective.get('include', ['*']) or
                proposal['exclude'] != effective.get('exclude', []) or
                proposal['approvedBaseline'] != effective.get('base')):
            raise ValueError('Proposal scope/baseline metadata differs from effective rule')
        if not core.has_commit(root, effective['base']):
            raise ValueError('Proposed baseline is unavailable in this repository')
    elif proposal['include'] or proposal['exclude'] or proposal['approvedBaseline'] is not None:
        raise ValueError('File/command rules have no source-scope metadata')
    for risk in risks:
        if not text(proposal['changeReasons'].get(risk)):
            raise ValueError('Explicit review reason required for ' + risk)
    prospective = copy.deepcopy(after.get('rules', {}))
    evidence = prospective.pop('evidence', None)
    advisories = []
    violations, unchecked = core.check_rules(root, prospective, home, 'claude', advisories) if prospective else ([], [])
    if identity(root) != {k: live[k] for k in ('adapterDigest', 'head', 'indexDigest')}:
        raise ValueError('Project changed during proposal review')
    diff = ''.join(difflib.unified_diff(encoded(before).splitlines(True), encoded(after).splitlines(True),
                                        fromfile='current/.dune-hook.json', tofile='proposed/.dune-hook.json'))
    return {'contractValid': True, 'enforceable': True, 'interpretationVerified': False,
            'configurationApplied': False, 'approvalGranted': False, 'diff': diff,
            'explicitReviewReasons': {key: proposal['changeReasons'].get(key) for key in risks},
            'prospective': {'violations': violations, 'advisories': advisories, 'unchecked': unchecked,
                            'notExecuted': ['custom checker', 'evidence commands'],
                            'evidenceStatus': 'requires fresh approval-bound evidence after policy edits' if evidence else 'not selected',
                            'scope': 'normal only; run all three modes after an approved policy edit'},
            'discovery': live, 'next': 'Review the diff and verification results, authorize the adapter edit, then use dune approve'}
