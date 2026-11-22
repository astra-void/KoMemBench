from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event
from typing import Any

import pytest
from fixtures.build_example import ROOT, fixture

from komembench.generation.batch import RemoteBatch, decode
from komembench.generation.budget import BudgetError, Ledger, entry_id, retrieve, submit
from komembench.generation.pipeline import (
    collect,
    dry_run,
    ready,
    review_path,
)
from komembench.generation.pricing import DEFAULT_RATES, Usage
from komembench.generation.prompts import HAIKU, SONNET, GenerationConfig, allocate, make_request
from komembench.io import write_json
from komembench.planning.world import plan_blueprint
from komembench.validation.alignment import SceneReview


class MockProvider:
    batch_id = "msgbatch_offline"

    def __init__(self, ledger):
        self.ledger = ledger
        self.calls = 0
        self.rows = []
        self.status = "ended"

    def create(self, requests):
        self.calls += 1
        local = self.ledger.read()
        assert any(entry.state == "reserved" for entry in local.entries)
        assert local.pending > 0
        return RemoteBatch(self.batch_id, "in_progress")

    def retrieve(self, batch_id):
        assert batch_id == self.batch_id
        return RemoteBatch(batch_id, self.status)

    def results(self, batch_id):
        assert batch_id == self.batch_id
        return iter(self.rows)


def result_row(request, content: str, *, reason: str = "end_turn") -> dict[str, Any]:
    return {
        "custom_id": request.custom_id,
        "result": {
            "type": "succeeded",
            "message": {
                "model": request.model,
                "id": "msg_offline",
                "stop_reason": reason,
                "content": [{"type": "text", "text": content}],
                "usage": {"input_tokens": 1000, "output_tokens": 500},
            },
        },
    }


def opening():
    plan, drafts, _ = fixture()
    return make_request(plan, 0, SONNET, GenerationConfig()), drafts[plan.blueprint.scenes[0].id]


def authorize(ledger, mock, requests, **kwargs):
    return submit(ledger, mock, requests, DEFAULT_RATES, allowed=True, confirmed=True, **kwargs)


def test_mixed_model_allocation_and_all_offline_payloads(tmp_path):
    plans = [
        plan_blueprint(path, 42)
        for path in sorted((ROOT / "generation/blueprints").glob("pilot-*.yaml"))
    ]
    config = GenerationConfig()
    assignments = allocate(plans, config)
    for complexity in {"ordinary", "complex"}:
        assert {
            assignments[plan.blueprint.scenario_id, scene.id]
            for plan in plans
            for scene in plan.blueprint.scenes
            if scene.complexity == complexity
        } == {SONNET, HAIKU}
    report = dry_run(plans, config, DEFAULT_RATES, tmp_path)
    assert report["messages_by_model"] == {SONNET: 120, HAIKU: 180}
    assert len(list(tmp_path.glob("wave-*.json"))) == 5
    assert "검토 후 주입" in (tmp_path / "wave-02.json").read_text()
    assert "temperature" not in (tmp_path / "wave-01.json").read_text()
    with pytest.raises(ValueError, match="preceding reviewed"):
        make_request(plans[0], 1, HAIKU, config)


@pytest.mark.parametrize(
    ("text", "reason"), [("{broken", "end_turn"), ("{}", "refusal"), ("{}", "max_tokens")]
)
def test_malformed_or_incomplete_dialogue_preserves_billed_usage(text, reason):
    request, _ = opening()
    parsed = decode(result_row(request, text, reason=reason))
    assert parsed.draft is None and parsed.issue
    assert parsed.usage.output_tokens == 500


def test_pricing_cache_and_haiku_threshold():
    haiku = DEFAULT_RATES[HAIKU]
    assert haiku.charge(Usage(input_tokens=100_000, output_tokens=1000)) == Decimal("0.00525")
    assert haiku.charge(
        Usage(input_tokens=100_000, output_tokens=1000, cache_read_input_tokens=1)
    ) == Decimal("0.026250025")
    sonnet = DEFAULT_RATES[SONNET]
    assert sonnet.charge(
        Usage(
            input_tokens=1000,
            output_tokens=500,
            cache_read_input_tokens=200,
            cache_creation_input_tokens=400,
            cache_write_5m=300,
            cache_write_1h=100,
        )
    ) == Decimal("0.004085")


