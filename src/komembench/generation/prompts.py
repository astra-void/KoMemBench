"""Build compact requests and deterministic, mixed model assignments."""

from collections import defaultdict
from importlib.resources import files
from random import Random
from typing import Annotated, Any

from pydantic import Field

from komembench.io import canonical, digest
from komembench.models import ID, Record
from komembench.planning.world import Plan, Scene, timeline
from komembench.validation.alignment import Draft

PROMPT_VERSION = "scene-v2"
GALLERY_RETRY_PROMPT = "scene-v2-gallery-width-v1"
GALLERY_TRIAL_RETRY_PROMPT = "scene-v2-gallery-nickname-v1"
RADIO_SEARCH_RETRY_PROMPT = "scene-v2-radio-disclosure-v1"
PRODUCTION_PROMPT = "scene-v2-production-v1"
PRODUCTION_ASSESSMENT_PROMPT = "production-assessment-v1"
PRODUCTION_V02_PROMPT = "scene-v3-production-v02"
PRODUCTION_V02_ASSESSMENT_PROMPT = "production-assessment-v02"
ASSESSMENT_PROMPTS = frozenset({PRODUCTION_ASSESSMENT_PROMPT, PRODUCTION_V02_ASSESSMENT_PROMPT})
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"
CONTEXT_BYTES = 2048

