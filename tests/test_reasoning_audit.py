"""Multi-hop validity: declared depth versus what the dialogue actually requires."""

import json

import pytest
from fixtures.build_example import ROOT

from komembench.evaluation.metrics import evaluate
from komembench.io import read_jsonl
from komembench.models import Submission
from komembench.planning.world import Fact, plan_blueprint
from komembench.validation.dataset import load_dataset
from komembench.validation.reasoning import (
    audit_reasoning,
    superseded_answers,
    validated_depths,
)

EXAMPLE = ROOT / "datasets/examples"
BLUEPRINT = ROOT / "generation/blueprints/friendship.yaml"


@pytest.fixture
def example():
    return load_dataset(EXAMPLE)


@pytest.fixture
def alignment():
    provenance = json.loads((EXAMPLE / "private/provenance.json").read_text())
    return {"ex_friends": provenance["event_alignment"]}


@pytest.fixture
def plan():
    return plan_blueprint(BLUEPRINT, 42)


def audit_rows(data, plan, alignment, **kwargs):
    result = audit_reasoning(data, list(data.gold), plans=[plan], alignment=alignment, **kwargs)
    return result, {row["question_id"]: row for row in result["questions"]}


def test_example_chain_collapses_because_final_relation_is_unique(example, plan, alignment):
    # Only Junho has a workshop, so "who owns the projector" is not needed to find it.
    result, rows = audit_rows(example, plan, alignment)
    chain = rows["ex_q_chain"]
    assert chain["declared_depth"] == 2
    assert chain["world_depth_bound"] == 1
    assert chain["empirical_depth_upper_bound"] == 1
    assert chain["verdict"] == "invalid_multi_hop"
    assert chain["action"] == "regenerate_or_human_review"
    codes = {f["code"] for f in chain["flags"]}
    assert "final_relation_unambiguous" in codes
    assert chain["minimal_sufficient_sets"] == [["ex_friends_m00004", "ex_friends_m00015"]]
    # The lexical auditor does not model the "네" addressee resolved by turn 14.
    assert {row["removed_id"]: row["status"] for row in chain["leave_one_out"]} == {
        "ex_friends_m00004": "necessary_lexically",
        "ex_friends_m00014": "redundant_within_required",
        "ex_friends_m00015": "necessary_lexically",
    }
    assert result["summary"]["declared_multi_hop_invalid"] == 1
    # Single-fact questions keep depth one and are not flagged.
    assert rows["ex_q_workshop"]["verdict"] == "pass"


def test_competing_fact_restores_chain_depth(example, plan, alignment):
    # Give Mira her own workshop. Now the projector owner must be resolved first.
    blueprint = plan.blueprint.model_copy(deep=True)
    rival = Fact(
        id="ex_mira_place",
        subject="ex_mira",
        predicate=blueprint.initial_facts[0].predicate,
        value="ex_place_rival",
        known_by=["ex_mira", "ex_yeji", "ex_jun"],
    )
    workshop = next(
        f for s in blueprint.scenes for e in s.events if (f := e.writes) and f.id == "ex_jun_place"
    )
    rival = rival.model_copy(update={"predicate": workshop.predicate, "entity_ref": False})
    blueprint.initial_facts.append(rival.model_copy(update={"value": "느티나무 작업실"}))
    rebuilt = plan.model_construct(**{**plan.__dict__, "blueprint": blueprint})
    _, rows = audit_rows(example, rebuilt, alignment)
    chain = rows["ex_q_chain"]
    assert chain["world_depth_bound"] == 2
    assert chain["hops"][1]["competing_fact_ids"] == ["ex_mira_place"]
    codes = {f["code"] for f in chain["flags"]}
    assert "final_relation_unambiguous" not in codes


def test_later_turn_that_restates_the_whole_chain_is_detected(example, plan, alignment):
    data = example.model_copy(deep=True)
    last = data.conversations[0].messages[29]
    last.text = "그 영사기 결국 준호 거 됐고, 준호는 은행나무 공방에서 손본대."
    _, rows = audit_rows(data, plan, alignment)
    chain = rows["ex_q_chain"]
    flags = {f["code"]: f for f in chain["flags"]}
    assert flags["later_consolidation"]["message_ids"] == ["ex_friends_m00030"]
    assert chain["empirical_depth_upper_bound"] == 1


