"""Empirical validity checks for multi-fact and multi-hop questions.

The planner records ``reasoning_depth`` as the number of structured facts behind a
question. That is a *declared* depth. It does not show that a solver must combine
evidence from several turns: a later turn can restate the whole chain, the question
wording can name the bridge entity, or the final relation can be unique in the world.

This module derives an *empirical depth upper bound* from deterministic evidence:

* the world model (when the private plan is supplied): whether each hop after the
  first has a competing fact with the same predicate, which is the only reason the
  earlier hop is needed to disambiguate;
* the realized dialogue: whether one permitted turn names both the chain's anchor and
  the answer, whether the question names a bridge entity or the answer, and whether a
  question-only BM25 retriever ranks an answer-bearing turn above every turn that
  carries a competing answer;
* the evidence set: minimal sufficient subsets, leave-one-evidence-out (LOEO) results
  with alternate permitted turns, and the turn distance between hops.

Every check is lexical or structural, so findings are evidence for review rather than
proof. A shortcut that is found lowers the bound; the absence of a found shortcut does
not prove the declared depth. Removing one evidence turn never counts as proof that the
question becomes unanswerable when another permitted turn carries the same information.
No annotation is modified.
"""

import itertools
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from komembench.evaluation.metrics import normalize
from komembench.evaluation.retrieval import BM25
from komembench.identifiers import release_id, release_identifiers
from komembench.io import digest
from komembench.models import AnswerValue, Conversation, Message, Question, QuestionCandidate
from komembench.planning.world import (
    Blueprint,
    Entity,
    Fact,
    Plan,
    QuestionSpec,
    State,
    answer_at,
    timeline,
)
from komembench.validation.dataset import Dataset

AUDIT_VERSION = "reasoning-audit-2"
DEFAULT_TOP_K = 10
DEFAULT_MIN_HOP_GAP = 2
MAX_SUBSET_SEARCH = 14
INVALID = "invalid"
REVIEW = "review"
INFO = "info"


def audit_input_digest(data: Dataset, annotations: list[QuestionCandidate]) -> str:
    return digest(
        {
            "conversations": [c.model_dump(mode="json") for c in data.conversations],
            "questions": [q.model_dump(mode="json") for q in data.questions],
            "references": [
                g.model_dump(mode="json", exclude={"review_status", "evidence_sufficiency"})
                for g in annotations
            ],
        }
    )


def compact(text: str) -> str:
    return "".join(normalize(text).split())


def answer_terms(value: AnswerValue | None) -> list[str]:
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    return [term for term in (compact(str(item)) for item in items) if term]


def mentions(text: str, terms: Iterable[str]) -> bool:
    surface = compact(text)
    for term in terms:
        if not term:
            continue
        if term.isdigit():
            if re.search(rf"(?<!\d){term}(?!\d)", surface):
                return True
        elif len(term) >= 2 and term in surface:
            return True
    return False


@dataclass
class Hop:
    fact_id: str
    predicate: str
    subject_terms: list[str]
    value_terms: list[str]
    message_ids: list[str] = field(default_factory=list)
    aligned: bool = True
    competitors: list[str] = field(default_factory=list)
    competitor_terms: list[str] = field(default_factory=list)
    competitor_message_ids: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class WorldContext:
    plan: Plan
    states: dict[str, State]
    entities: dict[str, Entity]
    facts: dict[str, Fact]
    replaced: dict[str, str]
    event_fact: dict[str, str]
    alignment: dict[str, list[str]]
    specs: dict[str, QuestionSpec]