def test_fail_closed_missing_corrupt_and_partial_ledger(tmp_path):
    ledger = Ledger(tmp_path)
    with pytest.raises(BudgetError, match="fail closed"):
        ledger.read()
    ledger.initialize()
    ledger.path.write_text("{")
    with pytest.raises(BudgetError, match="fail closed"):
        ledger.read()
    ledger.path.unlink()
    with pytest.raises(BudgetError, match="restore"):
        ledger.initialize()


def test_paid_gate_ceiling_and_preview_only(tmp_path):
    request, _ = opening()
    ledger = Ledger(tmp_path)
    ledger.initialize(Decimal("0.00001"))
    mock = MockProvider(ledger)
    with pytest.raises(BudgetError, match="affirmative"):
        submit(ledger, mock, [request], DEFAULT_RATES, allowed=True)
    with pytest.raises(BudgetError, match="exceeds"):
        authorize(ledger, mock, [request])
    with pytest.raises(ValueError, match="invalid request"):
        authorize(ledger, mock, [request.model_copy(update={"preview_only": True})])
    assert mock.calls == 0 and not ledger.read().entries


def test_pending_reservations_count_toward_ceiling(tmp_path):
    request, _ = opening()
    ledger = Ledger(tmp_path)
    ledger.initialize(Decimal("0.04"))
    mock = MockProvider(ledger)
    authorize(ledger, mock, [request])
    other_plan = plan_blueprint(ROOT / "generation/blueprints/pilot-workplace.yaml", 42)
    other = make_request(other_plan, 0, SONNET, GenerationConfig())
    with pytest.raises(BudgetError, match="exceeds"):
        authorize(ledger, mock, [other])
    assert mock.calls == 1


def test_duplicate_and_parallel_reservation(tmp_path):
    request, _ = opening()
    ledger = Ledger(tmp_path)
    ledger.initialize()
    entered, release = Event(), Event()

    class BlockingMock(MockProvider):
        def create(self, requests):
            super().create(requests)
            entered.set()
            assert release.wait(timeout=5)
            return RemoteBatch(self.batch_id, "in_progress")

    mock = BlockingMock(ledger)
    with ThreadPoolExecutor(max_workers=1) as pool:
        active = pool.submit(authorize, ledger, mock, [request])
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(BudgetError, match="already reserved"):
                authorize(ledger, mock, [request])
        finally:
            release.set()
        assert active.result().provider_id == mock.batch_id
    assert mock.calls == 1


def test_uncertain_submission_recovery_and_no_second_charge(tmp_path):
    request, draft = opening()
    ledger = Ledger(tmp_path)
    ledger.initialize()

    class Interrupted(MockProvider):
        def create(self, requests):
            super().create(requests)
            raise TimeoutError

    mock = Interrupted(ledger)
    with pytest.raises(BudgetError, match="outcome uncertain"):
        authorize(ledger, mock, [request])
    local_id = entry_id([request])
    assert ledger.read().find(local_id).state == "reserved"
    with pytest.raises(BudgetError, match="already reserved"):
        authorize(ledger, mock, [request])
    mock.rows = [result_row(request, draft.model_dump_json())]
    assert retrieve(ledger, mock, local_id, mock.batch_id).state == "reconciled"
    assert retrieve(ledger, mock, local_id).state == "reconciled"
    assert ledger.read().pending == 0 and ledger.read().actual == Decimal("0.0035")
    assert mock.calls == 1


def test_incomplete_results_retain_reservation_and_malformed_draft_is_charged(tmp_path):
    request, _ = opening()
    ledger = Ledger(tmp_path)
    ledger.initialize()
    mock = MockProvider(ledger)
    entry = authorize(ledger, mock, [request])
    mock.status = "in_progress"
    with pytest.raises(BudgetError, match="has not ended"):
        retrieve(ledger, mock, entry.id)
    mock.status = "ended"
    with pytest.raises(BudgetError, match="remote result IDs"):
        retrieve(ledger, mock, entry.id)
    assert ledger.read().pending == entry.items[0].forecast.reserved_usd
    mock.rows = [result_row(request, "invalid")]
    item = retrieve(ledger, mock, entry.id).items[0]
    assert item.result.issue == "invalid structured dialogue"
    assert item.actual > 0
    assert ledger.read().pending == 0


