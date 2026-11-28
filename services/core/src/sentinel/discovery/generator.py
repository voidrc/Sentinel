"""Target handle generators."""

from __future__ import annotations

import itertools
import string
from collections.abc import AsyncGenerator, Iterable
from typing import Any

import structlog

logger = structlog.get_logger()

_FIRST_CHARS = string.ascii_lowercase
_REST_CHARS = string.ascii_lowercase + string.digits + "_"


class HandleGenerator:
    """Yield candidate @usernames from managed lists or brute-force enumeration."""

    MIN_TOTAL_LENGTH = 5
    MAX_TOTAL_LENGTH = 32
    SUFFIX = "bot"

    def __init__(self, config: dict[str, Any], session_factory: Any = None) -> None:
        self.config = config
        self.session_factory = session_factory

    async def generate(self) -> AsyncGenerator[str, None]:
        """Yield unique candidate handles from enabled sources."""
        seen: set[str] = set()
        listed: list[str] = []
        if self.session_factory and self.config.get("handle_list", {}).get("enabled", False):
            from sentinel.api.lists import iter_entries

            async for handle in iter_entries(self.session_factory, "targets"):
                clean = self._normalize(handle)
                if clean and clean not in seen:
                    seen.add(clean)
                    listed.append(clean)
                    yield clean

        for handle in self._derived(listed, seen):
            seen.add(handle)
            yield handle

        web_cfg = self.config.get("web_discovery", {})
        if self.session_factory and web_cfg.get("enabled", False):
            from sentinel.discovery.web import iter_web_handles

            async for raw in iter_web_handles(web_cfg, self.session_factory):
                clean = self._normalize(raw)
                if clean and clean not in seen:
                    seen.add(clean)
                    yield clean

        for handle in self._brute_force():
            clean = self._normalize(handle)
            if clean:
                yield clean

    _LEET = {"o": "0", "e": "3", "a": "4", "s": "5", "l": "1", "i": "1"}
    _DERIVED_DIGITS = ("1", "2", "3", "7", "01", "99")
    _DERIVED_PREFIXES = ("the", "real", "my", "new")
    _DERIVED_STEM_SUFFIXES = ("_2", "_new", "_x", "_store", "_shop")

    def _derived(self, handles: Iterable[str], seen: set[str]) -> Iterable[str]:
        """Yield mutated variants of provided handles (all still ending in 'bot')."""
        cfg = self.config.get("derived", {})
        if not cfg.get("enabled", False):
            return
        max_handles = int(cfg.get("max_handles", 0)) or None
        produced = 0
        for handle in handles:
            if not handle.endswith(self.SUFFIX) or len(handle) <= len(self.SUFFIX) + 1:
                continue
            stem = handle[: -len(self.SUFFIX)]
            variants: set[str] = set()
            for i, c in enumerate(stem):
                if sub := self._LEET.get(c):
                    variants.add(stem[:i] + sub + stem[i + 1 :])
            if "_" in stem:
                variants.add(stem.replace("_", ""))
            for suffix in self._DERIVED_STEM_SUFFIXES:
                variants.add(stem + suffix)
            for digit in self._DERIVED_DIGITS:
                variants.add(stem + digit)
            for prefix in self._DERIVED_PREFIXES:
                variants.add(prefix + stem)
            for stem_variant in sorted(variants):
                candidate = self._normalize(stem_variant + self.SUFFIX)
                if not candidate or candidate == handle or candidate in seen:
                    continue
                yield candidate
                produced += 1
                if max_handles is not None and produced >= max_handles:
                    logger.info("derived_max_handles_reached", max_handles=max_handles)
                    return

    def _brute_force(self) -> Iterable[str]:
        """Enumerate all valid handles by increasing total length.

        Handles are generated lazily so the full set is never materialised in
        memory. Length starts at ``min_total_length`` and increases to
        ``max_total_length``.
        """
        cfg = self.config.get("brute_force", {})
        if not cfg.get("enabled", False):
            return

        suffix = self.SUFFIX
        min_total = max(
            self.MIN_TOTAL_LENGTH, int(cfg.get("min_total_length", self.MIN_TOTAL_LENGTH))
        )
        max_total = min(
            self.MAX_TOTAL_LENGTH, int(cfg.get("max_total_length", self.MAX_TOTAL_LENGTH))
        )

        for total_len in range(min_total, max_total + 1):
            prefix_len = total_len - len(suffix)
            if prefix_len < 1:
                continue

            expected = len(_FIRST_CHARS) * (len(_REST_CHARS) ** (prefix_len - 1))
            logger.info(
                "brute_force_length_start",
                total_length=total_len,
                prefix_length=prefix_len,
                expected_handles=expected,
            )

            for first in _FIRST_CHARS:
                if prefix_len == 1:
                    yield f"{first}{suffix}"
                    continue

                prefix_start = first
                for rest_tuple in itertools.product(_REST_CHARS, repeat=prefix_len - 1):
                    yield f"{prefix_start}{''.join(rest_tuple)}{suffix}"

    @staticmethod
    def _normalize(handle: str) -> str:
        handle = handle.strip().lstrip("@").lower()
        if (
            len(handle) < HandleGenerator.MIN_TOTAL_LENGTH
            or len(handle) > HandleGenerator.MAX_TOTAL_LENGTH
        ):
            return ""
        if not handle.endswith(HandleGenerator.SUFFIX):
            return ""
        if not handle[0].isalpha():
            return ""
        if not all(c.isalnum() or c == "_" for c in handle):
            return ""
        return handle