def world_context(
    plan: Plan, alignment: dict[str, list[str]] | None, *, released: bool = False
) -> WorldContext:
    blueprint = plan.blueprint
    if released:
        blueprint = Blueprint.model_validate(release_identifiers(blueprint.model_dump(mode="json")))
        alignment = release_identifiers(alignment or {})
    facts = {fact.id: fact for fact in blueprint.initial_facts}
    replaced: dict[str, str] = {}
    event_fact: dict[str, str] = {}
    for scene in blueprint.scenes:
        for event in scene.events:
            if event.writes is not None:
                facts[event.writes.id] = event.writes
                event_fact[event.id] = event.writes.id
                if event.replaces is not None:
                    replaced[event.writes.id] = event.replaces
            elif event.shares is not None:
                event_fact[event.id] = event.shares
    specs: dict[str, QuestionSpec] = {}
    for original, spec in zip(plan.blueprint.questions, blueprint.questions, strict=True):
        specs[spec.id] = spec
        # Opaque question IDs were hashed *before* the release stripped prefixes.
        specs[f"kmb_q_{digest([plan.blueprint.scenario_id, original.id])[:24]}"] = spec
    return WorldContext(
        plan=plan,
        states=timeline(blueprint),
        entities={entity.id: entity for entity in blueprint.entities},
        facts=facts,
        replaced=replaced,
        event_fact=event_fact,
        alignment=alignment or {},
        specs=specs,
    )


def entity_terms(world: WorldContext, entity_id: str) -> list[str]:
    entity = world.entities.get(entity_id)
    if entity is None:
        return [compact(entity_id)]
    return [term for term in (compact(n) for n in [entity.name, *entity.aliases]) if term]


def value_terms(world: WorldContext, fact: Fact) -> list[str]:
    if fact.value is None:
        return []
    if fact.entity_ref and isinstance(fact.value, str):
        return entity_terms(world, fact.value)
    return answer_terms(fact.value)


def value_display(world: WorldContext, fact: Fact) -> AnswerValue | None:
    if fact.entity_ref and isinstance(fact.value, str) and fact.value in world.entities:
        return world.entities[fact.value].name
    return fact.value


def hops_for(
    world: WorldContext,
    spec: QuestionSpec,
    required: list[str],
    messages: dict[str, Message],
    visible_ids: set[str] | None = None,
) -> list[Hop]:
    state = world.states[spec.scene_id]
    hops = []
    claimed: set[str] = set()
    visible_ids = set(messages) if visible_ids is None else visible_ids
    # Walk from the last hop: a turn naming the bridge and the answer belongs to the later
    # hop, so an earlier hop only falls back to it when no other required turn fits.
    for fact_id in reversed(spec.facts):
        fact = world.facts[fact_id]
        competitors = [
            other.id
            for other in state.facts.values()
            if other.predicate == fact.predicate
            and other.subject != fact.subject
            and other.value is not None
            and other.value != fact.value
            and state.knows(spec.perspective, other.id)
            and (not spec.current or other.id in state.current.values())
        ]
        aligned = [
            mid
            for event_id in spec.evidence_events
            if world.event_fact.get(event_id) == fact_id
            for mid in world.alignment.get(event_id, [])
            if mid in required
        ]
        terms = value_terms(world, fact)
        subject = entity_terms(world, fact.subject)
        from_alignment = bool(aligned)
        if not aligned:
            # Without an event alignment, prefer turns naming both sides of the fact.
            # Order: unclaimed turns naming the value, then unclaimed turns naming the
            # subject (the value may be a pronoun such as "네 거"), then claimed turns.
            named = [mid for mid in required if mentions(messages[mid].text, terms)]
            unclaimed = [mid for mid in named if mid not in claimed]
            by_subject = [
                mid
                for mid in required
                if mid not in claimed and mentions(messages[mid].text, subject)
            ]
            pool = unclaimed or by_subject or named
            both = [mid for mid in pool if mentions(messages[mid].text, subject)]
            aligned = both or pool
        claimed.update(aligned)
        realized_competitors = {}
        for cid in competitors:
            competing_fact = world.facts[cid]
            mapped = {
                mid
                for event, mapped_ids in world.alignment.items()
                if world.event_fact.get(event) == cid
                for mid in mapped_ids
                if mid in visible_ids
            }
            if not mapped:
                mapped = {
                    mid
                    for mid in visible_ids
                    if mentions(messages[mid].text, entity_terms(world, competing_fact.subject))
                    and mentions(messages[mid].text, value_terms(world, competing_fact))
                }
            realized_competitors[cid] = sorted(mapped, key=lambda mid: messages[mid].turn)
        hops.append(
            Hop(
                fact_id=fact_id,
                predicate=fact.predicate,
                subject_terms=subject,
                value_terms=terms,
                message_ids=sorted(set(aligned), key=lambda mid: messages[mid].turn),
                aligned=from_alignment,
                competitors=sorted(competitors),
                competitor_terms=sorted(
                    {t for cid in competitors for t in value_terms(world, state.facts[cid])}
                ),
                competitor_message_ids=realized_competitors,
            )
        )
    return hops[::-1]


