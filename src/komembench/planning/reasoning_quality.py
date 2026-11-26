"""Conservative pre-generation gates, not semantic certification of dialogue."""

import itertools
import re

from komembench.evaluation.metrics import normalize
from komembench.planning.reasoning_semantics import history_wording_issues, subject_role_issue
from komembench.planning.world import Entity, Fact, Plan, answer_at, timeline
from komembench.validation.alignment import Quality

DESIGN_VERSION = "reasoning-design-3"


def time_dimension(value: str) -> str | None:
    """Separate common opening, closing and closed-day expressions conservatively."""
    if "휴무" in value:
        return "closed_day"
    starts = bool(re.search(r"부터|이후", value))
    ends = "까지" in value
    return "range" if starts and ends else "opening" if starts else "closing" if ends else None


def comparable_facts(fact: Fact, rival: Fact, entities: dict[str, Entity]) -> bool:
    """Reject known incompatible rivals; matching here is still only a heuristic."""
    if (
        fact.predicate != rival.predicate
        or fact.subject == rival.subject
        or fact.value is None
        or rival.value is None
        or fact.entity_ref != rival.entity_ref
        or type(fact.value) is not type(rival.value)
        or entities[fact.subject].kind != entities[rival.subject].kind
        or subject_role_issue(fact, entities[fact.subject]) is not None
        or subject_role_issue(rival, entities[rival.subject]) is not None
    ):
        return False
    if fact.entity_ref:
        return (
            fact.value != rival.value
            and entities[str(fact.value)].kind == entities[str(rival.value)].kind
            and normalize(entities[str(fact.value)].name)
            != normalize(entities[str(rival.value)].name)
        )
    if isinstance(fact.value, str) and isinstance(rival.value, str):
        if "".join(normalize(fact.value).split()) == "".join(normalize(rival.value).split()):
            return False
        if fact.predicate == "open_hours" and time_dimension(fact.value) != time_dimension(
            rival.value
        ):
            return False
        if fact.predicate == "capacity" and set(re.findall(r"부스|명|좌석|대", fact.value)) != set(
            re.findall(r"부스|명|좌석|대", rival.value)
        ):
            return False
    return fact.value != rival.value


def validate_reasoning_design(plan: Plan) -> Quality:
    """Check evidence and rivals at each actual question's cutoff and perspective."""
    blueprint = plan.blueprint
    states = timeline(blueprint)
    entities = {e.id: e for e in blueprint.entities}
    positions = {s.id: i for i, s in enumerate(blueprint.scenes)}
    result = Quality()
    for spec in blueprint.questions:
        if spec.operation != "follow":
            continue
        state = states[spec.scene_id]
        if answer_at(spec, state, entities) is None:
            continue
        for issue in history_wording_issues(spec, state):
            result.check(False, f"{spec.id}: temporal wording: {issue}")
        proof: dict[str, set[str]] = {}
        evidence: dict[str, set[str]] = {}
        for scene in blueprint.scenes[: positions[spec.scene_id] + 1]:
            for event in scene.events:
                if spec.perspective is not None and spec.perspective not in event.audience:
                    continue
                fid = event.writes.id if event.writes else event.shares
                if fid is not None:
                    proof.setdefault(fid, set()).add(scene.id)
                    if event.id in spec.evidence_events:
                        evidence.setdefault(fid, set()).add(scene.id)
        result.check(len(spec.facts) >= 2, f"{spec.id}: follow requires at least two facts")
        scenes = [evidence.get(fid, set()) for fid in spec.facts]
        result.check(
            all(scenes) and all(a.isdisjoint(b) for a, b in itertools.combinations(scenes, 2)),
            f"{spec.id}: each hop needs an explicitly realized, distinct scene",
        )
        for fid in spec.facts[1:]:
            fact = state.facts[fid]
            competitors = [
                f
                for f in state.facts.values()
                if comparable_facts(fact, f, entities)
                and state.knows(spec.perspective, f.id)
                and f.id in proof
                and (not spec.current or f.id in state.current.values())
            ]
            result.check(bool(competitors), f"{spec.id}: no competing value for later hop {fid}")
        compact_question = "".join(normalize(spec.text).split())
        for fid in spec.facts:
            fact = state.facts[fid]
            if fact.value is None:
                continue
            value = entities[str(fact.value)].name if fact.entity_ref else str(fact.value)
            compact_value = "".join(normalize(value).split())
            result.check(
                not compact_value or compact_value not in compact_question,
                f"{spec.id}: question names a bridge or answer ({fid})",
            )
    return result
