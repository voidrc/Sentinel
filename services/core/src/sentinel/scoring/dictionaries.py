"""Keyword normalization for sample-keyword matching."""

from __future__ import annotations

import unicodedata


def normalize_keyword(text: str) -> str:
    """Fold case/Unicode variants and drop spaces & punctuation."""
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


MIN_KEYWORD_LEN = 4


def matchable_keyword(keyword: str) -> str:
    """Return the normalized keyword if it can produce useful matches."""
    normalized = normalize_keyword(keyword)
    return normalized if len(normalized) >= MIN_KEYWORD_LEN else ""


def keyword_matches(text: str, keyword: str) -> bool:
    normalized = matchable_keyword(keyword)
    return bool(normalized and normalized in normalize_keyword(text))
