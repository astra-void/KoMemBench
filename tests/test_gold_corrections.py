"""Correction bundles cannot silently inherit a review of different artifacts."""

import json

import pytest
from fixtures.build_example import ROOT

from komembench.generation.gold_corrections import (
    CORRECTIONS_PATH,
    apply_gold_corrections,
    correction_summary,
)
from komembench.io import digest, write_json
from komembench.models import QuestionCandidate, Split
from komembench.validation.dataset import load_dataset


@pytest.fixture
def correction_input(tmp_path):
    data = load_dataset(ROOT / "datasets/examples")
    refs = [
        QuestionCandidate.model_validate(
            g.model_dump(exclude={"review_status", "evidence_sufficiency"})
        )
        for g in data.gold
    ]
    data = data.model_copy(update={"gold": None})
    question = next(q for q in data.questions if q.question_id == "ex_q_late_known")
    reference = next(g for g in refs if g.question_id == question.question_id)
    bundle = {
        "version": "test-correction-1",
        "reviewer": "test agent",
        "human_certified": False,
        "conversation_sha256": {
            c.scenario_id: digest(c.model_dump(mode="json")) for c in data.conversations
        },
        "corrections": [
            {
                "question_id": question.question_id,
                "expected_question_sha256": digest(question.model_dump(mode="json")),
                "expected_reference_sha256": digest(reference.model_dump(mode="json")),
                "reference_updates": {
                    "required_evidence_ids": ["ex_friends_m00023", "ex_friends_m00024"]
                },
                "findings": ["test-only"],
                "note": "Explicitly include the listener's acknowledgment.",
            }
        ],
    }
    write_json(tmp_path / CORRECTIONS_PATH, bundle)
    return {Split.DEV: data}, {Split.DEV: refs}, bundle


def test_applies_exact_review_and_exposes_only_label_free_summary(tmp_path, correction_input):
    data, refs, _ = correction_input
    changed, gold, bundle = apply_gold_corrections(tmp_path, data, refs)
    assert changed[Split.DEV].gold is None
    original = next(g for g in refs[Split.DEV] if g.question_id == "ex_q_late_known")
    fixed = next(g for g in gold[Split.DEV] if g.question_id == original.question_id)
    assert fixed.required_evidence_ids == ["ex_friends_m00023", "ex_friends_m00024"]
    assert original.required_evidence_ids == ["ex_friends_m00023"]
    assert fixed.canonical_answer == original.canonical_answer
    summary = correction_summary(bundle)
    assert summary["questions_changed"] == 1
    assert summary["human_certified"] is False
    assert "ex_q_late_known" not in json.dumps(summary)


@pytest.mark.parametrize("artifact", ["dialogue", "question", "reference"])
def test_stale_artifacts_fail_before_writing(tmp_path, correction_input, artifact):
    data, refs, _ = correction_input
    if artifact == "dialogue":
        data[Split.DEV].conversations[0].messages[0].text = "수정된 대사입니다."
    elif artifact == "question":
        data[Split.DEV].questions[0].question = "수정한 다른 질문"
        # Target the actual corrected question, rather than an unrelated row.
        next(
            q for q in data[Split.DEV].questions if q.question_id == "ex_q_late_known"
        ).question = "수정한 질문"
    else:
        next(g for g in refs[Split.DEV] if g.question_id == "ex_q_late_known").variants = [
            "변경된 변형"
        ]
    with pytest.raises(ValueError, match="stale"):
        apply_gold_corrections(tmp_path, data, refs)


@pytest.mark.parametrize("message", ["ex_friends_m00009", "ex_friends_m99999"])
def test_hidden_or_missing_evidence_is_rejected(tmp_path, correction_input, message):
    data, refs, bundle = correction_input
    bundle["corrections"][0]["reference_updates"]["required_evidence_ids"] = [message]
    write_json(tmp_path / CORRECTIONS_PATH, bundle)
    with pytest.raises(ValueError, match="outside question scope"):
        apply_gold_corrections(tmp_path, data, refs)


def test_future_evidence_is_rejected(tmp_path, correction_input):
    data, refs, bundle = correction_input
    question = next(q for q in data[Split.DEV].questions if q.question_id == "ex_q_early_known")
    reference = next(g for g in refs[Split.DEV] if g.question_id == question.question_id)
    bundle["corrections"][0].update(
        question_id=question.question_id,
        expected_question_sha256=digest(question.model_dump(mode="json")),
        expected_reference_sha256=digest(reference.model_dump(mode="json")),
        reference_updates={"required_evidence_ids": ["ex_friends_m00023"]},
    )
    write_json(tmp_path / CORRECTIONS_PATH, bundle)
    with pytest.raises(ValueError, match="outside question scope"):
        apply_gold_corrections(tmp_path, data, refs)


def test_partial_scope_does_not_inherit_full_release_review(tmp_path, correction_input):
    data, refs, bundle = correction_input
    bundle["conversation_sha256"]["absent_scenario"] = "a" * 64
    write_json(tmp_path / CORRECTIONS_PATH, bundle)
    assert apply_gold_corrections(tmp_path, data, refs) == (data, refs, None)


def test_missing_bundle_cannot_revert_a_corrected_release(tmp_path, correction_input):
    data, refs, _ = correction_input
    (tmp_path / CORRECTIONS_PATH).unlink()
    write_json(
        tmp_path / "datasets/MANIFEST.json",
        {"gold_corrections": {"version": "already-corrected"}, "totals": {"scenarios": 1}},
    )
    with pytest.raises(ValueError, match="requires the private gold corrections bundle"):
        apply_gold_corrections(tmp_path, data, refs)


@pytest.mark.parametrize("change", ["duplicate", "certify", "answer", "missing_reference"])
def test_invalid_correction_bundle_is_rejected(tmp_path, correction_input, change):
    data, refs, bundle = correction_input
    if change == "duplicate":
        bundle["corrections"] *= 2
    elif change == "certify":
        bundle["human_certified"] = True
    elif change == "answer":
        bundle["corrections"][0]["reference_updates"]["canonical_answer"] = "arbitrary answer"
    else:
        refs[Split.DEV].pop()
    write_json(tmp_path / CORRECTIONS_PATH, bundle)
    with pytest.raises(ValueError):
        apply_gold_corrections(tmp_path, data, refs)
