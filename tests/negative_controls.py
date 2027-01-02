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
    ('full-core-hash', "            if args.core_sha != audit['coreSha256']:",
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
    ('approve-expected-proof',
     "        if ((expected is not None and current.proof != expected)\n"
     "                or (confirmed is not None and (current.raw != confirmed.raw or current.proof != confirmed.proof))):\n",
     '        if False:\n',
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
    ('staged-reads-working-tree', "selected.append(('', git_output(root, 'cat-file', 'blob', oid)))",
     "selected.append(('', project_file(root, name).read_bytes()))",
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
    ('binary-source', "if b'\\0' in data and (suffix in COMMENTED or (run is not None and run.active and run.selects(suffix))):",
     "if b'\\0' in data and (False or (run is not None and run.active and run.selects(suffix))):", HARDENING + 'binary'),
    ('collapse-occurrences', "(mode == 'inventory' or first not in reported)", 'first not in reported', HARDENING + 'occurrences'),
    ('index-hunks', "selected.append(('', git_output(root, 'cat-file', 'blob', oid)))",
     "selected.append(('', project_file(root, name).read_bytes()))",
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
    ('api-index', "selected.append(('', git_output(root, 'cat-file', 'blob', oid)))",
     "selected.append(('', project_file(root, name).read_bytes()))", API + 'Snapshots.test_staged'),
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
    ('proposal-unusable-analyzer', "'enforceable': not ready['blockers']", "'enforceable': True",
     'test_deployment_readiness.AnalyzerReadiness.test_all_zero_pin_is_never_enforceable'),
    ('readiness-ignores-pin', "valid = found['sha256'] == pin['sha256'] if found['available'] else None",
     "valid = True if found['available'] else None", 'test_deployment_readiness.AnalyzerReadiness.test_incorrect_parser_sha256'),
    ('readiness-ignores-node', "problem = reason if node is None else found['message']", "problem = found['message']",
     'test_deployment_readiness.AnalyzerReadiness.test_unavailable_analyzer_without_node'),
    ('missing-target-no-repair', "if action != 'remove' and not repair:", "if action != 'remove':",
     'test_deployment_readiness.CoreOrder.test_repair_only_the_missing_registered_target'),
    ('install-invalid-entry', 'if key in store and not valid_registration(previous):', 'if False:',
     'test_deployment_readiness.CoreOrder.test_invalid_entries_cannot_create_an_installation'),
    ('trust-release-folder', '    path = Path(entry[\'core\'])\n    try:\n        data = path.read_bytes()',
     "    path = Path(entry['core'])\n    if path.parent.name == digest(candidate): return 'current', 'verified'\n    try:\n        data = path.read_bytes()",
     'test_deployment_readiness.CoreOrder.test_matching_release_directory_does_not_prove_integrity'),
    ('project-invalid-entry', 'if key in store and not valid_registration(previous):',
     'if store is not local and key in store and not valid_registration(previous):',
     'test_deployment_readiness.CoreOrder.test_invalid_project_entry_cannot_be_overwritten'),
    ('digest-prefix', 'and accepted == sha)', 'and accepted and sha.startswith(accepted[:12]))',
     'test_deployment_readiness.CoreOrder.test_digest_prefix_is_not_consent'),
    ('modified-parseable', 'if digest(data) != path.parent.name:', 'if False:',
     'test_deployment_readiness.CoreOrder.test_modified_parseable_core_is_not_an_upgrade'),
    ('hooks-host-encoding', 'def main(argv=None):\n    use_utf8()', 'def main(argv=None):',
     'test_deployment_readiness.Encoding.test_both_console_entry_points_redirect_json_and_errors'),
    ('lifecycle-mixed-update', "and all(info['relationToCli'] in ('current', 'upgrade') for info in cores)", 'and True',
     'test_deployment_readiness.CoreOrder.test_mixed_order_does_not_offer_batch_update'),
    ('cli-index-failure-untracked', 'if index.returncode not in (0, 1):', 'if False:',
     'test_deployment_readiness.Tracking.test_tracking_errors_are_not_untracked_or_missing_history'),
    ('hash-difference-is-newer', "return 'upgrade' if after > before or gained else 'unordered'", "return 'upgrade'",
     'test_deployment_readiness.CoreOrder.test_different_bytes_alone_are_never_newer'),
    ('downgrade-is-ordered-last', "if after < before or (after == before and lost and not gained):", 'if False:',
     'test_deployment_readiness.CoreOrder.test_a_lower_version_or_fewer_contracts_is_a_downgrade'),
    ('downgrade-not-refused', "                    check_replacement(previous, content, accept_core)", '                    pass',
     'test_deployment_readiness.CoreOrder.test_update_refuses_a_downgrade_and_writes_nothing'),
    ('downgrade-accepted-by-name', "(relation != 'downgrade' and accepted == sha)", '(accepted == sha)',
     'test_deployment_readiness.CoreOrder.test_update_refuses_a_downgrade_and_writes_nothing'),
    ('cli-update-preview-by-hash', "'updateAvailable': relation == 'upgrade' and", "'updateAvailable': relation != 'current' and",
     'test_deployment_readiness.CoreOrder.test_preview_never_offers_an_older_core'),
    ('cli-duplicates-hidden', "if len(installations) > 1:", 'if False:',
     'test_deployment_readiness.Installations.test_duplicates_are_listed_in_path_order_with_their_identity'),
    ('cli-ignored-adapter-silent', "if not pattern.startswith('!'):", 'if False:',
     'test_deployment_readiness.Tracking.test_root_wildcard_with_its_rule_and_source'),
    ('cli-tracked-reported-ignored', "'ignored': bool(rule) and not tracked", "'ignored': bool(rule)",
     'test_deployment_readiness.Tracking.test_tracked_adapter_that_matches_a_pattern'),
    ('output-host-encoding', "stream.reconfigure(encoding='utf-8', errors='backslashreplace')", 'pass',
     'test_deployment_readiness.Encoding.test_text_output_is_utf8_in_every_environment'),
    ('output-unescaped-json', 'ensure_ascii=not sys.stdout.isatty()', 'ensure_ascii=False',
     'test_deployment_readiness.Encoding.test_json_is_ascii_safe_utf8_in_every_environment'),
    ('proposal-rule-contract', "proposal['ruleContract'] != live['capabilities'][name]['contract']", 'False',
     SKILL + 'Proposals.test_unavailable_contract'),
    ('proposal-claims-approval', "'approvalGranted': False", "'approvalGranted': True",
     SKILL + 'Proposals.test_add_readonly'),
    ('skill-implicit-invocation', 'allow_implicit_invocation: false', 'allow_implicit_invocation: true',
     SKILL + 'Artifacts.test_platform_invocation'),
]

LIFE = 'test_lifecycle.'
AZ = 'test_analyzers.'
RM = 'test_remediation.'
DOCUMENTS = {'docs-boundary-resolver-limits': 'docs/boundaries.md', 'docs-npm-core-identity': 'docs/npm.md',
             'docs-complexity-measure-limit': 'docs/complexity.md', 'docs-complexity-limits-g4': 'docs/complexity.md',
             'docs-complexity-limits-warnings': 'docs/complexity.md',
             'docs-duplication-cookie-newlines': 'docs/duplication.md', 'docs-duplication-identifier-join': 'docs/duplication.md',
             'docs-analyzer-entries': 'docs/analyzers.md', 'docs-lifecycle-analyzers': 'docs/lifecycle.md',
             'docs-analyzer-contract-three': 'docs/analyzers.md', 'docs-node-trust-assumption': 'docs/analyzers.md',
             'docs-approval-compatibility-evidence': 'docs/analyzers.md', 'docs-approval-snapshot': 'docs/contracts.md',
             'docs-inventory-exit': 'docs/analyzers.md', 'docs-inventory-incomplete': 'docs/analyzers.md', 'docs-rename-plan': 'docs/analyzers.md'}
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
    ('analyzer-failure-passes', "return {**item, 'fix': self.FIXES[item['status']].format(where=self.where)}", "return {'status': 'ok', 'comments': []}",
     AZ + 'Scans.test_every_analyzer_failure_blocks_each_changed_file'),
    ('analyzer-unauthorized-passes', "            return {'status': 'not-run'}", "            return {'status': 'ok', 'comments': []}",
     AZ + 'Scans.test_an_unauthorized_scan_checks_nothing_and_says_so'),
    ('analyzer-base-skip', "unchanged = mode != 'inventory' and blob_id(data, base) == original.get(name)", 'unchanged = False',
     AZ + 'Scans.test_files_identical_to_the_base_are_never_analyzed'),
    ('analyzer-nul-bytes', "if b'\\0' in data and (suffix in COMMENTED or (run is not None and run.active and run.selects(suffix))):",
     "if b'\\0' in data and (suffix in COMMENTED):",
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
    ('lifecycle-analyzer-signal', "if name in ('comments', core.BOUNDARIES) and not proposals.same_json(before.get('analyzers'), after.get('analyzers')):",
     'if False:', AZ + 'Compatibility.test_compare_flags_a_changed_selection_for_review'),
    ('lifecycle-analyzer-literal', "    return {}\n\n\ndef same_path", "    return {'js-family': 1}\n\n\ndef same_path",
     AZ + 'Compatibility.test_installed_core_analyzer_contracts_are_parsed_statically'),
    ('proposal-analyzer-reason', "'apis', 'onUnchecked', 'analyzers',", "'apis', 'onUnchecked',",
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
    ('cli-snapshot-check', "bool(args.analyzers),\n                                              core.snapshot_guard(root, snapshot) if args.analyzers else None)",
     "bool(args.analyzers),\n                                              None)",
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
    ('analyzer-timeout-kill', "            status = 'timeout'\n            process.kill()\n", "            status = 'timeout'\n",
     AZ + 'Protocol.test_a_timeout_terminates_the_process_dune_started'),
    ('analyzer-descendant-grace', 'thread.join(max(0.0, deadline - time.monotonic()))', 'thread.join()',
     AZ + 'Protocol.test_a_descendant_holding_the_pipes_cannot_extend_the_exchange'),
    ('analyzer-rename-plan-sends-exempt', "for _, data, decision in versions if decision in ('check', 'recheck')]",
     "for _, data, decision in versions if decision != 'nul']",
     RM + 'RenameInteraction.test_a_same_content_rename_sends_nothing_and_finds_nothing_in_every_mode'),
    ('analyzer-rename-plan-exemption-off', 'if pool[key] > 0:', 'if False:',
     RM + 'RenameInteraction.test_a_failing_analyzer_cannot_fail_for_a_file_that_needed_no_analysis'),
    ('analyzer-failure-masked-for-new-files', "if result['status'] not in ('not-run', 'ok'):",
     "if result['status'] not in ('not-run', 'ok'):\n                    if name not in original:\n                        continue",
     RM + 'RenameInteraction.test_a_failure_for_a_changed_file_is_reported_beside_an_exempt_rename'),
    ('analyzer-failure-masked-by-baseline', '            result = None\n            if suffix in UNCHECKED:\n',
     '            result = None\n            if lines == set():\n                continue\n            if suffix in UNCHECKED:\n',
     RM + 'RenameInteraction.test_a_deletion_only_edit_still_blocks_beside_a_rename'),
    ('analyzer-rename-copy-exempt', 'available = rename_sources(root, original, working_file, include, exclude, pooled)',
     'available = rename_sources(root, original, lambda name: False, include, exclude, pooled)',
     RM + 'RenameInteraction.test_a_copy_is_not_a_rename_and_is_analyzed'),
    ('cli-describe-second-read', 'snapshot = snapshot or core.adapter_snapshot(root)', 'snapshot = core.adapter_snapshot(root)',
     RM + 'ApprovalSnapshot.test_the_review_reads_the_adapter_once_and_shows_what_the_proof_covers'),
    ('cli-approve-text-from-second-read', 'text, proof, checker = describe(root, args.agent, home, snapshot)',
     'text, proof, checker = describe(root, args.agent, home)',
     RM + 'ApprovalSnapshot.test_a_change_between_the_snapshot_and_the_review_text_cannot_split_them'),
    ('cli-approve-without-confirmed-snapshot', 'expected=proof, confirmed=snapshot))', 'expected=None, confirmed=None))',
     RM + 'ApprovalSnapshot.test_a_change_during_the_review_refuses_and_leaves_the_store_untouched'),
    ('approve-reverify-after-confirmation',
     "        if ((expected is not None and current.proof != expected)\n"
     "                or (confirmed is not None and (current.raw != confirmed.raw or current.proof != confirmed.proof))):\n",
     '        if False:\n',
     RM + 'ApprovalSnapshot.test_the_core_entry_point_refuses_a_confirmed_snapshot_that_no_longer_matches'),
    ('approve-recheck-under-lock', '        proof = verified()\n', '        proof = (confirmed or adapter_snapshot(root)).proof\n',
     RM + 'ApprovalSnapshot.test_a_change_after_the_confirmation_check_but_before_the_lock_is_refused'),
    ('approve-refusal-creates-home', '    verified()\n    with locked(home):', '    with locked(home):',
     RM + 'ApprovalSnapshot.test_the_core_entry_point_refuses_a_confirmed_snapshot_that_no_longer_matches'),
    ('approve-review-hashes', "if current.proof['.dune-hook.json'] != adapter_sha or checker_sha256 != checker_sha:", 'if False:',
     RM + 'ApprovalSnapshot.test_the_hash_arguments_are_checked_against_the_one_verified_read'),
    ('record-evidence-guard', '        guard()\n        code = subprocess.run(resolve_command', '        code = subprocess.run(resolve_command',
     RM + 'ApprovalSnapshot.test_recording_evidence_starts_no_command_when_the_approved_adapter_changed'),
    ('analyzer-contract-three', "ANALYZERS = {'js-family': {'contract': 3,", "ANALYZERS = {'js-family': {'contract': 2,",
     RM + 'ContractVersion.test_the_contract_is_three_and_the_protocol_is_still_one'),
    ('analyzer-exchange-interrupt-cleanup', '    except BaseException:\n', '    except ZeroDivisionError:\n',
     RM + 'Interruption.test_a_keyboard_interrupt_stops_reaps_and_propagates_unchanged'),
    ('analyzer-exchange-swallows-interrupt', '            pass\n        raise\n    if overflow.is_set():', '            pass\n    if overflow.is_set():',
     RM + 'Interruption.test_a_keyboard_interrupt_stops_reaps_and_propagates_unchanged'),
    ('analyzer-exchange-cleanup-replaces-interrupt', '        except (OSError, subprocess.TimeoutExpired):\n            pass\n        raise',
     '        except ZeroDivisionError:\n            pass\n        raise',
     RM + 'Interruption.test_a_cleanup_failure_never_replaces_the_interrupt'),
    ('analyzer-exchange-cumulative-grace', 'thread.join(max(0.0, deadline - time.monotonic()))', "thread.join(ANALYZER_LIMITS['grace'])",
     RM + 'Interruption.test_every_reader_shares_one_grace_deadline'),
    ('analyzer-timeout-reap', '            process.kill()\n            process.wait()\n    except BaseException:',
     '            process.kill()\n    except BaseException:',
     RM + 'Interruption.test_a_timeout_stops_and_reaps_the_process_and_reports_the_status'),
    ('analyzer-cts-top-level-await', "extension === '.cts' && !insideFunction && (", "extension === '.cts' && false && (",
     RM + 'CtsContract.test_a_top_level_await_is_rejected_in_cts_with_a_named_reason'),
    ('analyzer-cts-function-scope', 'insideFunction = insideFunction || FUNCTIONS.has(node.type);', 'insideFunction = insideFunction;',
     RM + 'CtsContract.test_await_inside_any_function_is_accepted_in_cts'),
    ('cli-inventory-incomplete-exit', 'return 1 if failed or incomplete else 0', 'return 1 if failed else 0',
     RM + 'InventoryExit.test_an_authorized_analyzer_failure_exits_nonzero_and_keeps_the_partial_report'),
    ('cli-inventory-incomplete-report', "        report['analysisIncomplete'] = incomplete", '        pass',
     RM + 'InventoryExit.test_an_authorized_analyzer_failure_exits_nonzero_and_keeps_the_partial_report'),
    ('cli-inventory-findings-gate', "failed = bool(found) and args.mode != 'inventory'", 'failed = bool(found)',
     RM + 'InventoryExit.test_a_normally_completed_inventory_with_findings_still_exits_zero'),
    ('cli-inventory-unauthorized-incomplete', "if args.analyzers and state['status'] not in ('ok', 'not-run')",
     "if state['status'] != 'ok'",
     RM + 'InventoryExit.test_unchecked_stays_a_legitimate_result_when_no_analyzer_was_authorized_to_run'),
    ('cli-inventory-partial-report-dropped', '    emit(report)\n    if incomplete:', '    if incomplete:\n        return 1\n    emit(report)\n    if incomplete:',
     RM + 'InventoryExit.test_an_authorized_analyzer_failure_exits_nonzero_and_keeps_the_partial_report'),
    ('analyzer-file-limit-incomplete', "state.update(status='limit', message=file_limit(data))", 'pass',
     RM + 'InventoryExit.test_a_file_over_the_analyzer_limit_makes_the_inventory_incomplete'),
    ('docs-inventory-incomplete', 'and `analysisIncomplete`), writes', 'and nothing more), writes',
     RM + 'Documentation.test_the_inventory_exit_and_the_loader_boundary_are_stated_precisely'),
    ('docs-analyzer-contract-three', 'is at analyzer contract 3 (see', 'is at contract three (see',
     RM + 'Documentation.test_the_analyzer_contract_is_three_everywhere_it_is_described'),
    ('docs-approval-snapshot', 'takes one validated snapshot', 'takes a snapshot',
     RM + 'Documentation.test_the_approval_snapshot_lifecycle_is_documented'),
    ('docs-inventory-exit', 'never gates because of findings: when', 'never gates: when',
     RM + 'Documentation.test_the_inventory_exit_and_the_loader_boundary_are_stated_precisely'),
    ('docs-rename-plan', 'A file that needs no analysis', 'A skipped file',
     RM + 'Documentation.test_the_rename_exemption_and_the_analyzer_plan_are_documented'),
    ('proposal-analyzer-rollback-reason', "'apis', 'onUnchecked', 'analyzers',", "'apis', 'onUnchecked',",
     AZ + 'Review.test_rollback_and_restore_name_the_analyzers_field_when_the_selection_differs'),
    ('docs-analyzer-entries', '## Where an analyzer runs', '## Execution',
     AZ + 'Documentation.test_the_analyzer_document_names_every_execution_entry_and_the_inventory_exit'),
    ('docs-lifecycle-analyzers', 'onUnchecked` and `analyzers` for source rules', 'onUnchecked` for source rules',
     AZ + 'Documentation.test_every_document_that_describes_analyzers_agrees_on_the_entries_and_the_proof'),
]

DP = 'test_duplication.'
MUTATIONS += [
    ('duplication-comments-dropped', 'elif token.type not in (tokenize.COMMENT, tokenize.NL, tokenize.ENCODING, tokenize.ENDMARKER):',
     'elif token.type not in (tokenize.NL, tokenize.ENCODING, tokenize.ENDMARKER):', DP + 'Golden.test_every_golden_case_matches_its_hand_derived_items'),
    ('duplication-structure-kept', 'if token.type in STRUCTURE:', 'if False:', DP + 'Golden.test_every_golden_case_matches_its_hand_derived_items'),
    ('duplication-literals-kept', 'line.append(token.string)', "line.append('' if token.type in (tokenize.NUMBER, tokenize.STRING) else token.string)",
     DP + 'Normalization.test_identifiers_literals_operators_and_statement_order_are_kept'),
    ('duplication-identifiers-kept', 'line.append(token.string)', "line.append('' if token.type == tokenize.NAME else token.string)",
     DP + 'Normalization.test_identifiers_literals_operators_and_statement_order_are_kept'),
    ('duplication-min-tokens', "if sum(len(item['tokens']) for item in real) < tokens:", 'if False:',
     DP + 'Windows.test_window_counts_logical_lines_and_the_minimum_is_inclusive'),
    ('duplication-window-count', 'for position in range(len(lines) - window + 1):', 'for position in range(len(lines) - window):',
     DP + 'Windows.test_window_counts_logical_lines_and_the_minimum_is_inclusive'),
    ('duplication-baseline-count', "if len(places) < 2 or len(places) <= earlier:", 'if len(places) < 2:',
     DP + 'NewDuplication.test_a_duplicate_that_already_existed_is_baseline_and_moves_do_not_change_counts'),
    ('duplication-single-occurrence', "if len(places) < 2 or len(places) <= earlier:", 'if len(places) <= earlier:',
     DP + 'NewDuplication.test_a_block_that_occurs_once_is_never_a_duplicate'),
    ('duplication-changed-files-only', 'if name in changed:', 'if True:',
     DP + 'NewDuplication.test_unchanged_files_never_carry_findings'),
    ('duplication-limit-files', "if len(files) > DUPLICATION_LIMITS['files']:", 'if False:', DP + 'Limits.test_too_many_files_or_windows_is_a_limit_never_a_pass'),
    ('duplication-limit-windows', "if windows > DUPLICATION_LIMITS['windows']:", 'if False:', DP + 'Limits.test_too_many_files_or_windows_is_a_limit_never_a_pass'),
    ('duplication-limit-bytes', "if len(data) > DUPLICATION_LIMITS['bytes']:", 'if False:',
     DP + 'Limits.test_an_oversized_file_is_a_limit_for_that_file_only'),
    ('duplication-limit-base', "if now['status'] != 'ok' or before['status'] != 'ok':", "if now['status'] != 'ok':",
     DP + 'Limits.test_a_limit_in_the_base_is_reported_even_when_the_current_corpus_is_small'),
    ('duplication-explicit-parameters', 'if any(type(value) is not int or value < 1 for value in (window, tokens)):', 'if False:',
     DP + 'Windows.test_parameters_are_explicit_integers_of_one_or_more'),
    ('duplication-region-merge', "if regions and regions[-1]['file'] == hit['file'] and hit['line'] <= regions[-1]['end']:", 'if False:',
     DP + 'NewDuplication.test_overlapping_windows_merge_into_one_region'),
]
# Stage 8B independent review remediation. The first six were designed by the reviewer; the first three survived the
# original suite on the reviewed head. Controls that only change behavior on one Python version are registered for that
# version only: the tokenizers of 3.11 and 3.12 differ, which is what the cross-version tests exist for.
MUTATIONS += [
    ('duplication-canonical-json-whitespace', "separators=(',', ':'))", "separators=(', ', ': '))",
     DP + 'HandWrittenFingerprints.test_canonical_json_has_no_spaces'),
    ('duplication-canonical-json-escaping', "for item in block], ensure_ascii=False,", "for item in block], ensure_ascii=True,",
     DP + 'HandWrittenFingerprints.test_non_ascii_text_is_kept_and_not_escaped'),
    ('duplication-adjacency-not-overlap', "hit['line'] <= regions[-1]['end']:", "hit['line'] <= regions[-1]['end'] + 1:",
     DP + 'OverlapsAndRegions.test_adjacent_ranges_are_separate_regions'),
    ('duplication-overlap-end-exclusive', "hit['line'] <= regions[-1]['end']:", "hit['line'] < regions[-1]['end']:",
     DP + 'OverlapsAndRegions.test_ranges_that_share_a_line_are_one_region'),
    ('duplication-window-misses-first', 'for position in range(len(lines) - window + 1):', 'for position in range(1, len(lines) - window + 1):',
     DP + 'OverlapsAndRegions.test_the_first_window_of_a_file_is_always_indexed'),
    ('duplication-structure-counted-as-source-token', "if sum(len(item['tokens']) for item in real) < tokens:",
     "if sum(len(item['tokens']) for item in block) < tokens:", DP + 'OverlapsAndRegions.test_structure_markers_are_never_counted_as_source_tokens'),
    ('duplication-crlf-not-normalized', ".replace('\\r\\n', '\\n').replace('\\r', '\\n')", ".replace('\\r', '\\n')",
     DP + 'LineEndings.test_every_golden_case_is_identical_under_lf_crlf_and_cr'),
    ('duplication-cr-not-normalized', ".replace('\\r\\n', '\\n').replace('\\r', '\\n')", ".replace('\\r\\n', '\\n')",
     DP + 'LineEndings.test_fingerprints_and_physical_ranges_agree_for_every_window_size'),
    ('duplication-limit-counts-characters', "if len(data) > DUPLICATION_LIMITS['bytes']:", "if len(files[name]) > DUPLICATION_LIMITS['bytes']:",
     DP + 'Completeness.test_the_limit_applies_to_the_actual_bytes_of_text_and_bytes_alike'),
    ('duplication-base-statuses-lost', "'baseFiles': before['files']", "'baseFiles': {}",
     DP + 'Completeness.test_both_sides_keep_their_own_statuses'),
    ('duplication-incomplete-reported-ok', "'status': 'incomplete' if unevaluated else 'ok'", "'status': 'ok'",
     DP + 'Completeness.test_ok_means_complete_and_nothing_else_does'),
    ('duplication-complete-flag', "'complete': not unevaluated,", "'complete': True,",
     DP + 'Completeness.test_both_sides_keep_their_own_statuses'),
    ('duplication-unencodable-text', "        except UnicodeEncodeError:\n            return None", "        except UnicodeEncodeError:\n            return b'x = 1\\n'",
     DP + 'Completeness.test_text_that_is_not_encodable_is_a_parse_error_not_a_crash'),
    ('duplication-region-members', "region['members'].append(hit)", 'pass',
     DP + 'OverlapsAndRegions.test_a_region_names_its_aggregate_values_and_keeps_every_window_count'),
    ('duplication-region-aggregate-max', "region['maxCurrent'], region['minBase'] = max(region['maxCurrent'], hit['current']), min(region['minBase'], hit['base'])",
     "region['maxCurrent'], region['minBase'] = hit['current'], hit['base']",
     DP + 'OverlapsAndRegions.test_a_region_names_its_aggregate_values_and_keeps_every_window_count'),
]
if sys.version_info < (3, 12):
    MUTATIONS += [
        ('duplication-nul-byte', "if b'\\0' in data:\n        return {'status': 'parse-error'", "if False:\n        return {'status': 'parse-error'",
         DP + 'LexicalErrors.test_every_malformed_source_is_a_parse_error_with_no_items'),
        ('duplication-error-token', "    if token.type == tokenize.ERRORTOKEN:\n        return True\n", '',
         DP + 'LexicalErrors.test_every_malformed_source_is_a_parse_error_with_no_items'),
    ]
else:
    MUTATIONS += [
        ('duplication-operator-and-name-check', "    return (token.type == tokenize.OP and (token.string not in tokenize.EXACT_TOKEN_TYPES or token.string == '!')\n"
         "            or token.type == tokenize.NAME and not token.string.isidentifier())", '    return False',
         DP + 'LexicalErrors.test_every_malformed_source_is_a_parse_error_with_no_items'),
        ('duplication-fstring-reassembly', 'line.append(source_between(lines, opened, token.end))', 'pass',
         DP + 'FormattedStrings.test_the_fingerprint_of_a_formatted_assignment_is_a_hand_written_vector'),
        ('duplication-fstring-start', 'opened = token.start if depth == 0 else opened', 'opened = token.start',
         DP + 'Golden.test_every_golden_case_matches_its_hand_derived_items'),
    ]
# Stage 8B non-blocking reconciliation: the real limits at their boundaries, purity, and the net-count candidate contract.
MUTATIONS += [
    ('duplication-files-limit-inclusive', "if len(files) > DUPLICATION_LIMITS['files']:", "if len(files) >= DUPLICATION_LIMITS['files']:",
     DP + 'TrueLimits.test_two_thousand_files_are_indexed_and_two_thousand_and_one_are_a_limit'),
    ('duplication-windows-limit-inclusive', "if windows > DUPLICATION_LIMITS['windows']:", "if windows >= DUPLICATION_LIMITS['windows']:",
     DP + 'TrueLimits.test_five_hundred_thousand_qualifying_windows_are_indexed_and_one_more_is_a_limit'),
    ('duplication-bytes-limit-inclusive', "if len(data) > DUPLICATION_LIMITS['bytes']:", "if len(data) >= DUPLICATION_LIMITS['bytes']:",
     DP + 'TrueLimits.test_the_byte_boundary_holds_for_ascii_and_multibyte_text_and_bytes_on_both_sides'),
    ('duplication-corpus-limit-side-lost', "**outcome, 'incomplete': corpus + unevaluated}", '**outcome}',
     DP + 'TrueLimits.test_two_thousand_files_are_indexed_and_two_thousand_and_one_are_a_limit'),
    ('duplication-purity-eval', "    duplication_parameters(window, tokens)\n    if len(files) >", "    duplication_parameters(window, tokens)\n    eval('0')\n    if len(files) >",
     DP + 'Purity.test_no_function_of_the_evaluator_calls_anything_that_executes_or_does_io'),
    ('duplication-purity-open', "        parsed = duplication_items(data)\n", "        open(name)\n        parsed = duplication_items(data)\n",
     DP + 'Purity.test_no_function_of_the_evaluator_calls_anything_that_executes_or_does_io'),
    ('duplication-net-count-reports-moves', "if len(places) < 2 or len(places) <= earlier:", 'if len(places) < 2:',
     DP + 'NetCountCharacterization.test_a_moved_copy_and_a_removal_plus_a_new_copy_of_equal_multiplicity_look_the_same'),
    ('duplication-third-copy-ignored', "if len(places) < 2 or len(places) <= earlier:", 'if len(places) < 3 or len(places) <= earlier:',
     DP + 'NetCountCharacterization.test_a_second_copy_in_the_same_file_or_another_file_and_a_third_copy_are_findings'),
    ('duplication-token-threshold-structure', "if sum(len(item['tokens']) for item in real) < tokens:", "if sum(len(item['tokens']) for item in real) < tokens - 1:",
     DP + 'FormattedStrings.test_the_token_minimum_treats_every_spacing_of_an_assignment_alike'),
]
CX = 'test_complexity.'
MUTATIONS += [
    ('complexity-bool-operands', 'return len(node.values) - 1', 'return 1', CX + 'Metrics.test_cyclomatic_counts_each_decision_and_nothing_else'),
    ('complexity-comprehension-conditions', 'return 1 + len(node.ifs)', 'return 1', CX + 'Metrics.test_cyclomatic_counts_each_decision_and_nothing_else'),
    ('complexity-wildcard-case', 'return 0 if irrefutable else 1', 'return 1', CX + 'Metrics.test_cyclomatic_counts_each_decision_and_nothing_else'),
    ('complexity-except-handler', 'ast.While, ast.ExceptHandler)):', 'ast.While)):', CX + 'Metrics.test_cyclomatic_counts_each_decision_and_nothing_else'),
    ('complexity-nested-function-separate', 'if isinstance(node, DEFINITIONS):\n            continue\n        cyclomatic +=',
     'if False:\n            continue\n        cyclomatic +=', CX + 'Golden.test_every_golden_case_matches_its_hand_derived_metrics'),
    ('complexity-elif-chain', 'and block[0].col_offset == statement.col_offset)', 'and False)',
     CX + 'Metrics.test_nesting_counts_control_structures_not_expressions_or_definitions'),
    ('complexity-length', 'function.end_lineno - function.lineno + 1', 'function.end_lineno - function.lineno',
     CX + 'Metrics.test_length_is_physical_lines_from_the_def_line_to_the_last_line'),
    ('complexity-parameters-variadic', '(arguments.vararg is not None) + (arguments.kwarg is not None))}', '(arguments.vararg is not None))}',
     CX + 'Metrics.test_parameters_count_every_kind_once'),
    ('complexity-parameters-positional-only', 'len(arguments.posonlyargs) + ', '',
     CX + 'Metrics.test_parameters_count_every_kind_once'),
    ('complexity-identity-ordinal', "record['identity'] = qualified if seen[qualified] == 1 else f'{qualified}#{seen[qualified]}'",
     "record['identity'] = qualified", CX + 'Metrics.test_identity_is_lexical_and_never_a_line_number'),
    ('complexity-limit-bytes', "if len(data) > COMPLEXITY_LIMITS['bytes']:", 'if False:',
     CX + 'Metrics.test_unparsable_oversized_or_over_populated_sources_are_never_a_pass'),
    ('complexity-limit-functions', "if len(records) >= COMPLEXITY_LIMITS['functions']:", 'if False:',
     CX + 'Metrics.test_unparsable_oversized_or_over_populated_sources_are_never_a_pass'),
    ('complexity-threshold-equal-passes', 'if limit is None or item[metric] <= limit:', 'if limit is None or item[metric] < limit:',
     CX + 'Thresholds.test_a_value_equal_to_its_threshold_passes_one_more_fails'),
    ('complexity-threshold-explicit', 'or any(type(limit) is not int or limit < 1 for limit in value.values())):', '):',
     CX + 'Thresholds.test_there_are_no_implicit_thresholds'),
    ('complexity-ratchet-no-worse', 'if before is not None and item[metric] <= before:', 'if before is not None:',
     CX + 'Ratchet.test_an_existing_function_is_tolerated_while_it_is_no_worse_than_the_base'),
    ('complexity-ratchet-opt-in', "if ratchet and base is not None and base['status'] == 'ok':", "if base is not None and base['status'] == 'ok':",
     CX + 'Ratchet.test_without_the_ratchet_every_function_over_the_limit_is_reported'),
]
CC = 'test_complexity_closure.'
MUTATIONS += [
    ('complexity-limit-bytes-boundary', "if len(data) > COMPLEXITY_LIMITS['bytes']:", "if len(data) >= COMPLEXITY_LIMITS['bytes']:",
     CC + 'RealLimits.test_a_source_of_exactly_the_byte_limit_is_measured_and_one_byte_more_is_a_limit'),
    ('complexity-limit-bytes-characters', "if len(data) > COMPLEXITY_LIMITS['bytes']:",
     "if len(data.decode('utf-8', 'replace') if isinstance(data, bytes) else data) > COMPLEXITY_LIMITS['bytes']:",
     CC + 'RealLimits.test_the_byte_limit_counts_utf8_bytes_of_bytes_input_not_characters'),
    ('complexity-limit-functions-boundary', "if len(records) >= COMPLEXITY_LIMITS['functions']:", "if len(records) > COMPLEXITY_LIMITS['functions']:",
     CC + 'RealLimits.test_exactly_the_function_limit_is_measured_and_one_more_is_a_limit'),
    ('complexity-findings-unordered', "return sorted(found, key=lambda hit: (hit['line'], COMPLEXITY_METRICS.index(hit['metric'])))", 'return found',
     CC + 'Determinism.test_findings_are_ordered_by_line_then_metric_whatever_the_function_order'),
    ('complexity-recursion-uncaught', 'except RecursionError:  # nesting_depth recurses', 'except KeyError:  # nesting_depth recurses',
     CC + 'DeepSources.test_an_elif_chain_too_deep_to_walk_is_a_limit_not_an_exception'),
    ('docs-complexity-measure-limit', 'parse or to measure', 'parse',
     CC + 'DeepSources.test_the_documentation_names_the_measurement_limit'),
    ('complexity-threshold-boolean', 'type(limit) is not int or limit < 1', 'not isinstance(limit, int) or limit < 1',
     CC + 'Isolation.test_invalid_thresholds_are_refused_before_anything_is_compared'),
    ('complexity-rule-registered', "RULES = {'exceptionHandlers': {'contract': 1, 'modes': MODES},",
     "RULES = {'complexity': {'contract': 1, 'modes': MODES}, 'exceptionHandlers': {'contract': 1, 'modes': MODES},",
     CC + 'EvaluatorOnly.test_it_is_not_in_the_rule_catalog_the_analyzers_or_the_adapter_validation'),
    ('complexity-called-from-rule-validation', "    if BOUNDARIES in rules:\n        validate_boundaries(rules[BOUNDARIES])",
     "    if BOUNDARIES in rules:\n        validate_boundaries(rules[BOUNDARIES])\n    function_metrics(b'')",
     CC + 'EvaluatorOnly.test_no_hook_check_or_approval_path_calls_the_evaluator'),
]

IV = 'test_invariants.'
MUTATIONS += [
    ('cli-inv-incomplete-boundary-rule', 'for rule in ("comments", core.BOUNDARIES)', 'for rule in ("comments",)',
     IV + 'Verdicts.test_inv03_check_exits_nonzero_for_a_failed_selected_analyzer_even_without_findings'),
    ('inv-boundary-capability', "'imports' if bounded else 'comments',", "'comments',",
     IV + 'Authority.test_inv01_after_approval_one_pin_serves_both_rules_and_nothing_else_runs'),
    ('inv-boundary-unchecked', "if found_edges['status'] == 'not-run':", 'if False:',
     IV + 'Verdicts.test_inv08_unauthorized_javascript_is_unchecked_for_both_rules_and_never_a_clean_pass'),
    ('inv-boundary-failure-blocks', "                    note(name, found_edges['message'] + where, fix=found_edges['fix'])",
     '                    pass', IV + 'Verdicts.test_inv06_neither_an_analyzer_failure_nor_a_python_finding_hides_the_other'),
    ('inv-boundary-moves-judged', 'pooled = () if bounded else suffixes', 'pooled = suffixes',
     IV + 'Verdicts.test_inv06_a_moved_file_is_exempt_for_comments_but_still_judged_by_its_new_location'),
    ('inv-boundary-baseline-count', 'and tolerated[(boundary, target)] > 0:', 'and True:',
     IV + 'Snapshots.test_inv05_baseline_content_is_tolerated_by_each_rule_and_only_new_content_is_reported'),
    ('inv-boundary-inventory-base', "tolerated, quiet = Counter(), Counter()\n                if mode != 'inventory' and name in original:",
     "tolerated, quiet = Counter(), Counter()\n                if name in original:",
     IV + 'Snapshots.test_inv05_inventory_ignores_every_base_for_both_rules'),
    ('inv-pin-conflict-shared', 'if comment_pins[name] != boundary_pins[name]:', 'if False:',
     IV + 'Authority.test_inv02_two_pins_for_one_analyzer_are_refused_before_any_analyzer_starts'),
]
CL = 'test_complexity_limits_documented.'
MUTATIONS += [
    ('complexity-nested-defaults-counted',
     "if isinstance(node, DEFINITIONS):\n            continue\n        cyclomatic +=",
     "if isinstance(node, DEFINITIONS):\n            cyclomatic += 0 if isinstance(node, ast.ClassDef) else sum(\n"
     "                decision_points(part) for tree in [*node.decorator_list, *node.args.defaults] for part in ast.walk(tree))\n"
     "            continue\n        cyclomatic +=",
     CL + 'NestedDefinitions.test_default_values_of_a_nested_function_are_counted_for_neither_function'),
    ('complexity-warnings-silenced', "        tree = ast.parse(data)\n",
     "        import warnings\n        with warnings.catch_warnings():\n            warnings.simplefilter('ignore')\n            tree = ast.parse(data)\n",
     CL + 'Warnings.test_warnings_as_errors_turn_the_same_source_into_a_parse_error'),
    ('docs-complexity-limits-g4', 'blocking for enabling the rule', 'to be decided later',
     CL + 'Documentation.test_the_blocking_item_is_not_downgraded'),
    ('docs-complexity-limits-warnings', 'treats warnings as errors', 'is configured',
     CL + 'Documentation.test_the_documentation_states_each_measured_behavior'),
]
# Stage 8B final targeted remediation (dot): the encoding cookie under universal newlines (H-1) and Unicode identifiers (H-3).
DF = 'test_duplication_final.'
MUTATIONS += [
    ('duplication-cookie-read-from-raw-bytes', 'io.BytesIO(lines_for_detection).readline', 'io.BytesIO(data).readline',
     DF + 'CookieWithUniversalNewlines.test_every_line_ending_gives_the_same_items_and_the_parser_agrees'),
    ('duplication-cookie-cr-not-a-line-end', "lines_for_detection = data.replace(b'\\r\\n', b'\\n').replace(b'\\r', b'\\n')",
     "lines_for_detection = data.replace(b'\\r\\n', b'\\n')",
     DF + 'CookieWithUniversalNewlines.test_the_cookie_may_be_on_the_second_line_after_a_shebang_or_comment'),
    ('duplication-cookie-crlf-not-a-line-end', "lines_for_detection = data.replace(b'\\r\\n', b'\\n').replace(b'\\r', b'\\n')",
     "lines_for_detection = data.replace(b'\\r', b'\\n')",
     DF + 'CookieWithUniversalNewlines.test_the_cookie_may_be_on_the_second_line_after_a_shebang_or_comment'),
    ('duplication-identifier-pieces-not-joined', 'if piece and joins:', 'if False:',
     DF + 'UnicodeIdentifiers.test_every_valid_identifier_is_accepted_and_spelled_exactly_by_both_tokenizer_shapes'),
    ('duplication-identifier-join-across-a-gap', 'joins = pending is not None and token.start == pending.end',
     'joins = pending is not None and token.start[0] == pending.end[0]',
     DF + 'Contract.test_pieces_with_a_gap_between_them_are_never_joined'),
    ('duplication-identifier-any-error-token', 'token.type == tokenize.ERRORTOKEN and identifier_character(token.string, not joins))',
     'token.type == tokenize.ERRORTOKEN)',
     DF + 'Contract.test_lexical_tokens_passes_every_non_identifier_error_token_through_unchanged'),
    ('duplication-identifier-spelling-altered', 'string=pending.string + token.string,', 'string=(pending.string + token.string).lower(),',
     DF + 'UnicodeIdentifiers.test_every_valid_identifier_is_accepted_and_spelled_exactly_by_both_tokenizer_shapes'),
    ('duplication-joined-name-must-be-identifier', 'and not token.string.isidentifier())', 'and False)',
     DF + 'UnicodeIdentifiers.test_every_invalid_identifier_is_still_a_parse_error_on_both_shapes'),
    ('duplication-identifier-character-always', 'return len(text) == 1 and (text.isidentifier() if first else (\'a\' + text).isidentifier())',
     'return len(text) == 1',
     DF + 'Contract.test_lexical_tokens_passes_every_non_identifier_error_token_through_unchanged'),
    ('duplication-whitespace-error-token-kept', '                blanks = []\n            else:\n                yield from blanks\n',
     '                yield from blanks\n                blanks = []\n            else:\n                yield from blanks\n',
     DF + 'UnicodeIdentifiers.test_whitespace_before_an_identifier_that_starts_with_a_non_word_character'),
    ('duplication-whitespace-error-token-dropped-anywhere', '            else:\n                yield from blanks\n                blanks = []\n', '            else:\n                blanks = []\n',
     DF + 'Contract.test_a_whitespace_error_token_is_dropped_only_before_an_adjacent_error_token'),
    ('duplication-whitespace-drop-needs-adjacency', 'if token.type == tokenize.ERRORTOKEN and token.start == blanks[-1].end:',
     'if token.type == tokenize.ERRORTOKEN:',
     DF + 'Contract.test_a_whitespace_error_token_is_dropped_only_before_an_adjacent_error_token'),
    ('duplication-whitespace-kinds', "token.string in (' ', '\\t', '\\f')", "token.string in (' ',)",
     DF + 'UnicodeIdentifiers.test_whitespace_before_an_identifier_that_starts_with_a_non_word_character'),
    ('docs-duplication-cookie-newlines', 'The size limit still counts the original bytes', 'The size limit counts something else',
     DF + 'Documentation.test_the_encoding_and_identifier_contracts_are_documented'),
    ('docs-duplication-identifier-join', 'must itself be a valid identifier', 'is accepted as it is',
     DF + 'Documentation.test_the_encoding_and_identifier_contracts_are_documented'),
]
RS = 'test_stage7_remediation.'
MUTATIONS += [
    ('boundary-occurrence-count', "tolerated[(boundary, target)] -= 1", 'pass',
     RS + 'OccurrenceIdentity.test_a_second_import_of_a_tolerated_forbidden_target_is_a_new_hit'),
    ('boundary-unresolved-occurrence-count', "quiet[(edge['kind'], edge['specifier'])] -= 1", 'pass',
     RS + 'OccurrenceIdentity.test_a_second_non_literal_import_is_new_even_with_the_same_kind_and_specifier'),
    ('boundary-base-universe', "older = import_edges(name, previous, suffix, run, rule, base_universe)",
     "older = import_edges(name, previous, suffix, run, rule, current_universes[where])",
     RS + 'ResolverUniverses.test_a_target_that_exists_only_in_the_current_tree_is_not_baseline_for_a_modified_importer'),
    ('boundary-current-universe', "found_edges = import_edges(name, data, suffix, run, rule, current_universes[where])",
     "found_edges = import_edges(name, data, suffix, run, rule, base_universe)",
     RS + 'ResolverUniverses.test_a_target_that_exists_only_in_the_base_does_not_resolve_for_the_current_tree'),
    ('boundary-recheck-unchanged', "if unchanged and not (bounded and universe_affects(where, suffix)):", 'if unchanged:',
     RS + 'ResolverUniverses.test_an_unchanged_importer_is_judged_again_when_a_forbidden_target_appears'),
    ('boundary-recheck-removal', "changes[where] = (any(importable(name) for name in gone | new),",
     "changes[where] = (any(importable(name) for name in new),",
     RS + 'ResolverUniverses.test_removing_a_file_can_shift_an_unchanged_import_onto_a_forbidden_target'),
    ('boundary-recheck-addition', "new = {name for name in universe - base_universe if any(", "new = {name for name in () if any(",
     RS + 'ResolverUniverses.test_an_unchanged_importer_is_judged_again_when_a_forbidden_target_appears'),
    ('boundary-recheck-noise', "new = {name for name in universe - base_universe if any(matches(name, item['forbid']) for item in scoped)}",
     "new = {name for name in universe - base_universe}",
     RS + 'ResolverUniverses.test_unrelated_additions_and_unimportable_removals_never_send_unchanged_importers'),
    ('boundary-scope-before-read', "        if bounded and not any(matches(name, item['from']) for item in scoped):\n            continue\n        selected = []",
     '        if False:\n            continue\n        selected = []',
     RS + 'ScopeIsolation.test_a_nul_file_outside_the_governed_scope_is_ignored_and_inside_it_blocks'),
    ('canonical-segments', "or any(part in ('', '.', '..') for part in value.split('/'))", 'or any(part == "" for part in value.split("/"))',
     RS + 'CanonicalPaths.test_equivalent_non_canonical_patterns_are_rejected_in_every_pattern_field'),
    ('canonical-whitespace', "or value != value.strip()", '',
     RS + 'CanonicalPaths.test_equivalent_non_canonical_patterns_are_rejected_in_every_pattern_field'),
    ('canonical-directory-glob', "or (directory and any(c in value for c in '*?[]'))", '',
     RS + 'CanonicalPaths.test_equivalent_non_canonical_roots_and_alias_directories_are_rejected'),
    ('analyzer-pin-conflict', "if comment_pins[name] != boundary_pins[name]:", 'if False:',
     RS + 'AnalyzerOwnership.test_conflicting_pins_for_one_analyzer_are_rejected'),
    ('cli-describe-boundary-analyzers', "for n in selected_analyzers(config.get('rules', {}))}",
     "for n in config.get('rules', {}).get('comments', {}).get('analyzers', {})}",
     RS + 'AnalyzerOwnership.test_the_approval_text_names_the_analyzer_contract_for_a_boundary_only_selection'),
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
    ('boundary-baseline', "and tolerated[(boundary, target)] > 0:", 'and True:',
     BD + 'PythonScans.test_a_pre_existing_edge_is_baseline_a_new_edge_or_new_file_is_not'),
    ('boundary-unresolved-baseline', "and quiet[(edge['kind'], edge['specifier'])] > 0:", 'and False:',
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
    ('boundary-js-scope-prefetch', "        if bounded and not any(matches(name, item['from']) for item in scoped):\n            continue\n        selected = []",
     '        if False:\n            continue\n        selected = []',
     BD + 'JavaScriptScans.test_only_governed_changed_files_are_sent_and_each_file_once'),
    ('boundary-js-base-skip', "unchanged = mode != 'inventory' and blob_id(data, base) == original.get(name)", 'unchanged = False',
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
    ('boundary-hook-authorized', "None, run_analyzers, guard)[0]]", 'None, False, guard)[0]]',
     BD + 'Authorization.test_the_approved_stop_hook_blocks_on_python_and_javascript_edges_and_clears_when_fixed'),
    ('boundary-proof-contract', "for rule in ('comments', BOUNDARIES)\n", "for rule in ('comments',)\n",
     BD + 'Validation.test_the_rule_adds_no_contract_but_a_selection_binds_the_analyzer_into_the_proof'),
    ('boundary-validated', "        validate_boundaries(rules[BOUNDARIES])", '        pass',
     BD + 'Validation.test_structure_is_validated_exactly'),
    ('boundary-unique-names', "                or entry['name'] in names):", '                ):',
     BD + 'Validation.test_each_boundary_needs_a_unique_safe_name_and_scoped_patterns'),
    ('boundary-pattern-escape', "or any(part in ('', '.', '..') for part in value.split('/'))", "or any(part in ('', '.') for part in value.split('/'))",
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
    ('cli-boundary-check-authorization', "core.BOUNDARIES, advisories, analysis,\n                                            bool(args.analyzers),",
     "core.BOUNDARIES, advisories, analysis,\n                                            True,",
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

# Acceptance remediation wave 2, Track A. Controls whose behavior exists on one operating system only are registered there only.
ET = 'test_executable_trust.'
MUTATIONS += [
    ('node-trust-relative-entries', 'if not entry or not absolute_entry(entry):', 'if not entry:',
     ET + 'TrustedNode.test_a_relative_or_empty_entry_is_ignored_even_when_the_working_directory_is_a_trusted_place'),
    ('node-trust-empty-entries', 'if not entry or not absolute_entry(entry):', 'if False:',
     ET + 'TrustedNode.test_a_relative_or_empty_entry_is_ignored_even_when_the_working_directory_is_a_trusted_place'),
    ('node-trust-project-entries', 'if any(path_inside(place, inside) for place in (written, folder, found) for inside in roots):', 'if False:',
     ET + 'TrustedNode.test_an_absolute_entry_inside_the_project_is_refused_and_a_later_one_is_used'),
    ('node-trust-written-location', 'for place in (written, folder, found) for inside in roots', 'for place in (folder, found) for inside in roots',
     ET + 'TrustedNode.test_an_entry_written_inside_the_project_is_refused_even_when_it_links_elsewhere'),
    ('node-trust-link-resolution', '        folder = os.path.realpath(entry)\n        for name in names:\n            found = os.path.realpath(os.path.join(folder, name))\n',
     '        folder = os.path.abspath(entry)\n        for name in names:\n            found = os.path.join(folder, name)\n',
     ET + 'TrustedNode.test_a_link_from_outside_into_the_project_is_refused'),
    ('node-trust-resolved-path-not-returned', '                return found, refused', '                return os.path.join(entry, name), refused',
     ET + 'TrustedNode.test_a_link_to_another_trusted_place_is_accepted_and_the_resolved_path_is_used'),
    ('node-trust-which-fallback', "    return None, ('no trusted node executable was found on PATH",
     "    if shutil.which('node'):\n        return shutil.which('node'), None\n    return None, ('no trusted node executable was found on PATH",
     ET + 'FailClosed.test_a_project_local_node_that_is_the_only_one_is_never_started'),
    ('node-trust-fail-open', "    if node is None:\n        raise AnalyzerProblem('unavailable', reason)", "    if node is None:\n        node = 'node'",
     ET + 'FailClosed.test_a_project_local_node_that_is_the_only_one_is_never_started'),
    ('cli-node-trust-discovery', "    node, node_message = core.trusted_node(root)", "    node, node_message = shutil.which('node'), None",
     ET + 'TrustedNode.test_the_discovery_report_says_why_a_project_local_node_is_not_available'),
    ('analyzer-cts-await-using', "\n            || (node.type === 'VariableDeclaration' && node.kind === 'await using')", '',
     ET + 'AwaitUsing.test_top_level_await_using_is_rejected_in_cts_with_the_named_reason'),
    ('analyzer-cts-await-using-function-scope', 'insideFunction = insideFunction || FUNCTIONS.has(node.type);', 'insideFunction = insideFunction;',
     ET + 'AwaitUsing.test_await_using_inside_any_function_is_accepted_in_cts'),
    ('analyzer-cts-await-using-mts', "extension === '.cts' && !insideFunction && (node.type === 'AwaitExpression'",
     "extension !== '.mjs' && !insideFunction && (node.type === 'AwaitExpression'",
     ET + 'AwaitUsing.test_the_other_extensions_keep_top_level_await_using'),
    ('analyzer-script-module-format', "script = Path(workdir) / 'analyzer.cjs'", "script = Path(workdir) / 'analyzer.js'",
     ET + 'ModuleFormat.test_a_module_package_above_the_temporary_directory_does_not_break_the_analysis'),
    ('analyzer-contract-not-bumped-for-wave-2', "ANALYZERS = {'js-family': {'contract': 3,", "ANALYZERS = {'js-family': {'contract': 2,",
     ET + 'ContractThree.test_an_adapter_with_the_pack_changes_only_its_contract_digest'),
    ('analyzer-contract-proof-ignored', "    advanced.update({'analyzer:' + name: ANALYZERS[name]['contract']",
     "    advanced.update({'analyzer:' + name: 2",
     ET + 'ContractThree.test_a_contract_two_approval_is_stale_and_every_read_leaves_the_store_untouched'),
    ('docs-node-trust-assumption', 'is an **external deployment assumption** that Dune does not verify or sandbox', 'is verified by Dune',
     ET + 'Documentation.test_node_trust_is_documented_as_an_external_assumption_with_its_limits_and_debt'),
    ('docs-approval-compatibility-evidence', 'from `1c4038fb…` (contract 2)', 'from an earlier digest (contract 2)',
     ET + 'Documentation.test_the_approval_compatibility_decision_and_its_evidence_are_documented'),
]
# Acceptance remediation wave 2, Track B (DAH-B-01 .. DAH-B-04).
W2 = 'test_wave2_boundaries.'
B5 = 'test_dah_b05.'
MUTATIONS += [
    ('boundary-head-snapshot-ignored', "elif bounded and universe_affects(' (committed in HEAD)', suffix):", 'elif False:',
     W2 + 'HeadSnapshot.test_an_uncommitted_deletion_does_not_hide_a_forbidden_edge_committed_in_head'),
    ('boundary-head-judged-by-working-tree-changes', "elif bounded and universe_affects(' (committed in HEAD)', suffix):",
     "elif bounded and universe_affects('', suffix):",
     W2 + 'HeadSnapshot.test_an_uncommitted_deletion_does_not_hide_a_forbidden_edge_committed_in_head'),
    ('boundary-asset-never-rechecks', "return sources or (suffix in JS_FAMILY and assets)", 'return sources',
     W2 + 'ResolvableAssets.test_a_new_forbidden_asset_re_judges_an_unchanged_importer_that_names_it'),
    ('boundary-asset-recheck-python-importers', "return sources or (suffix in JS_FAMILY and assets)", 'return sources or bool(assets)',
     B5 + 'Recheck.test_python_importers_are_never_sent_for_an_asset_change'),
    ('boundary-asset-removal-ignored', "any(not importable(name) for name in gone | new))", "any(not importable(name) for name in new))",
     W2 + 'ResolvableAssets.test_the_disappearance_of_an_asset_re_judges_the_importer_that_named_it'),
    ('boundary-asset-only-some-extensions', "any(not importable(name) for name in gone | new))",
     "any(name.endswith('.css') for name in gone | new))",
     W2 + 'ResolvableAssets.test_a_new_forbidden_asset_re_judges_an_unchanged_importer_that_names_it'),
    ('boundary-outside-roots-external', "if '.' not in roots and resolve_dotted([], edge, universe):",
     "if False and resolve_dotted([], edge, universe):",
     W2 + 'PythonRoots.test_an_import_of_a_project_file_outside_the_roots_is_reported_as_unresolved'),
    ('boundary-outside-roots-widened', "return 'outside-roots', None", "return 'internal', resolve_dotted([], edge, universe)",
     W2 + 'PythonRoots.test_the_declared_roots_keep_their_meaning_and_are_not_widened'),
    ('boundary-outside-roots-silent', "'status': 'unresolved' if status == 'outside-roots' else status,",
     "'status': 'external' if status == 'outside-roots' else status,",
     W2 + 'PythonRoots.test_blocking_mode_blocks_it'),
    ('boundary-outside-roots-message', "if edge.get('why') == 'outside-roots':\n                        message +=",
     "if False:\n                        message +=",
     W2 + 'PythonRoots.test_blocking_mode_blocks_it'),
    ('boundary-outside-roots-hides-third-party', "if '.' not in roots and resolve_dotted([], edge, universe):",
     "if '.' not in roots:",
     W2 + 'PythonRoots.test_third_party_and_standard_library_imports_stay_external_and_silent'),
    ('boundary-baseline-nul-blocks', "decision = 'baseline' if decision == 'recheck' else 'nul'", "decision = 'nul'",
     W2 + 'BaselineParseFailure.test_an_unchanged_file_with_a_nul_byte_is_not_blocked_by_an_unrelated_deletion'),
    ('boundary-baseline-nul-tolerates-changes', "decision = 'baseline' if decision == 'recheck' else 'nul'", "decision = 'baseline'",
     W2 + 'BaselineParseFailure.test_a_changed_file_that_already_had_a_nul_byte_still_blocks'),
    ('boundary-read-failure-dropped', "problems.append((f'cannot read ({error})', None))", 'pass',
     W2 + 'BaselineParseFailure.test_an_unreadable_file_is_a_read_failure_whether_or_not_it_changed'),
    ('docs-boundary-resolver-limits', 'Resolution is case-sensitive and static.', 'Resolution is static.',
     W2 + 'ResidualRisks.test_the_resolver_limits_are_documented'),
]

# Stage 4 npm acceptance: the Core identity guard of a candidate (CTO decision, Track A/B final integration closure).
NG = 'test_npm_acceptance_guard.'
MUTATIONS += [
    ('npm-guard-candidate-core-unchecked',
     "require(core == git('show', rev + ':src/dune_hooks/core.py', cwd=cwd), 'Core differs from the candidate revision')", 'pass',
     NG + 'CandidateCore.test_the_bundle_must_carry_the_exact_core_of_the_candidate_revision'),
    ('npm-guard-compares-the-fixed-base',
     "require(core == git('show', rev + ':src/dune_hooks/core.py', cwd=cwd), 'Core differs from the candidate revision')",
     "require(core == git('show', base + ':src/dune_hooks/core.py', cwd=cwd), 'Core differs from the candidate revision')",
     NG + 'CandidateCore.test_a_candidate_that_changes_core_is_verified_against_its_own_revision'),
    ('npm-guard-historical-baseline-dropped', "    if rev == base:\n", "    if False:\n",
     NG + 'HistoricalBaseline.test_the_baseline_is_also_held_to_its_pinned_digest'),
    ('npm-guard-baseline-pin-dropped', "require(digest(core) == base_sha256 and core == git(", "require(True and core == git(",
     NG + 'HistoricalBaseline.test_the_baseline_is_also_held_to_its_pinned_digest'),
    ('npm-guard-abbreviated-revision', "len(rev) == 40 and all(", "all(",
     NG + 'CandidateCore.test_the_revision_must_be_a_full_lowercase_commit_id'),
    ('npm-guard-uppercase-revision', "all(c in '0123456789abcdef' for c in rev)", 'True',
     NG + 'CandidateCore.test_the_revision_must_be_a_full_lowercase_commit_id'),
    ('npm-guard-not-applied', "    check_core(files['python/dune_hooks/core.py'], rev)", '    pass',
     NG + 'Wiring.test_audit_applies_the_guard_to_the_payload_revision_and_not_to_the_fixed_base'),
    ('npm-guard-applied-to-the-fixed-base', "check_core(files['python/dune_hooks/core.py'], rev)",
     "check_core(files['python/dune_hooks/core.py'], BASE)",
     NG + 'Wiring.test_audit_applies_the_guard_to_the_payload_revision_and_not_to_the_fixed_base'),
    ('npm-manifest-check-dropped', "require(manifest['files'] == {f: digest(files[f]) for f in expected}, 'manifest')", 'pass',
     NG + 'Wiring.test_the_other_integrity_checks_of_audit_are_still_in_place'),
    ('npm-tree-check-dropped', "require(bundle['source']['tree'] == git('rev-parse', rev + '^{tree}').decode().strip(), 'tree')", 'pass',
     NG + 'Wiring.test_the_other_integrity_checks_of_audit_are_still_in_place'),
    ('npm-blob-check-dropped', "require(files[name] == git('cat-file', 'blob', blob), path)", 'pass',
     NG + 'Wiring.test_the_other_integrity_checks_of_audit_are_still_in_place'),
    ('docs-npm-core-identity', 'Core identity of a candidate', 'Core check',
     NG + 'Wiring.test_the_rule_is_documented'),
]

if os.name == 'nt':
    MUTATIONS += [
        ('node-trust-windows-extensions', "NODE_NAMES = ('node.exe',) if os.name == 'nt' else ('node',)",
         "NODE_NAMES = ('node.exe', 'node.cmd') if os.name == 'nt' else ('node',)",
         ET + 'TrustedNode.test_only_a_real_node_executable_qualifies'),
        ('node-trust-windows-rooted-entry', "return os.path.isabs(entry) and (os.name != 'nt' or bool(os.path.splitdrive(entry)[0]))",
         'return os.path.isabs(entry)',
         ET + 'TrustedNode.test_a_windows_rooted_entry_without_a_drive_is_not_a_fixed_place'),
    ]
else:
    MUTATIONS += [
        ('node-trust-executable-bit', "if not os.path.isfile(found) or (os.name != 'nt' and not os.access(found, os.X_OK)):",
         'if not os.path.isfile(found):',
         ET + 'TrustedNode.test_only_a_real_node_executable_qualifies'),
    ]

if os.name == 'nt':
    MUTATIONS.append(('evidence-command-resolution',
                      "    return [find_program(root, command[0]) or (str(root / command[0]) if pathlike else command[0]), *command[1:]]",
                      "    return command",
                      'test_dune_cli.Entrypoints.test_evidence_command_resolves_like_a_shell_would'))


MUTATIONS += [
    ('duplication-numeric-suffix-only', 'if part.start != stop or not (part.type',
     'if True or not (part.type', 'test_duplication_h3b.DigitBoundary.test_legacy_numeric_region'),
    ('duplication-numeric-gap', 'if part.start != stop or not (part.type',
     'if not (part.type', 'test_duplication_h3b.DigitBoundary.test_legacy_numeric_region'),
    ('duplication-numeric-replay', 'fragments.append(part.string)',
     'fragments.extend([part.string] * 2)', 'test_duplication_h3b.DigitBoundary.test_legacy_numeric_region'),
    ('duplication-h3b-number', 'token.type in (tokenize.NUMBER, tokenize.OP)',
     'token.type in (tokenize.OP,)', 'test_duplication_h3b.DigitBoundary.test_legacy_fragments_on_every_runtime'),
    ('duplication-h3b-unicode-digit', 'token.type in (tokenize.NUMBER, tokenize.OP)',
     'token.type in (tokenize.NUMBER,)', 'test_duplication_h3b.DigitBoundary.test_legacy_fragments_on_every_runtime'),
    ('duplication-h3b-swallow-operator', 'if not identifier_character(character, False):',
     'if False:', 'test_duplication_h3b.DigitBoundary.test_legacy_fragments_on_every_runtime'),
    ('duplication-h3b-discard-suffix', 'suffix = token.string[length:]', "suffix = ''",
     'test_duplication_h3b.DigitBoundary.test_legacy_fragments_on_every_runtime'),
    ('duplication-h3b-join-gap', 'if joins and token.type in (tokenize.NUMBER, tokenize.OP):',
     'if pending is not None and token.type in (tokenize.NUMBER, tokenize.OP):',
     'test_duplication_h3b.DigitBoundary.test_numbers_and_whitespace'),
]


MUTATIONS += [
    ('git-monitor-enabled', "'core.fsmonitor=false'", "'core.fsmonitor='",
     'test_diagnostic_integrity.Diagnostics.test_batch_and_plumbing_share_the_read_only_environment'),
    ('git-missing-fetch-guard', "'GIT_NO_LAZY_FETCH': '1'", "'GIT_NO_LAZY_FETCH': '0'",
     'test_diagnostic_integrity.Diagnostics.test_batch_and_plumbing_share_the_read_only_environment'),
    ('cli-tracking-failure-hidden', "report['issues'].append(report['tracking']['message'])", "pass",
     'test_diagnostic_integrity.Diagnostics.test_git_failures_preserve_registration_path_and_adapter_diagnostics'),
]


DIAGNOSTIC = 'test_diagnostic_integrity.Diagnostics.'
REGISTRATION = 'test_deployment_readiness.CoreOrder.test_reporting_isolates_bad_registrations_without_authorizing_writes'
MUTATIONS += [
    ('registration-aborts-overview', 'if not reporting:\n                raise ValueError(f\'Invalid installation manifest entry for global',
     'if True:\n                raise ValueError(f\'Invalid installation manifest entry for global', REGISTRATION),
    ('registration-health-hidden', "if registered_scope and not valid_registration(installed):",
     'if False:', REGISTRATION),
    ('registration-report-omitted', "'coreStatus': 'invalid-registration',", '',
     REGISTRATION),
    ('git-directory-alias', 'for start in {written, Path(os.path.realpath(written))}:', 'for start in {written}:',
     DIAGNOSTIC + 'test_git_selection_checks_both_sides_of_a_directory_link'),
    ('W1', 'for start in {written, Path(os.path.realpath(written))}:',
     'for start in {Path(os.path.realpath(written))}:',
     DIAGNOSTIC + 'test_git_selection_keeps_the_written_checkout_of_an_outward_link'),
    ('cli-D-malformed-ignore', "if len(fields) != 5 or not fields[1].isdigit() or fields[3:] != [name.encode(), b'']:",
     'if False:', DIAGNOSTIC + 'test_tracking_timeout_malformed_ignore_and_unknown_shallow_status'),
    ('D-explicit-git-unchecked', 'if not explicit.is_absolute() or os.path.normcase(explicit.name) != binary:',
     'if False:', DIAGNOSTIC + 'test_git_dispatch_name_and_verified_image_are_independent'),
    ('D-unavailable-as-missing', "        return 'unordered', 'unavailable'",
     "        return 'unordered', 'missing'", DIAGNOSTIC + 'test_registration_and_access_failures_are_distinct'),
    ('cli-D-track-except-narrow', "except (TrackingError, OSError, subprocess.SubprocessError) as error:\n        report['tracking']",
     "except TrackingError as error:\n        report['tracking']", DIAGNOSTIC + 'test_tracking_timeout_malformed_ignore_and_unknown_shallow_status'),
    ('cli-D-shallow-except', '        except subprocess.SubprocessError as error:\n            shallow = False',
     '        except ZeroDivisionError as error:\n            shallow = False', DIAGNOSTIC + 'test_tracking_timeout_malformed_ignore_and_unknown_shallow_status'),
    ('D-cwd-written-only', 'for place in (written, folder, os.path.dirname(found)))',
     'for place in (written,))', DIAGNOSTIC + 'test_git_selection_keeps_the_written_checkout_of_an_outward_link'),
    ('D-reg-no-path-core', "all(isinstance(entry.get(k), str) and entry[k] for k in ('path', 'core'))",
     'True', DIAGNOSTIC + 'test_registration_and_access_failures_are_distinct'),
    ('sg-metadata', "        return incomplete(f'Git worktree discovery failed",
     "        return {} if True else incomplete(f'Git worktree discovery failed",
     'test_stop_gate.StopGate.test_corrupt_metadata_is_incomplete_until_repaired'),
    ('sg-retained', "if marker_exists(folder / '.dune-hook.json') or governed(home, folder):",
     "if marker_exists(folder / '.dune-hook.json'):",
     'test_stop_gate.StopGate.test_approved_root_lost_inside_an_outer_checkout_never_falls_through'),
    ('sg-project-root', 'if repository_marker(Path(cwd).resolve(strict=True)) != root:', 'if False:',
     'test_stop_gate.StopGate.test_warning_and_fatal_are_distinct_from_other_git_failures'),
    ('sg-bare', "if bare.returncode or bare.stdout.strip() != b'true':", 'if True:',
     'test_stop_gate.StopGate.test_bare_layouts_skip_only_without_governance_and_worktrees_still_run'),
    ('cli-sg-exact-remove', "core.safe_path(value).resolve() if action == 'remove' else detect(value)", 'detect(value)',
     'test_stop_gate.OwnerRecovery.test_explicit_inner_release_and_remove_cannot_select_the_outer_checkout'),
    ('sg-identity', '    if root != marker:', '    if False:',
     'test_stop_gate.StopGate.test_unknown_identity_is_not_a_nonproject'),
    ('sg-timeout', "        return incomplete('Git worktree discovery timed out. Inspect local Git, then retry dune diagnose.')",
     '        return {}', 'test_stop_gate.StopGate.test_missing_tool_timeout_and_unexpected_exit_never_request_continuation'),
    ('index-object-retention', 'except (subprocess.CalledProcessError, GitObjectUnavailable) as error:',
     'except subprocess.CalledProcessError as error:', DIAGNOSTIC + 'test_missing_index_blob_preserves_other_staged_findings'),
    ('lifecycle-promised-blob', "            if blob is None:", "            if blob is None:\n                result[commit] = 'not a blob object'\n                continue\n            if False:",
     DIAGNOSTIC + 'test_partial_policy_history_missing_is_not_invalid'),
    ('partial-object-guidance', "f'Incomplete Git check ({context}): required {operation} unavailable locally. '",
     "'Incomplete Git check. '", DIAGNOSTIC + 'test_partial_clone_complete_and_missing_objects_recover_without_implicit_fetch'),
    ('git-multicall', "command = ['git', '--no-pager'", "command = [trusted_git(root), '--no-pager'",
     DIAGNOSTIC + 'test_git_dispatch_name_and_verified_image_are_independent'),
    ('nonrepo-git-child', "if marker_exists(d / '.git')), None)", "if marker_exists(d / '.git')), start)",
     DIAGNOSTIC + 'test_outside_repository_stop_allows_git_in_a_child_directory'),
    ('registration-local-batch', 'if not reporting:\n        for root, entry', 'if False:\n        for root, entry',
     'test_deployment_readiness.CoreOrder.test_project_only_damage_stops_batch_enumeration_before_install'),
    ('cli-registration-preview', "if not all_scopes:", 'if True:', REGISTRATION),
    ('cli-recovery-advice', "if status in ('missing', 'modified', 'unavailable'):", 'if False:',
     'test_deployment_readiness.CoreOrder.test_matching_release_directory_does_not_prove_integrity'),
    ('git-implicit-search', 'executable=trusted_git(root),', '',
     DIAGNOSTIC + 'test_git_selection_ignores_checkout_cwd_and_relative_entries'),
    ('cli-root-mismatch', 'if root != marker:', 'if False:',
     DIAGNOSTIC + 'test_wrong_root_does_not_redirect_diagnostics'),
    ('cli-ignore-error', 'if ignored.returncode not in (0, 1):', 'if False:',
     DIAGNOSTIC + 'test_ignore_probe_failure_cannot_authorize_a_write'),
    ('proposal-unknown-tracking', "if deployment.get('tracking', {}).get('tracked', False) is None:", 'if False:',
     DIAGNOSTIC + 'test_unknown_tracking_is_an_incomplete_discovery_report'),
]
if os.name == 'nt':
    DOCUMENTS['deployment-reparse'] = 'tools/deploy/Invoke-CrossMachineCheck.ps1'
    MUTATIONS.append(('deployment-reparse', 'if ($part) { continue }', 'if ($false) { continue }',
                      'test_cross_machine_deploy.RefsAndCoreTests.test_tools_reached_through_a_junction_are_ineligible'))


# Independent PR 24 R2 inventory mutations. Keep the original IDs and replacements.
INV = 'test_deployment_inventory_extra.InventoryGuardTests.'
WIN = 'test_deployment_inventory_extra.InventoryWindowTests.'
ORIGINAL = 'test_cross_machine_deploy.InventoryTests.test_install_window_is_independent_of_check_window'
MUTATIONS += [
    ('inventory-N11', "    return stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT",
     '    return False', INV + 'test_unreadable_vanished_or_linked_files_never_produce_a_result'),
    ('inventory-N12', '            if tree:\n                raise\n',
     '', INV + 'test_unreadable_vanished_or_linked_files_never_produce_a_result'),
    ('inventory-N13', " or digest != prior['policySha256']",
     '', ORIGINAL),
    ('inventory-N14', "return 3 if report.get('unexpected') else 0",
     'return 0', ORIGINAL),
    ('inventory-N15', " and\n                      str(backup / path.relative_to(backup).parts[0] / 'restore.json') in after)",
     ')', INV + 'test_only_new_journaled_backup_sessions_are_allowed'),
    ('inventory-N16', '                      path.relative_to(backup).parts[0] not in previous_sessions and\n',
     '', INV + 'test_only_new_journaled_backup_sessions_are_allowed'),
    ('inventory-N17', "        raise ValueError('permission outside measured scope')",
     '        pass', INV + 'test_permission_must_be_inside_the_measured_scope'),
    ('inventory-N18', "        raise ValueError('store evidence outside measured trees')",
     '        pass', INV + 'test_evidence_stays_outside_and_is_never_overwritten'),
    ('inventory-N19', 'for k in before.keys() | after.keys()',
     'for k in after.keys()', INV + 'test_deleted_tree_file_is_unexpected'),
    ('inventory-N20', "args.output.open('x'",
     "args.output.open('w'", INV + 'test_evidence_stays_outside_and_is_never_overwritten'),
    ('inventory-N21', "prior['phase'] != 'before' or ",
     '', INV + 'test_after_file_is_not_a_baseline'),
    ('inventory-N22', 'before.get(k) != after.get(k)',
     '(k in before) != (k in after)', ORIGINAL),
    ('inventory-N23', 'len(path.relative_to(backup).parts) >= 2 and',
     '', WIN + 'test_loose_file_cannot_inherit_a_journal_from_an_earlier_visit'),
    ('inventory-N24', '            for child in path.iterdir():\n                visit(child, True)',
     '            for child in path.iterdir():\n                try: visit(child, True)\n                except OSError: pass', INV + 'test_unreadable_vanished_or_linked_files_never_produce_a_result'),
]


V3 = 'test_hardening_v3.Updates.'
STOP_V3 = 'test_stop_gate.StopGate.'
WINDOW = 'test_deployment_inventory_extra.InventoryWindowTests.'
DOCUMENTS['rehearsal-historical-git'] = 'tools/deploy/rollback_rehearsal.py'
MUTATIONS += [
    ('v3-exception-boundary', 'except Exception as error:\n        # The native run protocol',
     'except ValueError as error:\n        # The native run protocol',
     STOP_V3 + 'test_deep_json_and_unexpected_validator_failure_are_terminal'),
    ('v3-recursive-comments', 'except (SyntaxError, ValueError, tokenize.TokenError, RecursionError) as error:',
     'except (SyntaxError, ValueError, tokenize.TokenError) as error:',
     STOP_V3 + 'test_deep_comments_parse_error_is_a_finding'),
    ('v3-misplaced', 'For a misplaced .dune-hook.json only', 'For release --project',
     STOP_V3 + 'test_misplaced_adapter_recovery_preserves_outer_governance'),
    ('cli-v3-partial', "'previewComplete': not issues", "'previewComplete': True",
     V3 + 'test_partial_preview_retains_healthy_projects_and_refuses_partial_batch'),
    ('cli-v3-interpreter-review', "or not info['interpreterMatchesCli']", 'or False',
     V3 + 'test_interpreter_drift_disabled_and_forged_pin_never_intact'),
    ('v3-disabled', "and not additional and not config.get('disableAllHooks')", 'and not additional',
     V3 + 'test_interpreter_drift_disabled_and_forged_pin_never_intact'),
    ('v3-no-python', 'bool(core_ok and present and not additional', 'bool(core_ok and not additional',
     V3 + 'test_interpreter_drift_disabled_and_forged_pin_never_intact'),
    ('v3-unowned', "or '/dune/core.py' in text", 'or False', V3 + 'test_legacy_coexistence_requires_owner_review'),
    ('v3-missing-override', "if status == 'verified' and (relation in", "if (relation in",
     V3 + 'test_package_version_mismatch_and_no_override_for_lost_pin'),
    ('v3-restore-barrier', "if journal['phase'] == 'complete':", 'if False:',
     V3 + 'test_occupied_file_recovery_and_interrupted_restore'),
    ('v3-home-binding', 'or not same_home(str(core.parents[2]), home)):', 'or True):',
     V3 + 'test_home_identity_preserves_case_and_refuses_a_copied_home'),
    ('v3-home-copy', 'not same_home(journal.get(\'home\'), home) or not isinstance(journal.get(\'files\'), list)',
     "not isinstance(journal.get('files'), list)", V3 + 'test_home_identity_preserves_case_and_refuses_a_copied_home'),
    ('v3-new-scope', '                    check_replacement(recorded, content, accept_core)', '                    pass',
     V3 + 'test_stale_cli_cannot_expand_a_newer_installation'),
    ('v3-write-validation', 'if any(snapshot(path) != after for path, _, after in changes):', 'if False:',
     V3 + 'test_lock_visibility_and_last_write_verification'),
    ('inventory-N-protected', "if args.output.resolve() in {absolute(name) for name in policy['files']}:",
     'if False:', WINDOW + 'test_protected_output_and_protected_link_cannot_be_written'),
    ('inventory-N-scope', 'if not any(root in backup.parents for root in trees):', 'if False:',
     WINDOW + 'test_inventory_rejects_unowned_backup_and_odd_paths'),
    ('inventory-N-odd', 'raise ValueError(f\'unexpected type: {path}\')', 'pass',
     WINDOW + 'test_inventory_rejects_unowned_backup_and_odd_paths'),
    ('rehearsal-historical-git', '    module.subprocess = FixtureProcesses(resolve_git())', '    pass',
     'test_cross_machine_deploy.RehearsalTests.test_historical_import_binds_git_calls_to_the_selected_executable'),
]


RECOVERY = 'test_hardening_v3_followup.RecoveryAndInterpreter.'
RECEIPTS = 'test_rc4.Receipts.'
MANIFEST = 'test_rc4.Manifest.'
MUTATIONS += [
    ('rc4-wrong-transaction', '        require_recovered(home, directory)', '        pass',
     RECOVERY + 'test_restore_refuses_while_a_different_transaction_is_pending'),
    ('cli-rc4-interpreter', " or details.get('interpreter') != sys.executable:", ':',
     RECOVERY + 'test_another_interpreter_is_an_installation_issue_for_each_scope'),
    ('rc4-last-write', '\n        if any(snapshot(path) != before for path, before, _ in changes):', '\n        if False:',
     RECOVERY + 'test_restore_verifies_the_last_write_and_never_reuses_a_restored_backup_over_an_edit'),
    ('rc4-used-journal', "if journal['phase'] == 'restored':", 'if False:',
     RECOVERY + 'test_restore_verifies_the_last_write_and_never_reuses_a_restored_backup_over_an_edit'),
    ('rc4-writer', '    require_recovered(home)\n    changes =', '    changes =',
     RECOVERY + 'test_every_writer_waits_for_a_pending_transaction'),
    ('rc4-other-home', "'core.py' in text and '--core-sha' in text", 'False',
     RECOVERY + 'test_a_managed_hook_of_another_home_is_a_competing_definition'),
    ('cli-rc4-lock', 'if pending or locked:', 'if pending:',
     RECOVERY + 'test_lock_module_version_and_unknown_approval_key_are_reported'),
    ('cli-rc4-version', 'return __version__ == core.VERSION and (', 'return (',
     RECOVERY + 'test_lock_module_version_and_unknown_approval_key_are_reported'),
    ('cli-rc4-key', "issues.append('Invalid approval key. Review the database manually.')", 'pass',
     RECOVERY + 'test_lock_module_version_and_unknown_approval_key_are_reported'),
    ('rc4-manifest', "state['schemaVersion'] = MANIFEST_SCHEMA", 'pass',
     MANIFEST + 'test_promote_and_restore_legacy'),
    ('cli-rc4-downgrade', "if details.get('coreRelation') == 'upgrade':", 'if False:',
     MANIFEST + 'test_legacy_command_downgrade_warning'),
    ('rc4-pass', "audit['decision'] = 'PASS'", "audit['decision'] = 'SKIP_NOT_APPLICABLE'",
     RECEIPTS + 'test_distinguish_pass_and_skip'),
    ('rc4-stop', "audit['decision'] = 'STOP'", "audit['decision'] = 'INCOMPLETE'",
     RECEIPTS + 'test_terminal_and_incomplete'),
    ('rc4-missing-core', "'continue':False", "'continue':True",
     RECEIPTS + 'test_cached_handler_after_rollback'),
]


# RC4-N03. Preserve the original 23 transformations, including two double faults.
FOLLOW = 'test_rc4_followup.ReceiptFollowup.test_'
RECEIPT_SOURCES = {}
OBS = 'test_rc4_observer.Batch.'
RECEIPT_CONTROLS = [
    ('rc4-observe-ambiguous', 'tools/observe_decisions.py', 'len(options) != 1 or claims[options[0]] != 1',
     'claims[options[0]] != 1', OBS + 'test_ambiguous_replay_and_deltas'),
    ('rc4-observe-history', 'tools/observe_decisions.py', "key in batch.get('history', []) or ", '',
     OBS + 'test_ambiguous_replay_and_deltas'),
    ('rc4-observe-proof', 'tools/observe_decisions.py', "row.get('proofSha256') == event['proofSha256'] and ", '',
     OBS + 'test_concurrent_governed_and_ungoverned'),
    ('rc4-observe-partial', 'tools/observe_decisions.py', "if result['status'] == 'STRICT_CORRELATION_ONLY' else",
     "if result['status'] != 'INCOMPLETE' else", OBS + 'test_codex_completed_never_implies_pass'),
    ('rc4-observe-coverage', 'tools/observe_decisions.py', "'LIMITED' if 'Dune did not check comments in '",
     "'UNKNOWN' if 'Dune did not check comments in '", OBS + 'test_response_and_coverage'),
    ('rc4-observe-exit', 'tools/observe_decisions.py', "and event['exit'] == 0", '',
     OBS + 'test_codex_completed_never_implies_pass'),
    ('rc4-observe-reparse', 'tools/observe_decisions.py', ' & stat.FILE_ATTRIBUTE_REPARSE_POINT)', ' & 0)',
     OBS + 'test_unsafe_paths'),
    ('rc4-observe-host-id', 'tools/observe_decisions.py', "require('turn_id' in event)", "pass",
     OBS + 'test_optional_identifiers_and_event_identity'),
    # receipt dir world-open
    ('rc4-review-01', 'src/dune_hooks/core.py', 'mode=0o700', 'mode=0o777',
     FOLLOW + 'creation_mode_even_with_restrictive_umask'),
    # receipt stores last_assistant_message
    ('rc4-review-02', 'src/dune_hooks/core.py', "'agent_id', 'stop_hook_active')\n    host", "'agent_id', 'stop_hook_active', 'last_assistant_message')\n    host",
     FOLLOW + 'receipt_is_private_and_holds_only_the_documented_fields'),
    # receipt stores cwd and transcript path
    ('rc4-review-03', 'src/dune_hooks/core.py', "'agent_id', 'stop_hook_active')\n    host", "'agent_id', 'stop_hook_active', 'cwd', 'transcript_path')\n    host",
     FOLLOW + 'receipt_is_private_and_holds_only_the_documented_fields'),
    # receipt loses agent_id
    ('rc4-review-04', 'src/dune_hooks/core.py', "'prompt_id', 'agent_id', 'stop_hook_active')\n    host", "'prompt_id', 'stop_hook_active')\n    host",
     FOLLOW + 'receipt_is_private_and_holds_only_the_documented_fields'),
    # no INCOMPLETE override on continue:false
    ('rc4-review-05', 'src/dune_hooks/core.py', "if response.get('continue') is False and audit['decision'] != 'STOP':", 'if False:',
     FOLLOW + 'a_checker_that_ends_the_turn_is_never_a_pass'),
    # PASS even when continue:false
    ('rc4-review-06', 'src/dune_hooks/core.py', "    elif response.get('continue') is not False:\n        audit", '    else:\n        audit',
     FOLLOW + 'dispatch_marks_terminal_before_persistence'),
    # both guards against false PASS removed
    ('rc4-review-07', 'src/dune_hooks/core.py', "if response.get('continue') is False and audit['decision'] != 'STOP':", 'if False:',
     FOLLOW + 'a_checker_that_ends_the_turn_is_never_a_pass'),
    # storage failure replaces host answer
    ('rc4-review-08', 'src/dune_hooks/core.py', "print('dune: decision receipt unavailable; evidence incomplete: ' + str(error), file=sys.stderr)", "wire = b'{}\\n'",
     FOLLOW + 'failure_to_persist_still_blocks'),
    # guard skips hash compare
    ('rc4-review-09', 'src/dune_hooks/core.py', 'if b is not None and hashlib.sha256(b).hexdigest()==s else ', 'if b is not None else ',
     FOLLOW + 'cached_guard_checks_bytes_before_execution'),
    # remove also promotes
    ('rc4-review-10', 'src/dune_hooks/core.py', "if action != 'remove' and (state['agents'] or local):", "if state['agents'] or local:",
     FOLLOW + 'one_legacy_scope_left_by_remove_keeps_schema'),
    # legacy handler no longer recognised
    ('rc4-review-11', 'src/dune_hooks/core.py', 'for old in (False, True))', 'for old in (False,))',
     MANIFEST + 'test_legacy_command_downgrade_warning'),
    # schema 1 issue not reported
    ('rc4-review-12', 'src/dune_hooks/cli.py', "if result.get('installationSchema') == 1 and", 'if False and',
     MANIFEST + 'test_legacy_command_downgrade_warning'),
    # trust status claims verified
    ('rc4-review-13', 'src/dune_hooks/core.py', "'nativeTrustStatus': 'unverified'", "'nativeTrustStatus': 'trusted'",
     MANIFEST + 'test_legacy_command_downgrade_warning'),
    # verifier ignores input hash
    ('rc4-review-14', 'tools/verify_decision.py', "or item['inputSha256'] != hashlib.sha256(text.encode()).hexdigest()\n", '\n',
     FOLLOW + 'verifier_accepts_each_outcome_and_rejects_its_near_miss'),
    # verifier ignores host id mismatch
    ('rc4-review-15', 'tools/verify_decision.py', 'json.dumps(host, sort_keys=True) != json.dumps(expected, sort_keys=True)', 'False',
     FOLLOW + 'host_id_independent_of_request_digest_and_stop_shape'),
    # verifier ignores both request checks
    ('rc4-review-16', 'tools/verify_decision.py', "or item['inputSha256'] != hashlib.sha256(text.encode()).hexdigest()\n", '\n',
     FOLLOW + 'verifier_accepts_each_outcome_and_rejects_its_near_miss'),
    # verifier needs no session/turn id
    ('rc4-review-17', 'tools/verify_decision.py', "or not any(isinstance(host.get(key), str) and host[key].strip()\n                           for key in ('turn_id', 'prompt_id', 'agent_id'))", '',
     FOLLOW + 'verifier_accepts_each_outcome_and_rejects_its_near_miss'),
    # verifier ignores end time
    ('rc4-review-18', 'tools/verify_decision.py', "<= timestamp(item['finishedAt']) <= timestamp(trace['end'])", "<= timestamp(item['finishedAt'])",
     FOLLOW + 'verifier_accepts_each_outcome_and_rejects_its_near_miss'),
    # verifier: SKIP accepted though project is governed
    ('rc4-review-19', 'tools/verify_decision.py', "if not result and trace['proofSha256'] is None and 'proofSha256' not in item:", 'if True:',
     FOLLOW + 'verifier_accepts_each_outcome_and_rejects_its_near_miss'),
    # verifier: STOP accepted without continue:false
    ('rc4-review-20', 'tools/verify_decision.py', "and result.get('continue') is False\n                and result.get('stopReason')", '',
     FOLLOW + 'host_id_independent_of_request_digest_and_stop_shape'),
    # verifier: PASS accepted with a block answer
    ('rc4-review-21', 'tools/verify_decision.py', "set(result) <= {'continue', 'systemMessage', 'suppressOutput'}", 'True',
     FOLLOW + 'verifier_accepts_each_outcome_and_rejects_its_near_miss'),
    # verifier CLI accepts several receipts
    ('rc4-review-22', 'tools/verify_decision.py', 'len(paths) != 1 or paths[0].is_symlink()', 'not paths',
     FOLLOW + 'verifier_command_needs_exactly_one_receipt_and_reports_by_exit_code'),
    # verifier CLI exit 0 on INCOMPLETE
    ('rc4-review-23', 'tools/verify_decision.py', "return int(decision == 'INCOMPLETE')", 'return 0',
     FOLLOW + 'verifier_command_needs_exactly_one_receipt_and_reports_by_exit_code'),
]
for control, path, before, after, target in RECEIPT_CONTROLS:
    RECEIPT_SOURCES[control] = path
    MUTATIONS.append((control, before, after, target))


# PR 31 independent review. Keep its order. DR-05 changed only the two reason anchors (21/22).
LIMITED = 'test_rc4_limited.Limited.test_'
LIMITED_CONTROLS = [
    # core pin not compared
    ('dr08-01', "'agent', 'root', 'coreSha256', 'hook_event_name'",
     "'agent', 'root', 'hook_event_name'", LIMITED + 'independent_pins'),
    # root not compared
    ('dr08-02', "'agent', 'root', 'coreSha256', 'hook_event_name'",
     "'agent', 'coreSha256', 'hook_event_name'", LIMITED + 'independent_pins'),
    # agent not compared
    ('dr08-03', "'agent', 'root', 'coreSha256', 'hook_event_name'",
     "'root', 'coreSha256', 'hook_event_name'", LIMITED + 'independent_pins'),
    # event name not compared
    ('dr08-04', "'coreSha256', 'hook_event_name', *IDS",
     "'coreSha256', *IDS", LIMITED + 'independent_pins'),
    # ids not compared
    ('dr08-05', "'hook_event_name', *IDS, 'stop_hook_active'):\n        if k in event and",
     "'hook_event_name', 'stop_hook_active'):\n        if k in event and", LIMITED + 'independent_pins'),
    # window start ignored
    ('dr08-06', "(stamp(event['start']) <= stamp(row['startedAt']) <=",
     "(stamp(row['startedAt']) <=", LIMITED + 'independent_pins'),
    # window end ignored
    ('dr08-07', "<= stamp(row['finishedAt']) <= stamp(event['end']))",
     "<= stamp(row['finishedAt']))", LIMITED + 'independent_pins'),
    # response hash ignored
    ('dr08-08', "if response is not None and sha256",
     "if False and sha256", LIMITED + 'shapes'),
    # receipt claimed twice allowed
    ('dr08-09', "elif len(options) != 1 or claims[options[0]] != 1:",
     "elif len(options) != 1:", LIMITED + 'delta_invariants'),
    # duplicate event id allowed
    ('dr08-10', "require(key not in ids)",
     "pass", LIMITED + 'delta_invariants'),
    # unpaired receipt silent
    ('dr08-11', "problems.append('UNPAIRED_RECEIPT')",
     "pass", LIMITED + 'delta_invariants'),
    # unmatched event silent
    ('dr08-12', "problems.append('UNMATCHED_EVENT')",
     "pass", LIMITED + 'delta_invariants'),
    # missing delta file silent
    ('dr08-13', "problems.append('INCOMPLETE_DELTA')",
     "pass", LIMITED + 'delta_invariants'),
    # changed snapshot allowed
    ('dr08-14', "require(before.items() <= after.items(), 'changed snapshot')",
     "pass", LIMITED + 'delta_invariants'),
    # receipt in before allowed
    ('dr08-15', " or key in batch.get('before', {})",
     "", LIMITED + 'delta_invariants'),
    # delta hash ignored
    ('dr08-16', "elif expected.get(key) != sha256(row_bytes).hexdigest():",
     "elif key not in expected:", LIMITED + 'delta_invariants'),
    # INCOMPLETE receipt accepted
    ('dr08-17', " and result != 'INCOMPLETE')\n    verified",
     ")\n    verified", LIMITED + 'independent_pins'),
    # blocked/stopped not checked
    ('dr08-18', "require(result == {'stopped': 'STOP', 'blocked': 'REMEDIATE'}[event['observation']])",
     "pass", LIMITED + 'completion_and_conflict'),
    # PASS allows any answer
    ('dr08-19', "require(response.keys() <= {'continue', 'systemMessage', 'suppressOutput'}\n                    and response.get('continue', True) is True)",
     "pass", LIMITED + 'shapes'),
    # SKIP allows any answer
    ('dr08-20', "require(not response)",
     "pass", LIMITED + 'shapes'),
    # REMEDIATE shape unchecked
    ('dr08-21', "require(response.get('decision') == 'block' and reason(response.get('reason'))\n                    and response.get('continue', True) is True)",
     "pass", LIMITED + 'shapes'),
    # STOP shape unchecked
    ('dr08-22', "require(response.get('continue') is False and reason(response.get('stopReason')))",
     "pass", LIMITED + 'shapes'),
    # host failed exit accepted
    ('dr08-23', "type(event['exit']) is int and event['exit'] == 0)",
     "type(event['exit']) is int)", LIMITED + 'independent_pins'),
    # codex failed treated completed
    ('dr08-24', "'stopped': 'stopped'}[run['status']]",
     "'stopped': 'stopped'}.get(run['status'], 'completed')", LIMITED + 'independent_pins'),
    # native conflicts ignored
    ('dr08-25', "require(type(event[name]) is type(value) and event[name] == value)",
     "pass", LIMITED + 'independent_pins'),
    # REMEDIATE/STOP active unchecked
    ('dr08-26', "require(host.get('stop_hook_active', False) == (result == 'STOP'))",
     "pass", LIMITED + 'shapes'),
    # proof not required for governed
    ('dr08-27', "require('proofSha256' in row and (row['checkerExecuted'] or row['rules']))",
     "pass", LIMITED + 'independent_pins'),
    # exit code 0 for LIMITED
    ('dr08-28', "'LIMITED': 2}",
     "'LIMITED': 0}", LIMITED + 'delta_invariants'),
    # hardlink accepted
    ('dr08-29', " and info.st_nlink == 1",
     "", OBS + 'test_unsafe_paths'),
    # Claude without distinguishing evidence accepted
    ('dr08-30', "require({'response', 'stdout', 'prompt_id', 'agent_id'} & event.keys())",
     "pass", LIMITED + 'independent_pins'),
]
for control, before, after, target in LIMITED_CONTROLS:
    RECEIPT_SOURCES[control] = 'tools/observe_decisions.py'
    MUTATIONS.append((control, before, after, target))

# The independent suite removes two distinct checks in each of these cases.
SECOND_FAULT = {'rc4-review-07': 'rc4-review-06', 'rc4-review-16': 'rc4-review-15'}
RECEIPT_EDITS = {control: (before, after) for control, _, before, after, _ in RECEIPT_CONTROLS}


def probe(test, directory, env, evidence, label):
    path = directory / (label + '.json')
    command = [sys.executable, '-B', '-X', 'utf8', 'negative_probe.py', test, str(path)]
    result = {'exitCode': None, 'targets': [], 'events': [], 'status': 'ERROR'}
    try:
        process = subprocess.run(command, cwd=directory / 'tests', env=env,
                                 capture_output=True, timeout=90)
        result['exitCode'] = process.returncode
        output = process.stdout + process.stderr
        if path.is_file():
            result.update(json.loads(path.read_bytes()))
    except subprocess.TimeoutExpired as error:
        result['status'] = 'TIMEOUT'
        output = (error.stdout or b'') + (error.stderr or b'') + b'\n90s timeout'
    except (OSError, ValueError) as error:
        output = str(error).encode('utf-8')
    if evidence:
        (evidence / (label + '.log')).write_bytes(output)
    result['log'] = label + '.log'
    result['logSha256'] = hashlib.sha256(output).hexdigest()
    result['environmentMissing'] = any(
        event['exception'] == 'ModuleNotFoundError' or
        'in tests/parsers first' in event['detail'] for event in result['events'])
    return result


def classify(test, result, *, baseline):
    if result['status'] == 'TIMEOUT':
        return 'TIMEOUT'
    if baseline and result['environmentMissing']:
        return 'ENVIRONMENT_MISSING'
    invalid = 'INVALID_BASELINE' if baseline else 'ERROR'
    if (result['targets'] != [test] or result.get('expected') or result.get('unexpected')
            or result.get('skipped') or result['exitCode'] not in (0, 1)):
        return invalid
    if result['exitCode'] == 0 and result.get('ok') and not result['events']:
        return 'PASS' if baseline else 'SURVIVED'
    if baseline or result['exitCode'] != 1 or result.get('ok') is not False:
        return invalid
    if any(event['target'] != test or event['exception'] in ('SyntaxError', 'ImportError', 'ModuleNotFoundError')
           for event in result['events']):
        return 'ERROR'
    if any(event['assertion'] for event in result['events']):
        return 'KILLED'
    return 'ERROR'


# Update controls use the same isolated baseline and assertion-only kill classification.
UPDATE_CONTROLS = [
    ('history-hash', 'updates', 'core.digest(image.read_bytes()) != before', 'False',
     'Plans.test_history_evidence'),
    ('history-members', 'updates', 'if {f.name for f in backup.iterdir()} != expected:', 'if False:',
     'Plans.test_history_evidence'),
    ('history-pending', 'updates', 'requested = journal is not None', 'requested = False',
     'Plans.test_history_before_restore'),
    ('history-shape', 'updates', "if created_release and (requested or journal['phase'] == 'restored'):", 'if False:',
     'Plans.test_history_without_preimages'),
    ('history-later', 'updates', 'later_changes(home, backup, before) if phase', 'before if phase',
     'Plans.test_history_without_preimages'),
    ('history-inventory', 'updates', 'journal = history_evidence(home, directory)\n        for entry',
     "journal = core.read_json(directory / 'restore.json')\n        for entry", 'Plans.test_history_evidence'),
    ('history-recovery', 'updates', '        history_evidence(home, backup, journal)',
     '        pass', 'Plans.test_history_evidence'),
    ('uat-superseded', 'updates', 'restored.discard(path)', 'pass', 'Plans.test_superseded_remnant'),
    ('uat-remnant', 'updates', 'if path in restored:', 'if False:', 'Plans.test_restore_inventory'),
    ('uat-unknown', 'updates', 'if path in restored:', 'if True:', 'Plans.test_restore_inventory'),
    ('uat-scope', 'updates', 'broad |= bool(others)', 'broad |= False', 'Plans.test_restore_scope_warning'),
    ('uat-restored', 'updates', 'Already restored. No further restore needed.', 'Use dune restore again.',
     'Plans.test_recovery_advice'),
    ('uat-history', 'upgrade', "item['rollback'] = None", 'pass', 'Installed.test_uat_cycle'),
    ('uat-launcher', 'cli', "launcher = _forward_origin['launcher']", "launcher = '-c'", 'Installed.test_uat_cycle'),
    ('uat-slot', 'cli', "'kind': 'managed-slot'", "'kind': 'source'", 'Installed.test_uat_cycle'),
    ('n02-anchor', 'upgrade', 'stack.enter_context(kernel_lock(anchor, inspect, anchor=True))',
     'pass', 'Installed.test_interleavings'),
    ('n02-bootstrap', 'cli', '                return _dispatch(argv, ask, interactive)',
     '            return _dispatch(argv, ask, interactive)', 'Installed.test_interleavings'),
    ('n02-pending', 'upgrade', 'if not recovery:', 'if not recovery and pointer is not None:',
     'Installed.test_first_pending'),
    ('n02-parent', 'cli', 'with upgrade.command_lock(argv):',
     'with upgrade.command_lock(argv):\n                pass\n            if True:', 'Installed.test_interleavings'),
    ('n02-child', 'upgrade', 'with command_lock(argv):', 'if True:', 'Installed.test_interleavings'),
    ('n02-reselect', 'upgrade', 'selected == Path(slot)', 'True', 'Installed.test_interleavings'),
    ('r1-entry', 'cli', '                if active:', '                if False:', 'Installed.test_real_entry'),
    ('r1-effective', 'upgrade', "check.stdout.decode().strip() == record['version']", "True",
     'Slots.test_effective_probe'),
    ('r1-consent', 'upgrade', "report['planId'] == args.plan_id", "True", 'Slots.test_consent_and_drift'),
    ('r1-payload', 'upgrade', 'require(MODULE.fullmatch(name),', 'require(True,', 'Slots.test_wheel_boundaries'),
    ('r1-dependency', 'upgrade', "not metadata.get_all('Requires-Dist')", "True", 'Slots.test_wheel_boundaries'),
    ('r1-core-version', 'upgrade', "core.core_identity(data)['version'] == args.version", "True",
     'Slots.test_wheel_boundaries'),
    ('r1-slot', 'upgrade', "actual == record['files'] and ", "", 'Slots.test_slot_and_bootstrap_binding'),
    ('r1-reuse', 'upgrade', "require(current == before, 'Already restored. Refusing reuse')", 'pass',
     'Slots.test_rollback_binding'),
    ('r1-disabled', 'updates', "if config.get('disableAllHooks'):", 'if False:',
     'Plans.test_disabled_and_default_profile'),
    ('r1-default', 'updates', "if path != default and core.other_dune(", 'if False and core.other_dune(',
     'Plans.test_disabled_and_default_profile'),
    ('r1-plan-only', 'core', 'if adoption is not None and not plan_only:', 'if False:',
     'Plans.test_adoption_is_plan_only'),
    ('r1-cardinality', 'core', "if len(matches) != 1:\n                            raise ValueError('Changed or ambiguous",
     "if False:\n                            raise ValueError('Changed or ambiguous", 'Plans.test_adoption_is_plan_only'),
    ('r1-adoption', 'core', 'if other_dune(config, new_handler):', 'if False:', 'Plans.test_adoption_is_plan_only'),
    ('r1-predecessor', 'updates', "if windows and {'hooks': [windows]}", "if False and {'hooks': [windows]}",
     'Plans.test_legacy_system_python'),
    ('r1-registration', 'updates', "('claude', root) in affected", 'False', 'Plans.test_matching_unregistered_document'),
    ('r1-history', 'upgrade', 'phase = historical(entry)', "phase = 'manual'", 'Slots.test_closed_history_phase'),
    ('r1-readers', 'upgrade', 'with writer_lock(inspect=True):\n            return False', 'with writer_lock():\n            return False', 'Slots.test_readers_and_writer'),
    ('all-scope-barrier', 'updates', '    blocked = list(issues)', '    blocked = []',
     'Plans.test_unregistered_blocks_every_batch_write'),
    ('create-consent', 'updates', "    if (report['requiresPlanId'] or args.plan_id is not None)",
     '    if (args.plan_id is not None)', 'Plans.test_empty_explicit_preview_requires_exact_create'),
    ('locked-drift', 'updates', " or current['planId'] != report['planId']:", ':',
     'Plans.test_lock_and_under_lock_replanning'),
    ('independent-pin', 'upgrade', 'core.digest(manifest) == args.pin', 'True',
     'Slots.test_independent_trust_platform_expiry_and_unordered_package'),
    ('downgrade-cli', 'upgrade', 'key >= version(active)', 'True', 'Slots.test_precedence_and_downgrade'),
    ('backup-integrity', 'upgrade', 'core.digest(raw) == tx', 'True',
     'Slots.test_interruption_drift_backup_and_recovery'),
]
for label, module, old, new, case in UPDATE_CONTROLS:
    RECEIPT_SOURCES[label] = 'src/dune_hooks/' + module + '.py'
    MUTATIONS.append((label, old, new, 'test_cli_update.' + case))

RELEASE_CONTROLS = [
    ('release-signature', 'src/dune_hooks/releases.py', 'if proc.returncode == 0:', 'if True:', 'test_releases.Signed.test_signature_boundaries'),
    ('release-namespace', 'src/dune_hooks/releases.py', "'-n', trust.NAMESPACE, '-s'", "'-n', 'other', '-s'",
     'test_releases.Signed.test_complete_cycle'),
    ('release-closed', 'src/dune_hooks/releases.py', "    require(trust.ROOTS, CLOSED)\n    source =", '    source =',
     'test_releases.Signed.test_production_build_is_closed'),
    ('release-purpose', 'src/dune_hooks/releases.py', "data['purpose'] == trust.PURPOSE", 'True', 'test_releases.Signed.test_envelope_boundaries'),
    ('release-repository', 'src/dune_hooks/releases.py', "data['repository'] == trust.REPOSITORY", 'True',
     'test_releases.Signed.test_envelope_boundaries'),
    ('release-expiry', 'src/dune_hooks/releases.py', "data['expires'] > time.time()", 'True', 'test_releases.Signed.test_envelope_boundaries'),
    ('release-revoked', 'src/dune_hooks/releases.py', "if data['version'] in revoked:", 'if False:',
     'test_releases.Signed.test_channels_and_precedence'),
    ('release-channel', 'src/dune_hooks/releases.py', "channel == 'preview' or not (", 'True or not (',
     'test_releases.Signed.test_channels_and_precedence'),
    ('release-draft', 'src/dune_hooks/releases.py', "not row['draft']", 'True', 'test_releases.Signed.test_channels_and_precedence'),
    ('release-origin', 'src/dune_hooks/releases.py', "f'{parts.scheme}://{parts.netloc}' in trust.ORIGINS", 'True',
     'test_releases.Signed.test_network_faults'),
    ('release-downgrade', 'src/dune_hooks/releases.py', 'if order[0] < order[1]:', 'if False:', 'test_releases.Signed.test_no_silent_downgrade'),
    ('release-same-version', 'src/dune_hooks/releases.py', "active == item['core']", 'True', 'test_releases.Signed.test_no_silent_downgrade'),
    ('release-bootstrap', 'src/dune_hooks/releases.py', "upgrade.version(core.VERSION) >= upgrade.version(data['minimumBootstrap'])", 'True',
     'test_releases.Signed.test_envelope_boundaries'),
    ('release-plan-binding', 'src/dune_hooks/upgrade.py', "        report['release'] = args.release", '        pass',
     'test_releases.Signed.test_stale_plan'),
    ('release-consent', 'src/dune_hooks/upgrade.py', 'if not consent(report, ask):', 'if False:', 'test_releases.Signed.test_complete_cycle'),
    ('release-test-root', 'tools/release/verify_release.py', "not any('test' in name for name, _ in trust.ROOTS)", 'True',
     'test_release_tools.ReleaseFolder.test_test_root_never_approves'),
    ('release-official-license', 'tools/release/build_release.py', "(tree / 'LICENSE').is_file(), 'no", "True, 'no",
     'test_release_tools.Gates.test_each_gate'),
    ('winget-loopback', 'tools/release/winget_manifest.py', "require(re.fullmatch(r'http://127", "require(True or re.fullmatch(r'http://127",
     'test_winget.Manifests.test_winget_manifests'),
    ('winget-official', 'tools/release/winget_manifest.py', 'unsigned=bool(candidate)', 'unsigned=True',
     'test_winget.Manifests.test_winget_manifests'),
    ('setup-path-once', 'tools/windows/setup_dune.py', "if any(same(e, folder) for e in text.split(';') if e.strip()):", 'if False:',
     'test_windows_setup.Registration.test_path_is_appended_once_and_removed_exactly'),
    ('setup-hook-runtime', 'tools/windows/setup_dune.py', "if plain(v) + '/' in text]", 'if False]',
     'test_windows_setup.Registration.test_uninstall_keeps_hook_interpreters'),
    ('setup-fail-closed', 'tools/windows/setup_dune.py', "require(Path(root).is_dir(), 'Registered project unavailable: ' + root)", 'pass',
     'test_windows_setup.Registration.test_uninstall_reads_registered_projects_and_fails_closed'),
]
if os.name == 'nt':
    RELEASE_CONTROLS += [
        ('setup-newer-slot', 'tools/windows/setup_dune.py', 'if not explicit and key(effective) > key(version):', 'if False:',
         'test_windows_setup.Lifecycle.test_install_upgrade_own_slots_and_uninstall'),
        ('setup-result-encoding', 'tools/windows/setup_dune.py', "encoding='utf-8-sig')\n    print", "encoding='utf-8')\n    print",
         'test_windows_setup.Lifecycle.test_install_upgrade_own_slots_and_uninstall'),
        ('setup-pending', 'tools/windows/setup_dune.py', "if code or not json.loads(out)['canContinue']:", 'if False:',
         'test_windows_setup.Lifecycle.test_interruptions'),
        ('setup-launcher-bytes', 'src/dune_hooks/upgrade.py', 'path.read_bytes() == expected.read_bytes()', 'True',
         'test_windows_setup.Lifecycle.test_planted_launcher_record_is_not_trusted'),
    ]
for label, file, old, new, case in RELEASE_CONTROLS:
    RECEIPT_SOURCES[label] = file
    MUTATIONS.append((label, old, new, case))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--evidence', type=Path)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    evidence = args.evidence / stamp if args.evidence else None
    if evidence:
        evidence.mkdir(parents=True, exist_ok=False)
    records = []
    baselines = {}
    live = [Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'settings.json',
            Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'hooks.json']
    live_before = [p.read_bytes() if p.exists() else None for p in live]
    with tempfile.TemporaryDirectory(prefix='dune-negative-') as temporary:
        isolated = Path(temporary)
        profile = isolated / 'profile'
        sandbox = {**os.environ, 'HOME': str(profile), 'USERPROFILE': str(profile),
                   'CODEX_HOME': str(profile / '.codex'), 'CLAUDE_CONFIG_DIR': str(profile / '.claude')}
        for directory in ['src', 'tests', 'tools', 'skills', 'docs', 'npm']:
            shutil.copytree(ROOT / directory, isolated / directory,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        for filename in ('CHANGELOG.md', 'DEVELOPMENT_CHECKPOINT.md'):
            shutil.copyfile(ROOT / filename, isolated / filename)
        for name, old, new, test in MUTATIONS:
            source = isolated / (RECEIPT_SOURCES[name] if name in RECEIPT_SOURCES
                                 else DOCUMENTS[name] if name in DOCUMENTS
                                 else 'src/dune_hooks/proposals.py' if name.startswith('proposal-')
                                 else 'tools/deploy/deployment_inventory.py' if name.startswith('inventory-N')
                                 else 'tools/build_dune_skill.py' if name.startswith('skill-')
                                 else 'tools/native_acceptance_lab.py' if name.startswith('lab-')
                                 else 'src/dune_hooks/lifecycle.py' if name.startswith('lifecycle-')
                                 else 'npm/scripts/accept.py' if name.startswith('npm-')
                                 else 'src/dune_hooks/cli.py' if name.startswith('cli-') else 'src/dune_hooks/core.py')
            original = source.read_bytes()
            text = original.decode('utf-8-sig')
            expected = 2 if name in ('rollback-integrity', 'proposal-claims-approval') else 1
            # The cache is local to one invocation, copied tree, interpreter and
            # environment. Each mutation is restored byte-for-byte before reuse.
            if test not in baselines:
                baseline = probe(test, isolated, sandbox, evidence, f'baseline-{len(baselines)}')
                baseline['status'] = classify(test, baseline, baseline=True)
                baselines[test] = baseline
            baseline = baselines[test]
            record = {'control': name, 'test': test, 'baseline': baseline['log'],
                      'status': baseline['status'], 'mutation': 'NOT_RUN', 'detected': False,
                      'exitCode': None, 'source': source.relative_to(isolated).as_posix(),
                      'originalSha256': hashlib.sha256(original).hexdigest()}
            records.append(record)
            if baseline['status'] != 'PASS':
                print(name + ': ' + baseline['status'])
                continue
            if text.count(old) != expected or old == new:
                record.update(status='NOT_RUN', reason='Mutation anchor changed')
                print(name + ': NOT_RUN')
                continue
            try:
                changed = text.replace(old, new)
                if name in SECOND_FAULT:
                    extra, replacement = RECEIPT_EDITS[SECOND_FAULT[name]]
                    if changed.count(extra) != 1 or extra == replacement:
                        raise ValueError('Second mutation anchor changed: ' + name)
                    changed = changed.replace(extra, replacement)
                source.write_bytes(changed.encode('utf-8'))
                record['mutantSha256'] = hashlib.sha256(source.read_bytes()).hexdigest()
                result = probe(test, isolated, sandbox, evidence, name)
                outcome = classify(test, result, baseline=False)
                result['status'] = outcome
                record.update(mutation=outcome, status=outcome, exitCode=result['exitCode'],
                              detected=outcome == 'KILLED', result=result)
                print(name + ': ' + ('detected' if record['detected'] else outcome))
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
    summary = {'controls': records, 'baselines': baselines, 'sourceRestored': True, 'liveSettingsUnchanged': True,
               'originalCoreSha256': hashlib.sha256((ROOT / 'src/dune_hooks/core.py').read_bytes()).hexdigest()}
    if evidence:
        (evidence / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    # Full messages and tracebacks can contain local paths. Keep those private.
    print(json.dumps({'totals': {s: sum(r['status'] == s for r in records)
                                for s in sorted({r['status'] for r in records})},
                      'baselines': len(baselines), 'sourceRestored': True, 'liveSettingsUnchanged': True}))
    return 0 if records and all(r['detected'] for r in records) else 1


if __name__ == '__main__':
    raise SystemExit(main())
