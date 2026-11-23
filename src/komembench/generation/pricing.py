"""Batch token pricing and conservative client-side reservations."""

from decimal import ROUND_UP, Decimal
from typing import Annotated, Self

from pydantic import Field, StrictInt, model_validator

from komembench.generation.prompts import CONTEXT_BYTES, HAIKU, SONNET, Request
from komembench.io import canonical
from komembench.models import Record

ABSOLUTE_CAP = Decimal("30.00")
DEFAULT_PILOT_CAP = Decimal("2.00")
MILLION = Decimal(1_000_000)
MARGIN = Decimal("1.25")
ZERO = Decimal(0)
TokenCount = Annotated[StrictInt, Field(ge=0)]
PositiveRate = Annotated[Decimal, Field(gt=0)]


class Usage(Record):
    input_tokens: TokenCount
    output_tokens: TokenCount
    cache_read_input_tokens: TokenCount = 0
    cache_creation_input_tokens: TokenCount = 0
    cache_write_5m: TokenCount = 0
    cache_write_1h: TokenCount = 0

    @model_validator(mode="after")
    def check_cache(self) -> Self:
        if self.cache_write_5m + self.cache_write_1h > self.cache_creation_input_tokens:
            raise ValueError("cache write breakdown exceeds total")
        return self


class Rates(Record):
    input: PositiveRate
    output: PositiveRate
    cache_read_factor: PositiveRate
    cache_write_5m_factor: PositiveRate = Decimal("1.25")
    cache_write_1h_factor: PositiveRate = Decimal("2")
    threshold: Annotated[int, Field(gt=0)] | None = None
    long_input: PositiveRate | None = None
    long_output: PositiveRate | None = None

    @model_validator(mode="after")
    def verify_tiers(self) -> Self:
        if len({self.threshold is None, self.long_input is None, self.long_output is None}) != 1:
            raise ValueError("specify all long-context pricing fields together")
        if (self.long_input is not None and self.long_input < self.input) or (
            self.long_output is not None and self.long_output < self.output
        ):
            raise ValueError("long-context rates must not be lower than base rates")
        if self.cache_write_1h_factor < self.cache_write_5m_factor:
            raise ValueError("1-hour cache rate must cover unknown write duration")
        return self

    def charge(self, usage: Usage) -> Decimal:
        total_input = (
            usage.input_tokens + usage.cache_read_input_tokens + usage.cache_creation_input_tokens
        )
        base_input, output = self.input, self.output
        if self.threshold is not None and total_input > self.threshold:
            assert self.long_input is not None and self.long_output is not None
            base_input, output = self.long_input, self.long_output
        input_units = (
            Decimal(usage.input_tokens)
            + self.cache_read_factor * usage.cache_read_input_tokens
            + self.cache_write_5m_factor * usage.cache_write_5m
            + self.cache_write_1h_factor
            * (usage.cache_creation_input_tokens - usage.cache_write_5m)
        )
        return (input_units * base_input + output * usage.output_tokens) / MILLION


DEFAULT_RATES = {
    SONNET: Rates(input=Decimal(1), output=Decimal(5), cache_read_factor=Decimal("0.05")),
    HAIKU: Rates(
        input=Decimal("0.05"),
        output=Decimal("0.25"),
        cache_read_factor=Decimal("0.1"),
        threshold=100_000,
        long_input=Decimal("0.25"),
        long_output=Decimal("1.25"),
    ),
}


class Forecast(Record):
    estimated_input_tokens: TokenCount
    estimated_output_tokens: TokenCount
    reserved_input_tokens: TokenCount
    max_output_tokens: TokenCount
    estimated_usd: Decimal
    reserved_usd: Decimal


def forecast(request: Request, rates: Rates) -> Forecast:
    if request.counted_input_tokens is not None:
        counted = request.counted_input_tokens
        reserved_counted = (counted * 115 + 99) // 100 + 256
        expected_output = min(128, request.max_tokens)
        return Forecast(
            estimated_input_tokens=counted,
            estimated_output_tokens=expected_output,
            reserved_input_tokens=reserved_counted,
            max_output_tokens=request.max_tokens,
            estimated_usd=rates.charge(Usage(input_tokens=counted, output_tokens=expected_output)),
            reserved_usd=rates.charge(
                Usage(input_tokens=reserved_counted, output_tokens=request.max_tokens)
            ),
        )
    size = len(canonical(request.params).encode())
    if request.preview_only:
        # Context may contain escapes inside the nested JSON string.
        size += 4 * CONTEXT_BYTES
    estimate_input = (size + 2) // 3 + 1024
    estimate_output = min(request.max_tokens, 75 * request.target_messages + 128)
    reserve_input = int(((size + 2048) * MARGIN).to_integral_value(rounding=ROUND_UP))
    expected = rates.charge(Usage(input_tokens=estimate_input, output_tokens=estimate_output))
    reserved = rates.charge(Usage(input_tokens=reserve_input, output_tokens=request.max_tokens))
    return Forecast(
        estimated_input_tokens=estimate_input,
        estimated_output_tokens=estimate_output,
        reserved_input_tokens=reserve_input,
        max_output_tokens=request.max_tokens,
        estimated_usd=expected,
        reserved_usd=reserved,
    )
