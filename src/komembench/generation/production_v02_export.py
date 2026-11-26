"""Materialize the cumulative v0.2 release and audit every new question before retaining it.

v0.1 conversations, questions and references are copied from the archived v0.1 release: the
release the paid run was authorized against, or the one corrected release a recorded
``V01Rebase`` names. Only their release-prefixed IDs change (``RELEASE_PREFIX``). A new question is retained only when the realized dialogue supports it and every automatic check passes.
Retained means *auto-validated*: no new question is human-certified until a reviewer
signs it off through the review queue written here.
"""

import shutil
from collections import Counter
from dataclasses import asdict
from decimal import Decimal
from difflib import SequenceMatcher
from hashlib import sha256
from pathlib import Path
from statistics import median
from typing import Any, Literal

from pydantic import Field

from komembench.generation.budget import Ledger
from komembench.generation.gold_corrections import apply_gold_corrections, correction_summary
from komembench.generation.production import LocalDecision
from komembench.generation.production_export import V01_RELEASE
from komembench.generation.production_v02 import (
    AGENT_REVIEWS,
    CONFIG,
    RECOVERIES,
    V02_DIRECTORY,
    AcceptedV02Scene,
    SceneStatus,
    V01Rebase,
    v01_release_digest,
    v02_entries,
    verified_v01_rebase,
)
from komembench.generation.prompts import (
    PRODUCTION_V02_ASSESSMENT_PROMPT,
    PRODUCTION_V02_PROMPT,
    SONNET,
)
from komembench.generation.v02_question_reviews import (
    QUESTION_REVIEWS,
    REVIEWER,
    question_review,
)
from komembench.identifiers import release_id
from komembench.io import digest, read_jsonl, write_json, write_jsonl
from komembench.models import (
    Category,
    Conversation,
    Message,
    Question,
    QuestionCandidate,
    Record,
    Speaker,
    Split,
)
from komembench.planning.questions import construct_questions
from komembench.planning.v02 import (
    SPECIFICATION,
    TARGET_TOTAL_MESSAGES,
    TARGET_TOTAL_QUESTIONS,
    TARGET_TOTAL_SCENARIOS,
    V01_CATEGORY_BUCKET,
    V02World,
)
from komembench.planning.world import Plan, QuestionSpec, timeline
from komembench.validation.alignment import materialize, text_signature
from komembench.validation.dataset import (
    Dataset,
    Identity,
    load_dataset,
    validate_dataset,
    validate_splits,
)
from komembench.validation.quality import dialogue_diagnostics, dialogue_summary

RELEASE_SPLITS = ("dev", "test")


def reset_release(out: Path) -> None:
    """Empty a release's split directories and manifest.

    Tracked READMEs and anything else in ``out`` stay, since the release directory is
    ``datasets/``, which also holds the public example split.
    """
    (out / "MANIFEST.json").unlink(missing_ok=True)
    for split in RELEASE_SPLITS:
        if not (out / split).exists():
            continue
        for child in (out / split).iterdir():
            if child.name == "README.md":
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()


# Scenario-level ID prefixes that only recorded which release a scenario came from. The owner asked
# for one dataset without them (2026-11-24), so they are removed from every record the export writes.
# World plans, fingerprints, the v0.1 archive and private provenance keep the original IDs, so the
# paid-run scope and its authorization are unchanged.
def release_conversation(c: Conversation) -> Conversation:
    return c.model_copy(
        update={
            "scenario_id": release_id(c.scenario_id),
            "speakers": [s.model_copy(update={"id": release_id(s.id)}) for s in c.speakers],
            "messages": [
                m.model_copy(
                    update={
                        "id": release_id(m.id),
                        "speaker_id": release_id(m.speaker_id),
                        "audience": [release_id(a) for a in m.audience],
                    }
                )
                for m in c.messages
            ],
        }
    )


