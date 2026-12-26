---
disable-model-invocation: true
name: dune
description: Prepare reviewable Dune quality-policy proposals when the user explicitly invokes Dune governance.
---

# Dune quality governance

Use this skill only when explicitly invoked. Preserve the user's original requirement verbatim. Clarify ambiguous intent before proposing a stronger blocking policy.

## Discover actual capabilities

Use the installed Dune interpreter and the intended project root. Run these read-only commands and inspect their JSON and exit status.

- `dune rules`
- `dune diagnose --project <root>`
- `dune check --project <root> --mode inventory`
- `dune check --project <root>`
- `dune check --project <root> --mode staged`

`dune policy discover --project <root>` captures those same five entry points in the active Dune interpreter. Keep its project, adapterDigest and capabilitiesDigest for the proposal. Stop on stale or incomplete discovery. A normal/staged exit 1 can represent findings. Read the result before concluding infrastructure failed.

Use the live catalog to identify available rules and contracts. Read the effective adapter. Distinguish configured enforcement, optional configuration, advisory patterns and unsupported requests. Documentation and roadmap entries do not establish implementation. Keep source rules distinct from agent operations. Do not run a custom checker, evidence command or installer as part of discovery.

## Propose a precise policy

Read [the proposal contract](references/proposals.md) when drafting or reviewing a proposal. Produce the complete schema 1 JSON and a human-readable explanation.

For add, modify or remove, preserve other adapter fields and rules. Include the original requirement, objective, implementation, contract, language, scope, baseline, behavior, proposed rule configuration, previous/proposed policy, compatibility, regression examples, negative controls, limitations and required approval. Describe every changed baseline, scope, selected API or removed rule with an explicit reason.

Keep the approved baseline until the user explicitly requests and reviews a change. Never broaden exclusions or weaken another rule to make checks pass. Show debt in inventory. A path called retry or tests confers no exception. An advisory capability cannot satisfy a requested blocking guarantee without further implementation.

When no deterministic implementation exists, choose action unsupported and keep policy unchanged. Name the missing capability, a suitable existing linter candidate when known, its required investigation and candidate fixtures. Do not install dependencies, add analyzers or call guidance enforced.

## Manage the lifecycle of an existing rule

