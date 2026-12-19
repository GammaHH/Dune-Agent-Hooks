"""Entry shim for the npm distribution: runs the unmodified Dune CLI shipped beside it."""
import sys

from dune_hooks.cli import main

sys.exit(main(sys.argv[1:]))
