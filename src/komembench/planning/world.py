"""Replay a curated world as immutable fact versions and timed knowledge grants."""

from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from pathlib import Path
from random import Random
from typing import Annotated, Literal, Self

import yaml
from pydantic import AwareDatetime, Field, model_validator

from komembench.io import digest
from komembench.models import (
    ID,
    VERSION,
    AnswerType,
    AnswerValue,
    Category,
    Genre,
    Record,
    Split,
    Text,
    validate_answer,
)


class Entity(Record):
    id: ID
    kind: Literal["person", "object", "location", "group"]
    name: Text
    profile: Text
    aliases: list[Text] = Field(default_factory=list)


class Fact(Record):
    id: ID
    subject: ID
    predicate: ID
    value: AnswerValue | None
    entity_ref: bool = False
    counterparty: ID | None = None
    known_by: list[ID] = Field(default_factory=list)

    @property
    def slot(self) -> tuple[str, str, str | None]:
        if self.counterparty is not None:
            first, second = sorted((self.subject, self.counterparty))
            return first, self.predicate, second
        return self.subject, self.predicate, None


class EventKind(StrEnum):
    INTRODUCE = "introduce"
    RELATIONSHIP = "relationship"
    TRANSFER = "transfer"
    DISCOVER = "discover"
    LOSS = "loss"
    PROMISE = "promise"
    CORRECTION = "correction"
    DISCLOSURE = "disclosure"
    MISUNDERSTANDING = "misunderstanding"
    RECONCILIATION = "reconciliation"
    ACQUIRE = "acquire"
    ALIAS = "alias"


class Event(Record):
    id: ID
    kind: EventKind
    summary: Text
    actor: ID
    audience: Annotated[list[ID], Field(min_length=1)]
    depends_on: list[ID] = Field(default_factory=list)
    requires_current: list[ID] = Field(default_factory=list)
    writes: Fact | None = None
    replaces: ID | None = None
    shares: ID | None = None
    evidence_terms: list[Text] = Field(default_factory=list)
    transfer_exception: Text | None = None


class Scene(Record):
    id: ID
    timestamp: AwareDatetime
    participants: Annotated[list[ID], Field(min_length=2)]
    target_messages: Annotated[int, Field(ge=2, le=50)]
    complexity: Literal["ordinary", "complex"]
    directions: Text
    events: list[Event] = Field(default_factory=list)


class QuestionSpec(Record):
    id: ID
    scene_id: ID
    text: Text
    perspective: ID | None = None
    category: Category
    difficulty: Literal["easy", "medium", "hard"]
    answer_type: AnswerType
    operation: Literal["value", "set", "count", "follow"] = "value"
    facts: Annotated[list[ID], Field(min_length=1)]
    current: bool = True
    evidence_events: list[ID] = Field(default_factory=list)
    variants: list[AnswerValue] = Field(default_factory=list)


class Blueprint(Record):
    schema_version: Literal["0.1"] = VERSION
    scenario_id: Annotated[ID, Field(max_length=72)]
    world_id: ID
    split: Split
    genre: Genre
    specification_version: Text
    premise: Text
    entities: Annotated[list[Entity], Field(min_length=2)]
    initial_facts: list[Fact] = Field(default_factory=list)
    scenes: Annotated[list[Scene], Field(min_length=1)]
    questions: list[QuestionSpec] = Field(default_factory=list)
    ambience: list[Text] = Field(default_factory=list)


class Plan(Record):
    blueprint: Blueprint
    seed: int
    ambience_by_scene: dict[ID, Text]
    fingerprint: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]

    @model_validator(mode="after")
    def check_fingerprint(self) -> Self:
        if digest(self.model_dump(mode="json", exclude={"fingerprint"})) != self.fingerprint:
            raise ValueError("plan fingerprint mismatch")
        expected = choose_ambience(self.blueprint, self.seed)
        if self.ambience_by_scene != expected:
            raise ValueError("plan ambience does not match its seed")
        timeline(self.blueprint)
        return self


@dataclass
class State:
    facts: dict[str, Fact] = field(default_factory=dict)
    current: dict[tuple[str, str, str | None], str] = field(default_factory=dict)
    knowledge: dict[str, set[str]] = field(default_factory=dict)
    completed: set[str] = field(default_factory=set)

    def knows(self, person: str | None, fact_id: str) -> bool:
        fact = self.facts.get(fact_id)
        return (
            fact is not None
            and fact.value is not None
            and (person is None or fact_id in self.knowledge[person])
        )

    def snapshot(self) -> "State":
        return State(
            self.facts.copy(),
            self.current.copy(),
            {person: facts.copy() for person, facts in self.knowledge.items()},
            self.completed.copy(),
        )


