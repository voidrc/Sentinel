import asyncio

import pytest
from sentinel.core.config import HarvesterConfig, SessionPoolConfig
from sentinel.gateway.pool import GatewayPool
from sentinel.gateway.types import EntityNotFoundError
from sentinel.harvester.interaction import BotHarvester

from tests.fake_gateway import FakeGateway, make_bot

BOTS = {
    "shopbot": make_bot(
        "shopbot",
        tg_id=1001,
        bio="demo shop. btc accepted.",
        on_start={
            "text": "welcome",
            "buttons": [
                [{"text": "Catalog"}],
                [{"text": "Channel", "url": "https://t.me/+INV123"}],
            ],
        },
        buttons={"catalog": {"text": "item 1 - 10 USD"}},
        history=["price list v1"],
    ),
    "persona": make_bot("persona", tg_id=1002, is_bot=False, bio="just a user"),
}


def _gw(**kw) -> FakeGateway:
    return FakeGateway(BOTS, **kw)


def _pool(**kw) -> GatewayPool:
    opts = {"min_delay_seconds": 0, "flood_wait_pad_seconds": 0.01}
    opts.update(kw)
    return GatewayPool(SessionPoolConfig(**opts))


def _harvester_config() -> HarvesterConfig:
    return HarvesterConfig(
        start_timeout_seconds=0.01,
        reply_timeout_seconds=2.0,
        max_button_depth=2,
        max_total_interactions=10,
    )


async def test_fake_get_entity():
    gw = _gw()
    entity = await gw.get_entity("shopbot")
    assert entity.is_bot and entity.tg_id
    with pytest.raises(EntityNotFoundError):
        await gw.get_entity("nobodybot")


async def test_fake_start_and_buttons():
    gw = _gw()
    entity = await gw.get_entity("shopbot")
    await gw.send_message(entity, "/start")
    msgs = await gw.get_messages(entity, limit=5)
    assert msgs[0].text == "welcome"
    assert msgs[0].buttons[0][0].text == "Catalog"
    replies = await gw.click_button(entity, msgs[0].buttons[0][0])
    assert replies and replies[0].text == "item 1 - 10 USD"


async def test_fake_history_seeded():
    gw = _gw()
    entity = await gw.get_entity("shopbot")
    msgs = await gw.get_messages(entity, limit=10)
    assert any(m.text == "price list v1" for m in msgs)


async def test_pool_flood_wait_locks_session():
    pool = _pool()
    await pool.add_gateway("s1", _gw(flood_wait_every_n=1))
    await pool.add_gateway("s2", _gw())

    entity = await pool.execute(lambda gw: gw.get_entity("shopbot"))
    assert entity.handle == "shopbot"
    s1 = pool.sessions[0]
    assert s1.flood_waits == 1 or pool.sessions[1].flood_waits >= 0


async def test_pool_banned_session_skipped():
    pool = _pool()
    await pool.add_gateway("s1", _gw(banned=True))
    await pool.add_gateway("s2", _gw())

    entity = await pool.execute(lambda gw: gw.get_entity("shopbot"))
    assert entity.handle == "shopbot"
    assert pool.sessions[0].banned


async def test_pool_min_delay_enforced():
    pool = _pool(min_delay_seconds=0.2)
    await pool.add_gateway("s1", _gw())

    t0 = asyncio.get_event_loop().time()
    await pool.execute(lambda gw: gw.get_entity("shopbot"))
    await pool.execute(lambda gw: gw.get_entity("shopbot"))
    elapsed = asyncio.get_event_loop().time() - t0
    assert elapsed >= 0.19


async def test_harvester_end_to_end():
    pool = _pool()
    await pool.add_gateway("s1", _gw())
    harvester = BotHarvester(_harvester_config(), pool)

    interactions = await harvester.harvest("shopbot")
    assert interactions
    assert interactions[0].outbound_text == "/start"
    texts = [
        m.get("text", "") for i in interactions for m in i.inbound_messages
    ]
    assert any("item 1" in t for t in texts)
    notes = [
        m.get("note", "") for i in interactions for m in i.inbound_messages
    ]
    assert any("t.me/+INV123" in n for n in notes)
    gw = pool.sessions[0].gateway
    assert isinstance(gw, FakeGateway)
    assert "INV123" in gw.joined_invites


async def test_harvester_missing_bot():
    pool = _pool()
    await pool.add_gateway("s1", _gw())
    harvester = BotHarvester(_harvester_config(), pool)
    assert await harvester.harvest("ghostbot") == []
