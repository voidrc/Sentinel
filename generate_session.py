#!/usr/bin/env python3
"""Legacy session setup is no longer supported; use the Sessions tab."""

from __future__ import annotations

import sys


def main() -> int:
    print(
        "Session generation through .env is no longer supported. Use the Sessions tab.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
