"""Render a deterministic report for offline evaluation results."""

from typing import Any

CERTIFIED = "independently_certified"


def cell(metric: dict[str, Any]) -> str:
    value = metric["value"]
    if value is None:
        return "—"
    interval = metric.get("wilson_95")
    suffix = f" [{interval[0]:.1%}, {interval[1]:.1%}]" if interval else ""
    return f"{value:.1%}{suffix} (n={metric['n']})"


def status_lines(report: dict[str, Any]) -> list[str]:
    lines = [f"Evaluation condition is {report.get('evaluation_track') or 'unspecified'}."]
    if report.get("scoring_version"):
        lines.append(f"Scoring implementation version {report['scoring_version']}.")
    if report.get("reference_status") == "provisional":
        lines.append("Scored against provisional Dev references. Human adjudication is pending.")
    certification = report.get("reference_certification", "not_human_reviewed")
    if certification == "human_reviewed":
        lines.append(
            "The references record a human review, but no independent certification. "
            "Do not present these numbers as independently certified results."
        )
    elif certification != CERTIFIED:
        lines.append(
            "The references have not been independently certified by human review. "
            "Treat these numbers as provisional measurements, not certified benchmark results."
        )
    if report.get("publication") == "public":
        lines.append(
            "Public summary: per-question rows and question IDs are withheld to protect "
            "hidden labels. Groups smaller than the disclosure threshold are suppressed."
        )
    return lines


def render(report: dict[str, Any]) -> str:
    aggregate = report["aggregate"]
    lines = [
        "# KoMemBench evaluation",
        "",
        *status_lines(report),
        f"{aggregate['predictions']} of {aggregate['questions']} questions have a prediction.",
        f"{aggregate['evidence_submissions']} predictions supplied evidence.",
        f"{aggregate['lexical_review_candidates']} answers are flagged for semantic review.",
        "",
        "## Aggregate metrics",
        "",
        "| Metric | Score |",
        "|---|---|",
    ]
    for name, metric in aggregate.items():
        if isinstance(metric, dict):
            lines.append(f"| {name.replace('_', ' ')} | {cell(metric)} |")
    for field, groups in report["groups"].items():
        lines.extend(
            [
                "",
                f"## By {field.replace('_', ' ')}",
                "",
                "| Group | Questions | Exact match | Token F1 | Evidence F1 |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for label, row in groups.items():
            small = " †" if row.get("small_sample") else ""
            lines.append(
                f"| {label}{small} | {row['questions']} | {cell(row['answer_exact'])} | "
                f"{cell(row['token_f1'])} | {cell(row['evidence_f1'])} |"
            )
    semantic = report.get("semantic")
    if semantic:
        lines.extend(
            [
                "",
                "## Semantic adjudication",
                "",
                "Exact match above is unchanged. These rows add separately recorded judgments.",
                "",
                "| Metric | Score |",
                "|---|---|",
            ]
        )
        for name, metric in semantic["aggregate"].items():
            if isinstance(metric, dict) and "value" in metric:
                lines.append(f"| {name.replace('_', ' ')} | {cell(metric)} |")
    pending = report.get("unreviewed_semantic_equivalence_question_ids", [])
    if pending:
        lines.extend(
            ["", "## Unreviewed semantic equivalence", "", *[f"- `{qid}`" for qid in pending]]
        )
    lines.extend(
        [
            "",
            "Brackets show a 95% question-level Wilson interval when n ≥ 10. "
            "† marks groups with fewer than 10 questions; do not compare them as rates. "
            "Intervals do not model correlation within scenarios.",
            "",
        ]
    )
    return "\n".join(lines)
