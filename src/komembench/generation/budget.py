"""Durable single-project budget journal. Reservations precede provider calls."""

import fcntl
import json
import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from komembench.generation.batch import Result, SubmissionRejected, Transport, decode
from komembench.generation.pricing import (
    ABSOLUTE_CAP,
    DEFAULT_PILOT_CAP,
    ZERO,
    Forecast,
    Rates,
    forecast,
)
from komembench.generation.prompts import PRODUCTION_ASSESSMENT_PROMPT, Request
from komembench.io import digest, write_json
from komembench.models import Record, Text

BATCH_ID = re.compile(r"^msgbatch_[A-Za-z0-9]{1,100}$")


class BudgetError(ValueError):
    pass


class Item(Record):
    request: Request
    rates: Rates
    forecast: Forecast
    result: Result | None = None

    @property
    def actual(self) -> Decimal:
        if self.result is None or self.result.usage is None:
            return ZERO
        return self.rates.charge(self.result.usage)


class Entry(Record):
    id: str
    created_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))
    provider_id: str | None = None
    items: Annotated[list[Item], Field(min_length=1)]
    retry_reason: Text | None = None
    state: Literal["reserved", "submitted", "reconciled", "rejected"] = "reserved"

    @property
    def settled(self) -> bool:
        return self.state in {"reconciled", "rejected"}

    @model_validator(mode="after")
    def consistency(self) -> Self:
        if self.id != entry_id([item.request for item in self.items]):
            raise ValueError("batch identity mismatch")
        if len({item.request.scene_key for item in self.items}) != len(self.items):
            raise ValueError("duplicate scene in batch")
        if (self.state in {"reserved", "rejected"}) != (self.provider_id is None) or (
            self.provider_id is not None and not BATCH_ID.fullmatch(self.provider_id)
        ):
            raise ValueError("invalid batch state or provider ID")
        for item in self.items:
            request = item.request
            if (
                request.preview_only
                or request.attempt < 1
                or item.forecast != forecast(request, item.rates)
                or self.settled != (item.result is not None)
            ):
                raise ValueError("invalid request, reservation, or reconciliation")
            if item.result is not None and (
                item.result.custom_id != request.custom_id
                or (item.result.usage is not None) != (item.result.provider_status == "succeeded")
                or (self.state == "rejected")
                != (item.result.provider_status == "submission_rejected")
            ):
                raise ValueError("inconsistent results")
        return self


def entry_id(requests: list[Request]) -> str:
    return digest(sorted(request.custom_id for request in requests))


class LedgerData(Record):
    format_version: Literal[1] = 1
    project: Literal["KoMemBench"] = "KoMemBench"
    ceiling_usd: Annotated[Decimal, Field(gt=0, le=ABSOLUTE_CAP)]
    entries: list[Entry] = Field(default_factory=list)
    pilot_ceiling_usd: Annotated[Decimal, Field(gt=0, le=ABSOLUTE_CAP)] = DEFAULT_PILOT_CAP

    @model_validator(mode="after")
    def check_history(self) -> Self:
        if len({e.id for e in self.entries}) != len(self.entries):
            raise ValueError("duplicate batch identity")
        remote_ids = [e.provider_id for e in self.entries if e.provider_id is not None]
        if len(set(remote_ids)) != len(remote_ids):
            raise ValueError("duplicate provider batch ID")
        attempts: dict[str, tuple[int, bool]] = {}
        request_ids: set[str] = set()
        for entry in self.entries:
            for item in entry.items:
                request = item.request
                previous, pending = attempts.get(request.scene_key, (0, False))
                if (
                    pending
                    or request.attempt != previous + 1
                    or request.custom_id in request_ids
                    or (request.attempt > 1 and not entry.retry_reason)
                ):
                    raise ValueError("invalid request or retry history")
                attempts[request.scene_key] = request.attempt, not entry.settled
                request_ids.add(request.custom_id)
        return self

    @property
    def actual(self) -> Decimal:
        return sum((i.actual for e in self.entries for i in e.items), ZERO)

    @property
    def pending(self) -> Decimal:
        return sum(
            (i.forecast.reserved_usd for e in self.entries if not e.settled for i in e.items),
            ZERO,
        )

    @property
    def pilot_actual(self) -> Decimal:
        return sum((i.actual for e in self.entries for i in e.items if i.request.in_pilot), ZERO)

    @property
    def pilot_pending(self) -> Decimal:
        return sum(
            (
                i.forecast.reserved_usd
                for e in self.entries
                if not e.settled
                for i in e.items
                if i.request.in_pilot
            ),
            ZERO,
        )

    def commit(self, estimated: Decimal, pilot_estimated: Decimal) -> None:
        projected = self.actual + self.pending + estimated
        if projected > self.ceiling_usd:
            raise BudgetError(f"projected commitment ${projected} exceeds ${self.ceiling_usd}")
        pilot_projected = self.pilot_actual + self.pilot_pending + pilot_estimated
        if pilot_estimated and pilot_projected > self.pilot_ceiling_usd:
            raise BudgetError(
                f"projected pilot commitment ${pilot_projected} exceeds ${self.pilot_ceiling_usd}"
            )

    def summary(self) -> dict[str, object]:
        return {
            "ceiling_usd": str(self.ceiling_usd),
            "actual_usd": str(self.actual),
            "pending_reserved_usd": str(self.pending),
            "remaining_usd": str(self.ceiling_usd - self.actual - self.pending),
            "pilot_ceiling_usd": str(self.pilot_ceiling_usd),
            "pilot_actual_usd": str(self.pilot_actual),
            "pilot_pending_reserved_usd": str(self.pilot_pending),
            "pilot_remaining_usd": str(
                min(
                    self.ceiling_usd - self.actual - self.pending,
                    self.pilot_ceiling_usd - self.pilot_actual - self.pilot_pending,
                )
            ),
            "batches": [
                {
                    "local_id": entry.id,
                    "provider_id": entry.provider_id,
                    "state": entry.state,
                    "requests": len(entry.items),
                }
                for entry in self.entries
            ],
        }

    def find(self, local_id: str) -> Entry:
        for entry in self.entries:
            if entry.id == local_id:
                return entry
        raise BudgetError("unknown local batch ID")

    def latest(self, scene_key: str) -> Item | None:
        return next(
            (
                item
                for entry in reversed(self.entries)
                for item in entry.items
                if item.request.scene_key == scene_key
            ),
            None,
        )


