"""Uncertainty, paired system comparison and cross-version regression checks.

Everything here is descriptive. Intervals are percentile bootstraps with a recorded
seed; question-level resampling ignores correlation within a scenario, so a scenario
cluster bootstrap is reported alongside it once there are enough scenarios. The paired
comparison reports an exact McNemar p-value for completeness, but the assessment text
never calls a difference significant: v0.1 sample sizes are small, references are
provisional, and multiple metrics and subgroups are inspected at once.
"""

import math
import random
from collections import defaultdict
from collections.abc import Callable, Sequence
from typing import Any

STATISTICS_VERSION = "statistics-1"
DEFAULT_RESAMPLES = 2000
MIN_PAIRED_QUESTIONS = 30
MIN_DISCORDANT = 10
MIN_CLUSTERS = 5


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def bootstrap(
    values: Sequence[float],
    *,
    clusters: Sequence[str] | None = None,
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = 0,
    statistic: Callable[[Sequence[float]], float] = mean,
) -> list[float] | None:
    """95% percentile interval; resamples whole clusters when ``clusters`` is given."""
    if not values:
        return None
    rng = random.Random(seed)
    if clusters is None:
        groups = [[v] for v in values]
    else:
        grouped: dict[str, list[float]] = defaultdict(list)
        for value, key in zip(values, clusters, strict=True):
            grouped[key].append(value)
        groups = [grouped[key] for key in sorted(grouped)]
        if len(groups) < MIN_CLUSTERS:
            return None
    estimates = []
    for _ in range(resamples):
        sample = [v for _ in groups for v in groups[rng.randrange(len(groups))]]
        estimates.append(statistic(sample))
    estimates.sort()
    low = estimates[int(0.025 * (resamples - 1))]
    high = estimates[math.ceil(0.975 * (resamples - 1))]
    return [low, high]


def binary_rows(report: dict[str, Any], metric: str) -> dict[str, tuple[float, str]]:
    return {
        row["question_id"]: (float(row[metric]), row["scenario_id"])
        for row in report["questions"]
        if row.get(metric) is not None
    }


def add_intervals(
    report: dict[str, Any],
    metrics: Sequence[str] = ("answer_exact", "answerable_accuracy"),
    *,
    seed: int = 0,
    resamples: int = DEFAULT_RESAMPLES,
) -> dict[str, Any]:
    """Attach question-level and scenario-cluster bootstrap intervals to the aggregate."""
    for metric in metrics:
        rows = binary_rows(report, metric)
        values = [v for v, _ in rows.values()]
        scenarios = [s for _, s in rows.values()]
        target = report["aggregate"][metric]
        target["bootstrap_95"] = bootstrap(values, resamples=resamples, seed=seed)
        target["scenario_cluster_bootstrap_95"] = bootstrap(
            values, clusters=scenarios, resamples=resamples, seed=seed
        )
        target["scenarios"] = len(set(scenarios))
    report["statistics"] = {
        "version": STATISTICS_VERSION,
        "seed": seed,
        "resamples": resamples,
        "cluster_interval_requires_scenarios": MIN_CLUSTERS,
    }
    return report


def mcnemar_exact(only_a: int, only_b: int) -> float:
    """Two-sided exact binomial test on discordant pairs."""
    total = only_a + only_b
    if total == 0:
        return 1.0
    low = min(only_a, only_b)
    tail: float = sum(math.comb(total, i) for i in range(low + 1)) / float(2**total)
    return min(1.0, 2 * tail)


