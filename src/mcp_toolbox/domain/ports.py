"""Ports the application depends on."""

from __future__ import annotations

from typing import Protocol

from mcp_toolbox.domain.models import BoeDocument


class DocumentSource(Protocol):
    def all_documents(self) -> tuple[BoeDocument, ...]: ...


class DocumentFetcher(Protocol):
    def fetch_document(self, doc_id: str) -> BoeDocument:
        """Return one document by id, or raise ValueError with a reason."""
        ...
