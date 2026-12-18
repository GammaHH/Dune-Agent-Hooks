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
rejected by an older Core (unknown field), so it fails closed instead of silently ignoring the pack. The pack itself
is at analyzer contract 2 (see [Compatibility](#compatibility)); the wire protocol is still protocol 1.

## Authorization and the approval proof

* The pin is part of the adapter bytes, so the existing adapter hash already binds it. Changing the pin makes the
  approval stale and nothing runs until the new adapter is reviewed and approved again.
* The proof also records the analyzer contract (`analyzer:js-family`: 2 inside `dune:rule-contracts`), so a pack
  contract bump invalidates approvals exactly like a rule contract bump. The proof does not contain Core bytes, the
  analyzer script or Node: it binds the adapter (with the pin), the optional checker and guidance files, and the
  contract numbers.
* `dune approve` prints `EXECUTES PROJECT CODE: analyzer js-family runs node with <parser> file sha256 ...`.
* The parser file is hashed and then loaded from the very same byte buffer inside the Node process, so replacing the
  file between the check and the load is refused rather than executed.
* Only a CommonJS package whose `main` is a single file can be pinned. The Node side loads exactly that buffer and
  refuses every `require` the parser makes, during initialization and while parsing, whether it names a built-in
  module or a project file. A refused load makes the whole exchange `incompatible`, even if the parser swallows the
  error. ES module packages (for example Babel 8) are reported `incompatible`, not loaded. The package must be reached
  without a symbolic link or junction below the project root, and `NODE_*` environment variables are not inherited.
* This is a **loader restriction, not an operating-system sandbox** (it is not an operating-system sandbox, and the
  loader restriction does not replace verifying that the approved bytes are the executed bytes). The parser file is
  still project code running in Node with the user's rights; Dune does not isolate its file system, network or
  processes, and does not claim to.
* **Approval snapshot lifecycle.** `dune approve` reads the adapter, checker and guidance once into one validated
  snapshot. The review text, the analyzer pins and contracts shown, the semantic validation and the proof that is
  stored all come from that snapshot. After the human confirms, the files are read again; if any byte differs from the
  snapshot, nothing is approved, no project code runs and the approval store is not touched. See
  [contracts](contracts.md).

Node itself is a system tool like Git or Python: it is found on `PATH`, not pinned.

## Where an analyzer runs

Exactly three entries can start an analyzer. Each reads the adapter once into an **adapter snapshot** (the bytes, the
parsed rules, the approval proof and the analyzer pins all come from that one read), checks that the snapshot's proof
is approved, and re-reads the adapter immediately before every analyzer process starts. If the bytes on disk are no
longer the snapshot's, no analyzer is started and the entry fails (`Project adapter changed after its snapshot was
approved; no analyzer was started`).

| Entry | Requires | Reports |
| --- | --- | --- |
| Stop hook (and `SubagentStop`) | the current proof is approved for the agent | blocking findings at every Stop |
| `dune check --analyzers` | the current proof is approved for some agent; otherwise exit 1, nothing executed | `rules.comments.analyzers` and `executed` |
| `dune policy syntax --file F [--from REV]` | the same approval; the adapter must select an analyzer | the normalized syntax comparison |

Everything else (`dune check` without the flag, `dune policy analyzers|discover|inspect|compare|compat|rollback`,
proposal review) executes no analyzer.

`dune check --mode inventory` never gates because of findings: when the check completes normally it exits 0 even with
rule findings and files that could not be parsed (`cannot parse` is a finding about the file). A selected analyzer that
was authorized to run (`--analyzers` on an approved adapter) but did not finish (unavailable, incompatible, failed,
timeout, invalid-output, or a file over the size `limit`) is different: the analysis did not complete, so the report is
partial. The command still prints the whole report (findings obtained, `rules.comments.analyzers` status and message,
and `analysisIncomplete`), writes `dune: the analysis did not complete (...)` to stderr and exits 1, the same code as
every other CLI error. A selected analyzer that was not authorized to run, or an adapter that selects none, stays
`not-run` / unchecked and exits 0, and so does an authorized analyzer that had no file to analyze. An operational error
(an invalid adapter, `--analyzers` without an approved current proof, an unreadable repository) exits 1 with the error
and no report, and is never presented as an inventory success. `normal` and `staged` exit 1 on any finding, including
analyzer failures.

### Analyzer plan, outcome and findings

A scan separates six steps, so no one of them can mask another: (1) snapshot selection (which text of each file is
read: working tree, `HEAD` or the exact index blob), (2) scope classification (suffix, `include`, `exclude`, unchanged
against the base), (3) the rename exemption, (4) the analyzer plan, (5) the analyzer outcome and (6) semantic finding
filtering (added lines, baseline). A file that needs no analysis (out of scope, unchanged, or covered by the rename
exemption) is never part of the analyzer plan, so it is never sent and can never be the reason an analyzer fails.
Conversely, a selected, authorized analyzer's execution failure (unavailable, incompatible, failed, timeout,
invalid-output, limit) is reported for every file that was in the plan; neither the rename exemption, the baseline nor
the added-lines filter can hide it. When no file needed analysis the analyzer state is `not-run` with the message
`selected; no changed file needed analysis`.

The rename exemption keeps its contract: a new file whose content is byte-identical (after newline normalization) to a
file removed in the same change, of the same suffix, is not a new comment. Each removed file exempts at most one new
file, so a copy (the source still exists) is not exempt, an edited rename is analyzed, and a path that was excluded
before the move is not a rename source. Inventory has no base and no rename exemption.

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
| `limit` | one file exceeds 2 MiB, or the serialized request exceeds 10 MiB | not sent |

Batches hold at most 100 files and 8 MiB **of serialized request text**. Unchanged files, files identical to the
approved base and files outside the rule's `include`/`exclude` are never sent.

### Resource limits

* **One input rule.** Comment scans and `dune policy syntax` share `file_limit`: a file over 2 MiB is `limit` and
  nothing is sent, for both.
* **Serialized size.** The request is ASCII JSON, so a character can occupy up to six bytes on the wire (`\u00e9`,
  control characters). Batches are cut by that serialized size, and a request over 10 MiB is `limit` without starting a
  process.
* **Bounded reads.** stdout is read up to 16 MiB plus one byte; more kills the analyzer and is `invalid-output`.
  stderr keeps at most 64 KiB (only its first line is reported) and the rest is discarded while it is drained, so a
  noisy analyzer cannot block on a full pipe.
* **Timeout and cancellation (Windows and Linux alike).** The per-exchange limit is 20 s of wall-clock time from the
  start of the process, never more than the remaining 30 s budget and never less than 1 s. On timeout or output
  overflow Dune terminates the direct child it started (`TerminateProcess` on Windows, `SIGKILL` elsewhere), reaps it,
  and waits for its three reader threads under **one** shared 2 s grace deadline (not 2 s per thread). The same cleanup
  runs when the wait is interrupted (`KeyboardInterrupt` or any other exception): the direct child is killed and reaped
  and the original exception is re-raised unchanged, never swallowed or replaced by a cleanup error. Descendants of
  that process are not tracked, stopped or isolated: if one still holds the pipes, the exchange returns anyway and the
  reader threads are abandoned. Dune provides no process-tree isolation and does not claim any; confining a process tree
  is an external boundary (job object, container or the operating system).

### Failure semantics

A **selected, authorized** analyzer that is unavailable, incompatible, failed, timed out, invalid or limited produces a
blocking finding for each changed file it should have checked: `analyzer js-family <status>: <reason>`. It is never a
pass. This is decided **before** the added-lines filter, so a change that only deletes lines is analyzed too: a valid
deletion passes, a failing analyzer or a file the deletion leaves unparsable is a finding. A selected analyzer that was
*not authorized to run* (read-only inspection) leaves the file `unchecked`, which `comments.onUnchecked: "block"` can
turn into a violation; a pure deletion is neither run nor listed there. Parse errors are findings
(`cannot parse (...)`).

## What the JavaScript-family pack checks

Suffixes `.js .cjs .mjs .jsx .ts .cts .mts .tsx`, rule capability `comments`, `normal`, `staged` and `inventory` with the
same snapshot semantics as the other source rules: working tree and `HEAD` against the approved base, the exact index
blobs for `staged`, every occurrence for `inventory`. Findings are comments and stray string statements on added lines.
Shebangs, `/// <reference>` in TypeScript, license/SPDX/copyright comments, source-map, `#__PURE__`, `@ts-*` and `@jsx*`
directives, and the `use strict`, `use asm`, `use client`, `use server` directives are preserved. Parsing is
syntactic: `.js` files containing JSX are reported as `cannot parse` unless named `.jsx`/`.tsx`.

Each extension is parsed with its own format, and a file that violates it is `cannot parse`:

| Extension | Format | Notes |
| --- | --- | --- |
| `.js` `.jsx` `.ts` `.tsx` | `unambiguous` (the pack does not read `package.json` `type`) | `.jsx`/`.tsx` enable JSX; `.ts`/`.tsx` enable TypeScript |
| `.mjs` | ES module | strict mode; `import`/`export`, top-level `await` |
| `.cjs` | CommonJS | top-level `return`; `import`/`export` and `import.meta` are errors |
| `.mts` | ES module + TypeScript | `export =` and `import x = require()` are errors; `<T>x` assertions are reserved syntax |
| `.cts` | CommonJS-style TypeScript | `export =` and `import x = require()` are allowed; `import.meta` is an error; top-level `await` and top-level `for await` are errors (`await` inside any function is allowed); `<T>x` assertions are reserved syntax |

The `.cts` rule rejects top-level await as a syntactic check on the parser's tree (an `await` outside every function), made because the
parser's `commonjs` source type cannot also accept `import x = require()`. It validates what the pinned Babel parser
and that check accept; it is not a TypeScript compiler and does not claim TypeScript's semantic validation.

`.cjs` relies on the parser's `sourceType: "commonjs"`; a pinned parser that predates it reports `.cjs` files as
`cannot parse` rather than guessing.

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
  number are unchanged, and adapters that do not select an analyzer keep their exact proofs.
* The analyzer contract is now `analyzer:js-family` = 2 (it was 1 on this unmerged branch); the pack version stays
  `1.0.0` and the wire is still protocol 1 (the request and response shapes did not change). The bump records that the
  pack's accepted-input and blocking behaviour changed (`.cts` top-level `await` is now `cannot parse`; renamed files
  that need no analysis are no longer sent; interrupted exchanges clean up). No Core carrying contract 1 was ever
  merged or released (a prerelease), so there is no published approval to protect, but any approval recorded against an
  earlier commit of this branch (contract 1) is no longer current: `dune approve` shows `status now: stale: rule
  contract changed` and the Stop hook is incomplete until that adapter is explicitly re-approved (a re-approval
  invalidated by the contract is deliberate, never automatic). Nothing clears or edits `approvals.json`. Adapters that
  do not select analyzers are unaffected, and no other rule contract or schema changed. A later change to what a
  published pack accepts or blocks must bump the contract again.
* `dune policy compat` parses the `ANALYZERS` table of installed Cores statically. An installed Core without it
  predicts `incompatible: installed Core does not support analyzers js-family`; one with it predicts the proof it would
  compute. Compare reports `analyzers-changed` for review.
* Proposal schemas 1 and 2 are unchanged. Selecting or changing `analyzers` needs an explicit `changeReasons.analyzers`
  entry; review runs the built-in checks without analyzers and lists the JavaScript-family files as unchecked.
  `analyzers` is one of the compared fields of `restore` and `rollback` (with `base`, `include`, `exclude`, `apis` and
  `onUnchecked`): returning to a historical selection that differs from the rule's latest committed configuration
  needs `changeReasons.analyzers` in addition to `restore` or `rollback`.

## Known limitations

* One parser (`@babel/parser` 7, CommonJS); no TypeScript compiler API, no Flow, no JSX in `.js`.
* Availability probing reads package metadata; it does not run `node --version` or the parser.
* The pin covers the one parser file, not other packages in `node_modules`, which the pack never loads.
* Windows reparse points and symbolic links below the project root are refused; links above the root are not examined.
* Whole-scan time budget is 30 s; very large inventories fail as `timeout` rather than pass.
* Native Skill invocation, interpretation quality, native hook lifecycle and deployment acceptance remain outstanding.
