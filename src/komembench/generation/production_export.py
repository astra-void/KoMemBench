"""Materialize provisional v0.1 splits and keep evidence and audit records private."""

from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from komembench.generation.budget import Ledger
from komembench.generation.production import AcceptedScene, LocalDecision, production_entries
from komembench.generation.prompts import (
    HAIKU,
    PRODUCTION_ASSESSMENT_PROMPT,
    PRODUCTION_PROMPT,
    SONNET,
)
from komembench.io import digest, read_jsonl, write_json, write_jsonl
from komembench.models import Conversation, Message, Question, QuestionCandidate, Speaker, Split
from komembench.planning.production import TARGET_MESSAGES, TARGET_QUESTIONS, WORLDS
from komembench.planning.questions import construct_questions
from komembench.planning.world import Plan, plan_blueprint
from komembench.validation.alignment import materialize
from komembench.validation.dataset import (
    Dataset,
    Identity,
    load_dataset,
    validate_dataset,
    validate_splits,
)

# The v0.1 public release. It was first written to datasets/dev and datasets/test; on 2026-11-24
# the owner asked for one combined dataset, so datasets/ now holds the cumulative release and v0.1
# is kept here, unchanged, as the base that v0.2 and the v0.1 Gold review read.
V01_RELEASE = Path(".komembench/production-v01/release")


def world_identity(plan: Plan) -> Identity:
    b = plan.blueprint
    return Identity(
        scenario_id=b.scenario_id,
        world_id=b.world_id,
        split=b.split,
        entity_ids=[e.id for e in b.entities],
        world_signature=digest([b.premise, sorted(e.name for e in b.entities)]),
    )


def materialize_world(
    world: Plan,
    accepted: dict[str, AcceptedScene],
) -> tuple[Conversation, list[Question], list[QuestionCandidate], dict[str, list[str]]]:
    blueprint = world.blueprint
    messages: list[Message] = []
    evidence: dict[str, list[str]] = {}
    contextual_evidence: dict[str, list[Message]] = {}
    cutoffs = {}
    for scene in blueprint.scenes:
        result = accepted[scene.id]
        turns, mapped = materialize(world, scene, result.draft, len(messages) + 1)
        messages.extend(turns)
        evidence.update(mapped)
        cutoffs[scene.id] = len(messages)
        if result.prior_draft_selection:
            for event in scene.events:
                contextual_evidence[event.id] = [
                    turns[i - 1] for i in result.prior_draft_selection.evidence_turns
                ]
    supplemental = {}
    for question in blueprint.questions:
        nearby = [
            turn.id
            for event in question.evidence_events
            for turn in contextual_evidence.get(event, [])
            if turn.turn <= cutoffs[question.scene_id]
            and (question.perspective is None or question.perspective in turn.audience)
        ]
        if nearby:
            opaque_id = f"kmb_q_{digest([blueprint.scenario_id, question.id])[:24]}"
            supplemental[opaque_id] = nearby
    questions, candidates = construct_questions(
        world,
        messages,
        cutoffs,
        evidence,
        opaque_ids=True,
        supplemental=supplemental,
    )
    conversation = Conversation(
        scenario_id=blueprint.scenario_id,
        split=blueprint.split,
        messages=messages,
        speakers=[Speaker(id=e.id, name=e.name) for e in blueprint.entities if e.kind == "person"],
    )
    return conversation, questions, candidates, evidence