def test_bridge_or_answer_in_question_wording(example, plan, alignment):
    data = example.model_copy(deep=True)
    question = next(q for q in data.questions if q.question_id == "ex_q_chain")
    question.question = "영화가 끝난 뒤 준호가 평소 저녁에 쓰는 공방은 어디인가?"
    _, rows = audit_rows(data, plan, alignment)
    assert "bridge_in_question" in {f["code"] for f in rows["ex_q_chain"]["flags"]}
    question.question = "은행나무 공방이라는 이름의 작업실은 누가 쓰나? 공방 이름을 답하라."
    _, rows = audit_rows(data, plan, alignment)
    assert rows["ex_q_chain"]["flags"][0]["code"] == "answer_in_question"


def test_leave_one_out_finds_alternate_turn_instead_of_declaring_impossible(
    example, plan, alignment
):
    data = example.model_copy(deep=True)
    data.conversations[0].messages[20].text = "준호 은행나무 공방 열쇠 아직 있어?"
    _, rows = audit_rows(data, plan, alignment)
    removal = {r["removed_id"]: r for r in rows["ex_q_chain"]["leave_one_out"]}
    assert removal["ex_friends_m00004"]["status"] == "alternate_path_found"
    assert removal["ex_friends_m00004"]["alternate_message_ids"] == {
        "ex_jun_place": ["ex_friends_m00021"]
    }
    assert "alternate_evidence_path" in {f["code"] for f in rows["ex_q_chain"]["flags"]}


def test_gold_only_tier_without_world_plan(example):
    result = audit_reasoning(example, list(example.gold))
    rows = {row["question_id"]: row for row in result["questions"]}
    assert result["world_tier_scenarios"] == []
    chain = rows["ex_q_chain"]
    assert not chain["world_tier"]
    # Without the plan the audit cannot prove a collapse; it asks for review instead.
    assert chain["verdict"] in {"review", "pass"}
    assert chain["empirical_depth_upper_bound"] == 2


def test_unknown_value_visible_in_permitted_view(example, plan, alignment):
    data = example.model_copy(deep=True)
    data.conversations[0].messages[6].text = "열쇠? 귤 상자 밑이라던데. 편의점 들르고 올게."
    _, rows = audit_rows(data, plan, alignment)
    flags = {f["code"]: f for f in rows["ex_q_early_private"]["flags"]}
    assert flags["unknown_value_visible"]["facts"][0]["message_ids"] == ["ex_friends_m00007"]


def test_audit_feeds_validated_depth_and_stale_answer_diagnostics(example, plan, alignment):
    result, _ = audit_rows(example, plan, alignment)
    stale = superseded_answers(result)
    assert stale["ex_q_current_date"] == ["2026-10-10"]
    assert stale["ex_q_owner_now"] == ["미라"]
    predictions = read_jsonl(ROOT / "results/example-submission.jsonl", Submission)
    report = evaluate(
        example, predictions, superseded=stale, validated_depths=validated_depths(result)
    )
    scored = {row["question_id"]: row for row in report["questions"]}
    assert scored["ex_q_current_date"]["superseded_answer"] is True
    assert scored["ex_q_chain"]["multi_hop_correct"] is True
    assert scored["ex_q_chain"]["validated_multi_hop_correct"] is None
    assert report["aggregate"]["validated_multi_hop_correct"]["n"] == 0
    assert report["reasoning_depth_basis"] == "declared+validated"
    assert set(report["groups"]["validated_reasoning_depth"]) == {"0", "1"}
    # Gold is untouched.
    assert next(g for g in example.gold if g.question_id == "ex_q_chain").reasoning_depth == 2


