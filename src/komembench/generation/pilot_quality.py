"""Report observed pilot outcomes without manufacturing human or provider results."""

import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from komembench.generation.budget import LedgerData
from komembench.generation.pipeline import artifact_hash, collect
from komembench.generation.question_review import QuestionReview, verify_questions
from komembench.generation.scene_review import active_draft, read_review, review_path, revisions
from komembench.io import digest
from komembench.models import QuestionCandidate
from komembench.planning.world import Plan
from komembench.validation.alignment import SceneReview, draft_hash, inspect_scene, text_signature
from komembench.validation.dataset import load_dataset, validate_dataset


def pilot_quality(
    plans: list[Plan], data: LedgerData, directory: Path, approved: list[Path]
) -> dict[str, Any]:
    expected = {
        digest([plan.blueprint.world_id, plan.blueprint.scenario_id, scene.id]): (plan, scene)
        for plan in plans
        for scene in plan.blueprint.scenes
    }
    attempts: list[dict[str, Any]] = []
    current: dict[str, dict[str, Any]] = {}
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    turns_by_text: dict[str, set[str]] = defaultdict(set)
    evidence_positions: Counter[str] = Counter()
    provider_attempts: Counter[str] = Counter()
    for entry in data.entries:
        for item in entry.items:
            request = item.request
            pair = expected.get(request.scene_key)
            if pair is None:
                continue
            plan, scene = pair
            if plan.fingerprint != request.plan_hash:
                raise ValueError(f"{scene.id}: attempt belongs to a different plan")
            key = request.scene_key
            result = item.result
            provider_attempt = None
            if result and result.provider_status != "submission_rejected":
                provider_attempts[key] += 1
                provider_attempt = provider_attempts[key]
            original = result.draft if result else None
            draft = active_draft(directory, item, plan, scene)
            quality = inspect_scene(plan, scene, original) if original else None
            review = read_review(directory, item, plan, scene, draft) if draft else None
            history = revisions(directory, item, plan, scene)
            first_review = None
            if original:
                original_hash = draft_hash(plan, scene, original)
                if history:
                    initial_path = review_path(directory, request.custom_id, original_hash)
                    if not initial_path.exists():
                        initial_path = review_path(directory, request.custom_id)
                    if initial_path.exists():
                        first_review = SceneReview.model_validate_json(initial_path.read_bytes())
                        if not first_review.complete or first_review.draft_hash != original_hash:
                            first_review = None
                else:
                    first_review = review
            approved_scene = (
                review is not None and review.decision == "approved" and draft is not None
            )
            if approved_scene and draft and inspect_scene(plan, scene, draft).errors:
                raise ValueError(f"{scene.id}: approved draft fails automatic checks")
            for turn_message in draft.messages if approved_scene and draft else []:
                text = text_signature(turn_message.text)
                if len(text) >= 12:
                    turns_by_text[text].add(f"{request.scenario_id}/{scene.id}/{request.attempt}")
            if approved_scene and review and review.evidence:
                for turns in review.evidence.values():
                    evidence_positions[str((min(turns) - 1) * 4 // scene.target_messages + 1)] += 1
            status = (
                review.decision
                if review
                else "awaiting_human_review"
                if draft
                else result.provider_status
                if result
                else entry.state
            )
            rows = draft.messages if draft else []
            row: dict[str, Any] = {
                "scenario_id": request.scenario_id,
                "scene_id": request.scene_id,
                "complexity": scene.complexity,
                "requested_model": request.model,
                "actual_model": result.actual_model if result else None,
                "attempt": request.attempt,
                "provider_attempt": provider_attempt,
                "provider_status": result.provider_status if result else None,
                "provider_issue": result.issue if result else None,
                "draft_message_count": len(original.messages) if original else None,
                "mean_characters_per_turn": sum(len(m.text) for m in rows) / len(rows)
                if rows
                else None,
                "input_tokens": result.usage.input_tokens if result and result.usage else None,
                "output_tokens": result.usage.output_tokens if result and result.usage else None,
                "usage": result.raw_usage if result else None,
                "actual_usd": str(item.actual) if entry.settled else None,
                "cost_per_accepted_message_usd": str(item.actual / len(rows))
                if approved_scene
                else None,
                "initial_validation": quality.model_dump(mode="json") if quality else None,
                "status": status,
                "review": review.model_dump(mode="json") if review else None,
                "first_review_decision": first_review.decision if first_review else None,
                "first_pass_accepted": bool(
                    provider_attempt == 1 and first_review and first_review.decision == "approved"
                ),
                "manual_revisions": len(history),
                "accepted_message_count": len(rows) if approved_scene else 0,
                "accepted_evidence_turns": review.evidence if approved_scene and review else None,
            }
            attempts.append(row)
            current[key] = row
            groups[request.model, scene.complexity].append(row)
    accepted = [row for row in current.values() if row["status"] == "approved"]
    messages = sum(row["accepted_message_count"] for row in accepted)
    naturalness = [row["review"]["ratings"]["korean_naturalness"] for row in accepted]
    first = [
        row for row in attempts if row["provider_attempt"] == 1 and row["first_review_decision"]
    ]
    rejected = [row for row in attempts if row["status"] in {"rejected", "regenerate"}]
    first_provider = len(provider_attempts)
    regenerated = provider_attempts.total() - first_provider
    spend = sum(
        (Decimal(row["actual_usd"]) for row in attempts if row["actual_usd"] is not None),
        Decimal(0),
    )
    verified_scenarios = set()
    agreements = reviewed = 0
    for path in approved:
        dataset = load_dataset(path)
        provenance = json.loads((path / "private" / "provenance.json").read_bytes())
        approved_plan = next(
            (p for p in plans if p.blueprint.scenario_id == provenance.get("scenario_id")), None
        )
        if (
            approved_plan is None
            or approved_plan.blueprint.scenario_id in verified_scenarios
            or dataset.gold is None
            or validate_dataset(dataset).errors
            or provenance.get("human_review_status") != "approved"
            or provenance.get("source") != "anthropic"
        ):
            raise ValueError(f"{path}: requires a distinct approved hosted pilot scenario")
        current_dataset, current_provenance = collect(approved_plan, data, directory)
        if (
            current_dataset.conversations != dataset.conversations
            or current_provenance["plan_hash"] != provenance["plan_hash"]
            or current_provenance["scene_reviews"] != provenance["scene_reviews"]
        ):
            raise ValueError(
                f"{path}: approved questions belong to stale dialogue or scene reviews"
            )
        candidates = [
            QuestionCandidate.model_validate(
                gold.model_dump(exclude={"evidence_sufficiency", "review_status"})
            )
            for gold in dataset.gold
        ]
        question_review = QuestionReview.model_validate(provenance["question_review"])
        if question_review.artifact_hash != artifact_hash(
            dataset.model_copy(update={"gold": None}),
            {**provenance, "question_candidates": [c.model_dump(mode="json") for c in candidates]},
        ):
            raise ValueError(
                f"{path}: private approved dataset no longer matches its question review"
            )
        observed = verify_questions(dataset, candidates, question_review)
        verified_scenarios.add(approved_plan.blueprint.scenario_id)
        agreements += observed["first_pass_agreements"]
        reviewed += len(dataset.questions)
    planned_questions = sum(len(plan.blueprint.questions) for plan in plans)
    agreement = agreements / reviewed if reviewed else None
    complete = len(accepted) == len(expected)
    forecast = (
        spend / messages * 10_000 * Decimal("1.25") if complete and messages and spend else None
    )
    remaining = data.ceiling_usd - data.actual - data.pending
    gates = {
        "all_scenes_human_approved_with_no_recorded_defects": complete,
        "required_questions_independently_reviewed": reviewed == planned_questions
        and bool(reviewed)
        and len(verified_scenarios) == len(plans),
        "median_korean_naturalness_at_least_4": bool(naturalness) and median(naturalness) >= 4,
        "first_pass_answerability_and_evidence_agreement_at_least_90_percent": agreement is not None
        and agreement >= 0.9,
        "regeneration_measured_and_attempts_settled": complete
        and bool(first_provider)
        and all(row["actual_usd"] is not None for row in attempts),
        "usage_based_forecast_within_remaining_project_cap": forecast is not None
        and forecast <= remaining,
    }
    return {
        "status": "GO" if all(gates.values()) else "NO-GO",
        "gates": gates,
        "planned_scenes": len(expected),
        "drafts_received": sum(row["draft_message_count"] is not None for row in attempts),
        "human_approved_scenes": len(accepted),
        "rejected_or_regeneration_requested_attempts": len(rejected),
        "accepted_messages": messages,
        "reviewed_questions": reviewed,
        "first_pass_agreement": agreement,
        "question_disagreements": reviewed - agreements if reviewed else None,
        "median_korean_naturalness": median(naturalness) if naturalness else None,
        "human_reviewed_first_attempts": len(first),
        "first_pass_acceptance_rate": sum(row["first_pass_accepted"] for row in first) / len(first)
        if first
        else None,
        "regeneration_count": regenerated if first_provider else None,
        "regenerations_per_initial_provider_request": regenerated / first_provider
        if first_provider
        else None,
        "actual_pilot_cost_usd": str(spend),
        "cost_per_approved_scene_usd": str(spend / len(accepted)) if accepted else None,
        "cost_per_approved_message_usd": str(spend / messages) if messages else None,
        "full_dataset_estimate_usd_with_25_percent_margin": str(forecast)
        if forecast is not None
        else None,
        "project_remaining_usd": str(remaining),
        "evidence_start_quartiles": dict(sorted(evidence_positions.items())),
        "repeated_dialogue_across_attempts_or_scenes": {
            text: sorted(scenes) for text, scenes in turns_by_text.items() if len(scenes) > 1
        },
        "by_model_and_complexity": [
            {
                "model": model,
                "complexity": complexity,
                "attempts": len(items),
                "approved": sum(row["status"] == "approved" for row in items),
                "recorded_defects": dict(
                    Counter(
                        defect
                        for row in items
                        if row["review"]
                        for defect, found in row["review"]["defects"].items()
                        if found
                    )
                ),
                "provider_issues": dict(
                    Counter(row["provider_issue"] for row in items if row["provider_issue"])
                ),
            }
            for (model, complexity), items in sorted(groups.items())
        ],
        "attempts": attempts,
    }