Git history of `.dune-hook.json` is the only history. Keep these five things apart: supported (the Core's rule contracts), selected (the working-tree adapter), approved (the Core proof recorded per root and agent), installed (Core copies in the Dune home) and historical (committed adapter versions). Read-only commands, all of which write nothing and grant nothing:

- `dune policy inspect --project <root>` shows the five states side by side, with approval status from the Core's proof comparison.
- `dune policy history --project <root> [--rule <name>] [--max-count <1-500>]` lists commits that touched the adapter, including invalid and deleted versions.
- `dune policy compare --project <root> --from <rev> [--to <rev>]` compares configurations, with informational review signals such as a changed base or added exclusions.
- `dune policy compat --project <root>` checks installed Cores statically (never executed), predicts approval and lists the upgrade commands for a human to run.
- `dune policy rollback --project <root> --rule <name> --from <rev>` prints a schema 2 restore or rollback proposal with empty human text. Complete it yourself; do not invent the requirement or the reasons.

Schema 2 proposals add three actions, each with `history.commit` (a full commit ID that is an ancestor of HEAD) and a reason under the action's own name:

- `disable` removes a rule whose exact current configuration is already committed at HEAD. HEAD is the restore point. Uncommitted configurations cannot be disabled; commit or remove them explicitly.
- `restore` re-adds an unselected rule with exactly its configuration at `history.commit`. Every field that differs from the rule's most recent committed configuration needs its own reason, so an older weaker configuration is never restored silently.
- `rollback` sets a rule to exactly its state at `history.commit`, or removes it when the commit did not select it. Changed fields and removal need reasons as usual.

A past approval never authorizes a restored or modified policy. Any adapter edit needs the current proof approved again with `dune approve`. Do not move a baseline, broaden an exclusion or reactivate a rule to make this succeed. Dune cannot tell a removal from a disable after the fact; only the recorded commit identifies the restore point.

## Analyzers (opt-in parser-based checks)

By default JavaScript, TypeScript, JSX and TSX changes are unchecked. The `comments` rule can opt in to the `js-family` analyzer through `rules.comments.analyzers`: `{"js-family": {"parser": "@babel/parser", "sha256": "<sha256 of the installed parser file>"}}`. Keep three things apart: available (Node and a CommonJS parser exist), selected (the adapter) and authorized (the adapter proof is approved).

- `dune policy analyzers --project <root>` is read-only. It reports availability, the installed parser's version, file and SHA-256 (use that value; never invent one), whether a selected pin still matches and the current approval status. It executes nothing.
- Propose enabling or changing it as a `modify` of `comments` that preserves every other field, with a reason under `changeReasons.analyzers`. Say plainly that approving the adapter authorizes running Node with that exact parser file at every Stop.
- Do not install a parser, pick a different one, or run `dune check --analyzers` or `dune policy syntax` unless the user asks and the adapter is already approved. Review and discovery never run the analyzer.
- A selected analyzer that is unavailable, changed, incompatible or failing blocks; never describe that as a pass or as unchecked. Normalized syntax equality is not behavioural equivalence.

## Dependency boundaries

For "module A must not import module B", propose the built-in `dependencyBoundaries` rule: one named boundary per forbidden direction with `from`, `forbid` and, only for an approved shared interface, `allow`; plus the approved `base`, `roots` (Python source directories), `aliases` (JavaScript specifier prefix to directory) and `onUnresolved`. It checks static literal imports in files changed since `base`, tolerates an edge that already existed at `base`, and judges a moved file by its new location.

- Say what it cannot do: dynamic or non-literal imports, path mappings beyond the declared `roots` and `aliases`, cycles, layering and transitive or runtime coupling are not judged. Unresolved imports are advisory unless `onUnresolved` is `"block"`.
- JavaScript and TypeScript files need the opt-in `js-family` analyzer (`rules.dependencyBoundaries.analyzers`, pin from `dune policy analyzers`). Without an approved analyzer they are reported unchecked; never describe them as enforced. A selected analyzer that fails blocks.
- Any change to `boundaries`, `roots`, `aliases`, `onUnresolved`, scope, `base` or `analyzers` needs its own `changeReasons` entry. Review runs no analyzer.
- Never claim an ESLint, Ruff or dependency-cruiser rule is enforced by Dune, and never edit or relax those tools' configuration to make something pass. A request that needs them (or cycle, layer or runtime rules) is `unsupported`: describe it and stop.

## Review, verify and obtain approval

Run `dune policy review --project <root> --proposal <file.json>`. Inspect the diff, explicit change reasons, fresh discovery and prospective results. Read `enforceable` and `readiness` before presenting the result. `contractValid` says only that the proposal is well formed. When `enforceable` is false, report `readiness.blockers` and never call the rule enforced or ready. `readiness.runtimeEnforcementReady` is always false in a review, because the edit, the approval and native hook trust are still pending. Structural validity does not prove that the model understood the requirement. Confirm that the proposed policy matches the user's intent and the documented rule behavior.

This command writes no policy, grants no approval and executes no fixture. Source/hash prospective checks are normal-mode diagnostics. Evidence commands and custom checkers are not run, and new approval-bound evidence may be needed.

Present the diff and verification to the user. Obtain authorization before editing the adapter. After an authorized edit, repeat all three check modes and diagnose, preserving failures and uncertainty. Use the existing typed `dune approve --agent <agent> --project <root>` review for each agent. A proposal, a passing check or Git publication never substitutes for approval.

For unavailable contracts, review `dune update --check --all` and compatibility first. Check `cliWarnings`: another `dune` on PATH can be older than the installed Core. Recommend an update only for a scope whose `relation` is `upgrade`, and never suggest `--accept-core` as a way around a refusal. Core updates and native hook review require their own authorization. Removing the last rules-only policy needs a separate explicit `dune release` review.

Stop at the requested review boundary. Keep native lifecycle, deployed version and human interpretation acceptance separate from structural tests. Do not change native trust, live hook settings or approval records directly.
