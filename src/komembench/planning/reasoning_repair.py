"""Offline, separately fingerprinted proposals for regenerating reasoning scenes.

These plans and symbolic controls are generation inputs, never replacements for
realized conversations or independently reviewed Gold.
"""

import itertools
import re
from calendar import monthrange
from collections import defaultdict
from datetime import timedelta
from typing import Any

from komembench.evaluation.metrics import normalize
from komembench.io import digest
from komembench.models import AnswerValue
from komembench.planning.reasoning_quality import (
    DESIGN_VERSION,
    comparable_facts,
    validate_reasoning_design,
)
from komembench.planning.reasoning_semantics import ReasoningEdits
from komembench.planning.v02 import josa
from komembench.planning.world import (
    Blueprint,
    Entity,
    Event,
    EventKind,
    Fact,
    Plan,
    QuestionSpec,
    Scene,
    State,
    answer_at,
    choose_ambience,
    timeline,
)

REPAIR_VERSION = "reasoning-repair-2"
ISOLATED_DIRECTIONS = (
    "지정된 사건 하나를 자연스러운 대화로 실현한다. 다른 장면의 물건·업무·소유·보관·담당 관계를 말하거나 요약하지 않는다."
    " 이 장면에 지정된 사건만 실현하며 다른 장면의 소유·보관·담당 관계를 다시 설명하지 않는다."
)
ALTERNATIVES = {
    "marker": ["별 모양 표찰", "세모 모양 표찰"],
    "recovery_marker": ["별 모양 표찰", "세모 모양 표찰"],
    "commute": ["버스로 두 시간", "지하철로 한 시간 반"],
    "door_rule": ["직원에게 열쇠 빌리기", "관리실에 전화하기"],
    "hometown": ["대전", "청주", "강릉"],
    "major": ["통계학과", "화학과"],
    "key_spot": ["주방 맨 위 서랍", "현관 옆 수납장"],
    "school": ["한양대", "경희대"],
    "car": ["흰색 코나", "검은색 소나타"],
    "parking": ["맞은편 유료주차장", "지하 공영주차장"],
    "company_area": ["성수동", "홍대입구"],
    "work_area": ["성수동", "홍대입구"],
    "editor_tool": ["emacs", "VS Code"],
    "lunch_rule": ["도시락만", "샌드위치만"],
    "seat": ["복도 끝자리", "창가 가운데 자리"],
    "commute_line": ["경의중앙선", "중앙선"],
    "commute_mode": ["지하철", "버스"],
    "pet": ["강아지 초코", "고양이 구름"],
    "trunk_note": ["오른쪽 그물망 안", "보조 공구함 위 칸"],
    "car_pref": ["중형차", "SUV"],
    "meeting_ok": ["오전 수업 전", "저녁 식사 이후"],
    "free": ["주말 오전", "주말 저녁"],
    "open_rule": ["관리실에서 열쇠 받아 열기", "입주민 카드 태그"],
    "entry_rule": ["입구에서 방문 기록 작성하기", "출입 카드를 태그하기"],
    "tablet": ["아이패드 프로", "신티크 22"],
    "bank": ["신협", "우체국"],
}


def stable_id(prefix: str, value: object) -> str:
    return f"{prefix[:55]}_rr_{digest([prefix, value])[:16]}"


