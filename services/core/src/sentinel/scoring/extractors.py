"""Artifact extraction: wallets, cards, phones, urls, invites, handles, emails."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sentinel.pipeline.links import extract_handle_links, extract_invite_links
from sentinel.storage.database import ArtifactKind

PATTERNS: list[tuple[ArtifactKind, re.Pattern[str]]] = [
    # BTC
    (ArtifactKind.WALLET, re.compile(r"\b([13][a-zA-Z0-9]{24,33}|bc1[a-zA-Z0-9]{39,59})\b")),
    # XMR
    (ArtifactKind.WALLET, re.compile(r"\b4[1-9A-HJ-NP-Za-km-z]{93,94}\b")),
    # USDT/TRON
    (ArtifactKind.WALLET, re.compile(r"\b(T[A-NR-Za-km-z1-9]{33})\b")),
    # ETH
    (ArtifactKind.WALLET, re.compile(r"\b(0x[a-fA-F0-9]{40})\b")),
    # cards — Luhn-checked downstream
    (ArtifactKind.CARD, re.compile(r"\b(\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4})\b")),
    (ArtifactKind.PHONE, re.compile(r"\b(\+?[0-9][0-9\s\-()]{7,15})\b")),
    (ArtifactKind.EMAIL, re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")),
    (ArtifactKind.URL, re.compile(r"(?i)\bhttps?://[^\s<>'\"]+")),
]


@dataclass
class ArtifactSpec:
    kind: ArtifactKind
    value: str
    normalized: str | None = None
    validated: bool | None = None


def normalize(kind: ArtifactKind, value: str) -> str:
    if kind is ArtifactKind.PHONE:
        return re.sub(r"[^0-9+]", "", value)
    if kind is ArtifactKind.CARD:
        return re.sub(r"[\s-]", "", value)
    return value.strip()


def luhn_ok(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    if len(digits) < 13:
        return False
    checksum = 0
    parity = len(digits) % 2
    for i, d in enumerate(digits):
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


def extract_artifacts(text: str) -> list[ArtifactSpec]:
    specs: list[ArtifactSpec] = []
    seen: set[tuple[ArtifactKind, str]] = set()

    for kind, pattern in PATTERNS:
        for m in pattern.finditer(text):
            value = m.group(1) if m.groups() else m.group(0)
            if not value:
                continue
            norm = normalize(kind, value)
            if kind is ArtifactKind.CARD and not luhn_ok(norm):
                continue
            key = (kind, norm)
            if key in seen:
                continue
            seen.add(key)
            specs.append(
                ArtifactSpec(
                    kind=kind,
                    value=value,
                    normalized=norm,
                    validated=luhn_ok(norm) if kind is ArtifactKind.CARD else None,
                )
            )

    for h in extract_handle_links(text):
        key = (ArtifactKind.HANDLE, f"@{h}")
        if key not in seen:
            seen.add(key)
            specs.append(ArtifactSpec(kind=ArtifactKind.HANDLE, value=f"@{h}", normalized=f"@{h}"))

    for inv in extract_invite_links(text):
        key = (ArtifactKind.INVITE, inv)
        if key not in seen:
            seen.add(key)
            specs.append(ArtifactSpec(kind=ArtifactKind.INVITE, value=inv, normalized=inv))

    return specs


def specs_to_rows(specs: list[ArtifactSpec]) -> list[dict[str, Any]]:
    return [
        {
            "kind": s.kind,
            "value": s.value,
            "normalized": s.normalized,
            "validated": s.validated,
        }
        for s in specs
    ]
