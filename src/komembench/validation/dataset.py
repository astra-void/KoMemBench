"""Validate public artifacts, optional evaluation gold, and split isolation."""

import itertools
import re
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal

from komembench.io import read_jsonl
from komembench.models import Conversation, Gold, Question, QuestionCandidate, Record, Split
from komembench.validation.alignment import HANGUL, INTERNAL, Quality, text_signature


class Identity(Record):
    schema_version: Literal["0.1"] = "0.1"
    scenario_id: str
    world_id: str
    world_signature: str
    split: Split
    entity_ids: list[str]


class Dataset(Record):
    conversations: list[Conversation]
    questions: list[Question]
    gold: list[Gold] | None = None
    identities: list[Identity] | None = None


def load_dataset(path: Path, *, include_gold: bool = True) -> Dataset:
    private = path / "private"
    return Dataset(
        conversations=read_jsonl(path / "conversations.jsonl", Conversation),
        questions=read_jsonl(path / "questions.jsonl", Question),
        gold=read_jsonl(private / "gold.jsonl", Gold)
        if include_gold and (private / "gold.jsonl").exists()
        else None,
        identities=(
            read_jsonl(private / "identities.jsonl", Identity)
            if (private / "identities.jsonl").exists()
            else None
        ),
    )


def validate_dataset(
    data: Dataset,
    *,
    provisional: list[QuestionCandidate] | None = None,
    references: list[QuestionCandidate] | None = None,
) -> Quality:
    quality = Quality()
    conversations = {c.scenario_id: c for c in data.conversations}
    questions = {q.question_id: q for q in data.questions}
    quality.check(bool(conversations), "no conversations")
    quality.check(bool(questions), "no questions")
    quality.check(len(conversations) == len(data.conversations), "duplicate scenario ID")
    quality.check(len(questions) == len(data.questions), "duplicate question ID")
    all_messages: set[str] = set()
    all_speakers: set[str] = set()
    question_texts = [text_signature(q.question) for q in data.questions]
    for conversation in data.conversations:
        speakers = {s.id for s in conversation.speakers}
        messages = conversation.messages
        quality.check(
            len(speakers) == len(conversation.speakers), "duplicate speaker in conversation"
        )
        quality.check(not all_speakers & speakers, "speaker identity belongs to multiple scenarios")
        all_speakers.update(speakers)
        quality.check(
            [m.turn for m in messages] == list(range(1, len(messages) + 1)),
            f"{conversation.scenario_id}: turn order must be consecutive",
        )
        quality.check(
            all(a.timestamp < b.timestamp for a, b in itertools.pairwise(messages)),
            f"{conversation.scenario_id}: timestamps must increase strictly",
        )
        repetitions = Counter(normalized_question(m.text) for m in messages)
        quality.flag(
            any(len(text) >= 12 and count >= 3 for text, count in repetitions.items()),
            f"{conversation.scenario_id}: check repeated turns and template-like wording",
        )
        for message in messages:
            quality.check(message.id not in all_messages, f"duplicate message ID: {message.id}")
            all_messages.add(message.id)
            audience = set(message.audience)
            quality.check(
                message.speaker_id in audience
                and audience <= speakers
                and len(audience) == len(message.audience),
                f"{message.id}: invalid audience",
            )
            quality.check(
                not INTERNAL.search(message.text)
                and not any(
                    q in text_signature(message.text) for q in question_texts if len(q) >= 8
                ),
                f"{message.id}: leaked benchmark metadata or question",
            )
            quality.flag(not HANGUL.search(message.text), f"{message.id}: verify non-Hangul turn")
    indexed = {c.scenario_id: {m.id: m for m in c.messages} for c in data.conversations}
    for question in data.questions:
        scoped = conversations.get(question.scenario_id)
        quality.check(
            scoped is not None
            and question.evaluation_turn <= len(scoped.messages)
            and (
                question.perspective is None
                or question.perspective in {s.id for s in scoped.speakers}
            ),
            f"{question.question_id}: invalid question scope",
        )
        quality.check(
            bool(HANGUL.search(question.question)) and not INTERNAL.search(question.question),
            f"{question.question_id}: invalid question language or leaked metadata",
        )
    if provisional is not None:
        quality.check(
            data.gold is None and {c.split for c in data.conversations} == {Split.DEV},
            "provisional scoring requires a Dev-only dataset without approved gold",
        )
    if references is not None:
        quality.check(
            provisional is None and data.gold is None,
            "explicit organizer references cannot be combined with another reference source",
        )
    annotations: list[QuestionCandidate] | None = (
        references if references is not None else provisional
    )
    if annotations is None and data.gold is not None:
        annotations = list(data.gold)
    if annotations is not None:
        gold = {g.question_id: g for g in annotations}
        quality.check(
            len(gold) == len(annotations) and gold.keys() == questions.keys(),
            "gold/question IDs must match exactly",
        )
        for question_id, answer in gold.items():
            gold_question = questions.get(question_id)
            if gold_question is None or gold_question.scenario_id not in indexed:
                continue
            if answer.answerable:
                quality.check(
                    bool(answer.supporting_fact_ids)
                    and set(answer.supporting_fact_ids) <= set(answer.accessible_fact_ids),
                    f"{question_id}: supporting facts absent or inaccessible",
                )
            messages_by_id = indexed[gold_question.scenario_id]
            for message_id in answer.required_evidence_ids:
                source = messages_by_id.get(message_id)
                quality.check(
                    source is not None
                    and source.turn <= gold_question.evaluation_turn
                    and (
                        gold_question.perspective is None
                        or gold_question.perspective in source.audience
                    ),
                    f"{question_id}: invalid evidence: {message_id}",
                )
    if data.identities is not None:
        identities = {i.scenario_id: i for i in data.identities}
        quality.check(
            len(identities) == len(data.identities) and identities.keys() == conversations.keys(),
            "identity/conversation IDs must match exactly",
        )
        for scenario_id, identity in identities.items():
            matched = conversations.get(scenario_id)
            quality.check(
                matched is not None
                and identity.split == matched.split
                and {s.id for s in matched.speakers} <= set(identity.entity_ids)
                and len(identity.entity_ids) == len(set(identity.entity_ids))
                and bool(re.fullmatch(r"[0-9a-f]{64}", identity.world_signature)),
                f"{scenario_id}: invalid private world identity",
            )
    return quality


