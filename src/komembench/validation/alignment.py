"""Check proposed alignment independently before accepting a reviewed scene."""

import re
import unicodedata
from collections import Counter
from datetime import timedelta
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, Field, model_validator

from komembench.io import digest
from komembench.models import ID, Message, Record, Text
from komembench.planning.world import EventKind, Fact, Plan, Scene, State, apply_event, timeline

HANGUL = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]")
INTERNAL = re.compile(
    r"claude-(?:sonnet|haiku)|gold[_ -]?answer|event_ids|question_id|canonical_answer|"
    r"required_evidence|factual_recall|multi_hop|\[(?:정답|평가 질문|비밀 공유|정정|복선)\]",
    re.IGNORECASE,
)
LOAN = re.compile(r"빌려|빌리는|빌린|대여|며칠만|잠깐만\s*쓰")
RETURN_WAIVED = re.compile(r"돌려주지\s*않아도|안\s*돌려줘도|돌려줄\s*필요\s*없")
UNCERTAIN = re.compile(r"아닐까|인\s*것\s*같|일지도|라던데|라면|아마")
Rating = Annotated[int, Field(strict=True, ge=1, le=5)]


class DraftMessage(Record):
    speaker_id: ID
    text: Text
    event_ids: list[ID]
    audience: list[ID]


class Draft(Record):
    messages: Annotated[list[DraftMessage], Field(min_length=1, max_length=50)]


class SceneRatings(Record):
    korean_naturalness: Rating
    character_voice: Rating
    contextual_coherence: Rating
    event_realization: Rating
    evidence_clarity: Rating
    speech_level: Rating


class SceneDefects(Record):
    critical_contradictions: bool
    missing_mandatory_events: bool
    incorrect_knowledge_disclosure: bool
    answer_contamination: bool
    unexplained_state_transitions: bool
    inadequate_evidence: bool


class SceneReview(Record):
    draft_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    reviewer: Text
    reviewer_kind: Literal["human", "fixture_author"] = "human"
    decision: Literal["approved", "rejected", "regenerate", "manual_correction"]
    notes: Text
    reviewed_at: AwareDatetime | None = None
    ratings: SceneRatings | None = None
    defects: SceneDefects | None = None
    evidence: dict[ID, list[int]] | None = None

    @property
    def complete(self) -> bool:
        return all(
            v is not None for v in (self.reviewed_at, self.ratings, self.defects, self.evidence)
        )

    @model_validator(mode="after")
    def approval_has_no_defects(self) -> "SceneReview":
        if self.decision == "approved" and self.defects and any(self.defects.model_dump().values()):
            raise ValueError("approval requires resolution of every recorded scene defect")
        return self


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


