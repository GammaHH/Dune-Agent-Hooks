# Type-1 structural duplication (Stage 8B, evaluator only)

Status: **evaluator IMPLEMENTED and VERIFIED for Python; rule integration, approval contract, JavaScript-family support
and cross-language duplication are CONDITIONAL and not built.** The evaluator is a pure function in `core.py`
(`duplication_items`, `duplication_parameters`, `duplication_index`, `duplication_findings`). No adapter rule, hook,
approval proof, CLI command or Stop path calls it, so no existing verdict can change. It is stacked on the Stage 8A
branch because both add code to the single `core.py`.

## What a duplicate is

Type-1 means **exact** duplication after removing formatting: two blocks of logical lines are equal when they contain
the same tokens in the same order with the same block structure. This is a text-structure comparison, not a semantic
one: a renamed variable, a changed literal, a reordered statement or a different operator makes a different block.
Dune does not claim two blocks that differ are not "really" duplicates (Type-2/3/4 clones, semantic equivalence and
AST clean-up are not attempted).

* **Ignored:** comments, blank lines, spacing, line breaks inside brackets, line endings, and the width of indentation.
* **Kept exactly:** identifiers, keywords, operators and delimiters, and literals as written (so `'a'` and `"a"`, `0x10`
  and `16`, `1.0` and `1` all differ), the order of logical lines, and block structure (INDENT/DEDENT).
* A logical line is what the Python tokenizer ends with NEWLINE. Statements joined by `;` are one logical line, and
  differ from the same statements on separate lines.
* Positions never matter: moving a block inside or between files, or inserting code before it, does not change it.

## Fingerprints and windows

A window is `window` consecutive logical lines (with the block-structure markers between them, but not around them, so
the same block one level deeper is the same block) containing at least `tokens` tokens. Its fingerprint is the SHA-256
of the canonical JSON of its items. `window` and `tokens` are integers of 1 or more and **must be given: there is no
default**. Overlapping windows are all indexed, and `regions` merge the overlapping windows of one file into one range.

## New duplication against the approved base

`duplication_findings(current, base, window, tokens)` counts occurrences per fingerprint over the whole corpus on each
side. A fingerprint is **new** when it occurs at least twice and more often than at the base. Occurrences in files
unchanged since the base are identical on both sides, so the extra occurrence is always in a changed file; every
occurrence in a changed file is reported (with `current` and `base` counts), because which of several identical copies
is "the new one" is not decidable from the text. Consequences, all tested:

* A duplicate that already existed is baseline; moving it between files, editing a comment, or breaking it by editing
  one copy is not a finding; deleting a copy is never a finding.
* A third copy, or a second copy in a new file or inside one file, is a finding.
* A block that occurs once is never a duplicate.
* A base file that cannot be tokenized contributes nothing and **tolerates nothing**. A current file that cannot be
  tokenized is reported as `parse-error` in `files` and is never counted as clean; an integration must block on it.

## Resource limits

At most 2,000 files, 1 MiB per file and 500,000 windows. Over the file or window limit the result is `status: limit`
with no findings; an oversized file is `limit` for that file. A limit is never a pass.

## Not claimed

Semantic or near-miss clones, cross-language duplication, JavaScript/TypeScript (needs an analyzer capability and an
approval decision, CONDITIONAL), a verdict that a duplicate is harmful, and any project linter's duplicate detection
(Dune neither reads nor replaces it).

## Tests

`tests/test_duplication.py` with hand-derived golden fixtures `tests/golden/duplication.json` (success, boundary,
rejection) and 15 mutation controls (`duplication-*`).
