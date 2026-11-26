"""Full histories, semantic aliases, scoped edits and role cues are reviewable."""

from datetime import timedelta

import pytest
from fixtures.build_example import ROOT

from komembench.io import digest
from komembench.models import AnswerType, Category
from komembench.planning.reasoning_repair import alternate_text, repair_reasoning_plan, sealed_plan
from komembench.planning.reasoning_semantics import (
    ReasoningEdits,
    RivalEdit,
    full_world_controls,
    history_wording_issues,
    permitted_world_rows,
    solve_world_query,
    subject_role_issue,
    temporal_query,
)
from komembench.planning.world import (
    Entity,
    Event,
    EventKind,
    Fact,
    QuestionSpec,
    Scene,
    State,
    plan_blueprint,
)


@pytest.fixture
def history():
    entities = {
        name: Entity(id=name, kind="person", name=name, profile="친구")
        for name in ["one", "two", "three"]
    }
    entities["box"] = Entity(id="box", kind="object", name="상자", profile="공용 물건")
    facts = [
        Fact(id=f"owner_{i}", subject="box", predicate="owner", value=name, entity_ref=True)
        for i, name in enumerate(["one", "two", "three"], 1)
    ]
    facts += [
        Fact(id=f"attribute_{i}", subject=name, predicate="major", value=f"전공{i}")
        for i, name in enumerate(["one", "two", "three"], 1)
    ]
    state = State(
        facts={f.id: f for f in facts},
        current={f.slot: f.id for f in facts},
        knowledge={"viewer": {f.id for f in facts}},
    )
    q = QuestionSpec(
        id="question",
        scene_id="scene",
        text="첫 번째 소유권 변경 직후 주인의 전공은?",
        category=Category.MULTIHOP,
        difficulty="hard",
        answer_type=AnswerType.TEXT,
        operation="follow",
        facts=["owner_2", "attribute_2"],
        current=False,
    )
    return state, q, entities


@pytest.mark.parametrize(
    "text", ["상자를 처음 가졌던 사람의 전공은?", "상자를 원래 갖고 있던 사람의 전공은?"]
)
def test_first_wording_cannot_point_to_second_owner(history, text):
    state, q, _ = history
    q.text = text
    assert "first_wording_points_to_later_version" in history_wording_issues(q, state)


def test_multiple_changes_need_a_specific_change_and_correct_ordinal(history):
    state, q, _ = history
    q.text = "소유자가 바뀌기 전 주인의 전공은?"
    assert "ambiguous_change_with_multiple_versions" in history_wording_issues(q, state)
    q.text = "첫 번째 소유권 변경 전 주인의 전공은?"
    assert "ordinal_wording_points_to_different_version" in history_wording_issues(q, state)
    q.text = "두 번째 소유권 변경 전 주인의 전공은?"
    assert history_wording_issues(q, state) == []
    q.text = "첫 번째 소유권 변경 직후 주인의 전공은?"
    assert history_wording_issues(q, state) == []


def test_full_history_query_resolves_versions_without_gold_fact_ids(history):
    state, q, entities = history
    query = temporal_query(q, state)
    assert query["version_policies"] == [{"mode": "ordinal", "version": 2}, {"mode": "current"}]
    assert "owner_2" not in str(query) and "attribute_2" not in str(query)
    rows = permitted_world_rows(state, None)
    assert solve_world_query(query, rows, entities) == ["전공2"]
    assert solve_world_query(query, list(reversed(rows)), entities) == ["전공2"]
    query["version_policies"][0] = {"mode": "current"}
    assert solve_world_query(query, rows, entities) == ["전공3"]
    removed = [row for row in rows if row["fact"]["id"] != "owner_3"]
    assert solve_world_query(query, removed, entities) == []


def test_world_view_excludes_unknown_facts(history):
    state, _, _ = history
    state.knowledge["viewer"] = {"owner_2", "attribute_2"}
    assert {row["fact"]["id"] for row in permitted_world_rows(state, "viewer")} == {
        "owner_2",
        "attribute_2",
    }


