"""Allow running envguard via `python -m envguard`."""

from __future__ import annotations

import sys

from envguard.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
