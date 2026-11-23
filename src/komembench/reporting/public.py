"""Strip hidden-label detail from evaluation results before publication."""

import copy
from typing import Any

MIN_PUBLIC_GROUP = 10
PRIVATE_KEYS = (
    "questions",
    "unreviewed_semantic_equivalence_question_ids",
)


def redact(report: dict[str, Any], *, min_group: int = MIN_PUBLIC_GROUP) -> dict[str, Any]:
    """Return a copy safe to publish next to a hidden split.

    Per-question rows reveal answerability, category, required-citation counts and
    evidence distances for each public question ID, so they are removed. Small groups
    are suppressed because a group of one or two questions is effectively a row.
    """
    public = copy.deepcopy(report)
    for key in PRIVATE_KEYS:
        public.pop(key, None)
    groups = public.get("groups", {})
    suppressed: dict[str, int] = {}
    for field, values in groups.items():
        kept = {label: row for label, row in values.items() if row["questions"] >= min_group}
        hidden = sum(row["questions"] for row in values.values()) - sum(
            row["questions"] for row in kept.values()
        )
        if 0 < hidden < min_group:
            # The aggregate minus the kept groups would reveal the suppressed remainder.
            kept = {}
        suppressed[field] = len(values) - len(kept)
        groups[field] = kept
    semantic = public.get("semantic")
    if isinstance(semantic, dict):
        semantic.pop("questions", None)
        semantic.pop("judgments", None)
        semantic.pop("disagreements", None)
        semantic.pop("pending_question_ids", None)
    public["publication"] = "public"
    public["suppressed_groups"] = suppressed
    public["minimum_public_group_size"] = min_group
    return public


def assert_public(report: dict[str, Any]) -> None:
    """Refuse artifacts that still carry per-question detail."""
    leaked = [key for key in PRIVATE_KEYS if report.get(key)]
    if leaked or report.get("publication") != "public":
        raise ValueError(f"report is not redacted for publication: {leaked or 'unmarked'}")