def alternate_text(fact: Fact, *, direction: int | None = None) -> str:
    """Author a concrete comparable value; reject unsupported domains explicitly."""
    if not isinstance(fact.value, str):
        raise ValueError(f"{fact.id}: explicit authored alternative required")
    if fact.predicate in {"marker", "recovery_marker"}:
        raise ValueError(f"{fact.id}: explicit authored marker alternative required")
    value = fact.value
    direction = (
        direction if direction is not None else (1 if int(digest(fact.id)[0], 16) % 2 else -1)
    )
    if direction not in {-1, 1}:
        raise ValueError("numeric and weekday direction must be -1 or +1")
    if fact.predicate == "tablet":
        return next(alternative for alternative in ALTERNATIVES["tablet"] if alternative != value)
    numbers = list(re.finditer(r"\d+", value))
    if numbers:
        match = numbers[-1]
        number = match.group()
        code = value.isdigit() or fact.predicate.endswith("_code")
        if code:
            changed = str((int(number) + direction) % (10 ** len(number))).zfill(len(number))
        else:
            suffix = value[match.end() :]
            lower, upper = 1, None
            if suffix.startswith("월"):
                upper = 12
            elif suffix.startswith("일") and (month := re.search(r"(\d+)월", value)):
                upper = monthrange(2001, int(month[1]))[1]
            elif suffix.startswith("시"):
                upper = 12 if re.search(r"오전|오후|아침|저녁|밤|새벽", value) else 23
            changed_number = int(number) + direction
            if changed_number < lower or (upper is not None and changed_number > upper):
                changed_number = int(number) - direction
            changed = str(changed_number)
        return value[: match.start()] + changed + value[match.end() :]
    days = "월화수목금토일"
    changed = re.sub(
        r"[월화수목금토일](?=요일)|(?<![가-힣])[월화수목금토일](?=·|$)",
        lambda m: days[(days.index(m.group()) + direction) % len(days)],
        value,
    )
    if changed != value:
        return changed
    if fact.predicate == "school" and value == "체대":
        return "음대"
    for alternative in ALTERNATIVES.get(fact.predicate, []):
        if alternative != value:
            return alternative
    raise ValueError(f"{fact.id}: explicit authored alternative required for {fact.predicate}")


def sealed_plan(blueprint: Blueprint, seed: int) -> Plan:
    base = {
        "blueprint": blueprint.model_dump(mode="json"),
        "seed": seed,
        "ambience_by_scene": choose_ambience(blueprint, seed),
    }
    return Plan.model_validate({**base, "fingerprint": digest(base)})


def fact_label(fact: Fact, entities: dict[str, Entity]) -> str:
    return entities[str(fact.value)].name if fact.entity_ref else str(fact.value)


