"""Hash-bound, private corrections to a complete realized release.

Keep paid plans and the archived base immutable. A correction bundle is an input
to export, alongside the private references; it never manufactures human approval.
"""

import json
from pathlib import Path
from typing import Any

from pydantic import Field

from komembench.io import digest
from komembench.models import Question, QuestionCandidate, Record, Split
from komembench.validation.dataset import Dataset

CORRECTIONS_PATH = Path(".komembench/production-v02/private/gold-corrections.json")
REFERENCE_FIELDS = {
    "variants",
    "required_evidence_ids",
    "category",
    "difficulty",
    "reasoning_depth",
    "supporting_fact_ids",
}


class GoldCorrection(Record):
    question_id: str
    expected_question_sha256: str
    expected_reference_sha256: str
    question: str | None = None
    reference_updates: dict[str, Any] = Field(default_factory=dict)
    findings: list[str]
    note: str


class CorrectionBundle(Record):
    version: str
    reviewer: str
    human_certified: bool = False
    conversation_sha256: dict[str, str]
    corrections: list[GoldCorrection]


def correction_summary(bundle: CorrectionBundle | None) -> dict[str, Any] | None:
    """Label-free provenance for public manifests and summaries."""
    if bundle is None:
        return None
    return {
        "version": bundle.version,
        "bundle_sha256": digest(bundle.model_dump(mode="json")),
        "questions_changed": len(bundle.corrections),
        "human_certified": False,
    }


def apply_gold_corrections(
    root: Path,
    datasets: dict[Split, Dataset],
    references: dict[Split, list[QuestionCandidate]],
) -> tuple[dict[Split, Dataset], dict[Split, list[QuestionCandidate]], CorrectionBundle | None]:
    conversations = {c.scenario_id: c for d in datasets.values() for c in d.conversations}
    path = root / CORRECTIONS_PATH
    if not path.exists():
        manifest = root / "datasets" / "MANIFEST.json"
        if manifest.exists():
            previous = json.loads(manifest.read_text())
            if (
                previous.get("gold_corrections")
                and len(conversations) >= previous["totals"]["scenarios"]
            ):
                raise ValueError("corrected release requires the private gold corrections bundle")
        return datasets, references, None
    bundle = CorrectionBundle.model_validate_json(path.read_bytes())
    if bundle.human_certified:
        raise ValueError("agent corrections cannot certify human approval")
    # Partial exports have a different scope and must not inherit full-release reviews.
    if not bundle.conversation_sha256.keys() <= conversations.keys():
        return datasets, references, None
    if any(
        digest(conversations[sid].model_dump(mode="json")) != expected
        for sid, expected in bundle.conversation_sha256.items()
    ):
        raise ValueError("gold corrections are stale: realized dialogue changed")
    questions = {q.question_id: q for d in datasets.values() for q in d.questions}
    gold = {g.question_id: g for refs in references.values() for g in refs}
    if questions.keys() != gold.keys() or len(gold) != sum(map(len, references.values())):
        raise ValueError("gold corrections require one reference per release question")
    ids = [entry.question_id for entry in bundle.corrections]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate gold correction")
    for entry in bundle.corrections:
        qid = entry.question_id
        if qid not in questions:
            raise ValueError(f"gold correction names an unknown question: {qid}")
        question, reference = questions[qid], gold[qid]
        if question.scenario_id not in bundle.conversation_sha256:
            raise ValueError(f"gold correction has no dialogue binding: {qid}")
        if (
            digest(question.model_dump(mode="json")) != entry.expected_question_sha256
            or digest(reference.model_dump(mode="json")) != entry.expected_reference_sha256
        ):
            raise ValueError(f"gold correction is stale: question/reference changed: {qid}")
        if not entry.reference_updates.keys() <= REFERENCE_FIELDS:
            raise ValueError(f"gold correction attempts an unsupported reference change: {qid}")
        if entry.question is not None:
            question = Question.model_validate(
                {**question.model_dump(), "question": entry.question}
            )
        reference = QuestionCandidate.model_validate(
            {**reference.model_dump(), **entry.reference_updates}
        )
        visible = {
            m.id
            for m in conversations[question.scenario_id].messages
            if m.turn <= question.evaluation_turn
            and (question.perspective is None or question.perspective in m.audience)
        }
        if not set(reference.required_evidence_ids) <= visible:
            raise ValueError(f"gold correction evidence outside question scope: {qid}")
        if reference.answerable and not (
            reference.supporting_fact_ids
            and set(reference.supporting_fact_ids) <= set(reference.accessible_fact_ids)
        ):
            raise ValueError(f"gold correction has inaccessible supporting facts: {qid}")
        questions[qid], gold[qid] = question, reference
    return (
        {
            split: data.model_copy(
                update={"questions": [questions[q.question_id] for q in data.questions]}
            )
            for split, data in datasets.items()
        },
        {split: [gold[g.question_id] for g in refs] for split, refs in references.items()},
        bundle,
    )