def test_semantic_alias_survives_literal_removal():
    entities = {"place": Entity(id="place", kind="location", name="보관실", profile="보관 공간")}
    rows = [
        {
            "fact": {
                "id": fid,
                "subject": "place",
                "predicate": predicate,
                "value": "별 그림",
                "entity_ref": False,
            },
            "version": 1,
            "current": True,
        }
        for fid, predicate in [("first", "marker"), ("second", "recovery_marker")]
    ]
    query = {
        "anchor": "place",
        "relations": ["recovery_marker"],
        "version_policies": [{"mode": "current"}],
    }
    assert solve_world_query(query, rows, entities) == ["별 그림"]
    assert solve_world_query(query, rows[:1], entities) == ["별 그림"]
    assert solve_world_query(query, [], entities) == []
    rows[0]["fact"]["value"] = "다른 그림"
    assert len(solve_world_query(query, rows, entities)) == 2


@pytest.mark.parametrize(
    "name,predicate",
    [
        ("카페 '나무'", "trunk_note"),
        ("사물함 3번", "opening_time"),
        ("회의실 A", "editor"),
        ("책방 창가 책장", "parking"),
        ("셀프스토리지 12번 칸", "room_user"),
    ],
)
def test_known_location_role_mismatches_are_detected(name, predicate):
    entity = Entity(id="place", kind="location", name=name, profile="별도 장소")
    fact = Fact(id="fact", subject=entity.id, predicate=predicate, value="값")
    assert subject_role_issue(fact, entity) == "incompatible_location_role"


def test_person_biography_conflicts_are_detected():
    person = Entity(id="person", kind="person", name="연구자", profile="석사과정 1년차")
    fact = Fact(id="fact", subject=person.id, predicate="major", value="생물학과 4학년")
    assert subject_role_issue(fact, person) == "graduate_profile_undergraduate_grade"
    fact.value = "생물학과 석사 1학년"
    assert subject_role_issue(fact, person) is None
    person.profile = "은퇴한 교사"
    fact.predicate = "company_area"
    assert subject_role_issue(fact, person) == "retired_profile_current_company"


def test_authoring_edits_are_input_bound_and_change_question_identity():
    plan = plan_blueprint(ROOT / "generation/blueprints/friendship.yaml", 42)
    first = ReasoningEdits(
        source_fingerprint=plan.fingerprint,
        questions={"ex_q_chain": "영사기 주인이 이용하는 작업실 이름은?"},
        rationale="질문 명료화",
    )
    a, ra = repair_reasoning_plan(plan, {"ex_q_chain"}, edits=first)
    first.questions["ex_q_chain"] = "현재 영사기 주인이 쓰는 공방 이름은?"
    b, rb = repair_reasoning_plan(plan, {"ex_q_chain"}, edits=first)
    assert ra["selected_question_ids"] != rb["selected_question_ids"]
    assert a.fingerprint != b.fingerprint
    first.source_fingerprint = "0" * 64
    with pytest.raises(ValueError, match="stale"):
        repair_reasoning_plan(plan, {"ex_q_chain"}, edits=first)
    first.source_fingerprint = plan.fingerprint
    first.questions["not_selected"] = "다른 질문"
    with pytest.raises(ValueError, match="scope"):
        repair_reasoning_plan(plan, {"ex_q_chain"}, edits=first)


def test_authoring_edits_cannot_certify_or_have_ambiguous_subjects():
    with pytest.raises(ValueError, match="certify"):
        ReasoningEdits(source_fingerprint="0" * 64, rationale="검토", human_certified=True)
    with pytest.raises(ValueError, match="exactly one"):
        RivalEdit(rationale="검토")