def hop_requirements(hop: Hop, messages: dict[str, Message]) -> list[list[str]]:
    """Term groups that the realized evidence for a hop jointly expresses."""
    texts = [messages[mid].text for mid in hop.message_ids]
    groups = []
    for terms in (hop.value_terms, hop.subject_terms):
        if any(mentions(text, terms) for text in texts):
            groups.append(terms)
    return groups


def covers(hop: Hop, chosen: set[str], messages: dict[str, Message]) -> bool:
    picked = [mid for mid in hop.message_ids if mid in chosen]
    if not picked:
        return False
    groups = hop_requirements(hop, messages)
    if not groups:
        # Fully paraphrased realization: keep every aligned turn rather than guess.
        return set(hop.message_ids) <= chosen
    text = " ".join(messages[mid].text for mid in picked)
    return all(mentions(text, terms) for terms in groups)


def minimal_sets(
    hops: list[Hop], required: list[str], messages: dict[str, Message]
) -> list[list[str]] | None:
    if len(required) > MAX_SUBSET_SEARCH:
        return None
    found: list[set[str]] = []
    for size in range(1, len(required) + 1):
        for subset in itertools.combinations(required, size):
            chosen = set(subset)
            if any(previous <= chosen for previous in found):
                continue
            if all(covers(hop, chosen, messages) for hop in hops):
                found.append(chosen)
    return [sorted(s, key=lambda mid: messages[mid].turn) for s in found]


def alternates(hop: Hop, view: list[Message], excluded: set[str]) -> list[str]:
    """Permitted turns outside the hop that name both its subject and its value."""
    return [
        m.id
        for m in view
        if m.id not in excluded
        and m.id not in hop.message_ids
        and mentions(m.text, hop.value_terms)
        and mentions(m.text, hop.subject_terms)
    ]


def leave_one_out(
    hops: list[Hop],
    required: list[str],
    view: list[Message],
    messages: dict[str, Message],
) -> list[dict[str, Any]]:
    rows = []
    for removed in required:
        remaining = set(required) - {removed}
        uncovered = [hop for hop in hops if not covers(hop, remaining, messages)]
        paths = {hop.fact_id: alternates(hop, view, {removed}) for hop in uncovered}
        if not uncovered:
            status = "redundant_within_required"
        elif all(paths.values()):
            status = "alternate_path_found"
        else:
            status = "necessary_lexically"
        rows.append(
            {
                "removed_id": removed,
                "status": status,
                "uncovered_fact_ids": [hop.fact_id for hop in uncovered],
                "alternate_message_ids": {k: v for k, v in paths.items() if v},
            }
        )
    return rows


def world_depth_bound(hops: list[Hop]) -> int:
    """1 + the trailing hops whose predicate has a competing fact in the world."""
    depth = 1
    for hop in reversed(hops[1:]):
        if not hop.competitors:
            break
        depth += 1
    return depth


def flag(flags: list[dict[str, Any]], code: str, severity: str, detail: str, **extra: Any) -> None:
    flags.append({"code": code, "severity": severity, "detail": detail, **extra})


