"""Cheap, concurrent existence pre-filter for Telegram handles.

Uses the public ``https://t.me/{handle}`` endpoint to test whether a username is
taken before spending a real Telegram API call. The endpoint returns an HTML
page containing ``tgme_page_title`` when the username exists; otherwise the
title block is absent.

Supports proxy rotation and batched concurrent checks.
"""

from __future__ import annotations

import asyncio
import itertools
import random
import re
from collections.abc import AsyncIterator, Iterable
from pathlib import Path
from typing import Any

import aiohttp
import structlog

logger = structlog.get_logger()

_TITLE_RE = re.compile(
    r'<div\b[^>]*class=[\'"]tgme_page_title[^\'"]*[\'"][^>]*>(.*?)</div>',
    re.DOTALL,
)


class ExistencePrefilter:
    """Check whether Telegram usernames exist via the public web profile."""

    DEFAULT_ENDPOINT = "https://t.me/{handle}"
    DEFAULT_TIMEOUT_SECONDS = 10.0
    DEFAULT_MAX_CONCURRENT = 100
    DEFAULT_BATCH_SIZE = 200
    DEFAULT_RETRIES = 2

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.endpoint = self.config.get("endpoint", self.DEFAULT_ENDPOINT)
        self.timeout = aiohttp.ClientTimeout(
            total=float(
                self.config.get("timeout_seconds", self.DEFAULT_TIMEOUT_SECONDS)
            )
        )
        self.max_concurrent = int(
            self.config.get("max_concurrent_requests", self.DEFAULT_MAX_CONCURRENT)
        )
        self.batch_size = int(self.config.get("batch_size", self.DEFAULT_BATCH_SIZE))
        self.retries = int(self.config.get("retries", self.DEFAULT_RETRIES))
        self._session: aiohttp.ClientSession | None = None
        self._proxy_cycle: itertools.cycle[str] | None = None
        self._proxies: list[str] = self._load_proxies()
        if self._proxies:
            self._proxy_cycle = itertools.cycle(self._proxies)

    def _load_proxies(self) -> list[str]:
        """Load proxy URLs from config list or a file (one per line)."""
        proxies: list[str] = list(self.config.get("proxies", []))
        proxy_file = self.config.get("proxy_file")
        if proxy_file:
            path = Path(proxy_file)
            if path.exists():
                with open(path, encoding="utf-8") as f:
                    proxies.extend(line.strip() for line in f if line.strip())
            else:
                logger.warning("proxy_file_missing", path=str(path))
        if proxies:
            random.shuffle(proxies)
        return proxies

    async def check_stream(
        self, handles: AsyncIterator[str]
    ) -> AsyncIterator[tuple[str, bool]]:
        """Yield ``(handle, exists)`` tuples, checked concurrently."""
        if not self.config.get("enabled", False):
            async for handle in handles:
                yield handle, True
            return

        semaphore = asyncio.Semaphore(self.max_concurrent)
        batch: list[str] = []
        async for handle in handles:
            batch.append(handle)
            if len(batch) >= self.batch_size:
                for item in await self._check_batch(semaphore, batch):
                    yield item
                batch = []

        if batch:
            for item in await self._check_batch(semaphore, batch):
                yield item

    async def _check_batch(
        self, semaphore: asyncio.Semaphore, handles: list[str]
    ) -> Iterable[tuple[str, bool]]:
        """Check a batch of handles and return ``(handle, exists)`` tuples."""
        tasks = [
            asyncio.create_task(self._check_one(semaphore, handle))
            for handle in handles
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        checked: list[tuple[str, bool]] = []
        for handle, result in zip(handles, results, strict=True):
            if isinstance(result, BaseException):
                logger.warning(
                    "prefilter_batch_exception",
                    handle=handle,
                    error=str(result),
                )
                # Fail open on unexpected errors.
                checked.append((handle, True))
            else:
                checked.append((handle, bool(result)))
        return checked

    async def _check_one(
        self, semaphore: asyncio.Semaphore, handle: str
    ) -> bool:
        async with semaphore:
            return await self._check_with_retry(handle, self.retries)

    async def _check_with_retry(self, handle: str, retries_left: int) -> bool:
        proxy = self._next_proxy()
        try:
            return await self._request(handle, proxy)
        except Exception as exc:
            if retries_left > 0 and self._proxies:
                logger.debug(
                    "prefilter_retry",
                    handle=handle,
                    proxy=_redact_proxy(proxy),
                    error=str(exc),
                    retries_left=retries_left - 1,
                )
                return await self._check_with_retry(handle, retries_left - 1)
            logger.warning(
                "prefilter_request_failed",
                handle=handle,
                proxy=_redact_proxy(proxy),
                error=str(exc),
            )
            # Fail open: let the real Telegram API decide.
            return True

    async def _request(self, handle: str, proxy: str | None) -> bool:
        url = self.endpoint.format(handle=handle)
        session = await self._get_session()
        async with session.get(
            url, proxy=proxy, allow_redirects=True
        ) as response:
            text = await response.text()
            exists = self._parse_exists(text)
            logger.debug(
                "prefilter_checked",
                handle=handle,
                url=url,
                proxy=_redact_proxy(proxy),
                status=response.status,
                exists=exists,
            )
            return exists

    def _parse_exists(self, html: str) -> bool:
        match = _TITLE_RE.search(html)
        if not match:
            return False
        title = re.sub(r"<[^>]+>", "", match.group(1)).strip()
        return bool(title)

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(
                limit=self.max_concurrent,
                limit_per_host=self.max_concurrent,
                ttl_dns_cache=300,
            )
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                )
            }
            self._session = aiohttp.ClientSession(
                headers=headers,
                timeout=self.timeout,
                connector=connector,
            )
        return self._session

    def _next_proxy(self) -> str | None:
        if not self._proxy_cycle:
            return None
        return next(self._proxy_cycle)

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None


def _redact_proxy(proxy: str | None) -> str | None:
    """Return a proxy URL with credentials hidden for logging."""
    if proxy is None:
        return None
    if "@" not in proxy:
        return proxy
    scheme_rest = proxy.split("://", 1)
    if len(scheme_rest) != 2:
        return proxy
    scheme, rest = scheme_rest
    if "@" in rest:
        return f"{scheme}://***@***"
    return proxy
