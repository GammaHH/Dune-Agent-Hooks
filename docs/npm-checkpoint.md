# Stage 4 integration checkpoint

- Recovery source GammaHH/Dune-NPM-Lab 77423bc2c118109287d1d86a8f9f8e163303895d.
  Original import e472f432ea6e86213c2fdbfd24dfd52ef82d413b on Stage 5 main
  1533db21281fa97ee6bdf9cf4f64d515dfad7d55. No Core or approval contract changes.
- Draft [PR 22](https://github.com/GammaHH/Dune-Agent-Hooks/pull/22) on codex/stage4-npm-integration.
  Windows official regression passed 375 tests and 136 controls on the unchanged Python tree.
  Initial environment failure and rerun logs are retained under the integration worktree's .local directory.
- Candidate 69573ed reproduced the accepted source and candidate tarballs independently.
  Windows passed 49 npm tests with 8 platform/interpreter exclusions and detected 31 controls.
  Hosted Windows failed to open a Unicode archive path. The next check covers stdin extraction.
  Preserve the original failure [run](https://github.com/GammaHH/Dune-Agent-Hooks/actions/runs/50456204899).
- Resume from the current PR head and verify its exact CI and package identities.
  The owner must still perform [interactive Windows checks](../npm/acceptance/manual-windows.md).
  Keep the PR in draft. No release, live deployment or merge authorized.