class Ledger:
    """One fixed ledger per project, on a local POSIX filesystem."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.path = directory / "ledger.json"
        self.marker = directory / "ledger-initialized.json"

    @contextmanager
    def lock(self) -> Iterator[None]:
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.directory / "ledger.lock").open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def initialize(
        self, ceiling: Decimal = ABSOLUTE_CAP, pilot_ceiling: Decimal = DEFAULT_PILOT_CAP
    ) -> None:
        data = LedgerData(ceiling_usd=ceiling, pilot_ceiling_usd=pilot_ceiling)
        with self.lock():
            if self.path.exists() or self.marker.exists():
                raise BudgetError(
                    "ledger already initialized; restore any missing file from backup"
                )
            write_json(self.marker, {"project": "KoMemBench"})
            self.save(data)

    def read(self) -> LedgerData:
        try:
            if json.loads(self.marker.read_text(encoding="utf-8")) != {"project": "KoMemBench"}:
                raise ValueError("invalid ledger marker")
            envelope = json.loads(self.path.read_text(encoding="utf-8"))
            if digest(envelope["ledger"]) != envelope["sha256"]:
                raise ValueError("ledger checksum mismatch")
            return LedgerData.model_validate(envelope["ledger"])
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise BudgetError(
                "missing, corrupt, or inconsistent project ledger; fail closed"
            ) from exc

    def save(self, data: LedgerData) -> None:
        serial = data.model_dump(mode="json")
        LedgerData.model_validate(serial)
        write_json(self.path, {"ledger": serial, "sha256": digest(serial)})

    def set_pilot_ceiling(self, ceiling: Decimal) -> None:
        with self.lock():
            data = self.read()
            data.pilot_ceiling_usd = ceiling
            if ceiling < data.pilot_actual + data.pilot_pending:
                raise BudgetError("pilot ceiling is below existing pilot commitments")
            self.save(data)

    def reserve(
        self,
        requests: list[Request],
        prices: dict[str, Rates],
        retry_reason: str | None,
        expected_previous: dict[str, str],
        recheck: Callable[[LedgerData], None] | None = None,
    ) -> Entry:
        items = [
            Item(request=r, rates=prices[r.model], forecast=forecast(r, prices[r.model]))
            for r in requests
        ]
        entry = Entry(id=entry_id(requests), items=items, retry_reason=retry_reason)
        with self.lock():
            data = self.read()
            if recheck:
                recheck(data)
            if any(existing.id == entry.id for existing in data.entries):
                raise BudgetError("batch already reserved or submitted")
            for request in requests:
                previous = data.latest(request.scene_key)
                if previous is None:
                    if request.attempt != 1:
                        raise BudgetError("retry lacks a prior request")
                elif (
                    previous.result is None
                    or not retry_reason
                    or request.attempt != previous.request.attempt + 1
                    or expected_previous.get(request.scene_key) != previous.request.custom_id
                ):
                    raise BudgetError("scene already reserved or retry authorization is stale")
            data.commit(
                sum((i.forecast.reserved_usd for i in items), ZERO),
                sum((i.forecast.reserved_usd for i in items if i.request.in_pilot), ZERO),
            )
            data.entries.append(entry)
            self.save(data)
        return entry

    def record_submission(self, local_id: str, provider_id: str) -> None:
        with self.lock():
            data = self.read()
            entry = data.find(local_id)
            if entry.provider_id == provider_id:
                return
            if entry.state != "reserved":
                raise BudgetError("local batch is already linked to a different provider batch")
            entry.provider_id = provider_id
            entry.state = "submitted"
            self.save(data)

    def record_rejection(self, local_id: str, issue: str) -> None:
        with self.lock():
            data = self.read()
            entry = data.find(local_id)
            if entry.state != "reserved":
                raise BudgetError("batch is already linked or settled")
            for item in entry.items:
                item.result = Result(
                    custom_id=item.request.custom_id,
                    provider_status="submission_rejected",
                    issue=issue,
                )
            entry.state = "rejected"
            self.save(data)

    def reconcile(self, local_id: str, provider_id: str, results: list[Result]) -> Entry:
        with self.lock():
            data = self.read()
            entry = data.find(local_id)
            if entry.provider_id not in (None, provider_id):
                raise BudgetError("provider batch does not match the reservation")
            if entry.state == "reconciled":
                return entry
            by_id = {result.custom_id: result for result in results}
            if len(by_id) != len(results) or set(by_id) != {
                item.request.custom_id for item in entry.items
            }:
                raise BudgetError(
                    "missing, duplicate, or unknown remote result IDs; reservation retained"
                )
            for item in entry.items:
                item.result = by_id[item.request.custom_id]
                if item.result.usage is not None and item.result.actual_model != item.request.model:
                    raise BudgetError("provider returned an unexpected model; reservation retained")
            entry.provider_id = provider_id
            entry.state = "reconciled"
            self.save(data)
            return entry


def submit(
    ledger: Ledger,
    transport: Transport,
    requests: list[Request],
    rates: dict[str, Rates],
    *,
    allowed: bool = False,
    confirmed: bool = False,
    retry_reason: str | None = None,
    expected_previous: dict[str, str] | None = None,
    recheck: Callable[[LedgerData], None] | None = None,
) -> Entry:
    if not allowed or not confirmed:
        raise BudgetError("submission needs an explicit paid flag and affirmative confirmation")
    entry = ledger.reserve(requests, rates, retry_reason, expected_previous or {}, recheck)
    try:
        remote = transport.create([request.payload() for request in requests])
        ledger.record_submission(entry.id, remote.id)
    except SubmissionRejected as exc:
        ledger.record_rejection(entry.id, str(exc))
        raise BudgetError(f"{exc}; local batch {entry.id} settled without a provider ID") from exc
    except Exception as exc:
        raise BudgetError(
            f"submission outcome uncertain for {entry.id}; reservation retained, do not resubmit"
        ) from exc
    return ledger.read().find(entry.id)


def retrieve(
    ledger: Ledger, transport: Transport, local_id: str, recovery_id: str | None = None
) -> Entry:
    entry = ledger.read().find(local_id)
    if entry.provider_id and recovery_id and entry.provider_id != recovery_id:
        raise BudgetError("recovery ID differs from the recorded provider batch")
    if entry.settled:
        return entry
    provider_id = entry.provider_id or recovery_id
    if provider_id is None or not BATCH_ID.fullmatch(provider_id):
        raise BudgetError("unknown provider ID; recover using a matching ended batch")
    remote = transport.retrieve(provider_id)
    if remote.id != provider_id or remote.status != "ended":
        raise BudgetError("batch has not ended or identity does not match; reservation retained")
    try:
        journal = ledger.directory / "provider-results" / local_id
        journal.mkdir(mode=0o700, parents=True, exist_ok=True)
        rows = []
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".jsonl",
            prefix=f"{provider_id}-",
            dir=journal,
            delete=False,
        ) as raw:
            for row in transport.results(provider_id):
                raw.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                raw.flush()
                os.fsync(raw.fileno())
                rows.append(row)
        assessments = {
            item.request.custom_id
            for item in entry.items
            if item.request.prompt_version == PRODUCTION_ASSESSMENT_PROMPT
        }
        counted_requests = {
            item.request.custom_id
            for item in entry.items
            if item.request.counted_input_tokens is not None
        }
        numbered_turn_slots = {
            item.request.custom_id: tuple(slot_keys)
            for item in entry.items
            if (
                slot_keys := item.request.params.get("output_config", {})
                .get("format", {})
                .get("schema", {})
                .get("properties", {})
                .get("messages", {})
                .get("required")
            )
        }
        results = [
            decode(
                row,
                assess=row["custom_id"] in assessments,
                slots=numbered_turn_slots.get(row["custom_id"], ()),
                usage_only=row["custom_id"] in counted_requests,
            )
            for row in rows
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise BudgetError("invalid provider results or usage; reservation retained") from exc
    return ledger.reconcile(local_id, provider_id, results)
