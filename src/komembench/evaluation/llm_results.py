"""Export reconciled full-context predictions and provisional Dev diagnostics."""

import json
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from typing import Any

from komembench.evaluation.llm_batch import Preflight
from komembench.evaluation.llm_prompt import MODEL, OUTPUT_CAP, PROMPT_VERSION, SYSTEM
from komembench.evaluation.metrics import evaluate
from komembench.generation.budget import Entry, Item, LedgerData
from komembench.generation.pricing import ZERO
from komembench.io import atomic_text, canonical, digest, read_jsonl, write_json
from komembench.models import QuestionCandidate, Submission
from komembench.validation.dataset import Dataset


def prediction_for(item: Item) -> tuple[Submission | None, str]:
    result = item.result
    if result is None or result.raw_response is None:
        raise ValueError("expected a reconciled provider response")
    if result.provider_status != "succeeded":
        return None, f"provider_{result.provider_status}"
    if result.stop_reason == "max_tokens":
        return None, "output_truncation"
    if result.stop_reason == "model_context_window_exceeded":
        return None, "provider_context_overflow"
    if result.stop_reason != "end_turn":
        return None, f"stop_{result.stop_reason}"
    try:
        blocks = result.raw_response["result"]["message"]["content"]
        text = "".join(block["text"] for block in blocks if block["type"] == "text")
        answer = json.loads(text)
        if not isinstance(answer, dict) or set(answer) != {
            "answer",
            "abstained",
            "evidence_message_ids",
        }:
            raise ValueError("unexpected output fields")
        return Submission.model_validate(
            {**answer, "question_id": item.request.scene_id}, strict=True
        ), "predicted"
    except (KeyError, TypeError, ValueError):
        return None, "invalid_model_output"


def diagnostics(
    scores: dict[str, Any],
    references: list[QuestionCandidate],
    predictions: list[Submission],
    statuses: dict[str, str],
    review: dict[str, Any],
) -> list[dict[str, Any]]:
    candidates = {ref.question_id: ref for ref in references}
    by_question = {p.question_id: p for p in predictions}
    errors = []
    for score in scores["questions"]:
        qid = score["question_id"]
        reference = candidates[qid]
        prediction = by_question.get(qid)
        categories = []
        if prediction is None:
            categories.append(statuses[qid])
        elif not score["answer_exact"]:
            if prediction.abstained:
                categories.append("incorrect_abstention")
            elif not reference.answerable:
                categories.append("unsupported_answer")
            elif score["flag_for_semantic_review"]:
                categories.append("unreviewed_text_mismatch")
            else:
                categories.append("typed_answer_mismatch")
        if (
            prediction is not None
            and reference.answerable
            and not score["complete_required_evidence"]
        ):
            categories.append("missing_required_citations")
        for key, label in (
            ("future_evidence_ids", "future_citations"),
            ("inaccessible_evidence_ids", "audience_violation"),
            ("invalid_evidence_ids", "unknown_citations"),
        ):
            if score[key]:
                categories.append(label)
        if score["submitted_citations"] > score["required_citations_hit"] and not any(
            score[k]
            for k in ("future_evidence_ids", "inaccessible_evidence_ids", "invalid_evidence_ids")
        ):
            categories.append("citations_outside_required_set")
        if not categories:
            continue
        finding = review.get(qid)
        if finding and prediction is not None:
            if finding["prediction_sha256"] != digest(prediction.model_dump(mode="json")):
                raise ValueError(f"{qid}: diagnostic review refers to a different prediction")
            if categories[0] == "unreviewed_text_mismatch":
                categories[0] = finding["classification"]
            else:
                categories.append(finding["classification"])
        errors.append(
            {
                "question_id": qid,
                "model_answer": prediction.answer if prediction else None,
                "model_abstained": prediction.abstained if prediction else None,
                "provisional_canonical_answer": reference.canonical_answer,
                "model_citations": prediction.evidence_message_ids if prediction else None,
                "required_evidence": reference.required_evidence_ids,
                "error_category": categories[0],
                "error_categories": categories,
                "assistant_diagnostic": finding["note"] if finding else None,
            }
        )
    return errors


def compare_references(
    data: Dataset,
    references: list[QuestionCandidate],
    output: Path,
) -> dict[str, Any]:
    comparisons = {}
    for condition, directory in (("no-memory", "no-memory"), ("lexical", "full-context")):
        path = output / directory / "predictions.jsonl"
        if not path.is_file():
            continue
        predictions = read_jsonl(path, Submission)
        statuses = {q.question_id: "missing_baseline_submission" for q in data.questions}
        track = "no-memory" if condition == "no-memory" else "full-context"
        scores = evaluate(data, predictions, track=track, provisional=references)
        comparisons[condition] = {
            "predictions_sha256": digest([p.model_dump(mode="json") for p in predictions]),
            "scores": scores,
            "diagnostics": diagnostics(scores, references, predictions, statuses, {}),
        }
    return comparisons


