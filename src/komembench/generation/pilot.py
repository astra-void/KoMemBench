"""Run the fixed exploratory pilot and retain its private review material."""

import json
import re
from collections import Counter
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from time import sleep
from typing import Any

from komembench.generation.batch import Transport
from komembench.generation.budget import (
    BudgetError,
    Entry,
    Item,
    Ledger,
    LedgerData,
    retrieve,
    submit,
)
from komembench.generation.pipeline import BatchPreview, assert_independent, preview
from komembench.generation.pricing import DEFAULT_PILOT_CAP, DEFAULT_RATES, ZERO
from komembench.generation.prompts import (
    GALLERY_RETRY_PROMPT,
    GALLERY_TRIAL_RETRY_PROMPT,
    HAIKU,
    PROMPT_VERSION,
    RADIO_SEARCH_RETRY_PROMPT,
    SONNET,
    GenerationConfig,
    Request,
    allocate,
    make_request,
)
from komembench.generation.scene_review import (
    active_draft,
    normalization_path,
    normalize_pilot_draft,
    read_normalization,
    read_review,
)
from komembench.io import atomic_text, digest, write_json, write_jsonl
from komembench.models import Conversation, Message, Question, Record, Speaker, Text
from komembench.planning.questions import construct_questions
from komembench.planning.world import Plan, timeline
from komembench.validation.alignment import (
    Draft,
    draft_hash,
    event_evidence,
    inspect_scene,
    materialize,
    state_packet,
)
from komembench.validation.dataset import Dataset, validate_dataset

WAVES = 5
PILOT_MESSAGES = {SONNET: 120, HAIKU: 180}
GALLERY_RECOVERY_SCENE = ("pilot_gallery", "gal_walkthrough")
GALLERY_TRIAL_RECOVERY_SCENE = ("pilot_gallery", "gal_trial")
SONNET_RECOVERY_MIN_ATTEMPT = {GALLERY_RECOVERY_SCENE: 4, GALLERY_TRIAL_RECOVERY_SCENE: 2}
RADIO_SEARCH_RECOVERY_SCENE = ("pilot_radio", "rad_search")
WIDTH_MEASUREMENT = re.compile(r"(?<!\d)82\s*(?:cm|㎝|센티)", re.IGNORECASE)


class PilotContinuityBlock(Record):
    draft_hash: str
    issue: Text


def scope(plans: list[Plan]) -> dict[tuple[str, str], str]:
    assert_independent(plans)
    assignments = allocate(plans, GenerationConfig())
    totals: Counter[str] = Counter()
    for plan in plans:
        if plan.seed != 42 or len(plan.blueprint.scenes) != WAVES:
            raise BudgetError("the exploratory run requires the built-in, seed-42 pilot")
        for scene in plan.blueprint.scenes:
            if scene.target_messages != 30:
                raise BudgetError("the exploratory pilot requires 30 messages per scene")
            totals[assignments[plan.blueprint.scenario_id, scene.id]] += scene.target_messages
    if totals != PILOT_MESSAGES:
        raise BudgetError("the pilot model allocation differs from the authorized scope")
    return assignments


def check_budget(data: LedgerData, reservation: Decimal = ZERO) -> None:
    data.commit(reservation, reservation)
    cap = min(DEFAULT_PILOT_CAP, data.pilot_ceiling_usd)
    if data.pilot_actual + data.pilot_pending + reservation > cap:
        raise BudgetError(f"pilot commitments exceed the authorized ${cap}")


def scene_key(plan: Plan, scene_id: str) -> str:
    return digest([plan.blueprint.world_id, plan.blueprint.scenario_id, scene_id])


