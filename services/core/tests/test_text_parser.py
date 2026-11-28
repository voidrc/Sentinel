"""Unit tests for the text parser."""

import pytest
from sentinel.parser.text import TextParser


@pytest.fixture
def parser() -> TextParser:
    return TextParser()


def test_substance_detection(parser: TextParser) -> None:
    text = "We have quality coke, mdma, and xanax in stock."
    result = parser.parse(text)
    assert any(k == "coke" for k, _ in result.substance_keywords)
    assert any(k == "mdma" for k, _ in result.substance_keywords)
    assert any(k == "xanax" for k, _ in result.substance_keywords)


def test_wallet_extraction(parser: TextParser) -> None:
    text = (
        "Send BTC to 1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa or XMR to "
        "44AFFq5kSiGBoZ4NMDwYtN18obc8AemS33DBLWs3H7otX4sZgbDABTXbA7oScwFLdb7Jzw4PLK6muzFbwP8Z9f8K8xPdLJ"
    )
    result = parser.parse(text)
    assert any(e.entity_type == "wallet_btc" for e in result.entities)
    assert any(e.entity_type == "wallet_xmr" for e in result.entities)


def test_currency_and_weight(parser: TextParser) -> None:
    text = "1g is $50, 10mg sample is 5 USD"
    result = parser.parse(text)
    assert len(result.currency_amounts) == 2
    assert len(result.weights) == 2
