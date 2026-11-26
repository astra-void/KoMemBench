"""Private candidate preparation leaves independent judgments unanswered and data bound."""

import json

import pytest
from fixtures.build_example import ROOT, fixture

from komembench.generation.question_review import QuestionChecks
from komembench.io import read_jsonl
from komembench.models import Category, QuestionCandidate, Split
from komembench.planning.reasoning_quality import validate_reasoning_design
from komembench.planning.world import Entity, Event, EventKind, Fact
from komembench.review.blind import prepare_blind_review
from komembench.review.readiness import prepare_candidate
from komembench.validation.dataset import load_dataset
from komembench.validation.reasoning import audit_reasoning


@pytest.fixture
def source():
    data = load_dataset(ROOT / "datasets/examples")
    refs = [
        QuestionCandidate.model_validate(
            g.model_dump(exclude={"review_status", "evidence_sufficiency"})
        )
        for g in data.gold
    ]
    data = data.model_copy(update={"gold": None})
    return data, refs


def test_blind_materials_filter_every_message_and_contain_no_proposed_answers(tmp_path, source):
    data, refs = source
    out = tmp_path / "private/review"
    result = prepare_blind_review(data, refs, out)
    assert result["human_approvals_created"] == 0
    assert result["status"] == "awaiting_two_independent_human_reviews"
    packets = [
        json.loads(line) for line in (out / "blind/questions.jsonl").read_text().splitlines()
    ]
    assert len(packets) == 12
    for packet in packets:
        q = packet["question"]
        assert set(packet) == {"question", "permitted_dialogue", "speakers"}
        for m in packet["permitted_dialogue"]:
            assert m["turn"] <= q["evaluation_turn"]
            assert q["perspective"] is None or q["perspective"] in m["audience"]
    for role in ["primary", "independent"]:
        form = json.loads((out / f"blind/{role}.template.json").read_text())
        assert form["reviewer"] is None and form["reviewed_at"] is None
        assert len(form["observations"]) == 12
        for row in form["observations"].values():
            assert row["answerable"] is None and row["answer"] is None
            assert row["evidence_message_ids"] == []
            assert set(row["checks"]) == set(QuestionChecks.model_fields)
            assert all(value is None for value in row["checks"].values())
    review = json.loads((out / "organizer/review.template.json").read_text())
    assert review["approved_question_ids"] == []
    assert len(read_jsonl(out / "organizer/candidates.jsonl", QuestionCandidate)) == 12
    with pytest.raises(ValueError, match="empty"):
        prepare_blind_review(data, refs, out)
    with pytest.raises(ValueError, match="hidden labels"):
        prepare_blind_review(data, refs, tmp_path / "public")


def test_candidate_reclassifies_only_a_bound_collapsed_chain(tmp_path, source):
    data, refs = source
    data.conversations[0].split = Split.DEV
    data.identities[0].split = Split.DEV
    plan, _, _ = fixture()
    chain = next(g for g in refs if g.question_id == "ex_q_chain")
    chain.reasoning_depth = 1
    audit = audit_reasoning(data, refs, plans=[plan], require_world_coverage=True)
    out = tmp_path / "private/candidate"
    manifest = prepare_candidate({Split.DEV: data}, {Split.DEV: refs}, {Split.DEV: audit}, out)
    assert manifest["reclassified_questions"] == 1
    assert manifest["multi_hop_questions"] == 0
    assert manifest["human_certified_questions"] == 0
    assert not manifest["publishable_leaderboard"]
    fixed = read_jsonl(out / "dataset/dev/private/provisional-gold.jsonl", QuestionCandidate)
    after = next(g for g in fixed if g.question_id == chain.question_id)
    assert after.category == Category.FACT
    assert after.canonical_answer == chain.canonical_answer
    assert chain.category == Category.MULTIHOP
    assert len(manifest["files_sha256"]) == 4
    with pytest.raises(ValueError, match="empty"):
        prepare_candidate({Split.DEV: data}, {Split.DEV: refs}, {Split.DEV: audit}, out)
    refs[0].variants = ["stale reference"]
    with pytest.raises(ValueError, match="stale"):
        prepare_candidate(
            {Split.DEV: data}, {Split.DEV: refs}, {Split.DEV: audit}, tmp_path / "private/stale"
        )


def test_future_plan_gate_requires_realized_competing_values_and_distinct_scenes():
    plan, _, _ = fixture()
    assert any("no competing value" in e for e in validate_reasoning_design(plan).errors)
    blueprint = plan.blueprint.model_copy(deep=True)
    blueprint.entities.append(
        Entity(
            id="ex_rival_place", kind="location", name="느티나무 작업실", profile="다른 작업 공간"
        )
    )
    rival = Fact(
        id="ex_rival_workshop",
        subject="ex_mira",
        predicate="workshop",
        value="ex_rival_place",
        entity_ref=True,
        known_by=["ex_mira", "ex_yeji", "ex_jun"],
    )
    blueprint.initial_facts.append(rival)
    revised = plan.model_copy(update={"blueprint": blueprint})
    assert any("no competing value" in e for e in validate_reasoning_design(revised).errors)
    blueprint.initial_facts.pop()
    blueprint.scenes[0].events.append(
        Event(
            id="ex_ev_rival_workshop",
            kind=EventKind.INTRODUCE,
            summary="미라가 자기 작업 공간을 말한다.",
            actor="ex_mira",
            audience=["ex_mira", "ex_yeji", "ex_jun"],
            writes=rival,
            evidence_terms=["느티나무 작업실"],
        )
    )
    assert validate_reasoning_design(revised).errors == []
    blueprint.questions = [q for q in blueprint.questions if q.id == "ex_q_chain"]
    transfer = blueprint.scenes[1].events.pop(1)
    blueprint.scenes[0].events.append(transfer)
    assert any("distinct scene" in e for e in validate_reasoning_design(revised).errors)


def test_recent_context_control_uses_only_the_last_k_ingested_turns():
    from komembench.evaluation.memory import RecentContext

    system = RecentContext()
    system.reset({})
    for n in range(5):
        system.ingest({"id": f"m{n}", "text": "현재까지 전달된 발화"})
    assert system.retrieve({}, 2).message_ids == ["m3", "m4"]
    assert system.retrieve({}, 0).message_ids == []
    system.reset({})
    assert system.retrieve({}, 2).message_ids == []


def test_shared_reader_payload_has_only_public_fields_and_lossless_allowed_rows(source):
    from komembench.evaluation.baselines import permitted_messages, question_view
    from komembench.evaluation.leaderboard_prompt import reader_input

    data, _ = source
    q = next(q for q in data.questions if q.question_id == "ex_q_early_private")
    conversation = data.conversations[0]
    messages = permitted_messages(conversation, q)
    speakers = question_view(conversation, q, messages)["speakers"]
    payload = reader_input(q, messages, speakers)
    assert set(payload) == {"question", "speakers", "messages"}
    assert len(payload["messages"]) == len(messages)
    assert "canonical_answer" not in json.dumps(payload)
    for row, message in zip(payload["messages"], messages, strict=True):
        assert row[0] == message.id and row[-1] == message.text
        assert speakers[row[3]]["id"] == message.speaker_id
        assert q.perspective in [speakers[i]["id"] for i in row[4]]