def repair_reasoning_plan(
    source: Plan,
    question_ids: set[str],
    *,
    min_hop_gap: int = 50,
    edits: ReasoningEdits | None = None,
) -> tuple[Plan, dict[str, Any]]:
    """Add comparable rivals, isolate hop events, and bound planned turn distances.

    All original question answers must replay identically. New scene IDs, timestamps,
    predicates and fingerprint require an entirely new generation scope and alignment.
    """
    if not question_ids or min_hop_gap < 2:
        raise ValueError("select questions and a planned hop gap of at least two turns")
    blueprint = source.blueprint.model_copy(deep=True)
    selected = [q for q in blueprint.questions if q.id in question_ids]
    if {q.id for q in selected} != question_ids or any(q.operation != "follow" for q in selected):
        raise ValueError("selected IDs must name existing follow questions")
    source_states = timeline(source.blueprint)
    entities = {e.id: e for e in blueprint.entities}
    original_answers = {
        q.id: answer_at(q, source_states[q.scene_id], entities) for q in source.blueprint.questions
    }
    if any(original_answers[q.id] is None for q in selected):
        raise ValueError("cannot repair an unanswerable planned chain as an answerable one")
    all_facts = {
        f.id: f
        for f in [
            *blueprint.initial_facts,
            *[e.writes for s in blueprint.scenes for e in s.events if e.writes],
        ]
    }
    later_ids = {fid for q in selected for fid in q.facts[1:]}
    selected_facts = {fid for q in selected for fid in q.facts}
    if edits is not None and (
        edits.source_fingerprint != source.fingerprint
        or not edits.rivals.keys() <= later_ids
        or not edits.questions.keys() <= question_ids
    ):
        raise ValueError("authoring edits are stale or outside the selected plan scope")
    question_edits = []
    for q in selected:
        if edits is not None and q.id in edits.questions:
            question_edits.append(
                {"source_question_id": q.id, "before": q.text, "after": edits.questions[q.id]}
            )
            q.text = edits.questions[q.id]
    protected = {entities[all_facts[q.facts[0]].subject].name for q in selected}
    protected.update(
        fact_label(all_facts[fid], entities)
        for fid in selected_facts
        if not all_facts[fid].entity_ref or entities[str(all_facts[fid].value)].kind != "person"
    )
    protected_terms = {"".join(normalize(term).split()) for term in protected if term}
    profile_edits = []
    for entity in blueprint.entities:
        if entity.kind not in {"person", "location"}:
            continue
        sentences = re.split(r"(?<=[.!?])\s+", entity.profile)
        kept: list[str] = []
        removed: list[str] = []
        for sentence in sentences:
            compact = "".join(normalize(sentence).split())
            (removed if any(term in compact for term in protected_terms) else kept).append(sentence)
        if removed:
            before = entity.profile
            entity.profile = " ".join(kept) or (
                "상대의 호칭과 높임 관계에 맞춰 자연스럽게 말한다."
                if entity.kind == "person"
                else "이름으로 식별되는 장소이며 사건에 제시된 속성만 사용한다."
            )
            profile_edits.append(
                {
                    "entity_id": entity.id,
                    "source_profile_sha256": digest(before),
                    "removed_sentences": removed,
                }
            )
    # Refine known overloaded predicates throughout the slot's complete version history.
    refinements: list[dict[str, str]] = []
    for fid in sorted(later_ids):
        fact = all_facts[fid]
        refined = (
            "opening_time"
            if fact.predicate == "open_hours"
            and isinstance(fact.value, str)
            and re.search(r"부터|이후", fact.value)
            and "까지" not in fact.value
            else "entry_rule"
            if fact.predicate == "rule" and entities[fact.subject].kind == "location"
            else None
        )
        if refined:
            old = fact.predicate
            if any(
                f.subject == fact.subject and f.predicate == refined for f in all_facts.values()
            ):
                raise ValueError(f"{fid}: refined predicate would collide with an existing slot")
            for existing in all_facts.values():
                if existing.subject == fact.subject and existing.predicate == old:
                    existing.predicate = refined
            refinements.append({"fact_id": fid, "old": old, "new": refined})
    people = sorted(e.id for e in blueprint.entities if e.kind == "person")
    rivals: dict[str, Fact] = {}
    rival_scenes: dict[str, Scene] = {}
    authoring_edits = []
    slots = {(f.subject, f.predicate) for f in all_facts.values()}
    special_locations = {
        "opening_time": ("성산 카페 '바람결'", "여행 중 들를 수 있는 또 다른 성산의 카페."),
        "entry_rule": ("숙소 뒤편 출입문", "같은 숙소의 별도 출입구. 현관 신발장과 구분한다."),
    }
    for fid in sorted(later_ids):
        fact = all_facts[fid]
        edit = edits.rivals.get(fid) if edits is not None else None
        subject = entities[fact.subject]
        candidates = sorted(
            e.id
            for e in blueprint.entities
            if e.id != fact.subject
            and e.kind == subject.kind
            and (e.id, fact.predicate) not in slots
        )
        if edit is not None:
            if edit.new_subject is not None:
                entity = edit.new_subject.model_copy(deep=True)
                if entity.id in entities:
                    raise ValueError(f"{fid}: authored entity ID already exists")
                blueprint.entities.append(entity)
                entities[entity.id] = entity
                if entity.kind == "person":
                    people.append(entity.id)
                rival_subject = entity.id
            else:
                rival_subject = str(edit.subject_id)
                if rival_subject not in entities:
                    raise ValueError(f"{fid}: authored subject does not exist")
            if (rival_subject, fact.predicate) in slots:
                raise ValueError(f"{fid}: authored rival would replace an existing slot")
            authoring_edits.append({"source_fact_id": fid, **edit.model_dump(mode="json")})
        elif source.blueprint.scenario_id.endswith("_jeju") and fact.predicate in special_locations:
            name, profile = special_locations[fact.predicate]
            entity = Entity(
                id=stable_id(blueprint.scenario_id, [fid, "rival-subject"]),
                kind="location",
                name=name,
                profile=profile,
            )
            blueprint.entities.append(entity)
            entities[entity.id] = entity
            rival_subject = entity.id
        elif candidates:
            # Spread rivals without making authoring depend on dictionary insertion order.
            rival_subject = candidates[int(digest(fid)[:8], 16) % len(candidates)]
        else:
            raise ValueError(f"{fid}: no unused comparable subject; author a new entity explicitly")
        if edit is not None and edit.value is not None:
            value: AnswerValue = edit.value
        elif fact.entity_ref:
            values = sorted(
                e.id
                for e in blueprint.entities
                if e.id != fact.value and e.kind == entities[str(fact.value)].kind
            )
            if not values:
                if fact.predicate != "workshop" or entities[str(fact.value)].kind != "location":
                    raise ValueError(f"{fid}: author an alternative referenced entity explicitly")
                alternate = Entity(
                    id=stable_id(blueprint.scenario_id, [fid, "rival-value"]),
                    kind="location",
                    name="느티나무 작업실",
                    profile="원래 공방과 구분되는 별도의 작업 공간.",
                )
                blueprint.entities.append(alternate)
                entities[alternate.id] = alternate
                values.append(alternate.id)
            value = values[int(digest(fid)[:8], 16) % len(values)]
        else:
            value = alternate_text(fact)
        rival = Fact(
            id=stable_id(blueprint.scenario_id, [fid, "rival"]),
            subject=rival_subject,
            predicate=fact.predicate,
            value=value,
            entity_ref=fact.entity_ref,
            known_by=people,
        )
        if not comparable_facts(fact, rival, entities):
            raise ValueError(f"{fid}: proposed rival failed comparability checks")
        slots.add((rival.subject, rival.predicate))
        rivals[fid] = rival
        event = Event(
            id=stable_id(blueprint.scenario_id, [fid, "rival-event"]),
            kind=EventKind.INTRODUCE,
            summary=f"{entities[rival.subject].name}: {rival.predicate} = {fact_label(rival, entities)}",
            actor=rival.subject if entities[rival.subject].kind == "person" else people[0],
            audience=people,
            writes=rival,
            evidence_terms=[entities[rival.subject].name, fact_label(rival, entities)],
        )
        rival_scenes[fid] = Scene(
            id=stable_id(blueprint.scenario_id, [fid, "rival-scene"]),
            timestamp=blueprint.scenes[0].timestamp,
            participants=people,
            target_messages=8,
            complexity="ordinary",
            directions=ISOLATED_DIRECTIONS,
            events=[event],
        )
    event_scene: dict[str, str] = {}
    scene_map: dict[str, list[str]] = {}
    split_scenes = []
    for scene in blueprint.scenes:
        groups: list[list[Event]] = []
        pending: list[Event] = []
        for event in scene.events:
            event_fact_id = event.writes.id if event.writes else event.shares
            if event_fact_id in selected_facts:
                if pending:
                    groups.append(pending)
                    pending = []
                groups.append([event])
                fact = all_facts[str(event_fact_id)]
                if event_fact_id in later_ids:
                    event.summary = f"{entities[fact.subject].name}: {fact.predicate} = {fact_label(fact, entities)}"
                    event.evidence_terms = [entities[fact.subject].name, fact_label(fact, entities)]
            else:
                pending.append(event)
        if pending or not groups:
            groups.append(pending)
        budget = max(scene.target_messages, 2 * len(groups))
        base, remainder = divmod(budget, len(groups))
        scene_map[scene.id] = []
        for index, events in enumerate(groups):
            new_id = scene.id if len(groups) == 1 else stable_id(scene.id, [index, REPAIR_VERSION])
            revised = scene.model_copy(
                update={
                    "id": new_id,
                    "events": events,
                    "target_messages": base + (index < remainder),
                    "directions": (
                        ISOLATED_DIRECTIONS
                        if len(events) == 1
                        and (events[0].writes.id if events[0].writes else events[0].shares)
                        in selected_facts
                        else scene.directions
                        + " 이 장면에 지정된 사건만 실현하며 다른 장면의 소유·보관·담당 관계를 다시 설명하지 않는다."
                    ),
                }
            )
            split_scenes.append(revised)
            scene_map[scene.id].append(new_id)
            for event in events:
                event_scene[event.id] = new_id
    # Interleave rivals around their matching property scene instead of placing all
    # rivals in a prefix. Equal scene lengths, complexity and directions remove a
    # generation-time role cue. Dialogue repetition still needs a later audit.
    first_realizations = {}
    for scene in split_scenes:
        for event in scene.events:
            realized_fact = event.writes.id if event.writes else event.shares
            if realized_fact in rival_scenes and realized_fact not in first_realizations:
                first_realizations[realized_fact] = scene
    placement_before: dict[str, list[Scene]] = defaultdict(list)
    placement_after: dict[str, list[Scene]] = defaultdict(list)
    rival_placements = {}
    offset = int(digest(source.blueprint.scenario_id)[0], 16) % 2
    for index, fid in enumerate(sorted(rival_scenes)):
        if fid not in first_realizations:
            raise ValueError(f"{fid}: rival has no matching realized property scene")
        canonical_scene = first_realizations[fid]
        rival_scene = rival_scenes[fid]
        rival_scene.timestamp = canonical_scene.timestamp
        rival_scene.target_messages = canonical_scene.target_messages
        rival_scene.complexity = canonical_scene.complexity
        relative = "before" if (index + offset) % 2 else "after"
        (placement_before if relative == "before" else placement_after)[canonical_scene.id].append(
            rival_scene
        )
        event_scene[rival_scene.events[0].id] = rival_scene.id
        rival_placements[fid] = {
            "relative": relative,
            "canonical_scene_id": canonical_scene.id,
            "rival_scene_id": rival_scene.id,
        }
    expansions = {s.id: [*placement_before[s.id], s, *placement_after[s.id]] for s in split_scenes}
    split_scenes = [expanded for s in split_scenes for expanded in expansions[s.id]]
    scene_map = {
        original: [expanded.id for sid in ids for expanded in expansions[sid]]
        for original, ids in scene_map.items()
    }
    for q in blueprint.questions:
        q.scene_id = scene_map[q.scene_id][-1]
    # Correct the mechanical particle error found in the old question templates.
    for q in selected:
        anchor = entities[all_facts[q.facts[0]].subject].name
        for particle in ("가", "이", "는", "은", "를", "을"):
            q.text = q.text.replace(anchor + particle + " ", josa(anchor, particle) + " ")
    question_id_map = {
        q.id: stable_id(q.id, [source.fingerprint, REPAIR_VERSION, q.model_dump(mode="json")])
        for q in selected
    }
    source_question_ids = {new: old for old, new in question_id_map.items()}
    for q in selected:
        q.id = question_id_map[q.id]
    position = {s.id: i for i, s in enumerate(split_scenes)}
    constraints: dict[str, set[str]] = defaultdict(set)
    for q in selected:
        proof_groups = [
            {
                event_scene[e.id]
                for s in split_scenes
                for e in s.events
                if e.id in q.evidence_events and (e.writes.id if e.writes else e.shares) == fid
            }
            for fid in q.facts
        ]
        if not all(proof_groups):
            raise ValueError(f"{q.id}: selected chain has an unrealized hop")
        for first, second in itertools.combinations(proof_groups, 2):
            for a, b in itertools.product(first, second):
                left, right = sorted((a, b), key=position.__getitem__)
                if left == right:
                    raise ValueError(f"{q.id}: isolated hops still share a scene")
                constraints[right].add(left)
    scenes: list[Scene] = []
    next_turn = 1
    ends: dict[str, int] = {}
    buffer_messages = 0
    for scene in split_scenes:
        needed = max(
            (ends[left] + min_hop_gap - next_turn for left in constraints[scene.id]), default=0
        )
        while needed > 0:
            count = min(50, max(2, needed))
            scene_id = stable_id(scene.id, ["buffer", buffer_messages])
            scenes.append(
                Scene(
                    id=scene_id,
                    timestamp=scene.timestamp,
                    participants=scene.participants,
                    target_messages=count,
                    complexity="ordinary",
                    directions="일상적인 다른 화제로 대화한다. 새로운 사실·정정·별명·소유·보관·담당 관계를 만들거나 앞 장면의 사건을 요약하지 않는다. 자연스러움은 생성 후 별도로 검토한다.",
                    events=[],
                )
            )
            next_turn += count
            buffer_messages += count
            needed -= count
        scenes.append(scene)
        ends[scene.id] = next_turn + scene.target_messages - 1
        next_turn += scene.target_messages
    start = source.blueprint.scenes[0].timestamp
    for scene in scenes:
        scene.timestamp = max(start, scene.timestamp)
        start = scene.timestamp + timedelta(seconds=scene.target_messages)
    blueprint.scenes = scenes
    blueprint.world_id = stable_id(blueprint.world_id, [source.fingerprint, REPAIR_VERSION])
    blueprint.specification_version += f"+{REPAIR_VERSION}"
    repaired = sealed_plan(blueprint, source.seed)
    states = timeline(blueprint)
    for q in blueprint.questions:
        if (
            answer_at(q, states[q.scene_id], entities)
            != original_answers[source_question_ids.get(q.id, q.id)]
        ):
            raise ValueError(f"{q.id}: repair changed an existing planned answer")
    # The selected subset is gated separately: other questions are not silently certified.
    subset = blueprint.model_copy(update={"questions": selected})
    quality = validate_reasoning_design(repaired.model_copy(update={"blueprint": subset}))
    if quality.errors:
        raise ValueError(f"repaired design failed: {quality.errors[:5]}")
    intervals = {}
    turn = 1
    for scene in scenes:
        intervals[scene.id] = (turn, turn + scene.target_messages - 1)
        turn += scene.target_messages
    planned_gaps = {}
    for q in selected:
        hop_scenes = [
            {
                event_scene[e.id]
                for s in split_scenes
                for e in s.events
                if e.id in q.evidence_events and (e.writes.id if e.writes else e.shares) == fid
            }
            for fid in q.facts
        ]
        gaps = [
            max(intervals[a][0], intervals[b][0]) - min(intervals[a][1], intervals[b][1])
            for first, second in itertools.combinations(hop_scenes, 2)
            for a, b in itertools.product(first, second)
        ]
        planned_gaps[q.id] = min(gaps)
        if min(gaps) < min_hop_gap:
            raise ValueError(f"{q.id}: planned event intervals are too close")
    return repaired, {
        "repair_version": REPAIR_VERSION,
        "design_version": DESIGN_VERSION,
        "source_fingerprint": source.fingerprint,
        "repaired_fingerprint": repaired.fingerprint,
        "source_question_ids": sorted(question_ids),
        "selected_question_ids": sorted(q.id for q in selected),
        "question_id_map": question_id_map,
        "competitor_fact_ids": {fid: rival.id for fid, rival in rivals.items()},
        "predicate_refinements": refinements,
        "profile_edits": profile_edits,
        "question_edits": question_edits,
        "authored_rival_edits": authoring_edits,
        "rival_placements": rival_placements,
        "authoring_edits_sha256": digest(edits.model_dump(mode="json")) if edits else None,
        "scene_map": scene_map,
        "min_planned_hop_gap": min_hop_gap,
        "planned_hop_gaps": planned_gaps,
        "added_buffer_messages": buffer_messages,
        "original_messages": sum(s.target_messages for s in source.blueprint.scenes),
        "planned_messages": sum(s.target_messages for s in scenes),
        "source_answers_preserved": len(original_answers),
        "structural_gate_errors": quality.errors,
        "dialogue_generated": False,
        "human_certified": False,
        "compatible_with_existing_generation_scope": False,
    }


