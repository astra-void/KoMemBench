"""Versioned public contracts and private question gold."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    model_validator,
)

VERSION: Literal["0.1"] = "0.1"
ID = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,79}$")]
Text = Annotated[str, Field(min_length=1, max_length=4000)]
AnswerValue = StrictStr | StrictInt | list[StrictStr]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Split(StrEnum):
    EXAMPLES = "examples"
    DEV = "dev"
    TEST = "test"


class Genre(StrEnum):
    FRIENDSHIP = "friendship"
    FAMILY = "family"
    WORKPLACE = "workplace"
    SCHOOL = "school"
    MYSTERY = "mystery"
    ROLEPLAY = "roleplay"


class Category(StrEnum):
    FACT = "factual_recall"
    TEMPORAL = "temporal_state"
    RELATIONSHIP = "relationship_evolution"
    MULTIHOP = "multi_hop"
    OMISSION = "subject_object_omission"
    REFERENCE = "reference_resolution"
    ALIAS = "alias_honorific"
    VISIBILITY = "character_knowledge"
    CORRECTION = "correction_contradiction"
    UNKNOWN = "unknown"
    DISTRACTOR = "distractor_resistance"
    ATTRIBUTION = "evidence_attribution"


class AnswerType(StrEnum):
    TEXT = "text"
    ENTITY = "entity"
    INTEGER = "integer"
    DATE = "date"
    SET = "set"


class Speaker(Record):
    id: ID
    name: Text


class Message(Record):
    id: ID
    turn: Annotated[int, Field(ge=1)]
    timestamp: AwareDatetime
    speaker_id: ID
    audience: Annotated[list[ID], Field(min_length=1)]
    text: Text


class Conversation(Record):
    schema_version: Literal["0.1"] = VERSION
    scenario_id: ID
    split: Split
    speakers: Annotated[list[Speaker], Field(min_length=2)]
    messages: Annotated[list[Message], Field(min_length=1)]


class Question(Record):
    schema_version: Literal["0.1"] = VERSION
    question_id: ID
    scenario_id: ID
    question: Text
    evaluation_turn: Annotated[int, Field(ge=1)]
    perspective: ID | None = None


class QuestionCandidate(Record):
    schema_version: Literal["0.1"] = VERSION
    question_id: ID
    answer_type: AnswerType
    canonical_answer: AnswerValue | None
    variants: list[AnswerValue] = Field(default_factory=list)
    category: Category
    difficulty: Literal["easy", "medium", "hard"]
    reasoning_depth: Annotated[int, Field(ge=0)]
    answerable: bool
    required_evidence_ids: list[ID] = Field(default_factory=list)
    accessible_fact_ids: list[ID] = Field(default_factory=list)
    supporting_fact_ids: list[ID] = Field(default_factory=list)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.answerable:
            if self.canonical_answer is None or not self.required_evidence_ids:
                raise ValueError("answerable gold requires a canonical answer and evidence")
            if self.reasoning_depth < 1:
                raise ValueError("answerable gold requires positive depth")
        elif self.canonical_answer is not None or self.variants or self.required_evidence_ids:
            raise ValueError("unanswerable gold cannot carry an answer or required evidence")
        for value in [self.canonical_answer, *self.variants]:
            if value is not None:
                validate_answer(self.answer_type, value)
        for identifiers in (
            self.required_evidence_ids,
            self.accessible_fact_ids,
            self.supporting_fact_ids,
        ):
            if len(set(identifiers)) != len(identifiers):
                raise ValueError("duplicate private annotation ID")
        return self


class Gold(QuestionCandidate):
    evidence_sufficiency: Literal["verified", "not_applicable"]
    review_status: Literal["approved"]

    @model_validator(mode="after")
    def verified(self) -> Self:
        if self.evidence_sufficiency != ("verified" if self.answerable else "not_applicable"):
            raise ValueError("evidence sufficiency must match answerability")
        return self


def validate_answer(kind: AnswerType, value: AnswerValue) -> None:
    if kind == AnswerType.INTEGER:
        valid = type(value) is int
    elif kind == AnswerType.SET:
        valid = isinstance(value, list) and bool(value) and all(item.strip() for item in value)
    else:
        valid = isinstance(value, str) and bool(value.strip())
        if valid and kind == AnswerType.DATE:
            try:
                assert isinstance(value, str)
                valid = datetime.strptime(value, "%Y-%m-%d").date().isoformat() == value
            except ValueError:
                valid = False
    if not valid:
        raise ValueError(f"invalid {kind} answer: {value!r}")


class Submission(Record):
    question_id: ID
    answer: AnswerValue | None = None
    evidence_message_ids: list[ID] | None = None
    abstained: bool = False

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.abstained == (self.answer is not None):
            raise ValueError("provide an answer or explicitly abstain")
        if isinstance(self.answer, str) and not self.answer.strip():
            raise ValueError("answer text is empty")
        if isinstance(self.answer, list) and (
            not self.answer or any(not item.strip() for item in self.answer)
        ):
            raise ValueError("answer list is empty or contains an empty item")
        evidence = self.evidence_message_ids
        if evidence is not None and len(evidence) != len(set(evidence)):
            raise ValueError("duplicate evidence ID")
        return self
