"""Explicit authoring edits and temporal queries over the complete permitted world.

These are AI design diagnostics. They cannot certify Korean dialogue or Gold.
"""

import re
from collections import defaultdict
from typing import Any, Self

from pydantic import Field, model_validator

from komembench.io import digest
from komembench.models import ID, AnswerValue, Record, Text
from komembench.planning.world import Entity, Fact, Plan, QuestionSpec, State, answer_at, timeline

SEMANTIC_DESIGN_VERSION = "reasoning-semantics-1"


def location_domain(entity: Entity) -> str:
    """Narrow surface categories; an unknown label must remain a review limitation."""
    name = entity.name
    if re.search(r"폴더|공유드라이브|저장소|디렉터리", name):
        return "digital"
    if re.search(r"트렁크|적재함", name):
        return "vehicle_storage"
    if re.search(r"사물함|책장|서랍|시약장|셀프스토리지|냉동고|수납함", name):
        return "storage"
    if re.search(r"회의실|사무실|작은방|작업방|안방|거실|다락|기기실|행정실|세미나실", name):
        return "room"
    if re.search(r"카페|책방|시장|가게|센터|도서관|숙소|댁", name):
        return "venue"
    return "unknown"


def subject_role_issue(fact: Fact, entity: Entity) -> str | None:
    if entity.kind == "location":
        domain = location_domain(entity)
        supported = {
            "editor": {"digital"},
            "trunk_note": {"vehicle_storage"},
            "room_user": {"room"},
            "opening_time": {"room", "venue"},
            "parking": {"room", "venue"},
        }
        if (
            domain != "unknown"
            and fact.predicate in supported
            and domain not in supported[fact.predicate]
        ):
            return "incompatible_location_role"
    if entity.kind == "person":
        if fact.predicate == "company_area" and "은퇴" in entity.profile:
            return "retired_profile_current_company"
        if (
            fact.predicate == "major"
            and isinstance(fact.value, str)
            and re.search(r"석사|박사|교수", entity.profile)
            and re.search(r"\d+학년", fact.value)
            and not re.search(r"석사|박사", fact.value)
        ):
            return "graduate_profile_undergraduate_grade"
    return None


class RivalEdit(Record):
    subject_id: ID | None = None
    new_subject: Entity | None = None
    value: AnswerValue | None = None
    rationale: Text

    @model_validator(mode="after")
    def one_subject(self) -> Self:
        if (self.subject_id is None) == (self.new_subject is None):
            raise ValueError("a rival edit needs exactly one existing or new subject")
        return self


class ReasoningEdits(Record):
    source_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    rivals: dict[ID, RivalEdit] = Field(default_factory=dict)
    questions: dict[ID, Text] = Field(default_factory=dict)
    rationale: Text
    human_certified: bool = False

    @model_validator(mode="after")
    def no_certification(self) -> Self:
        if self.human_certified:
            raise ValueError("authoring edits cannot certify a design or Gold")
        return self


def slot_history(state: State, fact: Fact) -> list[Fact]:
    # State preserves the original insertion order, including initial versions.
    return [f for f in state.facts.values() if f.slot == fact.slot]


def history_wording_issues(spec: QuestionSpec, state: State) -> list[str]:
    if spec.operation != "follow" or spec.current:
        return []
    first = state.facts[spec.facts[0]]
    versions = slot_history(state, first)
    rank = next(i for i, f in enumerate(versions, 1) if f.id == first.id)
    first_wording = bool(re.search(r"맨\s*처음|처음\s*(?:가졌|갖고|맡)|원래", spec.text))
    issues = []
    if rank > 1 and first_wording:
        issues.append("first_wording_points_to_later_version")
    ordinal = bool(re.search(r"(?:첫|두|세|네|\d+)\s*번째", spec.text))
    if len(versions) > 2 and re.search(r"바뀌기\s*전|넘어가기\s*전", spec.text) and not ordinal:
        issues.append("ambiguous_change_with_multiple_versions")
    explicit = re.search(r"(첫|두|세|네|\d+)\s*번째.{0,60}?변경\s*(직후|이후|전|후)", spec.text)
    if explicit:
        number = {"첫": 1, "두": 2, "세": 3, "네": 4}.get(explicit[1])
        if number is None:
            number = int(explicit[1])
        expected = number if explicit[2] == "전" else number + 1
        if expected != rank:
            issues.append("ordinal_wording_points_to_different_version")
    return issues


def temporal_query(spec: QuestionSpec, state: State) -> dict[str, Any]:
    """Query metadata chooses current or ordinal versions without naming gold facts."""
    policies = []
    for fid in spec.facts:
        fact = state.facts[fid]
        versions = slot_history(state, fact)
        policies.append(
            {"mode": "current"}
            if state.current.get(fact.slot) == fid
            else {
                "mode": "ordinal",
                "version": next(i for i, f in enumerate(versions, 1) if f.id == fid),
            }
        )
    return {
        "anchor": state.facts[spec.facts[0]].subject,
        "relations": [state.facts[fid].predicate for fid in spec.facts],
        "version_policies": policies,
    }


