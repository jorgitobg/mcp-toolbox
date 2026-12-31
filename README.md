# mcp-toolbox

A small, tested [MCP](https://modelcontextprotocol.io) server that lets an AI client search and read official Spanish BOE documents. It is the start of a toolbox of narrow servers reusing the adapters of [open-tender-radar](https://github.com/jorgitobg/open-tender-radar) and [sovereign-rag](https://github.com/jorgitobg/sovereign-rag).

## Current status (v0.1)

One server, four read-only tools, five resources (three of them templates) and one prompt, stdio transport, built on the official Python SDK (`mcp>=1.12,<2`):

Every tool publishes a typed output schema and described parameters, and advertises `readOnlyHint` (`openWorldHint` is false except for `get_boe_document` with the live source on). `limit` is advertised as 1 to 20 and clamped.

- `search_boe(query, limit=5)`: ranked keyword search (accent-insensitive, title matches weigh 3x) with snippets and source URLs.
- `get_boe_document(doc_id)`: metadata and paragraphs of one document; unknown ids return an MCP tool error. With the [live source](#live-boe-source-opt-in) enabled it also fetches ids that are not bundled.
- `triage_tenders(verdict=None, query=None, limit=10)`: lists the recorded [open-tender-radar](https://github.com/jorgitobg/open-tender-radar) report (10 public TED/PLACSP tenders screened against a fictional profile on 2026-11-04) with GO / REVIEW / NO_GO and per-criterion evidence. Rule-based screening, not bid advice; evidence like "days left" is frozen at the recording date. Provenance in `src/mcp_toolbox/data/tenders/SOURCES.md`.
- `get_tender(tender_id)`: one recorded tender with its per-criterion evidence; accepts `412026` or `PLACSP:412026`; unknown ids (or a wrong source prefix) return an MCP tool error.

- Prompt `summarise_boe_document(doc_id, audience="a non-lawyer")`: a reusable template that embeds the numbered paragraphs of a bundled document and instructs the model to stay within the text and cite paragraph numbers. It only renders text; no model is called by the server. Unknown ids return an MCP error.

Data: 11 recorded BOE documents (BOE of 2026-11-03) bundled in the package. By default there is no network access; no keys or LLM are used, and tests never touch the network.

## Quickstart

Python 3.12+.

```bash
git clone https://github.com/jorgitobg/mcp-toolbox
cd mcp-toolbox
python -m venv .venv && . .venv/bin/activate
pip install -e .
mcp-toolbox-demo        # or: python -m mcp_toolbox.demo
```

Use it from an MCP client by launching `python -m mcp_toolbox` (or `mcp-toolbox`) over stdio.

### Configure a desktop MCP client

Most desktop clients read a JSON file with an `mcpServers` map (the file location depends on the client). Point `command` at the Python of the virtualenv where you ran `pip install -e .` (use an absolute path):

```json
{
  "mcpServers": {
    "mcp-toolbox": {
      "command": "/absolute/path/to/mcp-toolbox/.venv/bin/python",
      "args": ["-m", "mcp_toolbox"]
    }
  }
}
```

Besides the four tools, the server exposes read-only **resources** that a client can attach to a conversation without a tool call: `boe://index` (all bundled documents), `boe://document/{doc_id}` (one document, same payload as `get_boe_document`), `tenders://report` (the whole recorded tender report) and `tenders://report/{verdict}` (GO, REVIEW or NO_GO; same payload as `triage_tenders`) and `tenders://tender/{tender_id}` (one tender, same payload as `get_tender`). No subscriptions: the data are static snapshots. This snippet follows the common client convention and was not tested against a specific desktop client here; the server itself is exercised by the test-suite with the official Python MCP client over stdio.

Development: `pip install -e '.[dev]'`, then `ruff check . && ruff format --check . && pyright && pytest` (coverage gate 85%). `scripts/verify_wheel.py` checks the artifact rather than the checkout: CI builds the wheel, installs it into a clean virtualenv outside the repository and drives the installed `mcp-toolbox` console script over stdio, which fails if the bundled corpora did not make it into the package.

## Live BOE source (opt-in)

Off by default. Start the server with `--live`, or set `MCP_TOOLBOX_LIVE_BOE=1` (`true`/`yes`), and `get_boe_document`, `boe://document/{doc_id}` and `summarise_boe_document` can return a BOE disposition that is not bundled:

```bash
mcp-toolbox --live
```

- Only ids like `BOE-A-YYYY-NNNNN` (1 to 5 final digits), only from `https://www.boe.es/diario_boe/xml.php`. No redirects, 10 s timeout, 5 MB cap, XML with a DTD or entity declarations refused, last 32 documents cached in memory.
- One document per lookup: no search over live data, no crawling or bulk download. `search_boe` and `boe://index` cover the bundled corpus only.
- Fetched text is external content and reaches the model as it is (it can include names of people): treat it as data, not instructions.
- Checked against the real service with a few manual requests on 2026-12-29 ([ADR 0005](docs/adr/0005-opt-in-live-boe-source.md)); the format can change upstream.

**Reuse of BOE data.** Reuse is subject to the conditions of the [BOE legal notice](https://www.boe.es/informacion/aviso_legal/index.php): cite the Agencia Estatal Boletín Oficial del Estado as the source and do not distort the meaning of the information. Read the notice for the full terms, and apply data protection law to any personal data in a document.

## Demo output

The demo spawns the real server as a subprocess and talks to it with the official MCP client. Real output:

```text
tools: get_boe_document, get_tender, search_boe, triage_tenders
search_boe('plazas Subalterno Ayuntamiento'): 3 result(s)
  BOE-A-2026-23041 score=8 Resolución de 28 de octubre de 2026, del Ayuntamiento de Torrox (Málaga), referente a la c
  BOE-A-2026-23049 score=8 Resolución de 29 de octubre de 2026, del Ayuntamiento de Borriana/Burriana (Castellón/Cast
  BOE-A-2026-23045 score=7 Resolución de 29 de octubre de 2026, del Ayuntamiento de Tarragona, Instituto Municipal de
get_boe_document(BOE-A-2026-23041): 6 paragraphs, https://www.boe.es/diario_boe/xml.php?id=BOE-A-2026-23041
triage_tenders(verdict='GO'): 1 of 10 matched
  [GO] PLACSP:412026 Servicios de operación del Centro de Operaciones de Segurida
    cpv       pass    CPV 72222300 within profile
    deadline  pass    7 days left
    keywords  unknown no profile keyword in title
    value     pass    206,612 EUR within limits
```

## Layout

Hexagonal: `domain/` (models, `DocumentSource` and `DocumentFetcher` ports), `application/search.py`, `adapters/` (BOE XML parser, bundled corpus, live source), `server.py` (MCP wiring). See `docs/spec/0001-boe-search-server.md` and `docs/adr/`.

## Limitations

- Keyword counting only: no stemming, phrases or semantics.
- Search covers static snapshots only (11 BOE documents, one tender report); live access is limited to opt-in BOE lookup by id, there is no live TED or PLACSP access, and the tender report is a copy, not a live call into open-tender-radar.
- stdio only; no HTTP transport or auth.
- `mcp` 2.x is not supported; pinned below 2. Measured on 2.3.0 ([ADR 0004](docs/adr/0004-mcp-2x-compatibility-measured.md)): the suite (after renames and one adapted in-process test), demo and wheel pass, but error messages for unknown ids and invalid verdicts lose their reason text for clients. Earlier notes in [ADR 0003](docs/adr/0003-mcp-2x-migration-evaluation.md).

## Licence

Apache-2.0. BOE content is reused under the Agency's reuse licence (see `src/mcp_toolbox/data/SOURCES.md`).
