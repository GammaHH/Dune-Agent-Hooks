# Type-1 structural duplication (Stage 8B, evaluator only)

Status: **evaluator IMPLEMENTED and VERIFIED for Python; rule integration, approval contract, JavaScript-family support
and cross-language duplication are CONDITIONAL and not built.** The evaluator is a pure function in `core.py`
(`duplication_items`, `duplication_parameters`, `duplication_index`, `duplication_findings`). No adapter rule, hook,
approval proof, CLI command or Stop path calls it, so no existing verdict can change. It is stacked on the Stage 8A
branch because both add code to the single `core.py`. The independent review of head `3a6a7c7` requested changes; this
document describes the contract after that remediation.

## What a duplicate is

Type-1 means **exact** duplication after removing formatting: two blocks of logical lines are equal when they contain
the same tokens in the same order with the same block structure. This is a text-structure comparison, not a semantic
one: a renamed variable, a changed literal, a reordered statement or a different operator makes a different block.
Dune does not claim two blocks that differ are not "really" duplicates (Type-2/3/4 clones, semantic equivalence and
AST clean-up are not attempted).

* **Ignored:** comments, blank lines, spacing, line breaks inside brackets, the width of indentation, and the kind of
  physical line ending (see below).
* **Kept exactly:** identifiers, keywords, operators and delimiters, and literals as written (so `'a'` and `"a"`, `0x10`
  and `16`, `1.0` and `1`, `"\n"` written as two characters and a real newline in a triple-quoted string all differ),
  the order of logical lines, and block structure (INDENT/DEDENT).
* A logical line is what the Python tokenizer ends with NEWLINE. Statements joined by `;` are one logical line, and
  differ from the same statements on separate lines.
* Positions never matter: moving a block inside or between files, or inserting code before it, does not change it.

### Physical line endings

Source is read with Python's universal newlines: `\r\n`, `\r` and `\n` each end one physical line, in code and inside a
multi-line string literal alike (the compiler reads a literal newline as one `\n`). So a file and the same file with CRLF
or CR line endings, or with mixed endings, give the same items, fingerprints and physical line ranges. An explicit
escape sequence (the characters backslash and `r`) is literal text and is not a line ending. A UTF-8 byte-order mark is
ignored and a PEP 263 encoding cookie is honored; text given as `str` is treated as its UTF-8 bytes.

The encoding cookie is looked for on the first two physical lines **as universal newlines read them**: a file with CR-only
or mixed endings and a Latin-1 or cp1252 cookie is read exactly like the same file with LF endings (the cookie is detected on
a copy whose endings are normalized, and the original bytes are decoded). The size limit still counts the original bytes. A
cookie on the third line is not a cookie, an unknown or contradictory cookie (including one that contradicts a BOM) and bytes
that are not valid in the declared encoding stay `parse-error` for every line ending.

### Formatted strings (f-strings)

A formatted string is **one literal token holding its exact source text** on every supported Python version, so
`f"{n+1}"` and `f"{n + 1}"` are different tokens, and an assignment of an f-string always has three tokens. Python 3.12
tokenizes the parts of an f-string separately; they are put back together from the source (nesting included), which is
what 3.11 reports as a single STRING token. The literal and expression spelling is therefore compared as written, never
parsed or normalized. This is the **candidate contract** (one exact-source literal token per f-string); normalizing the
spacing inside replacement fields instead is a possible alternative that needs a CTO/HH decision and a fingerprint version,
and either choice is reversible because nothing persists fingerprints. Supported and tested: 3.11 and 3.12, on Windows and
Linux, with shared hand-derived golden fixtures and the same token counts (`x=f"{n+1}"` is three tokens: one window at
`tokens` 3, none at 4 or 5). Other Python versions are not covered. PEP 701 same-quote nesting (`f"{f"{a}"}"`, 3.12
syntax) is one literal on 3.12 and is not one literal before 3.12: it is not part of the common contract, a test records
the difference, and
fingerprints of such code must not be compared across Python minor versions. Base and Current of one call are always
evaluated by the same interpreter, so they are never mixed.

### What "cannot be tokenized" means

