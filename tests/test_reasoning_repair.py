"""Regeneration proposals prove scoped structure without manufacturing valid Gold."""

from datetime import timedelta

import pytest
from fixtures.build_example import ROOT

from komembench.io import canonical, digest
from komembench.planning.reasoning_quality import comparable_facts, validate_reasoning_design
from komembench.planning.reasoning_repair import (
    alternate_text,
    repair_reasoning_plan,
    scene_packet,
    sealed_plan,
    stable_id,
    symbolic_controls,
)
from komembench.planning.world import (
    Entity,
    Event,
    EventKind,
    Fact,
    Plan,
    Scene,
    answer_at,
    plan_blueprint,
    timeline,
)


@pytest.fixture
def source():
    return plan_blueprint(ROOT / "generation/blueprints/friendship.yaml", 42)


def with_initial_rival(source, *, future=False, visible=False):
    blueprint = source.blueprint.model_copy(deep=True)
    blueprint.entities.append(
        Entity(id="rival_place", kind="location", name="느티나무 작업실", profile="다른 작업 공간")
    )
    rival = Fact(
        id="rival_workshop",
        subject="ex_mira",
        predicate="workshop",
        value="rival_place",
        entity_ref=True,
        known_by=["ex_mira", "ex_yeji"],
    )
    blueprint.initial_facts.append(rival)
    next(q for q in blueprint.questions if q.id == "ex_q_chain").perspective = "ex_yeji"
    event = Event(
        id="rival_disclosure",
        kind=EventKind.DISCLOSURE,
        actor="ex_mira",
        audience=["ex_mira", "ex_jun", *(["ex_yeji"] if visible else [])],
        shares=rival.id,
        summary="다른 공방을 알려 준다.",
        evidence_terms=["느티나무 작업실"],
    )
    if future:
        scene = blueprint.scenes[-1].model_copy(
            update={
                "id": "future_scene",
                "timestamp": blueprint.scenes[-1].timestamp + timedelta(days=1),
                "events": [event],
            }
        )
        blueprint.scenes.append(scene)
    else:
        blueprint.scenes[0].events.append(event)
    return sealed_plan(blueprint, source.seed)


def test_competitor_realization_must_precede_cutoff(source):
    proposal = with_initial_rival(source, future=True, visible=True)
    assert any("no competing value" in e for e in validate_reasoning_design(proposal).errors)


def test_initial_world_knowledge_does_not_replace_audible_dialogue(source):
    hidden = with_initial_rival(source, visible=False)
    assert any("no competing value" in e for e in validate_reasoning_design(hidden).errors)
    visible = with_initial_rival(source, visible=True)
    assert validate_reasoning_design(visible).errors == []


@pytest.mark.parametrize(
    ("predicate", "value", "other_kind", "other_value"),
    [
        ("rule", "신발 벗기", "group", "각자 쓴 만큼 내기"),
        ("open_hours", "아침 7시부터", "location", "밤 9시까지"),
        ("capacity", "부스 12개", "location", "40명"),
        ("free_day", "목요일", "location", "금요일"),
        ("free_day", "목요일", "person", "목 요 일"),
    ],
)
def test_known_incompatible_comparisons_are_rejected(predicate, value, other_kind, other_value):
    kind = "person" if predicate == "free_day" else "location"
    entities = {
        "one": Entity(id="one", kind=kind, name="첫 대상", profile="첫 대상"),
        "two": Entity(id="two", kind=other_kind, name="다른 대상", profile="다른 대상"),
    }
    fact = Fact(id="fact", subject="one", predicate=predicate, value=value)
    rival = Fact(id="rival", subject="two", predicate=predicate, value=other_value)
    assert not comparable_facts(fact, rival, entities)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0412", "0413"),
        ("목요일", "금요일"),
        ("월·목", "화·금"),
        ("월요일과 수요일", "화요일과 목요일"),
    ],
)
def test_alternatives_preserve_codes_and_weekday_word_structure(value, expected):
    fact = Fact(id="fact", subject="person", predicate="free_day", value=value)
    assert alternate_text(fact, direction=1) == expected


