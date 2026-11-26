"""Semantic adjudication stays separate from, and never rewrites, exact match."""

import json
from datetime import UTC, datetime

import pytest
from fixtures.build_example import ROOT
from pydantic import ValidationError

from komembench.evaluation.metrics import answer_digest, evaluate
from komembench.evaluation.semantic import (
    JudgeInfo,
    Judgment,
    judge_request,
    resolve,
    rule_judgments,
    rule_verdict,
    semantic_layer,
    surface,
)
from komembench.models import Submission
from komembench.reporting.markdown import render
from komembench.reporting.public import redact
from komembench.validation.dataset import load_dataset

EXAMPLE = ROOT / "datasets/examples"
WHEN = datetime(2026, 11, 23, tzinfo=UTC)
HUMAN = JudgeInfo(kind="human", identifier="reviewer-a")
LLM = JudgeInfo(
    kind="llm",
    identifier="provider:model",
    provider="provider",
    model="model",
    prompt_version="semantic-judge-ko-v1",
    configuration={"temperature": 0},
)


def judgment(qid, answer, verdict, judge, minutes=0):
    return Judgment(
        question_id=qid,
        prediction_answer_sha256=answer_digest(answer),
        verdict=verdict,
        judge=judge,
        rationale="테스트 판정",
        created_at=WHEN.replace(minute=minutes),
    )


@pytest.fixture
def scored():
    data = load_dataset(EXAMPLE)
    predictions = [
        Submission(question_id="ex_q_workshop", answer="준호가 다니는 은행나무 공방이요"),
        Submission(question_id="ex_q_owner_before", answer="미라 거예요"),
        Submission(question_id="ex_q_pair_before", answer="당번"),
    ]
    return data, predictions, evaluate(data, predictions)


def test_surface_rule_is_conservative():
    assert surface("미라 거예요") == surface("미라") == "미라"
    assert surface("은행나무 공방이에요") == "은행나무공방"
    data = load_dataset(EXAMPLE)
    gold = {g.question_id: g for g in data.gold}
    assert rule_verdict("미라의 것입니다", gold["ex_q_owner_before"]) == "equivalent"
    assert rule_verdict("준호", gold["ex_q_owner_before"]) is None
    assert rule_verdict("2026-10-10", gold["ex_q_before_date"]) is None


@pytest.mark.parametrize(
    ("word", "wrong_stem"),
    [
        ("바다", "바"),
        ("민요", "민"),
        ("동거", "동"),
        ("사이다", "사"),
        ("책임", "책"),
        ("이것", "이"),
    ],
)
def test_surface_rule_preserves_nouns_that_look_like_endings(word, wrong_stem):
    data = load_dataset(EXAMPLE)
    gold = next(g for g in data.gold if g.question_id == "ex_q_workshop")
    gold = gold.model_copy(update={"canonical_answer": word, "variants": []})
    assert surface(word) == word
    assert rule_verdict(wrong_stem, gold) is None
    assert rule_verdict(word, gold) == "equivalent"
    assert rule_verdict(word + "입니다", gold) == "equivalent"
    assert rule_verdict(word + "가 아닙니다", gold) is None
    reverse = gold.model_copy(update={"canonical_answer": wrong_stem})
    assert rule_verdict(word, reverse) is None


@pytest.mark.parametrize(
    "answer",
    ["미라 거예요", "미라 거야", "미라의 것입니다", "미라의 것이에요", "미라입니다", "미라 이요"],
)
def test_surface_rule_keeps_explicit_possessive_and_polite_equivalence(answer):
    data = load_dataset(EXAMPLE)
    gold = next(g for g in data.gold if g.question_id == "ex_q_owner_before")
    assert rule_verdict(answer, gold) == "equivalent"


def test_machine_judgments_never_certify(scored):
    data, predictions, report = scored
    by_prediction = {p.question_id: p for p in predictions}
    rules = rule_judgments(
        report["questions"], by_prediction, {g.question_id: g for g in data.gold}, now=WHEN
    )
    assert [j.question_id for j in rules] == ["ex_q_owner_before"]
    llm = judgment("ex_q_workshop", predictions[0].answer, "equivalent", LLM)
    layer = semantic_layer(report, [*rules, llm])
    aggregate = layer["aggregate"]
    assert aggregate["semantic_accepted_certified"]["numerator"] == 0
    assert aggregate["semantic_accepted_provisional"]["numerator"] == 2
    assert set(layer["pending_question_ids"]) == {
        "ex_q_workshop",
        "ex_q_owner_before",
        "ex_q_pair_before",
    }
    # Exact match is untouched.
    assert report["aggregate"]["answer_exact"]["numerator"] == 0


