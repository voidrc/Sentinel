"""Text parsing for substance keywords, weights, currency and wallets."""

from __future__ import annotations

import re
from collections.abc import Iterable

from sentinel.core.models import ExtractedEntity, ParsedContent


class TextParser:
    SUBSTANCE_KEYWORDS: list[tuple[str, float]] = [
        ("cocaine", 1.0),
        ("coke", 0.9),
        ("heroin", 1.0),
        ("methamphetamine", 1.0),
        ("meth", 0.8),
        ("mdma", 1.0),
        ("ecstasy", 0.9),
        ("lsd", 1.0),
        ("acid", 0.6),
        ("xanax", 1.0),
        ("alprazolam", 1.0),
        ("oxycodone", 1.0),
        ("oxycontin", 1.0),
        ("fentanyl", 1.0),
        ("weed", 0.7),
        ("cannabis", 0.8),
        ("marijuana", 0.7),
        ("thc", 0.7),
        ("ketamine", 1.0),
        ("mushrooms", 0.8),
        ("psilocybin", 1.0),
        ("pills", 0.5),
        ("tabs", 0.5),
    ]

    CURRENCY_RE = re.compile(
        r"(?i)(?:[$€£¥]|usd|eur|gbp)\s?([0-9,]+(?:\.[0-9]+)?)|([0-9,]+(?:\.[0-9]+)?)\s?(?:USD|EUR|GBP|usd|eur|gbp|\$)"
    )
    WEIGHT_RE = re.compile(
        r"(?i)\b([0-9]+(?:\.[0-9]+)?)\s?(g|gram|grams|mg|kg|oz|ounce|pound|lb|lbs)\b"
    )

    WALLET_PATTERNS: dict[str, re.Pattern[str]] = {
        "wallet_btc": re.compile(r"\b([13][a-zA-Z0-9]{24,33}|bc1[a-zA-Z0-9]{39,59})\b"),
        "wallet_xmr": re.compile(r"\b4[1-9A-HJ-NP-Za-km-z]{93,94}\b"),
        "wallet_usdt": re.compile(r"\b(T[A-NR-Za-km-z1-9]{33})\b"),
    }

    HANDLE_RE = re.compile(r"(?<!\w)@([a-zA-Z0-9_]{5,32})\b")
    URL_RE = re.compile(r"(?i)\bhttps?://[^\s<>'\"]+|\b(?!http)[a-z0-9-]+\.(?:onion|com|net|org|co)\b")

    def parse(self, text: str, context: str = "") -> ParsedContent:
        text_lower = text.lower()
        result = ParsedContent(text=text)

        for keyword, weight in self.SUBSTANCE_KEYWORDS:
            if keyword in text_lower:
                result.substance_keywords.append((keyword, weight))

        for match in self.CURRENCY_RE.finditer(text):
            value = match.group(1) or match.group(2)
            if value:
                result.currency_amounts.append((value, float(value.replace(",", "")), "USD"))

        for match in self.WEIGHT_RE.finditer(text):
            value = float(match.group(1))
            unit = match.group(2).lower()
            result.weights.append((value, unit))

        for entity_type, pattern in self.WALLET_PATTERNS.items():
            for match in pattern.finditer(text):
                result.entities.append(
                    ExtractedEntity(entity_type=entity_type, value=match.group(0), context=context)
                )

        for match in self.HANDLE_RE.finditer(text):
            result.entities.append(
                ExtractedEntity(entity_type="handle", value=f"@{match.group(1)}", context=context)
            )

        for match in self.URL_RE.finditer(text):
            result.entities.append(
                ExtractedEntity(entity_type="url", value=match.group(0), context=context)
            )

        return result

    def parse_many(self, texts: Iterable[str]) -> list[ParsedContent]:
        return [self.parse(t) for t in texts]
