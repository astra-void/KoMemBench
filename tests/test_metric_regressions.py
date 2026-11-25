"""Regression tests for metric inconsistencies found in the v0.1 scorer audit."""

import itertools
import json

import pytest
from fixtures.build_example import ROOT

from komembench.evaluation.metrics import SCORING_VERSION, answer_scores, evaluate, normalize
from komembench.io import read_jsonl
from komembench.models import QuestionCandidate, Submission
from komembench.reporting.markdown import render
from komembench.reporting.public import assert_public, redact
from komembench.validation.dataset import load_dataset, validate_dataset

EXAMPLE = ROOT / "datasets/examples"


@pytest.mark.parametrize("suffix", ["도", "°C", "도 냉동고 B칸"])
@pytest.mark.parametrize("number", ["22", "80", "0.5", "22.5"])
def test_signed_temperatures_never_accept_the_opposite_sign(number, suffix):
    gold = QuestionCandidate(
        question_id="temperature",
        answer_type="text",
        canonical_answer=f"-{number}{suffix}",
        variants=[f"영하 {number}{suffix}"],
        category="factual_recall",
        difficulty="easy",
        reasoning_depth=1,
        answerable=True,
        required_evidence_ids=["temperature_message"],
    )
    assert answer_scores(f"-{number}{suffix}", gold)[0]
    assert answer_scores(f"−{number}{suffix}", gold)[0]
    assert answer_scores(f"－{number}{suffix}", gold)[0]
    assert answer_scores(f"- {number}{suffix}", gold)[0]
    assert not answer_scores(f"{number}{suffix}", gold)[0]
    assert not answer_scores(f"+{number}{suffix}", gold)[0]
    assert not answer_scores(f"영상 {number}{suffix}", gold)[0]


def test_numeric_decimal_and_sign_survive_punctuation_normalization():
    assert normalize("−22.5℃") == normalize("-22.5°C")
    assert normalize("-22.5도") != normalize("-225도")
    assert normalize("-22.5도") != normalize("+22.5도")


def rows_for(data, submissions, **kwargs):
    report = evaluate(data, submissions, **kwargs)
    return report, {row["question_id"]: row for row in report["questions"]}


@pytest.fixture
def example():
    return load_dataset(EXAMPLE)


@pytest.fixture
def hidden_future(example):
    """Make turn 25 private to Mira and Yeji, so Junho can neither see it nor know it yet."""
    data = example.model_copy(deep=True)
    message = data.conversations[0].messages[24]
    assert message.id == "ex_friends_m00025"
    message.audience = ["ex_mira", "ex_yeji"]
    assert not validate_dataset(data).errors
    return data


def test_future_and_inaccessible_states_are_not_mutually_exclusive(hidden_future):
    # Before 0.2.0 the future branch shadowed the audience check, so citing a later
    # message the character could never read did not count as a visibility violation.
    _, rows = rows_for(
        hidden_future,
        [
            Submission(
                question_id="ex_q_early_private",
                abstained=True,
                evidence_message_ids=["ex_friends_m00025"],
            )
        ],
    )
    row = rows["ex_q_early_private"]
    assert row["future_evidence_ids"] == ["ex_friends_m00025"]
    assert row["inaccessible_evidence_ids"] == ["ex_friends_m00025"]
    assert row["out_of_view_evidence_ids"] == ["ex_friends_m00025"]
    assert row["knowledge_visibility_violation"] is True
    assert row["character_knowledge_violation"] is True
    assert row["character_knowledge_compliant"] is False
    assert row["citation_scope_violation"] is True


def test_future_citation_is_a_knowledge_violation_for_a_character(example):
    # Previously only audience exclusions counted; a future citation slipped through
    # character_knowledge_violation while still failing character_knowledge_compliant.
    _, rows = rows_for(
        example,
        [
            Submission(
                question_id="ex_q_early_private",
                abstained=True,
                evidence_message_ids=["ex_friends_m00023"],
            )
        ],
    )
    row = rows["ex_q_early_private"]
    assert row["knowledge_visibility_violation"] is False
    assert row["character_knowledge_violation"] is True
    assert row["character_knowledge_compliant"] is False
    assert row["future_citation"] is True


def test_abstaining_on_answerable_character_question_is_not_a_knowledge_violation(example):
    # Before 0.2.0 character_knowledge_compliant also required the attempt decision to
    # be right, so over-abstention was reported as a knowledge violation.
    _, rows = rows_for(
        example,
        [
            Submission(
                question_id="ex_q_late_known",
                abstained=True,
                evidence_message_ids=["ex_friends_m00023"],
            )
        ],
    )
    row = rows["ex_q_late_known"]
    assert row["character_knowledge_compliant"] is True
    assert row["character_knowledge_violation"] is False
    assert row["answerability_correct"] is False
    assert row["over_abstention"] is True
    assert row["answer_exact"] is False


def test_invalid_citation_is_counted_once_and_stays_in_precision_denominator(example):
    _, rows = rows_for(
        example,
        [
            Submission(
                question_id="ex_q_workshop",
                answer="은행나무 공방",
                evidence_message_ids=["ex_friends_m00004", "ex_friends_m99999"],
            )
        ],
    )
    row = rows["ex_q_workshop"]
    assert row["invalid_evidence_ids"] == ["ex_friends_m99999"]
    assert row["future_evidence_ids"] == row["inaccessible_evidence_ids"] == []
    assert row["invalid_citation"] is True
    assert row["citation_scope_violation"] is True
    assert row["evidence_precision"] == 0.5
    assert row["evidence_recall"] == 1
    # World questions have no character constraint.
    assert row["character_knowledge_violation"] is None


