"""Stage generation by accepted scene and assemble isolated private/public artifacts."""

import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

from pydantic import Field

from komembench.generation.budget import Item, LedgerData
from komembench.generation.pricing import Forecast, Rates, forecast
from komembench.generation.prompts import GenerationConfig, Request, allocate, make_request
from komembench.generation.question_review import QuestionReview as QuestionReview
from komembench.generation.question_review import certified_gold, verify_questions
from komembench.generation.scene_review import active_draft, read_review, revisions
from komembench.generation.scene_review import review_path as review_path
from komembench.io import digest, write_json, write_jsonl
from komembench.models import Conversation, Message, QuestionCandidate, Record, Speaker
from komembench.planning.questions import construct_questions
from komembench.planning.world import Plan
from komembench.validation.alignment import (
    Draft,
    SceneReview,
    draft_hash,
    inspect_scene,
    materialize,
    verify_review,
)
from komembench.validation.dataset import (
    Dataset,
    Identity,
    load_dataset,
    validate_dataset,
    validate_splits,
)


class Candidate(Record):
    request: Request
    forecast: Forecast


class BatchPreview(Record):
    requests: list[Candidate]
    excluded: dict[str, str] = Field(default_factory=dict)
    expected_previous: dict[str, str] = Field(default_factory=dict)
    estimated_usd: str
    reserved_usd: str


def assert_independent(plans: list[Plan]) -> None:
    scenarios: set[str] = set()
    worlds: set[str] = set()
    entities: set[str] = set()
    for plan in plans:
        blueprint = plan.blueprint
        current = {e.id for e in blueprint.entities}
        if blueprint.scenario_id in scenarios or blueprint.world_id in worlds or current & entities:
            raise ValueError("scenario, world and entity identities must be independent")
        scenarios.add(blueprint.scenario_id)
        worlds.add(blueprint.world_id)
        entities.update(current)


def preview(requests: list[Request], rates: dict[str, Rates]) -> BatchPreview:
    if any(request.model not in rates for request in requests):
        raise ValueError("every configured model requires a reviewed Batch rate")
    candidates = [
        Candidate(request=request, forecast=forecast(request, rates[request.model]))
        for request in requests
    ]
    return BatchPreview(
        requests=candidates,
        estimated_usd=str(sum(c.forecast.estimated_usd for c in candidates)),
        reserved_usd=str(sum(c.forecast.reserved_usd for c in candidates)),
    )


def dry_run(
    plans: list[Plan],
    config: GenerationConfig,
    rates: dict[str, Rates],
    directory: Path,
    *,
    pilot: bool = False,
) -> dict[str, object]:
    assert_independent(plans)
    models = allocate(plans, config)
    requests = [
        make_request(
            plan,
            index,
            models[plan.blueprint.scenario_id, scene.id],
            config,
            preview_only=index > 0,
        )
        for plan in plans
        for index, scene in enumerate(plan.blueprint.scenes)
    ]
    details = preview(requests, rates)
    totals: dict[str, int] = {}
    waves = []
    for index in range(max(len(p.blueprint.scenes) for p in plans)):
        wave = [
            c.request
            for c in details.requests
            if any(
                p.blueprint.scenario_id == c.request.scenario_id
                and index < len(p.blueprint.scenes)
                and p.blueprint.scenes[index].id == c.request.scene_id
                for p in plans
            )
        ]
        for request in wave:
            totals[request.model] = totals.get(request.model, 0) + request.target_messages
        # Deliberately never accepted as a submission input by the CLI.
        filename = f"wave-{index + 1:02}.json"
        write_json(
            directory / filename,
            {
                "offline_preview": True,
                "contains_placeholder_context": any(r.preview_only for r in wave),
                "requests": [r.payload() for r in wave],
            },
        )
        waves.append({"wave": index + 1, "payload": filename, "scenes": len(wave)})
    summary = {
        "scenarios": len(plans),
        "scenes": len(requests),
        "messages": sum(totals.values()),
        "questions": sum(len(plan.blueprint.questions) for plan in plans),
        "messages_by_model": totals,
        "estimated_usd": details.estimated_usd,
        "reserved_usd": details.reserved_usd,
        "pilot": pilot,
        "waves": waves,
        "requests": [
            {
                "scenario_id": c.request.scenario_id,
                "scene_id": c.request.scene_id,
                "model": c.request.model,
                "forecast": c.forecast.model_dump(mode="json"),
            }
            for c in details.requests
        ],
    }
    write_json(directory / "forecast.json", summary)
    return summary


