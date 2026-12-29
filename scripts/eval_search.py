"""Search quality and latency: the frozen pre-index baseline against the current engine.

python scripts/eval_search.py          regenerate eval/results.json and eval/latency.json
python scripts/eval_search.py --check  fail if the committed quality numbers are stale
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from mcp_toolbox.adapters.fixture_corpus import DirectoryCorpus
from mcp_toolbox.application.search import TITLE_WEIGHT, BoeSearch, tokens
from mcp_toolbox.domain.models import BoeDocument

EVAL = Path(__file__).resolve().parent.parent / "eval"
COPIES = 100  # latency corpus: every bundled document repeated this many times
REPEATS = 2

Rank = Callable[[str], list[str]]


class Corpus:
    def __init__(self, docs: tuple[BoeDocument, ...]) -> None:
        self._docs = docs

    def all_documents(self) -> tuple[BoeDocument, ...]:
        return self._docs


def baseline(docs: tuple[BoeDocument, ...]) -> Rank:
    """The previous algorithm: exact tokens, whole corpus re-tokenised on every query."""

    def rank(query: str) -> list[str]:
        terms = set(tokens(query))
        hits: list[tuple[int, str]] = []
        for doc in docs:
            title = tokens(doc.title)
            body = tokens(" ".join(doc.paragraphs))
            score = sum(TITLE_WEIGHT * title.count(t) + body.count(t) for t in terms)
            if score:
                # The old engine also built a snippet per hit; keep that cost in the timing.
                next((p for p in doc.paragraphs if terms & set(tokens(p))), "")
                hits.append((-score, doc.id))
        return [doc_id for _, doc_id in sorted(hits)]

    return rank


def current(docs: tuple[BoeDocument, ...]) -> Rank:
    engine = BoeSearch(Corpus(docs))
    return lambda query: [h.doc.id for h in engine.search(query, len(docs))]


def quality(rank: Rank, queries: Sequence[dict[str, Any]]) -> dict[str, Any]:
    recalls: list[float] = []
    reciprocal: list[float] = []
    silent: list[bool] = []
    for item in queries:
        ranked, relevant = rank(item["query"]), set(item["relevant"])
        if not relevant:
            silent.append(not ranked)
            continue
        recalls.append(len(relevant & set(ranked[:3])) / len(relevant))
        reciprocal.append(next((1 / i for i, d in enumerate(ranked, 1) if d in relevant), 0.0))
    return {
        "answerable_queries": len(recalls),
        "recall_at_3": round(statistics.mean(recalls), 3),
        "mrr": round(statistics.mean(reciprocal), 3),
        "no_answer_queries": len(silent),
        "no_answer_returned_nothing": sum(silent),
    }


def latency(
    build: Callable[[tuple[BoeDocument, ...]], Rank],
    docs: tuple[BoeDocument, ...],
    queries: Sequence[str],
) -> dict[str, float]:
    start = time.perf_counter()
    rank = build(docs)
    built = time.perf_counter() - start
    times: list[float] = []
    for _ in range(REPEATS):
        for query in queries:
            start = time.perf_counter()
            rank(query)
            times.append(time.perf_counter() - start)
    return {
        "build_ms": round(built * 1000, 2),
        "query_median_ms": round(statistics.median(times) * 1000, 3),
        "query_p95_ms": round(statistics.quantiles(times, n=20)[-1] * 1000, 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check

    docs = DirectoryCorpus().all_documents()
    data = json.loads((EVAL / "queries.json").read_text(encoding="utf-8"))
    splits = ("dev", "heldout")
    results: dict[str, Any] = {"corpus_documents": len(docs)}
    for name, build in (("baseline", baseline), ("new", current)):
        rank = build(docs)
        results[name] = {s: quality(rank, data[s]) for s in splits}
    text = json.dumps(results, indent=2) + "\n"

    path = EVAL / "results.json"
    if check:
        if path.read_text(encoding="utf-8") != text:
            print("eval/results.json is stale; regenerated values:\n" + text)
            return 1
        return 0
    path.write_text(text, encoding="utf-8")
    print(text)

    big = tuple(replace(d, id=f"{d.id}-{i:03d}") for i in range(COPIES) for d in docs)
    queries = [q["query"] for s in splits for q in data[s]]
    timing = {
        "synthetic_documents": len(big),
        "queries": len(queries),
        "repeats": REPEATS,
        "python": platform.python_version(),
        "before": latency(baseline, big, queries),
        "after": latency(current, big, queries),
    }
    out = json.dumps(timing, indent=2) + "\n"
    (EVAL / "latency.json").write_text(out, encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
