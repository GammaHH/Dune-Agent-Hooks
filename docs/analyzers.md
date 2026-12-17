# Analyzer protocol and the JavaScript-family pack (Stage 6)

Decision record. Status: implemented in the Stage 6 branch; independent review and owner merge are pending.

## Problem

The Python Core can inspect Python (and, by token scanning, Java and Go) but not JavaScript, TypeScript, JSX or TSX:
a reliable comment check needs a real parser, and a parser is code that Dune neither ships nor can hash inside its
single pinned `core.py`. Before this stage those files were *unchecked*: reported, optionally blocking, never inspected.

## Decision

Keep the Core dependency-free and independently usable, and add an **opt-in analyzer protocol** whose first user is a
built-in `js-family` pack. Three separate questions are answered separately:

| Question | Answer | Where it lives |
| --- | --- | --- |
| Is it **available**? | Node is on `PATH` and the project has a CommonJS parser package installed | read-only discovery, `dune policy analyzers` |
| Is it **selected**? | `rules.comments.analyzers` names the analyzer, the parser and the SHA-256 of the one parser file | adapter bytes |
| Is it **authorized** to run? | The current adapter proof (which contains that pin) is approved | `approvals.json`, `dune approve` |

Availability never implies authorization, and nothing here installs a dependency, starts a project-controlled
analyzer, or picks a parser for the project.

```json
{
  "schemaVersion": 1,
  "rules": {
    "comments": {
      "base": "<full commit ID>",
      "analyzers": {
        "js-family": {"parser": "@babel/parser", "sha256": "<sha256 of node_modules/@babel/parser/lib/index.js>"}
      }
    }
  }
}
```

No new adapter schema, no new rule and no change to any rule contract number were needed. `comments` stays at
contract 2 and an adapter that does not select analyzers behaves exactly as before. An adapter that does select one is
rejected by an older Core (unknown field), so it fails closed instead of silently ignoring the pack.

## Authorization and the approval proof

* The pin is part of the adapter bytes, so the existing adapter hash already binds it. Changing the pin makes the
  approval stale and nothing runs until the new adapter is reviewed and approved again.
* The proof also records the analyzer contract (`analyzer:js-family`: 1 inside `dune:rule-contracts`), so a future pack
  contract bump invalidates approvals exactly like a rule contract bump.
* `dune approve` prints `EXECUTES PROJECT CODE: analyzer js-family runs node with <parser> file sha256 ...`.
* The Stop hook runs a selected analyzer only after the usual approval check. Read-only inspection never does:
  `dune check` leaves selected analyzers **not run** (the files stay `unchecked` and the report says `not-run`) unless
  `--analyzers` is given, which refuses to start unless the current adapter is approved. `dune policy discover` and
  proposal review keep reporting `projectProgramsExecuted: false` and never call an analyzer.
* The parser file is hashed and then loaded from the very same byte buffer inside the Node process, so replacing the
  file between the check and the load is refused rather than executed.
* Only a CommonJS package whose `main` is a single file with no further `require` of project code can be pinned.
  ES module packages (for example Babel 8) are reported `incompatible`, not loaded. The package must be reached
  without a symbolic link or junction below the project root, and `NODE_*` environment variables are not inherited.

Node itself is a system tool like Git or Python: it is found on `PATH`, not pinned.

## Protocol 1

A pack is described in the Core by `ANALYZERS` (identity, contract, version, suffixes, capabilities, parsers).

Request (stdin, one ASCII JSON object):
`{"protocol": 1, "analyzer": "<id>", "capability": "comments" | "syntax", "parser": {name, version, sha256, file},
"files": [{"id", "name", "text"}]}`. Text is UTF-8 with `\n` line endings already normalized, so reported lines match
the line numbers Dune uses for every other language.

Response (stdout, exit 0): `{"protocol": 1, "analyzer": {"id", "version", "parser": {name, version, sha256}},
"results": [...]}` with exactly one result per requested file: `ok` with `comments` (`first`, `last`, `kind` of
`comment`, `statement` or `jsx`), `preserved` (licenses and compiler directives, listed but never findings) and
`syntaxHash` (a SHA-256 for the `syntax` capability, otherwise null), or `parse-error` with a message.
Unknown fields, repeated or missing ids, out-of-range lines, wrong identity/version/parser or a wrong protocol number
make the whole response `invalid-output`.

