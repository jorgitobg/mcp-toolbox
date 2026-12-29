import json
import subprocess
import sys
from pathlib import Path

import pytest

from mcp_toolbox.adapters.fixture_corpus import DirectoryCorpus
from mcp_toolbox.application import search as search_module
from mcp_toolbox.application.search import BoeSearch, normalise

ROOT = Path(__file__).parent.parent


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("policias", "policia"),
        ("locales", "local"),
        ("plazas", "plaza"),
        ("resoluciones", "resolucion"),
        ("alcaldes", "alcalde"),
        ("jueces", "juez"),
        ("alcances", "alcance"),
        ("subalternas", "subalterno"),
        ("tecnica", "tecnico"),
        ("interventora", "interventores"),
    ],
)
def test_normalise_joins_plural_and_person_gender(a: str, b: str) -> None:
    assert normalise(a) == normalise(b)


@pytest.mark.parametrize(
    ("singular", "plural"),
    [
        ("mes", "meses"),
        ("interes", "intereses"),
        ("pais", "paises"),
        ("ingles", "ingleses"),
        ("vez", "veces"),
        ("voz", "voces"),
        ("luz", "luces"),
    ],
)
def test_normalise_joins_listed_exceptions(singular: str, plural: str) -> None:
    assert normalise(singular) == normalise(plural)


def test_normalise_does_not_merge_interes_with_inter() -> None:
    assert normalise("interes") != normalise("inter")


@pytest.mark.parametrize(("a", "b"), [("plaza", "plazo"), ("puesto", "puesta"), ("caso", "casa")])
def test_normalise_keeps_distinct_words_apart(a: str, b: str) -> None:
    assert normalise(a) != normalise(b)


@pytest.mark.parametrize(
    ("a", "b"),
    [("policía local", "policías locales"), ("plaza subalterno", "plazas subalternas")],
)
def test_search_matches_across_number_and_gender(a: str, b: str) -> None:
    engine = BoeSearch(DirectoryCorpus())
    first = engine.search(a)
    assert first and first == engine.search(b)


def test_corpus_is_tokenised_once(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = BoeSearch(DirectoryCorpus())
    seen: list[str] = []
    real = search_module.tokens

    def spy(text: str) -> list[str]:
        seen.append(text)
        return real(text)

    monkeypatch.setattr(search_module, "tokens", spy)
    assert engine.search("policía local")
    assert seen == ["policía local"]


def test_committed_quality_results_are_current() -> None:
    run = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "eval_search.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr


def test_queries_are_labelled_with_real_documents() -> None:
    data = json.loads((ROOT / "eval" / "queries.json").read_text(encoding="utf-8"))
    ids = {d.id for d in DirectoryCorpus().all_documents()}
    for split in ("dev", "heldout"):
        assert sum(not q["relevant"] for q in data[split]) >= 2
        assert all(set(q["relevant"]) <= ids for q in data[split])