def test_cli_refuses_public_destination_and_writes_private(tmp_path, monkeypatch, capsys):
    from komembench.cli import main

    base = [
        "komembench",
        "audit-reasoning",
        "--dataset",
        str(EXAMPLE),
        "--plan",
        str(BLUEPRINT),
        "--provenance",
        str(EXAMPLE / "private/provenance.json"),
    ]
    monkeypatch.setattr("sys.argv", [*base, "--output", str(tmp_path / "audit.json")])
    assert main() == 2
    assert "hidden labels" in capsys.readouterr().err
    destination = tmp_path / "private" / "audit.json"
    monkeypatch.setattr("sys.argv", [*base, "--output", str(destination)])
    assert main() == 0
    assert json.loads(destination.read_text())["summary"]["declared_multi_hop_invalid"] == 1


def test_fallback_hop_assignment_does_not_fake_a_collapse(example, plan):
    # Review finding: without an event alignment, a later-hop turn that names the bridge
    # was assigned to both hops, so a genuine two-hop chain looked like a single turn.
    blueprint = plan.blueprint.model_copy(deep=True)
    blueprint.initial_facts.append(
        Fact(
            id="ex_mira_place",
            subject="ex_mira",
            predicate="workshop",
            value="느티나무 작업실",
            known_by=["ex_mira", "ex_yeji", "ex_jun"],
        )
    )
    rebuilt = plan.model_construct(**{**plan.__dict__, "blueprint": blueprint})
    data = example.model_copy(deep=True)
    data.conversations[0].messages[3].text = "준호는 저녁엔 은행나무 공방에 있어. 천은 거기 둬."
    result = audit_reasoning(data, list(data.gold), plans=[rebuilt])
    chain = next(r for r in result["questions"] if r["question_id"] == "ex_q_chain")
    assert chain["hop_assignment"] == "lexical_fallback"
    assert [h["message_ids"] for h in chain["hops"]] == [
        ["ex_friends_m00015"],
        ["ex_friends_m00004"],
    ]
    assert chain["empirical_depth_upper_bound"] == 2
    assert chain["verdict"] != "invalid_multi_hop"


def test_integer_answer_in_question_is_only_a_review_flag():
    from komembench.models import AnswerType, Category, QuestionCandidate

    data = load_dataset(EXAMPLE).model_copy(deep=True)
    question = next(q for q in data.questions if q.question_id == "ex_q_workshop")
    question.question = "3주 동안 준호가 저녁에 쓰는 작업 공간 이름은?"
    gold = QuestionCandidate(
        question_id="ex_q_workshop",
        answer_type=AnswerType.INTEGER,
        canonical_answer=3,
        category=Category.FACT,
        difficulty="easy",
        reasoning_depth=1,
        answerable=True,
        required_evidence_ids=["ex_friends_m00004"],
    )
    result = audit_reasoning(data, [gold])
    flags = {f["code"]: f for f in result["questions"][0]["flags"]}
    assert flags["answer_in_question"]["severity"] == "review"


def prefixed_release(example, plan, alignment):
    """Build a valid original namespace and the release's original-ID-hashed questions."""
    from komembench.io import digest
    from komembench.planning.world import Plan

    def prefix(value):
        if isinstance(value, str):
            return "v02_" + value if value.startswith("ex_") else value
        if isinstance(value, list):
            return [prefix(v) for v in value]
        if isinstance(value, dict):
            return {prefix(k): prefix(v) for k, v in value.items()}
        return value

    body = prefix(plan.model_dump(mode="json", exclude={"fingerprint"}))
    original = Plan.model_validate({**body, "fingerprint": digest(body)})
    data = example.model_copy(deep=True)
    for q, g in zip(data.questions, data.gold, strict=True):
        ident = f"kmb_q_{digest([original.blueprint.scenario_id, 'v02_' + q.question_id])[:24]}"
        q.question_id = g.question_id = ident
    return data, original, prefix(alignment)


def test_released_ids_match_original_plan_and_alignment_without_mutation(example, plan, alignment):
    data, original, mapped = prefixed_release(example, plan, alignment)
    before = original.model_dump(mode="json")
    audit = audit_reasoning(
        data, list(data.gold), plans=[original], alignment=mapped, require_world_coverage=True
    )
    assert audit["summary"]["world_tier_questions"] == 12
    assert audit["summary"]["gold_only_questions"] == 0
    chain = next(r for r in audit["questions"] if r["category"] == "multi_hop")
    assert chain["world_depth_bound"] == 1
    assert chain["hop_assignment"] == "event_alignment"
    assert chain["hops"][0]["message_ids"] == ["ex_friends_m00015"]
    assert audit["world_plan_sources"]["ex_friends"]["fingerprint"] == original.fingerprint
    assert original.model_dump(mode="json") == before


