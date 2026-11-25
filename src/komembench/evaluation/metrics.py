"""Deterministic question scoring with explicit evidence and perspective coverage."""

import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from komembench.io import digest
from komembench.models import (
    AnswerType,
    AnswerValue,
    Message,
    Question,
    QuestionCandidate,
    Submission,
    validate_answer,
)
from komembench.validation.dataset import Dataset, validate_dataset


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    # A numeric sign is meaning, not punctuation: -22°C must never equal +22°C.
    # NFKC covers full-width signs; U+2212 is the mathematical minus sign.
    text = text.replace("\N{MINUS SIGN}", "-")
    text = re.sub(r"([+-])\s+(?=\d)", r"\1", text)
    return " ".join(re.findall(r"[+-]?\d+(?:\.\d+)?[^\W_]*|[^\W_]+", text))


def normalized_value(kind: AnswerType, value: AnswerValue) -> str | int | tuple[str, ...]:
    if kind == AnswerType.SET and isinstance(value, list):
        return tuple(sorted({normalize(item) for item in value}))
    if isinstance(value, str):
        return value if kind == AnswerType.DATE else normalize(value)
    if isinstance(value, list):
        return tuple(normalize(item) for item in value)
    return value


def f1(precision: float, recall: float) -> float:
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def answer_scores(answer: AnswerValue, gold: QuestionCandidate) -> tuple[bool, float, bool]:
    try:
        validate_answer(gold.answer_type, answer)
    except ValueError:
        return False, 0.0, False
    candidates = [v for v in [gold.canonical_answer, *gold.variants] if v is not None]
    predicted = normalized_value(gold.answer_type, answer)
    exact = any(predicted == normalized_value(gold.answer_type, value) for value in candidates)
    if not isinstance(predicted, str) or gold.answer_type == AnswerType.DATE:
        return exact, float(exact), True
    tokens = Counter(predicted.split())
    scores = []
    for candidate in candidates:
        expected = Counter(normalize(str(candidate)).split())
        shared = sum((tokens & expected).values())
        scores.append(f1(shared / tokens.total(), shared / expected.total()) if shared else 0.0)
    return exact, max(scores, default=0.0), True


def distance_group(distance: int | None) -> str:
    if distance is None:
        return "unavailable"
    if distance < 50:
        return "0–49"
    if distance < 200:
        return "50–199"
    if distance < 500:
        return "200–499"
    return "500+"


def wilson(correct: int, size: int) -> list[float] | None:
    if size < 10:
        return None
    p = correct / size
    z = 1.959963984540054
    denominator = 1 + z * z / size
    center = (p + z * z / (2 * size)) / denominator
    half = z * math.sqrt(p * (1 - p) / size + z * z / (4 * size * size)) / denominator
    return [max(0.0, center - half), min(1.0, center + half)]


SCORING_VERSION = "0.3.0"
"""Bump on any change that can alter a score. See docs/evaluation.md#scoring-versions."""

METRICS = (
    "answer_exact",
    "answerable_accuracy",
    "token_f1",
    "answerability_correct",
    "abstention_correct",
    "unanswerable_hallucination",
    "over_abstention",
    "evidence_precision",
    "evidence_recall",
    "evidence_f1",
    "complete_required_evidence",
    "required_evidence_coverage_all_answerable",
    "citation_scope_violation",
    "invalid_citation",
    "future_citation",
    "temporal_state_correct",
    "superseded_answer",
    "multi_hop_correct",
    "validated_multi_hop_correct",
    "character_knowledge_compliant",
    "knowledge_visibility_violation",
    "character_knowledge_violation",
    "perspective_answerability_error",
)
INTERVAL_METRICS = {
    "answer_exact",
    "answerable_accuracy",
    "answerability_correct",
    "complete_required_evidence",
}
GROUP_FIELDS = (
    "category",
    "difficulty",
    "reasoning_depth",
    "distance_group",
    "scenario_id",
    "answerability",
    "view",
)
SMALL_GROUP = 10


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "questions": len(rows),
        "predictions": sum(row["prediction_available"] for row in rows),
        "evidence_submissions": sum(row["evidence_available"] for row in rows),
        "visible_citation_violations": sum(len(row["inaccessible_evidence_ids"]) for row in rows),
        "out_of_view_citations": sum(len(row["out_of_view_evidence_ids"]) for row in rows),
        "invalid_citations": sum(len(row["invalid_evidence_ids"]) for row in rows),
        "lexical_review_candidates": sum(row["flag_for_semantic_review"] for row in rows),
        "small_sample": len(rows) < SMALL_GROUP,
    }
    for metric in METRICS:
        values = [row[metric] for row in rows if row.get(metric) is not None]
        result[metric] = fraction(sum(values), len(values))
        if metric in INTERVAL_METRICS:
            result[metric]["wilson_95"] = wilson(sum(bool(v) for v in values), len(values))
    hits = sum(row["required_citations_hit"] for row in rows)
    submitted = sum(row["submitted_citations"] for row in rows)
    required = sum(row["required_citations"] for row in rows)
    # Micro scores pool every citation. Rows without a citation field still add their
    # required IDs to the recall denominator, unlike the macro row-level recall.
    result["evidence_micro_precision"] = fraction(hits, submitted)
    result["evidence_micro_recall"] = fraction(hits, required)
    result["evidence_micro_f1"] = fraction(2 * hits, submitted + required)
    return result


