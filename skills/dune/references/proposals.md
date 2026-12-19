# Proposal schema 1

Use the active interpreter's `dune policy discover` output. Proposed policy is the entire adapter JSON, with only the named rule changed. Discovery and review always leave the adapter unchanged.

| Field | Meaning |
|---|---|
| schemaVersion | Integer 1 |
| originalRequirement | Verbatim user text |
| objective | Concrete quality objective and interpretation |
| action | add, modify, remove or unsupported |
| rule | Live built-in ID, or missing capability ID for unsupported |
| analyzer | builtin for existing rules, or an external candidate/missing implementation description |
| ruleContract | Integer from the live catalog, null for unsupported |
| language | Python for Python rules, Python, Java, Go for comments, files for sha256, commands for evidence |
| include / exclude | Effective source patterns, empty lists for file/command rules |
| approvedBaseline | Effective source base, null for file/command rules and unsupported proposals |
| behavior | blocking for comments/sha256/evidence, blocking-with-advisories for Python rules, unsupported otherwise |
| proposedConfiguration | New rule value, null for remove or unsupported |
| previousPolicy / proposedPolicy | Entire current and proposed adapter objects |
| compatibility | Scope, approval, prior/proposed verdict and old-Core/rollback implications |
| positiveExamples | Nonempty list of objects with source and expected (allow, violation, advisory, unsupported) |
| negativeControls | Nonempty list of objects with mutation and expectedFailure text |
| limitations | Nonempty text list, including relevant advisory and unsupported cases |
| requiredApproval | true |
| project | Exact absolute root from discovery |
| adapterDigest / capabilitiesDigest | Copy exact values from discovery, refresh if stale |
| changeReasons | Text map explaining deliberate changes to base/include/exclude/apis/onUnchecked/analyzers/boundaries/roots/aliases/onUnresolved, configuration, or remove |

Schema 2 is schema 1 plus one field, `history`, and the actions disable, restore and rollback. `history` is null for add, modify, remove and unsupported, and exactly `{"commit": "<full lowercase commit ID>"}` for the new actions. The commit must exist, be an ancestor of HEAD and contain a structurally valid adapter (structure only: declared checker and guidance files are not required to exist). Schema 1 proposals stay valid and have no `history` field.

| Action | Requires | Reasons |
|---|---|---|
| disable | rule selected, its exact configuration committed at HEAD, `history.commit` equal to HEAD, `proposedConfiguration` null | disable |
| restore | rule unselected, `proposedConfiguration` exactly equal to the rule at `history.commit` | restore, plus each field differing from the rule's latest committed configuration |
| rollback | `proposedConfiguration` exactly equal to the rule at `history.commit`, or null when that commit did not select it | rollback, plus changed fields, plus remove when removing |

`dune policy rollback` drafts restore and rollback proposals. Disable proposals are written by hand. Git history is evidence of past bytes only: review reports `historicalApprovalApplies: false` and the Core proof must be approved again after any edit.

No unknown fields are accepted. For removal, scope/baseline metadata describes the previous rule. Only one rule may change in a proposal. Last rules-only removal is deferred to explicit release review. Rules not selected before stay unselected unless the proposal explicitly adds them. Existing checker and guidance remain unchanged.

Use a separate proposal for a missing requirement even when a related rule exists. For example, requiring only bounded exponential backoff cannot be established by the synchronous-delay rule. An excluded wrapper permits calls there but does not prove bounds. Keep action unsupported until the necessary deterministic implementation exists.

The helper does not infer arbitrary pattern inclusion relationships. It requests explicit reasons for any scope or API selection edit, pin/evidence configuration change, baseline change or removal. Reasons make weakening visible. Human review decides whether the change is acceptable.

Proceed only when discovery reports `completeness: complete`. Inspect each command status and diagnostic. Resolve incomplete inspection first. For `needs-init`, review initialization separately. Matching adapter, HEAD and index identities cannot establish that unstaged or untracked files stayed unchanged. Repeat discovery after edits.

When adding a source rule, explain the baseline choice and any exclusions in `changeReasons.base` and `changeReasons.exclude`. Human review evaluates these choices. Keep all preserved JSON values and types intact.

Prospective verification reuses normal-mode built-in checks against proposed rule data without writing an adapter. Evidence validation needs new approval-bound records after policy changes. Custom checkers and external analyzers remain unexecuted. Fixture examples and mutation descriptions are review material; add and execute permanent tests under the project's separately authorized acceptance process.
