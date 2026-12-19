# Stage 4 delta review checkpoint

Draft PR #22 on codex/stage4-npm-integration. Base 1533db21281fa97ee6bdf9cf4f64d515dfad7d55.
Recovery 77423bc2c118109287d1d86a8f9f8e163303895d, additive import e472f432ea6e86213c2fdbfd24dfd52ef82d413b.
Reviewed head 7633873aad5adc6091a4520bc0d63801c7c97b73. Core and approval contracts stay unchanged.

The delta includes strict source and archive checks, direct-child cancellation, interpreter selection
and per-assertion mutation evidence. See [contracts](npm.md). Preserve the old positive and negative
fixtures and PR22-acceptance-7633873-20261219172558766. Check 3 on the old tarball was independently
repeated in a fresh isolated fixture with immediate false diagnosis. No repeat of old checks 4–7.

Use the PR's current head, CI logs and identity.json for final SHA and digest. Require two clean builds,
all matrix jobs and finding-specific controls. For the new identity repeat Windows setup, piped rejection,
interactive rejection/cancellation and immediate diagnoses. Reserve positive typed confirmation and
subsequent diagnosis for HH in a separate fixture. Preserve all receipts. No merge or publication.
Await CTO decision on automatic project-local PATH exclusion and dot's independent delta review.