| Outcome | Meaning | Exit-code semantics |
| --- | --- | --- |
| `ok`, `parse-error` | the analyzer ran; a parse error is a finding about the file | exit 0 |
| `unavailable`, `incompatible` | the analyzer reports itself unusable (JSON report) | exit 3 |
| `failed` | crash or any other exit status | nonzero, first stderr line kept |
| `timeout` | per-exchange limit 20 s inside a 30 s budget for one scan | killed |
| `invalid-output` | unreadable, oversized (16 MiB) or protocol-violating output | any |
| `limit` | one file exceeds 2 MiB | not sent |

Batches hold at most 100 files and 8 MiB. Unchanged files, files identical to the approved base and files outside the
rule's `include`/`exclude` are never sent.

### Failure semantics

A **selected, authorized** analyzer that is unavailable, incompatible, failed, timed out, invalid or limited produces a
blocking finding for each changed file it should have checked: `analyzer js-family <status>: <reason>`. It is never a
pass. A selected analyzer that was *not authorized to run* (read-only inspection) leaves the file `unchecked`, which
`comments.onUnchecked: "block"` can turn into a violation. Parse errors are findings (`cannot parse (...)`).

## What the JavaScript-family pack checks

Suffixes `.js .cjs .mjs .jsx .ts .cts .mts .tsx`, rule capability `comments`, `normal`, `staged` and `inventory` with the
same snapshot semantics as the other source rules: working tree and `HEAD` against the approved base, the exact index
blobs for `staged`, every occurrence for `inventory`. Findings are comments and stray string statements on added lines.
Shebangs, `/// <reference>` in TypeScript, license/SPDX/copyright comments, source-map, `#__PURE__`, `@ts-*` and `@jsx*`
directives, and the `use strict`, `use asm`, `use client`, `use server` directives are preserved. Parsing is
syntactic: `.js` files containing JSX are reported as `cannot parse` unless named `.jsx`/`.tsx`.

The parser behaviour is ported from the verified OB-SF checker (`dune-syntax.cjs`, read-only inspection). OB-SF could
also use the TypeScript compiler API; this pack deliberately supports one CommonJS parser (`@babel/parser` 7) because a
single hashable file is what makes the pin meaningful. TypeScript's own API is a documented non-goal for this stage.

### Normalized syntax comparison

`dune policy syntax --file F [--from REV]` compares the normalized parser tree of the working-tree file with the same
file at a revision (default `HEAD`), ignoring positions, comments and non-directive string statements. It needs an
approved adapter that selects the analyzer. **Equal normalized syntax is not evidence of equal behaviour, types,
evaluation order or runtime effects**, and the report says so. Automatic AST cleanup remains a separate milestone.

## Compatibility

* Core bytes change (new SHA-256), so `dune update` is the distribution path; adapter schema 1 and every rule contract
  number are unchanged and existing approvals remain current.
* `dune policy compat` parses the `ANALYZERS` table of installed Cores statically. An installed Core without it
  predicts `incompatible: installed Core does not support analyzers js-family`; one with it predicts the proof it would
  compute. Compare reports `analyzers-changed` for review.
* Proposal schemas 1 and 2 are unchanged. Selecting or changing `analyzers` needs an explicit `changeReasons.analyzers`
  entry; review runs the built-in checks without analyzers and lists the JavaScript-family files as unchecked.

## Known limitations

* One parser (`@babel/parser` 7, CommonJS); no TypeScript compiler API, no Flow, no JSX in `.js`.
* Availability probing reads package metadata; it does not run `node --version` or the parser.
* The pin covers the one parser file, not other packages in `node_modules`, which the pack never loads.
* Windows reparse points and symbolic links below the project root are refused; links above the root are not examined.
* Whole-scan time budget is 30 s; very large inventories fail as `timeout` rather than pass.
* Native Skill invocation, interpretation quality, native hook lifecycle and deployment acceptance remain outstanding.
