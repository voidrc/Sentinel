import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from sentinel.pipeline.bus import MemoryBus, build_bus
from sentinel.pipeline.links import (
    extract_handle_links,
    extract_invite_links,
    extract_links_from_messages,
)
from sentinel.pipeline.stages import stage_produce
from sentinel.pipeline.supervisor import Supervisor
from sentinel.pipeline.topics import CANDIDATES, GROUP


async def test_memory_bus_pub_sub_ack():
    bus = MemoryBus()
    await bus.ensure_group("s", "g")
    mid = await bus.publish("s", {"a": "1"})
    entries = await bus.read_group("s", "g", "c1")
    assert entries == [(mid, {"a": "1"})]
    # after ack and cursor advance, nothing new
    await bus.ack("s", "g", mid)
    assert await bus.read_group("s", "g", "c1", block_ms=10) == []


async def test_memory_bus_two_consumers_split_work():
    bus = MemoryBus()
    await bus.ensure_group("s", "g")
    for i in range(10):
        await bus.publish("s", {"n": str(i)})
    a = await bus.read_group("s", "g", "c1", count=5, block_ms=10)
    b = await bus.read_group("s", "g", "c2", count=5, block_ms=10)
    ids_a = {m for m, _ in a}
    ids_b = {m for m, _ in b}
    assert len(a) == 5 and len(b) == 5
    assert ids_a.isdisjoint(ids_b)


async def test_memory_bus_blocks_until_publish():
    bus = MemoryBus()
    await bus.ensure_group("s", "g")

    async def pub():
        await asyncio.sleep(0.05)
        await bus.publish("s", {"x": "y"})

    task = asyncio.create_task(pub())
    entries = await bus.read_group("s", "g", "c1", block_ms=1000)
    await task
    assert entries and entries[0][1]["x"] == "y"


def test_build_bus_memory():
    bus = build_bus("memory")
    assert isinstance(bus, MemoryBus)


def test_build_bus_unknown():
    with pytest.raises(ValueError):
        build_bus("nope")


def test_bio_urls_preserve_exact_text():
    from sentinel.pipeline.links import extract_bio_urls

    assert extract_bio_urls(
        "https://Example.org/Path https://example.org/Path https://Example.org/Path/"
    ) == {"https://Example.org/Path", "https://example.org/Path", "https://Example.org/Path/"}
    assert extract_bio_urls(
        "Visit https://example.org/path. Then https://example.org/path?q=1"
    ) == {
        "https://example.org/path",
        "https://example.org/path?q=1",
    }


def test_extract_handle_links():
    text = "contact @dealerbot or visit t.me/ShopBot42 for the menu"
    handles = extract_handle_links(text)
    assert handles == {"dealerbot", "shopbot42"}


def test_extract_handle_links_skips_common():
    assert not extract_handle_links("t.me/share/url?x=1")


def test_extract_invite_links():
    assert extract_invite_links("join t.me/+AbC_d-12") == {"AbC_d-12"}
    assert extract_invite_links("t.me/joinchat/XYZ") == {"XYZ"}


def test_extract_links_from_messages_with_buttons():
    msgs = [
        {
            "text": "see t.me/friendbot",
            "reply_markup": {"rows": [[{"text": "Join", "url": "https://t.me/+INVH"}]]},
        }
    ]
    links = extract_links_from_messages(msgs)
    assert links["handles"] == {"friendbot"}
    assert links["invites"] == {"INVH"}


async def test_stage_produce(monkeypatch):
    from sentinel.discovery.generator import HandleGenerator

    async def entries(_factory, _kind):
        for handle in ("alphabot", "betabot"):
            yield handle

    monkeypatch.setattr("sentinel.api.lists.iter_entries", entries)
    bus = MemoryBus()
    gen = HandleGenerator(
        {
            "handle_list": {"enabled": True},
            "brute_force": {"enabled": False},
        },
        object(),
    )
    count = await stage_produce(bus, gen, stop=lambda: False)
    assert count == 2
    await bus.ensure_group(CANDIDATES, GROUP)
    entries = await bus.read_group(CANDIDATES, GROUP, "t", count=10, block_ms=10)
    handles = {f["handle"] for _, f in entries}
    assert handles == {"alphabot", "betabot"}


