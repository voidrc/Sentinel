from sentinel.scoring.dictionaries import keyword_matches
from sentinel.scoring.extractors import extract_artifacts, luhn_ok
from sentinel.storage.database import ArtifactKind


def test_sample_keywords_normalize_case_unicode_and_separators():
    assert keyword_matches("Ｓ.Ａ.Ｍ.Ｐ.Ｌ.Ｅ", "sample")
    assert keyword_matches("prefixS a-m_p.l.eSuffix", "Sample")
    assert keyword_matches("STRASSE", "Straße")
    assert not keyword_matches("ordinary text", "sample")
    assert not keyword_matches("anything", "... ")
    assert not keyword_matches("samp1e", "sample")


def test_short_and_generic_keywords_never_match():
    # "bot" as a keyword would mark every bot suspected — it's blocked.
    assert not keyword_matches("shopbot sells goods", "bot")
    assert not keyword_matches("anything", "us")
    assert not keyword_matches("anything", "1")
    assert keyword_matches("shopbot sells usdt", "usdt")


def test_extract_wallets():
    text = "pay to 1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa or 0x" + "a1" * 20
    specs = extract_artifacts(text)
    kinds = {s.kind for s in specs}
    assert ArtifactKind.WALLET in kinds
    assert ArtifactKind.PHONE not in kinds


def test_extract_card_luhn():
    assert luhn_ok("4111111111111111")
    specs = extract_artifacts("card 4111 1111 1111 1111")
    cards = [s for s in specs if s.kind == ArtifactKind.CARD]
    assert cards and cards[0].validated


def test_extract_handles_and_invites():
    specs = extract_artifacts("message @dealerbot via t.me/+ABCDEF")
    kinds = {s.kind for s in specs}
    assert ArtifactKind.HANDLE in kinds
    assert ArtifactKind.INVITE in kinds
