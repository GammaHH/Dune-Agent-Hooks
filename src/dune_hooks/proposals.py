"""Read-only policy proposal discovery and review. Never grants approval or applies policy."""
import contextlib
import copy
import difflib
import io
import json
import subprocess

from . import core


FIELDS = {'schemaVersion', 'originalRequirement', 'objective', 'action', 'rule', 'analyzer',
          'ruleContract', 'language', 'include', 'exclude', 'approvedBaseline', 'behavior',
          'proposedConfiguration', 'previousPolicy', 'proposedPolicy', 'compatibility',
          'positiveExamples', 'negativeControls', 'limitations', 'requiredApproval',
          'project', 'adapterDigest', 'capabilitiesDigest', 'changeReasons'}
LIFECYCLE = ('disable', 'restore', 'rollback')
ACTIONS = ('add', 'modify', 'remove', 'unsupported')
SCHEMAS = {1: (FIELDS, ACTIONS), 2: (FIELDS | {'history'}, ACTIONS + LIFECYCLE)}
BEHAVIOR = {'comments': 'blocking', 'restrictedApis': 'blocking-with-advisories',
            'exceptionHandlers': 'blocking-with-advisories', 'restrictedDelays': 'blocking-with-advisories',
            'dependencyBoundaries': 'blocking-with-advisories', 'sha256': 'blocking', 'evidence': 'blocking'}
LANGUAGES = {'comments': 'Python, Java, Go', 'restrictedApis': 'Python', 'exceptionHandlers': 'Python',
             'restrictedDelays': 'Python', 'dependencyBoundaries': 'Python, JavaScript/TypeScript (opt-in analyzer)',
             'sha256': 'files', 'evidence': 'commands'}


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n'


def same_json(left, right):
    return encoded(left) == encoded(right)


def field_risks(name, previous, configuration):
    """Fields whose change weakens or redirects a rule and therefore needs an explicit reason."""
    if isinstance(previous, dict) and isinstance(configuration, dict) and name in core.PYTHON_RULES + ('comments', core.BOUNDARIES):
        return [field for field in ('base', 'include', 'exclude', 'apis', 'onUnchecked', 'analyzers',
                                    'boundaries', 'roots', 'aliases', 'onUnresolved')
                if not same_json(previous.get(field), configuration.get(field))]
    return ['configuration']


def apply_rule(policy, name, value):
    """Copy of the policy with exactly one rule set, or removed when value is None."""
    result = copy.deepcopy(policy)
    if value is None:
        result['rules'].pop(name)
        if not result['rules']:
            result.pop('rules')
    else:
        result.setdefault('rules', {})[name] = value
    return result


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


def valid_catalog(catalog):
    rules = catalog.get('rules') if isinstance(catalog, dict) else None
    return (isinstance(rules, dict) and rules.keys() == core.RULES.keys()
            and all(isinstance(rule, dict)
                    and same_json(rule.get('contract'), core.RULES[name]['contract'])
                    and rule.get('modes') == list(core.RULES[name]['modes'])
                    and rule.get('executesProjectCode') is False
                    for name, rule in rules.items()))


def check_status(report, mode, root, policy, code):
    if (report.get('project') != str(root) or report.get('mode') != mode
            or report.get('writes') != 'none' or report.get('executed') != 'no project-controlled program'
            or not isinstance(report.get('rules'), dict) or not isinstance(report.get('notChecked'), dict)):
        return 'invalid-report'
    selected = set(policy.get('rules', {}))
    checked = selected.intersection((*core.PYTHON_RULES, 'comments', core.BOUNDARIES))
    deferred = selected - checked
    if 'checker' in policy:
        deferred.add('checker')
    if (report['rules'].keys() != checked or report['notChecked'].keys() != deferred
            or not all(text(reason) for reason in report['notChecked'].values())):
        return 'invalid-report'
    findings = False
    for name, result in report['rules'].items():
        if not isinstance(result, dict):
            return 'invalid-report'
        for key in (('violations',) if name == 'comments' else ('violations', 'advisories')):
            if not isinstance(result.get(key), list) or not all(
                    isinstance(item, dict) and item.get('rule') == name and item.get('scope') == mode
                    and text(item.get('file')) and text(item.get('message')) for item in result[key]):
                return 'invalid-report'
        if name == 'comments' and not isinstance(result.get('unchecked'), list):
            return 'invalid-report'
        # Core currently reports these acquisition errors as structured findings.
        for item in result['violations']:
            if (item['message'].startswith(('cannot read (', 'cannot read index blob (', 'unmerged index entry;'))
                    or (item['file'] == '.dune-hook.json' and item['message'].startswith('base commit '))):
                return 'inspection-failed'
        findings = findings or bool(result['violations'])
    expected = 1 if findings and mode != 'inventory' else 0
    if code != expected:
        return 'unexpected-exit'
    return 'violations' if findings else 'success'


