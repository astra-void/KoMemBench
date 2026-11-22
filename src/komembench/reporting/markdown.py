"""Render a deterministic report for offline evaluation results."""

from typing import Any


def cell(metric: dict[str, Any]) -> str:
    value = metric["value"]
    if value is None:
        return "—"
    interval = metric.get("wilson_95")
    suffix = f" [{interval[0]:.1%}, {interval[1]:.1%}]" if interval else ""
    return f"{value:.1%}{suffix} (n={metric['n']})"


def render(report: dict[str, Any]) -> str:
    aggregate = report["aggregate"]
    lines = [
        "# KoMemBench evaluation",
        "",
        f"Evaluation condition is {report.get('evaluation_track') or 'unspecified'}.",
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
            lines.append(
                f"| {label} | {row['questions']} | {cell(row['answer_exact'])} | "
                f"{cell(row['token_f1'])} | {cell(row['evidence_f1'])} |"
            )
    pending = report.get("unreviewed_semantic_equivalence_question_ids", [])
    if pending:
        lines.extend(
            ["", "## Unreviewed semantic equivalence", "", *[f"- `{qid}`" for qid in pending]]
        )
    lines.extend(["", "Brackets show a 95% question-level Wilson interval when n ≥ 10.", ""])
    return "\n".join(lines)
