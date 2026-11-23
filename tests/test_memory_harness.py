"""Memory systems get identical, time- and audience-bounded information."""

import json
import sys

import pytest
from fixtures.build_example import ROOT

from komembench.evaluation.memory import (
    BUILT_IN,
    BM25Memory,
    SubprocessMemory,
    Usage,
    percentile,
    run_memory_benchmark,
)
from komembench.validation.dataset import load_dataset

EXAMPLE = ROOT / "datasets/examples"
ECHO = ROOT / "tests/fixtures/echo_memory.py"


class Spy(BM25Memory):
    """Records exactly what it was given before each query."""

    name = "spy"

    def __init__(self):
        super().__init__()
        self.log = []

    def reset(self, scope):
        super().reset(scope)
        self.scope = scope

    def retrieve(self, question, k):
        self.log.append((self.scope["perspective"], question, [dict(m) for m in self.messages]))
        return super().retrieve(question, k)


def test_streams_never_reveal_future_or_unheard_turns():
    data = load_dataset(EXAMPLE)
    spy = Spy()
    run_memory_benchmark(data, spy, references=list(data.gold))
    assert len(spy.log) == len(data.questions)
    for perspective, question, seen in spy.log:
        assert all(m["turn"] <= question["evaluation_turn"] for m in seen)
        assert all(perspective is None or perspective in m["audience"] for m in seen)
        assert "answer" not in question and "category" not in question
        # The stream for a scope is chronological and complete up to the cutoff.
        expected = [
            m.id
            for m in data.conversations[0].messages
            if m.turn <= question["evaluation_turn"]
            and (perspective is None or perspective in m.audience)
        ]
        assert [m["id"] for m in seen] == expected


@pytest.mark.parametrize("name", sorted(BUILT_IN))
def test_built_in_systems_report_separate_costs_and_retrieval(name):
    data = load_dataset(EXAMPLE)
    result = run_memory_benchmark(data, BUILT_IN[name](), k=5, references=list(data.gold))
    summary = result["summary"]
    assert set(summary["costs"]) == {"ingestion", "retrieval", "answer"}
    assert summary["protocol_violations"]["unseen_retrieved_ids"] == 0
    assert len(result["predictions"]) == 12
    retrieval = summary["retrieval"]
    if name in {"bm25", "hybrid"}:
        assert retrieval["questions_scored"] == 10
        assert 0 <= retrieval["mrr"] <= 1
        assert 0 <= retrieval["recall@5"] <= 1
    else:
        # Unranked or empty context has no meaningful Recall@K.
        assert retrieval == {"questions_scored": 0}
    assert summary["retrieval_latency_ms"]["p95"] >= summary["retrieval_latency_ms"]["p50"]
    if name == "no-memory":
        assert summary["storage_footprint_bytes"]["max_scope"] == 2
        assert all(p.abstained for p in result["predictions"])


def test_bm25_finds_the_workshop_turn():
    data = load_dataset(EXAMPLE)
    result = run_memory_benchmark(data, BUILT_IN["bm25"](), k=5, references=list(data.gold))
    row = next(r for r in result["rows"] if r["question_id"] == "ex_q_workshop")
    assert row["retrieved_message_ids"][0] == "ex_friends_m00004"
    assert row["reciprocal_rank"] == 1


def test_external_engine_protocol_and_cost_accounting():
    data = load_dataset(EXAMPLE)
    engine = SubprocessMemory([sys.executable, str(ECHO)])
    try:
        result = run_memory_benchmark(
            data,
            engine,
            k=3,
            references=list(data.gold),
            prices={"input_per_mtok": 1.0, "output_per_mtok": 5.0},
        )
    finally:
        engine.close()
    summary = result["summary"]
    assert result["system"]["name"] == "echo-memory"
    assert summary["costs"]["ingestion"]["calls"] == summary["ingestion"]["messages"]
    assert summary["costs"]["answer"]["output_tokens"] == 24
    assert summary["costs"]["answer"]["estimated_usd"] == pytest.approx(
        (12 * 5 * 1.0 + 24 * 5.0) / 1e6
    )
    assert all(row["retrieval_answer_timing_split"] for row in result["rows"])
    assert summary["storage_footprint_bytes"]["reported_scopes"] == result["scopes"]


def test_unseen_ids_are_reported_as_protocol_violations():
    class Leaky(BM25Memory):
        def retrieve(self, question, k):
            found = super().retrieve(question, k)
            found.message_ids.append("ex_friends_m00030")
            return found

    data = load_dataset(EXAMPLE)
    result = run_memory_benchmark(data, Leaky(), references=list(data.gold))
    assert result["summary"]["protocol_violations"]["unseen_retrieved_ids"] > 0


def test_helpers():
    assert percentile([], 0.5) is None
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.95) == 4.0
    usage = Usage.parse({"input_tokens": 3})
    assert usage.input_tokens == 3 and usage.estimated is False


def test_cli_memory_run(tmp_path, monkeypatch, capsys):
    from komembench.cli import main

    out = tmp_path / "bm25"
    monkeypatch.setattr(
        "sys.argv",
        [
            "komembench",
            "memory-run",
            "--dataset",
            str(EXAMPLE),
            "--system",
            "bm25",
            "--output",
            str(out),
        ],
    )
    assert main() == 0
    summary = json.loads((out / "summary.json").read_text())
    assert "questions" not in summary["evaluation"]
    assert summary["manifest"]["dataset"]["public_sha256"]["questions.jsonl"]
    assert summary["manifest"]["implementation"]["scoring_version"]
    assert (out / "predictions.jsonl").read_text().count("\n") == 12
    assert json.loads(capsys.readouterr().out)["retrieval"]["questions_scored"] == 10


def test_unreported_engine_usage_is_estimated_not_zero():
    # Review finding: missing usage was recorded as an exact zero.
    usage = Usage.parse(None, "안녕하세요 반가워요")
    assert usage.estimated is True and usage.input_tokens > 0
    assert Usage.parse({"input_tokens": 0}).estimated is False