def compatible(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    issues = []
    for key in ("scoring_version", "reference_status", "reasoning_depth_basis"):
        if a.get(key) != b.get(key):
            issues.append(f"{key} differs: {a.get(key)} vs {b.get(key)}")
    hashes = [(r.get("manifest") or {}).get("dataset", {}).get("private_sha256") for r in (a, b)]
    if all(hashes) and hashes[0] != hashes[1]:
        issues.append("reference files differ")
    return issues


def paired_comparison(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    *,
    metric: str = "answer_exact",
    seed: int = 0,
    resamples: int = DEFAULT_RESAMPLES,
) -> dict[str, Any]:
    left = binary_rows(baseline, metric)
    right = binary_rows(candidate, metric)
    common = sorted(left.keys() & right.keys())
    diffs = [right[q][0] - left[q][0] for q in common]
    scenarios = [left[q][1] for q in common]
    only_baseline = sum(left[q][0] > right[q][0] for q in common)
    only_candidate = sum(right[q][0] > left[q][0] for q in common)
    interval = bootstrap(diffs, resamples=resamples, seed=seed) if diffs else None
    cluster = bootstrap(diffs, clusters=scenarios, resamples=resamples, seed=seed)
    discordant = only_baseline + only_candidate
    if len(common) < MIN_PAIRED_QUESTIONS or discordant < MIN_DISCORDANT:
        assessment = (
            f"insufficient data: {len(common)} paired questions and {discordant} discordant "
            f"pairs (needs ≥{MIN_PAIRED_QUESTIONS} and ≥{MIN_DISCORDANT}); report counts only"
        )
    elif interval and (interval[0] > 0 or interval[1] < 0):
        assessment = (
            "the question-level 95% bootstrap interval of the difference excludes zero; "
            "this is descriptive and does not account for scenario correlation, provisional "
            "references or multiple comparisons"
        )
    else:
        assessment = "the question-level 95% bootstrap interval of the difference includes zero"
    by_group: dict[str, dict[str, Any]] = {}
    for field in ("category", "scenario_id"):
        rows_a = {r["question_id"]: r for r in baseline["questions"]}
        groups: dict[str, list[float]] = defaultdict(list)
        for q, d in zip(common, diffs, strict=True):
            groups[str(rows_a[q][field])].append(d)
        by_group[field] = {
            key: {
                "n": len(values),
                "mean_difference": mean(values),
                "small_sample": len(values) < 10,
            }
            for key, values in sorted(groups.items())
        }
    return {
        "statistics_version": STATISTICS_VERSION,
        "metric": metric,
        "paired_questions": len(common),
        "baseline_only_questions": len(left.keys() - right.keys()),
        "candidate_only_questions": len(right.keys() - left.keys()),
        "baseline_mean": mean([left[q][0] for q in common]) if common else None,
        "candidate_mean": mean([right[q][0] for q in common]) if common else None,
        "mean_difference": mean(diffs) if diffs else None,
        "difference_bootstrap_95": interval,
        "difference_scenario_cluster_bootstrap_95": cluster,
        "discordant": {
            "baseline_only_correct": only_baseline,
            "candidate_only_correct": only_candidate,
        },
        "mcnemar_exact_p": mcnemar_exact(only_baseline, only_candidate),
        "assessment": assessment,
        "compatibility_issues": compatible(baseline, candidate),
        "groups": by_group,
        "seed": seed,
        "resamples": resamples,
    }


def regression_report(
    previous: dict[str, Any], current: dict[str, Any], *, metric: str = "answer_exact"
) -> dict[str, Any]:
    """Compare one system across benchmark or scorer versions on shared questions only."""
    old = binary_rows(previous, metric)
    new = binary_rows(current, metric)
    common = sorted(old.keys() & new.keys())
    regressions = [q for q in common if old[q][0] > new[q][0]]
    improvements = [q for q in common if new[q][0] > old[q][0]]
    return {
        "statistics_version": STATISTICS_VERSION,
        "metric": metric,
        "compatibility_issues": compatible(previous, current),
        "removed_questions": len(old.keys() - new.keys()),
        "added_questions": len(new.keys() - old.keys()),
        "shared_questions": len(common),
        "shared_previous_mean": mean([old[q][0] for q in common]) if common else None,
        "shared_current_mean": mean([new[q][0] for q in common]) if common else None,
        "regressed_question_ids": regressions,
        "improved_question_ids": improvements,
        "note": "Only shared question IDs are compared. Aggregates over different question "
        "sets are not comparable.",
    }
