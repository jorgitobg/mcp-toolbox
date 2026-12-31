"""The published tool contracts: typed schemas, hints, and unchanged payloads."""

import json
import sys
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mcp_toolbox.application.triage import TenderTriage
from mcp_toolbox.domain.models import BoeDocument
from mcp_toolbox.server import build_server

TOOLS = {"search_boe", "get_boe_document", "triage_tenders", "get_tender"}


async def test_contracts_over_stdio_and_payloads_match_for_every_record() -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_toolbox"])
    async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
        await session.initialize()
        tools = {t.name: t for t in (await session.list_tools()).tools}
        assert set(tools) == TOOLS
        for tool in tools.values():
            assert tool.annotations is not None, tool.name
            assert tool.annotations.readOnlyHint is True
            assert tool.annotations.openWorldHint is False
            assert tool.outputSchema and tool.outputSchema["properties"], tool.name
            for name, prop in tool.inputSchema["properties"].items():
                assert prop.get("description"), f"{tool.name}.{name}"

        triage_in = tools["triage_tenders"].inputSchema["properties"]
        assert triage_in["verdict"]["enum"] == ["GO", "REVIEW", "NO_GO", None]
        for name in ("search_boe", "triage_tenders"):
            limit = tools[name].inputSchema["properties"]["limit"]
            assert (limit["minimum"], limit["maximum"]) == (1, 20)

        async def check(name: str, args: dict[str, Any]) -> Any:
            res = await session.call_tool(name, args)
            assert not res.isError, res.content
            text = json.loads(res.content[0].text)  # type: ignore[union-attr]
            # A key missing from the output model would be dropped here silently.
            assert res.structuredContent == text
            return text

        index = await session.read_resource("boe://index")  # type: ignore[arg-type]
        documents = json.loads(index.contents[0].text)["documents"]  # type: ignore[union-attr]
        assert len(documents) == 11
        for doc in documents:
            got = await check("get_boe_document", {"doc_id": doc["id"]})
            assert set(got) == {*doc, "paragraphs"}
        hits = await check("search_boe", {"query": "resolución", "limit": 9999})
        assert hits["count"] > 0

        for row in TenderTriage().all():
            assert await check("get_tender", {"tender_id": row["id"]}) == row
        everything = await check("triage_tenders", {"limit": 9999})
        assert everything["tenders"] == list(TenderTriage().all())
        bad = await session.call_tool("triage_tenders", {"verdict": "maybe"})
        assert bad.isError
        assert "pydantic" not in bad.content[0].text  # type: ignore[union-attr]
        assert "verdict must be one of GO, REVIEW, NO_GO" in bad.content[0].text  # type: ignore[union-attr]
        lower = await check("triage_tenders", {"verdict": "go", "limit": 0})
        assert lower["count"] == 1


class _Live:
    def fetch_document(self, doc_id: str) -> BoeDocument:
        raise ValueError(doc_id)


async def test_only_the_live_lookup_tool_is_open_world() -> None:
    tools = await build_server(live=_Live()).list_tools()
    hints = {t.name: t.annotations.openWorldHint for t in tools if t.annotations}
    assert hints == {**dict.fromkeys(TOOLS, False), "get_boe_document": True}