def test_explicit_retries_record_lineage(tmp_path):
    plan, _, _ = fixture()
    config = GenerationConfig()
    ledger = Ledger(tmp_path)
    ledger.initialize()
    mock = MockProvider(ledger)
    requests = [
        i.request for i in ready([plan], config, DEFAULT_RATES, ledger.read(), tmp_path).requests
    ]
    first = authorize(ledger, mock, requests)
    mock.rows = [result_row(requests[0], "invalid")]
    retrieve(ledger, mock, first.id)
    assert not ready([plan], config, DEFAULT_RATES, ledger.read(), tmp_path).requests
    retry = ready([plan], config, DEFAULT_RATES, ledger.read(), tmp_path, "ex_friends/ex_setup")
    mock.batch_id = "msgbatch_retry"
    second = authorize(
        ledger,
        mock,
        [i.request for i in retry.requests],
        retry_reason="malformed dialogue",
        expected_previous=retry.expected_previous,
    )
    assert second.items[0].request.attempt == 2
    assert second.retry_reason == "malformed dialogue"
    assert second.id != first.id


def test_offline_end_to_end_mock_batches_require_review_for_next_wave(tmp_path):
    plan, drafts, authored_reviews = fixture()
    ledger = Ledger(tmp_path)
    ledger.initialize()
    config = GenerationConfig()
    mock = MockProvider(ledger)
    for index, scene in enumerate(plan.blueprint.scenes):
        mock.batch_id = f"msgbatch_offline{index}"
        waiting = ready([plan], config, DEFAULT_RATES, ledger.read(), tmp_path)
        request = waiting.requests[0].request
        assert request.scene_id == scene.id
        if index:
            assert plan.blueprint.scenes[index - 1].id not in request.params["system"]
            assert (
                drafts[plan.blueprint.scenes[index - 1].id].messages[-1].text
                in request.params["messages"][0]["content"]
            )
        entry = authorize(ledger, mock, [request])
        mock.rows = [result_row(request, drafts[scene.id].model_dump_json())]
        retrieve(ledger, mock, entry.id)
        assert not ready([plan], config, DEFAULT_RATES, ledger.read(), tmp_path).requests
        review = SceneReview.model_validate(
            {
                **authored_reviews[scene.id].model_dump(),
                "reviewer_kind": "human",
                "reviewer": "mock reviewer",
            }
        )
        write_json(review_path(tmp_path, request.custom_id), review)
    data, provenance = collect(plan, ledger.read(), tmp_path)
    assert len(data.conversations[0].messages) == 30
    assert len(data.gold) == 12
    assert provenance["generation_metadata"]["ex_setup"]["prompt_hash"]
    assert ledger.read().actual > 0 and mock.calls == 3


def test_official_sdk_batch_wire_format_without_network(monkeypatch):
    import json

    from komembench.generation.batch import AnthropicTransport

    anthropic = pytest.importorskip("anthropic")
    httpx2 = pytest.importorskip("httpx2")
    request, draft = opening()
    calls = []
    batch_id = "msgbatch_mockwire"
    endpoint = f"/v1/messages/batches/{batch_id}"

    def response(wire_request):
        calls.append((wire_request.method, wire_request.url.path))
        counts = dict(processing=0, succeeded=1, errored=0, canceled=0, expired=0)
        batch = {
            "id": batch_id,
            "type": "message_batch",
            "processing_status": "ended",
            "request_counts": counts,
            "created_at": "2026-10-01T00:00:00Z",
            "expires_at": "2026-10-02T00:00:00Z",
            "ended_at": "2026-10-01T00:01:00Z",
            "results_url": f"https://api.anthropic.com{endpoint}/results",
        }
        if wire_request.method == "POST":
            payload = json.loads(wire_request.content)["requests"][0]
            assert payload == request.payload()
            return httpx2.Response(200, json=batch)
        if wire_request.url.path == f"{endpoint}/results":
            row = result_row(request, draft.model_dump_json())
            row["result"]["message"].update({"role": "assistant", "type": "message"})
            return httpx2.Response(200, content=json.dumps(row) + "\n")
        assert wire_request.url.path == endpoint
        return httpx2.Response(200, json=batch)

    real_constructor = anthropic.Anthropic
    with httpx2.Client(transport=httpx2.MockTransport(response)) as http_client:

        def constructor(**kwargs):
            assert kwargs["max_retries"] == 0
            return real_constructor(http_client=http_client, **kwargs)

        monkeypatch.setattr(anthropic, "Anthropic", constructor)
        transport = AnthropicTransport("mock-only")
        assert transport.create([request.payload()]).id == batch_id
        assert transport.retrieve(batch_id).status == "ended"
        assert decode(next(iter(transport.results(batch_id)))).draft == draft
    assert calls == [
        ("POST", "/v1/messages/batches"),
        ("GET", endpoint),
        ("GET", endpoint),
        ("GET", f"{endpoint}/results"),
    ]