def release_question(q: Question) -> Question:
    perspective = release_id(q.perspective) if q.perspective else None
    return q.model_copy(
        update={"scenario_id": release_id(q.scenario_id), "perspective": perspective}
    )


def release_candidate(c: QuestionCandidate) -> QuestionCandidate:
    return c.model_copy(
        update={
            "required_evidence_ids": [release_id(i) for i in c.required_evidence_ids],
            "accessible_fact_ids": [release_id(i) for i in c.accessible_fact_ids],
            "supporting_fact_ids": [release_id(i) for i in c.supporting_fact_ids],
        }
    )


def release_identity(i: Identity) -> Identity:
    return i.model_copy(
        update={
            "scenario_id": release_id(i.scenario_id),
            "world_id": release_id(i.world_id),
            "entity_ids": [release_id(e) for e in i.entity_ids],
        }
    )


def release_dataset(d: Dataset) -> Dataset:
    renamed = Dataset(
        conversations=[release_conversation(c) for c in d.conversations],
        questions=[release_question(q) for q in d.questions],
        identities=[release_identity(i) for i in d.identities or []],
    )
    before = [c.scenario_id for c in d.conversations] + [
        m.id for c in d.conversations for m in c.messages
    ]
    after = [c.scenario_id for c in renamed.conversations]
    after += [m.id for c in renamed.conversations for m in c.messages]
    if len(set(after)) != len(set(before)):
        raise ValueError("removing release prefixes would merge two IDs")
    return renamed


V01_TEST_REFERENCES = Path(
    "production-v01/validation-audit/reviewed/test/provisional-references.jsonl"
)
LONG_RANGE_MIN_DISTANCE = 120
NEAR_DUPLICATE_RATIO = 0.92
# Primary skill for a question whose Gold correction moved it out of multi_hop.
BUCKET_SKILL = {
    "long_range": "A_long_range",
    "temporal_correction": "B_temporal",
    "character_knowledge": "E_character_knowledge",
    "korean_context": "F_korean_context",
}


class QuestionAudit(Record):
    """Private QA record for one planned v0.2 question."""

    question_id: str
    plan_question_id: str
    scenario_id: str
    split: Split
    bucket: str
    skills: list[str]
    kind: str
    status: Literal["retained", "withheld"]
    certification: Literal["auto_validated", "not_validated"]
    human_review: Literal["required"] = "required"
    reasons: list[str] = Field(default_factory=list)
    review_flags: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    evidence_distance: int | None = None
    difficulty_score: int
    difficulty: Literal["easy", "medium", "hard"]
    # Model review applied at export; never a human certification.
    agent_review: dict[str, Any] | None = None
    gold_correction: dict[str, Any] | None = None


def world_identity(world: Plan) -> Identity:
    b = world.blueprint
    return Identity(
        scenario_id=b.scenario_id,
        world_id=b.world_id,
        split=b.split,
        entity_ids=[e.id for e in b.entities],
        world_signature=digest([b.premise, sorted(e.name for e in b.entities)]),
    )


def materialize_v02(
    world: V02World, accepted: dict[str, AcceptedV02Scene]
) -> tuple[Conversation, dict[str, int], dict[str, list[str]]]:
    blueprint = world.plan.blueprint
    messages: list[Message] = []
    evidence: dict[str, list[str]] = {}
    cutoffs: dict[str, int] = {}
    for scene in blueprint.scenes:
        turns, mapped = materialize(world.plan, scene, accepted[scene.id].draft, len(messages) + 1)
        messages.extend(turns)
        evidence.update(mapped)
        cutoffs[scene.id] = len(messages)
    conversation = Conversation(
        scenario_id=blueprint.scenario_id,
        split=blueprint.split,
        messages=messages,
        speakers=[Speaker(id=e.id, name=e.name) for e in blueprint.entities if e.kind == "person"],
    )
    return conversation, cutoffs, evidence


def single(world: Plan, spec: QuestionSpec) -> Plan:
    blueprint = world.blueprint.model_copy(update={"questions": [spec]})
    return world.model_copy(update={"blueprint": blueprint})


