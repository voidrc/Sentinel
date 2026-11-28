"""Unit tests for the t.me existence pre-filter."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sentinel.discovery.prefilter import ExistencePrefilter


@pytest.fixture
def mock_session():
    with patch("sentinel.discovery.prefilter.aiohttp.ClientSession") as MockSession:
        session_mock = AsyncMock()
        session_mock.closed = False

        response_mock = AsyncMock()
        response_mock.status = 200
        response_mock.__aenter__.return_value = response_mock
        response_mock.__aexit__.return_value = None

        # ``session.get`` is a normal method returning an async context manager.
        session_mock.get = MagicMock(return_value=response_mock)
        MockSession.return_value = session_mock

        yield session_mock, response_mock


async def _async_iter(handles):
    for h in handles:
        yield h


@pytest.mark.asyncio
async def test_prefilter_disabled_yields_all_handles() -> None:
    prefilter = ExistencePrefilter({"enabled": False})
    handles = ["abot", "bbot"]
    results = [(h, e) async for h, e in prefilter.check_stream(_async_iter(handles))]
    assert results == [("abot", True), ("bbot", True)]
    await prefilter.close()


@pytest.mark.asyncio
async def test_prefilter_check_stream_detects_existing_handle(mock_session) -> None:
    _session_mock, response_mock = mock_session
    response_mock.text.return_value = "<div class='tgme_page_title'>BotFather ✔</div>"

    prefilter = ExistencePrefilter({"enabled": True, "batch_size": 10})
    results = [
        (h, e)
        async for h, e in prefilter.check_stream(_async_iter(["botfather"]))
    ]
    assert results == [("botfather", True)]
    await prefilter.close()


@pytest.mark.asyncio
async def test_prefilter_check_stream_detects_nonexistent_handle(mock_session) -> None:
    _session_mock, response_mock = mock_session
    response_mock.text.return_value = "<html><body>If you have Telegram...</body></html>"

    prefilter = ExistencePrefilter({"enabled": True, "batch_size": 10})
    results = [
        (h, e)
        async for h, e in prefilter.check_stream(_async_iter(["doesnotexist12345"]))
    ]
    assert results == [("doesnotexist12345", False)]
    await prefilter.close()


@pytest.mark.asyncio
async def test_prefilter_fails_open_on_network_error(mock_session) -> None:
    session_mock, _response_mock = mock_session
    session_mock.get.side_effect = Exception("connection failed")

    prefilter = ExistencePrefilter({"enabled": True, "batch_size": 10})
    results = [
        (h, e) async for h, e in prefilter.check_stream(_async_iter(["whatever"]))
    ]
    assert results == [("whatever", True)]
    await prefilter.close()


@pytest.mark.asyncio
async def test_prefilter_loads_proxies_from_file(tmp_path) -> None:
    proxy_file = tmp_path / "proxies.txt"
    proxy_file.write_text("http://user:pass@proxy1:8080\nhttp://proxy2:8080\n")

    prefilter = ExistencePrefilter({"enabled": False, "proxy_file": str(proxy_file)})
    assert set(prefilter._proxies) == {
        "http://user:pass@proxy1:8080",
        "http://proxy2:8080",
    }
    await prefilter.close()
