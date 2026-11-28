#!/usr/bin/env python3
"""Generate random Telegram-style bot handles into a text file.

The output is one handle per line — suitable for upload via
Targets → Target Handles in the admin panel.

Each generated handle follows Telegram username rules:
- Ends with "bot" (case-insensitive; written as lowercase here)
- Total length between 5 and 32 characters (including "bot")
- Only letters, digits, and underscores are allowed
- First character is a letter
"""

from __future__ import annotations

import argparse
import random
import string
from pathlib import Path

LETTERS = string.ascii_letters
ALLOWED = string.ascii_letters + string.digits + "_"
SUFFIX = "bot"
MIN_TOTAL_LENGTH = 5
MAX_TOTAL_LENGTH = 32
MIN_PREFIX_LENGTH = MIN_TOTAL_LENGTH - len(SUFFIX)
MAX_PREFIX_LENGTH = MAX_TOTAL_LENGTH - len(SUFFIX)


def generate_handle(rng: random.Random) -> str:
    """Return one random valid handle ending in 'bot'."""
    prefix_length = rng.randint(MIN_PREFIX_LENGTH, MAX_PREFIX_LENGTH)
    first = rng.choice(LETTERS)
    rest = "".join(rng.choice(ALLOWED) for _ in range(prefix_length - 1))
    return (first + rest + SUFFIX).lower()


def generate_unique_handles(count: int, rng: random.Random) -> list[str]:
    """Generate ``count`` distinct random handles."""
    if count <= 0:
        return []

    # Rough upper bound to avoid an infinite loop if count is impossibly large.
    alphabet_size = len(ALLOWED)
    max_possible = len(LETTERS) * (alphabet_size ** (MAX_PREFIX_LENGTH - 1))
    if count > max_possible:
        raise ValueError(
            f"Cannot generate {count} unique handles: theoretical maximum is ~{max_possible}."
        )

    handles: set[str] = set()
    while len(handles) < count:
        handles.add(generate_handle(rng))
    return sorted(handles)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate random bot handles and write them to a file."
    )
    parser.add_argument(
        "-n",
        "--count",
        type=int,
        default=100,
        help="Number of handles to generate (default: 100).",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("targets.txt"),
        help="Output file path (default: targets.txt).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Optional random seed for reproducible output.",
    )
    parser.add_argument(
        "--append",
        action="store_true",
        help="Append to the output file instead of overwriting it.",
    )
    args = parser.parse_args()

    rng = random.Random(args.seed)
    handles = generate_unique_handles(args.count, rng)

    mode = "a" if args.append else "w"
    with open(args.output, mode, encoding="utf-8") as f:
        for handle in handles:
            f.write(handle + "\n")

    print(f"Generated {len(handles)} handles -> {args.output.resolve()}")


if __name__ == "__main__":
    main()