def test_world_question_future_citation_is_reported_without_a_character_metric(example):
    _, rows = rows_for(
        example,
        [
            Submission(
                question_id="ex_q_owner_before",
                answer="미라",
                evidence_message_ids=["ex_friends_m00002", "ex_friends_m00015"],
            )
        ],
    )
    row = rows["ex_q_owner_before"]
    assert row["future_citation"] is True
    assert row["complete_required_evidence"] is True
    assert row["evidence_precision"] == 0.5
    assert row["knowledge_visibility_violation"] is None


def test_compliance_is_exactly_the_negation_of_violation():
    data = load_dataset(EXAMPLE)
    ids = [None, [], ["ex_friends_m00009"], ["ex_friends_m00023"], ["ex_friends_m00030"]]
    for evidence, abstain in itertools.product(ids, [True, False]):
        submissions = [
            Submission(
                question_id=question.question_id,
                abstained=abstain,
                answer=None if abstain else "귤 상자 밑",
                evidence_message_ids=evidence,
            )
            for question in data.questions
            if question.perspective
        ]
        _, rows = rows_for(data, submissions)
        for row in rows.values():
            compliant = row["character_knowledge_compliant"]
            violation = row["character_knowledge_violation"]
            assert (compliant is None) == (violation is None)
            if compliant is not None:
                assert compliant is not violation


def test_superseded_answer_is_diagnostic_only(example):
    _, rows = rows_for(
        example,
        [Submission(question_id="ex_q_current_date", answer="2026-10-10")],
        superseded={"ex_q_current_date": ["2026-10-10"]},
    )
    row = rows["ex_q_current_date"]
    assert row["answer_exact"] is False
    assert row["temporal_state_correct"] is False
    assert row["superseded_answer"] is True
    # Without the optional diagnostic input the row is unavailable, not False.
    _, plain = rows_for(example, [Submission(question_id="ex_q_current_date", answer="2026-10-10")])
    assert plain["ex_q_current_date"]["superseded_answer"] is None
    with pytest.raises(ValueError, match="unknown question"):
        evaluate(example, [], superseded={"nope": ["x"]})


def test_wrong_answer_type_and_abstention_denominators(example):
    report, rows = rows_for(
        example,
        [
            Submission(question_id="ex_q_before_date", answer="10월 10일"),
            Submission(question_id="ex_q_donor", answer="미라"),
        ],
    )
    assert rows["ex_q_before_date"]["answer_type_valid"] is False
    assert rows["ex_q_before_date"]["flag_for_semantic_review"] is False
    assert rows["ex_q_donor"]["unanswerable_hallucination"] is True
    # A missing prediction fails abstention but is not a hallucination.
    assert rows["ex_q_early_private"]["abstention_correct"] is False
    assert rows["ex_q_early_private"]["unanswerable_hallucination"] is None
    assert report["aggregate"]["unanswerable_hallucination"]["n"] == 1
    assert report["aggregate"]["abstention_correct"]["n"] == 2


def test_report_records_version_and_small_groups(example):
    predictions = read_jsonl(ROOT / "results/example-submission.jsonl", Submission)
    report = evaluate(example, predictions)
    assert report["scoring_version"] == SCORING_VERSION
    assert report["aggregate"]["small_sample"] is False
    assert report["groups"]["view"]["character"]["small_sample"] is True
    text = render(report)
    assert "not been independently certified" in text
    assert "†" in text


def test_public_redaction_removes_per_question_labels(example):
    predictions = read_jsonl(ROOT / "results/example-submission.jsonl", Submission)
    report = evaluate(example, predictions)
    with pytest.raises(ValueError):
        assert_public(report)
    public = redact(report)
    assert_public(public)
    assert "questions" not in public
    assert all(row["questions"] >= 10 for g in public["groups"].values() for row in g.values())
    assert "ex_q_" not in render(public)
    assert "ex_q_" not in json.dumps(public)
    assert report["questions"], "redaction must not mutate the private report"


def test_redaction_withholds_groups_recoverable_by_subtraction(example):
    # Review finding: with world n=10 and character n=2, dropping only the small group
    # let readers recover it as aggregate minus the world group.
    predictions = read_jsonl(ROOT / "results/example-submission.jsonl", Submission)
    report = evaluate(example, predictions)
    view = report["groups"]["view"]
    assert {k: v["questions"] for k, v in view.items()} == {"character": 3, "world": 9}
    public = redact(report, min_group=5)
    assert public["groups"]["view"] == {}
    assert public["suppressed_groups"]["view"] == 2


def test_hidden_split_evaluation_requires_private_output(tmp_path, monkeypatch, capsys):
    from komembench.cli import main

    data = load_dataset(EXAMPLE).model_copy(deep=True)
    from komembench.models import Split

    for conversation in data.conversations:
        conversation.split = Split.DEV
    for identity in data.identities:
        identity.split = Split.DEV
    from komembench.io import write_json, write_jsonl

    root = tmp_path / "dev"
    write_jsonl(root / "conversations.jsonl", data.conversations)
    write_jsonl(root / "questions.jsonl", data.questions)
    write_jsonl(root / "private/gold.jsonl", data.gold)
    write_json(root / "private/provenance.json", {"human_review_status": "approved"})
    args = [
        "komembench",
        "evaluate",
        "--dataset",
        str(root),
        "--predictions",
        str(ROOT / "results/example-submission.jsonl"),
    ]
    monkeypatch.setattr("sys.argv", [*args, "--output", str(tmp_path / "eval.json")])
    assert main() == 2
    assert "hidden labels" in capsys.readouterr().err
    monkeypatch.setattr("sys.argv", [*args, "--public", "--output", str(tmp_path / "eval.json")])
    assert main() == 0
    public = json.loads((tmp_path / "eval.json").read_text())
    assert "questions" not in public
    assert public["reference_certification"] == "human_reviewed"
