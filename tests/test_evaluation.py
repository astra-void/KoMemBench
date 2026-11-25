import json

import pytest
from fixtures.build_example import ROOT
from jsonschema import Draft202012Validator, FormatChecker

from komembench.evaluation.metrics import evaluate, normalize
from komembench.generation.pipeline import export_public
from komembench.io import read_jsonl
from komembench.models import Split, Submission
from komembench.reporting.markdown import render
from komembench.validation.dataset import load_dataset, validate_dataset, validate_splits

EXAMPLE = ROOT / "datasets/examples"


@pytest.mark.parametrize(
    ("schema", "artifact"),
    [
        ("conversation", EXAMPLE / "conversations.jsonl"),
        ("question", EXAMPLE / "questions.jsonl"),
        ("gold", EXAMPLE / "private/gold.jsonl"),
        ("submission", ROOT / "results/example-submission.jsonl"),
    ],
)
def test_published_json_schema(schema, artifact):
    definition = json.loads((ROOT / "schema" / f"{schema}.schema.json").read_text())
    Draft202012Validator.check_schema(definition)
    validator = Draft202012Validator(definition, format_checker=FormatChecker())
    for row in artifact.read_text().splitlines():
        validator.validate(json.loads(row))


def test_submission_schema_and_runtime_enforce_explicit_abstention():
    schema = json.loads((ROOT / "schema/submission.schema.json").read_text())
    validator = Draft202012Validator(schema)
    for invalid in [
        {"question_id": "ex_q_donor"},
        {"question_id": "ex_q_donor", "answer": "준호", "abstained": True},
    ]:
        assert not validator.is_valid(invalid)
        with pytest.raises(ValueError):
            Submission.model_validate(invalid)


def test_normalized_korean_answers_and_separate_scores():
    assert normalize("  「미라」！\u3000거. ") == "미라 거"
    assert normalize("미라") == "미라"
    data = load_dataset(EXAMPLE)
    predictions = read_jsonl(ROOT / "results/example-submission.jsonl", Submission)
    report = evaluate(data, predictions)
    rows = {row["question_id"]: row for row in report["questions"]}
    date = rows["ex_q_current_date"]
    assert not date["temporal_state_correct"]
    assert date["complete_required_evidence"]
    assert date["evidence_f1"] == 1
    assert rows["ex_q_chain"]["answer_exact"]
    assert rows["ex_q_chain"]["multi_hop_correct"]
    assert not rows["ex_q_chain"]["complete_required_evidence"]
    # The example now requires the omitted addressee's context as well as both facts.
    assert rows["ex_q_chain"]["evidence_recall"] == pytest.approx(1 / 3)
    assert rows["ex_q_early_private"]["knowledge_visibility_violation"]
    assert rows["ex_q_early_private"]["perspective_answerability_error"]
    assert rows["ex_q_early_private"]["character_knowledge_compliant"] is False
    assert rows["ex_q_donor"]["answer_exact"]
    assert rows["ex_q_donor"]["evidence_f1"] is None
    assert rows["ex_q_owner_before"]["evidence_recall"] is None
    assert rows["ex_q_owner_before"]["required_evidence_coverage_all_answerable"] is False
    assert report["aggregate"]["answer_exact"]["value"] == 10 / 12
    assert report["aggregate"]["answer_exact"]["wilson_95"] is not None
    assert "# KoMemBench evaluation" in render(report)


def test_lexical_candidate_remains_unreviewed():
    report = evaluate(
        load_dataset(EXAMPLE),
        [Submission(question_id="ex_q_owner_before", answer="아마 미라일걸")],
        track="long-term-memory",
    )
    assert report["evaluation_track"] == "long-term-memory"
    assert report["unreviewed_semantic_equivalence_question_ids"] == ["ex_q_owner_before"]
    assert report["aggregate"]["answer_exact"]["value"] == 0


def test_neutral_view_keeps_ingestion_and_question_inputs_separate(monkeypatch, capsys):
    from komembench.cli import main

    args = ["komembench", "view", "--dataset", str(EXAMPLE), "--question-id", "ex_q_early_private"]
    monkeypatch.setattr("sys.argv", [*args, "--phase", "ingestion"])
    assert main() == 0
    ingestion = json.loads(capsys.readouterr().out)
    assert "question" not in ingestion
    assert all("ex_jun" in m["audience"] and m["turn"] <= 20 for m in ingestion["messages"])
    monkeypatch.setattr("sys.argv", [*args, "--phase", "question"])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["messages"] == []
    monkeypatch.setattr("sys.argv", [*args, "--phase", "question", "--recent-context", "2"])
    assert main() == 0
    packet = json.loads(capsys.readouterr().out)
    assert packet["question"]["evaluation_turn"] == 20
    assert packet["messages"] == ingestion["messages"][-2:]


def test_wrong_future_and_missing_citations_have_distinct_states():
    data = load_dataset(EXAMPLE)
    report = evaluate(
        data,
        [
            Submission(
                question_id="ex_q_early_private",
                abstained=True,
                evidence_message_ids=["ex_friends_m00023", "nonexistent"],
            ),
            Submission(question_id="ex_q_owner_before", answer="미라", evidence_message_ids=[]),
        ],
    )
    rows = {row["question_id"]: row for row in report["questions"]}
    early = rows["ex_q_early_private"]
    assert early["answer_exact"]
    assert early["future_evidence_ids"] == ["ex_friends_m00023"]
    assert early["invalid_evidence_ids"] == ["nonexistent"]
    assert rows["ex_q_owner_before"]["evidence_recall"] == 0
    assert not rows["ex_q_donor"]["abstention_correct"]


def test_invalid_gold_evidence_and_leaking_splits():
    data = load_dataset(EXAMPLE)
    altered = data.model_copy(deep=True)
    altered.gold[0].required_evidence_ids = ["nonexistent"]
    assert validate_dataset(altered).errors
    altered = data.model_copy(deep=True)
    altered.conversations[0].split = Split.TEST
    altered.identities[0].split = Split.TEST
    audit = validate_splits([data, altered])
    assert any("world" in issue for issue in audit.errors)
    assert any("duplicate questions across splits" in issue for issue in audit.errors)


def test_public_export_drops_private_gold_and_provenance(tmp_path):
    dataset = load_dataset(EXAMPLE)
    export_public(dataset, tmp_path, [])
    assert load_dataset(tmp_path).gold is None
    assert not (tmp_path / "private").exists()
    with pytest.raises(ValueError, match="empty destination"):
        export_public(dataset, tmp_path, [])