def test_full_world_controls_keep_dialogue_answerability_unlabelled():
    source = plan_blueprint(ROOT / "generation/blueprints/friendship.yaml", 42)
    plan, report = repair_reasoning_plan(source, {"ex_q_chain"})
    q = next(q for q in plan.blueprint.questions if q.id in report["selected_question_ids"])
    controls = full_world_controls(plan, q, report["competitor_fact_ids"])
    assert len(controls) == 6
    assert all(
        row["natural_dialogue_answerability"] is None and not row["human_certified"]
        for row in controls
    )
    assert len(controls[0]["input"]["facts"]) > len(q.facts) + 1
    assert all(row["input_sha256"] == digest(row["input"]) for row in controls)
    assert all(
        row["passed"] is None for row in controls if row["condition"].startswith("remove_hop:")
    )
    assert all(
        row["passed"] is True for row in controls if not row["condition"].startswith("remove_hop:")
    )


@pytest.mark.parametrize(
    "value,predicate,expected",
    [
        ("0412", "door_code", "0411"),
        ("10시", "arrival", "9시"),
        ("12월 31일", "defense", "12월 30일"),
        ("1월", "vacation", "2월"),
    ],
)
def test_numeric_edits_preserve_codes_and_calendar_bounds(value, predicate, expected):
    fact = Fact(id="fact", subject="person", predicate=predicate, value=value)
    assert alternate_text(fact, direction=-1) == expected


def test_default_numeric_edits_use_both_directions():
    values = {
        alternate_text(Fact(id=f"fact_{i}", subject="person", predicate="wake", value="5시"))
        for i in range(20)
    }
    assert values == {"4시", "6시"}


def test_marker_edits_need_an_authored_value_instead_of_a_shared_distractor():
    with pytest.raises(ValueError, match="authored marker"):
        alternate_text(Fact(id="marker", subject="place", predicate="marker", value="달 그림"))


def test_complete_control_records_surviving_alias_as_review_not_automatic_abstention():
    source = plan_blueprint(ROOT / "generation/blueprints/friendship.yaml", 42)
    blueprint = source.blueprint.model_copy(deep=True)
    people = [e.id for e in blueprint.entities if e.kind == "person"]
    location = next(e.id for e in blueprint.entities if e.kind == "location")
    item = next(e.id for e in blueprint.entities if e.kind == "object")
    blueprint.initial_facts = []
    blueprint.entities.append(
        Entity(id="other_place", kind="location", name="다른 보관실", profile="별도 보관 공간")
    )
    facts = [
        Fact(
            id="bridge",
            subject=item,
            predicate="stored_at",
            value=location,
            entity_ref=True,
            known_by=people,
        ),
        Fact(
            id="early_marker",
            subject=location,
            predicate="marker",
            value="별 그림",
            known_by=people,
        ),
        Fact(
            id="later_marker",
            subject=location,
            predicate="recovery_marker",
            value="별 그림",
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
                    summary="사실을 말한다.",
                    actor=people[0],
                    audience=people,
                    writes=fact,
                )
            ],
        )
        for i, fact in enumerate(facts)
    ]
    blueprint.questions = [
        QuestionSpec(
            id="alias_question",
            scene_id="scene_2",
            text="영사기를 둔 장소의 표시는?",
            category=Category.MULTIHOP,
            difficulty="hard",
            answer_type=AnswerType.TEXT,
            operation="follow",
            facts=["bridge", "later_marker"],
            evidence_events=["event_0", "event_2"],
        )
    ]
    plan = sealed_plan(blueprint, 42)
    edits = ReasoningEdits(
        source_fingerprint=plan.fingerprint,
        rivals={
            "later_marker": RivalEdit(
                subject_id="other_place", value="달 그림", rationale="다른 장소의 표시"
            )
        },
        rationale="대체 경로 검사",
    )
    repaired, report = repair_reasoning_plan(plan, {"alias_question"}, edits=edits)
    q = next(q for q in repaired.blueprint.questions if q.id in report["selected_question_ids"])
    controls = full_world_controls(repaired, q, report["competitor_fact_ids"])
    literal = next(row for row in controls if row["condition"] == "remove_hop:later_marker")
    assert literal["diagnostic"] == "alternate_path_survives"
    assert literal["passed"] is None and literal["expected_world_values"] is None
    assert literal["actual_world_values"] == ["별 그림"]
    whole = next(row for row in controls if row["condition"] == "remove_semantic_hop:later_marker")
    assert whole["passed"] is True and whole["actual_world_values"] == []
