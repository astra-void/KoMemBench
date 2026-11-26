"""Offline reference triage and scoped reasoning controls; never certify an answer."""

import hashlib
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from komembench.evaluation.baselines import lexical_answer, permitted_messages, question_view
from komembench.evaluation.metrics import answer_scores, normalize, normalized_value
from komembench.io import digest
from komembench.models import AnswerType, QuestionCandidate
from komembench.review.checks import diagnose
from komembench.validation.dataset import Dataset, validate_dataset
from komembench.validation.reasoning import AUDIT_VERSION, audit_input_digest

REFERENCE_AUDIT_VERSION = "reference-triage-1"
DEICTIC = re.compile(r"(?:^|\s)(?:거기|그곳|그거|그건|그게|그쪽|걔|그분|그것)")
NUMBERS = re.compile(r"[+-]?\d+(?:\.\d+)?")


def numeric_signature(value: str) -> list[str]:
    """Review heuristic: align explicit Korean minus and per-person rate wording.

    This deliberately does not alter the scorer or infer equivalence of units.
    """
    text = normalize(value)
    text = re.sub(r"(?:영하|마이너스)\s*(?=\d)", "-", text)
    text = re.sub(r"(?<!\d)1\s*인당", "", text)
    return NUMBERS.findall(text)


def audit_references(data: Dataset, references: list[QuestionCandidate]) -> dict[str, Any]:
    """Compare a label-free lexical extraction with every proposed reference.

    A lexical match is a retrieval diagnostic, not an independent semantic review.
    Missing surface forms and deictic evidence are review leads, never rejections.
    """
    unlabelled = data.model_copy(update={"gold": None})
    quality = validate_dataset(unlabelled, references=references)
    if quality.errors:
        raise ValueError(f"reference triage requires valid scoped inputs: {quality.errors[:5]}")
    conversations = {c.scenario_id: c for c in data.conversations}
    questions = {q.question_id: q for q in data.questions}
    rows: list[dict[str, Any]] = []
    duplicate_scopes: dict[tuple[str, int, str | None, str], list[QuestionCandidate]] = defaultdict(
        list
    )
    for gold in references:
        question = questions[gold.question_id]
        conversation = conversations[question.scenario_id]
        view = permitted_messages(conversation, question)
        required = [m for m in view if m.id in gold.required_evidence_ids]
        # The extractor sees only the public question and its permitted messages.
        diagnostic = diagnose(conversation, question, gold)
        accepted = [v for v in [gold.canonical_answer, *gold.variants] if v is not None]
        normalized = [normalized_value(gold.answer_type, v) for v in accepted]
        flags: list[dict[str, str]] = []
        if any(v == "" or (isinstance(v, tuple) and "" in v) for v in normalized):
            flags.append({"code": "empty_normalized_answer", "severity": "error"})
        if len({digest(v) for v in normalized}) < len(normalized):
            flags.append({"code": "duplicate_normalized_variant", "severity": "info"})
        if gold.answer_type in {AnswerType.TEXT, AnswerType.ENTITY} and accepted:
            numbers = [numeric_signature(str(v)) for v in accepted]
            if numbers[0] and any(ns and ns != numbers[0] for ns in numbers[1:]):
                flags.append({"code": "variant_numeric_disagreement", "severity": "review"})
        deictic_ids = [m.id for m in required if DEICTIC.search(m.text)]
        if deictic_ids:
            flags.append({"code": "deictic_required_evidence", "severity": "review"})
        self_checks = [answer_scores(value, gold)[0] for value in accepted]
        if not all(self_checks):
            flags.append({"code": "reference_self_score_failure", "severity": "error"})
        key = (
            question.scenario_id,
            question.evaluation_turn,
            question.perspective,
            normalize(question.question),
        )
        duplicate_scopes[key].append(gold)
        rows.append(
            {
                "question_id": gold.question_id,
                "scenario_id": question.scenario_id,
                "category": gold.category.value,
                "answerable": gold.answerable,
                "flags": flags,
                "accepted_answers_checked": len(self_checks),
                "lexical_answer_matches": gold.answerable
                and diagnostic["blind_answer"] is not None
                and answer_scores(diagnostic["blind_answer"], gold)[0],
                "deictic_evidence_ids": deictic_ids,
                "diagnostic": diagnostic,
                "semantic_review_status": "not_performed",
                "human_certified": False,
            }
        )
    duplicates = []
    for group in duplicate_scopes.values():
        if len(group) < 2:
            continue
        # Overlapping accepted answers make references compatible, even when the
        # canonical spellings differ. Scope includes cutoff AND character identity.
        acceptable = [
            {
                digest(normalized_value(g.answer_type, v))
                for v in [g.canonical_answer, *g.variants]
                if v is not None
            }
            if g.answerable
            else {digest(None)}
            for g in group
        ]
        compatible = len({g.answer_type for g in group}) == 1 and bool(
            set.intersection(*acceptable)
        )
        duplicates.append(
            {
                "question_ids": [g.question_id for g in group],
                "conflicting_references": not compatible,
            }
        )
    return {
        "audit_version": REFERENCE_AUDIT_VERSION,
        "implementation_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "input_sha256": audit_input_digest(data, references),
        "parameters": {
            "reader": "offline_lexical",
            "numeric_minus_words": ["영하", "마이너스"],
            "ignored_rate_markers": ["1인당"],
            "deictic_pattern": DEICTIC.pattern,
        },
        "summary": {
            "questions": len(rows),
            "answerable": sum(g.answerable for g in references),
            "accepted_answers_checked": sum(r["accepted_answers_checked"] for r in rows),
            "flags": dict(Counter(f["code"] for r in rows for f in r["flags"])),
            "conflicting_duplicate_scopes": sum(d["conflicting_references"] for d in duplicates),
            "lexical_answer_matches": sum(r["lexical_answer_matches"] for r in rows),
            "semantic_reviews_completed": 0,
            "human_approvals_created": 0,
        },
        "questions": rows,
        "duplicate_scopes": duplicates,
        "limitations": [
            "Lexical extraction is not semantic adjudication or a model benchmark.",
            "Deictic evidence may already have an antecedent elsewhere in the required set.",
            "No finding changes a reference, approves Gold, or proves unanswerability.",
        ],
    }


