"""Check proposed alignment independently before accepting a reviewed scene."""

import re
from collections import Counter
from datetime import timedelta
from typing import Annotated, Literal

from pydantic import Field

from komembench.io import digest
from komembench.models import ID, Message, Record, Text
from komembench.planning.world import Plan, Scene, timeline

HANGUL = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]")
INTERNAL = re.compile(
    r"claude-(?:sonnet|haiku)|gold[_ -]?answer|event_ids|question_id|canonical_answer|"
    r"required_evidence|factual_recall|multi_hop|\[(?:정답|평가 질문)\]",
    re.IGNORECASE,
)


class DraftMessage(Record):
    speaker_id: ID
    text: Text
    event_ids: list[ID]
    audience: list[ID]


class Draft(Record):
    messages: Annotated[list[DraftMessage], Field(min_length=1, max_length=50)]


class SceneReview(Record):
    draft_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    reviewer: Text
    reviewer_kind: Literal["human", "fixture_author"] = "human"
    decision: Literal["approved", "rejected"]
    notes: Text


class Quality(Record):
    checks_passed: int = 0
    errors: list[str] = Field(default_factory=list)
    review_flags: list[str] = Field(default_factory=list)

    def check(self, condition: bool, issue: str) -> None:
        if condition:
            self.checks_passed += 1
        else:
            self.errors.append(issue)

    def flag(self, condition: bool, issue: str) -> None:
        if condition:
            self.review_flags.append(issue)
        else:
            self.checks_passed += 1


def draft_hash(plan: Plan, scene: Scene, draft: Draft) -> str:
    return digest([plan.fingerprint, scene.id, draft.model_dump(mode="json")])


def flag_state_mentions(
    plan: Plan,
    scene: Scene,
    draft: Draft,
    evidence: dict[str, list[int]],
    quality: Quality,
) -> None:
    """Flag literal private or superseded claims for semantic review."""
    scenes = plan.blueprint.scenes
    index = next(i for i, planned in enumerate(scenes) if planned.id == scene.id)
    state = timeline(plan.blueprint)[scenes[index - 1].id if index else ""]
    updates = {event.id: evidence[event.id][0] for event in scene.events if evidence[event.id]}
    for turn, message in enumerate(draft.messages):
        replaced_here: set[str] = set()
        for event in scene.events:
            if updates.get(event.id) != turn:
                continue
            fact = event.writes
            if fact is not None:
                state.facts[fact.id] = fact
                state.current[fact.slot] = fact.id
                for person in set(fact.known_by) & state.knowledge.keys():
                    state.knowledge[person].add(fact.id)
                if event.replaces:
                    replaced_here.add(event.replaces)
            if event.shares:
                for person in set(event.audience) & state.knowledge.keys():
                    state.knowledge[person].add(event.shares)
        for fact in state.facts.values():
            value = fact.value
            if (
                fact.entity_ref
                or not isinstance(value, str)
                or len(value) < 4
                or value not in message.text
            ):
                continue
            if state.current.get(fact.slot) != fact.id:
                if fact.id not in replaced_here:
                    quality.review_flags.append(
                        f"turn {turn + 1}: check whether superseded fact {fact.id} is used as current"
                    )
            elif any(
                fact.id not in state.knowledge.get(person, set()) for person in message.audience
            ):
                quality.review_flags.append(
                    f"turn {turn + 1}: check possible disclosure of {fact.id} to an unplanned audience"
                )


def inspect_scene(plan: Plan, scene: Scene, draft: Draft) -> Quality:
    result = Quality()
    people = set(scene.participants)
    events = {event.id: event for event in scene.events}
    evidence: dict[str, list[int]] = {event_id: [] for event_id in events}
    labels = {event.id for s in plan.blueprint.scenes for event in s.events}
    labels.update(q.id for q in plan.blueprint.questions)
    labels.update(f.id for f in plan.blueprint.initial_facts)
    labels.update(e.writes.id for s in plan.blueprint.scenes for e in s.events if e.writes)
    result.check(len(draft.messages) == scene.target_messages, "incorrect message count")
    result.check(
        {message.speaker_id for message in draft.messages} == people,
        "every planned participant must speak",
    )
    for index, message in enumerate(draft.messages):
        label = f"turn {index + 1}"
        audience = set(message.audience)
        result.check(
            message.speaker_id in audience
            and audience <= people
            and len(audience) == len(message.audience),
            f"{label}: invalid speaker or audience",
        )
        result.check(
            not INTERNAL.search(message.text)
            and not labels.intersection(re.findall(r"[A-Za-z][A-Za-z0-9_-]*", message.text)),
            f"{label}: internal metadata in dialogue",
        )
        result.check(
            not any(
                q.text.rstrip("?？. ") in message.text
                for q in plan.blueprint.questions
                if len(q.text.rstrip("?？. ")) >= 8
            ),
            f"{label}: evaluation question leaked into dialogue",
        )
        result.flag(not HANGUL.search(message.text), f"{label}: check language in non-Hangul turn")
        result.flag(len(message.text) > 240, f"{label}: check long turn for exposition")
        result.check(
            len(set(message.event_ids)) == len(message.event_ids), f"{label}: repeated event ID"
        )
        for event_id in message.event_ids:
            event = events.get(event_id)
            if event is None:
                result.check(False, f"{label}: unknown or out-of-scene event {event_id}")
                continue
            result.check(audience == set(event.audience), f"{label}: wrong audience for {event_id}")
            evidence[event_id].append(index)
    previous_end = -1
    for event in scene.events:
        turns = evidence[event.id]
        if not turns:
            result.check(False, f"{event.id}: mandatory event missing")
            continue
        result.check(turns[0] >= previous_end, f"{event.id}: evidence is out of event order")
        previous_end = turns[-1]
        result.check(
            any(draft.messages[i].speaker_id == event.actor for i in turns),
            f"{event.id}: expected actor missing from aligned turns",
        )
        excerpt = " ".join(draft.messages[i].text for i in turns)
        missing = [term for term in event.evidence_terms if term not in excerpt]
        result.flag(
            bool(missing), f"{event.id}: verify indirect or missing evidence terms {missing}"
        )
    repeats = Counter(re.sub(r"\W+", "", m.text.casefold()) for m in draft.messages)
    result.flag(
        any(count >= 3 for word, count in repeats.items() if len(word) >= 3),
        "verify repeated or formulaic dialogue",
    )
    result.flag(
        len(draft.messages) >= 20
        and sum(len(m.text) >= 150 for m in draft.messages) > len(draft.messages) / 4,
        "check scene for excessive exposition",
    )
    flag_state_mentions(plan, scene, draft, evidence, result)
    return result


def materialize(
    plan: Plan, scene: Scene, draft: Draft, start_turn: int
) -> tuple[list[Message], dict[str, list[str]]]:
    evidence: dict[str, list[str]] = {event.id: [] for event in scene.events}
    messages = []
    for index, entry in enumerate(draft.messages):
        turn = start_turn + index
        message = Message(
            id=f"{plan.blueprint.scenario_id}_m{turn:05}",
            turn=turn,
            timestamp=scene.timestamp + timedelta(seconds=index),
            speaker_id=entry.speaker_id,
            text=entry.text,
            audience=entry.audience,
        )
        messages.append(message)
        for event_id in entry.event_ids:
            evidence[event_id].append(message.id)
    return messages, evidence