def pilot_request(
    plan: Plan,
    index: int,
    model: str,
    previous: Draft | None,
    attempt: int,
    *,
    recorded_prompt_version: str | None = None,
) -> Request:
    scene = (plan.blueprint.scenario_id, plan.blueprint.scenes[index].id)
    # A recorded attempt 2 can predate the specialized prompt. Rebuild its exact payload.
    legacy_gallery_retry = (
        attempt == 2 and model == HAIKU and recorded_prompt_version == PROMPT_VERSION
    )
    return make_request(
        plan,
        index,
        model,
        GenerationConfig(),
        previous,
        attempt=attempt,
        gallery_width_retry=attempt >= 2
        and scene == GALLERY_RECOVERY_SCENE
        and not legacy_gallery_retry,
        radio_search_retry=attempt >= 2 and scene == RADIO_SEARCH_RECOVERY_SCENE,
        gallery_trial_retry=attempt >= 2
        and scene == GALLERY_TRIAL_RECOVERY_SCENE
        and model == SONNET,
    ).model_copy(update={"pilot": True})


def wave_attempts(
    plans: list[Plan],
    assignments: dict[tuple[str, str], str],
    index: int,
    previous: dict[str, Draft],
    data: LedgerData,
) -> tuple[list[Request], list[tuple[Entry, Item]]]:
    keys = {scene_key(plan, scene.id) for plan in plans for scene in plan.blueprint.scenes}
    latest: dict[str, tuple[Entry, Item]] = {}
    for entry in data.entries:
        if not any(item.request.in_pilot or item.request.scene_key in keys for item in entry.items):
            continue
        for item in entry.items:
            if item.request.scene_key not in keys or not item.request.pilot:
                raise BudgetError("existing Batch includes a request outside the fixed pilot")
            latest[item.request.scene_key] = (entry, item)

    missing = []
    attempts = []
    for plan in plans:
        scenario_id = plan.blueprint.scenario_id
        scene = plan.blueprint.scenes[index]
        attempt = latest.get(scene_key(plan, scene.id))
        recorded = attempt[1].request if attempt else None
        model = assignments[scenario_id, scene.id]
        min_attempt = SONNET_RECOVERY_MIN_ATTEMPT.get((scenario_id, scene.id))
        if (
            recorded
            and min_attempt is not None
            and recorded.attempt >= min_attempt
            and recorded.model == SONNET
        ):
            model = SONNET
        request = pilot_request(
            plan,
            index,
            model,
            previous.get(scenario_id),
            recorded.attempt if recorded else 1,
            recorded_prompt_version=recorded.prompt_version if recorded else None,
        )
        if attempt is None:
            missing.append(request)
            continue
        item = attempt[1]
        if item.request != request or item.rates != DEFAULT_RATES[request.model]:
            raise BudgetError(
                f"{scene.id}: existing request differs from the fixed pilot or its continuity"
            )
        attempts.append(attempt)
    return missing, attempts


def finish_wave(ledger: Ledger, transport: Transport, entry: Entry) -> Entry:
    if entry.settled:
        return entry
    if entry.provider_id is None:
        raise BudgetError(
            "submission outcome uncertain; recover the provider batch before continuing"
        )
    while True:
        remote = transport.retrieve(entry.provider_id)
        if remote.id != entry.provider_id or remote.status not in {
            "in_progress",
            "ended",
            "canceling",
        }:
            raise BudgetError("unexpected provider batch identity or status")
        if remote.status == "ended":
            return retrieve(ledger, transport, entry.id)
        sleep(30)


