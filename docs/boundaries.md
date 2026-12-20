# Dependency boundaries (Stage 7)

Status: PROVISIONAL integration of Stage 7 on Stage 6 wave 2 (analyzer protocol 1, analyzer contract 3). Acceptance of
this stage is conditional on acceptance of Stage 6 (pull request #16). If Stage 6 changes, everything here that touches
the analyzer protocol is revalidated.

## Decision record

**Investigation.** Mature tools exist for parts of this problem: Ruff (`flake8-tidy-imports` banned imports, `TID`
rules), ESLint (`no-restricted-imports`, `import/no-restricted-paths`, `eslint-plugin-boundaries`) and
dependency-cruiser. They were evaluated against what Dune is for. They are project-configured programs, so using them
means running project-controlled code at every Stop, they judge the whole tree rather than the change since an
approved base, they have no notion of a baseline that Dune approves, and each needs its own installation and
configuration surface that Dune would have to trust without pinning. Dune's existing contract is a small
deterministic check with an approved base. The decision is therefore a small built-in rule for the one thing Dune
promises, "this area must not import that area, except through an approved interface", and the existing project
linters stay in charge of everything else. Dune never edits, weakens or replaces a project linter configuration to make
a check pass, and the Skill must not claim that a linter rule is enforced by Dune.

**What was built.** One rule, `dependencyBoundaries` (contract 1), selected in the adapter like every other rule:

```json
{"schemaVersion": 1, "rules": {"dependencyBoundaries": {
  "base": "<full commit id>",
  "roots": ["src"],
  "aliases": {"@/": "web"},
  "onUnresolved": "report",
  "include": ["*"], "exclude": ["src/generated/*"],
  "boundaries": [
    {"name": "ui-core", "from": ["src/ui/*"], "forbid": ["src/core/*"], "allow": ["src/core/api.py"]}
  ],
  "analyzers": {"js-family": {"parser": "@babel/parser", "sha256": "<parser file sha256>"}}
}}}
```

* A boundary is directional. `from` selects the importing files, `forbid` the files they must not import, and
  `allow` is the approved shared interface (the explicit exception list). Both `ui-core` above and a second
  `core-ui` boundary are needed to forbid both directions. Patterns are `fnmatch` patterns over project-relative `/`
  paths where `*` also matches `/`. Every path in the rule (`from`, `forbid`, `allow`, `include`, `exclude`,
  `roots`, alias directories) must be in one canonical spelling: `/` separators, no empty, `.` or `..` segment,
  no trailing slash, no surrounding whitespace, never absolute (the project root itself is spelled `.` in `roots` and
  alias directories only). A pattern like `./src/*` or `src/` would silently govern nothing, so the adapter is
  rejected instead.
* The rule-local scope is the boundary's `from` pattern plus the rule's `include` and `exclude`.
* Python imports (`import`, `from ... import`, relative imports, `importlib.import_module` and `__import__` with a
  literal) are read with the standard library parser. JavaScript and TypeScript imports (`import`, `export ... from`,
  `import x = require()`, `import type`, `import()` types, `require()` and `import()` with a literal) come from the
  Stage 6 analyzer protocol through a new `imports` capability of the `js-family` pack (pack version 1.1.0, analyzer
  contract 3). Without a selected, approved analyzer, governed JavaScript-family files are reported unchecked.
* **Resolution** is by project files only. Python: `roots` (default `["."]`) are the source directories;
  `from m import n` binds module `m.n` when that file exists, else module `m`; `import a.b` binds exactly `a.b`.
  Relative imports resolve from the importing file. JavaScript: relative specifiers resolve against the project file
  list with the usual extensions, `index` files and the TypeScript `.js` to `.ts` convention; `aliases` map a
  specifier prefix (longest wins) to a project directory. Any other bare specifier is an external package and is
  never governed. A Python absolute import whose name leads to a project file that is not under any declared root
  (for example `import src.core.engine` with `roots: ["src"]`) is never classified as a third-party package: it is
  unresolved, with a message that says it names a project file outside the configured roots. Dune does not widen the
  declared roots to judge it; declare the source directory in `roots`, or import through a root. Third-party and
  standard-library names that match no project file stay external and silent. A project folder at the root that
  happens to carry a third-party name (for example `yaml/__init__.py`) makes `import yaml` unresolved here, because
  Python would load that local folder when the project root is on `sys.path`; with `onUnresolved: "block"` it blocks.
* **Unresolved imports.** A dynamic import with a non-literal specifier, or a relative or aliased specifier that does
  not resolve to a project file, cannot be judged. By default it is an advisory finding. `onUnresolved: "block"`
  makes it blocking. An unresolved import that was already present at the base is not reported again, one occurrence for one
  occurrence (see Baseline).
* **Baseline.** Only files changed since the approved `base` are checked, and a forbidden edge (same boundary, same
  target) that the file already had at the base is tolerated. A new edge, a new file and a moved file are not.
  Occurrences are counted: a file with one tolerated import of a forbidden target that now has two reports the second
  one, and the same holds for unresolved imports, including non-literal dynamic imports. Identity is the kind and
  specifier, never the line number, so moving a tolerated import is not new. Where the base version cannot be read or
  analyzed, nothing is tolerated and the finding stands. A parse failure the file already had is not a new effect of
  moved files: an importer whose bytes equal the approved base and that has a NUL byte or a syntax error is not
  reported again when only an unrelated file moved. Changed bytes with a NUL byte or a syntax error, an unreadable
  file, and a failure of the selected analyzer are always reported; baseline tolerance never applies to an
  operational failure.
* **Snapshots.** The approved base, the index, HEAD and the working tree each resolve imports against their own file
  list. A file that exists only in one of them never makes an import resolve, or fail to resolve, in another. An
  importer whose bytes equal the base is judged again, with the analyzer where needed, when a project file was
  removed or moved (its imports may now resolve differently), or when a file matching a `forbid` pattern appeared.
  Each snapshot is compared with the approved base on its own: HEAD is judged when a file of HEAD differs from the
  base even if the working tree has since restored or deleted that file, so an uncommitted deletion cannot hide an
  edge that is committed in HEAD; a finding that only HEAD has is labeled `(committed in HEAD)`, and the same
  occurrence in both snapshots is one finding. A removed or added file with an importable suffix concerns every
  importer. Any other file (an asset such as `.css` or `.svg`, a data file, a name without an extension) is reachable
  only by a JavaScript-family specifier, so a removal of one, or the addition of one that matches a `forbid` pattern,
  re-judges every JavaScript-family importer in a `from` scope, conservatively. Dune does not look for the file's name
  in the importer's bytes: the resolver works on the decoded specifier and on aliases, so an escape sequence
  (`'../data/secret\u002ecss'`) or an alias that names the file itself (`{"#styles": "data/secret.css"}`) would
  hide it (DAH-B-05). The price is analyzer time, bounded by the same file, byte and time budgets as every analysis;
  a failure, a limit or an exhausted budget is a blocking finding, never a pass. Python importers are not re-sent.
  Other additions and removals do not re-send unchanged importers. This is not a dependency graph: only direct edges of
  files in a `from` scope are re-judged. A moved
  file is judged by its new location, so a move cannot launder an edge. `inventory` mode ignores the base and
  reports every edge; it never gates.
* **Modes.** `normal` (working tree and HEAD against the base), `staged` (exact index blobs) and `inventory` are the
  same three modes as every other source rule.
* **Failure behaviour.** A selected analyzer that is unauthorized leaves JavaScript-family files unchecked with an
  advisory. A selected and authorized analyzer that is unavailable, incompatible, failed, timed out, over a limit or
  that violates the protocol is a blocking finding for every governed changed JavaScript-family file; it is never a
  pass. Python files are still checked when the JavaScript analyzer fails. A parse error is a finding.
* **Scope first.** A file is read, parsed, and analyzed only if some boundary's `from` pattern governs it and the
  rule's `include`/`exclude` allow it. A NUL byte, an unreadable path or an unmerged entry outside the governed
  scope is never a finding of this rule.
* **One pin per analyzer.** `comments` and `dependencyBoundaries` may both select `js-family`, but only with the
  identical parser and hash. Two different pins for the same analyzer are rejected when the adapter is validated, by
  every entry (check, discover, syntax, Stop, approval), because one adapter cannot approve two different programs
  under one name. The approval text lists the analyzer contracts of both rules.
* **Authorization.** Unchanged from Stage 6: selection is the adapter's, authorization is an approved proof, and
  `dune check`, `policy discover` and proposal review execute no project program. The rule is contract 1; selecting the
  analyzer adds `analyzer:js-family` (contract 3) as in Stage 6,
  and the approval text discloses that the parser file will run. An older Core rejects the unknown rule name, so
  an adapter that uses it fails closed there.
* **Policy review.** Changing `boundaries`, `roots`, `aliases`, `onUnresolved`, scope, `base` or `analyzers` needs an
  explicit `changeReasons` entry for that field. `policy compare` flags a changed analyzer selection.

## Residual risks of the static resolver (wave 2)

* Resolution is case-sensitive and static. On a case-insensitive file system (Windows, default macOS) an import whose
  case differs from the file's real name may run, but is judged as unresolved here, and a case-only rename is a rename.
* `onUnresolved` is `report` by default: an import that cannot be resolved is an advisory, not a block. Use `block`
  for a gate; a project that relies on report accepts that what it cannot resolve it does not judge.
* Runtime import mechanisms are not modeled: `importlib` and `__import__` with a computed name, `sys.path` changes,
  `.pth` files, namespace-package merging across roots, bundler or TypeScript `paths` beyond `roots` and `aliases`,
  conditional `exports`, symlinked source trees. There is no full runtime resolver and none is planned.
* Assets are found by the decoded, statically written specifier only; an import that reaches an asset through a loader
  rule or a bundler convention is not seen.
* Case-insensitive and path-normalizing behavior of the analyzer's own host is not corrected for.

## What is not claimed

* Only static, literal imports are seen. Imports built at run time, reflection, plugin loading, `eval`, generated
  code, bundler or TypeScript `paths` configuration beyond the declared `roots` and `aliases`, conditional `exports`
  and monorepo workspace resolution are not modelled. Unresolvable ones are advisory, but an import that resolves
  to the wrong file is a miss, not a finding.
* Type-only imports are treated as imports. A local function named `require` is treated as `require`.
* This is not a general dependency graph or architecture framework: it does not detect cycles, compute layers or
  report transitive dependencies. A boundary says where the import statement points, nothing about what the callee
  does at run time.
* Only the importing file's own edges are checked. Re-exporting through an allowed interface is the project's
  responsibility.
* Python plain `import a.b.c` is bound exactly; an attribute chain through a module is not guessed.
* It does not change or read ESLint, Ruff or dependency-cruiser configuration and does not report their results.

## Limitations carried from Stage 6

Only the CommonJS `@babel/parser` 7.x single file can be pinned. Everything in `docs/analyzers.md` about
availability, authorization, limits and failure applies unchanged.
