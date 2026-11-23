"""Measurable dialogue and question quality diagnostics.

These indicators replace "does this read naturally?" judgments with counts that can be
tracked across releases. They are heuristics over surface text: every threshold is
recorded in the output, every finding is a review flag, and nothing is rewritten.
"""

import itertools
import math
import re
from collections import Counter
from difflib import SequenceMatcher
from statistics import mean, median
from typing import Any

from komembench.evaluation.metrics import normalize
from komembench.evaluation.retrieval import BM25, trigrams
from komembench.models import Conversation, Question, QuestionCandidate
from komembench.validation.alignment import text_signature
from komembench.validation.dataset import Dataset
from komembench.validation.reasoning import answer_terms, mentions

QUALITY_VERSION = "quality-diagnostics-1"
THRESHOLDS: dict[str, float] = {
    "near_duplicate_jaccard": 0.8,
    "near_duplicate_window": 50,
    "template_ngram_min_count": 5,
    "answer_mentions_max": 4,
    "min_turns_since_last_evidence": 20,
    "question_evidence_dice_max": 0.45,
    "cross_scenario_trigram_jaccard_max": 0.25,
    "cross_scenario_question_similarity": 0.75,
    "category_min_questions": 3,
    "category_max_share": 0.3,
}
CORRECTION = re.compile(
    r"정정|잘못\s*말|말을\s*잘못|잘못\s*알|고칠게|수정할게|바로잡|아니라|아니고|취소"
)
REFERENCE = re.compile(
    r"(?:^|\s)(?:그거|그게|그걸|거기|저거|저기|이거|이게|여기|그쪽|걔|쟤|그분|그 사람|그 애)"
)
POLITE = re.compile(r"(?:요|니다|니까|세요|죠|십시오)[.?!~ㅠㅜㅋㅎ\s]*$")
ADDRESS = re.compile(r"님|선배|형|누나|언니|오빠|쌤|이모|삼촌|씨(?:\s|$|[,?!])")
EMOTIVE = re.compile(r"ㅋㅋ|ㅎㅎ|ㅠㅠ|ㅜㅜ|헐|헉|ㄷㄷ")
# Evaluator-facing exposition: a character summarizing facts for an imagined reader.
EXPOSITION = re.compile(
    r"정리하자면|요약하자면|다시 정리하면|기억해\s?둬|참고로 다시 말하면|정답은"
)
REFERENCE_CATEGORIES = {"reference_resolution", "subject_object_omission", "alias_honorific"}
CORRECTION_CATEGORIES = {"correction_contradiction", "temporal_state"}
DIFFICULTY_ORDER = {"easy": 0, "medium": 1, "hard": 2}


def words(text: str) -> list[str]:
    return normalize(text).split()


def jaccard(a: Counter[str], b: Counter[str]) -> float:
    left, right = set(a), set(b)
    return len(left & right) / len(left | right) if left | right else 0.0


def entropy(counts: Counter[str]) -> float:
    total = counts.total()
    if total == 0 or len(counts) < 2:
        return 0.0
    value = -sum(c / total * math.log(c / total) for c in counts.values())
    return value / math.log(len(counts))