def surfaces(candidate: QuestionCandidate, names: dict[str, str]) -> list[str]:
    values = [candidate.canonical_answer, *candidate.variants]
    out = []
    for value in values:
        if value is None:
            continue
        text = names.get(str(value), str(value))
        out.append(text_signature(text))
        if isinstance(value, int) and value >= 10_000 and value % 10_000 == 0:
            out.append(text_signature(f"{value // 10_000}만"))
    return [s for s in out if s]


def difficulty(world: V02World, spec: QuestionSpec, distance: int | None) -> tuple[int, str]:
    meta = world.meta[spec.id]
    score = max(0, meta.planned_hops - 1) * 2
    score += meta.corrections_in_chain + int(meta.perspective_bound)
    score += min(2, len(meta.distractor_entities)) + int(meta.temporal_dependency != "none")
    if distance is not None:
        score += 2 if distance >= 400 else 1 if distance >= 150 else 0
    return score, ("hard" if score >= 5 else "medium" if score >= 2 else "easy")


def audit_world(
    world: V02World,
    conversation: Conversation,
    cutoffs: dict[str, int],
    evidence: dict[str, list[str]],
) -> tuple[list[Question], list[QuestionCandidate], list[QuestionAudit]]:
    plan = world.plan
    blueprint = plan.blueprint
    states = timeline(blueprint)
    names = {e.id: e.name for e in blueprint.entities}
    messages = conversation.messages
    signatures = [text_signature(m.text) for m in messages]
    by_id = {m.id: m for m in messages}
    questions: list[Question] = []
    candidates: list[QuestionCandidate] = []
    reviews: list[QuestionAudit] = []
    seen: list[str] = []
    for planned in blueprint.questions:
        meta = world.meta[planned.id]
        review = question_review(planned.id)
        spec = planned
        if review is not None and (review.question or review.variants is not None):
            spec = planned.model_copy(
                update={
                    "text": review.question or planned.text,
                    "variants": list(review.variants)
                    if review.variants is not None
                    else planned.variants,
                }
            )
        cutoff = cutoffs[spec.scene_id]
        visible = [
            i
            for i, m in enumerate(messages[:cutoff])
            if spec.perspective is None or spec.perspective in m.audience
        ]
        reasons: list[str] = []
        flags: list[str] = []
        question = candidate = None
        try:
            built, gold = construct_questions(
                single(plan, spec), messages, cutoffs, evidence, opaque_ids=True
            )
            question, candidate = built[0], gold[0]
        except (KeyError, ValueError) as exc:
            reasons.append(f"unsupported by realized dialogue: {exc}")
        question_sig = text_signature(spec.text)
        distance = None
        if candidate is not None:
            answers = surfaces(candidate, names)
            if any(a in question_sig for a in answers if len(a) >= 2):
                reasons.append("question text states its answer")
            if candidate.answerable:
                distance = cutoff - max(by_id[mid].turn for mid in candidate.required_evidence_ids)
                cited = "".join(
                    signatures[by_id[m].turn - 1] for m in candidate.required_evidence_ids
                )
                if not any(a in cited for a in answers):
                    flags.append("answer is not stated verbatim in the cited evidence")
                if meta.planned_hops >= 2 and meta.anchor_names:
                    anchor = text_signature(meta.anchor_names[0])
                    if any(
                        anchor in signatures[i] and any(a in signatures[i] for a in answers)
                        for i in visible
                    ):
                        reasons.append("multi-hop shortcut: one message states anchor and answer")
                if meta.bucket == "long_range" and distance < LONG_RANGE_MIN_DISTANCE:
                    flags.append(f"short long-range distance: {distance} turns")
            else:
                hidden = [
                    states[spec.scene_id].facts[f].value
                    for f in spec.facts
                    if f in states[spec.scene_id].facts
                ]
                # Person names appear everywhere, so only literal values are leak-checked.
                hidden_values = [
                    text_signature(str(v)) for v in hidden if v is not None and str(v) not in names
                ]
                if meta.unanswerable_reason in {"outside_perspective", "not_yet_happened"} and any(
                    len(h) >= 2 and h in signatures[i] for h in hidden_values for i in visible
                ):
                    reasons.append("abstention leak: the withheld value appears before the cutoff")
                flags.append("abstention: confirm no realized message implies an answer")
        for anchor in meta.anchor_names:
            mark = text_signature(anchor.strip("‘’'"))
            if mark and not any(mark in signatures[i] for i in visible):
                (reasons if meta.bucket == "korean_context" else flags).append(
                    f"anchor never realized before the cutoff: {anchor}"
                )
        if question_sig in seen:
            reasons.append("duplicate question text in this scenario")
        elif any(
            SequenceMatcher(None, question_sig, other, autojunk=False).ratio()
            >= NEAR_DUPLICATE_RATIO
            for other in seen
        ):
            flags.append("near-duplicate wording in this scenario")
        seen.append(question_sig)
        if review is not None:
            reasons = [r for r in reasons if not r.startswith(review.waive)]
            if review.verdict == "drop":
                reasons.append(f"agent review: {review.note}")
        score, level = difficulty(world, spec, distance)
        question_id = f"kmb_q_{digest([blueprint.scenario_id, spec.id])[:24]}"
        retained = not reasons and question is not None and candidate is not None
        reviews.append(
            QuestionAudit(
                question_id=question_id,
                plan_question_id=spec.id,
                scenario_id=blueprint.scenario_id,
                split=blueprint.split,
                bucket=meta.bucket,
                skills=list(meta.skills),
                kind=meta.kind,
                status="retained" if retained else "withheld",
                certification="auto_validated" if retained else "not_validated",
                reasons=reasons,
                review_flags=flags,
                evidence_ids=candidate.required_evidence_ids if candidate else [],
                evidence_distance=distance,
                difficulty_score=score,
                difficulty=level,
                agent_review=(
                    {
                        "verdict": review.verdict,
                        "note": review.note,
                        "reviewer": REVIEWER,
                        "human_certified": False,
                    }
                    if review is not None
                    else None
                ),
            )
        )
        if retained:
            assert question is not None and candidate is not None
            questions.append(
                question.model_copy(
                    update={"question": f"[{world.spec.title}] {question.question}"}
                )
            )
            candidates.append(candidate.model_copy(update={"difficulty": level}))
    return questions, candidates, reviews


