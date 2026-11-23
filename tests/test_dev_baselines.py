import json
import sys

import pytest
from fixtures.build_example import ROOT

from komembench.evaluation.baselines import load_dev_references, run_dev_baselines
from komembench.evaluation.llm_batch import CountedQuestion, Preflight, plan_requests
from komembench.evaluation.llm_prompt import MODEL, request_params
from komembench.generation.budget import BudgetError
from komembench.io import digest
from komembench.models import QuestionCandidate, Split
from komembench.validation.dataset import Dataset, load_dataset


def test_dev_runner_gets_only_its_question_and_permitted_messages(tmp_path):
    example = load_dataset(ROOT / "datasets/examples")
    question = next(q for q in example.questions if q.question_id == "ex_q_early_private")
    source = next(g for g in example.gold or [] if g.question_id == question.question_id)
    reference = QuestionCandidate.model_validate(
        source.model_dump(exclude={"evidence_sufficiency", "review_status"})
    )
    data = Dataset(
        conversations=[example.conversations[0].model_copy(update={"split": Split.DEV})],
        questions=[question],
    )
    adapter = tmp_path / "adapter.py"
    adapter.write_text(
        """
import json
import sys

packet = json.load(sys.stdin)
question = packet["question"]
assert set(packet) == {"question", "messages", "speakers"}
assert set(question) == {"schema_version", "question_id", "scenario_id", "question", "evaluation_turn", "perspective"}
for row in packet["messages"]:
    assert row["turn"] <= question["evaluation_turn"]
    assert question["perspective"] in row["audience"]
json.dump({"question_id": question["question_id"], "abstained": True}, sys.stdout)
""".strip(),
        encoding="utf-8",
    )

    report = run_dev_baselines(
        data, [reference], tmp_path / "results", runner=[sys.executable, str(adapter)]
    )
    full = report["conditions"]["full-context"]
    empty = report["conditions"]["no-memory"]
    assert full["eligible_messages_total"] == sum(
        m.turn <= question.evaluation_turn and question.perspective in m.audience
        for m in example.conversations[0].messages
    )
    assert full["eligible_messages_total"] > 0
    assert empty["eligible_messages_total"] == 0
    assert empty["aggregate"]["answer_exact"]["value"] == 1
    assert report["reference_status"] == "provisional"


def test_test_split_is_rejected_before_opening_provisional_labels(tmp_path):
    example = load_dataset(ROOT / "datasets/examples")
    data = Dataset(
        conversations=[example.conversations[0].model_copy(update={"split": Split.TEST})],
        questions=example.questions,
    )
    with pytest.raises(ValueError, match="Dev-only"):
        load_dev_references(tmp_path, data)


def test_counted_llm_request_preserves_scope_and_refuses_stale_counts():
    example = load_dataset(ROOT / "datasets/examples")
    question = next(q for q in example.questions if q.question_id == "ex_q_early_private")
    conversation = example.conversations[0].model_copy(update={"split": Split.DEV})
    data = Dataset(conversations=[conversation], questions=[question])
    params, count = request_params(conversation, question)
    view = json.loads(params["messages"][0]["content"])
    roster = view["speakers"]
    assert set(view) == {"messages", "speakers", "question"}
    assert view["messages"] == [
        [
            m.id,
            m.turn,
            m.model_dump(mode="json")["timestamp"],
            next(i for i, s in enumerate(roster) if s["id"] == m.speaker_id),
            [next(i for i, s in enumerate(roster) if s["id"] == person) for person in m.audience],
            m.text,
        ]
        for m in conversation.messages
        if m.turn <= question.evaluation_turn and question.perspective in m.audience
    ]
    preflight = Preflight(
        provider="Anthropic",
        model={"model": MODEL, "max_input_tokens": 10_000, "max_output_tokens": 1024},
        questions=[
            CountedQuestion(
                question_id=question.question_id,
                request_sha256=digest(params),
                message_count=count,
                input_tokens=1000,
            )
        ],
    )
    requests, blocked = plan_requests(data, preflight)
    assert not blocked and requests[0].params == params
    preflight.model["max_input_tokens"] = 1000
    assert plan_requests(data, preflight) == ([], {question.question_id: "context_overflow"})
    question.question += " 확인해 주세요."
    with pytest.raises(BudgetError, match="changed since token counting"):
        plan_requests(data, preflight)