def dialogue_diagnostics(conversation: Conversation) -> dict[str, Any]:
    texts = [m.text for m in conversation.messages]
    tokens = [words(t) for t in texts]
    unigrams = [w for ws in tokens for w in ws]
    bigram_list = [b for ws in tokens for b in itertools.pairwise(ws)]
    normalized = Counter(text_signature(t) for t in texts)
    exact = sum(c for c in normalized.values() if c > 1)
    grams = [trigrams(t) for t in texts]
    window = int(THRESHOLDS["near_duplicate_window"])
    near = 0
    for index, current in enumerate(grams):
        if len(current) < 4:
            continue
        start = max(0, index - window)
        if any(
            jaccard(current, earlier) >= THRESHOLDS["near_duplicate_jaccard"]
            for earlier in grams[start:index]
            if len(earlier) >= 4
        ):
            near += 1
    four = Counter(" ".join(ws[i : i + 4]) for ws in tokens for i in range(max(len(ws) - 3, 0)))
    templates = [
        {"ngram": gram, "count": count}
        for gram, count in four.most_common(10)
        if count >= THRESHOLDS["template_ngram_min_count"]
    ]
    openings = Counter(ws[0] for ws in tokens if ws)
    top_openings = openings.most_common(5)
    speakers = Counter(m.speaker_id for m in conversation.messages)
    corrections = sum(bool(CORRECTION.search(t)) for t in texts)
    gaps = [
        (b.timestamp - a.timestamp).total_seconds() / 3600
        for a, b in itertools.pairwise(conversation.messages)
    ]
    sessions = 1 + sum(gap >= 1 for gap in gaps)
    size = len(texts) or 1
    polite_by_speaker: dict[str, list[bool]] = {}
    for message in conversation.messages:
        polite_by_speaker.setdefault(message.speaker_id, []).append(
            bool(POLITE.search(message.text.strip()))
        )
    # A speaker who switches register by addressee sits between the two extremes.
    switching = sum(
        0.1 <= sum(levels) / len(levels) <= 0.9 for levels in polite_by_speaker.values()
    )
    return {
        "scenario_id": conversation.scenario_id,
        "messages": len(texts),
        "sessions_gap_1h": sessions,
        "mean_message_chars": round(mean(len(t) for t in texts), 1) if texts else 0,
        "distinct_1": round(len(set(unigrams)) / len(unigrams), 4) if unigrams else 0.0,
        "distinct_2": round(len(set(bigram_list)) / len(bigram_list), 4) if bigram_list else 0.0,
        "exact_repeat_rate": round(exact / size, 4),
        "near_repeat_rate": round(near / size, 4),
        "template_ngrams": templates,
        "top_opening_share": round(sum(c for _, c in top_openings) / size, 4),
        "top_openings": [{"token": t, "count": c} for t, c in top_openings],
        "speaker_balance_entropy": round(entropy(speakers), 4),
        "explicit_correction_marker_rate": round(corrections / size, 4),
        "polite_ending_rate": round(sum(bool(POLITE.search(t.strip())) for t in texts) / size, 4),
        "register_switching_speakers": switching,
        "address_term_rate": round(sum(bool(ADDRESS.search(t)) for t in texts) / size, 4),
        "reference_form_rate": round(sum(bool(REFERENCE.search(t)) for t in texts) / size, 4),
        "emotive_marker_rate": round(sum(bool(EMOTIVE.search(t)) for t in texts) / size, 4),
        "short_turn_rate": round(sum(len(text_signature(t)) <= 6 for t in texts) / size, 4),
        "exposition_marker_rate": round(sum(bool(EXPOSITION.search(t)) for t in texts) / size, 4),
    }


SUMMARY_KEYS = (
    "mean_message_chars",
    "distinct_1",
    "distinct_2",
    "exact_repeat_rate",
    "near_repeat_rate",
    "top_opening_share",
    "polite_ending_rate",
    "address_term_rate",
    "reference_form_rate",
    "emotive_marker_rate",
    "short_turn_rate",
    "exposition_marker_rate",
)


