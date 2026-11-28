"""Fetch seed URLs and Brave search results; extract Telegram handles."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any

import aiohttp
import structlog

from sentinel.api.lists import iter_entries
from sentinel.pipeline.links import extract_handle_links

logger = structlog.get_logger()

BRAVE_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"


async def iter_web_handles(cfg: dict[str, Any], session_factory: Any) -> AsyncIterator[str]:
    """Yield handles found on seed URLs and via Brave keyword search."""
    timeout = aiohttp.ClientTimeout(total=float(cfg.get("timeout_seconds", 15)))
    max_per_source = int(cfg.get("max_per_source", 200))
    async with aiohttp.ClientSession(timeout=timeout) as http:
        async for url in iter_entries(session_factory, "sources"):
            try:
                async with http.get(url) as resp:
                    if resp.status != 200:
                        continue
                    text = await resp.text()
            except Exception as exc:
                logger.warning("web_source_fetch_failed", url=url, error=str(exc))
                continue
            found = extract_handle_links(text)
            logger.info("web_source_scanned", url=url, handles=len(found))
            for handle in list(found)[:max_per_source]:
                yield handle

        api_key = os.environ.get("BRAVE_API_KEY", "")
        if not api_key:
            logger.info("brave_skipped_no_api_key")
            return
        headers = {"X-Subscription-Token": api_key, "Accept": "application/json"}
        async for keyword in iter_entries(session_factory, "keywords"):
            try:
                async with http.get(
                    BRAVE_ENDPOINT,
                    params={"q": f"{keyword} telegram bot", "count": 10},
                    headers=headers,
                ) as resp:
                    if resp.status != 200:
                        continue
                    data = await resp.json()
            except Exception as exc:
                logger.warning("brave_search_failed", keyword=keyword, error=str(exc))
                continue
            results = (data.get("web") or {}).get("results") or []
            handles = set()
            for result in results:
                handles.update(
                    extract_handle_links(f"{result.get('url', '')} {result.get('description', '')}")
                )
            logger.info("brave_scanned", keyword=keyword, handles=len(handles))
            for handle in list(handles)[:max_per_source]:
                yield handle