def test_unsupported_domains_need_authored_values():
    fact = Fact(id="fact", subject="person", predicate="unknown_dimension", value="평일")
    with pytest.raises(ValueError, match="authored alternative"):
        alternate_text(fact)


def test_ids_keep_long_prefixes_distinct_and_tablet_values_are_authored():
    assert stable_id("a" * 55 + "one", "scene") != stable_id("a" * 55 + "two", "scene")
    assert len(stable_id("a" * 80, "scene")) <= 80
    fact = Fact(id="fact", subject="person", predicate="tablet", value="신티크 16")
    assert alternate_text(fact) == "아이패드 프로"


def test_repair_preserves_source_and_replays_every_answer(source):
    before = canonical(source.model_dump(mode="json"))
    repaired, report = repair_reasoning_plan(source, {"ex_q_chain"})
    assert canonical(source.model_dump(mode="json")) == before
    assert repaired.fingerprint != source.fingerprint
    assert Plan.model_validate_json(repaired.model_dump_json()) == repaired
    assert repaired == repair_reasoning_plan(source, {"ex_q_chain"})[0]
    assert report["structural_gate_errors"] == []
    assert report["source_answers_preserved"] == len(source.blueprint.questions)
    assert min(report["planned_hop_gaps"].values()) >= 50
    assert report["dialogue_generated"] is False and report["human_certified"] is False
    assert report["compatible_with_existing_generation_scope"] is False
    states = timeline(repaired.blueprint)
    original = timeline(source.blueprint)
    old_questions = {q.id: q for q in source.blueprint.questions}
    inverse = {new: old for old, new in report["question_id_map"].items()}
    entities = {e.id: e for e in repaired.blueprint.entities}
    old_entities = {e.id: e for e in source.blueprint.entities}
    for q in repaired.blueprint.questions:
        old = old_questions[inverse.get(q.id, q.id)]
        assert answer_at(q, states[q.scene_id], entities) == answer_at(
            old, original[old.scene_id], old_entities
        )
    assert "ex_q_chain" not in {q.id for q in repaired.blueprint.questions}
    assert {e.id: e.profile for e in repaired.blueprint.entities if e.kind == "object"} == {
        e.id: e.profile for e in source.blueprint.entities if e.kind == "object"
    }


def test_last_hop_packet_has_no_anchor_history_or_question_labels(source):
    repaired, report = repair_reasoning_plan(source, {"ex_q_chain"})
    q = next(q for q in repaired.blueprint.questions if q.id in report["selected_question_ids"])
    target = q.facts[-1]
    index = next(
        i
        for i, s in enumerate(repaired.blueprint.scenes)
        if any(e.writes and e.writes.id == target for e in s.events)
    )
    packet = scene_packet(repaired, index)
    payload = packet["input"]
    assert packet["input_sha256"] == digest(payload)
    assert payload["previous_scenes"] == []
    assert payload["required_prior_facts"] == []
    text = canonical(payload)
    assert "ex_projector" not in text
    assert "영사기" not in text
    assert q.text not in text
    assert "questions" not in payload and "canonical_answer" not in text


def test_symbolic_controls_change_answer_when_bridge_changes(source):
    repaired, report = repair_reasoning_plan(source, {"ex_q_chain"})
    q = next(q for q in repaired.blueprint.questions if q.id in report["selected_question_ids"])
    controls = symbolic_controls(repaired, q, report)
    assert len(controls) == 4
    full = controls[0]["actual_local_graph_values"]
    assert all(row["passed"] and row["natural_dialogue_answerability"] is None for row in controls)
    assert all(not row["human_certified"] for row in controls)
    assert all(
        row["actual_local_graph_values"] == []
        for row in controls
        if row["condition"].startswith("remove_hop:")
    )
    assert controls[-1]["actual_local_graph_values"] != full
    assert len(controls[-1]["actual_local_graph_values"]) == 1


