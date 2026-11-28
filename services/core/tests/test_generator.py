"""Unit tests for the handle generator."""

from collections.abc import AsyncIterator

import pytest
from sentinel.discovery.generator import HandleGenerator


def mock_targets(monkeypatch: pytest.MonkeyPatch, entries: list[str]) -> None:
    async def entries_iter(_factory: object, _kind: str) -> AsyncIterator[str]:
        for entry in entries:
            yield entry

    monkeypatch.setattr("sentinel.api.lists.iter_entries", entries_iter)


@pytest.mark.asyncio
async def test_handle_list_import(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_targets(monkeypatch, ["TestBot", "@bad_chars!bot", "valid_bot"])
    generator = HandleGenerator({"handle_list": {"enabled": True}}, object())
    handles = [h async for h in generator.generate()]
    assert handles == ["testbot", "valid_bot"]


@pytest.mark.asyncio
async def test_handle_list_disabled_yields_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_targets(monkeypatch, ["testbot"])
    generator = HandleGenerator({"handle_list": {"enabled": False}}, object())
    assert [h async for h in generator.generate()] == []


@pytest.mark.asyncio
async def test_generator_respects_telegram_username_rules() -> None:
    invalid_inputs = [
        "123bot",
        "_abcbot",
        "abc-bot",
        "ab BOT",
        "short",
        "a" * 30 + "bot",
    ]
    for raw in invalid_inputs:
        assert HandleGenerator._normalize(raw) == ""

    valid_inputs = [
        "abbot",
        "a_1_bot",
        "myshopbot",
        "z" + "a" * 27 + "bot",
    ]
    for raw in valid_inputs:
        assert HandleGenerator._normalize(raw) == raw.lower()


@pytest.mark.asyncio
async def test_disabled_generator_returns_nothing() -> None:
    config = {"handle_list": {"enabled": False}}
    generator = HandleGenerator(config)
    handles = [h async for h in generator.generate()]
    assert handles == []


@pytest.mark.asyncio
async def test_brute_force_generates_handles_by_length() -> None:
    # Total length 5 => prefix length 2 => 26 * 37 handles.
    config = {"brute_force": {"enabled": True, "min_total_length": 5, "max_total_length": 5}}
    generator = HandleGenerator(config)
    handles = [h async for h in generator.generate()]
    assert len(handles) == 26 * 37
    for handle in handles:
        assert HandleGenerator._normalize(handle) == handle
        assert len(handle) == 5
        assert handle.endswith("bot")


@pytest.mark.asyncio
async def test_brute_force_length_order() -> None:
    config = {"brute_force": {"enabled": True, "min_total_length": 5, "max_total_length": 6}}
    generator = HandleGenerator(config)
    handles = [h async for h in generator.generate()]
    assert len(handles) == (26 * 37) + (26 * 37 * 37)
    # All length-5 handles come before any length-6 handle.
    seen_six = False
    for handle in handles:
        if len(handle) == 6:
            seen_six = True
        elif seen_six:
            raise AssertionError("length order violated")


@pytest.mark.asyncio
async def test_derived_generates_variants_after_handle_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_targets(monkeypatch, ["myshopbot", "notbotfree"])
    config = {
        "handle_list": {"enabled": True},
        "derived": {"enabled": True, "max_handles": 0},
    }
    handles = [h async for h in HandleGenerator(config, object()).generate()]
    assert handles[0] == "myshopbot"
    derived = handles[1:]
    assert "mysh0pbot" in derived  # leet
    assert "myshop1bot" in derived  # digit
    assert "themyshopbot" in derived  # prefix
    assert "myshop_storebot" in derived  # stem suffix
    assert "notbotfreebot" not in derived  # source doesn't end in 'bot'
    assert all(HandleGenerator._normalize(h) for h in derived)


@pytest.mark.asyncio
async def test_derived_dedup_and_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_targets(monkeypatch, ["myshopbot", "myshop1bot"])
    config = {
        "handle_list": {"enabled": True},
        "derived": {"enabled": True, "max_handles": 5},
    }
    handles = [h async for h in HandleGenerator(config, object()).generate()]
    assert len(handles) == len(set(handles)) == 7


@pytest.mark.asyncio
async def test_derived_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_targets(monkeypatch, ["myshopbot"])
    config = {"handle_list": {"enabled": True}}
    handles = [h async for h in HandleGenerator(config, object()).generate()]
    assert handles == ["myshopbot"]


@pytest.mark.asyncio
async def test_derived_runs_only_in_both_mode() -> None:
    from sentinel.core.config import SentinelConfig
    from sentinel.pipeline.control import SearchController

    controller = SearchController(SentinelConfig())
    await controller.set_mode("both")
    assert controller._config_for_mode().discovery.generators["derived"]["enabled"] is True
    await controller.set_mode("list")
    assert controller._config_for_mode().discovery.generators["derived"]["enabled"] is False


@pytest.mark.asyncio
async def test_brute_force_respects_min_max_total_length() -> None:
    config = {"brute_force": {"enabled": True, "min_total_length": 6, "max_total_length": 6}}
    generator = HandleGenerator(config)
    handles = [h async for h in generator.generate()]
    assert all(len(h) == 6 for h in handles)
    assert len(handles) == 26 * 37 * 37
