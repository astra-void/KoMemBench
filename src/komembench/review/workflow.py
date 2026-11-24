"""Load existing audited candidates and retain explicit, revision-bound human actions."""

import json
import os
import random
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, StrictInt

from komembench.evaluation.baselines import permitted_messages
from komembench.generation.production_export import V01_RELEASE
from komembench.io import digest, read_jsonl
from komembench.models import ID, Question, QuestionCandidate, Record
from komembench.review.checks import CATEGORY_HELP, CHECK_VERSION, diagnose
from komembench.validation.dataset import Dataset, load_dataset, validate_dataset, validate_splits


class SaveRequest(Record):
    question_id: ID
    reviewer: Annotated[str, Field(min_length=1, max_length=80)]
    artifact_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    revision: Annotated[StrictInt, Field(ge=0)]
    action: Literal["draft", "approve", "reject", "unsure"]
    notes: Annotated[str, Field(max_length=4000)] = ""


class ConflictError(ValueError):
    """A second window or changed artifact invalidated the submitted revision."""


class ReviewStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(path.parent, 0o700)
        self.path = path
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, question_id TEXT NOT NULL, artifact_hash TEXT NOT NULL,
                reviewer_key TEXT NOT NULL, reviewer TEXT NOT NULL, revision INTEGER NOT NULL,
                action TEXT NOT NULL, decision TEXT, notes TEXT NOT NULL,
                created_at TEXT NOT NULL, decision_at TEXT,
                UNIQUE(question_id, artifact_hash, reviewer_key, revision))""")
        os.chmod(path, 0o600)

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def latest(self, question_id: str, artifact_hash: str) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [
                dict(row)
                for row in db.execute(
                    """
                SELECT * FROM events WHERE id IN (
                    SELECT MAX(id) FROM events WHERE question_id=? AND artifact_hash=?
                    GROUP BY reviewer_key) ORDER BY id
                """,
                    (question_id, artifact_hash),
                )
            ]

    def save(self, request: SaveRequest) -> dict[str, Any]:
        key = request.reviewer.casefold()
        timestamp = datetime.now(UTC).isoformat()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                """SELECT * FROM events
                WHERE question_id=? AND artifact_hash=? AND reviewer_key=?
                ORDER BY revision DESC LIMIT 1""",
                (request.question_id, request.artifact_hash, key),
            ).fetchone()
            revision = previous["revision"] if previous else 0
            if revision != request.revision:
                raise ConflictError(
                    "다른 창에서 먼저 저장했습니다. 메모를 복사한 뒤 문항을 다시 열어 주세요."
                )
            decision = (
                (previous["decision"] if previous else None)
                if request.action == "draft"
                else request.action
            )
            decision_at = (
                (previous["decision_at"] if previous else None)
                if request.action == "draft"
                else timestamp
            )
            cursor = db.execute(
                """INSERT INTO events
                (question_id, artifact_hash, reviewer_key, reviewer, revision,
                 action, decision, notes, created_at, decision_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    request.question_id,
                    request.artifact_hash,
                    key,
                    request.reviewer,
                    revision + 1,
                    request.action,
                    decision,
                    request.notes,
                    timestamp,
                    decision_at,
                ),
            )
            row = db.execute("SELECT * FROM events WHERE id=?", (cursor.lastrowid,)).fetchone()
            assert row is not None
            return dict(row)


