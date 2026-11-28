from io import BytesIO
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from sentinel.api import lists
from sentinel.api.lists import clean_entry, matching_samples, receive_upload, text_lines
from starlette.requests import Request


def upload_request(chunks, length=None):
    iterator = iter(chunks)

    async def receive():
        try:
            return {"type": "http.request", "body": next(iterator), "more_body": True}
        except StopIteration:
            return {"type": "http.request", "body": b"", "more_body": False}

    headers = [(b"content-length", str(length).encode())] if length is not None else []
    return Request({"type": "http", "headers": headers}, receive)


async def test_upload_enforces_strict_limit_with_or_without_content_length(monkeypatch):
    monkeypatch.setattr(lists, "MAX_UPLOAD_BYTES", 16)
    for length in (None, 16):
        with pytest.raises(HTTPException) as error:
            await receive_upload(upload_request([b"a" * 8, b"b" * 8], length), BytesIO())
        assert error.value.status_code == 413
    file = BytesIO()
    assert await receive_upload(upload_request([b"a" * 15]), file) == 15
    assert file.read() == b"a" * 15


async def test_upload_validates_utf8_across_chunks():
    file = BytesIO()
    await receive_upload(upload_request([b"caf\xc3", b"\xa9\n"]), file)
    assert list(text_lines(file)) == ["café\n"]
    for invalid in (b"abc\x00", b"\xff", b"\xc3", b""):
        with pytest.raises(HTTPException):
            await receive_upload(upload_request([invalid]), BytesIO())


def test_lines_and_entry_validation():
    assert list(text_lines(BytesIO(b"\xef\xbb\xbf@ExampleBot\r\n\nnextbot\n"))) == [
        "@ExampleBot\r\n",
        "nextbot\n",
    ]
    assert clean_entry("targets", "@ExampleBot\n") == "examplebot"
    assert not clean_entry("targets", "bad handle bot")
    assert not clean_entry("targets", "ünicodebot")
    assert clean_entry("keywords", " two words ") == "two words"
    assert not clean_entry("keywords", "...")
    assert not clean_entry("keywords", "bot")  # generic: would mark everything
    assert not clean_entry("keywords", "ab")
    assert clean_entry("sources", "example.com/dir") == "https://example.com/dir"
    assert clean_entry("sources", "https://a.io/x") == "https://a.io/x"
    assert not clean_entry("sources", "not a url")
    assert not clean_entry("sources", "javascript:alert(1)")
    assert list(text_lines(BytesIO(b"x" * 10000 + b"\nokaybot\n"))) == ["", "okaybot\n"]


async def test_only_provided_samples_mark_suspected():
    session = AsyncMock()
    result, empty = MagicMock(), MagicMock()
    result.scalars.return_value = ["sample", "different"]
    empty.scalars.return_value = []
    session.execute.side_effect = [result, empty]
    assert await matching_samples(session, ["Ｓ.a-m p_l e", "unrelated"]) == ["sample"]
    session.execute.side_effect = [empty]
    assert await matching_samples(session, ["anything"]) == []