def fraction(numerator: float, denominator: int) -> dict[str, Any]:
    return {
        "value": numerator / denominator if denominator else None,
        "numerator": numerator,
        "denominator": denominator,
        "n": denominator,
    }


@dataclass
class Citations:
    """Per-ID citation states. Future and audience states are independent of each other."""

    invalid: list[str] = field(default_factory=list)
    future: list[str] = field(default_factory=list)
    inaccessible: list[str] = field(default_factory=list)
    hit: int = 0
    in_view: list[str] = field(default_factory=list)
    matched: list[str] = field(default_factory=list)

    @property
    def out_of_view(self) -> list[str]:
        return sorted(set(self.future) | set(self.inaccessible))


def classify_citations(
    ids: list[str] | None,
    messages: dict[str, Message],
    question: Question,
    required: set[str],
) -> Citations:
    result = Citations()
    for mid in ids or []:
        message = messages.get(mid)
        if message is None:
            result.invalid.append(mid)
            continue
        future = message.turn > question.evaluation_turn
        hidden = question.perspective is not None and question.perspective not in message.audience
        if future:
            result.future.append(mid)
        if hidden:
            result.inaccessible.append(mid)
        if not future and not hidden:
            result.in_view.append(mid)
            if mid in required:
                result.hit += 1
                result.matched.append(mid)
    return result


def answer_digest(answer: AnswerValue | None) -> str | None:
    return None if answer is None else digest(answer)


