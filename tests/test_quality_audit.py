"""Dataset quality diagnostics are measurable, recorded and non-destructive."""

import json

from fixtures.build_example import ROOT

from komembench.validation.dataset import load_dataset
from komembench.validation.quality import THRESHOLDS, audit_quality, dialogue_diagnostics

EXAMPLE = ROOT / "datasets/examples"


def test_dialogue_only_audit_has_no_labels():
    data = load_dataset(EXAMPLE)
    result = audit_quality(data)
    assert result["contains_hidden_labels"] is False
    assert "questions" not in result
    assert result["thresholds"] == THRESHOLDS
    dialogue = result["dialogue"][0]
    assert dialogue["messages"] == 30
    assert 0 < dialogue["distinct_1"] <= 1
    assert dialogue["exact_repeat_rate"] == 0


def test_repetition_and_template_phrases_are_measured():
    data = load_dataset(EXAMPLE).model_copy(deep=True)
    for message in data.conversations[0].messages[10:16]:
        message.text = "그럼 그건 내가 내일 다시 확인해 볼게."
    measured = dialogue_diagnostics(data.conversations[0])
    assert measured["exact_repeat_rate"] == 6 / 30
    assert measured["template_ngrams"][0]["count"] == 6


def test_question_level_flags_on_the_example():
    data = load_dataset(EXAMPLE)
    original = [g.model_copy(deep=True) for g in data.gold]
    result = audit_quality(data, list(data.gold))
    rows = {row["question_id"]: row for row in result["questions"]}
    # Turn 2 is cited at cutoff 10: the answer is only eight turns old.
    assert "short_temporal_distance" in rows["ex_q_owner_before"]["flags"]
    # The date correction says "고칠게" in the evidence turn itself.
    assert rows["ex_q_current_date"]["evidence_has_correction_marker"] is True
    assert "explicit_correction_cue" in rows["ex_q_current_date"]["flags"]
    assert rows["ex_q_donor"]["flags"] == []
    assert result["summary"]["questions"] == 12
    assert "multi_hop" in result["balance"]["category_counts"]
    assert data.gold == original


def test_answer_leak_in_question_is_flagged():
    data = load_dataset(EXAMPLE).model_copy(deep=True)
    question = next(q for q in data.questions if q.question_id == "ex_q_workshop")
    question.question = "준호가 저녁에 쓰는 은행나무 공방의 이름은?"
    rows = {r["question_id"]: r for r in audit_quality(data, list(data.gold))["questions"]}
    assert "answer_leak_in_question" in rows["ex_q_workshop"]["flags"]


def test_cli_label_audit_requires_private_output(tmp_path, monkeypatch, capsys):
    from komembench.cli import main

    base = ["komembench", "audit-quality", "--dataset", str(EXAMPLE)]
    monkeypatch.setattr("sys.argv", [*base, "--output", str(tmp_path / "q.json")])
    assert main() == 2
    capsys.readouterr()
    monkeypatch.setattr(
        "sys.argv", [*base, "--dialogue-only", "--output", str(tmp_path / "q.json")]
    )
    assert main() == 0
    assert json.loads((tmp_path / "q.json").read_text())["contains_hidden_labels"] is False