def inspection_status(command, result, root, policy):
    code, data = result['exitCode'], result['result']
    if code is None:
        return 'command-failed'
    if type(code) is not int:
        return 'unexpected-exit'
    if command[0] == 'diagnose' and code != 0:
        return 'diagnose-failed'
    if command[0] == 'check' and policy is None and code == 1 and not result['outputPresent'] and (
            result['diagnostic'].strip() == 'dune: Expected an existing project-relative file: .dune-hook.json'):
        return 'needs-init'
    if not isinstance(data, dict):
        return 'command-failed' if code and result['diagnostic'] else 'invalid-json'
    if command[0] == 'diagnose':
        deployment = data.get('deployment')
        if (not isinstance(deployment, dict) or deployment.get('root') != str(root)
                or not isinstance(deployment.get('issues'), list)
                or not isinstance(data.get('agents'), dict) or not isinstance(data.get('versions'), dict)):
            return 'invalid-report'
        if deployment.get('tracking', {}).get('tracked', False) is None:
            return 'invalid-report'
        if policy is None and deployment.get('adapter') == 'absent':
            return 'needs-init'
        return 'success' if deployment.get('adapter') == 'valid' else 'invalid-adapter'
    if not isinstance(policy, dict) or not isinstance(policy.get('rules', {}), dict):
        return 'invalid-adapter'
    mode = command[-1] if len(command) > 1 else 'normal'
    return check_status(data, mode, root, policy, code)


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
            try:
                code = cli.main(argv, interactive=False)
            except (OSError, subprocess.SubprocessError) as error:
                code = None
                stderr.write(str(error))
        try:
            data = core.strict_json(stdout.getvalue())
        except (ValueError, TypeError):
            data = None
        results.append({'command': ['dune', *command], 'exitCode': code,
                        'result': data, 'outputPresent': bool(stdout.getvalue().strip()),
                        'diagnostic': stderr.getvalue()})
    catalog = results[0]['result']
    if not same_json(results[0]['exitCode'], 0) or not valid_catalog(catalog):
        raise ValueError('Live dune rules capability discovery failed: ' +
                         (results[0]['diagnostic'] or 'invalid catalog or exit status'))
    results[0]['status'] = 'success'
    policy = core.read_json(root / '.dune-hook.json', None)
    for command, result in zip(commands[1:], results[1:]):
        result['status'] = inspection_status(command, result, root, policy)
    statuses = {result['status'] for result in results}
    if statuses <= {'success', 'violations'}:
        completeness = 'complete'
    elif statuses == {'success', 'needs-init'}:
        completeness = 'needs-init'
    else:
        completeness = 'incomplete'
    selected = policy['rules'] if isinstance(policy, dict) and isinstance(policy.get('rules'), dict) else {}
    capabilities = {
        name: {'available': True, 'configurable': True, 'selected': name in selected,
               'contract': rule['contract'], 'modes': rule['modes'],
               'advisoryOnlyPatterns': rule.get('advisories', ['ambiguous binding']
                                                if rule.get('ambiguity') == 'advisory' else [])}
        for name, rule in catalog['rules'].items()}
    if identity(root) != before:
        raise ValueError('Project configuration or snapshot changed during discovery')
    return {'schemaVersion': 1, 'project': str(root), **before,
            'capabilitiesDigest': core.digest(encoded(catalog).encode()),
            'capabilities': capabilities, 'commands': results, 'completeness': completeness,
            'policy': policy, 'writes': 'none', 'projectProgramsExecuted': False,
            'interpretationVerified': False}


