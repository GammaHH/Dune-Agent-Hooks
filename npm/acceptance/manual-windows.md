# Manual Windows approval acceptance (owner-run, synthetic homes only)

Why manual: Windows has no pseudo-terminal available to the automated suite without extra
dependencies, and a typed approval is a human act. This checklist is deliberately run by the owner in a
real PowerShell 7 or Windows Terminal window. Nothing in it touches your real Claude/Codex homes,
`~/.dune-hooks`, or any governed project: `New-Fixture.ps1` builds a throw-away folder with its own
`HOME`, `USERPROFILE`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, npm prefix and git project, and
`enter.ps1` sets those variables only in the terminal you source it in.

## Setup

```powershell
# From the integration root, after verifying the candidate identity.json and checkout SHA
pwsh -NoProfile -File .\npm\acceptance\New-Fixture.ps1 -Package .\.local\<run>\b-pkg-tarball\gammahh-dune-0.2.2-rc.1.tgz
```

Open a **new** terminal and run the first printed line (`. ...\enter.ps1; Set-Location ...`).
Confirm isolation: `echo $env:USERPROFILE` must print the fixture's `home` folder.

## Checks (record PASS/FAIL and the output for each)

| # | Action | Expected |
| --- | --- | --- |
| 1 | `dune install --agent claude --global --home '<dune home>'` | exit 0; only fixture files change |
| 2 | `dune init --write --home '<dune home>'` (when asked, press Enter) | `.dune-hook.json` created in the fixture project |
| 3 | `'approve' \| dune approve --agent claude --home '<dune home>'` | refuses: `Approval needs an interactive terminal; nothing was approved` |
| 4 | `dune approve --agent claude --home '<dune home>'` then type `yes` + Enter | `Not approved.`, exit 1 |
| 5 | same, type `Approve` + Enter | `Not approved.` |
| 6 | same, press Ctrl+C at the prompt | `no confirmation received; nothing was changed` (or the shell interrupt); not approved |
| 7 | same, press Ctrl+Z then Enter (EOF) | not approved |
| 8 | same, type exactly `approve` + Enter | approval JSON printed, exit 0 |
| 9 | `dune diagnose --home '<dune home>'`, look at `project.approved.claude` | `false` after 3-7, `true` after 8 |
| 10 | `dune-npm info` | reports the package version and your Python, nothing is written |

After each of 3-7 run check 9; it must still be `false`. The prompt text in 4-8 is
`Type "approve" to approve:`. If the prompt never appears in 4-8, stdin is not interactive: record that as a FAIL.

## Cleanup

Close the terminal after collecting the ten observations, checkout SHA and package SHA-256.
Keep the fixture separate from live settings. Do not approve anything in a real project.