def text_signature(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def prior_state(plan: Plan, scene: Scene) -> State:
    scenes = plan.blueprint.scenes
    index = next(i for i, planned in enumerate(scenes) if planned.id == scene.id)
    return timeline(plan.blueprint)[scenes[index - 1].id if index else ""]


def state_packet(state: State) -> dict[str, Any]:
    return {
        "current_fact_ids": sorted(state.current.values()),
        "facts": [fact.model_dump(mode="json") for fact in state.facts.values()],
        "knowledge_by_character": {p: sorted(facts) for p, facts in state.knowledge.items()},
    }


def event_evidence(scene: Scene, draft: Draft) -> dict[str, list[int]]:
    return {
        event.id: [turn for turn, msg in enumerate(draft.messages, 1) if event.id in msg.event_ids]
        for event in scene.events
    }


def verify_review(scene: Scene, draft: Draft, review: SceneReview) -> None:
    if review.reviewer_kind != "human" or not review.complete:
        raise ValueError(
            f"{scene.id}: hosted review requires human identity, date, rubric and evidence"
        )
    assert review.evidence is not None
    if review.decision != "approved":
        if review.evidence:
            raise ValueError("only approved reviews record accepted evidence")
        return
    proposed = event_evidence(scene, draft)
    if review.evidence.keys() != proposed.keys():
        raise ValueError(f"{scene.id}: approve evidence for every planned event")
    for event in scene.events:
        turns = review.evidence[event.id]
        if (
            not turns
            or turns != sorted(set(turns))
            or any(
                turn < 1
                or turn > len(draft.messages)
                or not set(event.audience) <= set(draft.messages[turn - 1].audience)
                for turn in turns
            )
            or not any(
                turn in proposed[event.id] and draft.messages[turn - 1].speaker_id == event.actor
                for turn in turns
            )
        ):
            raise ValueError(
                f"{event.id}: evidence must include its aligned actor and reach its audience"
            )


def fact_cue(fact: Fact, terms: list[str] | None = None) -> re.Pattern[str] | None:
    if type(fact.value) is int:
        return re.compile(rf"(?<!\d){fact.value}(?!\d)")
    if isinstance(fact.value, str) and not fact.entity_ref and len(fact.value) >= 4:
        return re.compile(re.escape(fact.value))
    if terms and len(terms) >= 2 and all(len(term) >= 2 for term in terms):
        return re.compile(r"\A" + "".join(rf"(?=[\s\S]*{re.escape(term)})" for term in terms))
    return None


def flag_state_mentions(
    plan: Plan,
    scene: Scene,
    draft: Draft,
    state: State,
    evidence: dict[str, list[int]],
    quality: Quality,
) -> None:
    """Flag literal private or superseded claims for semantic review."""
    entities = {entity.id: entity for entity in plan.blueprint.entities}
    updates = {event.id: evidence[event.id][-1] for event in scene.events if evidence[event.id]}
    cues = {fact.id: cue for fact in state.facts.values() if (cue := fact_cue(fact))}
    cues.update(
        {
            event.writes.id: cue
            for planned in plan.blueprint.scenes
            for event in planned.events
            if event.writes and (cue := fact_cue(event.writes, event.evidence_terms))
        }
    )
    for turn, message in enumerate(draft.messages, 1):
        replaced_here: set[str] = set()
        for event in scene.events:
            if updates.get(event.id) != turn:
                continue
            try:
                apply_event(state, event, scene, entities)
            except ValueError as exc:
                quality.check(False, f"turn {turn}: realized event replay failed: {exc}")
            if event.replaces:
                replaced_here.add(event.replaces)
        aligned_facts = {
            event.writes.id if event.writes else event.shares
            for event in scene.events
            if turn in evidence[event.id]
        }
        for fact_id, cue in cues.items():
            if (
                fact_id not in state.facts
                and fact_id not in aligned_facts
                and cue.search(message.text)
            ):
                quality.review_flags.append(
                    f"turn {turn}: check reference to {fact_id} before its event"
                )
        for fact in state.facts.values():
            cue = cues.get(fact.id)
            if cue is None or not cue.search(message.text) or fact.id in aligned_facts:
                continue
            if state.current.get(fact.slot) != fact.id:
                if fact.id not in replaced_here:
                    quality.review_flags.append(
                        f"turn {turn}: check whether superseded fact {fact.id} is used as current"
                    )
            elif any(
                not state.knows(person, fact.id)
                for person in message.audience
                if person in state.knowledge
            ):
                quality.review_flags.append(
                    f"turn {turn}: check possible disclosure of {fact.id} to an unplanned audience"
                )


def inspect_scene(plan: Plan, scene: Scene, draft: Draft) -> Quality:
    result = Quality()
    people = set(scene.participants)
    events = {event.id: event for event in scene.events}
    evidence = event_evidence(scene, draft)
    state = prior_state(plan, scene)
    entities = {e.id: e for e in plan.blueprint.entities}
    planned_facts = state.facts | {
        event.writes.id: event.writes for event in scene.events if event.writes
    }
    labels = {event.id for s in plan.blueprint.scenes for event in s.events}
    labels.update(s.id for s in plan.blueprint.scenes)
    labels.update(entities)
    labels.update({plan.blueprint.world_id, plan.blueprint.scenario_id})
    labels.update(q.id for q in plan.blueprint.questions)
    labels.update(f.id for f in plan.blueprint.initial_facts)
    labels.update(e.writes.id for s in plan.blueprint.scenes for e in s.events if e.writes)
    result.check(len(draft.messages) == scene.target_messages, "incorrect message count")
    result.check(
        {message.speaker_id for message in draft.messages} == people,
        "every planned participant must speak",
    )
    question_texts = {text_signature(q.text) for q in plan.blueprint.questions}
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
            not any(q in text_signature(message.text) for q in question_texts if len(q) >= 8),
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
    previous_end = -1
    for event in scene.events:
        turns = evidence[event.id]
        if not turns:
            result.check(False, f"{event.id}: mandatory event missing")
            continue
        result.check(turns[0] >= previous_end, f"{event.id}: evidence is out of event order")
        result.flag(turns[0] == previous_end, f"{event.id}: verify order of events sharing a turn")
        previous_end = turns[-1]
        result.check(
            any(draft.messages[i - 1].speaker_id == event.actor for i in turns),
            f"{event.id}: expected actor missing from aligned turns",
        )
        excerpt = " ".join(draft.messages[i - 1].text for i in turns)
        missing = [term for term in event.evidence_terms if term not in excerpt]
        result.flag(
            bool(missing), f"{event.id}: verify indirect or missing evidence terms {missing}"
        )
        fact = event.writes or planned_facts.get(event.shares or "")
        if fact:
            referents = [fact.subject, fact.counterparty]
            if fact.entity_ref and isinstance(fact.value, str):
                referents.append(fact.value)
            for referent in referents:
                if referent is None or referent == event.actor:
                    continue
                entity = entities[referent]
                result.flag(
                    not any(name in excerpt for name in (entity.name, *entity.aliases)),
                    f"{event.id}: establish referent {entity.name} from eligible context",
                )
            cue = fact_cue(fact)
            if type(fact.value) is int and cue:
                result.flag(
                    not cue.search(excerpt), f"{event.id}: verify expected number {fact.value}"
                )
        if event.kind == EventKind.TRANSFER:
            result.flag(
                bool(LOAN.search(RETURN_WAIVED.sub("", excerpt))),
                f"{event.id}: loan or temporary-use language; verify permanent transfer",
            )
        if event.kind in {EventKind.TRANSFER, EventKind.RELATIONSHIP, EventKind.CORRECTION}:
            result.flag(
                bool(UNCERTAIN.search(excerpt)),
                f"{event.id}: verify actual change rather than speculation or reported speech",
            )
    repeats = Counter(re.sub(r"\W+", "", m.text.casefold()) for m in draft.messages)
    cited = {turn for turns in evidence.values() for turn in turns}
    result.flag(
        any(count >= 3 for word, count in repeats.items() if len(word) >= 3),
        "verify repeated or formulaic dialogue",
    )
    result.flag(
        len(draft.messages) >= 20
        and sum(len(m.text) >= 150 for m in draft.messages) > len(draft.messages) / 4,
        "check scene for excessive exposition",
    )
    result.flag(
        len(draft.messages) >= 20
        and any(
            sum(turn in cited for turn in range(start, start + 5)) >= 4
            for start in range(1, len(draft.messages) - 3)
        ),
        "check concentration of target events within five consecutive turns",
    )
    flag_state_mentions(plan, scene, draft, state, evidence, result)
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