def scene_packet(plan: Plan, index: int) -> dict[str, Any]:
    """Minimal generation input; never include all questions, history, or world facts."""
    state = timeline(plan.blueprint)[plan.blueprint.scenes[index - 1].id if index else ""]
    return _scene_packet(plan, index, state)


def scene_packets(plan: Plan) -> list[dict[str, Any]]:
    """Compile every scene while replaying the shared world only once."""
    states = timeline(plan.blueprint)
    return [
        _scene_packet(plan, index, states[plan.blueprint.scenes[index - 1].id if index else ""])
        for index in range(len(plan.blueprint.scenes))
    ]


def _scene_packet(plan: Plan, index: int, state: State) -> dict[str, Any]:
    scene = plan.blueprint.scenes[index]
    needed = {
        fid
        for event in scene.events
        for fid in [*event.requires_current, event.replaces, event.shares]
        if fid is not None
    }
    facts = [state.facts[fid] for fid in sorted(needed)]
    entity_ids = set(scene.participants)
    for fact in [*facts, *[e.writes for e in scene.events if e.writes]]:
        entity_ids.add(fact.subject)
        if fact.entity_ref:
            entity_ids.add(str(fact.value))
    payload = {
        "scene": scene.model_dump(mode="json"),
        "entities": [
            e.model_dump(mode="json", exclude={"aliases"})
            for e in plan.blueprint.entities
            if e.id in entity_ids
        ],
        "required_prior_facts": [f.model_dump(mode="json") for f in facts],
        "previous_scenes": [],
    }
    return {"scene_id": scene.id, "input": payload, "input_sha256": digest(payload)}