def find_scene_item(data: LedgerData, request: Request) -> Item | None:
    item = data.latest(request.scene_key)
    if item is not None and (
        item.request.plan_hash != request.plan_hash
        or item.request.context_hash != request.context_hash
    ):
        raise ValueError(
            f"{request.scene_id}: plan or reviewed continuity changed after submission"
        )
    return item


def ready(
    plans: list[Plan],
    config: GenerationConfig,
    rates: dict[str, Rates],
    data: LedgerData,
    directory: Path,
    retry_scene: str | None = None,
    *,
    pilot: bool = False,
) -> BatchPreview:
    assert_independent(plans)
    models = allocate(plans, config)
    requests = []
    excluded = {}
    expected_previous = {}
    for plan in plans:
        previous = None
        for index, scene in enumerate(plan.blueprint.scenes):
            key = plan.blueprint.scenario_id, scene.id
            label = "/".join(key)
            request = make_request(plan, index, models[key], config, previous)
            item = find_scene_item(data, request)
            if item is None:
                if retry_scene is None:
                    requests.append(request)
                break
            if item.result is None:
                excluded[label] = "batch pending or outcome uncertain"
                break
            draft = active_draft(directory, item, plan, scene)
            review = read_review(directory, item, plan, scene, draft) if draft else None
            if review is not None and review.decision == "approved" and draft:
                if inspect_scene(plan, scene, draft).errors:
                    raise ValueError(f"{label}: approved draft fails automatic validation")
                previous = draft
                continue
            manual = review is not None and review.decision == "manual_correction"
            failed = not manual and (
                draft is None
                or (review is not None and review.decision in {"rejected", "regenerate"})
                or bool(inspect_scene(plan, scene, draft).errors)
            )
            if failed and label == retry_scene:
                request = make_request(
                    plan, index, models[key], config, previous, attempt=item.request.attempt + 1
                )
                requests.append(request)
                expected_previous[request.scene_key] = item.request.custom_id
            else:
                excluded[label] = (
                    "manual_correction_requested"
                    if manual
                    else "failed; explicit retry required"
                    if failed
                    else "awaiting_human_review"
                )
            break
    if retry_scene is not None and not requests:
        raise ValueError("retry must name a failed or rejected ready scenario/scene")
    result = preview([request.model_copy(update={"pilot": pilot}) for request in requests], rates)
    result.excluded = excluded
    result.expected_previous = expected_previous
    return result