def validate_wave(
    plans: list[Plan],
    index: int,
    attempts: list[tuple[Entry, Item]],
    directory: Path,
    *,
    persist_normalizations: bool = False,
) -> tuple[dict[str, Draft], list[dict[str, Any]]]:
    by_scenario = {plan.blueprint.scenario_id: plan for plan in plans}
    drafts = {}
    records = []
    for entry, item in attempts:
        request, result = item.request, item.result
        plan = by_scenario[request.scenario_id]
        scene = plan.blueprint.scenes[index]
        original = result.draft if result else None
        draft = active_draft(directory, item, plan, scene)
        issues: list[str] = []
        initial_validation = inspect_scene(plan, scene, original) if original else None
        validation = (
            inspect_scene(plan, scene, draft) if draft and draft != original else initial_validation
        )
        normalization = read_normalization(directory, item, plan, scene)
        review = read_review(directory, item, plan, scene, draft) if draft else None
        if result is None or result.provider_status != "succeeded" or result.issue or draft is None:
            issues.append(
                result.issue or result.provider_status if result else "no provider result"
            )
        if item.actual > item.forecast.reserved_usd:
            issues.append("recorded cost exceeds request reservation")
        if (
            persist_normalizations
            and original is not None
            and draft == original
            and normalization is None
            and validation
            and validation.errors
            and not issues
            and not review
        ):
            candidate = normalize_pilot_draft(plan, scene, original)
            if candidate.draft != original:
                candidate_validation = inspect_scene(plan, scene, candidate.draft)
                if not candidate_validation.errors:
                    draft, validation, normalization = (
                        candidate.draft,
                        candidate_validation,
                        candidate,
                    )
                    write_json(normalization_path(directory, item), candidate)
                    review = read_review(directory, item, plan, scene, draft)
        if review and review.decision != "approved":
            issues.append(f"recorded review decision: {review.decision}")
        if validation:
            issues.extend(validation.errors)
        if draft is not None and request.prompt_version == GALLERY_RETRY_PROMPT:
            disclosure = [turn for turn in draft.messages if WIDTH_MEASUREMENT.search(turn.text)]
            if not any(
                "gal_ev_width" in turn.event_ids
                and turn.speaker_id == "gal_bora"
                and set(turn.audience) == {"gal_haeon", "gal_bora"}
                for turn in disclosure
            ):
                issues.append(
                    "gal_ev_width: Bora's private disclosure must state 82 cm on an aligned turn"
                )
            if any("gal_jaemin" in turn.audience for turn in disclosure):
                issues.append(
                    "gal_ev_width: 82 cm was disclosed to Jaemin before the planned reveal"
                )
        if draft is not None and request.prompt_version == RADIO_SEARCH_RETRY_PROMPT:
            mentions = [
                turn
                for turn in draft.messages
                if "rad_gangsu" in turn.audience
                and "리본" in turn.text
                and any(color in turn.text for color in ("노란", "노랑", "노랗"))
            ]
            if not mentions or not (
                mentions[0].speaker_id == "rad_nari"
                and "케이블" in mentions[0].text
                and "rad_ev_tagshare" in mentions[0].event_ids
            ):
                issues.append(
                    "rad_ev_tagshare: Nari must first disclose the yellow cable ribbon to Gangsu"
                )
        if draft is not None and request.prompt_version == GALLERY_TRIAL_RETRY_PROMPT:
            aliases = [turn for turn in draft.messages if re.search(r"테이프\s*장인", turn.text)]
            if not aliases or not (
                aliases[0].speaker_id == "gal_bora" and "gal_ev_alias" in aliases[0].event_ids
            ):
                issues.append("gal_ev_alias: Bora must be the first to give Jaemin the nickname")
            passage = [
                turn.text
                for turn in draft.messages
                if "동쪽" in turn.text and any(term in turn.text for term in ("복도", "통로"))
            ]
            if not any(WIDTH_MEASUREMENT.search(text) for text in passage):
                issues.append("gal_width: the east passage must retain its established 82 cm width")
            if any(
                re.search(r"(?<!\d)83\s*(?:cm|㎝|센티)|팔십\s*삼", turn.text, re.IGNORECASE)
                for turn in draft.messages
            ):
                issues.append("gal_width: the scene introduces the contradictory 83 cm measurement")
        hashed = draft_hash(plan, scene, draft) if draft else None
        block_path = directory / "pilot-continuity-blocks" / f"{request.custom_id}.json"
        if hashed is not None and block_path.exists():
            block = PilotContinuityBlock.model_validate_json(block_path.read_bytes())
            if block.draft_hash == hashed:
                issues.append(block.issue)
        if draft is not None and not issues:
            drafts[request.scenario_id] = draft
        records.append(
            {
                "scenario_id": request.scenario_id,
                "scene_id": request.scene_id,
                "wave": index + 1,
                "complexity": scene.complexity,
                "requested_model": request.model,
                "provider_model": result.actual_model if result else None,
                "provider_status": result.provider_status if result else None,
                "provider_message_id": result.provider_message_id if result else None,
                "provider_batch_id": entry.provider_id,
                "local_batch_id": entry.id,
                "request_id": request.custom_id,
                "attempt": request.attempt,
                "plan_hash": request.plan_hash,
                "context_hash": request.context_hash,
                "prompt_version": request.prompt_version,
                "prompt_hash": request.prompt_hash,
                "draft_hash": hashed,
                "retrieved_at": result.retrieved_at.isoformat() if result else None,
                "usage": result.raw_usage if result else None,
                "actual_usd": str(item.actual),
                "provider_message_count": len(original.messages) if original else 0,
                "message_count": len(draft.messages) if draft else 0,
                "continuation_status": "blocked" if issues else "provisional",
                "validation": validation.model_dump(mode="json") if validation else None,
                "initial_validation": initial_validation.model_dump(mode="json")
                if initial_validation
                else None,
                "normalization": normalization.model_dump(mode="json", exclude={"draft"})
                if normalization
                else None,
                "issues": issues,
                "proposed_event_evidence_turns": event_evidence(scene, draft) if draft else None,
            }
        )
    return drafts, records


