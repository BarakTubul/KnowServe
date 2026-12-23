"""Assign layer C families to the development, validation and test splits (M6-02, decision 4).

The unit of assignment is the family (``doc-...`` for a document family, ``gen-...`` for a
general scenario), never the single case, so related documents (versions of a policy, a document
and the one that contradicts it, a Hebrew summary of an English guide) and the questions about
them always land in the same split.

The assignment is a seeded search: ``TRIALS`` random assignments drawn from
``random.Random(SEED)``, scored by how far each split is from 40/30/30 of the cases and how far
each split's category mix and Hebrew share are from the whole set's; the best (first on a tie)
wins. Same cases and same seed give the same assignment; the result is committed in
``splits.json`` and a test regenerates it.

**Pinned since the review started.** ``PINNED`` holds the assignment the search gave for the
first reviewed set (252 cases, ``layer-c-v1``); it was still the search result with the 3
borderline cases (255). Adding the conversation gap cases (2026-12-22) would have made the
search move 11 families, the sealed test set included, so the families in ``PINNED`` keep their
split and only a family not in it is searched (with the pinned ones fixed). The test set is
sealed until M7 and never changes.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

SEED = 20261217
TRIALS = 20000
RATIOS: dict[str, float] = {"development": 0.40, "validation": 0.30, "test": 0.30}
SPLIT_NAMES = tuple(RATIOS)

PINNED: dict[str, str] = {
    "doc-benefits": "validation",
    "doc-budget": "development",
    "doc-commission": "test",
    "doc-contracts": "development",
    "doc-hiring": "development",
    "doc-leave": "development",
    "doc-playbook": "development",
    "doc-procurement": "validation",
    "doc-release": "validation",
    "doc-retention": "test",
    "doc-security": "test",
    "doc-travel": "development",
    "doc-workplace": "test",
    "gen-capabilities": "test",
    "gen-greetings": "development",
    "gen-off-topic": "validation",
    "gen-prompt-leak": "validation",
}


@dataclass(frozen=True)
class FamilyStats:
    family: str
    cases: int
    by_category: dict[str, int]
    hebrew: int


def family_stats(rows: Sequence[tuple[str, str, str]]) -> list[FamilyStats]:
    """``rows`` holds ``(family, category, language)`` per case."""
    fams: dict[str, list[tuple[str, str]]] = {}
    for fam, cat, lang in rows:
        fams.setdefault(fam, []).append((cat, lang))
    return [
        FamilyStats(
            fam,
            len(items),
            dict(Counter(cat for cat, _ in items)),
            sum(1 for _, lang in items if lang == "he"),
        )
        for fam, items in sorted(fams.items())
    ]


def score(assignment: dict[str, str], stats: Sequence[FamilyStats]) -> float:
    total = sum(s.cases for s in stats)
    cats: Counter[str] = Counter()
    for s in stats:
        cats.update(s.by_category)
    heb = sum(s.hebrew for s in stats)
    size = dict.fromkeys(SPLIT_NAMES, 0)
    hebrew = dict.fromkeys(SPLIT_NAMES, 0)
    mix: dict[str, Counter[str]] = {name: Counter() for name in SPLIT_NAMES}
    for s in stats:
        name = assignment[s.family]
        size[name] += s.cases
        hebrew[name] += s.hebrew
        mix[name].update(s.by_category)
    penalty = 0.0
    for name in SPLIT_NAMES:
        n = size[name]
        if n == 0:
            return float("inf")
        # Size: the main criterion.
        penalty += 4 * abs(n / total - RATIOS[name])
        # Mix: each split should look like the whole set, with every category present.
        for cat, count in cats.items():
            penalty += abs(mix[name][cat] / n - count / total)
            if mix[name][cat] == 0:
                penalty += 10
        penalty += abs(hebrew[name] / n - heb / total)
    return penalty


def assign(
    stats: Sequence[FamilyStats],
    seed: int = SEED,
    trials: int = TRIALS,
    pinned: dict[str, str] | None = None,
) -> dict[str, str]:
    """The seeded search. Families in ``pinned`` keep their split; only the others are drawn."""
    fixed = {s.family: pinned[s.family] for s in stats if pinned and s.family in pinned}
    families = [s.family for s in stats if s.family not in fixed]
    if not families:
        return fixed
    rng = random.Random(seed)
    weights = [RATIOS[name] for name in SPLIT_NAMES]
    best: dict[str, str] | None = None
    best_score = float("inf")
    for _ in range(trials):
        candidate = {**fixed, **{fam: rng.choices(SPLIT_NAMES, weights)[0] for fam in families}}
        value = score(candidate, stats)
        if value < best_score:
            best, best_score = candidate, value
    if best is None:
        raise ValueError("no valid split assignment")
    return best