def permitted_world_rows(state: State, perspective: str | None) -> list[dict[str, Any]]:
    """All known facts, with stable version ranks and current-state markers."""
    ranks: dict[tuple[str, str, str | None], int] = defaultdict(int)
    rows = []
    for fact in state.facts.values():
        ranks[fact.slot] += 1
        if state.knows(perspective, fact.id):
            rows.append(
                {
                    "fact": fact.model_dump(mode="json", exclude={"known_by"}),
                    "version": ranks[fact.slot],
                    "current": state.current.get(fact.slot) == fact.id,
                }
            )
    return rows


def relation_family(predicate: str) -> str:
    """Collapse the two known physical-sign labels; keep other meanings separate."""
    return "place_marker" if predicate in {"marker", "recovery_marker"} else predicate


def solve_world_query(
    query: dict[str, Any], rows: list[dict[str, Any]], entities: dict[str, Entity]
) -> list[AnswerValue]:
    subjects = {query["anchor"]}
    for index, (relation, policy) in enumerate(
        zip(query["relations"], query["version_policies"], strict=True)
    ):
        matching = [
            row["fact"]
            for row in rows
            if row["fact"]["subject"] in subjects
            and relation_family(row["fact"]["predicate"]) == relation_family(relation)
            and (
                row["current"]
                if policy["mode"] == "current"
                else row["version"] == policy["version"]
            )
        ]
        if index == len(query["relations"]) - 1:
            values = {
                digest(value): value
                for fact in matching
                if fact["value"] is not None
                for value in [entities[fact["value"]].name if fact["entity_ref"] else fact["value"]]
            }
            return [values[key] for key in sorted(values)]
        subjects = {
            fact["value"] for fact in matching if fact["entity_ref"] and fact["value"] is not None
        }
    return []


def full_world_controls(
    plan: Plan, spec: QuestionSpec, competitor_ids: dict[str, str]
) -> list[dict[str, Any]]:
    """Check the whole accessible symbolic world, including historical versions.

    Current markers and version ranks describe the planned world, not an inference
    from missing dialogue. Natural-dialogue answerability is always left unlabelled.
    """
    state = timeline(plan.blueprint)[spec.scene_id]
    issues = history_wording_issues(spec, state)
    if issues:
        raise ValueError(f"{spec.id}: temporal wording requires review: {issues}")
    entities = {e.id: e for e in plan.blueprint.entities}
    rows = permitted_world_rows(state, spec.perspective)
    query = temporal_query(spec, state)
    expected = answer_at(spec, state, entities)
    if expected is None:
        raise ValueError("full-world controls require an answerable chain")
    conditions: list[tuple[str, list[dict[str, Any]], list[AnswerValue] | None]] = [
        ("full_permitted_world", rows, [expected])
    ]
    for fid in spec.facts:
        conditions.append(
            (f"remove_hop:{fid}", [row for row in rows if row["fact"]["id"] != fid], None)
        )
        fact = state.facts[fid]
        conditions.append(
            (
                f"remove_semantic_hop:{fid}",
                [
                    row
                    for row in rows
                    if not (
                        row["fact"]["subject"] == fact.subject
                        and relation_family(row["fact"]["predicate"])
                        == relation_family(fact.predicate)
                    )
                ],
                [],
            )
        )
    rival = state.facts[competitor_ids[spec.facts[-1]]]
    changed = [
        {**row, "fact": {**row["fact"], "value": rival.subject}}
        if row["fact"]["id"] == spec.facts[-2]
        else row
        for row in rows
    ]
    rival_value = entities[str(rival.value)].name if rival.entity_ref else rival.value
    if rival_value is None or rival_value == expected:
        raise ValueError("bridge intervention must select a different known answer")
    conditions.append(("swap_last_bridge", changed, [rival_value]))
    result = []
    for condition, facts, expected_values in conditions:
        actual = solve_world_query(query, facts, entities)
        if expected_values is not None and actual != expected_values:
            raise ValueError(f"{spec.id}: {condition} expected {expected_values!r}, got {actual!r}")
        payload = {"query": query, "facts": facts}
        result.append(
            {
                "question_id": spec.id,
                "condition": condition,
                "input": payload,
                "input_sha256": digest(payload),
                "expected_world_values": expected_values,
                "actual_world_values": actual,
                "passed": actual == expected_values if expected_values is not None else None,
                "diagnostic": (
                    "alternate_path_survives"
                    if actual == [expected]
                    else "answer_path_removed"
                    if not actual
                    else "changed_answer_review"
                )
                if expected_values is None
                else None,
                "scope": "all_permitted_planned_facts",
                "natural_dialogue_answerability": None,
                "human_certified": False,
            }
        )
    return result
