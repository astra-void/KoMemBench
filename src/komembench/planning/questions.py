"""Derive answers and evidence eligibility from the world timeline."""

from komembench.models import Gold, Message, Question
from komembench.planning.world import Plan, answer_at, timeline


def construct_questions(
    plan: Plan,
    messages: list[Message],
    cutoff_turns: dict[str, int],
    alignments: dict[str, list[str]],
) -> tuple[list[Question], list[Gold]]:
    blueprint = plan.blueprint
    states = timeline(blueprint)
    entities = {e.id: e for e in blueprint.entities}
    event_facts = {
        event.id: event.writes.id if event.writes else event.shares
        for scene in blueprint.scenes
        for event in scene.events
    }
    by_id = {message.id: message for message in messages}
    questions = []
    gold = []
    for spec in blueprint.questions:
        state = states[spec.scene_id]
        cutoff = cutoff_turns[spec.scene_id]
        accessible = sorted(fid for fid in state.facts if state.knows(spec.perspective, fid))
        answer = answer_at(spec, state, entities)
        answerable = answer is not None
        evidence: list[str] = []
        if answerable:
            covered = set()
            for event_id in spec.evidence_events:
                ids = alignments[event_id]
                if not ids or any(
                    by_id[mid].turn > cutoff
                    or (
                        spec.perspective is not None and spec.perspective not in by_id[mid].audience
                    )
                    for mid in ids
                ):
                    raise ValueError(f"{spec.id}: evidence outside evaluation scope")
                covered.add(event_facts[event_id])
                evidence.extend(ids)
            if not set(spec.facts) <= covered:
                raise ValueError(
                    f"{spec.id}: evidence does not cover the structured reasoning facts"
                )
        questions.append(
            Question(
                question_id=spec.id,
                scenario_id=blueprint.scenario_id,
                question=spec.text,
                evaluation_turn=cutoff,
                perspective=spec.perspective,
            )
        )
        gold.append(
            Gold(
                question_id=spec.id,
                answer_type=spec.answer_type,
                canonical_answer=answer,
                variants=spec.variants if answerable else [],
                category=spec.category,
                difficulty=spec.difficulty,
                reasoning_depth=len(spec.facts) if answerable else 0,
                answerable=answerable,
                required_evidence_ids=sorted(set(evidence), key=lambda mid: by_id[mid].turn),
                accessible_fact_ids=accessible,
                supporting_fact_ids=spec.facts,
                evidence_sufficiency="verified" if answerable else "not_applicable",
                review_status="approved",
            )
        )
    return questions, gold
