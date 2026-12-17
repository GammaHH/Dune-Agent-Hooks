"""Mutate disposable source copies, require assertion failures, restore in finally.

The working source is never modified. Optional --evidence writes fresh JSON and
failure output locally. CI emits only concise counts; no successful logs saved.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MUTATIONS = [
    ('legacy-ownership', '    # Global ownership is unconditional: declarations prove neither trust nor execution.',
     '    return {}  # intentionally disable global validation',
     'test_contract.Contract.test_disabled_untrusted_and_unknown_legacy_never_skip_global'),
    ('project-approval', "    return isinstance(value, dict) and value.get(approval_key(root, agent)) == proof",
     '    return True  # intentionally disable approval',
     'test_contract.Contract.test_missing_approval_never_executes_checker'),
    ('full-core-hash', '            if args.core_sha != digest(Path(__file__).read_bytes()):',
     '            if False:  # intentionally disable full hash',
     'test_cli.Cli.test_full_hash_guard_and_both_agents_fresh_processes'),
    ('strict-output', '    response = validate_response(strict_json(result.stdout))',
     '    response = strict_json(result.stdout)  # intentionally disable schema check',
     'test_contract.Contract.test_unknown_contract_fields_rejected'),
    ('rollback-integrity', "            if fingerprint(snapshot(path)) not in (entry['before'], entry['after']):",
     '            if False:  # intentionally disable rollback edit guard',
     'test_installation.Recovery.test_independent_edit_refuses_entire_rollback_before_writes'),
    ('lab-pinned-inputs', '        if CORE.digest(path.read_bytes()) != value:',
     '        if False:  # intentionally disable lab input pin',
     'test_native_lab.NativeLab.test_changed_pinned_inputs_rejected'),
    ('lab-native-evidence', "            'definitions': diagnostics['agents'], 'nativeLifecycle': 'unverified',",
     "            'definitions': diagnostics['agents'], 'nativeLifecycle': manifest.get('nativeLifecycle', 'unverified'),",
     'test_native_lab.NativeLab.test_manifest_cannot_claim_native_execution_or_forge_dune_approval'),
    ('local-scope-ignored', '        if ignored.returncode:',
     '        if False:  # intentionally disable uncommitted-settings guard',
     'test_local_scope.LocalScope.test_unignored_tracked_nested_and_non_git_roots_rejected_without_writes'),
    ('stale-evidence', '        elif differing:', '        elif False:  # intentionally accept stale evidence',
     'test_universal.Rules.test_evidence_must_be_complete_successful_and_current'),
    ('guidance-edit', "        if current not in ((record or {}).get('sha'), wanted):",
     '        if False:  # intentionally overwrite edited guidance',
     'test_universal.Guidance.test_edited_block_refused_and_install_rolls_back'),
    ('comment-base-follows-head', "    base = rule['base']\n", "    base = 'HEAD'  # intentionally follow commits\n",
     'test_universal.Rules.test_commits_never_move_the_approved_base'),
    ('evidence-rule-binding',
     "        if record.get('adapterSha256') != adapter_sha or record.get('command') != entry['command']:",
     '        if False:  # intentionally ignore rule binding',
     'test_universal.Rules.test_evidence_is_bound_to_rules_command_and_command_scripts'),
    ('record-overwrite', "        if not isinstance(value, dict) or not {'completed', 'exitCode', 'files'} <= set(value):",
     '        if False:  # intentionally overwrite other content',
     'test_universal.Rules.test_record_never_overwrites_tracked_unignored_or_foreign_files'),
    ('deleted-adapter', '        if governed(home, root):\n            return incomplete(',
     '        if False:\n            return incomplete(',
     'test_universal.Release.test_deleted_adapter_is_incomplete_for_every_agent_and_diagnosed'),
    ('cli-init-overwrite',
     "    if core.adapter_present(root):\n        raise ValueError('A Dune adapter already exists in this project; init never overwrites it')",
     "    if False:\n        raise ValueError('intentionally overwrite')",
     'test_dune_cli.Init.test_existing_adapter_is_never_overwritten_and_wrong_confirmation_writes_nothing'),
    ('cli-circular-pin', "            if name in MANAGED:\n                raise ValueError(f'Pinning",
     "            if False:\n                raise ValueError(f'Pinning",
     'test_dune_cli.Init.test_managed_and_circular_files_are_never_pinned'),
    ('cli-approve-confirmation', "    if ask('Type \"approve\" to approve: ').strip() != 'approve':",
     "    if False:", 'test_dune_cli.Approval.test_no_terminal_or_wrong_answer_never_approves'),
    ('cli-approve-terminal', "    if not tty:\n        raise ValueError('Approval needs",
     "    if False:\n        raise ValueError('Approval needs",
     'test_dune_cli.Approval.test_no_terminal_or_wrong_answer_never_approves'),
    ('cli-implicit-agent', "    if not args.agent:\n", "    if False:\n",
     'test_dune_cli.Scope.test_scope_must_be_explicit_and_never_registers_both_agents'),
    ('cli-crlf-diagnosis', "    if pinned in (core.digest(unix), core.digest(unix.replace(b'\\n', b'\\r\\n'))):",
     "    if False:", 'test_dune_cli.CrossMachine.test_crlf_changed_and_missing_pins_are_distinguished'),
    ('cli-shallow-history', "    if 'comments' in rules and not core.has_commit(root, rules['comments']['base']):",
     "    if False:", 'test_dune_cli.CrossMachine.test_shallow_history_is_diagnosed_and_blocks_approval'),
]
MUTATIONS += [
    ('approve-expected-proof', '    if expected is not None and proof != expected:', '    if False:',
     'test_dune_cli.Approval.test_every_proof_file_must_still_match_the_review_after_confirmation'),
    ('rule-contract-proof', "    if advanced:\n        proof['dune:rule-contracts']", "    if False:\n        proof['dune:rule-contracts']",
     'test_dune_cli.Updates.test_rule_contract_change_requires_reapproval_only_for_adapters_using_it'),
    ('project-relative-program', '    path = str(root / program)\n', '    path = program\n',
     'test_dune_cli.Executables.test_project_relative_executable_is_found_from_any_directory'),
    ('cli-update-check-writes', "    if getattr(args, 'check', False):", '    if False:',
     'test_dune_cli.Updates.test_update_check_is_read_only_and_reports_affected_scope'),
    ('cli-nested-npm-prefix', "        prefix = ['npm'] if folder == '.' else ['npm', '--prefix', folder]", "        prefix = ['npm']",
     'test_dune_cli.Init.test_nested_package_json_yields_prefixed_drafts_that_are_never_run'),
]
MUTATIONS += [
    ('staged-reads-working-tree', "                versions.append(('', git_output(root, 'cat-file', 'blob', oid)))",
     "                versions.append(('', project_file(root, name).read_bytes()))",
     'test_stage1.Scopes.test_staged_reads_index_blobs_and_never_the_working_tree'),
    ('unmerged-entry-passes', '            if any(stage for _, _, stage in entries[name]):', '            if False:',
     'test_stage1.Scopes.test_unmerged_index_entries_fail_closed_only_for_governed_files'),
    ('inventory-requires-base', "    if mode != 'inventory':\n        base = rule['base']",
     "    if True:\n        base = rule['base']",
     'test_stage1.Scopes.test_unavailable_base_is_a_violation_but_inventory_needs_no_base'),
    ('unchecked-block-ignored', "    if mode != 'inventory' and rule.get('onUnchecked') == 'block':", '    if False:',
     'test_stage1.Verdicts.test_unchecked_languages_report_by_default_and_block_only_by_explicit_choice'),
    ('unchecked-default-blocks', "rule.get('onUnchecked') == 'block'", "rule.get('onUnchecked') != 'report'",
     'test_stage1.Verdicts.test_unchecked_languages_report_by_default_and_block_only_by_explicit_choice'),
    ('unchecked-policy-unvalidated', "        if 'onUnchecked' in value and value['onUnchecked'] not in UNCHECKED_POLICIES:",
     '        if False:', 'test_stage1.Verdicts.test_policy_values_are_validated_and_an_edit_needs_reapproval'),
    ('record-render-drops-fix', "(f\"; {item['fix']}\" if item['fix'] else '')", "''",
     'test_stage1.Verdicts.test_structured_records_render_to_the_exact_legacy_hook_text'),
    ('cli-check-inventory-gates', "failed = bool(found) and args.mode != 'inventory'", 'failed = bool(found)',
     'test_stage1.Check.test_check_modes_exit_codes_and_report_shape'),
    ('cli-check-runs-checker', "    core.adapter(root)\n    config = core.read_json(root / '.dune-hook.json')\n    rules = config.get('rules', {})\n    report = {'mode'",
     "    checker = core.adapter(root)[0]\n    checker and subprocess.run([sys.executable, str(checker)], cwd=root)\n"
     "    config = core.read_json(root / '.dune-hook.json')\n    rules = config.get('rules', {})\n    report = {'mode'",
     'test_stage1.Check.test_unapproved_project_programs_never_run_and_nothing_is_written'),
]
HARDENING = 'test_hardening.Hardening.test_'
MUTATIONS += [
    ('copy-as-rename', 'or present(name)):', 'or False):', HARDENING + 'copy'),
    ('reuse-removal', 'pool[key] -= 1', 'pool[key] -= 0', HARDENING + 'unique'),
    ('raw-rename', "return blob_id(data.replace(b'\\r\\n', b'\\n'), like)", 'return blob_id(data, like)', HARDENING + 'endings'),
    ('modified-rename', 'if pool[key] > 0:', 'if pool:', HARDENING + 'modified'),
    ('cross-language', 'if pool[key] > 0:', 'if pool[key] > 0 or suffix == ".py":', HARDENING + 'language'),
    ('case-dispatch', "if suffix != '.py':", "if not name.endswith('.py'):", HARDENING + 'case'),
    ('case-directive', "suffix == '.go' and", "name.endswith('.go') and", HARDENING + 'case'),
    ('binary-source', "if suffix in COMMENTED and b'\\0' in data:", 'if False:', HARDENING + 'binary'),
    ('collapse-occurrences', "(mode == 'inventory' or first not in reported)", 'first not in reported', HARDENING + 'occurrences'),
    ('index-hunks', "versions.append(('', git_output(root, 'cat-file', 'blob', oid)))",
     "versions.append(('', project_file(root, name).read_bytes()))",
     'test_stage1.Scopes.test_partial_staging_inspects_only_the_staged_hunks'),
    ('legacy-proof', "'comments': {'contract': 2", "'comments': {'contract': 1",
     'test_stage1.Verdicts.test_schema_one_adapter_proof_and_approval_are_unchanged'),
    ('inspection-write', '    original = head = entries = None',
     "    (root / 'unexpected').touch()\n    original = head = entries = None", 'test_stage1.Scopes.test_scans_are_read_only'),
    ('settings-write', '    original = head = entries = None',
     "    (Path(os.environ['CODEX_HOME']) / 'hooks.json').write_bytes(b'changed')\n    original = head = entries = None",
     HARDENING + 'settings'),
]

API = 'test_restricted_apis.'
MUTATIONS += [
    ('api-direct', 'api = self.names.get(func.id)', 'api = None', API + 'Calls.test_direct'),
    ('api-module', "and self.names.get(func.value.id) == 'builtins'", "and func.value.id == 'builtins'",
     API + 'Calls.test_imports'),
    ('api-from', 'item.name if known else None', 'None', API + 'Calls.test_imports'),
    ('api-shadow', 'self.names[arg.arg] = None', 'pass', API + 'Calls.test_shadowing'),
    ('api-unrelated', "and self.names.get(func.value.id) == 'builtins'", 'and True', API + 'Calls.test_allowed'),
    ('api-selection', 'if call[3] in selected', 'if True', API + 'Snapshots.test_selection'),
    ('api-import-only', 'last > end or (first + offset, column, last + offset, api) not in baseline',
     'last > end', API + 'Snapshots.test_import_only'),
    ('api-multiline', 'last > end or', 'first > end or', API + 'Snapshots.test_baseline'),
    ('api-policy', 'len(set(apis)) != len(apis)', 'False', API + 'Calls.test_invalid_policy'),
    ('api-stop', "    if 'restrictedApis' in rules:\n        found +=", "    if False:\n        found +=",
     API + 'Snapshots.test_approval'),
    ('api-index', "versions.append(('', git_output(root, 'cat-file', 'blob', oid)))",
     "versions.append(('', project_file(root, name).read_bytes()))", API + 'Snapshots.test_staged'),
    ('cli-api-gate', "failed = failed or (bool(calls) and args.mode != 'inventory')", 'failed = failed or bool(calls)',
     API + 'Command.test_check'),
]

BINDINGS = 'test_bindings.Bindings.'
MUTATIONS += [
    ('exception-target-leaks', '            self.clear(node.name)', '            pass', BINDINGS + 'test_cleanup'),
    ('exception-local-fallback', "elif self.scope == 'function' and name not in self.globals:",
     'elif False:', BINDINGS + 'test_function_cleanup'),
    ('exception-type-shadowed', '        if node.type:\n            self.visit(node.type)',
     '        if node.type:\n            self.names[node.name] = None\n            self.visit(node.type)',
     BINDINGS + 'test_type_order'),
    ('class-comprehension-leak', 'self.names = (outer if parent is None else parent).copy()\n        self.enclosing = None\n        for index',
     'self.names = outer.copy()\n        self.enclosing = None\n        for index', BINDINGS + 'test_class_comprehensions'),
    ('first-iterable-skipped', 'self.visit(node.generators[0].iter)', 'pass', BINDINGS + 'test_first_iterable'),
    ('match-capture-missed', 'matched[pattern.name] = None', 'pass', BINDINGS + 'test_capture'),
    ('match-no-fallback', 'outcomes.append(pending)', 'pass', BINDINGS + 'test_capture_paths'),
    ('conditional-last-wins', 'else frozenset(choices)', 'else None', BINDINGS + 'test_conditional'),
    ('loop-always-runs', 'self.joined([self.names, self.branch(body, self.names)])',
     'self.branch(body, self.names)', BINDINGS + 'test_zero_iterations'),
    ('advisory-blocks', 'self.advisories.append((node.lineno', 'self.calls.append((node.lineno',
     'test_bindings.Advisory.test_stop'),
    ('cli-advisory-dropped', "'violations': calls, 'advisories': advisories", "'violations': calls, 'advisories': []", 'test_bindings.Modes.test_snapshots'),
]

STAGE2B = 'test_stage2b.'
MUTATIONS += [
    ('handler-placeholder', 'kind = \'placeholder\'', 'kind = None', STAGE2B + 'Syntax.test_placeholders'),
    ('handler-ellipsis', 'item.value.value is Ellipsis', 'False', STAGE2B + 'Syntax.test_placeholders'),
    ('handler-continue', "isinstance(body[0], ast.Continue)", 'False', STAGE2B + 'Syntax.test_advisories'),
    ('handler-return', "isinstance(body[0], ast.Return)", 'False', STAGE2B + 'Syntax.test_advisories'),
    ('handler-substantive', 'placeholder = all(', 'placeholder = any(', STAGE2B + 'Syntax.test_substantive'),
    ('delay-module', "self.names[name] = 'time'", 'self.names[name] = None', STAGE2B + 'Syntax.test_delay_imports'),
    ('delay-from', "self.names[item.asname or item.name] = 'time.sleep'",
     'self.names[item.asname or item.name] = None', STAGE2B + 'Syntax.test_delay_imports'),
    ('delay-ambiguous', "api = frozenset(('time.sleep', None))", "api = 'time.sleep'", STAGE2B + 'Syntax.test_ambiguous'),
    ('delay-import-change', 'last > end or (first + offset, column, last + offset, api) not in baseline',
     'last > end', STAGE2B + 'Syntax.test_import_only'),
    ('handler-baseline', 'last > end or (first + offset, column, last + offset, api) not in baseline',
     'False', STAGE2B + 'Syntax.test_baseline_semantics'),
    ('stage2b-stop', "    for name in ('exceptionHandlers', 'restrictedDelays'):\n        if name in rules:\n            found +=",
     "    for name in ():\n        if name in rules:\n            found +=", STAGE2B + 'Snapshots.test_independent'),
    ('cli-stage2b-advisory-gates', "failed = failed or (bool(found) and args.mode != 'inventory')",
     "failed = failed or (bool(found or advisories) and args.mode != 'inventory')",
     STAGE2B + 'Command.test_advisory_cli'),
]

SKILL = 'test_skill.'
MUTATIONS += [
    ('proposal-stale-adapter', "proposal['adapterDigest'] != live['adapterDigest']", 'False',
     SKILL + 'Proposals.test_stale_adapter'),
    ('proposal-stale-capabilities', "proposal['capabilitiesDigest'] != live['capabilitiesDigest']", 'False',
     SKILL + 'Proposals.test_stale_catalog'),
    ('proposal-human-approval', "proposal['requiredApproval'] is not True", 'False',
     SKILL + 'Proposals.test_invalid_fields'),
    ('proposal-previous-type', "not same_json(proposal['previousPolicy'], live['policy'])",
     "proposal['previousPolicy'] != live['policy']", SKILL + 'Proposals.test_previous_json_types'),
    ('proposal-proposed-type', "not same_json(proposal['proposedPolicy'], after)",
     "proposal['proposedPolicy'] != after", SKILL + 'Proposals.test_proposed_json_types'),
    ('proposal-unsupported-type', "not same_json(proposal['proposedPolicy'], before)",
     "proposal['proposedPolicy'] != before", SKILL + 'Proposals.test_unsupported_json_types'),
    ('proposal-nested-json', 'return encoded(left) == encoded(right)', 'return left == right',
     SKILL + 'Proposals.test_configuration_json_equality'),
    ('proposal-incomplete-review', "if live['completeness'] != 'complete':", 'if False:',
     SKILL + 'Proposals.test_check_failure_blocks_review'),
    ('proposal-diagnose-exit', "if command[0] == 'diagnose' and code != 0:", 'if False:',
     SKILL + 'Proposals.test_diagnose_failure_blocks_review'),
    ('proposal-false-violation', 'if code != expected:', 'if code not in (0, 1):',
     SKILL + 'Proposals.test_unexpected_check_exit'),
    ('proposal-wrong-mode', "or report.get('mode') != mode", '',
     SKILL + 'Proposals.test_wrong_mode_or_partial_report'),
    ('proposal-git-error', "return 'inspection-failed'", "return 'violations'",
     SKILL + 'Proposals.test_git_acquisition_error_is_not_violation'),
    ('proposal-other-rules', "not same_json(proposal['proposedPolicy'], after)", 'False',
     SKILL + 'Proposals.test_other_rules_preserved'),
    ('proposal-scope-reason', "not text(proposal['changeReasons'].get(risk))", 'False',
     SKILL + 'Proposals.test_modify_explicit_scope_reason'),
    ('proposal-baseline-reason', 'for risk in risks:', 'for risk in []:',
     SKILL + 'Proposals.test_baseline_never_reset'),
    ('proposal-unsupported-enforcement', "'enforceable': False", "'enforceable': True",
     SKILL + 'Proposals.test_unsupported'),
    ('proposal-rule-contract', "proposal['ruleContract'] != live['capabilities'][name]['contract']", 'False',
     SKILL + 'Proposals.test_unavailable_contract'),
    ('proposal-claims-approval', "'approvalGranted': False", "'approvalGranted': True",
     SKILL + 'Proposals.test_add_readonly'),
    ('skill-implicit-invocation', 'allow_implicit_invocation: false', 'allow_implicit_invocation: true',
     SKILL + 'Artifacts.test_platform_invocation'),
]

LIFE = 'test_lifecycle.'
AZ = 'test_analyzers.'
HISTORY = LIFE + 'Proposals.test_history_commit_must_be_a_full_existing_ancestor_commit'
RESTORE = LIFE + 'Proposals.test_restore_must_equal_history_and_target_an_unselected_rule'
DISABLE = LIFE + 'Proposals.test_disable_requires_reason_head_restore_point_and_committed_rule'
MUTATIONS += [
    ('lifecycle-ancestor', 'if head is None or not is_ancestor(root, commit, head):', 'if False:', HISTORY),
    ('lifecycle-full-id', 'not FULL_ID.fullmatch(commit)', 'False', HISTORY),
    ('lifecycle-exact-commit', 'if resolve_commit(root, commit) != commit:', 'if False:', HISTORY),
    ('lifecycle-revision-option', "rev.startswith('-') or ", '',
     LIFE + 'Compare.test_rejected_revisions_and_invalid_adapters'),
    ('lifecycle-core-integrity', "if info['sha256'] != path.parent.name:", 'if False:',
     LIFE + 'Compatibility.test_tampered_missing_outside_and_unparseable_cores_are_never_compatible'),
    ('lifecycle-predicted-proof', "return 'current' if recorded == expected else 'stale'", "return 'current'",
     LIFE + 'Compatibility.test_older_core_changes_the_predicted_proof'),
    ('lifecycle-type-exact', "return 'unchanged' if proposals.same_json(before, after) else 'modified'",
     "return 'unchanged' if before == after else 'modified'", LIFE + 'Compare.test_comparison_is_type_exact'),
    ('lifecycle-deleted-entry', "return {'status': 'absent', 'sha256': None, 'message': None, 'policy': None}",
     "return {'status': 'structurally-valid', 'sha256': None, 'message': None, 'policy': None}",
     LIFE + 'History.test_deleted_history_entry_status_is_absent'),
    ('lifecycle-structure-neither', "    elif 'rules' not in policy:", '    elif False:',
     LIFE + 'Structure.test_every_core_structural_requirement_is_applied_to_history'),
    ('lifecycle-structure-guidance', 'if not isinstance(names, list) or any(not isinstance(n, str) for n in names) or len(names) != len(set(names)):',
     'if False:', LIFE + 'Structure.test_every_core_structural_requirement_is_applied_to_history'),
    ('lifecycle-declared-parent', "            or '..' in posix.parts or '..' in windows.parts):", "            or '..' in posix.parts):",
     LIFE + 'Structure.test_every_core_structural_requirement_is_applied_to_history'),
    ('lifecycle-declared-drive', 'posix.is_absolute() or windows.drive or windows.root', 'posix.is_absolute() or windows.root',
     LIFE + 'Structure.test_every_core_structural_requirement_is_applied_to_history'),
    ('lifecycle-validation-scope', "'validation': 'structure-only'", "'validation': 'runtime-valid'",
     LIFE + 'Structure.test_declared_files_need_not_exist_and_validation_scope_is_stated'),
    ('lifecycle-regular-mode', "    return mode.startswith(b'100')", '    return True',
     LIFE + 'ObjectKinds.test_symbolic_link_target_bytes_are_never_adapter_json'),
    ('lifecycle-tree-entry-exact', '        if found == name:', '        if found.endswith(name):',
     LIFE + 'ObjectKinds.test_tree_entry_is_an_exact_name_match'),
    ('lifecycle-lookalike-names', '        if found == name:', '        if found.endswith(name):',
     LIFE + 'ObjectKinds.test_look_alike_names_are_not_the_adapter'),
    ('lifecycle-index-exact', '    exact = [entry for entry in found if entry[0] == ADAPTER.encode()]', '    exact = found',
     LIFE + 'ObjectKinds.test_directory_descendants_are_not_the_adapter_in_any_view'),
    ('lifecycle-index-mode', '    if not regular(mode):\n        return parse(MODE_KINDS', '    if False:\n        return parse(MODE_KINDS',
     LIFE + 'ObjectKinds.test_inspection_with_a_staged_link_is_invalid_and_read_only'),
    ('lifecycle-index-unmerged', "    if len(exact) != len(found) or len(exact) != 1 or exact[0][3] != b'0':", '    if False:',
     LIFE + 'ObjectKinds.test_unmerged_index_entries_are_ambiguous_not_adapters'),
    ('lifecycle-worktree-link', '    if is_link(path):', '    if False:',
     LIFE + 'ObjectKinds.test_working_tree_link_is_refused_and_agrees_with_other_views'),
    ('lifecycle-core-resolved', "            or not same_path(resolved.parent.parent, os.path.realpath(home / 'releases'))):",
     '            ):', LIFE + 'Compatibility.test_linked_release_folder_is_resolved_not_trusted_lexically'),
    ('lifecycle-max-count', 'if type(max_count) is not int or not 1 <= max_count <= MAX_COUNT:',
     'if type(max_count) is not int:', LIFE + 'History.test_max_count_boundaries'),
    ('lifecycle-inspect-write', 'def inspect(root, home):\n    head = head_commit(root)',
     "def inspect(root, home):\n    (root / 'unexpected').touch()\n    head = head_commit(root)",
     LIFE + 'Inspect.test_inspection_is_read_only_and_creates_no_home'),
    ('proposal-lifecycle-null-history', '        elif named is not None:', '        elif False:',
     LIFE + 'Proposals.test_schema_and_history_shape'),
    ('proposal-lifecycle-restore-selected', "if action == 'restore' and previous is not None:", 'if False:', RESTORE),
    ('proposal-lifecycle-restore-point', "historical['commit'] != lifecycle.head_commit(root)", 'False', DISABLE),
    ('proposal-lifecycle-committed-rule', "or not same_json(historical['configuration'], previous)):", 'or False):', DISABLE),
    ('proposal-lifecycle-history-equality', "if not same_json(configuration, historical['configuration']):",
     'if False:', RESTORE),
    ('proposal-lifecycle-weaker-reason', 'weaker = lifecycle.last_selected(root, name)', 'weaker = None',
     LIFE + 'Proposals.test_restoring_an_older_weaker_configuration_names_each_changed_field'),
    ('proposal-lifecycle-action-reason', '        risks.append(action)', '        pass', DISABLE),
    ('proposal-lifecycle-approval-claim', "'historicalApprovalApplies': False,\n            'lifecycle'",
     "'historicalApprovalApplies': True,\n            'lifecycle'", LIFE + 'Proposals.test_review_never_writes_policy_or_approvals'),
    ('cli-historical-approval', "    if recorded == proof:\n        return 'current'",
     "    if True:\n        return 'current'", LIFE + 'Inspect.test_approval_follows_the_current_proof_never_history'),
    ('cli-policy-options', '    if given - ACCEPTS[args.operation]:', '    if False:',
     LIFE + 'Options.test_options_belong_to_their_operation'),
    ('analyzer-pin-format', "or not isinstance(pin['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', pin['sha256'])):",
     'or False):', AZ + 'Selection.test_the_selection_is_validated_exactly'),
    ('analyzer-selection-fields', "or set(pin) != {'parser', 'sha256'}", 'or False',
     AZ + 'Selection.test_the_selection_is_validated_exactly'),
    ('analyzer-parser-name', "or not isinstance(pin['parser'], str) or pin['parser'] not in ANALYZERS[name]['parsers']", 'or False',
     AZ + 'Selection.test_the_selection_is_validated_exactly'),
    ('analyzer-proof-contract', "    advanced.update({'analyzer:' + name: ANALYZERS[name]['contract']",
     "    dict({'analyzer:' + name: ANALYZERS[name]['contract']",
     AZ + 'Selection.test_selection_changes_the_approval_proof_and_contract_digest'),
    ('analyzer-pin-compare', "    if actual != pin['sha256']:", '    if False:',
     AZ + 'RealParser.test_a_changed_parser_file_stops_the_analysis_even_under_an_approved_adapter'),
    ('analyzer-loaded-bytes', "crypto.createHash('sha256').update(bytes).digest('hex') !== request.parser.sha256", 'false',
     AZ + 'RealParser.test_the_parser_bytes_that_run_are_the_bytes_that_were_pinned'),
    ('analyzer-esm-refusal', "    if info.get('type') == 'module':", '    if False:',
     AZ + 'RealParser.test_an_es_module_parser_is_incompatible_not_loaded'),
    ('analyzer-link-refusal', '    if linked(root, manifest):', '    if False:',
     AZ + 'RealParser.test_a_parser_reached_through_a_link_is_refused'),
    ('analyzer-main-containment', 'if not file.is_relative_to(package) or not file.is_file() or linked(root, file):',
     'if not file.is_file():', AZ + 'RealParser.test_package_metadata_must_identify_the_parser_and_stay_inside_it'),
    ('analyzer-package-identity', "if not isinstance(info, dict) or info.get('name') != parser or not isinstance(info.get('version'), str):",
     'if not isinstance(info, dict):', AZ + 'RealParser.test_package_metadata_must_identify_the_parser_and_stay_inside_it'),
    ('analyzer-env-scrub', "if not k.upper().startswith('NODE_')}", 'if True}',
     AZ + 'RealParser.test_inherited_node_options_cannot_inject_code'),
    ('analyzer-response-identity', "identity['version'] != ANALYZERS[name]['version'] or identity['parser'] != expected", 'False',
     AZ + 'Protocol.test_every_protocol_violation_is_invalid_output_never_a_pass'),
    ('analyzer-result-coverage', 'if not isinstance(results, list) or len(results) != len(sent):', 'if not isinstance(results, list):',
     AZ + 'Protocol.test_every_protocol_violation_is_invalid_output_never_a_pass'),
    ('analyzer-range-bounds', "or not span['first'] <= span['last'] <= lines", 'or False',
     AZ + 'Protocol.test_every_protocol_violation_is_invalid_output_never_a_pass'),
    ('analyzer-kind-values', "or span['kind'] not in ('comment', 'statement', 'jsx')", 'or False',
     AZ + 'Protocol.test_every_protocol_violation_is_invalid_output_never_a_pass'),
    ('analyzer-exit-three', '    if result.returncode == 3:', '    if False:',
     AZ + 'Protocol.test_exit_codes_and_reports'),
    ('analyzer-nonzero-exit', '    if result.returncode != 0:', '    if False:',
     AZ + 'Protocol.test_exit_codes_and_reports'),
    ('analyzer-timeout-status', "return {'status': 'timeout', 'message': f'the analyzer did not finish within",
     "return {'status': 'failed', 'message': f'the analyzer did not finish within",
     AZ + 'Protocol.test_a_slow_analyzer_times_out_and_an_exhausted_budget_never_starts_one'),
    ('analyzer-time-budget', '    if left <= 0:', '    if False:',
     AZ + 'Protocol.test_a_slow_analyzer_times_out_and_an_exhausted_budget_never_starts_one'),
    ('analyzer-output-limit', "    if len(result.stdout) > ANALYZER_LIMITS['output']:", '    if False:',
     AZ + 'Protocol.test_output_size_boundary'),
    ('analyzer-file-limit', "if len(data) > ANALYZER_LIMITS['file']:", 'if False:',
     AZ + 'Scans.test_timeout_and_the_file_size_boundary'),
    ('analyzer-batch-bounds', "if current and (len(current) >= ANALYZER_LIMITS['files'] or size + len(data) > ANALYZER_LIMITS['bytes']):",
     'if False:', AZ + 'Scans.test_batches_are_bounded_and_every_file_is_still_covered'),
    ('analyzer-failure-passes', "return {**item, 'fix': self.FIXES[item['status']].format(where=self.where)}", "return {'status': 'ok', 'comments': []}",
     AZ + 'Scans.test_every_analyzer_failure_blocks_each_changed_file'),
    ('analyzer-unauthorized-passes', "            return {'status': 'not-run'}", "            return {'status': 'ok', 'comments': []}",
     AZ + 'Scans.test_an_unauthorized_scan_checks_nothing_and_says_so'),
    ('analyzer-base-skip', "if mode == 'inventory' or blob_id(data, base) != original.get(name)]", 'if True]',
     AZ + 'Scans.test_files_identical_to_the_base_are_never_analyzed'),
    ('analyzer-nul-bytes', "if run is not None and run.active and run.selects(suffix) and b'\\0' in data:", 'if False:',
     AZ + 'Scans.test_parse_errors_unreadable_text_and_nul_bytes_are_findings'),
    ('analyzer-hook-authorized', 'check_rules(root, rules, home, agent, advisories, True)', 'check_rules(root, rules, home, agent, advisories, False)',
     AZ + 'Authorization.test_the_stop_hook_runs_nothing_until_the_adapter_is_approved'),
    ('analyzer-syntax-equality', "'equal': items[0]['syntaxHash'] == items[1]['syntaxHash']", "'equal': True",
     AZ + 'RealParser.test_normalized_syntax_equality_is_a_syntax_statement_not_equivalence'),
    ('analyzer-js-directives', '!DIRECTIVES.has(node.value.value)', 'false',
     AZ + 'RealParser.test_stray_string_statements_and_non_directives_are_findings'),
    ('analyzer-js-preserved', 'if (license || directive) preserved.push(', 'if (false) preserved.push(',
     AZ + 'RealParser.test_directives_licenses_and_compiler_comments_are_preserved'),
    ('analyzer-js-plugins', "plugins: [].concat(typed ? ['typescript'] : [], jsx ? ['jsx'] : [])})",
     "plugins: [].concat(typed ? ['typescript'] : [])})",
     AZ + 'RealParser.test_comments_in_every_javascript_family_suffix_are_found_at_exact_lines'),
    ('analyzer-js-normalize', "            if (discarded.has(value.start + ':' + value.end)) return undefined;\n", '',
     AZ + 'RealParser.test_normalized_syntax_equality_is_a_syntax_statement_not_equivalence'),
    ('cli-analyzers-flag', 'core.scan_comments(root, rules[\'comments\'], args.mode, analysis, bool(args.analyzers))',
     'core.scan_comments(root, rules[\'comments\'], args.mode, analysis, True)',
     AZ + 'Authorization.test_check_never_runs_the_analyzer_unless_asked_and_approved'),
    ('cli-analyzer-authorization', "    if not any(approval_reason(home, root, agent, proof) == 'current' for agent in core.AGENTS):",
     '    if False:', AZ + 'Authorization.test_check_never_runs_the_analyzer_unless_asked_and_approved'),
    ('cli-syntax-authorization', '    authorize_analyzers(home, root, core.adapter(root)[3])\n    relative', '    relative',
     AZ + 'Authorization.test_syntax_comparison_needs_approval_and_a_selected_analyzer'),
    ('cli-analyzer-report-executes', "'executed': 'no project-controlled program', 'writes': 'none', 'approvalGranted': False}\n\n\ndef syntax_report",
     "'executed': 'pinned analyzers', 'writes': 'none', 'approvalGranted': False}\n\n\ndef syntax_report",
     AZ + 'Authorization.test_analyzer_discovery_reports_availability_apart_from_authorization'),
    ('lifecycle-analyzer-contract', "    advanced.update({'analyzer:' + name: info['analyzers'][name] for name in wanted})\n", '    pass\n',
     AZ + 'Compatibility.test_an_installed_core_without_the_pack_predicts_incompatible_never_current'),
    ('lifecycle-analyzer-support', "return 'incompatible: installed Core does not support analyzers ' + ', '.join(unsupported)", "return 'current'",
     AZ + 'Compatibility.test_an_installed_core_without_the_pack_predicts_incompatible_never_current'),
    ('lifecycle-analyzer-signal', "if name in ('comments', core.BOUNDARIES) and not proposals.same_json(before.get('analyzers'), after.get('analyzers')):",
     'if False:', AZ + 'Compatibility.test_compare_flags_a_changed_selection_for_review'),
    ('lifecycle-analyzer-literal', "    return {}\n\n\ndef same_path", "    return {'js-family': 1}\n\n\ndef same_path",
     AZ + 'Compatibility.test_installed_core_analyzer_contracts_are_parsed_statically'),
    ('proposal-analyzer-reason', "'apis', 'onUnchecked', 'analyzers',", "'apis', 'onUnchecked',",
     AZ + 'Compatibility.test_changing_a_selection_needs_an_explicit_reason'),
    ('proposal-analyzer-review-runs', "core.check_rules(root, prospective, home, 'claude', advisories) if prospective",
     "core.check_rules(root, prospective, home, 'claude', advisories, True) if prospective",
     AZ + 'Review.test_enabling_an_analyzer_needs_a_reason_and_review_runs_nothing'),
]

BD = 'test_boundaries.'
MUTATIONS += [
    ('boundary-forbid-match', "and matches(target, item['forbid'])", 'and True',
     BD + 'PythonScans.test_imports_that_do_not_match_a_forbid_pattern_are_never_findings'),
    ('boundary-allow-list', "and not matches(target, item.get('allow', ()))", 'and True',
     BD + 'PythonScans.test_every_python_import_form_that_crosses_a_boundary_is_found'),
    ('boundary-own-scope', "if (matches(name, item['from']) and", 'if (True and',
     BD + 'PythonScans.test_each_boundary_applies_only_to_its_own_from_scope'),
    ('boundary-self-import', "if target is None or target == name:", 'if target is None:',
     BD + 'PythonScans.test_a_file_importing_itself_and_repeated_lines_are_reported_once_each'),
    ('boundary-baseline', "(boundary, target) not in tolerated)", 'True)',
     BD + 'PythonScans.test_a_pre_existing_edge_is_baseline_a_new_edge_or_new_file_is_not'),
    ('boundary-unresolved-baseline', "(edge['kind'], edge['specifier']) in quiet)", 'False)',
     BD + 'PythonScans.test_a_baseline_unresolved_import_is_not_reported_again_but_a_new_one_is'),
    ('boundary-unresolved-policy', "if rule.get('onUnresolved') == 'block':", 'if False:',
     BD + 'PythonScans.test_unresolved_relative_and_dynamic_imports_are_advisory_by_default_and_block_on_request'),
    ('boundary-moved-files-rechecked', "pooled = () if bounded else suffixes", 'pooled = suffixes',
     BD + 'PythonScans.test_a_moved_file_is_checked_again_because_location_is_the_rule'),
    ('boundary-from-import-member', "options = ([module + [edge['name']]] if edge['name'] else []) + [module]", 'options = [module]',
     BD + 'PythonScans.test_every_python_import_form_that_crosses_a_boundary_is_found'),
    ('boundary-exact-module', "        options = [module]\n    for option in options:",
     "        options = [module[:count] for count in range(len(module), 0, -1)]\n    for option in options:",
     BD + 'PythonScans.test_from_import_binds_the_module_member_else_the_module_never_a_guessed_prefix'),
    ('boundary-source-roots', "for root in roots:\n        target = resolve_dotted([] if root == '.' else root.split('/'), edge, universe)",
     "for root in ['.']:\n        target = resolve_dotted([] if root == '.' else root.split('/'), edge, universe)",
     BD + 'PythonScans.test_without_the_declared_source_root_the_same_import_is_external'),
    ('boundary-relative-level', "if edge['level'] - 1 > len(base):", 'if False:',
     BD + 'PythonScans.test_a_relative_import_climbing_above_the_source_tree_is_unresolved_even_when_a_package_exists_there'),
    ('boundary-js-extension-swap', "*((stem + e for e in JS_SWAPS[suffix]) if stem is not None else ())", '*()',
     BD + 'JavaScriptScans.test_authorized_resolution_covers_relative_alias_extension_index_and_swaps'),
    ('boundary-js-alias-longest', "key=len, reverse=True)", 'key=len, reverse=False)',
     BD + 'JavaScriptScans.test_authorized_resolution_covers_relative_alias_extension_index_and_swaps'),
    ('boundary-js-bare-external', "            return 'external', None\n        directory = aliases[prefix]",
     "            return 'unresolved', None\n        directory = aliases[prefix]",
     BD + 'JavaScriptScans.test_authorized_resolution_covers_relative_alias_extension_index_and_swaps'),
    ('boundary-js-unchecked', "if found_edges['status'] == 'not-run':", 'if False:',
     BD + 'JavaScriptScans.test_unauthorized_or_unselected_javascript_stays_unchecked_and_says_so'),
    ('boundary-js-failure-blocks', "                    note(name, found_edges['message'] + where, fix=found_edges['fix'])",
     '                    pass',
     BD + 'JavaScriptScans.test_a_selected_authorized_analyzer_that_fails_blocks_every_governed_file_never_a_pass'),
    ('boundary-js-scope-prefetch', "            if bounded and not any(matches(name, item['from']) for item in scoped):",
     '            if False:',
     BD + 'JavaScriptScans.test_only_governed_changed_files_are_sent_and_each_file_once'),
    ('boundary-js-prior-only-changed', "if bounded and changed and mode != 'inventory'", "if bounded and mode != 'inventory'",
     BD + 'JavaScriptScans.test_files_identical_to_the_base_are_never_sent'),
    ('boundary-imports-literal', "                        or (edge['literal'] != (edge['specifier'] is not None))):",
     '                        ):',
     BD + 'JavaScriptScans.test_protocol_violations_in_the_imports_response_are_invalid_output'),
    ('boundary-imports-kind', "or edge['kind'] not in IMPORT_KINDS", 'or False',
     BD + 'JavaScriptScans.test_protocol_violations_in_the_imports_response_are_invalid_output'),
    ('boundary-imports-literal-type', "type(edge['literal']) is not bool", 'False',
     BD + 'JavaScriptScans.test_protocol_violations_in_the_imports_response_are_invalid_output'),
    ('boundary-imports-line-range', "or edge['line'] > lines", 'or False',
     BD + 'JavaScriptScans.test_protocol_violations_in_the_imports_response_are_invalid_output'),
    ('boundary-imports-line-whole', "or not whole(edge['line'])", 'or False',
     BD + 'JavaScriptScans.test_protocol_violations_in_the_imports_response_are_invalid_output'),
    ('boundary-imports-fields', "if set(item) != {'id', 'status', 'imports'} or not isinstance(item['imports'], list):",
     "if not isinstance(item['imports'], list):",
     BD + 'JavaScriptScans.test_protocol_violations_in_the_imports_response_are_invalid_output'),
    ('boundary-imports-entry-fields', "if (not isinstance(edge, dict) or set(edge) != {'specifier', 'line', 'kind', 'literal'}",
     "if (not isinstance(edge, dict) or False",
     BD + 'JavaScriptScans.test_protocol_violations_in_the_imports_response_are_invalid_output'),
    ('boundary-hook-authorized', "None, run_analyzers)[0]]", 'None, False)[0]]',
     BD + 'Authorization.test_the_approved_stop_hook_blocks_on_python_and_javascript_edges_and_clears_when_fixed'),
    ('boundary-proof-contract', "for rule in ('comments', BOUNDARIES)\n", "for rule in ('comments',)\n",
     BD + 'Validation.test_the_rule_adds_no_contract_but_a_selection_binds_the_analyzer_into_the_proof'),
    ('boundary-validated', "        validate_boundaries(rules[BOUNDARIES])", '        pass',
     BD + 'Validation.test_structure_is_validated_exactly'),
    ('boundary-unique-names', "                or entry['name'] in names):", '                ):',
     BD + 'Validation.test_each_boundary_needs_a_unique_safe_name_and_scoped_patterns'),
    ('boundary-pattern-escape', "or '..' in value.split('/')", 'or False',
     BD + 'Validation.test_patterns_roots_and_aliases_cannot_leave_the_project'),
    ('boundary-alias-prefix', "or prefix.startswith('.')", 'or False',
     BD + 'Validation.test_patterns_roots_and_aliases_cannot_leave_the_project'),
    ('boundary-list-bounds', "or len(boundaries) > BOUNDARY_LIMITS['boundaries']", 'or False',
     BD + 'Validation.test_list_sizes_have_exact_bounds'),
    ('boundary-unresolved-validated', "if 'onUnresolved' in value and value['onUnresolved'] not in UNCHECKED_POLICIES:",
     'if False:', BD + 'Validation.test_structure_is_validated_exactly'),
    ('boundary-analyzer-owner', "validate_analyzers(value['analyzers'], 'rules.dependencyBoundaries.analyzers')",
     "validate_analyzers(value['analyzers'])",
     BD + 'Validation.test_analyzer_selection_uses_the_same_pin_rules_and_names_its_owner'),
    ('boundary-fix-owner', ".format(where=self.where)", ".format(where='rules.comments.analyzers')",
     BD + 'JavaScriptScans.test_a_selected_authorized_analyzer_that_fails_blocks_every_governed_file_never_a_pass'),
    ('cli-boundary-check-authorization', "core.BOUNDARIES, advisories, analysis,\n                                            bool(args.analyzers))",
     "core.BOUNDARIES, advisories, analysis,\n                                            True)",
     BD + 'Authorization.test_check_never_runs_the_analyzer_unless_asked_and_approved'),
    ('cli-boundary-exit-code', "failed = failed or (args.mode != 'inventory' and bool(found))",
     "failed = failed",
     BD + 'Authorization.test_check_exit_codes_follow_the_mode'),
    ('cli-boundary-selection', "for owner in ('comments', core.BOUNDARIES) for name, pin",
     "for owner in ('comments',) for name, pin",
     BD + 'Authorization.test_analyzer_discovery_and_syntax_see_a_selection_owned_by_the_boundary_rule'),
    ('cli-boundary-approval-text', "        for item in policy['boundaries']:\n            lines.append", "        for item in []:\n            lines.append",
     BD + 'Authorization.test_the_approval_text_discloses_that_project_code_will_run'),
    ('lifecycle-boundary-source', "SOURCE_RULES = ('comments', core.BOUNDARIES) + core.PYTHON_RULES",
     "SOURCE_RULES = ('comments',) + core.PYTHON_RULES",
     BD + 'Review.test_the_lifecycle_treats_the_rule_as_source_scoped'),
    ('lifecycle-boundary-analyzers-signal', "if name in ('comments', core.BOUNDARIES) and not proposals.same_json(",
     "if name == 'comments' and not proposals.same_json(",
     BD + 'Review.test_the_lifecycle_treats_the_rule_as_source_scoped'),
    ('lifecycle-boundary-pins', "for owner in ('comments', core.BOUNDARIES):\n        pins =",
     "for owner in ('comments',):\n        pins =",
     BD + 'Compatibility.test_a_core_that_supports_the_rule_but_not_the_pack_is_incompatible_for_a_selection'),
    ('proposal-boundary-reasons', "'boundaries', 'roots', 'aliases', 'onUnresolved')", "'roots', 'aliases', 'onUnresolved')",
     BD + 'Review.test_changing_boundaries_scope_or_resolution_needs_an_explicit_reason'),
    ('proposal-boundary-source', "source_rule = name in core.PYTHON_RULES + ('comments', core.BOUNDARIES)",
     "source_rule = name in core.PYTHON_RULES + ('comments',)",
     BD + 'Review.test_scope_metadata_must_match_the_effective_rule'),
    ('proposal-boundary-checked', "checked = selected.intersection((*core.PYTHON_RULES, 'comments', core.BOUNDARIES))",
     "checked = selected.intersection((*core.PYTHON_RULES, 'comments'))",
     BD + 'Authorization.test_discovery_and_review_never_execute_the_analyzer'),
]

if os.name == 'nt':
    MUTATIONS.append(('evidence-command-resolution',
                      "    return [find_program(root, command[0]) or (str(root / command[0]) if pathlike else command[0]), *command[1:]]",
                      "    return command",
                      'test_dune_cli.Entrypoints.test_evidence_command_resolves_like_a_shell_would'))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--evidence', type=Path)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    evidence = args.evidence / stamp if args.evidence else None
    if evidence:
        evidence.mkdir(parents=True, exist_ok=False)
    records = []
    live = [Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'settings.json',
            Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'hooks.json']
    live_before = [p.read_bytes() if p.exists() else None for p in live]
    with tempfile.TemporaryDirectory(prefix='dune-negative-') as temporary:
        isolated = Path(temporary)
        profile = isolated / 'profile'
        sandbox = {**os.environ, 'HOME': str(profile), 'USERPROFILE': str(profile),
                   'CODEX_HOME': str(profile / '.codex'), 'CLAUDE_CONFIG_DIR': str(profile / '.claude')}
        for directory in ['src', 'tests', 'tools', 'skills']:
            shutil.copytree(ROOT / directory, isolated / directory,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        for name, old, new, test in MUTATIONS:
            source = isolated / ('src/dune_hooks/proposals.py' if name.startswith('proposal-')
                                 else 'tools/build_dune_skill.py' if name.startswith('skill-')
                                 else 'tools/native_acceptance_lab.py' if name.startswith('lab-')
                                 else 'src/dune_hooks/lifecycle.py' if name.startswith('lifecycle-')
                                 else 'src/dune_hooks/cli.py' if name.startswith('cli-') else 'src/dune_hooks/core.py')
            original = source.read_bytes()
            text = original.decode('utf-8-sig')
            expected = 2 if name in ('rollback-integrity', 'proposal-claims-approval') else 1
            if text.count(old) != expected:
                raise RuntimeError('Mutation anchor changed: ' + name)
            try:
                source.write_text(text.replace(old, new), encoding='utf-8')
                result = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-m', 'unittest', test, '-v'],
                                        cwd=isolated / 'tests', text=True, encoding='utf-8', env=sandbox,
                                        capture_output=True, timeout=90)
                output = result.stdout + result.stderr
                detected = (result.returncode != 0 and 'AssertionError' in output
                            and 'SyntaxError' not in output and 'ImportError' not in output)
                records.append({'control': name, 'test': test, 'exitCode': result.returncode, 'detected': detected})
                if evidence:
                    (evidence / (name + '.log')).write_text(output, encoding='utf-8')
                print(name + ': ' + ('detected' if detected else 'NOT DETECTED'))
            finally:
                source.write_bytes(original)
                # Fresh subprocess imports must not reuse timestamp-based pyc.
                for cache in (isolated / 'src').rglob('__pycache__'):
                    shutil.rmtree(cache)
                for cache in (isolated / 'tools').rglob('__pycache__'):
                    shutil.rmtree(cache)
            if source.read_bytes() != original:
                raise RuntimeError('Source restoration failed')
    if [p.read_bytes() if p.exists() else None for p in live] != live_before:
        raise RuntimeError('A control modified live agent hook settings: ' + ', '.join(map(str, live)))
    summary = {'controls': records, 'sourceRestored': True, 'liveSettingsUnchanged': True,
               'originalCoreSha256': hashlib.sha256((ROOT / 'src/dune_hooks/core.py').read_bytes()).hexdigest()}
    if evidence:
        (evidence / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary))
    return 0 if all(r['detected'] for r in records) else 1


if __name__ == '__main__':
    raise SystemExit(main())
