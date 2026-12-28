"""Opt-in live source, driven by recorded responses through an injected fetcher."""

import io
import json
import sys
from email.message import Message
from http.client import HTTPMessage, IncompleteRead
from pathlib import Path
from typing import Any, cast
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mcp_toolbox.adapters import live_boe
from mcp_toolbox.adapters.boe_xml import parse_boe
from mcp_toolbox.adapters.live_boe import MAX_BYTES, LiveBoeError, LiveBoeSource
from mcp_toolbox.server import build_server, live_enabled

FIXTURES = Path(__file__).parent / "fixtures"
LIVE_ID = "BOE-A-2026-23039"
RECORDED = (FIXTURES / f"live_{LIVE_ID}.xml").read_bytes()
NOT_FOUND = (FIXTURES / "live_not_found.xml").read_bytes()

DTD = (
    '<?xml version="1.0"?><!DOCTYPE documento [<!ENTITY a "aaaa">]>'
    "<documento><metadatos><identificador>BOE-A-2026-1</identificador>"
    "<titulo>&a;</titulo></metadatos></documento>"
)


@pytest.mark.parametrize(
    "payload",
    [DTD.encode(), DTD.encode("utf-16"), b"<!DOCTYPE documento><documento/>"],
    ids=["utf-8", "utf-16", "bare-doctype"],
)
def test_parser_rejects_dtd_and_entities(payload: bytes) -> None:
    with pytest.raises(ValueError, match="DTD"):
        parse_boe(payload)


class Recorder:
    def __init__(self, reply: bytes | Exception = RECORDED) -> None:
        self.reply = reply
        self.urls: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_fetches_by_id_from_the_fixed_url() -> None:
    fetch = Recorder()
    doc = LiveBoeSource(fetch).fetch_document(LIVE_ID)
    assert doc.id == LIVE_ID and "Cudillero" in doc.title and len(doc.paragraphs) == 4
    assert fetch.urls == [f"https://www.boe.es/diario_boe/xml.php?id={LIVE_ID}"]


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "BOE-A-2026-",
        "BOE-A-2026-123456",
        "BOE-B-2026-1",
        "boe-a-2026-1",
        "BOE-A-2026-1\n",
        "BOE-A-2026-1&x=1",
        "BOE-A-\u0662026-1",
        "https://example.org/BOE-A-2026-1",
    ],
)
def test_invalid_id_never_produces_a_request(bad: str) -> None:
    fetch = Recorder()
    with pytest.raises(LiveBoeError, match="invalid BOE id"):
        LiveBoeSource(fetch).fetch_document(bad)
    assert fetch.urls == []


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (NOT_FOUND, "not found"),
        (TimeoutError(), "timed out"),
        (URLError(TimeoutError()), "timed out"),
        (HTTPError("u", 404, "Not Found", Message(), None), "not found"),
        (HTTPError("u", 503, "Unavailable", Message(), None), "HTTP 503"),
        (HTTPError("u", 302, "Found", Message(), None), "redirect"),
        (URLError("no route"), "request failed"),
        (IncompleteRead(b""), "request failed"),
        (b"x" * (MAX_BYTES + 1), "too large"),
        (DTD.encode(), "DTD"),
        (b"<html>", "invalid XML"),
        (RECORDED.replace(b"2026-23039</id", b"2026-1</id"), "different document"),
    ],
)
def test_failures_are_clear_errors(reply: bytes | Exception, message: str) -> None:
    with pytest.raises(LiveBoeError, match=message):
        LiveBoeSource(Recorder(reply)).fetch_document(LIVE_ID)


def test_cache_is_bounded_and_failures_are_not_cached() -> None:
    fetch = Recorder(TimeoutError())
    source = LiveBoeSource(fetch, cache_size=1)
    with pytest.raises(LiveBoeError):
        source.fetch_document(LIVE_ID)
    fetch.reply = RECORDED
    source.fetch_document(LIVE_ID)
    source.fetch_document(LIVE_ID)
    assert len(fetch.urls) == 2
    other = "BOE-A-2026-1"
    fetch.reply = RECORDED.replace(b"2026-23039</id", b"2026-1</id")
    source.fetch_document(other)
    fetch.reply = RECORDED
    source.fetch_document(LIVE_ID)
    assert len(fetch.urls) == 4


