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

## Not claimed

Cognitive complexity, halstead metrics, coupling, and any semantic judgement of whether a function is "too complex";
dynamic code (`exec`, generated functions); JavaScript or TypeScript (needs an analyzer capability and is CONDITIONAL on
the analyzer contract); a project linter's own complexity rules, which Dune neither reads nor replaces.

## Tests

`tests/test_complexity.py` with hand-derived golden fixtures in `tests/golden/complexity.json` (success, boundary,
rejection) and 16 mutation controls (`complexity-*`).