def answer_at(
    question: QuestionSpec, state: State, entities: dict[str, Entity]
) -> AnswerValue | None:
    if not all(
        state.knows(question.perspective, fid)
        and (not question.current or fid in state.current.values())
        for fid in question.facts
    ):
        return None
    values: list[AnswerValue] = []
    for fid in question.facts:
        fact = state.facts[fid]
        if fact.value is not None:
            values.append(entities[str(fact.value)].name if fact.entity_ref else fact.value)
    if question.operation == "count":
        return len(values)
    if question.operation == "set":
        if any(not isinstance(value, str) for value in values):
            raise ValueError(f"{question.id}: set requires text or entity values")
        return sorted({str(value) for value in values})
    return values[-1]


def unique(label: str, values: list[str]) -> set[str]:
    result = set(values)
    if len(result) != len(values):
        raise ValueError(f"duplicate {label}")
    return result


def add_fact(state: State, fact: Fact, entities: dict[str, Entity]) -> None:
    if fact.id in state.facts or fact.subject not in entities:
        raise ValueError(f"invalid fact identity: {fact.id}")
    if not unique("fact recipients", fact.known_by) <= state.knowledge.keys():
        raise ValueError(f"invalid fact recipients: {fact.id}")
    if fact.value is None and fact.known_by:
        raise ValueError(f"unknown fact cannot be known: {fact.id}")
    if (
        fact.entity_ref
        and fact.value is not None
        and (not isinstance(fact.value, str) or fact.value not in entities)
    ):
        raise ValueError(f"bad entity reference: {fact.id}")
    if fact.predicate == "owner" and (
        entities[fact.subject].kind != "object"
        or not isinstance(fact.value, str)
        or fact.value not in state.knowledge
        or not fact.entity_ref
    ):
        raise ValueError(f"invalid ownership fact: {fact.id}")
    if fact.predicate == "relationship":
        if (
            fact.subject not in state.knowledge
            or fact.counterparty not in state.knowledge
            or fact.subject == fact.counterparty
            or fact.entity_ref
            or not isinstance(fact.value, str)
            or not fact.value.strip()
        ):
            raise ValueError(f"invalid relationship fact: {fact.id}")
    elif fact.counterparty is not None:
        raise ValueError(f"counterparty is reserved for relationships: {fact.id}")
    state.facts[fact.id] = fact
    state.current[fact.slot] = fact.id
    for person in fact.known_by:
        state.knowledge[person].add(fact.id)


def apply_event(state: State, event: Event, scene: Scene, entities: dict[str, Entity]) -> None:
    recipients = unique("event audience", event.audience)
    if event.actor not in recipients or not recipients <= set(scene.participants):
        raise ValueError(f"{event.id}: audience must include actor and be present in scene")
    if not set(event.depends_on) <= state.completed:
        raise ValueError(f"{event.id}: missing or forward event prerequisite")
    if not set(event.requires_current) <= set(state.current.values()):
        raise ValueError(f"{event.id}: current-state precondition failed")
    if (event.writes is None) == (event.shares is None):
        raise ValueError(f"{event.id}: specify one write or knowledge grant")
    sharing = {EventKind.DISCLOSURE, EventKind.ACQUIRE}
    if (event.kind in sharing) != (event.shares is not None):
        raise ValueError(f"{event.id}: disclosure/acquisition requires a known source fact")
    if event.shares is not None:
        if event.replaces is not None or not state.knows(event.actor, event.shares):
            raise ValueError(f"{event.id}: actor cannot disclose an unknown fact")
        if event.shares not in state.current.values():
            raise ValueError(f"{event.id}: disclose historical claims as explicit reported facts")
        if all(state.knows(person, event.shares) for person in recipients):
            raise ValueError(f"{event.id}: disclosure adds no knowledge")
        for person in recipients:
            state.knowledge[person].add(event.shares)
    if event.writes is not None:
        updated = event.writes
        previous = state.current.get(updated.slot)
        if previous != event.replaces:
            raise ValueError(f"{event.id}: replacement must name the current fact")
        if set(updated.known_by) != recipients:
            raise ValueError(f"{event.id}: fact recipients must equal event audience")
        if previous is not None and state.facts[previous].value == updated.value:
            raise ValueError(f"{event.id}: replacement repeats the current value")
        if event.kind == EventKind.TRANSFER:
            if updated.predicate != "owner" or previous is None:
                raise ValueError(f"{event.id}: transfer requires an existing owner")
            if state.facts[previous].value != event.actor and not event.transfer_exception:
                raise ValueError(f"{event.id}: transfer actor is not the owner")
            if updated.value not in recipients:
                raise ValueError(f"{event.id}: recipient of transfer must be in its audience")
        elif updated.predicate == "owner" and previous is not None:
            raise ValueError(f"{event.id}: ownership changes require a transfer")
        if event.transfer_exception is not None and event.kind != EventKind.TRANSFER:
            raise ValueError(f"{event.id}: transfer exception used on a different event kind")
        if event.kind == EventKind.RELATIONSHIP and (
            updated.predicate != "relationship"
            or {updated.subject, updated.counterparty} - recipients
            or event.actor not in {updated.subject, updated.counterparty}
            or (previous is None and updated.value == "종료")
            or (
                previous is not None
                and state.facts[previous].value == "종료"
                and updated.value == "종료"
            )
        ):
            raise ValueError(f"{event.id}: invalid relationship formation, change or dissolution")
        if event.kind == EventKind.CORRECTION and previous is None:
            raise ValueError(f"{event.id}: correction needs an existing claim")
        if event.kind == EventKind.INTRODUCE and previous is not None:
            raise ValueError(f"{event.id}: introduction requires a new fact slot")
        add_fact(state, updated, entities)
    state.completed.add(event.id)