def test_human_adjudication_and_disagreement_tracking(scored):
    _, predictions, report = scored
    workshop, _, pair = (p.answer for p in predictions)
    judgments = [
        judgment("ex_q_workshop", workshop, "equivalent", HUMAN),
        judgment("ex_q_workshop", workshop, "not_equivalent", LLM),
        judgment("ex_q_pair_before", pair, "partially_correct", HUMAN),
        judgment(
            "ex_q_pair_before",
            pair,
            "not_equivalent",
            JudgeInfo(kind="human", identifier="reviewer-b"),
        ),
    ]
    layer = semantic_layer(report, judgments)
    rows = {row["question_id"]: row for row in layer["questions"]}
    assert rows["ex_q_workshop"]["status"] == "human_agreed"
    assert rows["ex_q_workshop"]["machine_human_disagreement"] is True
    assert rows["ex_q_pair_before"]["status"] == "human_disagreement"
    assert rows["ex_q_pair_before"]["certified_verdict"] is None
    assert layer["aggregate"]["semantic_accepted_certified"]["numerator"] == 1
    assert layer["aggregate"]["machine_human_agreement"]["value"] == 0
    assert {row["question_id"] for row in layer["disagreements"]} == {
        "ex_q_workshop",
        "ex_q_pair_before",
    }
    adjudicator = JudgeInfo(kind="human", identifier="lead", role="adjudicator")
    final = judgment("ex_q_pair_before", pair, "partially_correct", adjudicator, minutes=5)
    resolved = resolve([*judgments[2:], final])
    assert resolved["status"] == "adjudicated"
    assert resolved["certified_verdict"] == "partially_correct"


def test_judgments_bind_to_the_exact_prediction(scored):
    _, _, report = scored
    stale = judgment("ex_q_workshop", "다른 답", "equivalent", HUMAN)
    layer = semantic_layer(report, [stale])
    assert layer["aggregate"]["stale_judgments_ignored"] == 1
    assert layer["aggregate"]["semantic_accepted_certified"]["numerator"] == 0
    with pytest.raises(ValueError, match="unknown question"):
        semantic_layer(report, [judgment("ex_q_nope", "x", "equivalent", HUMAN)])


def test_judge_metadata_is_required():
    with pytest.raises(ValidationError):
        JudgeInfo(kind="llm", identifier="x", model="m")
    with pytest.raises(ValidationError):
        JudgeInfo(kind="llm", identifier="x", role="adjudicator")
    with pytest.raises(ValidationError):
        Judgment(
            question_id="ex_q_workshop",
            verdict="equivalent",
            judge=HUMAN,
            rationale="해시 없음",
            created_at=WHEN,
        )


def test_alternative_evidence_requires_human_acceptance(scored):
    data, _, _ = scored
    prediction = Submission(
        question_id="ex_q_late_known",
        answer="귤 상자 밑",
        evidence_message_ids=["ex_friends_m00023", "ex_friends_m00024"],
    )
    report = evaluate(data, [prediction])
    evidence = Judgment(
        question_id="ex_q_late_known",
        target="evidence",
        message_ids=["ex_friends_m00024"],
        verdict="equivalent",
        judge=HUMAN,
        rationale="준호가 위치를 확인하는 응답",
        created_at=WHEN,
    )
    layer = semantic_layer(report, [evidence])
    assert layer["aggregate"]["evidence_precision_with_certified_alternatives"]["value"] == 1
    row = next(r for r in report["questions"] if r["question_id"] == "ex_q_late_known")
    assert row["evidence_precision"] == 0.5


def test_judge_request_is_offline_and_reports_are_redacted(scored):
    data, predictions, report = scored
    question = next(q for q in data.questions if q.question_id == "ex_q_workshop")
    gold = next(g for g in data.gold if g.question_id == "ex_q_workshop")
    request = judge_request(question, gold, predictions[0])
    assert request["prompt_version"] == "semantic-judge-ko-v1"
    assert "은행나무 공방" in json.loads(request["user"])["reference_answers"]
    report["semantic"] = semantic_layer(
        report, [judgment("ex_q_workshop", predictions[0].answer, "equivalent", HUMAN)]
    )
    assert "Semantic adjudication" in render(report)
    public = redact(report)
    assert "questions" not in public["semantic"]
    assert "disagreements" not in public["semantic"]
    assert "ex_q_" not in json.dumps(public)