def test_three_hop_repair_has_real_competitors_and_intervention_controls(source):
    blueprint = source.blueprint.model_copy(deep=True)
    blueprint.initial_facts = []
    blueprint.entities.append(
        Entity(id="other_room", kind="location", name="다른 보관실", profile="별도 보관 공간")
    )
    people = [e.id for e in blueprint.entities if e.kind == "person"]
    location = next(e.id for e in blueprint.entities if e.kind == "location")
    item = next(e.id for e in blueprint.entities if e.kind == "object")
    facts = [
        Fact(
            id="link_one",
            subject=item,
            predicate="stored_at",
            value=location,
            entity_ref=True,
            known_by=people,
        ),
        Fact(
            id="link_two",
            subject=location,
            predicate="keeper",
            value=people[0],
            entity_ref=True,
            known_by=people,
        ),
        Fact(
            id="link_three",
            subject=people[0],
            predicate="free_day",
            value="월요일",
            known_by=people,
        ),
    ]
    start = source.blueprint.scenes[0].timestamp
    blueprint.scenes = [
        Scene(
            id=f"scene_{i}",
            timestamp=start + timedelta(days=i),
            participants=people,
            target_messages=8,
            complexity="ordinary",
            directions="서로 다른 사건을 말한다.",
            events=[
                Event(
                    id=f"event_{i}",
                    kind=EventKind.INTRODUCE,
                    summary="필요한 사실 하나를 말한다.",
                    actor=people[0],
                    audience=people,
                    writes=f,
                    evidence_terms=[str(f.value)],
                )
            ],
        )
        for i, f in enumerate(facts)
    ]
    old = next(q for q in blueprint.questions if q.id == "ex_q_chain")
    blueprint.questions = [
        old.model_copy(
            update={
                "id": "three_hop",
                "scene_id": "scene_2",
                "text": "영사기를 둔 곳의 관리인이 쉬는 요일은?",
                "facts": [f.id for f in facts],
                "evidence_events": [f"event_{i}" for i in range(3)],
            }
        )
    ]
    plan = sealed_plan(blueprint, source.seed)
    repaired, report = repair_reasoning_plan(plan, {"three_hop"})
    q = repaired.blueprint.questions[0]
    assert len(report["competitor_fact_ids"]) == 2
    assert report["planned_hop_gaps"][q.id] >= 50
    assert len(symbolic_controls(repaired, q, report)) == 5
    scenes = {s.id: (i, s) for i, s in enumerate(repaired.blueprint.scenes)}
    assert {p["relative"] for p in report["rival_placements"].values()} == {"before", "after"}
    for placement in report["rival_placements"].values():
        ci, canonical_scene = scenes[placement["canonical_scene_id"]]
        ri, rival_scene = scenes[placement["rival_scene_id"]]
        assert (ri < ci) == (placement["relative"] == "before")
        assert rival_scene.target_messages == canonical_scene.target_messages
        assert rival_scene.complexity == canonical_scene.complexity
        assert rival_scene.directions == canonical_scene.directions


def test_profile_task_leak_is_removed_from_regeneration_input(source):
    blueprint = source.blueprint.model_copy(deep=True)
    q = next(q for q in blueprint.questions if q.id == "ex_q_chain")
    state = timeline(blueprint)[q.scene_id]
    anchor = next(e.name for e in blueprint.entities if e.id == state.facts[q.facts[0]].subject)
    person = next(e for e in blueprint.entities if e.kind == "person")
    person.profile = f"차분한 말투를 쓴다. {anchor} 관리 업무를 맡는다."
    plan = sealed_plan(blueprint, source.seed)
    repaired, report = repair_reasoning_plan(plan, {"ex_q_chain"})
    profile = next(e.profile for e in repaired.blueprint.entities if e.id == person.id)
    assert profile == "차분한 말투를 쓴다."
    assert len(report["profile_edits"]) >= 1


@pytest.mark.parametrize(
    "ids,gap",
    [(set(), 50), ({"unknown_question"}, 50), ({"ex_q_workshop"}, 50), ({"ex_q_chain"}, 1)],
)
def test_invalid_repair_scope_is_rejected(source, ids, gap):
    with pytest.raises(ValueError):
        repair_reasoning_plan(source, ids, min_hop_gap=gap)