def test_supplied_unmatched_plans_cannot_silently_pass_strict_audit(example, plan):
    other = plan.model_copy(
        update={"blueprint": plan.blueprint.model_copy(update={"scenario_id": "unrelated"})}
    )
    with pytest.raises(ValueError, match="coverage incomplete"):
        audit_reasoning(example, list(example.gold), plans=[other], require_world_coverage=True)
    result = audit_reasoning(example, list(example.gold), plans=[other])
    assert result["summary"]["gold_only_questions"] == 12


def test_two_original_namespaces_cannot_claim_one_release_scenario(example, plan, alignment):
    data, prefixed, mapped = prefixed_release(example, plan, alignment)
    with pytest.raises(ValueError, match="multiple world plans"):
        audit_reasoning(data, list(data.gold), plans=[plan, prefixed], alignment=mapped)


def test_reviewed_single_fact_does_not_inherit_the_old_chain(example, plan, alignment):
    data = example.model_copy(deep=True)
    q = next(q for q in data.questions if q.question_id == "ex_q_chain")
    q.question = "준호가 저녁에 쓰는 공방은 어디인가?"
    g = next(g for g in data.gold if g.question_id == q.question_id)
    g.supporting_fact_ids = ["ex_jun_place"]
    g.reasoning_depth = 1
    from komembench.models import Category

    g.category = Category.FACT
    g.required_evidence_ids = ["ex_friends_m00004"]
    result = audit_reasoning(data, list(data.gold), plans=[plan], alignment=alignment)
    row = next(r for r in result["questions"] if r["question_id"] == q.question_id)
    assert row["spec_basis"] == "reviewed_supporting_facts"
    assert row["operation"] == "value"
    assert row["verdict"] == "pass"


def test_cli_audits_explicit_test_references_without_certifying(tmp_path, monkeypatch, capsys):
    from komembench.cli import main
    from komembench.io import write_jsonl
    from komembench.models import QuestionCandidate, Split

    data = load_dataset(EXAMPLE)
    data.conversations[0].split = Split.TEST
    data.identities[0].split = Split.TEST
    folder = tmp_path / "dataset"
    write_jsonl(folder / "conversations.jsonl", data.conversations)
    write_jsonl(folder / "questions.jsonl", data.questions)
    write_jsonl(folder / "private/identities.jsonl", data.identities)
    refs = [
        QuestionCandidate.model_validate(
            g.model_dump(exclude={"review_status", "evidence_sufficiency"})
        )
        for g in data.gold
    ]
    source = tmp_path / "private/references.jsonl"
    write_jsonl(source, refs)
    output = tmp_path / "private/reasoning.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "komembench",
            "audit-reasoning",
            "--dataset",
            str(folder),
            "--references",
            str(source),
            "--plan",
            str(BLUEPRINT),
            "--provenance",
            str(EXAMPLE / "private/provenance.json"),
            "--output",
            str(output),
        ],
    )
    assert main() == 0, capsys.readouterr().err
    assert json.loads(output.read_text())["summary"]["world_tier_questions"] == 12
    assert not (folder / "private/gold.jsonl").exists()
    assert source.read_text().count("review_status") == 0


def test_merge_provenance_rejects_conflicting_alignment(tmp_path):
    from komembench.cli import load_alignment
    from komembench.io import write_json

    a, b = tmp_path / "a.json", tmp_path / "b.json"
    write_json(a, {"scenario_id": "scenario", "event_alignment": {"event": ["message"]}})
    write_json(b, {"event_alignment": {"other": {"event2": ["message2"]}}})
    assert set(load_alignment([a, b])) == {"scenario", "other"}
    write_json(b, {"scenario_id": "scenario", "event_alignment": {"event": ["different"]}})
    with pytest.raises(ValueError, match="conflicting event alignment"):
        load_alignment([a, b])