def evaluate(
    data: Dataset,
    submissions: list[Submission],
    *,
    track: str | None = None,
    provisional: list[QuestionCandidate] | None = None,
    superseded: dict[str, list[AnswerValue]] | None = None,
    validated_depths: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Score typed submissions.

    ``superseded`` optionally maps question IDs to answers that were true earlier in the
    world timeline. It only adds the ``superseded_answer`` diagnostic and never changes
    exact match. ``validated_depths`` optionally maps question IDs to the empirical depth
    upper bound from ``audit-reasoning`` and adds a separate grouping and metric.
    """
    quality = validate_dataset(data, provisional=provisional)
    annotations = provisional if provisional is not None else data.gold
    if quality.errors or annotations is None:
        raise ValueError(f"evaluation requires valid answer annotations: {quality.errors}")
    predictions = {prediction.question_id: prediction for prediction in submissions}
    questions = {question.question_id: question for question in data.questions}
    if len(predictions) != len(submissions) or not predictions.keys() <= questions.keys():
        raise ValueError("predictions contain duplicate or unknown question IDs")
    superseded = superseded or {}
    if not superseded.keys() <= questions.keys():
        raise ValueError("superseded answers reference unknown question IDs")
    if validated_depths is not None and not validated_depths.keys() <= questions.keys():
        raise ValueError("validated depths reference unknown question IDs")
    conversations = {c.scenario_id: {m.id: m for m in c.messages} for c in data.conversations}
    rows = [
        score_row(
            gold,
            questions[gold.question_id],
            predictions.get(gold.question_id),
            conversations[questions[gold.question_id].scenario_id],
            superseded.get(gold.question_id),
            None if validated_depths is None else validated_depths.get(gold.question_id),
        )
        for gold in annotations
    ]
    grouped = {}
    fields = GROUP_FIELDS + (("validated_reasoning_depth",) if validated_depths else ())
    for group_field in fields:
        groups = defaultdict(list)
        for row in rows:
            groups[str(row[group_field])].append(row)
        grouped[group_field] = {key: summary(group) for key, group in sorted(groups.items())}
    return {
        "schema_version": "0.1",
        "scoring_version": SCORING_VERSION,
        "evaluation_track": track,
        "reference_status": "provisional" if provisional is not None else "approved",
        "reasoning_depth_basis": "declared+validated" if validated_depths else "declared",
        "aggregate": summary(rows),
        "groups": grouped,
        "questions": rows,
        "unreviewed_semantic_equivalence_question_ids": [
            row["question_id"] for row in rows if row["flag_for_semantic_review"]
        ],
        "track_counts": {
            "answer_only": sum(
                not row["evidence_available"] for row in rows if row["prediction_available"]
            ),
            "answer_plus_evidence": sum(row["evidence_available"] for row in rows),
            "character_knowledge": sum(row["perspective"] is not None for row in rows),
        },
    }


def score_row(
    gold: QuestionCandidate,
    question: Question,
    prediction: Submission | None,
    messages: dict[str, Message],
    superseded: list[AnswerValue] | None,
    validated_depth: int | None = None,
) -> dict[str, Any]:
    present = prediction is not None
    abstained = prediction is not None and prediction.abstained
    answered = prediction is not None and not prediction.abstained
    answerability = present and abstained == (not gold.answerable)
    exact = not gold.answerable and abstained
    token_f1 = float(exact)
    typed = False
    if gold.answerable and prediction is not None and prediction.answer is not None:
        exact, token_f1, typed = answer_scores(prediction.answer, gold)
    required = set(gold.required_evidence_ids)
    ids = prediction.evidence_message_ids if prediction else None
    cited = classify_citations(ids, messages, question, required)
    precision = recall = evidence_f1 = complete = None
    if ids is not None:
        if required:
            precision = cited.hit / len(ids) if ids else 0.0
            recall = cited.hit / len(required)
            evidence_f1 = f1(precision, recall)
            complete = cited.hit == len(required)
        elif ids:
            precision = 0.0
    distance = (
        question.evaluation_turn - min(messages[mid].turn for mid in required) if required else None
    )
    temporal = gold.category.value in {"temporal_state", "correction_contradiction"}
    multi_hop = gold.category.value == "multi_hop"
    perspective = question.perspective is not None
    semantic_review = (
        gold.answerable
        and typed
        and not exact
        and gold.answer_type in {AnswerType.TEXT, AnswerType.ENTITY}
    )
    stale = None
    if superseded is not None and gold.answerable and present:
        stale = (
            answered
            and not exact
            and prediction is not None
            and prediction.answer is not None
            and any(matches(prediction.answer, gold.answer_type, value) for value in superseded)
        )
    # Knowledge compliance is decidable when the row cites evidence, or when the gold
    # says the character cannot know the answer (the attempt itself is the violation).
    knowledge_decidable = perspective and present and (ids is not None or not gold.answerable)
    knowledge_violation = (
        bool(cited.out_of_view) or (not gold.answerable and answered)
        if knowledge_decidable
        else None
    )
    return {
        "question_id": gold.question_id,
        "scenario_id": question.scenario_id,
        "category": gold.category.value,
        "difficulty": gold.difficulty,
        "reasoning_depth": gold.reasoning_depth,
        "validated_reasoning_depth": validated_depth,
        "distance_turns": distance,
        "distance_group": distance_group(distance),
        "perspective": question.perspective,
        "view": "character" if perspective else "world",
        "answerability": "answerable" if gold.answerable else "unanswerable",
        "prediction_available": present,
        "prediction_answer_sha256": answer_digest(prediction.answer if prediction else None),
        "evidence_available": ids is not None,
        "answerable": gold.answerable,
        "answer_type_valid": typed if gold.answerable and answered else None,
        "answer_exact": exact,
        "answerable_accuracy": exact if gold.answerable else None,
        "token_f1": token_f1,
        "answerability_correct": answerability,
        "abstention_correct": answerability if not gold.answerable else None,
        "unanswerable_hallucination": answered if not gold.answerable and present else None,
        "over_abstention": abstained if gold.answerable and present else None,
        "evidence_precision": precision,
        "evidence_recall": recall,
        "evidence_f1": evidence_f1,
        "required_citations_hit": cited.hit,
        "submitted_citations": len(ids or []),
        "required_citations": len(required),
        "complete_required_evidence": complete,
        "required_evidence_coverage_all_answerable": bool(complete) if required else None,
        "citation_scope_violation": bool(cited.invalid or cited.out_of_view)
        if ids is not None
        else None,
        "invalid_citation": bool(cited.invalid) if ids is not None else None,
        "future_citation": bool(cited.future) if ids is not None else None,
        "temporal_state_correct": exact if temporal and gold.answerable else None,
        "superseded_answer": stale,
        "multi_hop_correct": exact if multi_hop and gold.answerable else None,
        "validated_multi_hop_correct": exact
        if gold.answerable and validated_depth is not None and validated_depth >= 2
        else None,
        "character_knowledge_compliant": None
        if knowledge_violation is None
        else not knowledge_violation,
        "knowledge_visibility_violation": bool(cited.inaccessible)
        if ids is not None and perspective
        else None,
        "character_knowledge_violation": knowledge_violation,
        "perspective_answerability_error": (
            not answerability if perspective and not gold.answerable and present else None
        ),
        "invalid_evidence_ids": cited.invalid,
        "future_evidence_ids": cited.future,
        "inaccessible_evidence_ids": cited.inaccessible,
        "out_of_view_evidence_ids": cited.out_of_view,
        "cited_in_view_evidence_ids": cited.in_view,
        "matched_required_evidence_ids": cited.matched,
        "flag_for_semantic_review": semantic_review,
        "semantic_equivalence_status": "unreviewed" if semantic_review else None,
    }


def matches(answer: AnswerValue, kind: AnswerType, value: AnswerValue) -> bool:
    try:
        validate_answer(kind, answer)
        validate_answer(kind, value)
    except ValueError:
        return False
    return normalized_value(kind, answer) == normalized_value(kind, value)