def certification_label(rebase: V01Rebase | None, corrections: dict[str, Any] | None) -> str:
    """One certification statement for the whole release, with no per-stage split."""
    label = (
        "provisional: model-generated dialogue with automatically validated questions; "
        "no question is human-certified"
    )
    if rebase is not None or corrections is not None:
        label += (
            "; some questions were corrected after owner-delegated agent reviews, "
            "with conversations unchanged"
        )
    return label


def file_hashes(root: Path) -> dict[str, str]:
    paths = [root / "README.md", *(p for s in RELEASE_SPLITS for p in (root / s).rglob("*"))]
    return {
        str(path.relative_to(root)): sha256(path.read_bytes()).hexdigest()
        for path in sorted(paths)
        if path.is_file() and "private" not in path.relative_to(root).parts
    }


def v02_cost_report(ledger: Ledger, accepted: dict[str, AcceptedV02Scene]) -> dict[str, Any]:
    data = ledger.read()
    entries = v02_entries(data)
    items = [item for entry in entries for item in entry.items]
    generation = [i for i in items if i.request.prompt_version == PRODUCTION_V02_PROMPT]
    assessment = [i for i in items if i.request.prompt_version == PRODUCTION_V02_ASSESSMENT_PROMPT]
    accepted_ids = {scene.request_id for scene in accepted.values()}

    def spend(rows: list[Any]) -> str:
        return str(sum((i.actual for i in rows), Decimal(0)))

    usage = Counter[str]()
    for item in items:
        if item.result and item.result.usage:
            usage["input_tokens"] += item.result.usage.input_tokens
            usage["output_tokens"] += item.result.usage.output_tokens
    return {
        "models": sorted({i.request.model for i in items}),
        "generation_requests": len(generation),
        "generation_usd": spend(generation),
        "assessment_requests": len(assessment),
        "assessment_usd": spend(assessment),
        "discarded_generation_requests": sum(
            i.request.custom_id not in accepted_ids for i in generation
        ),
        "retried_scenes": len({i.request.scene_key for i in generation if i.request.attempt > 1}),
        "v02_usd": spend(items),
        "project_cumulative_usd": str(data.actual),
        "pending_usd": str(data.pending),
        **usage,
    }