def dialogue_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Message-weighted means, so releases of different sizes compare directly."""
    total = sum(r["messages"] for r in rows) or 1
    summary: dict[str, Any] = {
        key: round(sum(r[key] * r["messages"] for r in rows) / total, 4) for key in SUMMARY_KEYS
    }
    summary["conversations"] = len(rows)
    summary["messages"] = sum(r["messages"] for r in rows)
    summary["register_switching_speakers"] = sum(r["register_switching_speakers"] for r in rows)
    return summary


def question_diagnostics(
    question: Question,
    gold: QuestionCandidate,
    conversation: Conversation,
) -> dict[str, Any]:
    messages = {m.id: m for m in conversation.messages}
    names = {s.id: s.name for s in conversation.speakers}
    view = [
        m
        for m in conversation.messages
        if m.turn <= question.evaluation_turn
        and (question.perspective is None or question.perspective in m.audience)
    ]
    evidence = [messages[mid] for mid in gold.required_evidence_ids if mid in messages]
    flags: list[str] = []
    record: dict[str, Any] = {
        "question_id": question.question_id,
        "scenario_id": question.scenario_id,
        "category": gold.category.value,
        "difficulty": gold.difficulty,
        "answerable": gold.answerable,
        "view_size": len(view),
    }
    if not gold.answerable or not evidence:
        record["flags"] = flags
        return record
    terms = [t for v in [gold.canonical_answer, *gold.variants] for t in answer_terms(v)]
    mentions_before = [m for m in view if mentions(m.text, terms)]
    first, last = min(m.turn for m in evidence), max(m.turn for m in evidence)
    index = BM25()
    for message in view:
        index.add(message.id, f"{names.get(message.speaker_id, '')} {message.text}")
    ranking = [mid for mid, _ in index.search(question.question)]
    ranks = [ranking.index(m.id) + 1 for m in evidence if m.id in ranking]
    asked = text_signature(question.question)
    query = {asked[i : i + 2] for i in range(len(asked) - 1)}
    overlaps = []
    for message in evidence:
        compact = text_signature(message.text)
        grams = {compact[i : i + 2] for i in range(len(compact) - 1)}
        overlaps.append(2 * len(query & grams) / (len(query) + len(grams)) if grams else 0.0)
    record.update(
        {
            "answer_mentions_in_view": len(mentions_before),
            "answer_in_question": mentions(question.question, terms),
            "turns_since_first_evidence": question.evaluation_turn - first,
            "turns_since_last_evidence": question.evaluation_turn - last,
            "hours_since_last_evidence": round(
                (
                    conversation.messages[question.evaluation_turn - 1].timestamp
                    - max(m.timestamp for m in evidence)
                ).total_seconds()
                / 3600,
                2,
            ),
            "best_evidence_bm25_rank": min(ranks) if ranks else None,
            "question_evidence_dice_max": round(max(overlaps), 4),
            "evidence_states_answer_verbatim": any(mentions(m.text, terms) for m in evidence),
            "evidence_uses_reference_form": any(REFERENCE.search(m.text) for m in evidence),
            "evidence_has_correction_marker": any(CORRECTION.search(m.text) for m in evidence),
        }
    )
    if record["answer_in_question"]:
        flags.append("answer_leak_in_question")
    if len(mentions_before) > THRESHOLDS["answer_mentions_max"]:
        flags.append("answer_repeated_often")
    if record["turns_since_last_evidence"] < THRESHOLDS["min_turns_since_last_evidence"]:
        flags.append("short_temporal_distance")
    if record["question_evidence_dice_max"] > THRESHOLDS["question_evidence_dice_max"]:
        flags.append("question_copies_evidence_wording")
    if (
        gold.category.value in REFERENCE_CATEGORIES
        and not record["evidence_uses_reference_form"]
        and record["evidence_states_answer_verbatim"]
    ):
        flags.append("reference_too_explicit")
    if gold.category.value in CORRECTION_CATEGORIES and record["evidence_has_correction_marker"]:
        flags.append("explicit_correction_cue")
    record["flags"] = flags
    return record


def balance(rows: list[dict[str, Any]]) -> dict[str, Any]:
    categories = Counter(row["category"] for row in rows)
    table: dict[str, dict[str, int]] = {}
    for row in rows:
        table.setdefault(row["category"], Counter())[row["difficulty"]] += 1
    total = len(rows) or 1
    sparse = sorted(c for c, n in categories.items() if n < THRESHOLDS["category_min_questions"])
    dominant = sorted(
        c for c, n in categories.items() if n / total > THRESHOLDS["category_max_share"]
    )
    proxies: dict[str, list[float]] = {}
    for row in rows:
        rank = row.get("best_evidence_bm25_rank")
        if rank is not None:
            proxies.setdefault(row["difficulty"], []).append(math.log2(rank))
    by_difficulty = {k: round(median(v), 3) for k, v in sorted(proxies.items())}
    ordered = [by_difficulty[k] for k in sorted(by_difficulty, key=DIFFICULTY_ORDER.__getitem__)]
    inversions = sum(a > b for a, b in itertools.combinations(ordered, 2))
    return {
        "category_counts": dict(sorted(categories.items())),
        "category_by_difficulty": {k: dict(v) for k, v in sorted(table.items())},
        "sparse_categories": sparse,
        "dominant_categories": dominant,
        "difficulty_retrieval_proxy_median_log2_rank": by_difficulty,
        "difficulty_proxy_inversions": inversions,
        "answerable_share": round(sum(r["answerable"] for r in rows) / total, 4),
    }


def cross_scenario(data: Dataset) -> dict[str, Any]:
    grams = {
        c.scenario_id: Counter(
            g
            for m in c.messages
            for ws in [words(m.text)]
            for g in (" ".join(ws[i : i + 3]) for i in range(max(len(ws) - 2, 0)))
        )
        for c in data.conversations
    }
    overlaps: list[dict[str, Any]] = []
    for (a, left), (b, right) in itertools.combinations(sorted(grams.items()), 2):
        value = jaccard(left, right)
        overlaps.append({"scenarios": [a, b], "word_trigram_jaccard": round(value, 4)})
    stripped = [(q, re.sub(r"^\[[^\]]*\]\s*", "", q.question)) for q in data.questions]
    templates = []
    for (q1, t1), (q2, t2) in itertools.combinations(stripped, 2):
        if q1.scenario_id == q2.scenario_id:
            continue
        ratio = SequenceMatcher(None, t1, t2, autojunk=False).ratio()
        if ratio >= THRESHOLDS["cross_scenario_question_similarity"]:
            templates.append(
                {"question_ids": [q1.question_id, q2.question_id], "similarity": round(ratio, 3)}
            )
    return {
        "scenario_overlap": overlaps,
        "high_overlap_pairs": [
            o
            for o in overlaps
            if o["word_trigram_jaccard"] > THRESHOLDS["cross_scenario_trigram_jaccard_max"]
        ],
        "question_template_pairs": templates,
    }


def audit_quality(
    data: Dataset, annotations: list[QuestionCandidate] | None = None
) -> dict[str, Any]:
    conversations = {c.scenario_id: c for c in data.conversations}
    questions = {q.question_id: q for q in data.questions}
    dialogue = [dialogue_diagnostics(c) for c in data.conversations]
    result: dict[str, Any] = {
        "quality_version": QUALITY_VERSION,
        "thresholds": THRESHOLDS,
        "dialogue": dialogue,
        "dialogue_summary": dialogue_summary(dialogue),
        "cross_scenario": cross_scenario(data),
        "contains_hidden_labels": annotations is not None,
    }
    if annotations is None:
        return result
    rows = [
        question_diagnostics(
            questions[g.question_id], g, conversations[questions[g.question_id].scenario_id]
        )
        for g in annotations
    ]
    answerable = [r for r in rows if r["answerable"] and "turns_since_last_evidence" in r]
    flags = Counter(flag for row in rows for flag in row["flags"])

    def rate(key: str, subset: list[dict[str, Any]]) -> float | None:
        return round(sum(bool(r[key]) for r in subset) / len(subset), 4) if subset else None

    correction = [r for r in answerable if r["category"] in CORRECTION_CATEGORIES]
    reference = [r for r in answerable if r["category"] in REFERENCE_CATEGORIES]
    result.update(
        {
            "questions": rows,
            "summary": {
                "questions": len(rows),
                "flag_counts": dict(sorted(flags.items())),
                "flagged_questions": sum(bool(r["flags"]) for r in rows),
                "median_turns_since_last_evidence": median(
                    r["turns_since_last_evidence"] for r in answerable
                )
                if answerable
                else None,
                "median_answer_mentions_in_view": median(
                    r["answer_mentions_in_view"] for r in answerable
                )
                if answerable
                else None,
                "evidence_rank1_share": round(
                    sum(r["best_evidence_bm25_rank"] == 1 for r in answerable) / len(answerable),
                    4,
                )
                if answerable
                else None,
                "explicit_correction_cue_rate": rate("evidence_has_correction_marker", correction),
                "reference_form_rate": rate("evidence_uses_reference_form", reference),
                "verbatim_answer_in_evidence_rate": rate(
                    "evidence_states_answer_verbatim", answerable
                ),
            },
            "balance": balance(rows),
        }
    )
    return result
