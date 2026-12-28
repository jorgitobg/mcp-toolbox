# ADR 0005: Opt-in live BOE lookup by id

**Decision.** Add a `DocumentFetcher` port and a `LiveBoeSource` adapter that gets one disposition by id from `https://www.boe.es/diario_boe/xml.php`. It is off unless the server starts with `--live` or `MCP_TOOLBOX_LIVE_BOE=1`. Bundled documents are still answered locally. A separate port, because a remote source cannot implement `all_documents()`, which search depends on.

**Safety.**

- The model supplies an id, never a URL: fixed https host, `BOE-A-[0-9]{4}-[0-9]{1,5}` full match before any request.
- All redirects are refused, which covers cross-host ones.
- 10 s socket timeout plus a 10 s deadline on reading the body; 5 MB size cap.
- XML with a DTD or entity declaration is rejected by an expat pre-pass, so UTF-16 input is covered. The bundled corpus goes through the same parser.
- The returned identifier must match the requested one.
- LRU cache of 32 documents; failures are not cached.

**Manual verification.** On 2026-12-29 (Europe/Madrid) two manual GET requests were run with `curl` against the real endpoint:

| id | result |
| --- | --- |
| `BOE-A-2026-23039` | HTTP 200, `application/xml`, 2913 bytes, same structure as the bundled documents |
| `BOE-A-2026-99999` (does not exist) | HTTP 200, `text/html`, `<error><descripcion>…</descripcion></error>` |

So "not found" is detected from the `<error>` root, not only from a 404. The responses are stored in `tests/fixtures/` (the first one trimmed). Afterwards the Python fetcher was run once for each of the two ids: it parsed the first and reported the second as not found. All tests are offline and use a stubbed opener.

**Trade-offs.**

- The request blocks the server's event loop while it runs; acceptable for a single-client stdio server.
- The connect and TLS phases are bounded per socket operation, not by one overall deadline.
- Proxy environment variables are honoured (standard `urllib` behaviour).
- Fetched text is untrusted external content and may contain personal names.
- An upstream format change surfaces as a tool error.