def retrieval_ranks(
    question: Question,
    view: list[Message],
    names: dict[str, str],
    answer: list[str],
    competing: list[str],
) -> dict[str, Any]:
    index = BM25()
    for message in view:
        index.add(message.id, f"{names.get(message.speaker_id, '')} {message.text}")
    by_id = {m.id: m for m in view}
    ranking = [mid for mid, _ in index.search(question.question)]
    answer_ranks = [i for i, mid in enumerate(ranking, 1) if mentions(by_id[mid].text, answer)]
    competitor_ranks = [
        i
        for i, mid in enumerate(ranking, 1)
        if competing
        and mentions(by_id[mid].text, competing)
        and not mentions(by_id[mid].text, answer)
    ]
    return {
        "view_size": len(view),
        "best_answer_rank": answer_ranks[0] if answer_ranks else None,
        "best_answer_message_id": ranking[answer_ranks[0] - 1] if answer_ranks else None,
        "best_competitor_rank": competitor_ranks[0] if competitor_ranks else None,
        "answer_bearing_messages": sum(mentions(m.text, answer) for m in view),
    }


def audit_question(
    question: Question,
    gold: QuestionCandidate,
    conversation: Conversation,
    world: WorldContext | None,
    *,
    top_k: int = DEFAULT_TOP_K,
    min_hop_gap: int = DEFAULT_MIN_HOP_GAP,
) -> dict[str, Any]:
    messages = {m.id: m for m in conversation.messages}
    names = {s.id: s.name for s in conversation.speakers}
    view = [
        m
        for m in conversation.messages
        if m.turn <= question.evaluation_turn
        and (question.perspective is None or question.perspective in m.audience)
    ]
    required = sorted(
        [mid for mid in gold.required_evidence_ids if mid in messages],
        key=lambda mid: messages[mid].turn,
    )
    spec = world.specs.get(question.question_id) if world else None
    flags: list[dict[str, Any]] = []
    planned_spec = spec
    claims_multiple = gold.reasoning_depth >= 2
    if spec is not None and world is not None and gold.supporting_fact_ids:
        state = world.states[spec.scene_id]
        if set(gold.supporting_fact_ids) != set(spec.facts) and all(
            fid in state.facts for fid in gold.supporting_fact_ids
        ):
            spec = spec.model_copy(
                update={
                    "facts": gold.supporting_fact_ids,
                    "operation": "value" if len(gold.supporting_fact_ids) == 1 else spec.operation,
                }
            )
    record: dict[str, Any] = {
        "question_id": question.question_id,
        "scenario_id": question.scenario_id,
        "category": gold.category.value,
        "answerable": gold.answerable,
        "declared_depth": gold.reasoning_depth,
        "operation": spec.operation if spec else None,
        "world_tier": spec is not None,
        "spec_basis": "reviewed_supporting_facts" if spec is not planned_spec else "plan",
        "planned_fact_ids": planned_spec.facts if planned_spec else [],
        "required_evidence_ids": required,
        "evidence_turns": [messages[mid].turn for mid in required],
    }
    if gold.category.value == "multi_hop" and gold.reasoning_depth < 2:
        flag(
            flags,
            "category_depth_mismatch",
            REVIEW,
            "The multi_hop category is still present after declared depth was lowered below two.",
        )
    if not gold.answerable:
        if spec is not None and world is not None:
            state = world.states[spec.scene_id]
            hidden = [
                (fid, value_terms(world, state.facts[fid]))
                for fid in spec.facts
                if fid in state.facts and not state.knows(spec.perspective, fid)
            ]
            visible = [
                {"fact_id": fid, "message_ids": [m.id for m in view if mentions(m.text, terms)]}
                for fid, terms in hidden
                if terms
            ]
            visible = [row for row in visible if row["message_ids"]]
            if visible:
                flag(
                    flags,
                    "unknown_value_visible",
                    REVIEW,
                    "A value the question treats as unknown appears in the permitted view.",
                    facts=visible,
                )
        record.update(flags=flags, verdict=verdict(flags), empirical_depth_upper_bound=0)
        return record
    terms = answer_terms(gold.canonical_answer) + [
        t for v in gold.variants for t in answer_terms(v)
    ]
    if mentions(question.question, terms):
        # A bare number in the question ("3주 동안") is weak evidence of a leak.
        numeric = gold.answer_type.value == "integer"
        flag(
            flags,
            "answer_in_question",
            REVIEW if numeric else INVALID,
            "The question text contains an accepted answer.",
        )
    hops = hops_for(world, spec, required, messages, {m.id for m in view}) if world and spec else []
    competing = sorted({t for hop in hops[-1:] for t in hop.competitor_terms})
    retrieval = retrieval_ranks(question, view, names, terms, competing)
    record["retrieval"] = retrieval
    structural = len(spec.facts) if spec and spec.operation == "follow" else 1
    if spec is None:
        structural = gold.reasoning_depth
    bound = structural
    if spec is not None and spec.operation in {"set", "count"} and gold.reasoning_depth > 1:
        flag(
            flags,
            "declared_depth_counts_aggregated_facts",
            REVIEW,
            "Declared depth counts aggregated facts. Aggregation width is not chained depth.",
            aggregation_width=len(spec.facts),
        )
    if world is not None and spec is not None:
        state = world.states[spec.scene_id]
        planned = answer_at(spec, state, world.entities)
        record["plan_answer_matches_gold"] = planned is not None and (
            answer_terms(planned) == answer_terms(gold.canonical_answer)
        )
        if not record["plan_answer_matches_gold"]:
            flag(
                flags,
                "plan_answer_mismatch",
                INFO,
                "The question or answer was revised after planning; world checks use the plan.",
            )
        if spec.current and spec.operation == "value" and record["plan_answer_matches_gold"]:
            previous = []
            current = spec.facts[0]
            while current in world.replaced:
                current = world.replaced[current]
                shown = value_display(world, world.facts[current])
                if shown is not None and shown not in previous:
                    previous.append(shown)
            record["superseded_answers"] = previous
    if hops and spec is not None and spec.operation == "follow":
        world_bound = world_depth_bound(hops)
        record["hops"] = [
            {
                "fact_id": hop.fact_id,
                "predicate": hop.predicate,
                "message_ids": hop.message_ids,
                "competing_fact_ids": hop.competitors,
                "competing_evidence_ids": hop.competitor_message_ids,
            }
            for hop in hops
        ]
        record["world_depth_bound"] = world_bound
        unverified_competitors = [
            cid for hop in hops[1:] for cid, mids in hop.competitor_message_ids.items() if not mids
        ]
        if unverified_competitors:
            flag(
                flags,
                "competitor_realization_unverified",
                REVIEW if claims_multiple else INFO,
                "Planned competing values need confirmation in permitted realized dialogue.",
                fact_ids=unverified_competitors,
            )
        if world_bound < structural:
            flag(
                flags,
                "final_relation_unambiguous",
                (INVALID if world_bound < 2 else REVIEW) if claims_multiple else INFO,
                "No competing fact shares the later hop's predicate, so the earlier hop is "
                "not needed to identify the answer.",
                world_depth_bound=world_bound,
            )
            bound = min(bound, world_bound)
        for index, hop in enumerate(hops[:-1]):
            if mentions(question.question, hop.value_terms):
                flag(
                    flags,
                    "bridge_in_question",
                    INVALID if claims_multiple else INFO,
                    "The question names an intermediate entity, so earlier hops are bypassed.",
                    fact_id=hop.fact_id,
                )
                bound = min(bound, structural - (index + 1))
        anchor = hops[0].subject_terms
        last_required = max((messages[mid].turn for mid in required), default=0)
        composite = [m for m in view if mentions(m.text, terms) and mentions(m.text, anchor)]
        if composite:
            later = [m.id for m in composite if m.turn > last_required]
            flag(
                flags,
                "later_consolidation" if later else "composite_evidence_message",
                INVALID if claims_multiple else INFO,
                "One permitted turn names both the chain anchor and the answer.",
                message_ids=[m.id for m in composite],
            )
            bound = 1
        shared = [mid for mid in required if sum(mid in hop.message_ids for hop in hops) > 1]
        inferred = not all(hop.aligned for hop in hops)
        record["hop_assignment"] = "lexical_fallback" if inferred else "event_alignment"
        if shared:
            flag(
                flags,
                "hops_share_message",
                (REVIEW if inferred else INVALID) if claims_multiple else INFO,
                "One evidence turn realizes more than one hop.",
                message_ids=shared,
            )
        gaps = [
            abs(messages[later.message_ids[0]].turn - messages[earlier.message_ids[-1]].turn)
            for earlier, later in itertools.pairwise(hops)
            if earlier.message_ids and later.message_ids
        ]
        record["hop_turn_gaps"] = gaps
        if any(gap < min_hop_gap for gap in gaps):
            flag(
                flags,
                "hops_not_distinct_turns",
                REVIEW if claims_multiple else INFO,
                f"Consecutive hops are realized less than {min_hop_gap} turns apart.",
                gaps=gaps,
            )
        sets = minimal_sets(hops, required, messages)
        record["minimal_sufficient_sets"] = sets
        if sets:
            smallest = min(len(s) for s in sets)
            # Lexically inferred hop membership cannot prove a collapse on its own.
            bound = min(bound, smallest if not inferred else max(smallest, 2))
            used = {mid for s in sets for mid in s}
            redundant = [mid for mid in required if mid not in used]
            if redundant:
                flag(
                    flags,
                    "redundant_required_evidence",
                    REVIEW,
                    "These required turns are in no minimal sufficient evidence set.",
                    message_ids=redundant,
                )
        loeo = leave_one_out(hops, required, view, messages)
        record["leave_one_out"] = loeo
        paths = [row for row in loeo if row["status"] == "alternate_path_found"]
        if paths:
            flag(
                flags,
                "alternate_evidence_path",
                REVIEW,
                "Other permitted turns restate a hop; citing them is valid evidence too.",
                removed_ids=[row["removed_id"] for row in paths],
            )
        best, rival = retrieval["best_answer_rank"], retrieval["best_competitor_rank"]
        if best is not None and best <= top_k and (rival is None or best < rival):
            flag(
                flags,
                "question_only_retrieval_shortcut",
                (INVALID if not competing else REVIEW) if claims_multiple else INFO,
                f"A question-only BM25 retriever ranks an answer-bearing turn at {best} "
                "ahead of every turn with a competing answer.",
                rank=best,
                competitor_rank=rival,
                message_id=retrieval["best_answer_message_id"],
            )
            if not competing:
                bound = 1
    elif gold.reasoning_depth > 1:
        if len(required) < gold.reasoning_depth:
            flag(
                flags,
                "fewer_evidence_turns_than_depth",
                INVALID,
                "Declared depth exceeds the number of distinct evidence turns.",
            )
            bound = min(bound, max(len(required), 1))
        best = retrieval["best_answer_rank"]
        if best is not None and best <= top_k:
            flag(
                flags,
                "question_only_retrieval_shortcut",
                REVIEW,
                f"A question-only BM25 retriever ranks an answer-bearing turn at {best}. "
                "Without the world plan, competing answers cannot be checked.",
                rank=best,
                message_id=retrieval["best_answer_message_id"],
            )
        last_required = max((messages[mid].turn for mid in required), default=0)
        later = [
            m.id
            for m in view
            if m.turn > last_required and m.id not in required and mentions(m.text, terms)
        ]
        if later:
            flag(
                flags,
                "answer_restated_after_evidence",
                REVIEW,
                "The answer is restated after the required evidence; check for consolidation.",
                message_ids=later,
            )
    record["empirical_depth_upper_bound"] = max(1, bound)
    record["flags"] = flags
    record["verdict"] = verdict(flags)
    if gold.reasoning_depth >= 2 and record["empirical_depth_upper_bound"] < 2:
        record["verdict"] = "invalid_multi_hop"
    record["action"] = {
        "invalid_multi_hop": "regenerate_or_human_review",
        "invalid": "human_review_required",
        "review": "human_review_recommended",
        "pass": "none",
    }[record["verdict"]]
    return record