def text(value):
    return isinstance(value, str) and bool(value.strip())


def examples(value, required):
    return (isinstance(value, list) and bool(value) and
            all(isinstance(item, dict) and set(item) == required
                and all(text(v) for v in item.values()) for item in value))


def readiness(root, configuration):
    """Separate the questions one flag cannot answer. Hashes the parser file, executes nothing.

    None means the question does not arise (no analyzer selected) or could not be answered (no parser to compare)."""
    pins = (configuration.get('analyzers') if isinstance(configuration, dict) else None) or {}
    analyzers = core.analyzer_readiness(root, pins)
    valid = [item['pinValid'] for item in analyzers.values()]
    return {'ruleContractSupported': True, 'proposalSchemaValid': True,
            'analyzerCapabilityAvailable': all(i['available'] for i in analyzers.values()) if analyzers else None,
            'parserPinValid': (False if False in valid else None if None in valid else True) if valid else None,
            'approvalValid': False, 'runtimeEnforcementReady': False,
            'analyzers': analyzers,
            'blockers': [f'analyzer {name}: {item["problem"]}' for name, item in analyzers.items() if item['problem']],
            'pending': ['apply the adapter edit', 'dune approve for each agent', 'native hook trust, which Dune cannot attest']}


def review(root, home, proposal):
    version = proposal.get('schemaVersion') if isinstance(proposal, dict) else None
    if type(version) is not int or version not in SCHEMAS:
        raise ValueError('Unsupported proposal schema')
    fields, actions = SCHEMAS[version]
    if set(proposal) != fields:
        raise ValueError(f'Proposal fields must match schema {version} exactly')
    for field in ('originalRequirement', 'objective', 'rule', 'analyzer', 'language', 'behavior', 'compatibility'):
        if not text(proposal[field]):
            raise ValueError('Proposal requires nonempty ' + field)
    if proposal['requiredApproval'] is not True:
        raise ValueError('Human approval must be required')
    if proposal['action'] not in actions:
        raise ValueError('Unknown proposal action')
    if version == 2:
        named = proposal['history']
        if proposal['action'] in LIFECYCLE:
            if not isinstance(named, dict) or set(named) != {'commit'}:
                raise ValueError('Lifecycle actions require exactly history.commit')
        elif named is not None:
            raise ValueError('history is valid only for disable, restore and rollback')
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
    if live['completeness'] != 'complete':
        failures = [' '.join(item['command']) + ': ' + item['status'] + ' ' + item['diagnostic'].strip()
                    for item in live['commands'] if item['status'] not in ('success', 'violations')]
        if live['completeness'] == 'needs-init':
            raise ValueError('Missing adapter; review dune init separately')
        raise ValueError('Incomplete discovery; inspect dune policy discover: ' + '; '.join(failures))
    if proposal['project'] != str(root) or proposal['adapterDigest'] != live['adapterDigest']:
        raise ValueError('Stale proposal project or adapter digest')
    if proposal['capabilitiesDigest'] != live['capabilitiesDigest']:
        raise ValueError('Stale proposal capability catalog')
    if not same_json(proposal['previousPolicy'], live['policy']):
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
                or proposal['proposedConfiguration'] is not None or not same_json(proposal['proposedPolicy'], before)):
            raise ValueError('Unsupported proposals cannot claim enforcement or change policy')
        if name in live['capabilities'] and proposal['analyzer'] == 'builtin':
            raise ValueError('Describe the unsupported requirement without mislabeling a live rule')
        return {'contractValid': True, 'enforceable': False, 'interpretationVerified': False,
                'configurationApplied': False, 'approvalGranted': False,
                'ruleContractSupported': False, 'readiness': None, 'missingCapability': proposal['objective'], 'candidateAnalyzer': proposal['analyzer'],
                'diff': '', 'discovery': live, 'historicalApprovalApplies': False,
                'next': 'Review a deterministic implementation separately'}
    if name not in live['capabilities'] or name not in BEHAVIOR or proposal['analyzer'] != 'builtin':
        raise ValueError('Available built-in implementation required')
    if type(proposal['ruleContract']) is not int or proposal['ruleContract'] != live['capabilities'][name]['contract']:
        raise ValueError('Requested rule contract is unavailable')
    if proposal['behavior'] != BEHAVIOR[name] or proposal['language'] != LANGUAGES[name]:
        raise ValueError('Requested language or behavior differs from the built-in implementation')
    configuration = proposal['proposedConfiguration']
    historical = None
    if action in LIFECYCLE:
        from . import lifecycle
        historical = lifecycle.verify_history(root, proposal['history']['commit'], name)
    if action == 'add' and previous is not None:
        raise ValueError('Add requires an unselected rule')
    if action in ('modify', 'remove', 'disable') and previous is None:
        raise ValueError('Modify/remove requires an existing rule')
    if action == 'restore' and previous is not None:
        raise ValueError('Restore requires an unselected rule; use rollback for a selected rule')
    if action == 'disable' and (historical['commit'] != lifecycle.head_commit(root)
                                or not same_json(historical['configuration'], previous)):
        raise ValueError('Disable requires the exact current rule to be committed at HEAD; commit it or remove it explicitly')
    if action in ('restore', 'rollback'):
        if action == 'restore' and historical['configuration'] is None:
            raise ValueError('The historical adapter does not select this rule')
        if not same_json(configuration, historical['configuration']):
            raise ValueError('Proposed configuration must exactly equal the historical rule configuration')
    if action in LIFECYCLE:
        risks.append(action)
    if action in ('remove', 'disable') or (action == 'rollback' and configuration is None):
        if configuration is not None:
            raise ValueError('Remove requires null proposedConfiguration')
        if previous is None:
            raise ValueError('Rule already equals the historical configuration')
        after = apply_rule(before, name, None)
        if action != 'disable':
            risks.append('remove')
    else:
        if same_json(configuration, previous):
            raise ValueError('Proposal makes no rule change')
        after = apply_rule(before, name, configuration)
        weaker = previous
        if weaker is None and action in ('restore', 'rollback'):
            weaker = lifecycle.last_selected(root, name)
        if weaker is not None:
            risks += field_risks(name, weaker, configuration)
    if not same_json(proposal['proposedPolicy'], after):
        raise ValueError('Only the named rule may change; preserve checker, guidance and other rules')
    if 'rules' not in after and 'checker' not in after:
        raise ValueError('Last rules-only removal needs a separate explicit dune release review')
    if 'rules' in after:
        core.validate_rules(after['rules'])
    effective = previous if configuration is None else configuration
    source_rule = name in core.PYTHON_RULES + ('comments', core.BOUNDARIES)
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
    ready = readiness(root, configuration)
    diff = ''.join(difflib.unified_diff(encoded(before).splitlines(True), encoded(after).splitlines(True),
                                        fromfile='current/.dune-hook.json', tofile='proposed/.dune-hook.json'))
    return {'contractValid': True, 'ruleContractSupported': True, 'enforceable': not ready['blockers'],
            'readiness': ready, 'interpretationVerified': False,
            'configurationApplied': False, 'approvalGranted': False, 'diff': diff,
            'historicalApprovalApplies': False,
            'lifecycle': None if historical is None else {
                'action': action, 'historyCommit': historical['commit'],
                'historicalAdapterSha256': historical['adapterSha256'],
                'restorePoint': historical['commit'] if action == 'disable' else None,
                'approval': 'Git history is evidence of past bytes only; the Core proof must be approved again after any edit'},
            'explicitReviewReasons': {key: proposal['changeReasons'].get(key) for key in risks},
            'prospective': {'violations': violations, 'advisories': advisories, 'unchecked': unchecked,
                            'notExecuted': ['custom checker', 'evidence commands'],
                            'evidenceStatus': 'requires fresh approval-bound evidence after policy edits' if evidence else 'not selected',
                            'scope': 'normal only; run all three modes after an approved policy edit'},
            'discovery': live, 'next': ('Not enforceable here: ' + '; '.join(ready['blockers']) + '. Fix this before applying the edit; '
                                        'once approved, every affected file would be blocked') if ready['blockers'] else 'Review the diff and verification results, authorize the adapter edit, then use dune approve'}
