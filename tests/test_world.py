from datetime import timedelta

import pytest
from fixtures.build_example import ROOT, fixture

from komembench.generation.pipeline import assembled
from komembench.planning.world import EventKind, plan_blueprint, timeline
from komembench.validation.alignment import inspect_scene


def test_planning_reproducible_and_seeded():
    blueprint = ROOT / "generation/blueprints/friendship.yaml"
    assert plan_blueprint(blueprint, 42) == plan_blueprint(blueprint, 42)
    assert plan_blueprint(blueprint, 42).fingerprint != plan_blueprint(blueprint, 36).fingerprint


def test_world_versioned_ownership_relationship_and_dates():
    plan, _, _ = fixture()
    states = timeline(plan.blueprint)
    opening, middle, final = [states[scene.id] for scene in plan.blueprint.scenes]
    assert opening.current["ex_projector", "owner", None] == "ex_owner_old"
    assert middle.current["ex_projector", "owner", None] == "ex_owner_new"
    assert middle.current["ex_jun", "relationship", "ex_yeji"] == "ex_pair_active"
    assert final.current["ex_jun", "relationship", "ex_yeji"] == "ex_pair_ended"
    assert opening.facts["ex_date_old"].value == "2026-10-10"
    assert middle.facts["ex_date_new"].value == "2026-10-09"
    assert not final.knows(None, "ex_unknown_donor")


def test_knowledge_respects_recipient_and_disclosure_time():
    plan, _, _ = fixture()
    states = timeline(plan.blueprint)
    assert states["ex_setup"].knows("ex_yeji", "ex_key_place")
    assert not states["ex_changes"].knows("ex_jun", "ex_key_place")
    assert states["ex_return"].knows("ex_jun", "ex_key_place")


@pytest.mark.parametrize(
    "error", ["owner", "ordering", "precondition", "timestamp", "disclosure", "dissolution"]
)
def test_impossible_transitions_fail(error):
    plan, _, _ = fixture()
    _opening, middle, last = plan.blueprint.scenes
    transfer = middle.events[1]
    if error == "owner":
        transfer.actor = "ex_yeji"
    elif error == "ordering":
        transfer.depends_on = ["ex_ev_end_pair"]
    elif error == "precondition":
        transfer.requires_current = ["ex_date_old"]
    elif error == "timestamp":
        last.timestamp = middle.timestamp - timedelta(minutes=1)
    elif error == "disclosure":
        last.events[0].actor = "ex_jun"
    else:
        assert middle.events[2].kind == EventKind.RELATIONSHIP
        middle.events[2].writes.value = "종료"
    with pytest.raises(ValueError):
        timeline(plan.blueprint)


def test_alignment_checks_missing_ordered_and_private_evidence():
    plan, drafts, _ = fixture()
    scene = plan.blueprint.scenes[0]
    original = drafts[scene.id]
    draft = original.model_copy(deep=True)
    draft.messages[8].audience = scene.participants
    assert any("wrong audience" in issue for issue in inspect_scene(plan, scene, draft).errors)
    draft = original.model_copy(deep=True)
    draft.messages[1].event_ids = []
    assert any(
        "mandatory event missing" in issue for issue in inspect_scene(plan, scene, draft).errors
    )
    draft = original.model_copy(deep=True)
    draft.messages[1], draft.messages[3] = draft.messages[3], draft.messages[1]
    assert any("out of event order" in issue for issue in inspect_scene(plan, scene, draft).errors)


def test_alignment_ambiguous_terms_and_review_hash():
    plan, drafts, reviews = fixture()
    scene = plan.blueprint.scenes[0]
    draft = drafts[scene.id]
    draft.messages[1].text = "그건 내 걸로 쓰자."
    report = inspect_scene(plan, scene, draft)
    assert report.review_flags and not report.errors
    with pytest.raises(ValueError, match="stale"):
        assembled(plan, drafts, reviews, source="hand-authored")


def test_question_construction_world_answers_and_private_provenance():
    plan, drafts, reviews = fixture()
    data, provenance = assembled(plan, drafts, reviews, source="hand-authored")
    rows = {row.question_id: row for row in data.gold}
    assert rows["ex_q_chain"].canonical_answer == "은행나무 공방"
    assert rows["ex_q_chain"].reasoning_depth == 2
    assert rows["ex_q_early_private"].canonical_answer is None
    assert rows["ex_q_late_known"].required_evidence_ids == ["ex_friends_m00023"]
    assert rows["ex_q_current_date"].canonical_answer == "2026-10-09"
    assert rows["ex_q_before_date"].canonical_answer == "2026-10-10"
    assert provenance["seed"] == 42
    assert provenance["event_alignment"]["ex_ev_transfer"] == ["ex_friends_m00015"]


def test_question_evidence_must_entail_facts_and_be_visible():
    plan, drafts, reviews = fixture()
    chain = next(q for q in plan.blueprint.questions if q.operation == "follow")
    chain.evidence_events = ["ex_ev_transfer"]
    with pytest.raises(ValueError, match="does not cover"):
        assembled(plan, drafts, reviews, source="hand-authored")
    plan, drafts, reviews = fixture()
    late = next(q for q in plan.blueprint.questions if q.id == "ex_q_late_known")
    late.evidence_events = ["ex_ev_secret"]
    with pytest.raises(ValueError, match="outside evaluation scope"):
        assembled(plan, drafts, reviews, source="hand-authored")


def test_dialogue_flags_accidental_disclosure_outside_event_alignment():
    plan, drafts, _ = fixture()
    scene = plan.blueprint.scenes[1]
    draft = drafts[scene.id]
    draft.messages[-1].text = "귤 상자 밑에 그 열쇠 있잖아."
    quality = inspect_scene(plan, scene, draft)
    assert not quality.errors
    assert any("possible disclosure of ex_key_place" in flag for flag in quality.review_flags)


def test_current_question_cannot_silently_target_a_superseded_fact():
    plan, _, _ = fixture()
    spec = next(
        question for question in plan.blueprint.questions if question.id == "ex_q_before_date"
    )
    spec.scene_id = "ex_return"
    with pytest.raises(ValueError, match="out-of-date fact"):
        timeline(plan.blueprint)
