"""Two independent judgments of each candidate answer and its dialogue evidence."""

from typing import Annotated, Any, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from komembench.evaluation.metrics import normalized_value
from komembench.models import ID, AnswerValue, Gold, Question, QuestionCandidate, Record, Text
from komembench.validation.dataset import Dataset


class QuestionChecks(Record):
    dialogue_only: bool
    cited_evidence_sufficient: bool
    cutoff_correct: bool
    no_hidden_world_dependency: bool
    variants_consistent: bool
    no_unexpected_later_change: bool


class Observation(Record):
    answerable: bool
    answer: AnswerValue | None
    evidence_supported: bool | None
    evidence_message_ids: list[ID]
    checks: QuestionChecks
    notes: Text

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.answerable != (self.answer is not None) or self.answerable != (
            self.evidence_supported is not None
        ):
            raise ValueError("record an answer and evidence judgment only for answerable questions")
        if (self.evidence_supported and not self.evidence_message_ids) or (
            not self.answerable and self.evidence_message_ids
        ):
            raise ValueError("evidence IDs must support an answerable observation")
        if len(set(self.evidence_message_ids)) != len(self.evidence_message_ids):
            raise ValueError("observation includes duplicate evidence")
        return self


class QuestionPass(Record):
    reviewer: Text
    reviewed_at: AwareDatetime
    observations: dict[ID, Observation]


class QuestionReview(Record):
    artifact_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    reviewer: Text
    reviewer_kind: Literal["human", "fixture_author"] = "human"
    notes: Text
    approved_question_ids: list[ID]
    primary: QuestionPass | None = None
    independent: QuestionPass | None = None
    adjudication: QuestionPass | None = None


def certified_gold(candidate: QuestionCandidate) -> Gold:
    return Gold(
        **candidate.model_dump(),
        evidence_sufficiency="verified" if candidate.answerable else "not_applicable",
        review_status="approved",
    )


def allowed_messages(dataset: Dataset, question: Question) -> list[dict[str, Any]]:
    conversation = next(c for c in dataset.conversations if c.scenario_id == question.scenario_id)
    return [
        message.model_dump(mode="json")
        for message in conversation.messages
        if message.turn <= question.evaluation_turn
        and (question.perspective is None or question.perspective in message.audience)
    ]


def question_packet(
    dataset: Dataset, candidates: list[QuestionCandidate], *, blind: bool
) -> list[dict[str, Any]]:
    by_id = {candidate.question_id: candidate for candidate in candidates}
    rows = []
    for question in dataset.questions:
        dialogue = allowed_messages(dataset, question)
        row = {"question": question.model_dump(mode="json"), "permitted_dialogue": dialogue}
        if not blind:
            candidate = by_id[question.question_id]
            required = set(candidate.required_evidence_ids)
            row["candidate"] = candidate.model_dump(mode="json")
            row["proposed_evidence"] = [msg for msg in dialogue if msg["id"] in required]
        rows.append(row)
    return rows


def observation_supports(observation: Observation, candidate: QuestionCandidate) -> bool:
    if observation.answerable != candidate.answerable or not all(
        observation.checks.model_dump().values()
    ):
        return False
    if not candidate.answerable:
        return True
    if observation.answer is None or observation.evidence_supported is not True:
        return False
    value = normalized_value(candidate.answer_type, observation.answer)
    return any(
        value == normalized_value(candidate.answer_type, accepted)
        for accepted in [candidate.canonical_answer, *candidate.variants]
        if accepted is not None
    )


def verify_questions(
    dataset: Dataset, candidates: list[QuestionCandidate], review: QuestionReview
) -> dict[str, Any]:
    primary, independent = review.primary, review.independent
    if review.reviewer_kind != "human" or primary is None or independent is None:
        raise ValueError("hosted questions require two independent human review passes")
    reviewers = [primary, independent]
    adjudication = review.adjudication
    if adjudication:
        reviewers.append(adjudication)
    if len({p.reviewer.casefold() for p in reviewers}) != len(reviewers):
        raise ValueError("question passes require distinct reviewer identities")
    identifiers = {q.question_id for q in dataset.questions}
    if any(p.observations.keys() != identifiers for p in (primary, independent)):
        raise ValueError("both review passes must cover every question")
    by_id = {q.question_id: q for q in dataset.questions}
    unresolved = set()
    agree = 0
    for candidate in candidates:
        ident = candidate.question_id
        a, b = primary.observations[ident], independent.observations[ident]
        agree += (a.answerable, a.evidence_supported) == (b.answerable, b.evidence_supported)
        visible = {m["id"] for m in allowed_messages(dataset, by_id[ident])}
        for reviewer in reviewers:
            observation = reviewer.observations.get(ident)
            if observation and not set(observation.evidence_message_ids) <= visible:
                raise ValueError(f"{ident}: human observations cite impermissible dialogue")
        if not all(observation_supports(o, candidate) for o in (a, b)):
            unresolved.add(ident)
            if (
                not adjudication
                or ident not in adjudication.observations
                or not observation_supports(adjudication.observations[ident], candidate)
            ):
                raise ValueError(f"{ident}: unresolved answerability, answer, or evidence review")
    if adjudication and adjudication.observations.keys() != unresolved:
        raise ValueError("adjudication must cover exactly the unresolved questions")
    return {
        "first_pass_agreements": agree,
        "questions": len(candidates),
        "first_pass_agreement": agree / len(candidates) if candidates else None,
        "adjudicated_question_ids": sorted(unresolved),
    }