def export_production(
    repository: Path,
    ledger: Ledger,
    worlds: list[Plan],
    accepted: dict[str, AcceptedScene],
    blocked: dict[str, list[str]],
) -> dict[str, Any]:
    data = ledger.read()
    entries = production_entries(data)
    pilot_dir = ledger.directory / "pilot-private"
    directory = ledger.directory / "production-v01"
    pilot = load_dataset(pilot_dir)
    conversations = list(pilot.conversations)
    questions = list(pilot.questions)
    candidates = read_jsonl(pilot_dir / "question-candidates.jsonl", QuestionCandidate)
    identities = [
        world_identity(plan_blueprint(path, 42))
        for path in sorted((repository / "generation" / "blueprints").glob("pilot-*.yaml"))
    ]
    evidence = {}
    workspace_worlds = {w.key: w.title for w in WORLDS}
    for world in worlds:
        if any(scene.id not in accepted for scene in world.blueprint.scenes):
            continue
        conversation, new_questions, new_candidates, aligned = materialize_world(world, accepted)
        conversations.append(conversation)
        title = workspace_worlds[conversation.scenario_id.removeprefix("v01_")]
        # Include the story's title in each hosted question so identical formats remain separable.
        questions.extend(
            q.model_copy(update={"question": f"{title}에서 {q.question}"}) for q in new_questions
        )
        candidates.extend(new_candidates)
        identities.append(world_identity(world))
        evidence[conversation.scenario_id] = aligned
    dataset = Dataset(conversations=conversations, questions=questions, identities=identities)
    quality = validate_dataset(dataset)
    candidate_ids = {q.question_id for q in candidates}
    if (
        quality.errors
        or len(candidate_ids) != len(candidates)
        or candidate_ids != {q.question_id for q in questions}
    ):
        raise ValueError(f"production artifact validation failed: {quality.errors}")
    indexed = {c.scenario_id: {m.id: m for m in c.messages} for c in conversations}
    candidate_by_id = {candidate.question_id: candidate for candidate in candidates}
    for question in questions:
        evidence_rows = candidate_by_id[question.question_id].required_evidence_ids
        for mid in evidence_rows:
            turn = indexed[question.scenario_id][mid]
            if turn.turn > question.evaluation_turn or (
                question.perspective is not None and question.perspective not in turn.audience
            ):
                raise ValueError(f"{question.question_id}: candidate evidence is outside its scope")
    total = sum(len(c.messages) for c in conversations)
    provisional = 300 + sum(len(s.draft.messages) for s in accepted.values())
    final = not blocked and (total, len(questions), len(conversations)) == (
        TARGET_MESSAGES,
        TARGET_QUESTIONS,
        10,
    )
    if not final and not blocked:
        raise ValueError("a full run did not materialize the approved 10,000-message scope")
    split_audit = validate_splits([dataset, load_dataset(repository / "datasets" / "examples")])
    if split_audit.errors or split_audit.review_flags:
        raise ValueError(
            f"production split audit failed: {split_audit.errors + split_audit.review_flags}"
        )
    models: dict[str, Counter[str]] = {
        SONNET: Counter(provisional_messages=180),
        HAIKU: Counter(provisional_messages=120),
    }
    model_spend = {SONNET: Decimal(0), HAIKU: Decimal(0)}
    accepted_ids = {result.request_id for result in accepted.values()}
    assessments = []
    for scene in accepted.values():
        models[scene.model]["provisional_messages"] += len(scene.draft.messages)
        if scene.assessment:
            assessments.append(scene.assessment["korean_naturalness"])
    generated = []
    audited = []
    validation_failures: Counter[str] = Counter()
    for entry in entries:
        for item in entry.items:
            group = models[item.request.model]
            model_spend[item.request.model] += item.actual
            if item.result and item.result.usage:
                group["input_tokens"] += item.result.usage.input_tokens
                group["output_tokens"] += item.result.usage.output_tokens
            if item.request.prompt_version == PRODUCTION_PROMPT:
                generated.append(item)
                group["scene_requests"] += 1
                group["discarded_or_blocked_scene_requests"] += (
                    item.request.custom_id not in accepted_ids
                )
                if item.request.custom_id not in accepted_ids:
                    path = directory / "validation" / f"{item.request.custom_id}.json"
                    if path.exists():
                        decision = LocalDecision.model_validate_json(path.read_bytes())
                        for problem in decision.issues:
                            validation_failures[problem.split(": ")[-1].split(" needs ")[0]] += 1
            elif item.request.prompt_version == PRODUCTION_ASSESSMENT_PROMPT:
                audited.append(item)
                group["assessment_requests"] += 1
    totals_by_split = {}
    for split in (Split.DEV, Split.TEST):
        split_conversations = [c for c in conversations if c.split == split]
        scenario_ids = {conversation.scenario_id for conversation in split_conversations}
        split_questions = [q for q in questions if q.scenario_id in scenario_ids]
        dest = repository / V01_RELEASE / split if final else directory / "partial" / split
        write_jsonl(dest / "conversations.jsonl", split_conversations)
        write_jsonl(dest / "questions.jsonl", split_questions)
        totals_by_split[split.value] = {
            "scenarios": len(scenario_ids),
            "messages": sum(len(c.messages) for c in split_conversations),
            "questions": len(split_questions),
        }
    write_jsonl(directory / "private" / "question-candidates.jsonl", candidates)
    write_jsonl(directory / "private" / "identities.jsonl", identities)
    write_json(
        directory / "private" / "provenance.json",
        {
            "human_review_status": "awaiting_human_review",
            "provisional": True,
            "world_plan_hashes": {w.blueprint.scenario_id: w.fingerprint for w in worlds},
            "pilot_source": "pilot-private",
            "event_alignment": evidence,
            "scenes": {
                scene_id: scene.model_dump(mode="json", exclude={"draft"})
                for scene_id, scene in accepted.items()
            },
            "split_validation": split_audit.model_dump(mode="json"),
            "dataset_validation": quality.model_dump(mode="json"),
        },
    )
    summary = {
        "status": "provisional_complete" if final else "blocked_partial",
        "messages": total,
        "all_provisionally_accepted_messages": provisional,
        "human_approved_messages": 0,
        "scenario_count": len(conversations),
        "candidate_questions": len(candidates),
        "split_counts": totals_by_split,
        "production_usd": str(
            sum((item.actual for entry in entries for item in entry.items), Decimal(0))
        ),
        "project_cumulative_usd": str(data.actual),
        "pending_usd": str(data.pending),
        "generation_requests": len(generated),
        "assessment_requests": len(audited),
        "assessments_reporting_critical_issues": sum(
            bool(i.result and i.result.assessment and i.result.assessment.critical_issues)
            for i in audited
        ),
        "local_validation_failure_counts": dict(validation_failures.most_common()),
        "retried_scenes": len(
            {item.request.scene_key for item in generated if item.request.attempt > 1}
        ),
        "discarded_or_blocked_generation_requests": sum(
            item.request.custom_id not in accepted_ids for item in generated
        ),
        "format_normalizations": sum(
            scene.normalization is not None for scene in accepted.values()
        ),
        "prior_drafts_selected_after_semantic_check": sum(
            scene.prior_draft_selection is not None for scene in accepted.values()
        ),
        "machine_assessed_scenes": len(assessments),
        "machine_assessed_naturalness_median": median(assessments) if assessments else None,
        "blocked_scenes": blocked,
        "dataset_review_flags": quality.review_flags,
        "scenes_with_automatic_review_flags": sum(
            bool(s.validation.review_flags) for s in accepted.values()
        ),
        "model_usage": {
            model: {**group, "spend_usd": str(model_spend[model])}
            for model, group in models.items()
        },
    }
    write_json(directory / "summary.json", summary)
    return summary
