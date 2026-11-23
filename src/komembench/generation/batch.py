"""Thin transport for Anthropic Message Batches and provider result decoding."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, cast

from pydantic import Field

from komembench.generation.pricing import Usage
from komembench.models import ID, Record, Text
from komembench.validation.alignment import Draft


@dataclass(frozen=True)
class RemoteBatch:
    id: str
    status: str


class Transport(Protocol):
    def create(self, requests: list[dict[str, Any]]) -> RemoteBatch: ...
    def retrieve(self, batch_id: str) -> RemoteBatch: ...
    def results(self, batch_id: str) -> Iterable[dict[str, Any]]: ...


class SubmissionRejected(ValueError):
    """The provider explicitly rejected the POST before creating a batch."""


class AnthropicTransport:
    def __init__(self, api_key: str) -> None:
        from anthropic import Anthropic

        self.client = Anthropic(
            api_key=api_key, base_url="https://api.anthropic.com", max_retries=0, timeout=60
        )

    def check_model(
        self, model: str, output_cap: int, thinking: str | None = None
    ) -> dict[str, Any]:
        info = self.client.models.retrieve(model)
        capabilities = getattr(info, "capabilities", None)
        max_tokens = getattr(info, "max_tokens", None)
        if info.id != model or getattr(info, "lifecycle", None) == "retired":
            raise ValueError(
                f"{model}: requested model is unavailable or resolves to a different ID"
            )
        if max_tokens is not None and output_cap > max_tokens:
            raise ValueError(f"{model}: request exceeds the account model output limit")
        if capabilities is not None:
            mode = getattr(capabilities.thinking.types, thinking, None) if thinking else None
            if (
                not capabilities.batch.supported
                or not capabilities.structured_outputs.supported
                or (mode is not None and not mode.supported)
            ):
                raise ValueError(f"{model}: account model capability does not support this request")
        return {
            "model": info.id,
            "max_input_tokens": getattr(info, "max_input_tokens", None),
            "max_output_tokens": max_tokens,
            "capabilities_returned": capabilities is not None,
        }

    def create(self, requests: list[dict[str, Any]]) -> RemoteBatch:
        from anthropic import APIStatusError
        from anthropic.types.messages.batch_create_params import Request

        try:
            batch = self.client.messages.batches.create(requests=cast(list[Request], requests))
        except APIStatusError as exc:
            if exc.status_code in {400, 401, 403, 404, 413, 422, 429}:
                body = exc.body if isinstance(exc.body, dict) else {}
                error = body.get("error")
                reason = error.get("message") if isinstance(error, dict) else None
                detail = f": {reason}" if isinstance(reason, str) and reason else ""
                raise SubmissionRejected(
                    f"Anthropic rejected the batch (HTTP {exc.status_code}){detail}"
                ) from exc
            raise
        return RemoteBatch(batch.id, batch.processing_status)

    def retrieve(self, batch_id: str) -> RemoteBatch:
        batch = self.client.messages.batches.retrieve(batch_id)
        return RemoteBatch(batch.id, batch.processing_status)

    def results(self, batch_id: str) -> Iterable[dict[str, Any]]:
        return (
            result.model_dump(mode="json")
            for result in self.client.messages.batches.results(batch_id)
        )


class ProductionAssessment(Record):
    critical_issues: list[Text]
    observations: list[Text]
    korean_naturalness: int = Field(ge=1, le=5)
    verdict: Literal["pass", "critical"] | None = None
    # v0.2 assessments add two explicit realism checks; v0.1 records omit them.
    speech_levels_consistent: bool | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    benchmark_exposition: bool | None = Field(default=None, exclude_if=lambda value: value is None)


class Result(Record):
    custom_id: ID
    provider_status: str
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    actual_model: str | None = None
    provider_message_id: str | None = None
    stop_reason: str | None = None
    usage: Usage | None = None
    raw_usage: dict[str, Any] | None = None
    draft: Draft | None = None
    issue: str | None = None
    raw_response: dict[str, Any] | None = None
    assessment: ProductionAssessment | None = None


def decode(
    row: dict[str, Any],
    *,
    assess: bool = False,
    slots: tuple[str, ...] = (),
    usage_only: bool = False,
) -> Result:
    raw = row["result"]
    status = raw["type"]
    result = Result(custom_id=row["custom_id"], provider_status=status, raw_response=row)
    if status in {"errored", "expired", "canceled"}:
        details = raw.get("error")
        if isinstance(details, dict):
            result.issue = str(details.get("type", status))
        else:
            result.issue = status
        return result
    if status != "succeeded":
        raise ValueError(f"unknown provider result type: {status}")
    message = raw["message"]
    usage = message["usage"]
    cache = usage.get("cache_creation") or {}
    if any((usage.get("server_tool_use") or {}).values()):
        raise ValueError("unexpected provider-side tool charges")
    if usage.get("inference_geo") not in (None, "global"):
        raise ValueError("unexpected provider-side inference geography")
    result.usage = Usage(
        input_tokens=usage["input_tokens"],
        output_tokens=usage["output_tokens"],
        cache_read_input_tokens=usage.get("cache_read_input_tokens") or 0,
        cache_creation_input_tokens=usage.get("cache_creation_input_tokens") or 0,
        cache_write_5m=cache.get("ephemeral_5m_input_tokens") or 0,
        cache_write_1h=cache.get("ephemeral_1h_input_tokens") or 0,
    )
    result.raw_usage = usage
    result.actual_model = message.get("model")
    result.provider_message_id = message.get("id")
    result.stop_reason = message.get("stop_reason")
    if result.stop_reason != "end_turn":
        result.issue = f"generation stopped with {result.stop_reason}"
        return result
    if usage_only:
        return result
    try:
        blocks = message["content"]
        text = "".join(block["text"] for block in blocks if block["type"] == "text")
        if assess:
            result.assessment = ProductionAssessment.model_validate_json(text)
        elif slots:
            value = json.loads(text)
            if (
                not isinstance(value, dict)
                or set(value) != {"messages"}
                or not isinstance(value["messages"], dict)
                or set(value["messages"]) != set(slots)
            ):
                raise ValueError("missing or unexpected required turn slots")
            messages = [value["messages"][k] for k in slots]
            for turn in messages:
                if isinstance(turn, dict) and isinstance(turn.get("audience"), str):
                    turn["audience"] = turn["audience"].split(",")
            result.draft = Draft.model_validate({"messages": messages})
        else:
            result.draft = Draft.model_validate_json(text)
    except (KeyError, TypeError, ValueError):
        result.issue = "invalid structured assessment" if assess else "invalid structured dialogue"
    return result
