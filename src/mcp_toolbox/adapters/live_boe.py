"""Opt-in live source: one BOE disposition by id from the official XML endpoint."""

from __future__ import annotations

import re
import time
from collections import OrderedDict
from collections.abc import Callable
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, build_opener

from mcp_toolbox.adapters.boe_xml import URL, parse_boe, parse_xml
from mcp_toolbox.domain.models import BoeDocument

MAX_BYTES = 5_000_000
TIMEOUT_S = 10.0
CACHE_SIZE = 32
_ID = re.compile(r"BOE-A-[0-9]{4}-[0-9]{1,5}")

# Takes a URL, returns at most MAX_BYTES + 1 bytes of the response body.
Fetcher = Callable[[str], bytes]


class LiveBoeError(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None  # urllib then raises HTTPError with the 3xx code


OPENER = build_opener(NoRedirect)


def https_get(url: str) -> bytes:
    """Default fetcher. The deadline also covers a server that trickles the body."""
    deadline = time.monotonic() + TIMEOUT_S
    body = bytearray()
    with OPENER.open(url, timeout=TIMEOUT_S) as response:
        while len(body) <= MAX_BYTES:
            if time.monotonic() > deadline:
                raise TimeoutError
            chunk = response.read1(MAX_BYTES + 1 - len(body))
            if not chunk:
                break
            body += chunk
    return bytes(body)


class LiveBoeSource:
    def __init__(self, fetch: Fetcher = https_get, cache_size: int = CACHE_SIZE) -> None:
        self._fetch = fetch
        self._cache_size = cache_size
        self._cache: OrderedDict[str, BoeDocument] = OrderedDict()

    def fetch_document(self, doc_id: str) -> BoeDocument:
        if not _ID.fullmatch(doc_id):
            raise LiveBoeError(f"invalid BOE id (expected BOE-A-YYYY-NNNNN): {doc_id!r}")
        if doc_id in self._cache:
            self._cache.move_to_end(doc_id)
            return self._cache[doc_id]
        doc = self._download(doc_id)
        self._cache[doc_id] = doc
        if len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return doc

    def _download(self, doc_id: str) -> BoeDocument:
        try:
            payload = self._fetch(URL.format(id=doc_id))
        except HTTPError as exc:
            if exc.code == 404:
                raise LiveBoeError(f"document not found in BOE: {doc_id}") from exc
            if 300 <= exc.code < 400:
                raise LiveBoeError(f"BOE answered with a redirect ({exc.code}); refused") from exc
            raise LiveBoeError(f"BOE answered HTTP {exc.code}") from exc
        except (OSError, HTTPException) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            if isinstance(reason, TimeoutError):
                raise LiveBoeError("BOE request timed out") from exc
            raise LiveBoeError(f"BOE request failed: {reason}") from exc
        except ValueError as exc:  # e.g. a malformed redirect target
            raise LiveBoeError(f"BOE request failed: {exc}") from exc
        if len(payload) > MAX_BYTES:
            raise LiveBoeError(f"BOE response too large (over {MAX_BYTES} bytes)")
        try:
            # A missing id is answered with HTTP 200 and an <error> document.
            if parse_xml(payload).tag == "error":
                raise LiveBoeError(f"document not found in BOE: {doc_id}")
            doc = parse_boe(payload)
        except LiveBoeError:
            raise
        except ValueError as exc:
            raise LiveBoeError(f"unusable BOE response: {exc}") from exc
        if doc.id != doc_id:
            raise LiveBoeError(f"BOE returned a different document than {doc_id}")
        if not doc.paragraphs:
            raise LiveBoeError(f"unusable BOE response: no text in {doc_id}")
        return doc