def assembled(
    plan: Plan,
    drafts: dict[str, Draft],
    review_records: dict[str, SceneReview],
    *,
    source: Literal["hand-authored", "anthropic"],
    model_records: dict[str, dict[str, Any]] | None = None,
    question_plan: Plan | None = None,
    supplemental: dict[str, list[str]] | None = None,
) -> tuple[Dataset, dict[str, Any]]:
    blueprint = plan.blueprint
    required = {s.id for s in blueprint.scenes}
    if drafts.keys() != required or review_records.keys() != required:
        raise ValueError("every planned scene requires a draft and independent review")
    messages: list[Message] = []
    alignments: dict[str, list[str]] = {}
    cutoffs: dict[str, int] = {}
    scene_quality = []
    for scene in blueprint.scenes:
        draft = drafts[scene.id]
        review = review_records[scene.id]
        quality = inspect_scene(plan, scene, draft)
        if source == "anthropic":
            verify_review(scene, draft, review)
        if quality.errors:
            raise ValueError(f"{scene.id}: {quality.errors}")
        if review.decision != "approved" or review.draft_hash != draft_hash(plan, scene, draft):
            raise ValueError(f"{scene.id}: missing or stale independent approval")
        realized, mapped = materialize(plan, scene, draft, len(messages) + 1)
        if source == "anthropic":
            assert review.evidence is not None
            mapped = {
                event: [realized[turn - 1].id for turn in turns]
                for event, turns in review.evidence.items()
            }
        messages.extend(realized)
        alignments.update(mapped)
        cutoffs[scene.id] = len(messages)
        scene_quality.append({"scene_id": scene.id, **quality.model_dump(mode="json")})
    if question_plan and (
        question_plan.blueprint.model_dump(exclude={"questions"})
        != blueprint.model_dump(exclude={"questions"})
    ):
        raise ValueError("question revision must preserve the submitted world and scenes")
    annotations = question_plan or plan
    questions, candidates = construct_questions(
        annotations,
        messages,
        cutoffs,
        alignments,
        opaque_ids=source == "anthropic",
        supplemental=supplemental,
    )
    people = [Speaker(id=e.id, name=e.name) for e in blueprint.entities if e.kind == "person"]
    identity = Identity(
        scenario_id=blueprint.scenario_id,
        world_id=blueprint.world_id,
        split=blueprint.split,
        entity_ids=[e.id for e in blueprint.entities],
        world_signature=digest(
            {
                "premise": " ".join(blueprint.premise.casefold().split()),
                "entities": sorted((e.kind, e.name.casefold()) for e in blueprint.entities),
                "events": [e.summary for s in blueprint.scenes for e in s.events],
            }
        ),
    )
    data = Dataset(
        conversations=[
            Conversation(
                scenario_id=blueprint.scenario_id,
                split=blueprint.split,
                speakers=people,
                messages=messages,
            )
        ],
        questions=questions,
        gold=[certified_gold(c) for c in candidates] if source == "hand-authored" else None,
        identities=[identity],
    )
    quality = validate_dataset(data)
    if quality.errors:
        raise ValueError(f"dataset validation failed: {quality.errors}")
    provenance = {
        "source": source,
        "scenario_id": blueprint.scenario_id,
        "specification_version": blueprint.specification_version,
        "seed": plan.seed,
        "plan_hash": plan.fingerprint,
        "event_alignment": alignments,
        "generation_metadata": model_records or {},
        "scene_quality": scene_quality,
        "scene_reviews": {
            k: v.model_dump(mode="json", exclude_none=True) for k, v in review_records.items()
        },
        "validation_status": "passed",
        "dataset_quality": quality.model_dump(mode="json"),
    }
    if source == "anthropic":
        provenance.update(
            human_review_status="awaiting_human_review",
            question_plan_hash=annotations.fingerprint,
            question_candidates=[candidate.model_dump(mode="json") for candidate in candidates],
            question_spec_ids={
                question.question_id: spec.id
                for question, spec in zip(questions, annotations.blueprint.questions, strict=True)
            },
        )
    return data, provenance


def artifact_hash(dataset: Dataset, provenance: dict[str, Any]) -> str:
    inputs = [dataset.model_dump(mode="json"), provenance["plan_hash"], provenance["scene_reviews"]]
    if provenance["source"] == "anthropic":
        inputs.extend([provenance["question_plan_hash"], provenance["question_candidates"]])
    return digest(inputs)


def write_dataset(
    directory: Path,
    dataset: Dataset,
    provenance: dict[str, Any],
    review: QuestionReview,
) -> None:
    question_ids = {q.question_id for q in dataset.questions}
    if (
        review.artifact_hash != artifact_hash(dataset, provenance)
        or set(review.approved_question_ids) != question_ids
        or len(review.approved_question_ids) != len(question_ids)
    ):
        raise ValueError("question/evidence review must cover the exact dataset")
    if provenance["source"] == "anthropic":
        candidates = [
            QuestionCandidate.model_validate(row) for row in provenance["question_candidates"]
        ]
        agreement = verify_questions(dataset, candidates, review)
        dataset = dataset.model_copy(update={"gold": [certified_gold(c) for c in candidates]})
        provenance = {**provenance, "question_review_agreement": agreement}
        provenance.pop("question_candidates")
        quality = validate_dataset(dataset)
        if quality.errors:
            raise ValueError(f"dataset validation failed: {quality.errors}")
    assert dataset.gold is not None and dataset.identities is not None
    publish(
        directory,
        dataset,
        {
            **provenance,
            "question_review": review.model_dump(mode="json", exclude_none=True),
            "human_review_status": "approved"
            if review.reviewer_kind == "human"
            else "not_performed",
        },
    )