def normalized_question(text: str) -> str:
    return text_signature(text)


def validate_splits(datasets: list[Dataset]) -> Quality:
    report = Quality()
    identities: dict[tuple[str, str], tuple[str, Split]] = {}
    questions: list[tuple[Question, Split, str]] = []
    for data in datasets:
        report.check(data.identities is not None, "split audit requires private world identities")
        splits = {c.scenario_id: c.split for c in data.conversations}
        keys = (
            [("scenario", c.scenario_id, c.scenario_id, c.split) for c in data.conversations]
            + [
                ("message", m.id, c.scenario_id, c.split)
                for c in data.conversations
                for m in c.messages
            ]
            + [
                (kind, key, i.scenario_id, i.split)
                for i in data.identities or []
                for kind, key in [
                    ("world", i.world_id),
                    ("world signature", i.world_signature),
                    *(("entity", e) for e in i.entity_ids),
                ]
            ]
            + [
                ("question", q.question_id, q.scenario_id, splits[q.scenario_id])
                for q in data.questions
                if q.scenario_id in splits
            ]
        )
        for kind, key, scenario, split in keys:
            previous = identities.setdefault((kind, key), (scenario, split))
            report.check(
                previous == (scenario, split), f"{kind} {key} reused across scenarios/splits"
            )
        questions.extend(
            (question, splits[question.scenario_id], normalized_question(question.question))
            for question in data.questions
            if question.scenario_id in splits
        )
    for index, (question, split, norm) in enumerate(questions):
        for other, other_split, other_norm in questions[:index]:
            if other_split == split:
                continue
            report.check(
                norm != other_norm,
                f"duplicate questions across splits: {question.question_id}/{other.question_id}",
            )
            report.flag(
                norm != other_norm
                and min(len(norm), len(other_norm)) >= 8
                and SequenceMatcher(None, norm, other_norm, autojunk=False).ratio() >= 0.84,
                f"check paraphrase across splits: {question.question_id}/{other.question_id}",
            )
    return report
