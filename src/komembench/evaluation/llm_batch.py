"""Token-counted Dev full-context requests using the project Batch ledger."""

import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import Field

from komembench.evaluation.llm_prompt import MODEL, OUTPUT_CAP, PROMPT_VERSION, request_params
from komembench.generation.batch import AnthropicTransport, Transport
from komembench.generation.budget import BudgetError, Entry, Ledger, LedgerData, retrieve, submit
from komembench.generation.pricing import DEFAULT_RATES, ZERO, forecast
from komembench.generation.prompts import Request
from komembench.io import digest
from komembench.models import ID, Question, Record, Split
from komembench.validation.dataset import Dataset, validate_dataset

MAX_EXPERIMENT_USD = Decimal("3.00")


class CountedQuestion(Record):
    question_id: ID
    request_sha256: str
    message_count: int = Field(ge=0)
    input_tokens: int = Field(gt=0)


class Preflight(Record):
    provider: str
    model: dict[str, Any]
    questions: list[CountedQuestion]


def public_requests(data: Dataset) -> list[tuple[Question, dict[str, Any], int]]:
    if data.gold is not None or {c.split for c in data.conversations} != {Split.DEV}:
        raise ValueError("the LLM baseline requires only the public Dev inputs")
    quality = validate_dataset(data)
    if quality.errors:
        raise ValueError(f"invalid Dev inputs: {quality.errors}")
    conversations = {c.scenario_id: c for c in data.conversations}
    return [(q, *request_params(conversations[q.scenario_id], q)) for q in data.questions]


def count_prompts(data: Dataset, transport: AnthropicTransport) -> Preflight:
    public = public_requests(data)
    model = transport.check_model(MODEL, OUTPUT_CAP, "between_tools")

    def count(row: tuple[Question, dict[str, Any], int]) -> CountedQuestion:
        question, params, messages = row
        counting = {k: v for k, v in params.items() if k not in {"inference_geo", "max_tokens"}}
        tokens = transport.client.messages.count_tokens(**counting).input_tokens
        return CountedQuestion(
            question_id=question.question_id,
            request_sha256=digest(params),
            message_count=messages,
            input_tokens=tokens,
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        return Preflight(provider="Anthropic", model=model, questions=list(pool.map(count, public)))


def plan_requests(data: Dataset, preflight: Preflight) -> tuple[list[Request], dict[str, str]]:
    public = public_requests(data)
    counts = {q.question_id: q for q in preflight.questions}
    if len(counts) != len(preflight.questions) or counts.keys() != {
        q.question_id for q, _, _ in public
    }:
        raise BudgetError("token counts must cover every Dev question exactly once")
    if preflight.provider != "Anthropic" or preflight.model.get("model") != MODEL:
        raise BudgetError("token counts must be for the selected Anthropic model")
    input_limit = preflight.model.get("max_input_tokens")
    output_limit = preflight.model.get("max_output_tokens")
    scope = digest(sorted((q.question_id, q.request_sha256) for q in counts.values()))
    blocked = {}
    requests = []
    for question, params, messages in public:
        qid = question.question_id
        counted = counts[qid]
        request_hash = digest(params)
        if request_hash != counted.request_sha256 or messages != counted.message_count:
            raise BudgetError(f"{qid}: the Dev view changed since token counting")
        if (
            type(input_limit) is not int
            or type(output_limit) is not int
            or output_limit < OUTPUT_CAP
        ):
            blocked[qid] = "unsupported_context_limits"
            continue
        if counted.input_tokens + OUTPUT_CAP > input_limit:
            blocked[qid] = "context_overflow"
            continue
        requests.append(
            Request(
                scenario_id=question.scenario_id,
                plan_hash=scope,
                scene_id=qid,
                scene_key=f"{PROMPT_VERSION}:{scope}:{qid}",
                context_hash=request_hash,
                attempt=1,
                custom_id=f"dev_{digest([scope, qid, 1])[:40]}",
                prompt_version=PROMPT_VERSION,
                prompt_hash=digest(params["system"]),
                target_messages=messages,
                preview_only=False,
                params=params,
                counted_input_tokens=counted.input_tokens,
            )
        )
    return requests, blocked


def experiment_entries(data: LedgerData) -> list[Entry]:
    return [
        e for e in data.entries if all(i.request.prompt_version == PROMPT_VERSION for i in e.items)
    ]


def quote(requests: list[Request]) -> dict[str, str | int]:
    forecasts = [forecast(request, DEFAULT_RATES[MODEL]) for request in requests]
    return {
        "questions_eligible": len(requests),
        "input_tokens": sum(item.estimated_input_tokens for item in forecasts),
        "max_output_tokens": sum(item.max_output_tokens for item in forecasts),
        "estimated_usd": str(sum((item.estimated_usd for item in forecasts), ZERO)),
        "reserved_usd": str(sum((item.reserved_usd for item in forecasts), ZERO)),
    }


def run_batch(
    ledger: Ledger,
    transport: Transport,
    requests: list[Request],
    cap: Decimal,
    *,
    recovery_id: str | None = None,
) -> Entry:
    if not cap.is_finite() or not ZERO < cap <= MAX_EXPERIMENT_USD or not requests:
        raise BudgetError("a nonempty Dev run requires an approved cap of at most $3.00")
    rates = DEFAULT_RATES[MODEL]
    planned = sum((forecast(request, rates).reserved_usd for request in requests), ZERO)

    def recheck(data: LedgerData) -> None:
        history = experiment_entries(data)
        if history:
            raise BudgetError("a Dev experiment is already recorded or pending")
        if planned > cap:
            raise BudgetError(f"Dev commitment ${planned} exceeds approved cap ${cap}")

    history = experiment_entries(ledger.read())
    if history:
        if len(history) != 1 or [i.request for i in history[0].items] != requests:
            raise BudgetError("a different Dev experiment is already recorded")
        entry = history[0]
        if entry.settled:
            return entry
    else:
        if recovery_id:
            raise BudgetError("no reserved Dev batch to recover")
        entry = submit(
            ledger,
            transport,
            requests,
            {MODEL: rates},
            allowed=True,
            confirmed=True,
            recheck=recheck,
        )
    provider_id = entry.provider_id or recovery_id
    if provider_id is None:
        raise BudgetError(f"local batch {entry.id} awaits provider-ID recovery")
    if recovery_id and recovery_id != provider_id:
        raise BudgetError("recovery ID differs from the recorded Dev batch")
    while transport.retrieve(provider_id).status != "ended":
        time.sleep(15)
    return retrieve(ledger, transport, entry.id, recovery_id)


def read_preflight(path: Path) -> Preflight:
    return Preflight.model_validate_json(path.read_bytes())