def preview_pilot_retry(
    plans: list[Plan],
    data: LedgerData,
    directory: Path,
    target: str,
    *,
    sonnet_retry: bool = False,
) -> BatchPreview:
    """Find a retry in the first blocked exploratory wave without changing local state."""
    if sonnet_retry and target not in {"/".join(scene) for scene in SONNET_RECOVERY_MIN_ATTEMPT}:
        raise BudgetError(
            "the Sonnet model override is only available for designated gallery recoveries"
        )
    assignments = scope(plans)
    by_scenario = {plan.blueprint.scenario_id: plan for plan in plans}
    previous: dict[str, Draft] = {}
    for index in range(WAVES):
        missing, attempts = wave_attempts(plans, assignments, index, previous, data)
        if any(not entry.settled for entry, _ in attempts):
            break
        accepted, records = validate_wave(plans, index, attempts, directory)
        if all(not row["issues"] for row in records):
            if missing:
                break
            previous = accepted
            continue
        for (_, item), row in zip(attempts, records, strict=True):
            scenario_id, scene_id = item.request.scenario_id, item.request.scene_id
            if target != f"{scenario_id}/{scene_id}" or not row["issues"]:
                continue
            plan = by_scenario[scenario_id]
            if "recorded review decision: manual_correction" in row["issues"]:
                raise BudgetError(f"{target}: the recorded review requests manual correction")
            if any(i.actual > i.forecast.reserved_usd for _, i in attempts):
                raise BudgetError("reconcile the reservation overrun before retrying the pilot")
            if any(
                data.latest(scene_key(plan, scene.id))
                for scene in plan.blueprint.scenes[index + 1 :]
            ):
                raise BudgetError(f"{target}: retry would invalidate downstream continuity")
            if (
                sonnet_retry
                and item.request.attempt + 1 < SONNET_RECOVERY_MIN_ATTEMPT[scenario_id, scene_id]
            ):
                raise BudgetError(
                    "the Sonnet recovery does not yet meet its preceding-attempt requirement"
                )
            request = pilot_request(
                plan,
                index,
                SONNET if sonnet_retry else assignments[scenario_id, scene_id],
                previous.get(scenario_id),
                item.request.attempt + 1,
            )
            batch = preview([request], DEFAULT_RATES)
            check_budget(data, Decimal(batch.reserved_usd))
            batch.expected_previous = {request.scene_key: item.request.custom_id}
            return batch
        break
    raise BudgetError(f"{target}: retry must name a failed scene in the first blocked pilot wave")


