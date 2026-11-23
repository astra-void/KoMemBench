"""Independent, conservative rule checks over dialogue, not hidden world plans.

These are diagnostics, not semantic proof. The blind extractor is the existing
baseline and receives neither the candidate answer nor its evidence selection.
"""

import re
from typing import Any

from komembench.evaluation.baselines import bigrams, lexical_answer, permitted_messages
from komembench.evaluation.metrics import answer_scores, normalize
from komembench.models import AnswerType, Conversation, Message, Question, QuestionCandidate

CHECK_VERSION = "owner-rules-1"
HIGH_RISK = {
    "character_knowledge",
    "temporal_state",
    "correction_contradiction",
    "multi_hop",
    "relationship_evolution",
    "reference_resolution",
    "subject_object_omission",
    "unknown",
}
CATEGORY_HELP = {
    "character_knowledge": "이 인물이 직접 들을 수 있었던 말만으로 답을 알 수 있는지 보세요.",
    "temporal_state": "처음 상태와 바뀐 상태를 구분하고, 질문이 묻는 시점의 답인지 보세요.",
    "correction_contradiction": "정정 전의 말이 아니라, 질문 시점에 유효한 말인지 보세요.",
    "multi_hop": "여러 대사를 이어 읽어야 합니다. 연결 과정에서 빠진 정보가 없는지 보세요.",
    "relationship_evolution": "빌려 준 것과 선물한 것, 예전 관계와 현재 관계를 구분해 보세요.",
    "reference_resolution": "‘그거’, ‘거기’가 가리키는 대상이 하나로 정해지는지 보세요.",
    "subject_object_omission": "생략된 주어나 목적어를 앞뒤 말로 분명하게 알 수 있는지 보세요.",
    "alias_honorific": "별명이나 호칭이 누구를 가리키는지 앞뒤 말을 함께 보세요.",
    "distractor_resistance": "비슷한 물건이나 다른 사람의 이야기를 답으로 착각하지 않았는지 보세요.",
    "unknown": "허용된 대화를 모두 보아도 답을 정할 수 없는지 확인해 보세요.",
}


def check_result(name: str, status: str, explanation: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "status": status, "explanation": explanation, **extra}


def ranked_extractions(question: Question, messages: list[Message]) -> list[dict[str, Any]]:
    """Find competing quotes / measurements without consulting the proposed label."""
    query = bigrams(question.question)
    rows: list[dict[str, Any]] = []
    for message in messages:
        terms = bigrams(message.text)
        overlap = len(query & terms)
        if overlap < 3:
            continue
        answer = lexical_answer(question, [message]).answer
        # The baseline's fallback is a whole message, not an extracted answer.
        if answer is None or answer == message.text:
            continue
        rows.append(
            {
                "answer": answer,
                "message_id": message.id,
                "turn": message.turn,
                "score": 2 * overlap / (len(query) + len(terms)),
            }
        )
    return sorted(rows, key=lambda row: (-row["score"], -row["turn"]))[:8]


