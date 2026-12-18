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
    ('cli-check-runs-checker', "    snapshot = core.adapter_snapshot(root)\n    config = snapshot.config\n    rules = snapshot.rules\n    report = {'mode'",
     "    snapshot = core.adapter_snapshot(root)\n    snapshot.checker and subprocess.run([sys.executable, str(snapshot.checker)], cwd=root)\n"
     "    config = snapshot.config\n    rules = snapshot.rules\n    report = {'mode'",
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
    ('analyzer-output-limit', "    if result.status == 'overflow' or len(result.stdout) > ANALYZER_LIMITS['output']:", '    if False:',
     AZ + 'Protocol.test_output_size_boundary'),
    ('analyzer-file-limit', "if len(data) > ANALYZER_LIMITS['file']:", 'if False:',
     AZ + 'Scans.test_timeout_and_the_file_size_boundary'),
    ('analyzer-batch-bounds', "if current and (len(current) >= ANALYZER_LIMITS['files'] or size + weight > ANALYZER_LIMITS['bytes']):",
     'if False:', AZ + 'Scans.test_batches_are_bounded_and_every_file_is_still_covered'),
    ('analyzer-failure-passes', "return {**item, 'fix': self.FIXES[item['status']]}", "return {'status': 'ok', 'comments': []}",
     AZ + 'Scans.test_every_analyzer_failure_blocks_each_changed_file'),
    ('analyzer-unauthorized-passes', "            return {'status': 'not-run'}", "            return {'status': 'ok', 'comments': []}",
     AZ + 'Scans.test_an_unauthorized_scan_checks_nothing_and_says_so'),
    ('analyzer-base-skip', "(mode == 'inventory' or blob_id(data, base) != original.get(name))", 'True',
     AZ + 'Scans.test_files_identical_to_the_base_are_never_analyzed'),
    ('analyzer-nul-bytes', "if run is not None and run.active and run.selects(suffix) and b'\\0' in data:", 'if False:',
     AZ + 'Scans.test_parse_errors_unreadable_text_and_nul_bytes_are_findings'),
    ('analyzer-hook-authorized', 'check_rules(root, rules, home, agent, advisories, True, snapshot_guard(root, snapshot))',
     'check_rules(root, rules, home, agent, advisories, False, snapshot_guard(root, snapshot))',
     AZ + 'Authorization.test_the_stop_hook_runs_nothing_until_the_adapter_is_approved'),
    ('analyzer-syntax-equality', "'equal': items[0]['syntaxHash'] == items[1]['syntaxHash']", "'equal': True",
     AZ + 'RealParser.test_normalized_syntax_equality_is_a_syntax_statement_not_equivalence'),
    ('analyzer-js-directives', '!DIRECTIVES.has(node.value.value)', 'false',
     AZ + 'RealParser.test_stray_string_statements_and_non_directives_are_findings'),
    ('analyzer-js-preserved', 'if (license || directive) preserved.push(', 'if (false) preserved.push(',
     AZ + 'RealParser.test_directives_licenses_and_compiler_comments_are_preserved'),
    ('analyzer-js-plugins', "jsx ? ['jsx'] : [])};", "[])};",
     AZ + 'RealParser.test_comments_in_every_javascript_family_suffix_are_found_at_exact_lines'),
    ('analyzer-js-normalize', "            if (discarded.has(value.start + ':' + value.end)) return undefined;\n", '',
     AZ + 'RealParser.test_normalized_syntax_equality_is_a_syntax_statement_not_equivalence'),
    ('cli-analyzers-flag', 'analysis, bool(args.analyzers),', 'analysis, True,',
     AZ + 'Authorization.test_check_never_runs_the_analyzer_unless_asked_and_approved'),
    ('cli-analyzer-authorization', "    if not any(approval_reason(home, root, agent, proof) == 'current' for agent in core.AGENTS):",
     '    if False:', AZ + 'Authorization.test_check_never_runs_the_analyzer_unless_asked_and_approved'),
    ('cli-syntax-authorization', '    authorize_analyzers(home, root, snapshot.proof)\n    relative', '    relative',
     AZ + 'Authorization.test_syntax_comparison_needs_approval_and_a_selected_analyzer'),
    ('cli-analyzer-report-executes', "'executed': 'no project-controlled program', 'writes': 'none', 'approvalGranted': False}\n\n\ndef syntax_report",
     "'executed': 'pinned analyzers', 'writes': 'none', 'approvalGranted': False}\n\n\ndef syntax_report",
     AZ + 'Authorization.test_analyzer_discovery_reports_availability_apart_from_authorization'),
    ('lifecycle-analyzer-contract', "    advanced.update({'analyzer:' + name: info['analyzers'][name] for name in wanted})\n", '    pass\n',
     AZ + 'Compatibility.test_an_installed_core_without_the_pack_predicts_incompatible_never_current'),
    ('lifecycle-analyzer-support', "return 'incompatible: installed Core does not support analyzers ' + ', '.join(unsupported)", "return 'current'",
     AZ + 'Compatibility.test_an_installed_core_without_the_pack_predicts_incompatible_never_current'),
    ('lifecycle-analyzer-signal', "if name == 'comments' and not proposals.same_json(before.get('analyzers'), after.get('analyzers')):",
     'if False:', AZ + 'Compatibility.test_compare_flags_a_changed_selection_for_review'),
    ('lifecycle-analyzer-literal', "    return {}\n\n\ndef same_path", "    return {'js-family': 1}\n\n\ndef same_path",
     AZ + 'Compatibility.test_installed_core_analyzer_contracts_are_parsed_statically'),
    ('proposal-analyzer-reason', "'apis', 'onUnchecked', 'analyzers')", "'apis', 'onUnchecked')",
     AZ + 'Compatibility.test_changing_a_selection_needs_an_explicit_reason'),
    ('proposal-analyzer-review-runs', "core.check_rules(root, prospective, home, 'claude', advisories) if prospective",
     "core.check_rules(root, prospective, home, 'claude', advisories, True) if prospective",
     AZ + 'Review.test_enabling_an_analyzer_needs_a_reason_and_review_runs_nothing'),
    ('analyzer-snapshot-single-read', 'digest(raw if path == config_path else path.read_bytes())', 'digest(path.read_bytes())',
     AZ + 'Snapshots.test_one_read_of_the_adapter_serves_parsing_validation_and_proof'),
    ('analyzer-snapshot-guard-bytes', '        if current != snapshot.raw:', '        if False:',
     AZ + 'Snapshots.test_the_stop_hook_starts_no_analyzer_when_the_adapter_changes_after_its_snapshot'),
    ('analyzer-snapshot-guard-call', '    if guard is not None:\n        guard()\n', '    if False:\n        guard()\n',
     AZ + 'Snapshots.test_the_stop_hook_starts_no_analyzer_when_the_adapter_changes_after_its_snapshot'),
    ('analyzer-snapshot-stop', 'advisories, True, snapshot_guard(root, snapshot))', 'advisories, True, None)',
     AZ + 'Snapshots.test_the_stop_hook_starts_no_analyzer_when_the_adapter_changes_after_its_snapshot'),
    ('cli-snapshot-check', 'core.snapshot_guard(root, snapshot) if args.analyzers else None', 'None',
     AZ + 'Snapshots.test_check_analyzers_starts_no_analyzer_when_the_adapter_changes_after_its_snapshot'),
    ('cli-snapshot-syntax', "                                 core.snapshot_guard(root, snapshot))", "                                 None)",
     AZ + 'Snapshots.test_syntax_comparison_starts_no_analyzer_when_the_adapter_changes_after_its_snapshot'),
    ('analyzer-deletion-first', '            result = None\n            if suffix in UNCHECKED:',
     '            if lines == set():\n                continue\n            result = None\n            if suffix in UNCHECKED:',
     AZ + 'DeletionOnly.test_every_analyzer_failure_blocks_a_deletion_only_change'),
    ('analyzer-deletion-staged', '            result = None\n            if suffix in UNCHECKED:',
     '            if lines == set():\n                continue\n            result = None\n            if suffix in UNCHECKED:',
     AZ + 'DeletionOnly.test_the_same_failures_block_staged_deletions'),
    ('analyzer-deletion-parse', '            result = None\n            if suffix in UNCHECKED:',
     '            if lines == set():\n                continue\n            result = None\n            if suffix in UNCHECKED:',
     AZ + 'DeletionOnly.test_a_deletion_that_leaves_an_unparsable_file_is_a_parse_error'),
    ('analyzer-loader-ambient', 'vm.createContext(Object.create(null))', 'vm.createContext({process: process, Buffer: Buffer})',
     AZ + 'SingleFileLoader.test_the_parser_sees_no_process_or_buffer_globals'),
    ('analyzer-loader-init', "    if (guarded.refusals()) return failure('incompatible', 'the parser file tried to load other modules (' + guarded.refusals() + '); only the one pinned file may load');\n    if (!parser",
     "    if (!parser", AZ + 'SingleFileLoader.test_a_refused_load_swallowed_during_initialization_is_still_reported'),
    ('analyzer-loader-parse', "    if (guarded.refusals()) return failure('incompatible', 'the parser file tried to load other modules (' + guarded.refusals() + ') while parsing",
     "    if (false) return failure('incompatible', 'the parser file tried to load other modules (' + guarded.refusals() + ') while parsing",
     AZ + 'SingleFileLoader.test_loading_a_module_while_parsing_is_refused'),
    ('analyzer-loader-swallowed', "    if (guarded.refusals()) return failure('incompatible', 'the parser file tried to load other modules (' + guarded.refusals() + ') while parsing",
     "    if (false) return failure('incompatible', 'the parser file tried to load other modules (' + guarded.refusals() + ') while parsing",
     AZ + 'SingleFileLoader.test_a_refused_load_that_the_parser_swallows_is_still_reported'),
    ('analyzer-loader-refusal', "log.push(String(id)); throw new Error('module loading is refused: ' + String(id));", "return {};",
     AZ + 'SingleFileLoader.test_loading_a_project_file_next_to_the_parser_is_refused'),
    ('analyzer-source-types', "SOURCE_TYPES[extension] || 'unambiguous'", "'unambiguous'",
     AZ + 'RealParser.test_every_extension_parses_with_its_own_module_format_and_typescript_rules'),
    ('analyzer-typed-extensions', "[strictTyped ? ['typescript', {disallowAmbiguousJSXLike: true}] : 'typescript']", "['typescript']",
     AZ + 'RealParser.test_every_extension_parses_with_its_own_module_format_and_typescript_rules'),
    ('analyzer-mts-syntax', "extension === '.mts' && (node.type === 'TSExportAssignment' ||", "extension === '.mts' && (false ||",
     AZ + 'RealParser.test_module_format_violations_say_which_extension_forbids_them'),
    ('analyzer-cts-meta', "extension === '.cts' && node.type === 'MetaProperty'", "false && node.type === 'MetaProperty'",
     AZ + 'RealParser.test_module_format_violations_say_which_extension_forbids_them'),
    ('analyzer-shared-input-limit', "        if file_limit(data):\n            return {'status': 'limit', 'message': file_limit(data), 'analyzer': analyzer}\n", '',
     AZ + 'Protocol.test_comments_and_syntax_share_one_input_size_limit'),
    ('analyzer-request-limit', "    if len(request) > ANALYZER_LIMITS['request']:", '    if False:',
     AZ + 'Protocol.test_the_serialized_request_is_limited_not_the_utf8_length'),
    ('analyzer-wire-batching', '            weight = wire_size(text)', '            weight = len(data)',
     AZ + 'Scans.test_batches_are_bounded_by_serialized_bytes_not_file_bytes'),
    ('analyzer-stdout-bound', 'if stops and len(sink) > limit:', 'if False:',
     AZ + 'Protocol.test_stdout_is_read_with_a_bound_and_the_process_is_stopped'),
    ('analyzer-stderr-bound', 'if len(sink) <= limit:\n                    sink += chunk[:limit + 1 - len(sink)]', 'if True:\n                    sink += chunk',
     AZ + 'Protocol.test_stderr_is_read_with_a_bound_and_drained'),
    ('analyzer-timeout-kill', "        status = 'timeout'\n        process.kill()\n", "        status = 'timeout'\n",
     AZ + 'Protocol.test_a_timeout_terminates_the_process_dune_started'),
    ('analyzer-descendant-grace', 'thread.join(ANALYZER_LIMITS[\'grace\'])', 'thread.join()',
     AZ + 'Protocol.test_a_descendant_holding_the_pipes_cannot_extend_the_exchange'),
    ('proposal-analyzer-rollback-reason', "'apis', 'onUnchecked', 'analyzers')", "'apis', 'onUnchecked')",
     AZ + 'Review.test_rollback_and_restore_name_the_analyzers_field_when_the_selection_differs'),
    ('docs-analyzer-entries', '## Where an analyzer runs', '## Execution',
     AZ + 'Documentation.test_the_analyzer_document_names_every_execution_entry_and_the_inventory_exit'),
    ('docs-lifecycle-analyzers', 'onUnchecked` and `analyzers` for source rules', 'onUnchecked` for source rules',
     AZ + 'Documentation.test_every_document_that_describes_analyzers_agrees_on_the_entries_and_the_proof'),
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
        for directory in ['src', 'tests', 'tools', 'skills', 'docs']:
            shutil.copytree(ROOT / directory, isolated / directory,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        for name, old, new, test in MUTATIONS:
            source = isolated / ('docs/analyzers.md' if name == 'docs-analyzer-entries'
                                 else 'docs/lifecycle.md' if name == 'docs-lifecycle-analyzers'
                                 else 'src/dune_hooks/proposals.py' if name.startswith('proposal-')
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
