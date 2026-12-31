"""Measures the search on fixed questions, and fails when the hybrid got worse.

uv run evals/retrieval.py
"""

import json
import sys
from pathlib import Path

from shop import Shopper

QUESTIONS = json.loads((Path(__file__).parent / "retrieval.json").read_text())
LIMIT = 5
MIN_RECALL = 0.95
MIN_MRR = 0.90


def rank(shopper: Shopper, mode: str, question: str, expected: list[str]) -> int | None:
    """The position of the first right result, or None when it isn't in the top 5."""
    params = {"query": question, "mode": mode, "limit": LIMIT}
    results = shopper.call("GET", "/search", params=params)
    titles = [result["title"].removeprefix("Review of ") for result in results]
    return next((n for n, title in enumerate(titles, 1) if title in expected), None)


def main() -> None:
    shopper = Shopper()
    print(f"{len(QUESTIONS)} questions\n\nmode      recall@1  recall@{LIMIT}  MRR")
    recall = mrr = 0.0
    missed: list[str] = []
    for mode in ("words", "meaning", "hybrid"):
        ranks = [rank(shopper, mode, q["question"], q["expected"]) for q in QUESTIONS]
        found = [position for position in ranks if position]
        recall = len(found) / len(ranks)
        mrr = sum(1 / position for position in found) / len(ranks)
        first = ranks.count(1) / len(ranks)
        missed = [
            q["question"] for q, position in zip(QUESTIONS, ranks, strict=True) if not position
        ]
        print(f"{mode:<9} {first:>8.0%}  {recall:>8.0%}  {mrr:.2f}")

    print("\nThe hybrid missed:", *(missed or ["nothing"]), sep="\n  ")
    if recall < MIN_RECALL or mrr < MIN_MRR:
        sys.exit(f"Worse than allowed: recall@{LIMIT} {MIN_RECALL:.0%}, MRR {MIN_MRR}")


if __name__ == "__main__":
    main()
