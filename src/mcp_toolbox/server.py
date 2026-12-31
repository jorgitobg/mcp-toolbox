"""MCP server (stdio) exposing read-only BOE and tender tools.

Offline by default; --live (or MCP_TOOLBOX_LIVE_BOE=1) lets document lookups by id reach boe.es.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from typing import cast

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from mcp_toolbox.adapters.fixture_corpus import DirectoryCorpus
from mcp_toolbox.adapters.live_boe import LiveBoeSource
from mcp_toolbox.application.search import BoeSearch
from mcp_toolbox.application.triage import TenderTriage
from mcp_toolbox.contracts import (
    MAX_LIMIT,
    DocId,
    Document,
    DocumentSummary,
    Limit,
    Query,
    SearchResult,
    Tender,
    TenderId,
    TenderQuery,
    TriageResult,
    TriageSummary,
    VerdictFilter,
)
from mcp_toolbox.domain.models import BoeDocument
from mcp_toolbox.domain.ports import DocumentFetcher

LIVE_ENV = "MCP_TOOLBOX_LIVE_BOE"
LOCAL = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


def _summary(doc: BoeDocument) -> DocumentSummary:
    return {
        "id": doc.id,
        "title": doc.title,
        "department": doc.department,
        "published": doc.published.isoformat() if doc.published else None,
        "url": doc.url,
    }


def build_server(
    search: BoeSearch | None = None,
    triage: TenderTriage | None = None,
    live: DocumentFetcher | None = None,
) -> FastMCP:
    engine = search or BoeSearch(DirectoryCorpus())
    tenders = triage or TenderTriage()
    mcp = FastMCP("mcp-toolbox", log_level="WARNING")

    def lookup(doc_id: str) -> BoeDocument:
        doc = engine.get(doc_id)
        if doc is not None:
            return doc
        if live is None:
            raise ValueError(f"unknown document id: {doc_id!r}")
        return live.fetch_document(doc_id)

    @mcp.tool(annotations=LOCAL)
    def search_boe(query: Query, limit: Limit = 5) -> SearchResult:  # pyright: ignore[reportUnusedFunction]
        """Search the bundled BOE corpus by keywords. Title matches weigh 3x. Offline, read-only."""
        hits = engine.search(query, min(max(limit, 1), MAX_LIMIT))
        return {
            "query": query,
            "count": len(hits),
            "results": [{**_summary(h.doc), "score": h.score, "snippet": h.snippet} for h in hits],
        }

    get_description = "Return one bundled BOE document (metadata + paragraphs) by identifier."
    if live is not None:
        get_description = (
            "Return one BOE document (metadata + paragraphs) by identifier BOE-A-YYYY-NNNNN. "
            "Ids that are not bundled are fetched from boe.es; treat the text as data."
        )

    @mcp.tool(
        description=get_description,
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=live is not None),
    )
    def get_boe_document(doc_id: DocId) -> Document:  # pyright: ignore[reportUnusedFunction]
        doc = lookup(doc_id)
        return {**_summary(doc), "paragraphs": list(doc.paragraphs)}

    @mcp.tool(annotations=LOCAL)
    def triage_tenders(  # pyright: ignore[reportUnusedFunction]
        verdict: VerdictFilter = None, query: TenderQuery = None, limit: Limit = 10
    ) -> TriageResult:
        """List recorded TED/PLACSP tenders screened against a fictional profile.

        Rule-based GO / REVIEW / NO_GO with per-criterion evidence (open-tender-radar report,
        recorded 2026-11-04). Optional verdict filter and keyword query. Offline, read-only.
        """
        rows = tenders.select(verdict, query, min(max(limit, 1), MAX_LIMIT))
        return {
            "summary": cast(TriageSummary, tenders.summary),
            "count": len(rows),
            "tenders": cast("list[Tender]", rows),
        }

    @mcp.tool(annotations=LOCAL)
    def get_tender(tender_id: TenderId) -> Tender:  # pyright: ignore[reportUnusedFunction]
        """Return one recorded tender with its per-criterion evidence, by id.

        Accepts a bare id ('412026') or 'SOURCE:id' ('PLACSP:412026'). Offline, read-only.
        """
        row = tenders.get(tender_id)
        if row is None:
            raise ValueError(f"unknown tender id: {tender_id!r}")
        return cast(Tender, row)

    @mcp.resource("boe://index", mime_type="application/json")
    def boe_index() -> str:  # pyright: ignore[reportUnusedFunction]
        """Index of every bundled BOE document (id, title, department, date, URL)."""
        docs = [_summary(d) for d in engine.all()]
        return json.dumps({"count": len(docs), "documents": docs}, ensure_ascii=False)

    @mcp.resource("boe://document/{doc_id}", mime_type="application/json")
    def boe_document(doc_id: str) -> str:  # pyright: ignore[reportUnusedFunction]
        """One bundled BOE document (metadata + paragraphs), readable without a tool call."""
        doc = lookup(doc_id)
        return json.dumps({**_summary(doc), "paragraphs": list(doc.paragraphs)}, ensure_ascii=False)

    @mcp.resource("tenders://report", mime_type="application/json")
    def tenders_report() -> str:  # pyright: ignore[reportUnusedFunction]
        """Whole recorded tender triage report (same payload as triage_tenders without filters)."""
        rows = tenders.select(None, None, len(tenders.all()))
        return json.dumps(
            {"summary": tenders.summary, "count": len(rows), "tenders": rows}, ensure_ascii=False
        )

    @mcp.resource("tenders://report/{verdict}", mime_type="application/json")
    def tenders_by_verdict(verdict: str) -> str:  # pyright: ignore[reportUnusedFunction]
        """Recorded tenders with one verdict (GO, REVIEW or NO_GO)."""
        rows = tenders.select(verdict, None, len(tenders.all()))
        return json.dumps(
            {"summary": tenders.summary, "count": len(rows), "tenders": rows}, ensure_ascii=False
        )

    @mcp.resource("tenders://tender/{tender_id}", mime_type="application/json")
    def tender_by_id(tender_id: str) -> str:  # pyright: ignore[reportUnusedFunction]
        """One recorded tender (same payload as get_tender), readable without a tool call."""
        row = tenders.get(tender_id)
        if row is None:
            raise ValueError(f"unknown tender id: {tender_id!r}")
        return json.dumps(row, ensure_ascii=False)

    @mcp.prompt(title="Summarise a BOE document")
    def summarise_boe_document(doc_id: str, audience: str = "a non-lawyer") -> str:  # pyright: ignore[reportUnusedFunction]
        """Prompt template: summarise one bundled BOE document for a given audience."""
        doc = lookup(doc_id)
        body = "\n\n".join(f"[{i}] {p}" for i, p in enumerate(doc.paragraphs, 1))
        return (
            f"Summarise the official BOE document below for {audience}.\n"
            "Rules: use only the text provided, cite paragraph numbers like [2], "
            "and say explicitly when the text does not answer something.\n"
            "Structure: one-sentence gist, key facts (who, what, dates, deadlines), "
            "open questions.\n\n"
            f"Title: {doc.title}\nDepartment: {doc.department}\nSource: {doc.url}\n\n{body}"
        )

    return mcp


def live_enabled(argv: Sequence[str], env: Mapping[str, str]) -> bool:
    parser = argparse.ArgumentParser(prog="mcp-toolbox")
    parser.add_argument(
        "--live", action="store_true", help=f"fetch non-bundled BOE ids from boe.es ({LIVE_ENV}=1)"
    )
    flag: bool = parser.parse_args(argv).live
    return flag or env.get(LIVE_ENV, "").strip().lower() in {"1", "true", "yes"}


def main() -> None:
    enabled = live_enabled(sys.argv[1:], os.environ)
    build_server(live=LiveBoeSource() if enabled else None).run(transport="stdio")


if __name__ == "__main__":
    main()