def test_cli_queue_import_and_score(tmp_path, monkeypatch, capsys):
    from komembench.cli import main

    private = tmp_path / "private"
    predictions = tmp_path / "predictions.jsonl"
    predictions.write_text(
        '{"question_id":"ex_q_workshop","answer":"준호가 다니는 은행나무 공방"}\n'
        '{"question_id":"ex_q_owner_before","answer":"미라 거예요"}\n'
    )
    common = ["--dataset", str(EXAMPLE), "--predictions", str(predictions)]
    monkeypatch.setattr(
        "sys.argv",
        ["komembench", "semantic-queue", *common, "--output", str(tmp_path / "queue.jsonl")],
    )
    assert main() == 2
    capsys.readouterr()
    monkeypatch.setattr(
        "sys.argv",
        [
            "komembench",
            "semantic-queue",
            *common,
            "--output",
            str(private / "queue.jsonl"),
            "--rule-judgments",
            str(private / "rules.jsonl"),
        ],
    )
    assert main() == 0
    assert json.loads(capsys.readouterr().out) == {"queued": 2, "rule_equivalent": 1}
    queue = [json.loads(line) for line in (private / "queue.jsonl").read_text().splitlines()]
    responses = private / "responses.jsonl"
    responses.write_text(
        "".join(
            json.dumps(
                {
                    "question_id": item["question_id"],
                    "prediction_answer_sha256": item["prediction_answer_sha256"],
                    "output": {"verdict": "equivalent", "rationale": "같은 공방"},
                    "created_at": "2026-11-23T00:00:00+00:00",
                },
                ensure_ascii=False,
            )
            + "\n"
            for item in queue
        )
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "komembench",
            "semantic-import",
            "--queue",
            str(private / "queue.jsonl"),
            "--responses",
            str(responses),
            "--provider",
            "offline-test",
            "--model",
            "fixture",
            "--configuration",
            '{"temperature": 0}',
            "--output",
            str(private / "llm.jsonl"),
        ],
    )
    assert main() == 0
    capsys.readouterr()
    combined = private / "judgments.jsonl"
    combined.write_text((private / "rules.jsonl").read_text() + (private / "llm.jsonl").read_text())
    monkeypatch.setattr(
        "sys.argv",
        ["komembench", "evaluate", *common, "--judgments", str(combined)],
    )
    assert main() == 0
    scored = json.loads(capsys.readouterr().out)
    semantic = scored["semantic"]["aggregate"]
    assert scored["aggregate"]["answer_exact"]["numerator"] == 0
    assert semantic["semantic_accepted_certified"]["numerator"] == 0
    assert semantic["semantic_accepted_provisional"]["numerator"] == 2
    llm = json.loads((private / "llm.jsonl").read_text().splitlines()[0])
    assert llm["judge"]["model"] == "fixture"
    assert llm["judge"]["prompt_version"] == "semantic-judge-ko-v1"


def test_alternative_evidence_ignores_uncited_and_disputed_turns(scored):
    # Review finding: accepted IDs were counted even when never cited, and an
    # adjudicator's rejection did not override an annotator's acceptance.
    data, _, _ = scored
    prediction = Submission(
        question_id="ex_q_late_known",
        answer="귤 상자 밑",
        evidence_message_ids=["ex_friends_m00023", "ex_friends_m00024"],
    )
    report = evaluate(data, [prediction])

    def evidence(ids, verdict, judge):
        return Judgment(
            question_id="ex_q_late_known",
            target="evidence",
            message_ids=ids,
            verdict=verdict,
            judge=judge,
            rationale="근거 판정",
            created_at=WHEN,
        )

    lead = JudgeInfo(kind="human", identifier="lead", role="adjudicator")
    layer = semantic_layer(
        report,
        [
            evidence(["ex_friends_m00025", "ex_friends_m00026"], "equivalent", HUMAN),
            evidence(["ex_friends_m00024"], "equivalent", HUMAN),
            evidence(["ex_friends_m00024"], "not_equivalent", lead),
            evidence(["ex_friends_m00023"], "equivalent", HUMAN),
        ],
    )
    aggregate = layer["aggregate"]
    assert aggregate["evidence_precision_with_certified_alternatives"]["value"] == 0.5
    assert layer["questions"][0]["accepted_alternative_evidence_ids"] == []
    # The uncited pair and the already-matched required turn are stale for evidence.
    assert aggregate["stale_judgments_ignored"] == 2