def diagnose(
    conversation: Conversation,
    question: Question,
    candidate: QuestionCandidate,
    *,
    prior_changed: bool = False,
) -> dict[str, Any]:
    visible = permitted_messages(conversation, question)
    indexed = {m.id: m for m in conversation.messages}
    visible_ids = {m.id for m in visible}
    required = candidate.required_evidence_ids
    evidence = [m for m in visible if m.id in required]
    missing = [mid for mid in required if mid not in indexed]
    future = [
        mid for mid in required if mid in indexed and indexed[mid].turn > question.evaluation_turn
    ]
    hidden = [
        mid
        for mid in required
        if mid in indexed
        and question.perspective is not None
        and question.perspective not in indexed[mid].audience
    ]
    blind = lexical_answer(question, visible)
    blind_match = (
        candidate.answerable
        and blind.answer is not None
        and answer_scores(blind.answer, candidate)[0]
    )
    extractions = ranked_extractions(question, visible)
    alternatives = [
        r
        for r in extractions
        if not candidate.answerable or not answer_scores(r["answer"], candidate)[0]
    ]
    cited_text = " ".join(normalize(m.text) for m in evidence)
    accepted = [v for v in [candidate.canonical_answer, *candidate.variants] if v is not None]
    literal = False
    if candidate.answer_type == AnswerType.INTEGER:
        numbers = re.findall(r"(?<!\d)(\d+)\s*(?:cm|센티(?:미터)?|㎝)", cited_text)
        literal = any(str(v) in numbers for v in accepted)
    else:
        literal = any(
            all(normalize(item) in cited_text for item in v)
            if isinstance(v, list)
            else normalize(str(v)) in cited_text
            for v in accepted
        )
    if missing or future or hidden:
        sufficiency = check_result(
            "근거가 충분한가요?",
            "fail",
            "제안 근거 중 이 시점·관점에서 사용할 수 없는 대사가 있습니다.",
        )
    elif not candidate.answerable:
        sufficiency = check_result(
            "근거가 충분한가요?",
            "review",
            "답이 없다는 사실은 단어 검색으로 증명할 수 없습니다. 허용 대화 전체를 확인해 주세요.",
        )
    elif literal and blind_match and candidate.reasoning_depth == 1:
        sufficiency = check_result(
            "근거가 충분한가요?",
            "pass",
            "인용 대사에 답 표현이 있고, 답을 보지 않은 독립 추출도 일치합니다. 의미가 같은 대상인지 직접 확인해 주세요.",
        )
    else:
        sufficiency = check_result(
            "근거가 충분한가요?",
            "review",
            "단어 일치만으로 답을 확정하기 어렵습니다. 생략·지시어·여러 대사의 연결을 사람이 확인해야 합니다.",
        )
    alternative = check_result(
        "다른 답도 가능한가요?",
        "review" if alternatives or not blind_match else "pass",
        "질문과 단어가 겹치는 대사에서 다른 수치·인용 표현을 찾았습니다. 다른 대상인지, 실제 대안인지 확인해 주세요."
        if alternatives
        else (
            "독립 추출과 제안 답이 일치합니다. 규칙으로 찾지 못하는 대안은 있을 수 있습니다."
            if blind_match
            else "독립 추출이 제안 답을 재현하지 못했습니다. 해석이 하나로 정해지는지 확인해 주세요."
        ),
        alternatives=alternatives,
    )
    temporal_risk = candidate.category.value in {
        "temporal_state",
        "correction_contradiction",
        "relationship_evolution",
    }
    temporal = check_result(
        "질문 시점에 맞나요?",
        "fail" if future or missing else "review" if temporal_risk else "pass",
        "근거가 기준 시점 뒤에 있거나 찾을 수 없습니다."
        if future or missing
        else "근거는 기준 시점 안에 있지만 상태 변화의 의미와 적용 시점은 직접 확인해야 합니다."
        if temporal_risk
        else "인용 근거의 발화 번호가 모두 기준 시점 이내입니다. 시점 표현의 의미까지 검증한 것은 아닙니다.",
    )
    audience = check_result(
        "이 인물이 들을 수 있었나요?",
        "fail" if hidden or missing else "pass",
        "이 인물이 듣지 못했거나 존재하지 않는 대사가 근거에 포함되어 있습니다."
        if hidden or missing
        else "인용 근거가 모두 이 관점에서 허용됩니다. 앞뒤 문맥과 전체 대화에도 같은 필터를 적용했습니다.",
    )
    checks = {
        "evidence": sufficiency,
        "alternatives": alternative,
        "temporal": temporal,
        "audience": audience,
    }
    disagreement = prior_changed or (candidate.answerable and not blind_match) or bool(alternatives)
    reasons = []
    if any(c["status"] == "fail" for c in checks.values()):
        reasons.append("근거 범위 오류")
    if prior_changed:
        reasons.append("초기 제안과 현재 제안이 다름")
    if candidate.answerable and not blind_match:
        reasons.append("독립 추출과 제안 답 불일치")
    if alternatives:
        reasons.append("다른 답 후보 발견")
    if not candidate.answerable:
        reasons.append("답할 수 없음 확인 필요")
    if candidate.category.value in HIGH_RISK:
        reasons.append("시점·관점·추론 주의")
    auto_clear = all(c["status"] == "pass" for c in checks.values()) and not prior_changed
    risk = (
        100 * sum(c["status"] == "fail" for c in checks.values())
        + 30 * prior_changed
        + 20 * disagreement
        + 15 * (not candidate.answerable)
        + 10 * (candidate.category.value in HIGH_RISK)
        + sum(c["status"] == "review" for c in checks.values())
    )
    return {
        "version": CHECK_VERSION,
        "checks": checks,
        "auto_clear": auto_clear,
        "disagreement": disagreement,
        "risk": risk,
        "reasons": reasons,
        "blind_answer": blind.answer,
        "blind_evidence_ids": blind.evidence_message_ids or [],
        "visible_count": len(visible),
        "evidence_ids": [m.id for m in evidence],
        "invalid_evidence_count": len(set(required) - visible_ids),
    }
