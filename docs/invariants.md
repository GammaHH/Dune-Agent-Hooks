# System invariants and where they are tested (Track C)

`tests/test_invariants.py` exercises the invariants with `comments` and `dependencyBoundaries` selected together in
one adapter that shares one approved `js-family` pin: the combination where one rule could disturb another. The
analyzer is a synthetic program that answers both the `comments` and the `imports` capability. Every invariant has at
least one success case, one boundary case and one rejection case, and a mutation control (`inv-*`, `cli-inv-*`) that
proves the test fails when the property is broken.

| Invariant | Statement | Main tests (`test_invariants.py`) | Control |
|---|---|---|---|
| INV-01 | Unapproved project code never runs | `Authority.test_inv01_*` (Stop, `check --analyzers`, `policy syntax` before approval; one pin serves both rules after) | `inv-boundary-capability` |
| INV-02 | The executed configuration is the approved one | `Authority.test_inv02_*` (stale after any rule or pin change; conflicting pins refused; adapter changing after its snapshot starts nothing) | `inv-pin-conflict-shared` |
| INV-03 | An analyzer failure is never filtered or aggregated into a pass | `Verdicts.test_inv03_*` (each capability failing alone blocks; `check` exits 1 in every mode) | `cli-inv-incomplete-boundary-rule` |
| INV-04 | Each rule judges the snapshot it names | `Snapshots.test_inv04_*` (index vs working tree for both rules; per-snapshot resolver universes) | existing `staged-*`, `boundary-base-universe` controls |
| INV-05 | Baseline and current are never confused | `Snapshots.test_inv05_*` (tolerated content, new occurrence, inventory ignores every base) | `inv-boundary-baseline-count`, `inv-boundary-inventory-base` |
| INV-06 | A blocking finding is not eliminated by another rule | `Verdicts.test_inv06_*` (analyzer failure and Python finding coexist; a move exempt for comments is still judged by the boundary rule) | `inv-boundary-failure-blocks`, `inv-boundary-moves-judged` |
| INV-07 | Read-only operations never run unauthorized project code | `Authority.test_inv07_*` (discover, analyzers, inspect, history, compat, check in every mode, approved or not) | none dedicated (shares the INV-01 mutation surface) |
| INV-08 | UNCHECKED is never claimed as verified | `Verdicts.test_inv08_*` (both rules list the file as unchecked, analyzer status `not-run`, no clean pass) | `inv-boundary-unchecked` |
| INV-09 | Unselected rules never change existing verdicts | `Selection.test_inv09_*` (no boundary key, no `imports` request, contract digest without the rule; selecting it needs a new approval) | none dedicated (guarded by the INV-02 tests) |
| INV-10 | Rules never overwrite each other's configuration or results | `Selection.test_inv10_*` (each rule keeps its own `base`; failures reported under the rule and capability that failed) | none dedicated (own-base behavior is not mutation-tested) |

## Outcome of the cross-rule review

No new defect in the shipped behavior was found by these tests; every invariant held on the first complete run, after
test-fixture mistakes of the author were corrected (a moved-file scenario that left the comments scope, re-saving an
unchanged adapter, a comments base that already contained the file). Two robustness gaps were found in the tests themselves (a crashing hook raised a non-assertion
error); they now fail as assertions, which is what the mutation harness requires.

## Limits of this evidence

The synthetic analyzer proves Dune's handling of the protocol, not a real parser's output; the real-parser
integration remains in `tests/test_analyzers.py` and `tests/test_boundaries.py` (`RealParser`). The tests use one
analyzer (`js-family`); a second analyzer pack would need its own cross-rule cases. They do not assert behavior of the
native Codex or Claude runtimes.