def publish(
    data: Dataset,
    references: list[QuestionCandidate],
    preflight: Preflight,
    entry: Entry,
    ledger: LedgerData,
    blocked: dict[str, str],
    output: Path,
    *,
    review: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if entry.state != "reconciled" or not entry.provider_id:
        raise ValueError("Dev results require a completed provider batch")
    counts = {row.question_id: row for row in preflight.questions}
    predictions = []
    records = []
    statuses = dict(blocked)
    for item in entry.items:
        qid = item.request.scene_id
        prediction, status = prediction_for(item)
        statuses[qid] = status
        if prediction is not None:
            predictions.append(prediction)
        assert item.result is not None
        records.append(
            {
                **counts[qid].model_dump(mode="json"),
                "status": status,
                "prediction": prediction.model_dump(mode="json") if prediction else None,
                "provider": preflight.provider,
                "provider_batch_id": entry.provider_id,
                "provider_model": item.result.actual_model,
                "provider_status": item.result.provider_status,
                "provider_issue": item.result.issue,
                "stop_reason": item.result.stop_reason,
                "raw_usage": item.result.raw_usage,
                "cost_usd": str(item.actual),
                "raw_provider_response": item.result.raw_response,
            }
        )
    if statuses.keys() != counts.keys():
        raise ValueError("results and blockers must cover the preflight questions exactly")
    scores = evaluate(data, predictions, track="full-context", provisional=references)
    errors = diagnostics(scores, references, predictions, statuses, review or {})
    usage = [i.result.usage for i in entry.items if i.result and i.result.usage]
    counted_tokens = [row.input_tokens for row in preflight.questions]
    report = {
        "provider": preflight.provider,
        "model_id": MODEL,
        "model_capabilities": preflight.model,
        "sdk_version": version("anthropic"),
        "local_batch_id": entry.id,
        "provider_batch_id": entry.provider_id,
        "submitted_at": entry.created_at.isoformat(),
        "prompt_version": PROMPT_VERSION,
        "prompt_sha256": digest(SYSTEM),
        "prompt_scope_sha256": entry.items[0].request.plan_hash,
        "provisional_reference_sha256": digest([r.model_dump(mode="json") for r in references]),
        "inference_settings": {
            k: v
            for k, v in entry.items[0].request.params.items()
            if k not in {"messages", "system"}
        },
        "context": {
            "input_tokens_preflight_total": sum(counted_tokens),
            "input_tokens_preflight_min": min(counted_tokens),
            "input_tokens_preflight_max": max(counted_tokens),
            "output_token_cap_per_question": OUTPUT_CAP,
            "input_messages_truncated": 0,
            "context_overflow": sum(
                s in {"context_overflow", "provider_context_overflow"} for s in statuses.values()
            ),
            "unsupported_context_limits": Counter(statuses.values())["unsupported_context_limits"],
            "output_truncation": Counter(statuses.values())["output_truncation"],
        },
        "usage": {
            "input_tokens": sum(u.input_tokens for u in usage),
            "output_tokens": sum(u.output_tokens for u in usage),
            "cache_read_input_tokens": sum(u.cache_read_input_tokens for u in usage),
            "cache_creation_input_tokens": sum(u.cache_creation_input_tokens for u in usage),
        },
        "pricing_per_million": entry.items[0].rates.model_dump(mode="json"),
        "estimated_usd": str(sum((i.forecast.estimated_usd for i in entry.items), ZERO)),
        "reserved_usd": str(sum((i.forecast.reserved_usd for i in entry.items), ZERO)),
        "actual_usd": str(sum((i.actual for i in entry.items), ZERO)),
        "project_actual_usd": str(ledger.actual),
        "project_pending_usd": str(ledger.pending),
        "project_remaining_usd": str(ledger.ceiling_usd - ledger.actual - ledger.pending),
        "prediction_status_counts": dict(Counter(statuses.values())),
        "provider_requests": len(entry.items),
        "retry_requests": sum(i.request.attempt > 1 for i in entry.items),
        "unexecuted_questions": {qid: s for qid, s in statuses.items() if s != "predicted"},
        "scores": scores,
        "diagnostics": errors,
        "reference_baselines_rescored": compare_references(data, references, output),
    }
    atomic_text(
        output / "llm-full-context.jsonl", "".join(canonical(row) + "\n" for row in records)
    )
    write_json(output / "llm-full-context-summary.json", report)
    return report