def load_working_set(root: Path) -> tuple[Dataset, list[QuestionCandidate], set[str]]:
    audit = root / ".komembench/production-v01/validation-audit/reviewed"
    datasets = []
    candidates = []
    changed: set[str] = set()
    original_path = root / ".komembench/production-v01/private/question-candidates.jsonl"
    original = {c.question_id: c for c in read_jsonl(original_path, QuestionCandidate)}
    for split in ("dev", "test"):
        data = load_dataset(root / V01_RELEASE / split, include_gold=False)
        quality = validate_dataset(data)
        if quality.errors:
            raise ValueError(f"{split}: dataset validation failed: {quality.errors}")
        audited_questions = read_jsonl(audit / split / "questions.jsonl", Question)
        if data.questions != audited_questions:
            raise ValueError(f"{split}: published questions differ from the audited working set")
        refs = read_jsonl(audit / split / "provisional-references.jsonl", QuestionCandidate)
        ids = {q.question_id for q in data.questions}
        if len(refs) != len(ids) or {c.question_id for c in refs} != ids:
            raise ValueError(f"{split}: candidate/question IDs must match exactly")
        if split == "dev":
            current = read_jsonl(
                root / V01_RELEASE / "dev/private/provisional-gold.jsonl", QuestionCandidate
            )
            # The later correction audit added two necessary context citations.
            # The current private Dev references are the evaluation source of truth.
            if len(current) != len(ids) or {c.question_id for c in current} != ids:
                raise ValueError("Dev provisional reference/question IDs must match exactly")
            before = {c.question_id: c for c in refs}
            changed.update(c.question_id for c in current if before[c.question_id] != c)
            refs = current
        for candidate in refs:
            previous = original.get(candidate.question_id)
            if previous is None or previous != candidate:
                changed.add(candidate.question_id)
        original_questions = (
            root / f".komembench/production-v01/validation-audit/original-{split}-questions.jsonl"
        )
        if original_questions.exists():
            prior = {q.question_id: q for q in read_jsonl(original_questions, Question)}
            changed.update(q.question_id for q in data.questions if prior.get(q.question_id) != q)
        datasets.append(data)
        candidates.extend(refs)
    split_quality = validate_splits(datasets)
    if split_quality.errors or split_quality.review_flags:
        raise ValueError(
            f"split validation failed: {split_quality.errors + split_quality.review_flags}"
        )
    return (
        Dataset(
            conversations=[c for d in datasets for c in d.conversations],
            questions=[q for d in datasets for q in d.questions],
        ),
        candidates,
        changed,
    )


