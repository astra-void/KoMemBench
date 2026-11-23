"""Dependency-free lexical retrieval for Korean dialogue.

Tokens are character bigrams inside NFKC-casefolded word runs, which tolerates
particles and spacing variation without a morphological analyzer. Every index is
append-only and preserves insertion order, so an index built while streaming turns
can only return turns it has already received.
"""

import math
from collections import Counter
from dataclasses import dataclass, field

from komembench.evaluation.metrics import normalize

RETRIEVAL_VERSION = "lexical-retrieval-1"


def tokens(text: str) -> list[str]:
    out: list[str] = []
    for word in normalize(text).split():
        out.extend([word[i : i + 2] for i in range(len(word) - 1)] or [word])
    return out


def trigrams(text: str) -> Counter[str]:
    compact = "".join(normalize(text).split())
    return Counter(compact[i : i + 3] for i in range(max(len(compact) - 2, 0))) or Counter(
        [compact] if compact else []
    )


@dataclass
class BM25:
    k1: float = 1.2
    b: float = 0.75
    ids: list[str] = field(default_factory=list)
    docs: list[Counter[str]] = field(default_factory=list)
    lengths: list[int] = field(default_factory=list)
    df: Counter[str] = field(default_factory=Counter)

    def add(self, key: str, text: str) -> None:
        terms = Counter(tokens(text))
        self.ids.append(key)
        self.docs.append(terms)
        self.lengths.append(terms.total())
        self.df.update(terms.keys())

    def scores(self, query: str) -> list[float]:
        size = len(self.docs)
        if not size:
            return []
        average = sum(self.lengths) / size or 1.0
        weights = {
            term: math.log(1 + (size - self.df[term] + 0.5) / (self.df[term] + 0.5))
            for term in set(tokens(query))
            if self.df[term]
        }
        result = []
        for terms, length in zip(self.docs, self.lengths, strict=True):
            score = 0.0
            for term, idf in weights.items():
                tf = terms.get(term, 0)
                if tf:
                    score += (
                        idf
                        * tf
                        * (self.k1 + 1)
                        / (tf + self.k1 * (1 - self.b + self.b * length / average))
                    )
            result.append(score)
        return result

    def search(self, query: str, k: int | None = None) -> list[tuple[str, float]]:
        return rank(self.ids, self.scores(query), k)


@dataclass
class TrigramCosine:
    """Sublinear TF-IDF cosine over character trigrams; a lexical stand-in for a dense model."""

    ids: list[str] = field(default_factory=list)
    docs: list[Counter[str]] = field(default_factory=list)
    df: Counter[str] = field(default_factory=Counter)

    def add(self, key: str, text: str) -> None:
        grams = trigrams(text)
        self.ids.append(key)
        self.docs.append(grams)
        self.df.update(grams.keys())

    def _vector(self, grams: Counter[str]) -> dict[str, float]:
        size = len(self.docs)
        vector = {
            g: (1 + math.log(c)) * math.log((1 + size) / (1 + self.df[g])) for g, c in grams.items()
        }
        norm = math.sqrt(sum(v * v for v in vector.values())) or 1.0
        return {g: v / norm for g, v in vector.items()}

    def scores(self, query: str) -> list[float]:
        q = self._vector(trigrams(query))
        return [
            sum(weight * q.get(g, 0.0) for g, weight in self._vector(doc).items())
            for doc in self.docs
        ]

    def search(self, query: str, k: int | None = None) -> list[tuple[str, float]]:
        return rank(self.ids, self.scores(query), k)


def rank(ids: list[str], scores: list[float], k: int | None) -> list[tuple[str, float]]:
    # Later turns win ties, matching the recency preference of the bundled baseline.
    order = sorted(range(len(ids)), key=lambda i: (-scores[i], -i))
    picked = [(ids[i], scores[i]) for i in order if scores[i] > 0]
    return picked if k is None else picked[:k]


def reciprocal_rank_fusion(
    rankings: list[list[tuple[str, float]]], k: int | None = None, constant: int = 60
) -> list[tuple[str, float]]:
    fused: dict[str, float] = {}
    first_seen: dict[str, int] = {}
    for ranking in rankings:
        for position, (key, _) in enumerate(ranking, 1):
            fused[key] = fused.get(key, 0.0) + 1 / (constant + position)
            first_seen.setdefault(key, len(first_seen))
    order = sorted(fused, key=lambda key: (-fused[key], first_seen[key]))
    picked = [(key, fused[key]) for key in order]
    return picked if k is None else picked[:k]
