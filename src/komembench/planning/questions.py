"""Derive answers and evidence eligibility from the world timeline."""

from komembench.io import digest
from komembench.models import Message, Question, QuestionCandidate
from komembench.planning.world import Plan, answer_at, timeline


def construct_questions(
    plan: Plan,
    messages: list[Message],
    cutoff_turns: dict[str, int],
    alignments: dict[str, list[str]],
    *,
    opaque_ids: bool = False,
    supplemental: dict[str, list[str]] | None = None,
) -> tuple[list[Question], list[QuestionCandidate]]:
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
    supplemental = supplemental or {}
    for spec in blueprint.questions:
        question_id = (
            f"kmb_q_{digest([blueprint.scenario_id, spec.id])[:24]}" if opaque_ids else spec.id
        )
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
            for mid in supplemental.get(question_id, []):
                if (
                    mid not in by_id
                    or by_id[mid].turn > cutoff
                    or (
                        spec.perspective is not None and spec.perspective not in by_id[mid].audience
                    )
                ):
                    raise ValueError(
                        f"{question_id}: supplemental evidence outside evaluation scope"
                    )
                evidence.append(mid)
        elif question_id in supplemental:
            raise ValueError(f"{question_id}: unanswerable questions cannot add required evidence")
        questions.append(
            Question(
                question_id=question_id,
                scenario_id=blueprint.scenario_id,
                question=spec.text,
                evaluation_turn=cutoff,
                perspective=spec.perspective,
            )
        )
        gold.append(
            QuestionCandidate(
                question_id=question_id,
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
            )
        )
    if not supplemental.keys() <= {question.question_id for question in questions}:
        raise ValueError("supplemental evidence includes an unknown question ID")
    return questions, gold
