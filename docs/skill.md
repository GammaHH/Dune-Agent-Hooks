# Canonical Dune Skill

Invoke dune explicitly to translate a quality requirement into a policy proposal.
The model interprets intent. The installed CLI validates structure and existing
rule configuration deterministically. Structural validity does not prove the
interpretation matches the user's intent.

## Sources and installation

Author only skills/dune/SKILL.md and its proposal reference. After editing, run
`python tools/build_dune_skill.py --write`. Without --write the tool checks
byte consistency. Generated staging artifacts live under skills/platforms.

| Platform | Staging folder | Project location | User location | Invocation |
|---|---|---|---|---|
| Codex | skills/platforms/codex/dune | .agents/skills/dune | ~/.agents/skills/dune | $dune |
| Claude Code | skills/platforms/claude/dune | .claude/skills/dune | ~/.claude/skills/dune | /dune |

Conventions were checked on 2026-12-17 against the official
[Codex docs](https://learn.chatgpt.com/docs/build-skills) and
[Claude Code docs](https://code.claude.com/docs/en/skills).
Codex metadata disables implicit invocation. The Claude artifact adds
disable-model-invocation frontmatter. No tool preapproval or subagent configuration
is generated.

After explicit authorization to install into a selected project, this PowerShell 7
example copies the Codex artifact. It refuses an existing destination.

```powershell
$source = 'D:\Dune-Agent-Hooks\skills\platforms\codex\dune'
$target = 'D:\ChosenProject\.agents\skills\dune'
if (Test-Path -LiteralPath $target) { throw 'Review existing Skill before replacement' }
New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
Copy-Item -LiteralPath $source -Destination $target -Recurse
```

For Claude, use the claude staging folder and .claude destination instead.
Copy the whole folder, including references and metadata. Choose one location
to avoid duplicate discovery. Existing installations require explicit review
before replacement.

This milestone generates artifacts only. It does not install into live projects
or profiles. Native discovery, explicit invocation and interpretation quality
remain manual acceptance for each agent/version. No other agent support is claimed.

## Workflow

1. Preserve the requirement and clarify ambiguous blocking intent.
2. Discover actual rules, diagnose, inventory, normal and staged results.
3. Prepare [schema 1 JSON](../skills/dune/references/proposals.md).
4. Review current policy, inventory, proposed policy and compatibility.
5. Validate the proposal and inspect the diff and prospective results.
6. Obtain authorization for the adapter edit, then repeat all inspection modes.
7. Use existing dune approve per agent, plus authorized Core updates and native review.

```powershell
dune policy discover --project D:\ChosenProject
dune policy review --project D:\ChosenProject --proposal D:\Review\proposal.json
```

Discovery calls the installed CLI's five existing read-only entry points in the
same interpreter, capturing return codes and JSON. Project, adapterDigest and
capabilitiesDigest bind a proposal to live state. Review repeats discovery and
rejects stale bytes. Add, modify and remove affect only the named rule.
Other rules, checker and guidance must remain intact.

Any baseline, scope, selected-API, pin/evidence configuration change or removal
requires an explicit review reason. The helper does not infer glob containment.
The reason and diff expose the change to human review. It never moves a baseline
or writes policy. Last rules-only removal requires separate dune release review.

For missing deterministic behavior, action unsupported preserves the policy.
Describe an implementation or existing linter candidate and fixtures. For example,
restrictedDelays recognizes synchronous calls but cannot prove exponential
backoff. Advisory-only intent cannot be labeled as an existing blocking guarantee.

## Rule lifecycle

For an existing rule use `dune policy inspect`, `history`, `compare` and `compat` before proposing a
change, and `dune policy rollback` to draft a restore or rollback. Proposal schema 2 adds the actions
`disable`, `restore` and `rollback`, each bound to a full commit ID in `history.commit` that review
verifies. Drafts leave the requirement, examples, limitations and reasons empty for a human to write.
A past approval never applies; see [rule lifecycle](lifecycle.md). Structural validity still does not
show that the model understood the request.

## Analyzers

Selecting the parser-based `js-family` analyzer is a `comments` configuration change: add `analyzers` with the parser
and the SHA-256 reported by `dune policy analyzers`, and give `changeReasons.analyzers`. Review never runs it. The
adapter must be approved before Stop, `dune check --analyzers` or `dune policy syntax` execute the pinned parser, and a
missing, changed or failing parser blocks. Normalized syntax equality is not behavioural equivalence. See
[analyzers](analyzers.md).

## Dependency boundaries

For "module A must not import module B" the Skill proposes a `dependencyBoundaries` rule: one named boundary per
direction with `from`, `forbid` and an optional `allow` interface, plus `base`, `roots` for Python source
directories, `aliases` for JavaScript specifier prefixes, and `onUnresolved`. It states the limits plainly: only
static literal imports are judged, unresolved imports are advisory unless the rule blocks, and JavaScript or
TypeScript files are unchecked without the opt-in `js-family` analyzer. It never claims that an ESLint, Ruff or
dependency-cruiser rule is enforced by Dune, never edits or relaxes those tools' configuration, and records
anything outside the rule (cycles, layering, runtime coupling, transitive dependencies) as unsupported. Changing a
boundary, scope, `roots`, `aliases`, `onUnresolved` or the analyzer needs its own `changeReasons` entry. See
[dependency boundaries](boundaries.md).

## Verification limits

Exit zero from review means the structural contract is valid. Inspect prospective
violations and advisories before acceptance. The command does not execute examples,
mutation descriptions, custom checkers, evidence commands or external linters.
Built-in source/hash prospective checks use normal mode. Evidence needs fresh
approval-bound records after policy edits. Results explicitly report
configurationApplied=false, approvalGranted=false and interpretationVerified=false.

Only discovery with `completeness` equal to `complete` permits review. Inspect
the status, result, diagnostic and exit code of each command. Normal and staged
checks return 1 for violations. Inventory reports findings with exit 0. Neither
outcome grants approval. Missing adapters require a separately reviewed
`dune init` (`needs-init`). Failed diagnosis, invalid reports or failed source
acquisition make discovery incomplete. An unusable rule catalog or inability to
establish Git identity stops discovery with an error.

Discovery compares adapter bytes, HEAD and index entries. These identities do
not cover unstaged edits or untracked files. Keep the working tree stable during
inspection and repeat discovery after edits. Policy comparison ignores object
key order but preserves array order and distinguishes true, 1 and 1.0.

Permanent tests cover structural contracts, actual discovery, artifact consistency,
stale configuration, approval boundaries and read-only behavior. Separately evaluate
ambiguous natural-language requests, scope selection, baseline choices and
explanations in manual agent sessions. Structural tests certify neither native
activation nor model interpretation quality.
