"""Parser for BOE disposition XML (https://www.boe.es/diario_boe/xml.php?id=...)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import xml.parsers.expat
from datetime import date

from mcp_toolbox.domain.models import BoeDocument

URL = "https://www.boe.es/diario_boe/xml.php?id={id}"


def _clean(text: str) -> str:
    return " ".join(text.replace("\u00a0", " ").split())


def _text(root: ET.Element, path: str) -> str:
    el = root.find(path)
    return _clean("".join(el.itertext())) if el is not None else ""


def _reject_dtd(*_: object) -> None:
    raise ValueError("XML with a DTD or entity declaration is not accepted")


def parse_xml(payload: bytes) -> ET.Element:
    """Parse XML, refusing DTDs. Expat does the check, so any encoding is covered."""
    guard = xml.parsers.expat.ParserCreate()
    guard.StartDoctypeDeclHandler = _reject_dtd
    guard.EntityDeclHandler = _reject_dtd
    try:
        guard.Parse(payload, True)
        return ET.fromstring(payload)
    except (ET.ParseError, xml.parsers.expat.ExpatError, LookupError) as exc:
        raise ValueError(f"invalid XML: {exc}") from exc


def parse_boe(payload: bytes) -> BoeDocument:
    root = parse_xml(payload)
    doc_id = _text(root, "metadatos/identificador")
    title = _text(root, "metadatos/titulo")
    if not doc_id or not title:
        raise ValueError("missing identificador or titulo")
    raw = _text(root, "metadatos/fecha_publicacion")
    try:
        published = date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
    except ValueError:
        published = None
    paragraphs = tuple(t for p in root.findall("texto/p") if (t := _clean("".join(p.itertext()))))
    return BoeDocument(
        id=doc_id,
        title=title,
        department=_text(root, "metadatos/departamento"),
        published=published,
        url=URL.format(id=doc_id),
        paragraphs=paragraphs,
    )