def _scalars(values):
    res = MagicMock()
    res.scalars.return_value = values
    return res


def _scalar_none():
    res = MagicMock()
    res.scalar_one_or_none.return_value = None
    return res


def _ctx(obj):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def cm():
        yield obj

    return cm()


async def _run_interact(bus, harvester, session, max_depth=3):
    from sentinel.pipeline.stages import stage_interact

    calls = iter([False, False, True])
    await stage_interact(
        bus,
        MagicMock(execute=AsyncMock(side_effect=RuntimeError("no history"))),
        harvester,
        lambda: _ctx(session),
        lambda: next(calls),
        max_depth=max_depth,
    )


async def test_snowball_dedupes_known_and_increments_depth():

    from sentinel.core.models import Interaction, InteractionType
    from sentinel.pipeline.topics import RESOLVED

    bus = MemoryBus()
    await bus.ensure_group(RESOLVED, GROUP)
    await bus.ensure_group(CANDIDATES, GROUP)
    await bus.publish(RESOLVED, {"handle": "shopbot", "depth": 1})

    harvester = MagicMock()
    harvester.harvest = AsyncMock(
        return_value=[
            Interaction(
                "i1",
                "shopbot",
                InteractionType.START,
                inbound_messages=[{"text": "see t.me/newhandlebot t.me/oldbot t.me/knownbot"}],
            )
        ]
    )
    session = AsyncMock()
    session.add = MagicMock()
    session.execute = AsyncMock(
        side_effect=[
            _scalars(["oldbot"]),  # Target.handle in_
            _scalars(["knownbot"]),  # Candidate.handle in_
            _scalar_none(),  # target lookup
            _scalars([]),  # keywords page empty
            _scalar_none(),  # mark_processed Target
            _scalar_none(),  # mark_processed Candidate
        ]
    )
    await _run_interact(bus, harvester, session)

    entries = await bus.read_group(CANDIDATES, GROUP, "t", count=10, block_ms=10)
    handles = {f["handle"]: f.get("depth") for _, f in entries}
    assert handles == {"newhandlebot": 2}


async def test_snowball_stops_at_max_depth():

    from sentinel.core.models import Interaction, InteractionType
    from sentinel.pipeline.topics import RESOLVED

    bus = MemoryBus()
    await bus.ensure_group(RESOLVED, GROUP)
    await bus.ensure_group(CANDIDATES, GROUP)
    await bus.publish(RESOLVED, {"handle": "shopbot", "depth": 3})

    harvester = MagicMock()
    harvester.harvest = AsyncMock(
        return_value=[
            Interaction(
                "i1",
                "shopbot",
                InteractionType.START,
                inbound_messages=[{"text": "see t.me/newhandlebot"}],
            )
        ]
    )
    session = AsyncMock()
    session.add = MagicMock()
    session.execute = AsyncMock(
        side_effect=[
            _scalar_none(),  # target lookup
            _scalars([]),  # keywords page empty
            _scalar_none(),  # mark_processed Target
            _scalar_none(),  # mark_processed Candidate
        ]
    )
    await _run_interact(bus, harvester, session, max_depth=3)
    assert await bus.read_group(CANDIDATES, GROUP, "t", count=10, block_ms=10) == []


async def test_supervisor_runs_and_stops():
    sup = Supervisor()
    ran = asyncio.Event()

    async def stage():
        while not sup.stop_requested():
            await asyncio.sleep(0.01)
        ran.set()

    sup.add_stage("s1", stage)
    task = asyncio.create_task(sup.run())
    await asyncio.sleep(0.05)
    sup.request_stop()
    status = await asyncio.wait_for(task, timeout=2)
    assert ran.is_set()
    assert status["stages"]["s1"]["running"] is False


async def test_supervisor_restarts_failed_stage():
    sup = Supervisor(max_restarts=2, restart_backoff_seconds=0.01)
    attempts = 0
    finished = asyncio.Event()

    async def flaky():
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ValueError("boom")
        finished.set()
        sup.request_stop()

    sup.add_stage("flaky", flaky)
    await asyncio.wait_for(sup.run(), timeout=5)
    assert attempts == 3
    assert sup.stages["flaky"].restarts == 2
    assert sup.stages["flaky"].last_error == "boom"