def write_wave_validation(directory: Path, index: int, records: list[dict[str, Any]]) -> None:
    path = directory / f"wave-{index + 1:02}-provisional-validation.json"
    if path.exists():
        existing = json.loads(path.read_bytes())
        if existing == records:
            return
        archive = directory / "validation-history" / f"wave-{index + 1:02}-{digest(existing)}.json"
        if not archive.exists():
            write_json(archive, existing)
    write_json(path, records)


def assemble_pilot(
    plans: list[Plan],
    drafts: dict[tuple[str, str], Draft],
    records: list[dict[str, Any]],
    directory: Path,
) -> None:
    conversations = []
    questions: list[Question] = []
    candidates = []
    packet = [
        "# KoMemBench 300메시지 파일럿 검토 자료",
        "",
        "비공개 검토용입니다. 장면은 자동 검증을 거쳐 잠정 채택했습니다. "
        "검토자는 사건이 실제 대사에서 일어났는지, 각 인물이 언제 무엇을 알았는지, "
        "말투와 높임말이 자연스러운지 확인해 주세요. 질문은 표시된 시점과 인물의 관점에서 "
        "답변 가능 여부를 판단하고 근거 메시지 ID를 기록해 주세요.",
    ]
    for plan in plans:
        blueprint = plan.blueprint
        names = {entity.id: entity.name for entity in blueprint.entities}
        messages: list[Message] = []
        cutoffs = {}
        evidence = {}
        states = timeline(blueprint)
        packet.extend(["", f"## {blueprint.premise}"])
        for scene in blueprint.scenes:
            draft = drafts[blueprint.scenario_id, scene.id]
            turns, aligned = materialize(plan, scene, draft, len(messages) + 1)
            messages.extend(turns)
            evidence.update(aligned)
            cutoffs[scene.id] = len(messages)
            record = next(
                row
                for row in records
                if row["scene_id"] == scene.id and row["scenario_id"] == blueprint.scenario_id
            )
            record["message_evidence"] = aligned
            record["expected_world_state"] = state_packet(states[scene.id])
            packet.extend(
                [
                    "",
                    f"### {scene.id}",
                    "",
                    f"{record['requested_model']} · ${record['actual_usd']} · {len(turns)}개 발화",
                    "",
                    "필수 사건과 제안 근거",
                    "",
                ]
            )
            for event in scene.events:
                packet.append(f"- {event.summary} · {', '.join(aligned[event.id])}")
            flags = record["validation"]["review_flags"]
            if flags:
                packet.extend(["", f"자동 검증 확인 항목 {len(flags)}건", ""])
                packet.extend(f"- `{flag}`" for flag in flags)
            packet.append("")
            for turn in turns:
                listeners = ", ".join(names[person] for person in turn.audience)
                text = " ".join(turn.text.splitlines())
                packet.append(f"- `{turn.id}` **{names[turn.speaker_id]}** ({listeners}) — {text}")
        conversations.append(
            Conversation(
                scenario_id=blueprint.scenario_id,
                split=blueprint.split,
                messages=messages,
                speakers=[
                    Speaker(id=e.id, name=e.name) for e in blueprint.entities if e.kind == "person"
                ],
            )
        )
        planned, proposed = construct_questions(plan, messages, cutoffs, evidence, opaque_ids=True)
        questions.extend(planned)
        candidates.extend(proposed)
        by_id = {message.id: message for message in messages}
        packet.extend(["", "### 평가 질문 후보", ""])
        for question, candidate in zip(planned, proposed, strict=True):
            perspective = names[question.perspective] if question.perspective else "전체"
            answer = candidate.canonical_answer if candidate.answerable else "답변 불가 후보"
            packet.extend(
                [
                    f"- **{question.question}** (`{question.question_id}`)",
                    f"  - 평가 시점 {question.evaluation_turn}번 발화 · 관점 {perspective}",
                    f"  - 후보 답변 **{answer}**",
                ]
            )
            for message_id in candidate.required_evidence_ids:
                text = " ".join(by_id[message_id].text.splitlines())
                packet.append(f"  - 근거 `{message_id}` — {text}")
    quality = validate_dataset(Dataset(conversations=conversations, questions=questions))
    if quality.errors or sum(len(c.messages) for c in conversations) != 300:
        raise ValueError(f"assembled pilot failed validation: {quality.errors}")
    write_jsonl(directory / "conversations.jsonl", conversations)
    write_jsonl(directory / "questions.jsonl", questions)
    write_jsonl(directory / "question-candidates.jsonl", candidates)
    write_json(
        directory / "provenance.json",
        {
            "source": "anthropic",
            "status": "provisional",
            "human_review_status": "awaiting_human_review",
            "dataset_validation": quality.model_dump(mode="json"),
            "scenes": records,
        },
    )
    atomic_text(directory / "review-ko.md", "\n".join(packet) + "\n")


