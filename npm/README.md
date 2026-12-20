# Dune npm distribution (packaging layer)

See ../docs/npm.md. This directory contains only the launcher and packaging tools; the Python Core
is copied at build time from a specified revision (`node scripts/bundle.js --source .. --rev <40-hex> --out <dir>`).
Nothing here is published automatically.