def reasoning_controls(
    data: Dataset, references: list[QuestionCandidate], audit: dict[str, Any]
) -> list[dict[str, Any]]:
    """Construct actual filtered inputs and run only the offline lexical reader.

    Ablation removes selected citations, not every semantic restatement of a fact.
    In particular an ablated view is NEVER automatically labelled unanswerable.
    """
    if audit.get("audit_version") != AUDIT_VERSION or audit.get(
        "input_sha256"
    ) != audit_input_digest(data, references):
        raise ValueError("reasoning controls require a current, input-bound reasoning audit")
    quality = validate_dataset(data.model_copy(update={"gold": None}), references=references)
    if quality.errors:
        raise ValueError(f"reasoning controls require valid inputs: {quality.errors[:5]}")
    audit_rows = {r["question_id"]: r for r in audit["questions"]}
    if len(audit_rows) != len(audit["questions"]) or audit_rows.keys() != {
        g.question_id for g in references
    }:
        raise ValueError("reasoning audit must cover every reference exactly once")
    questions = {q.question_id: q for q in data.questions}
    conversations = {c.scenario_id: c for c in data.conversations}
    controls = []
    for gold in references:
        if gold.category.value != "multi_hop" or gold.reasoning_depth < 2:
            continue
        row = audit_rows[gold.question_id]
        if not row.get("world_tier") or not row.get("hops"):
            raise ValueError("multi-hop controls need world-bound hop assignments")
        question = questions[gold.question_id]
        conversation = conversations[question.scenario_id]
        view = permitted_messages(conversation, question)
        visible_ids = {m.id for m in view}
        final_ids = set(row["hops"][-1]["message_ids"])
        if not final_ids or not final_ids <= visible_ids:
            raise ValueError("final-hop assignment is absent or outside the permitted view")
        required = set(gold.required_evidence_ids)
        conditions = [
            ("full_permitted", view),
            ("question_only", []),
            ("required_only", [m for m in view if m.id in required]),
            ("final_hop_only", [m for m in view if m.id in final_ids]),
            *[
                (f"remove_required:{mid}", [m for m in view if m.id != mid])
                for mid in gold.required_evidence_ids
            ],
        ]
        for condition, messages in conditions:
            payload = question_view(conversation, question, messages)
            prediction = lexical_answer(question, messages)
            matches = (
                answer_scores(prediction.answer, gold)[0]
                if prediction.answer is not None
                else False
            )
            controls.append(
                {
                    "question_id": gold.question_id,
                    "condition": condition,
                    "input": payload,
                    "input_sha256": digest(payload),
                    "prediction": prediction.model_dump(mode="json"),
                    "lexical_matches_provisional_reference": matches,
                    "expected_answerability": None,
                    "semantic_necessity_proven": False,
                }
            )
    return controls
