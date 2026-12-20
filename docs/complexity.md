# Complexity evaluator (Stage 8A, evaluator only)

Status: **evaluator IMPLEMENTED and VERIFIED; rule integration, approval contract and JavaScript-family support are
CONDITIONAL and not built.** The evaluator is a pure function in `core.py` (`function_metrics`,
`complexity_thresholds`, `complexity_findings`). No adapter rule, hook, approval proof, CLI command or Stop path calls
it yet, so selecting it is impossible and no existing verdict can change. Core bytes change because the function
lives in the single hash-pinned `core.py`; the next approval after integration will need review as usual.

## Metrics (Python, standard library `ast`)

All metrics are computed per function or method (`def` and `async def`) from source text alone. No project code runs.

| Metric | Definition |
|---|---|
| `cyclomatic` | 1 plus one per `if`, conditional expression, `for`, `async for`, `while`, `except` handler and match case (a guard-less wildcard or capture case adds nothing), plus one per extra operand of `and`/`or`, plus one per comprehension `for` clause and per comprehension `if`. `try`/`else`/`finally`, loop `else`, `with` and `assert` add nothing. |
| `nesting` | Deepest nesting of `if`, `for`, `while`, `try`, `with` and `match` statements in the function body; a lone `if` is 1. `elif` continues its chain; `else:` followed by an indented `if` is one deeper. Comprehensions and expressions never nest. |
| `length` | Physical lines from the `def` line to the last line of the function, comments and blank lines included, decorators excluded. |
| `parameters` | Every parameter once: positional-only, positional, keyword-only, `*args`, `**kwargs`; `self` and `cls` count. |

A nested function, method or class is measured on its own and is not part of its parent; a lambda is an expression of
its enclosing function; statements directly in a class or module body belong to no function.

## Identity

`identity` is the lexical qualified name: `Class.method`, `outer.<locals>.inner`, with `#2`, `#3` for further
definitions of the same name in source order (overloads, conditional definitions). It never depends on line numbers, so
inserting or moving code in the file does not change it. Renaming a function, or moving it to another class or file,
makes it a new function. Matching is within one file; cross-file move detection is not attempted.

## Thresholds

* A threshold is an integer of 1 or more, named per metric. At least one metric must be named; **there are no default
  thresholds** and an unnamed metric is never checked. Booleans, floats, strings, zero, negatives and unknown names are
  rejected with `ValueError`.
* A value strictly greater than its threshold is a finding. A value equal to the threshold passes.
* Findings are ordered by line, then in the fixed metric order `cyclomatic, nesting, length, parameters`.

## Base-relative ratchet (opt-in)

Without `ratchet`, every function over a threshold in a checked file is a finding. With `ratchet`, a function that
also exists at the approved base (same identity) is tolerated for a metric while its value is no greater than its base
value; any increase, any new function, any renamed function and any function that was within the limit at the base
and exceeds it now is a finding. If the base source is missing, unparsable or over a limit, **nothing is tolerated**.
The ratchet never changes a measured value.

## Failure and limits

An unparsable source returns status `parse-error`; a source over 1 MiB, with more than 5,000 functions, or too deep to
parse or to measure (an `elif` chain of about a thousand branches exceeds the recursion limit of the nesting walk)
returns `limit`. Both return no functions and are never a pass: an integration must report them as blocking
findings for a governed file, as the other rules do.

## Known limits and technical debt (Duet D-01)

These are measured behaviors of the evaluator as shipped, not defects to fix in the evaluator-only stage. Each is pinned by
`tests/test_complexity_limits_documented.py`, so a change of behavior forces this section to change with it. None of them
enables the rule; `G4` below is the blocking one.

* **8A-R1, the depth limit depends on the caller's stack.** The nesting walk recurses once per nested block, and a
  `RecursionError` becomes status `limit`. How deep a source can be before that happens is therefore the remaining stack
  of the *caller*, not a constant: the same source can measure `ok` in one process and `limit` in another that calls from
  deeper (or after `sys.setrecursionlimit` was lowered). Python's own parser limit (about 100 indentation levels, and an
  expression-nesting limit) applies first and is a constant per interpreter.
* **8A-R2, warnings can change parsing.** Source is compiled with `ast.parse`, which emits `SyntaxWarning` (for example
  an invalid escape sequence such as `"\d"`; that is a `DeprecationWarning` before Python 3.12). With the default filters the
  warning goes to stderr (3.12 and later) or is ignored (3.11) and the source measures normally; when the process treats warnings as errors (`-W error`, `PYTHONWARNINGS=error` or a `warnings` filter) the same
  source returns `parse-error`. The evaluator neither silences nor captures warnings, so its result depends on the filters
  of the host process.
* **8A-R3, Python version differences in syntax.** `ast.parse` accepts what the running interpreter accepts. Syntax newer
  than the interpreter (PEP 695 generics `def f[T]()` and `type X = int`, and the same-quote nested f-strings of PEP 701
  are Python 3.12 syntax) returns `parse-error` on Python 3.11 and `ok` on 3.12 and later. The package supports 3.11 and
  newer, so a governed file can have a different status on two supported interpreters.
* **8A-R4, nested definitions' default values and decorators are not counted.** A nested function or class is measured on
  its own and skipped entirely when its parent is measured. Its default values and decorators are evaluated in the
  parent's scope, but a decision point inside them (`def g(x=(1 if a else 2))`, `@d(a and b)`) is counted for neither the
  parent nor the nested function. A lambda is an expression of its parent, so its defaults are counted for the parent.
* **G8, warning handling** is open: an integration must decide whether to ignore, capture or fail on warnings, and run
  the evaluator under a fixed filter so that R2 cannot change a verdict.
* **G9, Python version syntax compatibility** is open: an integration must state the interpreter versions it evaluates
  with, and decide whether a source that is `parse-error` on one supported version but `ok` on another is a finding.
* **G4 (blocking for enabling the rule):** `complexity_findings` returns no findings for a source that could not be
  measured, so a caller that does not read `status` would pass an unmeasurable file. A blocking mapping of `parse-error`
  and `limit` must exist before any Complexity Hook Rule is enabled.
* **Tracked in `DEVELOPMENT_CHECKPOINT.md`, not changed here:** TC-01, 8A-T1, G1 to G3, G5 to G7 and the other non-blocking
  items of the debt register.

## Not claimed

Cognitive complexity, halstead metrics, coupling, and any semantic judgement of whether a function is "too complex";
dynamic code (`exec`, generated functions); JavaScript or TypeScript (needs an analyzer capability and is CONDITIONAL on
the analyzer contract); a project linter's own complexity rules, which Dune neither reads nor replaces.

## Tests

`tests/test_complexity.py` with hand-derived golden fixtures in `tests/golden/complexity.json` (success, boundary,
rejection) and 16 mutation controls (`complexity-*`).