class FakeResponse:
    def __init__(self, body: bytes) -> None:
        self.body = io.BytesIO(body)

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def read1(self, size: int) -> bytes:
        return self.body.read(min(size, 65536))


def test_https_get_uses_timeout_and_stops_at_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, float]] = []
    response = FakeResponse(b"x" * (MAX_BYTES * 2))

    def fake_open(url: str, timeout: float) -> FakeResponse:
        seen.append((url, timeout))
        return response

    monkeypatch.setattr(live_boe.OPENER, "open", fake_open)
    assert len(live_boe.https_get("https://www.boe.es/x")) == MAX_BYTES + 1
    assert seen == [("https://www.boe.es/x", live_boe.TIMEOUT_S)]
    assert response.body.tell() == MAX_BYTES + 1


def test_https_get_has_a_total_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter([0.0, live_boe.TIMEOUT_S + 1])
    monkeypatch.setattr(live_boe.time, "monotonic", lambda: next(clock))

    def slow_open(url: str, timeout: float) -> FakeResponse:
        return FakeResponse(b"slow")

    monkeypatch.setattr(live_boe.OPENER, "open", slow_open)
    with pytest.raises(TimeoutError):
        live_boe.https_get("https://www.boe.es/x")


@pytest.mark.parametrize("target", ["https://example.org/", "http://www.boe.es/", "/other"])
def test_no_redirect_is_followed(target: str) -> None:
    handler = live_boe.NoRedirect()
    assert any(isinstance(h, live_boe.NoRedirect) for h in vars(live_boe.OPENER)["handlers"])
    request = Request("https://www.boe.es/diario_boe/xml.php?id=BOE-A-2026-1")
    args = (request, io.BytesIO(), 302, "Found", HTTPMessage(), target)
    assert handler.redirect_request(*args) is None


async def test_offline_is_the_default() -> None:
    server = build_server()
    with pytest.raises(Exception, match="unknown document id"):
        await server.call_tool("get_boe_document", {"doc_id": LIVE_ID})


async def test_live_server_returns_a_non_bundled_document() -> None:
    fetch = Recorder()
    server = build_server(live=LiveBoeSource(fetch))
    _, raw = await server.call_tool("get_boe_document", {"doc_id": LIVE_ID})
    assert cast("dict[str, Any]", raw)["id"] == LIVE_ID
    body = list(await server.read_resource(f"boe://document/{LIVE_ID}"))
    assert json.loads(body[0].content)["id"] == LIVE_ID
    prompt = await server.get_prompt("summarise_boe_document", {"doc_id": LIVE_ID})
    assert "Cudillero" in prompt.messages[0].content.text  # type: ignore[union-attr]
    await server.call_tool("get_boe_document", {"doc_id": "BOE-A-2026-23041"})
    assert len(fetch.urls) == 1  # one cached fetch; bundled ids are never requested
    with pytest.raises(Exception, match="invalid BOE id"):
        await server.call_tool("get_boe_document", {"doc_id": "nope"})


@pytest.mark.parametrize(
    ("argv", "env", "enabled"),
    [
        ([], {}, False),
        (["--live"], {}, True),
        ([], {"MCP_TOOLBOX_LIVE_BOE": "1"}, True),
        ([], {"MCP_TOOLBOX_LIVE_BOE": "true"}, True),
        ([], {"MCP_TOOLBOX_LIVE_BOE": "0"}, False),
        ([], {"MCP_TOOLBOX_LIVE_BOE": ""}, False),
    ],
)
def test_live_needs_an_explicit_flag_or_env(
    argv: list[str], env: dict[str, str], enabled: bool
) -> None:
    assert live_enabled(argv, env) is enabled


async def test_live_flag_reaches_the_real_server_over_stdio() -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_toolbox", "--live"])
    async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
        await session.initialize()
        # An invalid id is refused before any request, so this stays offline.
        res = await session.call_tool("get_boe_document", {"doc_id": "nope"})
        assert res.isError and "invalid BOE id" in res.content[0].text  # type: ignore[union-attr]
