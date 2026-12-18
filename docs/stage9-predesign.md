# Stage 9 pre-design (design questions only, nothing implemented)

Status: **pre-design. No code, no adapter schema, no approval contract and no hook registration changes.** Every
statement about a native agent below is marked VERIFIED (the repository already depends on it and tests it), UNVERIFIED
(not yet established against the real Codex or Claude runtime; it must be proven by the native acceptance lab before a
design relies on it), or DECISION NEEDED. This document does not authorize any stage 9 implementation.

## Scope and exclusions

In scope for the design: which native events Dune could govern beyond Stop, how an operation is described and judged
before it runs, how many times a denied or failed operation may be re-attempted, how a denial explains itself, and how
such behaviour would be accepted.

Out of scope and not to be started from this document: an operating-system sandbox, a Trusted Broker process,
high-privilege or machine-wide hook settings, any change to a user's live hook settings or approval store, and any
bypass of native Codex or Claude trust review. These need a CTO-level architecture decision of their own.

## 1. Native event capabilities

| Question | Status today |
|---|---|
| Dune runs from the native Stop and SubagentStop events of both agents, once per turn end, with the project directory and `stop_hook_active` in the payload. | VERIFIED (existing contract and tests; `docs/usage.md`) |
| A hook can block the stop and give the agent a reason that it receives as its next input. | VERIFIED for Stop |
| Pre-operation events (before a tool call or command), their payload fields, and whether a hook can block one. | UNVERIFIED for both agents |
| Whether the two agents expose the same event names, payload fields, exit-code and JSON-output semantics for pre-operation events. | UNVERIFIED; assume they differ until proven |
| Whether a hook sees the effective working tree path, the command text, the file paths a tool will write, and the tool's own permission mode. | UNVERIFIED |
| Whether blocking at a pre-operation event interacts with the agent's own permission prompt (and so with native trust review). | UNVERIFIED; any answer must keep native review authoritative |

Required next step, not part of this document: extend the native acceptance lab to record, per agent and per event,
the real payload, the real effect of each exit code and output shape, and the behaviour under timeout, on isolated
profiles. The result is a capability matrix that is committed as evidence. A capability that is not in the matrix does
not exist for design purposes.

## 2. Operation contracts

An *operation contract* would be a small, typed, closed description of one governed operation class (for example "write
a file under a path", "run a shell command") that a rule can match without executing anything: the event name, the
fields it reads, and the verdict set `allow | deny | not-judged`. Design constraints, all DECISION NEEDED:

* Contracts are data in the adapter, covered by the approval proof exactly like rule contracts, so a change is a
  re-approval and an older Core fails closed on an unknown contract.
* `not-judged` must be a first-class verdict that is never reported as `allow`: an operation Dune cannot parse
  (obfuscated shell, unknown tool, truncated payload) is never "passed" (the same rule as UNCHECKED never claiming VERIFIED).
* Rules judge only what the event payload contains. A pre-operation rule must not read, parse or execute project
  files to decide, unless the existing authorization model (an approved analyzer) already allows it.
* No rule may widen what the agent is allowed to do; Dune can only deny or stay silent, never grant.

## 3. Retry budget

When Dune denies an operation, the agent may try again. Open questions:

* Whether a budget is needed at all or the agent's own turn limits are enough (UNVERIFIED how each agent re-prompts).
* If needed, its scope: per operation identity, per rule, per turn or per session; where its counter would live
  without adding persistent state (the repository's principle is no new state or service), and what resets it.
* Exhaustion semantics: the denial must stay a denial (never silently flip to allow); the likely choice is that
  exhaustion stops the turn with a final explanation and an "acceptance incomplete" record rather than allowing.
* A denied operation is never retried by Dune itself (AGENTS.md: never retry a denied operation).

## 4. Deny-with-reason

A denial must give the agent and the human the same minimal, actionable text: the rule, the exact operation field that
matched, and the approved alternative or the way to request a policy change (a proposal, never an edit of the adapter).
Constraints: the reason is bounded in size, contains no secret read from the environment, is identical across agents
apart from transport, and never invites bypassing review. Whether each agent shows the reason to the human, to the model
or both is UNVERIFIED.

## 5. Acceptance strategy

* Unit and fixture tests on Windows and Linux in CI for the judgment logic, with no live agent, as for every rule.
* A native acceptance lab run per agent, on isolated profiles, for the event capability matrix and for each shipped
  operation contract, producing committed evidence; success is "NOT RUN" until it exists.
* Negative controls for every deny path and for `not-judged` never becoming `allow`.
* Independent review of the exact head, then the Owner's merge; a capability proven on one agent is never assumed for
  the other.

## Decisions required before any implementation

1. Which pre-operation events, if any, to govern first (needs the capability matrix).
2. Whether operation contracts live in the existing adapter schema or a new schema version.
3. Whether a retry budget is needed, and where its counter may live.
4. Whether any part of the design needs the excluded OS sandbox or Trusted Broker (if so, stop and escalate).