# A small provider-compatible grammar. Richer local constraints are checked by Draft.
OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["messages"],
    "properties": {
        "messages": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["speaker_id", "text", "event_ids", "audience"],
                "properties": {
                    "speaker_id": {"type": "string"},
                    "text": {"type": "string"},
                    "event_ids": {"type": "array", "items": {"type": "string"}},
                    "audience": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
}


class GenerationConfig(Record):
    sonnet_fraction: Annotated[float, Field(ge=0, le=1)] = 0.4
    sonnet: ID = SONNET
    haiku: ID = HAIKU
    output_tokens_per_message: Annotated[int, Field(ge=30, le=1500)] = 150


class Request(Record):
    scenario_id: ID
    plan_hash: str
    scene_id: ID
    scene_key: str
    context_hash: str
    attempt: int
    custom_id: ID
    prompt_version: str
    prompt_hash: str
    target_messages: int
    preview_only: bool
    params: dict[str, Any]
    pilot: bool = False
    counted_input_tokens: (
        Annotated[int, Field(gt=0, exclude_if=lambda count: count is None)] | None
    ) = None

    @property
    def model(self) -> str:
        return str(self.params["model"])

    @property
    def max_tokens(self) -> int:
        return int(self.params["max_tokens"])

    @property
    def in_pilot(self) -> bool:
        return self.pilot or self.scenario_id.startswith("pilot_")

    def payload(self) -> dict[str, Any]:
        return {"custom_id": self.custom_id, "params": self.params}


def allocate(plans: list[Plan], config: GenerationConfig) -> dict[tuple[str, str], str]:
    """Select scene weights close to the target while retaining overlap when feasible."""
    scenes = [(p, s) for p in plans for s in p.blueprint.scenes]
    groups: dict[str, list[tuple[Plan, Scene]]] = defaultdict(list)
    scores = {}
    for plan, scene in scenes:
        groups[scene.complexity].append((plan, scene))
        scores[plan.blueprint.scenario_id, scene.id] = Random(
            f"{plan.seed}:{plan.fingerprint}:{scene.id}"
        ).random() + (0.7 if scene.complexity == "complex" else 0)
    target = sum(s.target_messages for _, s in scenes) * config.sonnet_fraction
    selected: set[tuple[str, str]] = set()
    for group in groups.values():
        total = sum(s.target_messages for _, s in group)
        alternates = len(group) >= 2 and 0 < config.sonnet_fraction < 1
        bias = 0.15 if group[0][1].complexity == "complex" else -0.15
        fraction = max(0.0, min(1.0, config.sonnet_fraction + bias))
        if config.sonnet_fraction in (0, 1):
            fraction = config.sonnet_fraction
        # Retain the best-ranked subset for each attainable message total.
        choices: dict[int, tuple[float, tuple[tuple[str, str], ...]]] = {0: (0.0, ())}
        for plan, scene in group:
            key = plan.blueprint.scenario_id, scene.id
            for count, (score, keys) in list(choices.items()):
                count += scene.target_messages
                candidate = score + scores[key], (*keys, key)
                if count not in choices or candidate > choices[count]:
                    choices[count] = candidate
        group_target = min(
            total, target * total / max(1, sum(s.target_messages for _, s in scenes))
        )
        if alternates:
            group_target = total * fraction
        eligible = [count for count in choices if not alternates or 0 < count < total]
        best = min(
            eligible, key=lambda count: (abs(count - group_target), -choices[count][0], count)
        )
        selected.update(choices[best][1])
    return {
        (plan.blueprint.scenario_id, scene.id): (
            config.sonnet if (plan.blueprint.scenario_id, scene.id) in selected else config.haiku
        )
        for plan, scene in scenes
    }


def recent_context(previous: Draft) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    for message in reversed(previous.messages[-6:]):
        candidate = [message.model_dump(mode="json", exclude={"event_ids"}), *turns]
        if len(canonical(candidate).encode()) > CONTEXT_BYTES:
            break
        turns = candidate
    return turns


def make_request(
    plan: Plan,
    index: int,
    model: str,
    config: GenerationConfig,
    previous: Draft | None = None,
    *,
    preview_only: bool = False,
    attempt: int = 1,
    gallery_width_retry: bool = False,
    radio_search_retry: bool = False,
    gallery_trial_retry: bool = False,
    production_feedback: list[str] | None = None,
) -> Request:
    scenes = plan.blueprint.scenes
    scene = scenes[index]
    if index and previous is None and not preview_only:
        raise ValueError(f"{scene.id}: the preceding reviewed scene is required")
    if index == 0 and previous is not None:
        raise ValueError("opening scene cannot have preceding dialogue")
    state = timeline(plan.blueprint)[scenes[index - 1].id if index else ""]
    participant_set = set(scene.participants)
    relevant_ids = {
        entity
        for event in scene.events
        for entity in [
            event.actor,
            event.writes.subject if event.writes else None,
            event.writes.value if event.writes and isinstance(event.writes.value, str) else None,
        ]
        if entity
    } | participant_set
    required_facts = {
        fid
        for event in scene.events
        for fid in [*event.requires_current, event.replaces, event.shares]
        if fid in state.facts
    }
    facts = []
    relevant_facts = (
        (fact_id, fact)
        for fact_id, fact in state.facts.items()
        if fact.subject in relevant_ids
        and (
            fact_id in state.current.values()
            or any(state.knows(p, fact_id) for p in participant_set)
        )
    )
    active_ids = set(state.current.values())
    for fact_id, fact in [
        *[(fid, state.facts[fid]) for fid in sorted(required_facts)],
        *[(fid, fact) for fid, fact in list(relevant_facts)[-24:] if fid not in required_facts],
    ]:
        facts.append(
            {
                **fact.model_dump(mode="json", exclude={"known_by"}),
                "current": fact_id in active_ids,
                "known_to": sorted(p for p in participant_set if state.knows(p, fact_id)),
            }
        )
        relevant_ids.add(fact.subject)
        if fact.entity_ref and isinstance(fact.value, str):
            relevant_ids.add(fact.value)
    context = recent_context(previous) if previous else []
    system = (
        files(__package__).joinpath(f"templates/{PROMPT_VERSION}.txt").read_text(encoding="utf-8")
    )
    version = PROMPT_VERSION
    if gallery_width_retry:
        if (
            (plan.blueprint.scenario_id, scene.id) != ("pilot_gallery", "gal_walkthrough")
            or attempt < 2
            or model not in {HAIKU, SONNET}
            or (model == SONNET and attempt < 4)
        ):
            raise ValueError("the gallery width prompt is only for the targeted recovery")
        version = GALLERY_RETRY_PROMPT
    if radio_search_retry:
        if (plan.blueprint.scenario_id, scene.id, model) != (
            "pilot_radio",
            "rad_search",
            SONNET,
        ) or attempt < 2:
            raise ValueError("the radio disclosure prompt is only for the targeted Sonnet recovery")
        version = RADIO_SEARCH_RETRY_PROMPT
    if gallery_trial_retry:
        if (plan.blueprint.scenario_id, scene.id, model) != (
            "pilot_gallery",
            "gal_trial",
            SONNET,
        ) or attempt < 2:
            raise ValueError("the gallery nickname prompt is only for the targeted Sonnet recovery")
        version = GALLERY_TRIAL_RETRY_PROMPT
    if version != PROMPT_VERSION:
        brief = files(__package__).joinpath(f"templates/{version}.txt").read_text(encoding="utf-8")
        system = f"{brief}\n\n{system}"
    if production_feedback is not None:
        version = PRODUCTION_PROMPT
        brief = files(__package__).joinpath(f"templates/{version}.txt").read_text(encoding="utf-8")
        system = f"{brief}\n\n{system}"
    scene_data: dict[str, Any] = {
        "genre": plan.blueprint.genre,
        "premise": plan.blueprint.premise,
        "entities": [
            e.model_dump(mode="json") for e in plan.blueprint.entities if e.id in relevant_ids
        ],
        "state": facts,
        "scene": scene.model_dump(mode="json"),
        "ambience": plan.ambience_by_scene.get(scene.id),
        "previous_dialogue": "(직전 대사 검토 후 주입)" if index and preview_only else context,
    }
    if production_feedback:
        scene_data["retry_feedback"] = production_feedback
    output_config: dict[str, Any] = {
        "effort": "low",
        "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
    }
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": 512 + config.output_tokens_per_message * scene.target_messages,
        "system": system,
        "messages": [{"role": "user", "content": canonical(scene_data)}],
        "output_config": output_config,
    }
    if model in {SONNET, HAIKU}:
        params["inference_geo"] = "global"
        params["thinking"] = {"type": "between_tools" if model == SONNET else "disabled"}
    key = digest([plan.blueprint.world_id, plan.blueprint.scenario_id, scene.id])
    context_hash = digest(previous.model_dump(mode="json")) if previous else digest(None)
    prompt_hash = digest([version, system, OUTPUT_SCHEMA])
    return Request(
        scenario_id=plan.blueprint.scenario_id,
        plan_hash=plan.fingerprint,
        scene_id=scene.id,
        scene_key=key,
        context_hash=context_hash,
        attempt=attempt,
        custom_id=f"kmb_{digest([key, attempt, plan.fingerprint, params])[:50]}",
        prompt_version=version,
        prompt_hash=prompt_hash,
        target_messages=scene.target_messages,
        preview_only=preview_only,
        params=params,
    )