class ReviewWorkflow:
    def __init__(
        self,
        data: Dataset,
        candidates: list[QuestionCandidate],
        store: ReviewStore,
        changed: set[str] | None = None,
    ):
        self.data = data
        self.store = store
        self.questions = {q.question_id: q for q in data.questions}
        self.conversations = {c.scenario_id: c for c in data.conversations}
        self.candidates = {c.question_id: c for c in candidates}
        if (
            len(self.candidates) != len(candidates)
            or self.candidates.keys() != self.questions.keys()
        ):
            raise ValueError("candidate/question IDs must match exactly")
        self.hashes = {}
        self.diagnostics = {}
        for question in data.questions:
            candidate = self.candidates[question.question_id]
            conversation = self.conversations[question.scenario_id]
            self.hashes[question.question_id] = digest(
                [
                    CHECK_VERSION,
                    question.model_dump(mode="json"),
                    candidate.model_dump(mode="json"),
                    conversation.model_dump(mode="json"),
                ]
            )
            self.diagnostics[question.question_id] = diagnose(
                conversation,
                question,
                candidate,
                prior_changed=question.question_id in (changed or set()),
            )

    @classmethod
    def from_repository(cls, root: Path) -> "ReviewWorkflow":
        data, candidates, changed = load_working_set(root)
        workflow = cls(
            data, candidates, ReviewStore(root / ".komembench/gold-review/reviews.sqlite3"), changed
        )
        workflow.apply_audit_followups(root)
        return workflow

    def apply_audit_followups(self, root: Path) -> None:
        """Use existing follow-up flags without leaking their unrestricted prose."""
        audit = root / ".komembench/production-v01/validation-audit"
        scenes_path = audit / "scene-dispositions.json"
        followup_ids: set[str] = set()
        if scenes_path.exists():
            scenes = json.loads(scenes_path.read_text(encoding="utf-8"))
            followup_ids = {
                mid
                for scene in scenes.get("scenes", [])
                if scene.get("follow_up")
                for mid in scene.get("message_ids", [])
            }
        correction_ids: set[str] = set()
        for path in sorted((audit / "corrections").glob("*/manifest.json")):
            correction = json.loads(path.read_text(encoding="utf-8"))
            for change in correction.get("changes", []):
                correction_ids.update(change.get("revalidated_question_ids", []))
                if change.get("question_id"):
                    correction_ids.add(change["question_id"])
        for ident, candidate in self.candidates.items():
            if set(candidate.required_evidence_ids) & followup_ids or ident in correction_ids:
                diag = self.diagnostics[ident]
                diag["risk"] += 60
                diag["auto_clear"] = False
                diag["reasons"].insert(0, "기존 감사의 후속 확인 대상")

    def states(self, question_id: str, reviewer: str) -> dict[str, Any]:
        rows = self.store.latest(question_id, self.hashes[question_id])
        mine = next((r for r in rows if r["reviewer_key"] == reviewer.strip().casefold()), None)
        decisions = [r for r in rows if r["decision"] is not None]
        return {
            "mine": mine,
            "human_disagreement": len({r["decision"] for r in decisions}) > 1,
            "reviews": [
                {
                    "reviewer": r["reviewer"],
                    "decision": r["decision"],
                    "decision_at": r["decision_at"],
                }
                for r in decisions
            ],
        }

    def queue(
        self, reviewer: str = "", mode: str = "pending", *, seed: int = 42, sample_size: int = 10
    ) -> dict[str, Any]:
        rows = []
        totals = {"approve": 0, "reject": 0, "unsure": 0, "pending": 0}
        for question in self.data.questions:
            ident = question.question_id
            diag = self.diagnostics[ident]
            state = self.states(ident, reviewer)
            decision = state["mine"]["decision"] if state["mine"] else None
            totals[decision or "pending"] += 1
            rows.append(
                {
                    "question_id": ident,
                    "question": question.question,
                    "split": self.conversations[question.scenario_id].split.value,
                    "decision": decision,
                    "risk": diag["risk"],
                    "reasons": [
                        *(["검토자 판단 불일치"] if state["human_disagreement"] else []),
                        *diag["reasons"],
                    ],
                    "human_disagreement": state["human_disagreement"],
                    "auto_clear": diag["auto_clear"],
                    "disagreement": diag["disagreement"],
                }
            )
        rows.sort(key=lambda r: (-int(r["human_disagreement"]), -r["risk"], r["question_id"]))
        if mode == "pending":
            rows = [r for r in rows if r["decision"] is None]
        elif mode == "attention":
            rows = [
                r for r in rows if r["decision"] in ("reject", "unsure") or r["human_disagreement"]
            ]
        elif mode == "sample":
            rows = [r for r in rows if r["auto_clear"]]
            rows = random.Random(seed).sample(rows, min(sample_size, len(rows)))
        elif mode != "all":
            raise ValueError("unknown queue mode")
        return {
            "rows": rows,
            "totals": totals,
            "total": len(self.questions),
            "auto_clear_count": sum(d["auto_clear"] for d in self.diagnostics.values()),
            "sample_seed": seed if mode == "sample" else None,
        }

    def detail(self, question_id: str, reviewer: str = "") -> dict[str, Any]:
        question = self.questions[question_id]
        candidate = self.candidates[question_id]
        conversation = self.conversations[question.scenario_id]
        visible = permitted_messages(conversation, question)
        names = {s.id: s.name for s in conversation.speakers}
        diag = self.diagnostics[question_id]
        required = set(candidate.required_evidence_ids)
        anchors = [m.turn for m in visible if m.id in required]
        if not anchors:
            anchors = [r["turn"] for r in diag["checks"]["alternatives"]["alternatives"]]
            anchors += [m.turn for m in visible if m.id in diag["blind_evidence_ids"]]
            anchors += [m.turn for m in visible[-4:]]
        context = [m for m in visible if any(abs(m.turn - turn) <= 3 for turn in anchors)]

        def message_row(message: Any) -> dict[str, Any]:
            return {
                "id": message.id,
                "turn": message.turn,
                "text": message.text,
                "speaker": names[message.speaker_id],
                "timestamp": message.timestamp.isoformat(),
                "is_evidence": message.id in required,
            }

        if candidate.answerable:
            references = ", ".join(
                f"{names[m.speaker_id]}의 {m.turn}번 발화" for m in visible if m.id in required
            )
            answer_text = (
                " · ".join(candidate.canonical_answer)
                if isinstance(candidate.canonical_answer, list)
                else str(candidate.canonical_answer)
            )
            explanation = (
                f"‘{answer_text}’을 답으로 제안한 근거는 {references or '허용 범위 안에서 찾을 수 없습니다'}입니다. "
                + (
                    "독립 규칙 추출도 같은 답을 찾았습니다. "
                    if diag["checks"]["evidence"]["status"] == "pass"
                    else "현재 자동 검사만으로 이 근거가 충분하다고 확정하지 못했습니다. "
                )
                + (
                    "여러 발화의 내용을 연결해 얻은 제안이므로, 중간 연결에 빠진 정보가 없는지 확인해 주세요. "
                    if candidate.reasoning_depth > 1
                    else "아래 원문에서 답이 질문의 대상에 대한 말인지 확인해 주세요. "
                )
                + "근거와 제안 답이 맞지 않으면 거절하거나 ‘잘 모르겠음’을 선택해 주세요."
            )
        else:
            explanation = (
                "현재 제안은 ‘이 시점·관점의 대화만으로는 답을 정할 수 없다’입니다. "
                "대화에 정보가 없거나 여러 해석이 가능할 수 있습니다. "
                "아래 관련 대사와 ‘허용 대화 전체’를 읽고, 답을 정할 단서가 정말 없는지 확인해 주세요. "
                "근거 대사가 비어 있다는 사실만으로 ‘답할 수 없음’이 증명되지는 않습니다."
            )
            if diag["checks"]["alternatives"]["alternatives"]:
                explanation += " 규칙 검색에서 가능한 답 표현을 발견했으므로, 다른 물건에 대한 말인지 실제 답인지 특히 확인해 주세요."
        return {
            "question_id": question_id,
            "artifact_hash": self.hashes[question_id],
            "question": question.question,
            "evaluation_turn": question.evaluation_turn,
            "cutoff_timestamp": next(
                m.timestamp.isoformat()
                for m in conversation.messages
                if m.turn == question.evaluation_turn
            ),
            "perspective": names[question.perspective]
            if question.perspective
            else "관찰자 (해당 시점까지의 전체 대화)",
            "split": conversation.split.value,
            "answerable": candidate.answerable,
            "answer": candidate.canonical_answer,
            "variants": candidate.variants,
            "explanation": explanation,
            "reading_tip": CATEGORY_HELP.get(
                candidate.category.value,
                "답과 질문의 대상이 같은지, 실제로 단정할 수 있는지 보세요.",
            ),
            "diagnostics": diag,
            "evidence": [message_row(m) for m in visible if m.id in required],
            "context": [message_row(m) for m in context],
            "dialogue": [message_row(m) for m in visible],
            **self.states(question_id, reviewer),
        }

    def save(self, request: SaveRequest) -> dict[str, Any]:
        if request.question_id not in self.questions:
            raise ValueError("unknown question")
        if request.artifact_hash != self.hashes[request.question_id]:
            raise ConflictError("문항이나 대화가 바뀌었습니다. 새로 고침 후 다시 검토해 주세요.")
        return self.store.save(request)

    def public_summary(self, reviewer: str = "") -> dict[str, Any]:
        # Explicit allowlist: never include labels, notes, identities, or per-question decisions.
        queue = self.queue(reviewer, "all")
        return {
            "questions": queue["total"],
            "review_decisions": queue["totals"],
            "certified_gold_created": False,
            "scope": "owner review; independent blind certification remains required",
        }


def summary_json(workflow: ReviewWorkflow) -> str:
    return json.dumps(
        {
            "questions": len(workflow.questions),
            "automatically_clear": sum(d["auto_clear"] for d in workflow.diagnostics.values()),
            "needs_review": sum(not d["auto_clear"] for d in workflow.diagnostics.values()),
            "human_approvals_created": 0,
        },
        ensure_ascii=False,
    )
