"""Reference triage stays scoped, reproducible, provisional, and label-free at input."""

import json

import pytest
from fixtures.build_example import ROOT

from komembench.io import digest, write_jsonl
from komembench.models import QuestionCandidate
from komembench.planning.world import plan_blueprint
from komembench.validation.dataset import load_dataset
from komembench.validation.reasoning import audit_input_digest, audit_reasoning
from komembench.validation.references import audit_references, numeric_signature, reasoning_controls


@pytest.fixture
def source():
    path = ROOT / "datasets/examples"
    data = load_dataset(path)
    refs = [
        QuestionCandidate.model_validate(
            g.model_dump(exclude={"review_status", "evidence_sufficiency"})
        )
        for g in data.gold
    ]
    alignment = {
        "ex_friends": json.loads((path / "private/provenance.json").read_text())["event_alignment"]
    }
    plan = plan_blueprint(ROOT / "generation/blueprints/friendship.yaml", 42)
    data = data.model_copy(update={"gold": None})
    audit = audit_reasoning(data, refs, plans=[plan], alignment=alignment)
    return data, refs, audit


def test_all_references_checked_without_creating_semantic_approvals(source):
    data, refs, _ = source
    before = digest(data.model_dump(mode="json"))
    result = audit_references(data, refs)
    assert result["summary"]["questions"] == 12
    assert result["summary"]["accepted_answers_checked"] == sum(
        len(g.variants) + 1 for g in refs if g.answerable
    )
    assert result["summary"]["semantic_reviews_completed"] == 0
    assert result["summary"]["human_approvals_created"] == 0
    assert all(not r["human_certified"] for r in result["questions"])
    assert digest(data.model_dump(mode="json")) == before
    assert result == audit_references(data, refs)


def test_duplicate_question_conflicts_respect_cutoff_and_perspective(source):
    data, refs, _ = source
    q = next(q for q in data.questions if q.question_id == "ex_q_workshop")
    g = next(g for g in refs if g.question_id == q.question_id)
    other = q.model_copy(update={"question_id": "duplicate_question"})
    conflicting = g.model_copy(
        update={"question_id": other.question_id, "canonical_answer": "다른 공방", "variants": []}
    )
    data.questions.append(other)
    refs.append(conflicting)
    assert audit_references(data, refs)["summary"]["conflicting_duplicate_scopes"] == 1
    other.evaluation_turn -= 1
    assert audit_references(data, refs)["duplicate_scopes"] == []
    other.evaluation_turn += 1
    other.perspective = data.conversations[0].speakers[0].id
    assert audit_references(data, refs)["duplicate_scopes"] == []
    other.perspective = q.perspective
    conflicting.variants.append(g.canonical_answer)
    assert audit_references(data, refs)["summary"]["conflicting_duplicate_scopes"] == 0


def test_punctuation_only_references_are_flagged(source):
    data, refs, _ = source
    refs[0] = refs[0].model_copy(update={"canonical_answer": "!!!"})
    assert audit_references(data, refs)["summary"]["flags"]["empty_normalized_answer"] == 1


def test_numeric_triage_distinguishes_sign_errors_from_korean_surface_variants(source):
    assert numeric_signature("영하 22도") == numeric_signature("-22도")
    assert numeric_signature("영하80도 냉동고 B칸") == numeric_signature("-80도 냉동고 B칸")
    assert numeric_signature("1인당 40만 원") == numeric_signature("40만원")
    assert numeric_signature("영하 22도") != numeric_signature("영상 22도")
    data, refs, _ = source
    refs[0] = refs[0].model_copy(
        update={"canonical_answer": "영하 22도", "variants": ["-22도", "마이너스 22도"]}
    )
    assert "variant_numeric_disagreement" not in audit_references(data, refs)["summary"]["flags"]
    refs[0].variants.append("22도")
    assert audit_references(data, refs)["summary"]["flags"]["variant_numeric_disagreement"] == 1


def test_controls_use_real_ablation_and_never_assert_unanswerability(source):
    data, refs, audit = source
    controls = reasoning_controls(data, refs, audit)
    assert len(controls) == 7  # Four conditions and three required-turn removals.
    by_condition = {r["condition"]: r for r in controls}
    full = by_condition["full_permitted"]["input"]["messages"]
    for row in controls:
        payload = row["input"]
        q = payload["question"]
        assert "canonical_answer" not in json.dumps(payload)
        assert "category" not in q
        assert row["input_sha256"] == digest(payload)
        assert row["expected_answerability"] is None
        assert row["semantic_necessity_proven"] is False
        assert all(m["turn"] <= q["evaluation_turn"] for m in payload["messages"])
        if row["condition"].startswith("remove_required:"):
            removed = row["condition"].split(":", 1)[1]
            assert {m["id"] for m in payload["messages"]} == {m["id"] for m in full} - {removed}
    assert by_condition["question_only"]["input"]["messages"] == []
    assert {m["id"] for m in by_condition["final_hop_only"]["input"]["messages"]} == {
        "ex_friends_m00004"
    }


def test_controls_filter_character_audience_and_future_turns(source):
    data, refs, audit = source
    q = next(q for q in data.questions if q.question_id == "ex_q_chain")
    q.perspective = "ex_jun"
    q.evaluation_turn = 27
    audit["input_sha256"] = audit_input_digest(data, refs)
    controls = reasoning_controls(data, refs, audit)
    full = next(r["input"] for r in controls if r["condition"] == "full_permitted")
    assert len(full["messages"]) == 24
    for row in controls:
        assert all(m["turn"] <= 27 and "ex_jun" in m["audience"] for m in row["input"]["messages"])


@pytest.mark.parametrize(
    "change", ["question", "reference", "audit_version", "missing_row", "hidden_final_hop"]
)
def test_controls_reject_stale_partial_or_out_of_scope_audits(source, change):
    data, refs, audit = source
    if change == "question":
        data.questions[0].question += " 다시"
    elif change == "reference":
        refs[0].variants.append("새 변형")
    elif change == "audit_version":
        audit["audit_version"] = "old"
    elif change == "missing_row":
        audit["questions"].pop()
    else:
        row = next(r for r in audit["questions"] if r["question_id"] == "ex_q_chain")
        row["hops"][-1]["message_ids"] = ["nonexistent_message"]
    with pytest.raises(ValueError):
        reasoning_controls(data, refs, audit)


def test_cli_requires_private_output_and_supports_explicit_references(
    source, tmp_path, monkeypatch, capsys
):
    from komembench.cli import main

    data, refs, _ = source
    dataset = tmp_path / "input"
    write_jsonl(dataset / "conversations.jsonl", data.conversations)
    write_jsonl(dataset / "questions.jsonl", data.questions)
    write_jsonl(dataset / "private/refs.jsonl", refs)
    args = [
        "komembench",
        "audit-references",
        "--dataset",
        str(dataset),
        "--references",
        str(dataset / "private/refs.jsonl"),
        "--output",
    ]
    monkeypatch.setattr("sys.argv", [*args, str(tmp_path / "public")])
    assert main() == 2
    assert not (tmp_path / "public").exists()
    capsys.readouterr()
    monkeypatch.setattr("sys.argv", [*args, str(tmp_path / "private/audit")])
    assert main() == 0
    assert (
        json.loads((tmp_path / "private/audit/references.json").read_text())["summary"]["questions"]
        == 12
    )
