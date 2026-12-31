"""Tool parameter and result types: what an MCP client sees in the published schemas.

Result models must list every key of the payload, because the structured result is built
from them and an unlisted key is dropped.
"""

from __future__ import annotations

from typing import Annotated, Literal, TypedDict

from pydantic import BeforeValidator, Field

MAX_LIMIT = 20

Verdict = Literal["GO", "REVIEW", "NO_GO"]


def _upper(value: object) -> object:
    return value.upper() if isinstance(value, str) else value


Query = Annotated[str, Field(description="Keywords, accent-insensitive.")]
# The bounds are advertised, not enforced: out-of-range values are clamped by the tool.
Limit = Annotated[
    int,
    Field(
        description=f"Maximum results, 1 to {MAX_LIMIT}; values outside are clamped.",
        json_schema_extra={"minimum": 1, "maximum": MAX_LIMIT},
    ),
]
DocId = Annotated[str, Field(description="BOE identifier, e.g. BOE-A-2026-23041.")]
VerdictFilter = Annotated[
    Verdict | None,
    BeforeValidator(_upper),
    Field(description="Only tenders with this verdict (any letter case)."),
]
TenderQuery = Annotated[
    str | None, Field(description="Words that must all appear in the title or buyer.")
]
TenderId = Annotated[str, Field(description="Tender id, bare ('412026') or 'SOURCE:id'.")]


class DocumentSummary(TypedDict):
    id: str
    title: str
    department: str
    published: str | None
    url: str


class Hit(DocumentSummary):
    score: int
    snippet: str


class SearchResult(TypedDict):
    query: str
    count: int
    results: list[Hit]


class Document(DocumentSummary):
    paragraphs: list[str]


class Criterion(TypedDict):
    outcome: Literal["pass", "fail", "unknown"]
    evidence: str


class Criteria(TypedDict):
    cpv: Criterion
    deadline: Criterion
    keywords: Criterion
    value: Criterion


class Tender(TypedDict):
    id: str
    source: str
    title: str
    buyer: str
    verdict: Verdict
    criteria: Criteria


class TriageSummary(TypedDict):
    parsed: int
    matched: int
    skipped: int
    verdicts: dict[str, int]


class TriageResult(TypedDict):
    summary: TriageSummary
    count: int
    tenders: list[Tender]