def publish(directory: Path, dataset: Dataset, provenance: dict[str, Any] | None = None) -> None:
    if directory.exists() and any(directory.iterdir()):
        raise ValueError("publication requires an empty destination")
    directory.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".publication-", dir=directory.parent) as temporary:
        staged = Path(temporary) / "dataset"
        if provenance is not None:
            assert dataset.gold is not None and dataset.identities is not None
            private = staged / "private"
            write_jsonl(private / "gold.jsonl", dataset.gold)
            write_jsonl(private / "identities.jsonl", dataset.identities)
            write_json(private / "provenance.json", provenance)
        write_jsonl(staged / "conversations.jsonl", dataset.conversations)
        write_jsonl(staged / "questions.jsonl", dataset.questions)
        staged.rename(directory)


def bundle(paths: list[Path], directory: Path) -> None:
    datasets = [load_dataset(path) for path in paths]
    audit = validate_splits(datasets)
    if audit.errors or audit.review_flags:
        raise ValueError(f"split audit failed: {audit.errors + audit.review_flags}")
    if any(data.gold is None or data.identities is None for data in datasets):
        raise ValueError("bundle requires private gold and identities")
    merged = Dataset(
        conversations=[c for data in datasets for c in data.conversations],
        questions=[q for data in datasets for q in data.questions],
        gold=[g for data in datasets for g in data.gold or []],
        identities=[i for data in datasets for i in data.identities or []],
    )
    quality = validate_dataset(merged)
    if quality.errors or len({c.split for c in merged.conversations}) != 1:
        raise ValueError(f"bundle requires valid scenarios from one split: {quality.errors}")
    publish(
        directory,
        merged,
        {
            "scenarios": [
                json.loads((path / "private" / "provenance.json").read_text(encoding="utf-8"))
                for path in paths
            ]
        },
    )


def export_public(source: Dataset, directory: Path, split_context: list[Dataset]) -> None:
    local = validate_dataset(source)
    audit = validate_splits([source, *split_context])
    if local.errors or audit.errors or audit.review_flags:
        raise ValueError(
            f"public export blocked: {local.errors + audit.errors + audit.review_flags}"
        )
    publish(directory, source)


def collect(
    plan: Plan,
    data: LedgerData,
    directory: Path,
    question_plan: Plan | None = None,
    supplemental: dict[str, list[str]] | None = None,
) -> tuple[Dataset, dict[str, Any]]:
    drafts = {}
    reviews = {}
    metadata = {}
    previous = None
    default = GenerationConfig()
    for index, scene in enumerate(plan.blueprint.scenes):
        probe = make_request(plan, index, default.sonnet, default, previous)
        item = find_scene_item(data, probe)
        if item is None or item.result is None:
            raise ValueError(f"{scene.id}: no completed draft")
        draft = active_draft(directory, item, plan, scene)
        review = read_review(directory, item, plan, scene, draft) if draft else None
        if draft is None or review is None or review.decision != "approved":
            raise ValueError(f"{scene.id}: independent approval is required")
        previous = drafts[scene.id] = draft
        reviews[scene.id] = review
        entry = next(
            entry
            for entry in data.entries
            if any(i.request.custom_id == item.request.custom_id for i in entry.items)
        )
        metadata[scene.id] = {
            "requested_model": item.request.model,
            "model": item.result.actual_model,
            "model_configuration": {
                k: v for k, v in item.request.params.items() if k not in {"messages", "system"}
            },
            "prompt_version": item.request.prompt_version,
            "prompt_hash": item.request.prompt_hash,
            "request_id": item.request.custom_id,
            "provider_batch_id": entry.provider_id,
            "submitted_at": entry.created_at.isoformat(),
            "retrieved_at": item.result.retrieved_at.isoformat(),
            "billed_usage": item.result.raw_usage,
            "actual_usd": str(item.actual),
            "attempt": item.request.attempt,
            "revisions": [
                {
                    "from_hash": r.from_hash,
                    "draft_hash": draft_hash(plan, scene, r.draft),
                    "editor": r.editor,
                    "notes": r.notes,
                    "corrected_at": r.corrected_at.isoformat(),
                }
                for r in revisions(directory, item, plan, scene)
            ],
        }
    dataset, provenance = assembled(
        plan,
        drafts,
        reviews,
        source="anthropic",
        model_records=metadata,
        question_plan=question_plan,
        supplemental=supplemental,
    )
    return dataset, {**provenance, "assembled_at": datetime.now(UTC).isoformat()}
