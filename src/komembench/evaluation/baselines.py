"""Isolated Dev baseline runs over the public question views."""

import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from komembench.evaluation.metrics import evaluate, normalize
from komembench.io import atomic_text, canonical, read_jsonl, write_json, write_jsonl
from komembench.models import (
    AnswerValue,
    Conversation,
    Message,
    Question,
    QuestionCandidate,
    Split,
    Submission,
)
from komembench.reporting.markdown import render
from komembench.validation.dataset import Dataset, validate_dataset

DEV_REFERENCES = Path("private/provisional-gold.jsonl")


def permitted_messages(conversation: Conversation, question: Question) -> list[Message]:
    return [
        message
        for message in conversation.messages
        if message.turn <= question.evaluation_turn
        and (question.perspective is None or question.perspective in message.audience)
    ]


def question_view(
    conversation: Conversation,
    question: Question,
    messages: list[Message],
    *,
    ingestion: bool = False,
) -> dict[str, Any]:
    present = {person for message in messages for person in message.audience}
    if question.perspective:
        present.add(question.perspective)
    payload: dict[str, Any] = {
        "speakers": [s.model_dump(mode="json") for s in conversation.speakers if s.id in present],
        "messages": [m.model_dump(mode="json") for m in messages],
    }
    if not ingestion:
        payload["question"] = question.model_dump(mode="json")
    return payload


def load_dev_references(directory: Path, data: Dataset) -> list[QuestionCandidate]:
    if data.gold is not None or {c.split for c in data.conversations} != {Split.DEV}:
        raise ValueError("provisional scoring requires a Dev-only dataset without approved gold")
    return read_jsonl(directory / DEV_REFERENCES, QuestionCandidate)


def bigrams(text: str) -> set[str]:
    compact = "".join(normalize(text).split())
    return {compact[i : i + 2] for i in range(len(compact) - 1)}


def lexical_answer(question: Question, messages: list[Message]) -> Submission:
    """Retrieve one overlapping turn and extract a unique quote or width when available."""
    query = bigrams(question.question)
    numeric = bool(re.search(r"cm|센티미터", question.question, re.IGNORECASE))
    best: Message | None = None
    answer: AnswerValue | None = None
    best_score = 0.0
    for message in messages:
        terms = bigrams(message.text)
        overlap = len(query & terms)
        if not overlap:
            continue
        extracted: AnswerValue = message.text
        if numeric:
            numbers = re.findall(
                r"(?<!\d)(\d+)\s*(?:cm|센티(?:미터)?|㎝)", message.text, re.IGNORECASE
            )
            if len(set(numbers)) != 1:
                continue
            extracted = int(numbers[0])
        else:
            quotes = re.findall(r"""[‘“'"「]([^’”'"」]+)[’”'"」]""", message.text)
            if len(quotes) == 1:
                extracted = quotes[0]
        score = 2 * overlap / (len(terms) + len(query))
        if score >= best_score:
            best_score, best, answer = score, message, extracted
    if best is None:
        return Submission(question_id=question.question_id, abstained=True, evidence_message_ids=[])
    return Submission(
        question_id=question.question_id, answer=answer, evidence_message_ids=[best.id]
    )


def run_adapter(command: Sequence[str], payload: dict[str, Any], question: Question) -> Submission:
    try:
        result = subprocess.run(
            command,
            input=canonical(payload) + "\n",
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=120,
            check=True,
        )
        prediction = Submission.model_validate_json(result.stdout)
    except (subprocess.SubprocessError, ValueError) as exc:
        raise ValueError(
            f"{question.question_id}: runner failed or returned an invalid submission"
        ) from exc
    if prediction.question_id != question.question_id:
        raise ValueError(f"{question.question_id}: runner returned a different question ID")
    return prediction


@dataclass
class BaselineRun:
    predictions: list[Submission]
    message_counts: list[int]
    condition: str


def run_dev_baselines(
    data: Dataset,
    references: list[QuestionCandidate],
    output: Path,
    *,
    runner: Sequence[str] = (),
) -> dict[str, Any]:
    quality = validate_dataset(data, provisional=references)
    if quality.errors:
        raise ValueError(f"Dev validation failed: {quality.errors}")
    conversations = {c.scenario_id: c for c in data.conversations}
    runs = [BaselineRun([], [], name) for name in ("full-context", "no-memory")]
    for run in runs:
        for question in data.questions:
            conversation = conversations[question.scenario_id]
            messages = (
                permitted_messages(conversation, question)
                if run.condition == "full-context"
                else []
            )
            if runner:
                payload = question_view(conversation, question, messages)
                prediction = run_adapter(runner, payload, question)
            else:
                prediction = lexical_answer(question, messages)
            run.predictions.append(prediction)
            run.message_counts.append(len(messages))
    summary: dict[str, Any] = {
        "split": "dev",
        "reference_status": "provisional",
        "runner": "external" if runner else "local-lexical",
        "conditions": {},
    }
    for run in runs:
        scores = evaluate(data, run.predictions, track=run.condition, provisional=references)
        directory = output / run.condition
        write_jsonl(directory / "predictions.jsonl", run.predictions)
        write_json(directory / "evaluation.json", scores)
        atomic_text(directory / "report.md", render(scores))
        summary["conditions"][run.condition] = {
            "aggregate": scores["aggregate"],
            "eligible_messages_per_question_min": min(run.message_counts),
            "eligible_messages_per_question_max": max(run.message_counts),
            "eligible_messages_total": sum(run.message_counts),
        }
    write_json(output / "summary.json", summary)
    return summary
