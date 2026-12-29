"""Keyword search over BOE documents: accent- and number-insensitive term counting, no ML."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from mcp_toolbox.domain.models import BoeDocument, SearchHit
from mcp_toolbox.domain.ports import DocumentSource

_TOKEN = re.compile(r"[a-z0-9]{3,}")
_STOP_WORDS = (
    "los",
    "las",
    "del",
    "que",
    "con",
    "por",
    "una",
    "para",
    "como",
    "más",
    "sus",
    "este",
    "esta",
    "son",
    "han",
)
TITLE_WEIGHT = 3
SNIPPET_LEN = 240


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


# Folded once at import so accented entries ("más") match the folded tokens.
_STOP = frozenset(fold(w) for w in _STOP_WORDS)


def tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(fold(text)) if t not in _STOP]


# Gender is only folded for these person nouns/adjectives. A blanket -a/-o rule would
# merge unrelated words (plaza/plazo, puesto/puesta).
_GENDERED = (
    "administrativ",
    "funcionari",
    "interesad",
    "psicolog",
    "secretari",
    "subaltern",
    "tecnic",
    "tesorer",
)
_GENDER = {stem + "a": stem + "o" for stem in _GENDERED} | {"interventora": "interventor"}


# Words the suffix rules below get wrong: singulars ending in -s, and short -z nouns.
_EXCEPTIONS = {
    form: singular
    for singular, plural in (
        ("ingles", "ingleses"),
        ("interes", "intereses"),
        ("luz", "luces"),
        ("mes", "meses"),
        ("pais", "paises"),
        ("vez", "veces"),
        ("voz", "voces"),
    )
    for form in (singular, plural)
}


def normalise(token: str) -> str:
    """Matching key for a folded token. Not a real word.

    Singular and plural share it for regular plurals (-s, or -es after d, j, l, n, r, y, z)
    and for the words in ``_EXCEPTIONS``; other irregular forms may not.
    """
    if token in _EXCEPTIONS:
        return _EXCEPTIONS[token]
    if len(token) > 3 and token.endswith("s"):
        token = token[:-1]
    # "locales" -> "locale" -> "local"; the singular "alcalde" is cut the same way.
    if len(token) > 3 and token.endswith("e") and token[-2] in "cdjlnry":
        token = token[:-1]
    # "juez" / "jueces" -> "juez"
    if len(token) > 3 and token.endswith("c"):
        token = token[:-1] + "z"
    return _GENDER.get(token, token)


def _keys(text: str) -> list[str]:
    return [normalise(t) for t in tokens(text)]


@dataclass(frozen=True, slots=True)
class _Indexed:
    doc: BoeDocument
    weights: Counter[str]
    paragraph_keys: tuple[frozenset[str], ...]


def _index(doc: BoeDocument) -> _Indexed:
    paragraphs = [_keys(p) for p in doc.paragraphs]
    weights = Counter(k for keys in paragraphs for k in keys)
    for key in _keys(doc.title):
        weights[key] += TITLE_WEIGHT
    return _Indexed(doc, weights, tuple(frozenset(keys) for keys in paragraphs))


def _snippet(entry: _Indexed, terms: set[str]) -> str:
    doc = entry.doc
    for para, keys in zip(doc.paragraphs, entry.paragraph_keys, strict=True):
        if terms & keys:
            return para[:SNIPPET_LEN]
    return (doc.paragraphs[0] if doc.paragraphs else doc.title)[:SNIPPET_LEN]


class BoeSearch:
    def __init__(self, source: DocumentSource) -> None:
        self._docs = source.all_documents()
        self._index = tuple(_index(d) for d in self._docs)

    def search(self, query: str, limit: int = 5) -> list[SearchHit]:
        terms = set(_keys(query))
        if not terms or limit < 1:
            return []
        hits: list[SearchHit] = []
        for entry in self._index:
            score = sum(entry.weights[t] for t in terms)
            if score:
                hits.append(SearchHit(entry.doc, score, _snippet(entry, terms)))
        hits.sort(key=lambda h: (-h.score, h.doc.id))
        return hits[:limit]

    def get(self, doc_id: str) -> BoeDocument | None:
        return next((d for d in self._docs if d.id == doc_id), None)

    def all(self) -> tuple[BoeDocument, ...]:
        """Every bundled document, ordered by id."""
        return tuple(sorted(self._docs, key=lambda d: d.id))