def export_v02(
    root: Path,
    ledger: Ledger,
    worlds: list[V02World],
    accepted: dict[str, AcceptedV02Scene],
    status: dict[str, SceneStatus],
    *,
    release: Path | None = None,
) -> dict[str, Any]:
    """Write the cumulative release, private gold, QA records and the human review queue."""
    state = ledger.directory / V02_DIRECTORY
    private = state / "private"
    base = root / V01_RELEASE
    target = release or root / "datasets"
    if target.resolve().is_relative_to(base.resolve()):
        raise ValueError("the v0.2 release must not be written over the v0.1 archive")
    v01_digest = v01_release_digest(root)
    rebase = verified_v01_rebase(root)
    v01 = {
        split: load_dataset(base / split.value, include_gold=False)
        for split in (Split.DEV, Split.TEST)
    }
    v01_identities = {
        split: read_jsonl(base / split.value / "private" / "identities.jsonl", Identity)
        for split in (Split.DEV, Split.TEST)
    }
    v01_speakers = {
        s.name
        for split in (Split.DEV, Split.TEST)
        for c in v01[split].conversations
        for s in c.speakers
    }
    complete: list[V02World] = []
    incomplete: dict[str, list[str]] = {}
    new_conversations: list[Conversation] = []
    new_questions: list[Question] = []
    new_candidates: list[QuestionCandidate] = []
    reviews: list[QuestionAudit] = []
    alignments: dict[str, dict[str, list[str]]] = {}
    for world in worlds:
        missing = [s.id for s in world.plan.blueprint.scenes if s.id not in accepted]
        if missing:
            incomplete[world.plan.blueprint.scenario_id] = missing
            continue
        conversation, cutoffs, evidence = materialize_v02(world, accepted)
        reused = v01_speakers & {s.name for s in conversation.speakers}
        if reused:
            raise ValueError(f"{conversation.scenario_id}: v0.1 speaker names reused {reused}")
        questions, candidates, audited = audit_world(world, conversation, cutoffs, evidence)
        complete.append(world)
        new_conversations.append(conversation)
        new_questions.extend(questions)
        new_candidates.extend(candidates)
        reviews.extend(audited)
        alignments[conversation.scenario_id] = evidence
    split_data: dict[Split, Dataset] = {}
    for split in (Split.DEV, Split.TEST):
        ids = {c.scenario_id for c in new_conversations if c.split == split}
        split_data[split] = Dataset(
            conversations=[
                *v01[split].conversations,
                *(c for c in new_conversations if c.scenario_id in ids),
            ],
            questions=[*v01[split].questions, *(q for q in new_questions if q.scenario_id in ids)],
            identities=[
                *v01_identities[split],
                *(world_identity(w.plan) for w in complete if w.plan.blueprint.split == split),
            ],
        )
    split_data = {split: release_dataset(d) for split, d in split_data.items()}
    dev_new = {c.scenario_id for c in new_conversations if c.split == Split.DEV}
    test_refs_path = ledger.directory / V01_TEST_REFERENCES
    split_gold = {
        Split.DEV: [
            *read_jsonl(base / "dev" / "private" / "provisional-gold.jsonl", QuestionCandidate),
            *(
                c
                for c, q in zip(new_candidates, new_questions, strict=True)
                if q.scenario_id in dev_new
            ),
        ],
        Split.TEST: [
            *(read_jsonl(test_refs_path, QuestionCandidate) if test_refs_path.exists() else []),
            *(
                c
                for c, q in zip(new_candidates, new_questions, strict=True)
                if q.scenario_id not in dev_new
            ),
        ],
    }
    split_gold = {
        split: [release_candidate(c) for c in candidates]
        for split, candidates in split_gold.items()
    }
    split_data, split_gold, corrections = apply_gold_corrections(root, split_data, split_gold)
    correction_info = correction_summary(corrections)
    errors: list[str] = []
    flags: list[str] = []
    for split, dataset in split_data.items():
        quality = validate_dataset(dataset)
        errors += [f"{split.value}: {e}" for e in quality.errors]
        flags += [f"{split.value}: {f}" for f in quality.review_flags]
    examples = load_dataset(root / "datasets" / "examples")
    split_audit = validate_splits([split_data[Split.DEV], split_data[Split.TEST], examples])
    errors += split_audit.errors
    flags += split_audit.review_flags
    if v01_release_digest(root) != v01_digest:
        errors.append("the v0.1 release changed during export")
    if errors:
        raise ValueError(f"v0.2 release validation failed: {errors[:20]}")
    totals = {
        "scenarios": sum(len(d.conversations) for d in split_data.values()),
        "messages": sum(len(c.messages) for d in split_data.values() for c in d.conversations),
        "questions": sum(len(d.questions) for d in split_data.values()),
    }
    final = not incomplete and totals["scenarios"] == TARGET_TOTAL_SCENARIOS
    final = final and totals["messages"] == TARGET_TOTAL_MESSAGES
    blockers = []
    if incomplete:
        blockers.append(f"{len(incomplete)} scenarios have unaccepted scenes")
    if totals["questions"] < TARGET_TOTAL_QUESTIONS:
        blockers.append(
            f"only {totals['questions']} retained questions; target {TARGET_TOTAL_QUESTIONS}"
        )
    out = target if final else state / "partial"
    reset_release(out)
    for split, dataset in split_data.items():
        write_jsonl(out / split.value / "conversations.jsonl", dataset.conversations)
        write_jsonl(out / split.value / "questions.jsonl", dataset.questions)
        write_jsonl(out / split.value / "private" / "identities.jsonl", dataset.identities or [])
    write_jsonl(out / "dev" / "private" / "provisional-gold.jsonl", split_gold[Split.DEV])
    write_jsonl(private / "test-provisional-references.jsonl", split_gold[Split.TEST])
    reviews = [
        r.model_copy(
            update={
                "scenario_id": release_id(r.scenario_id),
                "evidence_ids": [release_id(i) for i in r.evidence_ids],
            }
        )
        for r in reviews
    ]
    if corrections is not None:
        corrected = {entry.question_id: entry for entry in corrections.corrections}
        gold_by_id = {c.question_id: c for candidates in split_gold.values() for c in candidates}
        question_by_id = {q.question_id: q for d in split_data.values() for q in d.questions}
        message_turns = {
            m.id: m.turn for d in split_data.values() for c in d.conversations for m in c.messages
        }
        for record in reviews:
            if record.question_id not in corrected:
                continue
            candidate = gold_by_id[record.question_id]
            question = question_by_id[record.question_id]
            old_distance = record.evidence_distance
            record.evidence_ids = candidate.required_evidence_ids
            record.evidence_distance = (
                question.evaluation_turn - max(message_turns[i] for i in record.evidence_ids)
                if record.evidence_ids
                else None
            )
            record.difficulty = candidate.difficulty
            record.gold_correction = {
                "version": corrections.version,
                "reviewer": corrections.reviewer,
                "human_certified": False,
                "findings": corrected[record.question_id].findings,
                "note": corrected[record.question_id].note,
            }
            if candidate.category.value != "multi_hop" and record.bucket == "multi_hop":
                original = next(c for c in new_candidates if c.question_id == record.question_id)
                old_band = (
                    2
                    if old_distance is not None and old_distance >= 400
                    else int(old_distance is not None and old_distance >= 150)
                )
                distance = record.evidence_distance
                new_band = (
                    2
                    if distance is not None and distance >= 400
                    else int(distance is not None and distance >= 150)
                )
                record.difficulty_score += (
                    2 * (candidate.reasoning_depth - original.reasoning_depth) + new_band - old_band
                )
                if candidate.category is Category.TEMPORAL:
                    # F13 rewrote the question itself into a one-hop state_before recall.
                    record.bucket = "temporal_correction"
                    record.skills = ["B"]
                    record.kind = "state_before"
                else:
                    # A relabelled chain keeps its question text, so its kind stays.
                    record.bucket = V01_CATEGORY_BUCKET[candidate.category]
                    record.skills = [BUCKET_SKILL[record.bucket]]
    write_jsonl(private / "question-qa.jsonl", reviews)
    queue = sorted(
        reviews,
        key=lambda r: (r.status == "retained", not r.review_flags, r.scenario_id, r.question_id),
    )
    write_jsonl(private / "review-queue.jsonl", queue)
    write_json(
        private / "provenance.json",
        {
            "specification": SPECIFICATION,
            "v01_release_digest": v01_digest,
            "v01_rebase": asdict(rebase) if rebase else None,
            "gold_corrections": correction_info,
            "world_plan_hashes": {w.plan.blueprint.scenario_id: w.plan.fingerprint for w in worlds},
            "thread_plan_hashes": {
                w.plan.blueprint.scenario_id: [t.fingerprint for t in w.threads] for w in worlds
            },
            "event_alignment": alignments,
            "scenes": {
                scene_id: scene.model_dump(mode="json", exclude={"draft"})
                for scene_id, scene in sorted(accepted.items())
            },
            "scene_status": {k: v.model_dump(mode="json") for k, v in sorted(status.items())},
            "private_question_metadata": {
                w.plan.blueprint.scenario_id: {
                    k: m.model_dump(mode="json") for k, m in w.meta.items()
                }
                for w in worlds
            },
        },
    )
    retained = [r for r in reviews if r.status == "retained"]
    scene_counts = Counter(s.status for s in status.values())
    naturalness = [s.assessment["korean_naturalness"] for s in accepted.values()]
    local_failures: Counter[str] = Counter()
    for path in sorted((state / "validation").glob("*.json")):
        for issue in LocalDecision.model_validate_json(path.read_bytes()).issues:
            local_failures[issue.split(": ", 1)[-1][:60]] += 1
    summary = {
        "gold_corrections": correction_info,
        "specification": SPECIFICATION,
        "status": "auto_validated_complete" if final and not blockers else "blocked_partial",
        "release_directory": str(out),
        "blockers": blockers,
        "totals": totals,
        "split_counts": {
            split.value: {
                "scenarios": len(d.conversations),
                "messages": sum(len(c.messages) for c in d.conversations),
                "questions": len(d.questions),
            }
            for split, d in split_data.items()
        },
        "provenance_counts": {
            "v01_preserved_messages": sum(
                len(c.messages) for s in (Split.DEV, Split.TEST) for c in v01[s].conversations
            ),
            "v01_preserved_questions": sum(len(v01[s].questions) for s in (Split.DEV, Split.TEST)),
            "v02_generated_messages": sum(len(c.messages) for c in new_conversations),
            "v02_candidate_questions": sum(len(w.meta) for w in worlds),
            "v02_auto_validated_questions": len(retained),
            "v02_withheld_questions": len(reviews) - len(retained),
            "human_certified_questions": 0,
        },
        "v01_rebase": asdict(rebase) if rebase else None,
        "v02_question_buckets": dict(Counter(r.bucket for r in retained)),
        "v02_withheld_reasons": dict(
            Counter(reason.split(":")[0] for r in reviews for reason in r.reasons).most_common()
        ),
        "v02_review_flags": dict(
            Counter(flag.split(":")[0] for r in reviews for flag in r.review_flags).most_common()
        ),
        "v02_difficulty": dict(Counter(r.difficulty for r in retained)),
        "evidence_distance_median": median(
            [r.evidence_distance for r in retained if r.evidence_distance is not None] or [0]
        ),
        "scenes": dict(scene_counts),
        "incomplete_scenarios": incomplete,
        "machine_naturalness_median": median(naturalness) if naturalness else None,
        "scenes_flagged_for_review": sum(s.status == "review" for s in accepted.values()),
        "targeted_recoveries": {
            scene_id: {
                "extra_attempts": r.extra_attempts,
                "guidance": list(r.guidance),
                "assessor_note": r.assessor_note,
                "revision": (
                    {
                        "from_attempt": r.revision.from_attempt,
                        "guidance": list(r.revision.guidance),
                        "assessor_note": r.revision.assessor_note,
                    }
                    if r.revision
                    else None
                ),
                "attempts": len(status[scene_id].attempts) if scene_id in status else 0,
                "final_status": status[scene_id].status if scene_id in status else None,
            }
            for scene_id, r in RECOVERIES.items()
        },
        "agent_reviews": {
            scene_id: {
                "request_id": r.request_id,
                "reviewer": r.reviewer,
                "findings": r.findings,
                "human_certified": False,
                "final_status": status[scene_id].status if scene_id in status else None,
            }
            for scene_id, r in AGENT_REVIEWS.items()
        },
        "agent_question_reviews": {
            "reviewer": REVIEWER,
            "human_certified": False,
            "applied": dict(
                Counter(
                    f"{r.agent_review['verdict']}:{r.status}" for r in reviews if r.agent_review
                )
            ),
            "planned": len(QUESTION_REVIEWS),
        },
        "local_validation_failures": dict(local_failures.most_common(15)),
        "dataset_review_flags": flags,
        "dialogue_quality": {
            "v01": dialogue_summary(
                [
                    dialogue_diagnostics(c)
                    for s in (Split.DEV, Split.TEST)
                    for c in v01[s].conversations
                ]
            ),
            "v02": dialogue_summary([dialogue_diagnostics(c) for c in new_conversations]),
        },
        "generation": {
            "model": SONNET,
            "sonnet_share": 1.0,
            "config": CONFIG.model_dump(mode="json"),
            "scene_prompt": PRODUCTION_V02_PROMPT,
            "assessment_prompt": PRODUCTION_V02_ASSESSMENT_PROMPT,
            "assessment_note": "Sonnet assesses Sonnet output; it is an automated filter, not independent review.",
        },
        "cost": v02_cost_report(ledger, accepted),
    }
    write_json(
        out / "MANIFEST.json",
        {
            "dataset_version": "v0.2",
            "schema_version": "0.1",
            "specification": SPECIFICATION,
            "status": summary["status"],
            "totals": totals,
            "split_counts": summary["split_counts"],
            # One dataset: the per-stage counts and the archive digests stay in the private
            # summary and provenance, which rebuilds and audits still check.
            "provenance_counts": {
                "generated_messages": totals["messages"],
                "released_questions": totals["questions"],
                # As in the private summary: no question is human-certified at export.
                "human_certified_questions": 0,
            },
            "certification": certification_label(rebase, correction_info),
            "gold_corrections": correction_info,
            "release_ids": "scenario, speaker, message, world, entity and fact IDs carry no "
            "generation-stage prefix; private provenance keeps the original IDs",
            "files": file_hashes(out),
        },
    )
    write_json(state / "summary.json", summary)
    return summary