def run_pilot(
    plans: list[Plan],
    ledger: Ledger,
    transport: Transport,
    *,
    confirmed: bool = False,
    progress: Callable[[str], None] = print,
) -> None:
    if not confirmed:
        raise BudgetError("the complete paid pilot requires explicit authorization")
    assignments = scope(plans)
    directory = ledger.directory / "pilot-private"
    previous: dict[str, Draft] = {}
    predecessor_attempts: list[tuple[Entry, Item]] = []
    drafts: dict[tuple[str, str], Draft] = {}
    records: list[dict[str, Any]] = []
    for index in range(WAVES):
        while True:
            with ledger.lock():
                snapshot = ledger.read()
                check_budget(snapshot)
                requests, attempts = wave_attempts(plans, assignments, index, previous, snapshot)
                pending = {entry.id: entry for entry, _ in attempts if not entry.settled}
                if not pending:
                    accepted, wave_records = validate_wave(
                        plans,
                        index,
                        attempts,
                        ledger.directory,
                        persist_normalizations=True,
                    )
                    if wave_records:
                        write_wave_validation(directory, index, wave_records)
            if pending:
                for entry in pending.values():
                    progress(f"Wave {index + 1}/{WAVES}: {entry.provider_id} ({entry.state})")
                    finish_wave(ledger, transport, entry)
                continue
            errors = [
                f"{row['scene_id']}: {issue}" for row in wave_records for issue in row["issues"]
            ]
            if errors:
                raise BudgetError("pilot stopped after validation: " + " | ".join(errors))
            if not requests:
                break
            reservation = Decimal(preview(requests, DEFAULT_RATES).reserved_usd)

            def recheck(
                current: LedgerData,
                snapshot: LedgerData = snapshot,
                reservation: Decimal = reservation,
                index: int = index,
                previous: dict[str, Draft] = previous,
                predecessor_attempts: list[tuple[Entry, Item]] = predecessor_attempts,
                attempts: list[tuple[Entry, Item]] = attempts,
                accepted: dict[str, Draft] = accepted,
            ) -> None:
                if current.entries != snapshot.entries:
                    raise BudgetError("ledger changed while preparing the pilot wave")
                if validate_wave(plans, index, attempts, ledger.directory)[0] != accepted or (
                    index
                    and validate_wave(plans, index - 1, predecessor_attempts, ledger.directory)[0]
                    != previous
                ):
                    raise BudgetError(
                        "active dialogue or review changed while preparing the pilot wave"
                    )
                check_budget(current, reservation)

            submit(
                ledger,
                transport,
                requests,
                DEFAULT_RATES,
                allowed=True,
                confirmed=True,
                recheck=recheck,
            )
        previous = accepted
        predecessor_attempts = attempts
        records.extend(wave_records)
        drafts.update(
            ((row["scenario_id"], row["scene_id"]), previous[row["scenario_id"]])
            for row in wave_records
        )
        progress(
            f"Wave {index + 1}/{WAVES}: 60 provisionally accepted; pilot usage ${snapshot.pilot_actual}"
        )
    assemble_pilot(plans, drafts, records, directory)
