import pytest

from mcp_toolbox.adapters.boe_xml import parse_boe
from mcp_toolbox.adapters.live_boe import LiveBoeError, LiveBoeSource

HEAD = (
    b"<documento><metadatos><identificador>BOE-A-2026-1</identificador>"
    b"<titulo>T</titulo></metadatos>"
)


def test_text_in_blockquotes_tables_and_lists_is_kept_in_order() -> None:
    body = (
        b"<texto><p>Uno <em>bis</em>.</p>"
        b"<blockquote><p>Cita.</p>suelto<p>Otra.</p></blockquote>"
        b"<table><tbody><tr><td>A</td><td>B</td></tr><tr><td><p>C</p></td></tr></tbody></table>"
        b"<dl><dt>t</dt><dd>d</dd></dl><p>Fin.</p></texto></documento>"
    )
    assert parse_boe(HEAD + body).paragraphs == (
        "Uno bis.",
        "Cita.",
        "suelto",
        "Otra.",
        "A B",
        "C",
        "t",
        "d",
        "Fin.",
    )


def test_live_response_without_text_is_an_error() -> None:
    source = LiveBoeSource(fetch=lambda _url: HEAD + b"<texto/></documento>")
    with pytest.raises(LiveBoeError, match="no text"):
        source.fetch_document("BOE-A-2026-1")


def test_malformed_redirect_target_is_a_tool_error() -> None:
    def fetch(_url: str) -> bytes:
        raise ValueError("Invalid IPv6 URL")

    with pytest.raises(LiveBoeError, match="request failed"):
        LiveBoeSource(fetch=fetch).fetch_document("BOE-A-2026-1")
