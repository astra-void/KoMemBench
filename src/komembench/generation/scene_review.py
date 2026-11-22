"""Private, hash-bound scene review and revision records."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import AwareDatetime

from komembench.generation.budget import Item, LedgerData
from komembench.io import digest, write_json
from komembench.models import Record, Text
from komembench.planning.world import Plan, Scene, timeline
from komembench.validation.alignment import (
    Draft,
    SceneReview,
    draft_hash,
    event_evidence,
    inspect_scene,
    prior_state,
    state_packet,
    verify_review,
)


class Revision(Record):
    from_hash: str
    draft: Draft
    editor: Text
    notes: Text
    corrected_at: AwareDatetime


def review_path(directory: Path, custom_id: str, hashed: str | None = None) -> Path:
    if hashed is None:
        return directory / "reviews" / f"{custom_id}.json"
    return directory / "reviews" / custom_id / f"{hashed}.json"


def revision_path(directory: Path, item: Item) -> Path:
    return directory / "reviews" / item.request.custom_id / "revisions.json"


def revisions(directory: Path, item: Item, plan: Plan, scene: Scene) -> list[Revision]:
    path = revision_path(directory, item)
    if not path.exists():
        return []
    if item.result is None or item.result.draft is None:
        raise ValueError("revision has no original provider draft")
    from pydantic import TypeAdapter

    history = TypeAdapter(list[Revision]).validate_json(path.read_bytes())
    hashed = draft_hash(plan, scene, item.result.draft)
    seen = {hashed}
    for revision in history:
        revised = draft_hash(plan, scene, revision.draft)
        if revision.from_hash != hashed or revised in seen:
            raise ValueError(f"{scene.id}: invalid draft revision chain")
        hashed = revised
        seen.add(revised)
    return history


def active_draft(directory: Path, item: Item, plan: Plan, scene: Scene) -> Draft | None:
    history = revisions(directory, item, plan, scene)
    return history[-1].draft if history else item.result.draft if item.result else None


def read_review(
    directory: Path, item: Item, plan: Plan, scene: Scene, draft: Draft
) -> SceneReview | None:
    hashed = draft_hash(plan, scene, draft)
    path = review_path(directory, item.request.custom_id, hashed)
    if not path.exists():
        path = review_path(directory, item.request.custom_id)
        if not path.exists():
            return None
        legacy = SceneReview.model_validate_json(path.read_bytes())
        if not legacy.complete or legacy.draft_hash != hashed:
            return None
    review = SceneReview.model_validate_json(path.read_bytes())
    if review.draft_hash != hashed:
        raise ValueError(f"{scene.id}: review does not match the dialogue")
    verify_review(scene, draft, review)
    return review


def revise(
    directory: Path,
    data: LedgerData,
    item: Item,
    plan: Plan,
    scene: Scene,
    replacement: Draft,
    from_hash: str,
    editor: str,
    notes: str,
) -> str:
    if (
        data.latest(item.request.scene_key) != item
        or item.result is None
        or item.result.draft is None
    ):
        raise ValueError("only the current attempt with an original draft can be revised")
    later = {s.id for s in plan.blueprint.scenes if s.timestamp > scene.timestamp}
    if any(
        i.request.scenario_id == item.request.scenario_id and i.request.scene_id in later
        for entry in data.entries
        for i in entry.items
    ):
        raise ValueError("revision would invalidate submitted downstream continuity")
    history = revisions(directory, item, plan, scene)
    current = history[-1].draft if history else item.result.draft
    if draft_hash(plan, scene, current) != from_hash:
        raise ValueError("stale revision of the current draft")
    review = read_review(directory, item, plan, scene, current)
    if review is None or review.decision not in {"manual_correction", "approved"}:
        raise ValueError("record a manual-correction decision before revising an unapproved draft")
    revised = draft_hash(plan, scene, replacement)
    existing = [item.result.draft, *(record.draft for record in history)]
    if any(draft_hash(plan, scene, draft) == revised for draft in existing):
        raise ValueError("revision must produce a new artifact hash")
    history.append(
        Revision(
            from_hash=from_hash,
            draft=replacement,
            editor=editor,
            notes=notes,
            corrected_at=datetime.now(UTC),
        )
    )
    write_json(
        revision_path(directory, item), [record.model_dump(mode="json") for record in history]
    )
    return revised


def packet(
    plan: Plan, scene: Scene, item: Item, draft: Draft, data: LedgerData, directory: Path
) -> dict[str, Any]:
    assert item.result is not None and item.result.draft is not None
    earlier = []
    previous = None
    for planned in plan.blueprint.scenes:
        if planned.id == scene.id:
            break
        key = digest([plan.blueprint.world_id, plan.blueprint.scenario_id, planned.id])
        predecessor = data.latest(key)
        if predecessor is None or predecessor.request.plan_hash != plan.fingerprint:
            raise ValueError(f"{planned.id}: missing prior scene for review")
        prior = active_draft(directory, predecessor, plan, planned)
        review = read_review(directory, predecessor, plan, planned, prior) if prior else None
        if prior is None or review is None or review.decision != "approved":
            raise ValueError(f"{planned.id}: prior scene approval is required")
        earlier.append({"scene_id": planned.id, "dialogue": prior.model_dump(mode="json")})
        previous = prior.model_dump(mode="json")
    if item.request.context_hash != digest(previous):
        raise ValueError("draft was generated against a different predecessor")
    review = read_review(directory, item, plan, scene, draft)
    proposed = event_evidence(scene, draft)
    states = timeline(plan.blueprint)
    return {
        "scenario_id": plan.blueprint.scenario_id,
        "scene_id": scene.id,
        "model": item.result.actual_model,
        "attempt": item.request.attempt,
        "billed_usage": item.result.raw_usage,
        "actual_usd": str(item.actual),
        "draft_hash": draft_hash(plan, scene, draft),
        "status": review.decision if review else "awaiting_human_review",
        "planned_scene": scene.model_dump(mode="json"),
        "entities": [entity.model_dump(mode="json") for entity in plan.blueprint.entities],
        "provider_dialogue": item.result.draft.model_dump(mode="json"),
        "current_dialogue": [
            dict(turn=turn, **msg.model_dump(mode="json"))
            for turn, msg in enumerate(draft.messages, 1)
        ],
        "proposed_event_evidence_turns": proposed,
        "prior_world_state": state_packet(prior_state(plan, scene)),
        "expected_world_state": state_packet(states[scene.id]),
        "earlier_approved_dialogue": earlier,
        "automatic_validation": inspect_scene(plan, scene, draft).model_dump(mode="json"),
        "evidence_requires_human_verification": list(proposed),
        "review": review.model_dump(mode="json") if review else None,
    }