def timeline(blueprint: Blueprint) -> dict[str, State]:
    unique("entity IDs", [e.id for e in blueprint.entities])
    unique("scene IDs", [s.id for s in blueprint.scenes])
    unique("event IDs", [e.id for s in blueprint.scenes for e in s.events])
    unique("question IDs", [q.id for q in blueprint.questions])
    entities = {e.id: e for e in blueprint.entities}
    state = State(knowledge={e.id: set() for e in entities.values() if e.kind == "person"})
    for fact in blueprint.initial_facts:
        if fact.slot in state.current:
            raise ValueError(f"duplicate initial fact slot: {fact.slot}")
        add_fact(state, fact, entities)
    states = {"": state.snapshot()}
    for index, scene in enumerate(blueprint.scenes):
        if index and scene.timestamp <= (
            blueprint.scenes[index - 1].timestamp
            + timedelta(seconds=blueprint.scenes[index - 1].target_messages - 1)
        ):
            raise ValueError(f"{scene.id}: scenes must be in increasing timestamp order")
        if not unique("scene participants", scene.participants) <= state.knowledge.keys():
            raise ValueError(f"{scene.id}: invalid participant")
        for event in scene.events:
            apply_event(state, event, scene, entities)
        states[scene.id] = state.snapshot()
    events = {event.id: event for scene in blueprint.scenes for event in scene.events}
    for question in blueprint.questions:
        if question.scene_id not in states or (
            question.perspective is not None and question.perspective not in state.knowledge
        ):
            raise ValueError(f"{question.id}: invalid evaluation scope")
        cutoff = states[question.scene_id]
        if not set(question.facts) <= state.facts.keys() or (
            not set(question.evidence_events) <= cutoff.completed
        ):
            raise ValueError(f"{question.id}: invalid fact or out-of-time evidence event")
        for fid in question.facts:
            fact = state.facts[fid]
            current_id = cutoff.current.get(fact.slot)
            if question.current and current_id not in (None, fid):
                raise ValueError(f"{question.id}: current question points to an out-of-date fact")
        if question.operation == "value" and len(question.facts) != 1:
            raise ValueError(f"{question.id}: value operation needs one fact")
        if question.operation == "follow":
            if len(question.facts) < 2:
                raise ValueError(f"{question.id}: follow operation needs two or more facts")
            for source, destination in zip(question.facts[:-1], question.facts[1:], strict=True):
                link = state.facts[source]
                if not link.entity_ref or link.value != state.facts[destination].subject:
                    raise ValueError(f"{question.id}: broken reasoning chain")
        unique("question facts", question.facts)
        unique("question evidence events", question.evidence_events)
        answer = answer_at(question, cutoff, entities)
        if answer is None:
            if question.evidence_events or question.variants:
                raise ValueError(
                    f"{question.id}: an unanswerable question cannot specify evidence or variants"
                )
            continue
        for value in [answer, *question.variants]:
            validate_answer(question.answer_type, value)
        if question.answer_type in {AnswerType.INTEGER, AnswerType.DATE} and any(
            variant != answer for variant in question.variants
        ):
            raise ValueError(
                f"{question.id}: typed variants cannot contradict the canonical answer"
            )
        supporting = [events[event_id] for event_id in question.evidence_events]
        covered = {event.writes.id if event.writes else event.shares for event in supporting}
        if not set(question.facts) <= covered:
            raise ValueError(
                f"{question.id}: planned evidence does not cover the structured reasoning facts"
            )
        if question.perspective is not None and any(
            question.perspective not in event.audience for event in supporting
        ):
            raise ValueError(f"{question.id}: planned evidence outside evaluation scope")
    return states


def choose_ambience(blueprint: Blueprint, seed: int) -> dict[str, str]:
    rng = Random(seed)
    return (
        {s.id: rng.choice(blueprint.ambience) for s in blueprint.scenes}
        if blueprint.ambience
        else {}
    )


def plan_blueprint(path: Path, seed: int) -> Plan:
    blueprint = Blueprint.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    base = {
        "blueprint": blueprint.model_dump(mode="json"),
        "seed": seed,
        "ambience_by_scene": choose_ambience(blueprint, seed),
    }
    return Plan.model_validate({**base, "fingerprint": digest(base)})