def verdict(flags: list[dict[str, Any]]) -> str:
    severities = {f["severity"] for f in flags}
    if INVALID in severities:
        return "invalid"
    if REVIEW in severities:
        return "review"
    return "pass"


def audit_reasoning(
    data: Dataset,
    annotations: list[QuestionCandidate],
    *,
    plans: list[Plan] | None = None,
    alignment: dict[str, dict[str, list[str]]] | None = None,
    top_k: int = DEFAULT_TOP_K,
    min_hop_gap: int = DEFAULT_MIN_HOP_GAP,
    require_world_coverage: bool = False,
) -> dict[str, Any]:
    conversations = {c.scenario_id: c for c in data.conversations}
    questions = {q.question_id: q for q in data.questions}
    worlds: dict[str, WorldContext] = {}
    for plan in plans or []:
        original = plan.blueprint.scenario_id
        target = original if original in conversations else release_id(original)
        if target not in conversations:
            continue
        if target in worlds:
            raise ValueError(f"multiple world plans map to scenario {target}")
        worlds[target] = world_context(
            plan, (alignment or {}).get(original), released=target != original
        )
    missing = [
        q.question_id
        for q in data.questions
        if q.scenario_id not in worlds or q.question_id not in worlds[q.scenario_id].specs
    ]
    if require_world_coverage and missing:
        raise ValueError(f"world-plan coverage incomplete: {len(missing)} unmatched questions")
    rows = []
    for gold in annotations:
        question = questions[gold.question_id]
        rows.append(
            audit_question(
                question,
                gold,
                conversations[question.scenario_id],
                worlds.get(question.scenario_id),
                top_k=top_k,
                min_hop_gap=min_hop_gap,
            )
        )
    declared = [row for row in rows if row["declared_depth"] >= 2]
    counts: dict[str, int] = {}
    for row in rows:
        for item in row["flags"]:
            counts[item["code"]] = counts.get(item["code"], 0) + 1
    return {
        "audit_version": AUDIT_VERSION,
        "input_sha256": audit_input_digest(data, annotations),
        "parameters": {"top_k": top_k, "min_hop_gap": min_hop_gap, "retriever": "bm25-bigram"},
        "world_tier_scenarios": sorted(worlds),
        "world_plan_sources": {
            sid: {"scenario_id": w.plan.blueprint.scenario_id, "fingerprint": w.plan.fingerprint}
            for sid, w in worlds.items()
        },
        "summary": {
            "questions": len(rows),
            "world_tier_questions": sum(row["world_tier"] for row in rows),
            "gold_only_questions": sum(not row["world_tier"] for row in rows),
            "declared_multi_fact": len(declared),
            "declared_multi_hop_invalid": sum(
                row["verdict"] == "invalid_multi_hop" for row in declared
            ),
            "verdicts": {
                key: sum(row["verdict"] == key for row in rows)
                for key in ("pass", "review", "invalid", "invalid_multi_hop")
            },
            "flag_counts": dict(sorted(counts.items())),
        },
        "questions": rows,
        "note": (
            "Lexical and structural diagnostics. Flags call for regeneration or human review. "
            "They do not change gold, remove questions, or certify validity."
        ),
    }


def superseded_answers(audit: dict[str, Any]) -> dict[str, list[AnswerValue]]:
    return {
        row["question_id"]: row["superseded_answers"]
        for row in audit["questions"]
        if row.get("superseded_answers")
    }


def validated_depths(audit: dict[str, Any]) -> dict[str, int]:
    return {row["question_id"]: row["empirical_depth_upper_bound"] for row in audit["questions"]}
