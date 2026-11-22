"""Thin transport for Anthropic Message Batches and provider result decoding."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol, cast

from pydantic import Field

from komembench.generation.pricing import Usage
from komembench.models import ID, Record
from komembench.validation.alignment import Draft


@dataclass(frozen=True)
class RemoteBatch:
    id: str
    status: str


class Transport(Protocol):
    def create(self, requests: list[dict[str, Any]]) -> RemoteBatch: ...
    def retrieve(self, batch_id: str) -> RemoteBatch: ...
    def results(self, batch_id: str) -> Iterable[dict[str, Any]]: ...


class AnthropicTransport:
    def __init__(self, api_key: str) -> None:
        from anthropic import Anthropic

        self.client = Anthropic(
            api_key=api_key, base_url="https://api.anthropic.com", max_retries=0, timeout=60
        )

    def create(self, requests: list[dict[str, Any]]) -> RemoteBatch:
        from anthropic.types.messages.batch_create_params import Request

        batch = self.client.messages.batches.create(requests=cast(list[Request], requests))
        return RemoteBatch(batch.id, batch.processing_status)

    def retrieve(self, batch_id: str) -> RemoteBatch:
        batch = self.client.messages.batches.retrieve(batch_id)
        return RemoteBatch(batch.id, batch.processing_status)

    def results(self, batch_id: str) -> Iterable[dict[str, Any]]:
        return (
            result.model_dump(mode="json")
            for result in self.client.messages.batches.results(batch_id)
        )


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


def decode(row: dict[str, Any]) -> Result:
    raw = row["result"]
    status = raw["type"]
    result = Result(custom_id=row["custom_id"], provider_status=status)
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
    try:
        blocks = message["content"]
        text = "".join(block["text"] for block in blocks if block["type"] == "text")
        result.draft = Draft.model_validate_json(text)
    except (KeyError, TypeError, ValueError):
        result.issue = "invalid structured dialogue"
    return result