def local_path_values(
    anchor: str, predicates: list[str], facts: list[Fact], entities: dict[str, Entity]
) -> list[AnswerValue]:
    """Solve a finite symbolic graph; no natural-language or dialogue inference."""
    subjects = {anchor}
    for index, predicate in enumerate(predicates):
        matching = [f for f in facts if f.subject in subjects and f.predicate == predicate]
        if index == len(predicates) - 1:
            values = {
                digest(value): value
                for f in matching
                if f.value is not None
                for value in [entities[str(f.value)].name if f.entity_ref else f.value]
            }
            return [values[key] for key in sorted(values)]
        subjects = {str(f.value) for f in matching if f.entity_ref and f.value is not None}
    return []


def symbolic_controls(
    plan: Plan, question: QuestionSpec, report: dict[str, Any]
) -> list[dict[str, Any]]:
    """Prove local graph sensitivity, without claiming dialogue unanswerability.

    The graph is explicitly restricted to planned chain facts and their new rivals.
    Historical alternatives and restatements in the full world are not modelled.
    """
    state = timeline(plan.blueprint)[question.scene_id]
    entities = {e.id: e for e in plan.blueprint.entities}
    chain = [state.facts[fid] for fid in question.facts]
    rivals = [state.facts[report["competitor_fact_ids"][fid]] for fid in question.facts[1:]]
    facts = [*chain, *rivals]
    anchor = chain[0].subject
    predicates = [f.predicate for f in chain]
    expected = answer_at(question, state, entities)
    if expected is None:
        raise ValueError("symbolic controls require an answerable planned chain")
    canonical = local_path_values(anchor, predicates, facts, entities)
    if canonical != [expected]:
        raise ValueError(f"{question.id}: local graph does not uniquely reproduce the plan")
    conditions = [("full_local_graph", facts, [expected])]
    for removed in chain:
        conditions.append(
            (f"remove_hop:{removed.id}", [f for f in facts if f.id != removed.id], [])
        )
    last_rival = rivals[-1]
    changed_bridge = chain[-2].model_copy(update={"value": last_rival.subject})
    changed = [changed_bridge if f.id == changed_bridge.id else f for f in facts]
    changed_answer = (
        entities[str(last_rival.value)].name if last_rival.entity_ref else last_rival.value
    )
    if changed_answer is None or changed_answer == expected:
        raise ValueError("the last-bridge intervention must have a different known answer")
    conditions.append(("swap_last_bridge", changed, [changed_answer]))
    controls = []
    for condition, chosen, expected_values in conditions:
        actual = local_path_values(anchor, predicates, chosen, entities)
        if actual != expected_values:
            raise ValueError(f"{question.id}: failed symbolic control {condition}")
        payload = {
            "anchor": anchor,
            "predicates": predicates,
            "facts": [f.model_dump(mode="json", exclude={"known_by"}) for f in chosen],
        }
        controls.append(
            {
                "question_id": question.id,
                "condition": condition,
                "input": payload,
                "input_sha256": digest(payload),
                "expected_local_graph_values": expected_values,
                "actual_local_graph_values": actual,
                "passed": True,
                "natural_dialogue_answerability": None,
                "scope": "only_planned_chain_and_new_rivals",
                "human_certified": False,
            }
        )
    return controls
