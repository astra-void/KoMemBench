"""Prepare two independent, unanswered review passes for a frozen release."""

import json
from pathlib import Path
from typing import Any

from komembench.generation.question_review import QuestionChecks, question_packet
from komembench.io import atomic_text, digest, write_json, write_jsonl
from komembench.models import QuestionCandidate
from komembench.privacy import require_private_destination
from komembench.validation.dataset import Dataset, validate_dataset


def prepare_blind_review(
    data: Dataset, references: list[QuestionCandidate], destination: Path
) -> dict[str, Any]:
    """Write blind inputs and blank forms; create no decisions or certification."""
    require_private_destination(destination, "blind review materials")
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("blind review destination must be empty")
    unlabelled = data.model_copy(update={"gold": None})
    quality = validate_dataset(unlabelled, references=references)
    if quality.errors:
        raise ValueError(f"blind review requires valid inputs: {quality.errors[:5]}")
    artifact = digest(
        {
            "data": unlabelled.model_dump(mode="json"),
            "references": [g.model_dump(mode="json") for g in references],
        }
    )
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    blind = destination / "blind"
    blind.mkdir(mode=0o700)
    # question_packet applies the same cutoff and perspective filter as generation review.
    # Stream each question so a 570-question release does not retain duplicate full views in RAM.
    with (blind / "questions.jsonl").open("w", encoding="utf-8") as handle:
        for question in data.questions:
            subset = unlabelled.model_copy(update={"questions": [question]})
            row = question_packet(subset, [], blind=True)[0]
            conversation = next(
                c for c in data.conversations if c.scenario_id == question.scenario_id
            )
            present = {m["speaker_id"] for m in row["permitted_dialogue"]}
            row["speakers"] = [s.model_dump() for s in conversation.speakers if s.id in present]
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    observations: dict[str, Any] = {
        q.question_id: {
            "answerable": None,
            "answer": None,
            "evidence_supported": None,
            "evidence_message_ids": [],
            "checks": {name: None for name in QuestionChecks.model_fields},
            "notes": None,
        }
        for q in data.questions
    }
    for role in ("primary", "independent"):
        write_json(
            blind / f"{role}.template.json",
            {
                "reviewer": None,
                "reviewed_at": None,
                "observations": observations,
            },
        )
    write_json(
        destination / "organizer" / "review.template.json",
        {
            "artifact_hash": artifact,
            "reviewer": None,
            "reviewer_kind": "human",
            "notes": None,
            "approved_question_ids": [],
            "primary": None,
            "independent": None,
            "adjudication": None,
        },
    )
    write_jsonl(destination / "organizer" / "candidates.jsonl", references)
    atomic_text(
        blind / "READ_FIRST_KO.md",
        """# 독립 블라인드 검토

두 검토자는 서로의 답과 제안 정답을 보지 않고 각자 질문에 답합니다.
primary 또는 independent 양식 하나씩 따로 사용하세요. 이름과 실제 검토 시각을 기록합니다.
questions.jsonl의 permitted_dialogue만 사용하며, 이후 발화나 다른 인물의 대화를 추가로 읽지 않습니다.
답할 수 있으면 답과 충분한 메시지 ID를, 확정할 수 없으면 답할 수 없다는 판단과 이유를 적습니다.
빈칸은 미검토 상태입니다. 입력되지 않은 판단을 승인이나 기권으로 해석하지 않습니다.

첫 풀이를 저장한 다음 주최자가 제안 답안을 공개하는 두 번째 단계로 넘어갑니다.
제안 변형끼리의 일관성 등 checks는 필요한 자료를 본 후 기록하세요.
주최자는 두 원본을 그대로 보관하고 불일치는 별도 검토자가 조정합니다.
변경된 질문·대사·참조에는 이전 artifact의 승인을 적용하지 않습니다.
이 디렉터리만 검토자에게 전달하고 organizer 디렉터리는 전달하지 않습니다.
""",
    )
    result = {
        "artifact_hash": artifact,
        "questions": len(data.questions),
        "status": "awaiting_two_independent_human_reviews",
        "human_approvals_created": 0,
        "reference_certification": "not_human_reviewed",
    }
    write_json(destination / "manifest.json", result)
    for path in destination.rglob("*"):
        path.chmod(0o700 if path.is_dir() else 0o600)
    return result