Status `ok` means the source tokenizes cleanly. It is a **lexical** statement, not a claim that the source is valid
Python: `x =` or `else:` alone tokenize and are `ok`. Unterminated strings and brackets, a dangling continuation,
inconsistent dedent, a NUL byte, invalid UTF-8, an unknown encoding cookie, and stray characters such as `$`, `?` or a
lone `!` are `parse-error` on both 3.11 (which reports error tokens) and 3.12 (which reports ordinary OP/NAME tokens
for them and is therefore checked against Python's operator set and identifier rules). A file that is not `ok` yields no
items and no windows.

**Unicode identifiers.** A valid identifier is one token on every supported version, spelled exactly as written (it is never
normalized: NFKC-equal spellings and composed versus decomposed accents stay different tokens and different fingerprints).
Python 3.11's tokenizer cuts an identifier at every character that is not alphanumeric, so a combining mark or the middle dot
(`cafe\u0301`, `a\u00b7b`) arrives as a NAME plus ERRORTOKEN pieces; directly adjacent NAME and ERRORTOKEN pieces whose
characters can begin or continue an identifier are joined, and the joined text must itself be a valid identifier. When the
character that fails is the first of the identifier (`x = \u2118y`) 3.11 also reports the whitespace before it as an ERRORTOKEN of its own;
that whitespace-only error token is dropped only when the token directly after it is an adjacent ERRORTOKEN, and is otherwise
kept and rejected. Every other
error token, a gap between pieces, and a joined text that is not an identifier (a combining mark first, `a\u00d7b`, `a$b`, an
emoji, a no-break space) remain `parse-error`. This is lexical only: it reads the characters, runs no code and judges no
validity beyond "tokenizes cleanly". Python's own parser is the oracle in the tests, and the 3.11 token shape is also rebuilt on
3.12 so that both shapes are checked on every interpreter. The one place the decision differs from the parser is not an
identifier rule: a `str` that starts with U+FEFF is judged as its UTF-8 bytes, where U+FEFF is a byte-order mark.

## Fingerprints and windows

**H3-B identifier digits.** Adjacent legacy NUMBER or OP fragments are consumed
only for their longest XID-continuation prefix when the combined identifier is
valid. The remaining suffix and contiguous names, numbers, signs and dots are
retokenized together, so `℘1e+2.3` keeps NAME `℘1e`, OP `+`, NUMBER `2.3`
even when the old tokenizer split off `.3`. Columns and original
spelling are preserved. Whitespace gaps, ordinary literals and illegal characters
retain their existing treatment. This reconstructs lexical boundaries only.

A window is `window` consecutive logical lines (with the block-structure markers between them, but not around them, so
the same block one level deeper is the same block) containing at least `tokens` source tokens; INDENT/DEDENT markers are
never counted as tokens. Its fingerprint is the SHA-256 of the canonical JSON of its items: UTF-8, no spaces after `,`
or `:`, non-ASCII characters not escaped, structure markers as `"\u0000INDENT"` / `"\u0000DEDENT"`. `window` and `tokens`
are integers of 1 or more and **must be given: there is no default**. Overlapping windows are all indexed.

## New duplication against the approved base

`duplication_findings(current, base, window, tokens)` counts occurrences per fingerprint over the whole corpus on each
side (a **corpus-wide net count**, not a tracked identity per copy). A fingerprint is **new** when it occurs at least
twice and more often than at the base. Occurrences in files unchanged since the base are identical on both sides, so the
extra occurrence is always in a changed file; every occurrence in a changed file is reported, because which of several
identical copies is "the new one" is not decidable from the text. Consequences, all tested:

* A duplicate that already existed is baseline; moving it between files, editing a comment, or breaking it by editing
  one copy is not a finding; deleting a copy is never a finding.
* A third copy, or a second copy in a new file or inside one file, is a finding.
* A block that occurs once is never a duplicate.
* A base file that cannot be evaluated contributes nothing and **tolerates nothing**.

### Findings and regions

Each finding is `{fingerprint, file, line, end, current, base}` where `current` and `base` are **that one fingerprint's**
occurrence counts over the corpus. A `region` groups the findings of one file whose line ranges overlap (sharing a line
counts; merely adjacent ranges stay separate regions). Its aggregate values are named for what they are: `maxCurrent`
and `minBase` are the largest `current` and the smallest `base` among its findings, **not one fingerprint's counts**;
`windows` is the number of merged findings, and `members` lists every finding with its own counts.

### Completeness of a result

`duplication_findings` returns `status`, `complete`, `files` (current side), `baseFiles` (base side) and `incomplete`
(each unevaluated file as `{side, file, status}`; a corpus-wide limit as `{side, file: null, status: 'limit', message}` naming the side that tripped it):

| `status` | `complete` | Meaning |
|---|---|---|
| `ok` | true | Every file of both sides was evaluated. An empty `findings` means no new duplication. |
| `incomplete` | false | Some file on either side was `parse-error` or `limit`. The findings returned are valid, but an absent finding proves nothing about the unevaluated files. |
| `limit` | false | A corpus limit stopped the evaluation; no findings are returned. |

**An incomplete or limited result is never a pass.** An integration must treat `complete: false` as blocking or as
unchecked, never as clean.

## Resource limits

At most 2,000 files, 1 MiB (1,048,576 **bytes**) per file and 500,000 qualifying windows. The size limit is applied to
the actual bytes, so a text and its UTF-8 bytes always get the same decision. An oversized file is `limit` for that
file and a corpus over the file or window limit is `limit` overall. A limit is never a pass. The boundaries are tested at
their real values, not patched ones: 2,000 and 2,001 files, 500,000 and 500,001 qualifying windows, and 1,048,575,
1,048,576 and 1,048,577 bytes for ASCII and multi-byte text and for bytes, on the Base and the Current side.

**Residual resource risk, recorded for any future integration:** these limits are not a complete CPU or memory security
boundary. The window limit counts *qualifying* windows, not work: the evaluator still tokenizes up to 2,000 files of up
to 1 MiB, builds every window and computes its token count before the count is compared. RSS and CPU under load have
not been measured as a bound. An integration needs its own CPU/memory/time budget and an explicit incomplete state.

## Not claimed

Semantic or near-miss clones (Type-2/3/4), per-copy identity or rename tracking, cross-language duplication,
JavaScript/TypeScript (needs an analyzer capability and an approval decision, CONDITIONAL), grammar validity of the
source, a verdict that a duplicate is harmful, Python versions other than 3.11 and 3.12, and any project linter's
duplicate detection (Dune neither reads nor replaces it). The net-count baseline cannot, from text alone, tell a copy that
moved from a new copy that appeared elsewhere while another disappeared; a design that must never tolerate that needs
a verifiable pairing contract first. A test pins this: with a baseline of two copies, removing one and adding a copy
elsewhere (net count unchanged) is not reported, one more than the base is. Stage 7's per-occurrence semantics are not
borrowed and no matching heuristic is used. **Decision awaiting CTO/HH:** keep the net count, or define occurrence
identity, before any integration claims more than "more copies than the base".

## Tests

`tests/test_duplication.py` (68 tests): hand-derived golden fixtures `tests/golden/duplication.json` (16 cases, each also
run with CRLF and CR endings), line-ending, completeness, real-limit boundary, lexical-error, f-string, hand-written
fingerprint-vector, region, purity and net-count tests, plus the original 23 evaluator tests. Mutation controls
`duplication-*`: 42 on Python 3.12 and 41 on 3.11. They are the original 15, the reviewer's six, and targeted controls for
each remediated finding and each boundary. Three controls (`duplication-operator-and-name-check`,
`duplication-fstring-reassembly`, `duplication-fstring-start`) only change behavior on 3.12 and two
(`duplication-nul-byte`, `duplication-error-token`) only on 3.11, because the two tokenizers differ; each is registered for
the version where it is meaningful, never skipped. Which control counts belong to which operating system is in the CI
summary: the Stage 8B controls are identical on Windows and Linux.

`tests/test_duplication_final.py` (27 tests, final targeted remediation): the encoding cookie under LF, CRLF, CR and mixed
endings, Unicode identifiers on both the real tokenizer and a rebuilt 3.11 token shape, and the documentation pins. Thirteen
more `duplication-*` controls (55 `duplication-*` in total on 3.12) and two `docs-duplication-*` controls cover them.

### Purity

The evaluator never executes, imports or compiles the source it reads and performs no file, process or network access. A
static test walks the call sites of every evaluator function for `eval`, `exec`, `compile`, `open`, `__import__`,
process, file and socket calls, and a dynamic test runs hostile-looking source with sentinels on `eval`, `exec`, `compile`,
`open`, `os.system`, `subprocess` and `Path` file access. This is a test of this code, not an operating-system sandbox.
