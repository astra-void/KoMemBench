"""Deterministic question scoring with explicit evidence and perspective coverage."""

import math
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any

from komembench.models import AnswerType, AnswerValue, Gold, Submission, validate_answer
from komembench.validation.dataset import Dataset, validate_dataset


def normalize(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"[^\W_]+", text))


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


def answer_scores(answer: AnswerValue, gold: Gold) -> tuple[bool, float, bool]:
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


METRICS = (
    "answer_exact",
    "token_f1",
    "answerability_correct",
    "abstention_correct",
    "evidence_precision",
    "evidence_recall",
    "evidence_f1",
    "complete_required_evidence",
    "required_evidence_coverage_all_answerable",
    "temporal_state_correct",
    "multi_hop_correct",
    "character_knowledge_compliant",
    "knowledge_visibility_violation",
    "perspective_answerability_error",
)


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "questions": len(rows),
        "predictions": sum(row["prediction_available"] for row in rows),
        "evidence_submissions": sum(row["evidence_available"] for row in rows),
        "visible_citation_violations": sum(len(row["inaccessible_evidence_ids"]) for row in rows),
        "lexical_review_candidates": sum(row["flag_for_semantic_review"] for row in rows),
    }
    for metric in METRICS:
        values = [row[metric] for row in rows if row[metric] is not None]
        result[metric] = {"value": sum(values) / len(values) if values else None, "n": len(values)}
        if metric in {"answer_exact", "answerability_correct", "complete_required_evidence"}:
            result[metric]["wilson_95"] = wilson(sum(bool(v) for v in values), len(values))
    return result


def evaluate(
    data: Dataset, submissions: list[Submission], *, track: str | None = None
) -> dict[str, Any]:
    quality = validate_dataset(data)
    if quality.errors or data.gold is None:
        raise ValueError(f"evaluation requires valid private gold: {quality.errors}")
    predictions = {prediction.question_id: prediction for prediction in submissions}
    questions = {question.question_id: question for question in data.questions}
    if len(predictions) != len(submissions) or not predictions.keys() <= questions.keys():
        raise ValueError("predictions contain duplicate or unknown question IDs")
    conversations = {c.scenario_id: {m.id: m for m in c.messages} for c in data.conversations}
    rows = []
    for gold in data.gold:
        question = questions[gold.question_id]
        prediction = predictions.get(gold.question_id)
        messages = conversations[question.scenario_id]
        abstained = prediction is not None and prediction.abstained
        answerability = prediction is not None and abstained == (not gold.answerable)
        exact = not gold.answerable and abstained
        token_f1 = float(exact)
        typed = False
        if gold.answerable and prediction is not None and prediction.answer is not None:
            exact, token_f1, typed = answer_scores(prediction.answer, gold)
        required = set(gold.required_evidence_ids)
        ids = prediction.evidence_message_ids if prediction else None
        invalid = []
        future = []
        inaccessible = []
        hit = 0
        for mid in ids or []:
            message = messages.get(mid)
            if message is None:
                invalid.append(mid)
            elif message.turn > question.evaluation_turn:
                future.append(mid)
            elif question.perspective is not None and question.perspective not in message.audience:
                inaccessible.append(mid)
            elif mid in required:
                hit += 1
        precision = recall = evidence_f1 = complete = None
        if ids is not None:
            if required:
                precision = hit / len(ids) if ids else 0.0
                recall = hit / len(required)
                evidence_f1 = f1(precision, recall)
                complete = hit == len(required)
            elif ids:
                precision = 0.0
        distance = (
            question.evaluation_turn - min(messages[mid].turn for mid in required)
            if required
            else None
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
        rows.append(
            {
                "question_id": gold.question_id,
                "scenario_id": question.scenario_id,
                "category": gold.category.value,
                "difficulty": gold.difficulty,
                "reasoning_depth": gold.reasoning_depth,
                "distance_turns": distance,
                "distance_group": distance_group(distance),
                "perspective": question.perspective,
                "prediction_available": prediction is not None,
                "evidence_available": ids is not None,
                "answerable": gold.answerable,
                "answer_exact": exact,
                "token_f1": token_f1,
                "answerability_correct": answerability,
                "abstention_correct": answerability if not gold.answerable else None,
                "evidence_precision": precision,
                "evidence_recall": recall,
                "evidence_f1": evidence_f1,
                "complete_required_evidence": complete,
                "required_evidence_coverage_all_answerable": bool(complete) if required else None,
                "temporal_state_correct": exact if temporal and gold.answerable else None,
                "multi_hop_correct": exact if multi_hop and gold.answerable else None,
                "character_knowledge_compliant": (
                    answerability and not (inaccessible or future or invalid)
                    if perspective and prediction and (ids is not None or not gold.answerable)
                    else None
                ),
                "knowledge_visibility_violation": bool(inaccessible)
                if ids is not None and question.perspective
                else None,
                "perspective_answerability_error": (
                    not answerability
                    if question.perspective and not gold.answerable and prediction
                    else None
                ),
                "invalid_evidence_ids": invalid,
                "future_evidence_ids": future,
                "inaccessible_evidence_ids": inaccessible,
                "flag_for_semantic_review": semantic_review,
                "semantic_equivalence_status": "unreviewed" if semantic_review else None,
            }
        )
    grouped = {}
    for field in ("category", "difficulty", "reasoning_depth", "distance_group", "scenario_id"):
        groups = defaultdict(list)
        for row in rows:
            groups[str(row[field])].append(row)
        grouped[field] = {key: summary(group) for key, group in sorted(groups.items())}
    return {
        "schema_version": "0.1",
        "evaluation_track": track,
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
