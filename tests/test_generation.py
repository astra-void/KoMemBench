from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from threading import Event
from typing import Any

import pytest
from fixtures.build_example import ROOT, fixture

from komembench.generation.batch import RemoteBatch, decode
from komembench.generation.budget import BudgetError, Ledger, entry_id, retrieve, submit
from komembench.generation.pipeline import (
    artifact_hash,
    collect,
    dry_run,
    ready,
    write_dataset,
)
from komembench.generation.pricing import DEFAULT_RATES, Usage
from komembench.generation.prompts import HAIKU, SONNET, GenerationConfig, allocate, make_request
from komembench.generation.question_review import QuestionReview, question_packet
from komembench.generation.scene_review import review_path
from komembench.io import write_json
from komembench.planning.world import plan_blueprint
from komembench.validation.alignment import (
    SceneDefects,
    SceneRatings,
    SceneReview,
    draft_hash,
    event_evidence,
)
from komembench.validation.dataset import load_dataset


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


def simulated_review(plan, scene, draft, decision="approved"):
    return SceneReview(
        draft_hash=draft_hash(plan, scene, draft),
        reviewer="unit-test identity",
        decision=decision,
        reviewed_at=datetime(2026, 1, 1, tzinfo=UTC),
        notes="Synthetic record confined to an isolated test ledger.",
        ratings=SceneRatings(**dict.fromkeys(SceneRatings.model_fields, 4)),
        defects=SceneDefects(**dict.fromkeys(SceneDefects.model_fields, False)),
        evidence=event_evidence(scene, draft) if decision == "approved" else {},
    )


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
    plan, drafts, _ = fixture()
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
        review = simulated_review(plan, scene, drafts[scene.id])
        write_json(review_path(tmp_path, request.custom_id, review.draft_hash), review)
    data, provenance = collect(plan, ledger.read(), tmp_path)
    assert len(data.conversations[0].messages) == 30
    assert data.gold is None
    assert len(provenance["question_candidates"]) == 12
    assert all("review_status" not in row for row in provenance["question_candidates"])
    assert all(q.question_id.startswith("kmb_q_") for q in data.questions)
    blind = question_packet(data, [], blind=True)
    for row in blind:
        assert "candidate" not in row
        question = row["question"]
        assert all(
            m["turn"] <= question["evaluation_turn"]
            and (question["perspective"] is None or question["perspective"] in m["audience"])
            for m in row["permitted_dialogue"]
        )
    rows = provenance["question_candidates"]
    observations = {
        row["question_id"]: {
            "answerable": row["answerable"],
            "answer": row["canonical_answer"],
            "evidence_supported": True if row["answerable"] else None,
            "evidence_message_ids": row["required_evidence_ids"],
            "checks": dict.fromkeys(
                (
                    "dialogue_only",
                    "cited_evidence_sufficient",
                    "cutoff_correct",
                    "no_hidden_world_dependency",
                    "variants_consistent",
                    "no_unexpected_later_change",
                ),
                True,
            ),
            "notes": "Synthetic data inside tmp_path for workflow verification.",
        }
        for row in rows
    }
    review = QuestionReview(
        artifact_hash=artifact_hash(data, provenance),
        reviewer="test organizer",
        approved_question_ids=list(observations),
        notes="Test-only",
    )
    target = tmp_path / "approved"
    with pytest.raises(ValueError, match="two independent"):
        write_dataset(target, data, provenance, review)
    raw = {
        **review.model_dump(),
        "primary": {
            "reviewer": "mock person A",
            "reviewed_at": "2026-01-01T00:00:00Z",
            "observations": observations,
        },
        "independent": {
            "reviewer": "mock person a",
            "reviewed_at": "2026-01-01T01:00:00Z",
            "observations": observations,
        },
    }
    with pytest.raises(ValueError, match="distinct reviewer"):
        write_dataset(target, data, provenance, QuestionReview.model_validate(raw))
    raw["independent"]["reviewer"] = "mock person B"
    write_dataset(target, data, provenance, QuestionReview.model_validate(raw))
    assert len(load_dataset(target).gold) == 12
    assert provenance["generation_metadata"]["ex_setup"]["prompt_hash"]
    assert ledger.read().actual > 0 and mock.calls == 3


def test_official_sdk_batch_wire_format_without_network(monkeypatch):
    import json

    from komembench.generation.batch import AnthropicTransport

    anthropic = pytest.importorskip("anthropic")
    httpx2 = pytest.importorskip("httpx2")
    request, draft = opening()
    plan, _, _ = fixture()
    other = make_request(plan, 0, HAIKU, GenerationConfig())
    calls = []
    batch_id = "msgbatch_mockwire"
    endpoint = f"/v1/messages/batches/{batch_id}"

    def response(wire_request):
        calls.append((wire_request.method, wire_request.url.path))
        counts = dict(processing=0, succeeded=1, errored=0, canceled=1, expired=0)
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
            assert wire_request.headers["anthropic-version"] == "2023-06-01"
            payload = json.loads(wire_request.content)
            assert payload["requests"] == [request.payload(), other.payload()]
            for call, model, thinking in zip(
                payload["requests"], (SONNET, HAIKU), ("between_tools", "disabled"), strict=True
            ):
                assert len(call["custom_id"]) <= 64
                params = call["params"]
                assert params["model"] == model and params["thinking"] == {"type": thinking}
                assert params["inference_geo"] == "global"
                assert params["output_config"]["effort"] == "low"
                assert params["output_config"]["format"]["type"] == "json_schema"
                assert params["output_config"]["format"]["schema"]["additionalProperties"] is False
                assert params["messages"][0]["role"] == "user"
                assert 1 <= params["max_tokens"] <= 128_000
                assert not {"temperature", "top_k", "top_p", "stream", "tools"} & params.keys()
            return httpx2.Response(200, json=batch)
        if wire_request.url.path == f"{endpoint}/results":
            row = result_row(request, draft.model_dump_json())
            row["result"]["message"].update(
                {"role": "assistant", "type": "message", "stop_sequence": None}
            )
            row["result"]["message"]["usage"].update(
                {
                    "cache_creation_input_tokens": 0,
                    "cache_read_input_tokens": 0,
                    "inference_geo": "global",
                }
            )
            canceled = {"custom_id": other.custom_id, "result": {"type": "canceled"}}
            return httpx2.Response(
                200, content=json.dumps(canceled) + "\n" + json.dumps(row) + "\n"
            )
        assert wire_request.url.path == endpoint
        return httpx2.Response(200, json=batch)

    real_constructor = anthropic.Anthropic
    with httpx2.Client(transport=httpx2.MockTransport(response)) as http_client:

        def constructor(**kwargs):
            assert kwargs["max_retries"] == 0
            return real_constructor(http_client=http_client, **kwargs)

        monkeypatch.setattr(anthropic, "Anthropic", constructor)
        transport = AnthropicTransport("mock-only")
        assert transport.create([request.payload(), other.payload()]).id == batch_id
        assert transport.retrieve(batch_id).status == "ended"
        rows = [decode(row) for row in transport.results(batch_id)]
        assert rows[0].provider_status == "canceled" and rows[0].usage is None
        assert rows[1].draft == draft and rows[1].usage.output_tokens == 500
    assert calls == [
        ("POST", "/v1/messages/batches"),
        ("GET", endpoint),
        ("GET", endpoint),
        ("GET", f"{endpoint}/results"),
    ]


def test_pilot_subcap_reserves_and_reconciles_within_global_budget(tmp_path):
    from komembench.generation.pricing import forecast

    request, draft = opening()
    request = request.model_copy(update={"pilot": True})
    reservation = forecast(request, DEFAULT_RATES[request.model]).reserved_usd
    ledger = Ledger(tmp_path)
    ledger.initialize(pilot_ceiling=Decimal("1.5") * reservation)
    provider = MockProvider(ledger)
    entry = authorize(ledger, provider, [request])
    pending = ledger.read()
    assert pending.pilot_pending == pending.pending > 0
    second = request.model_copy(update={"custom_id": "mock_second", "scene_key": "mock_second"})
    assert 2 * reservation > pending.pilot_ceiling_usd
    with pytest.raises(BudgetError, match="projected pilot commitment"):
        authorize(ledger, provider, [second])
    provider.rows = [result_row(request, draft.model_dump_json())]
    retrieve(ledger, provider, entry.id)
    settled = ledger.read()
    assert settled.pilot_actual == settled.actual == Decimal("0.0035")
    assert settled.pilot_pending == 0 and provider.calls == 1
    with pytest.raises(BudgetError, match="existing pilot commitments"):
        ledger.set_pilot_ceiling(Decimal("0.001"))
    ledger.set_pilot_ceiling(Decimal("0.060"))
    assert ledger.read().pilot_ceiling_usd == Decimal("0.060")


def test_definitive_post_error_settles_without_retry(tmp_path):
    from komembench.generation.batch import SubmissionRejected

    class Rejected(MockProvider):
        def create(self, requests):
            super().create(requests)
            raise SubmissionRejected("Anthropic rejected the batch (HTTP 429)")

    request, _ = opening()
    ledger = Ledger(tmp_path)
    ledger.initialize()
    provider = Rejected(ledger)
    with pytest.raises(BudgetError, match="settled without a provider ID"):
        authorize(ledger, provider, [request])
    data = ledger.read()
    entry = data.find(entry_id([request]))
    assert entry.state == "rejected" and data.pending == data.actual == 0
    assert entry.items[0].result.provider_status == "submission_rejected"
    assert provider.calls == 1 and retrieve(ledger, provider, entry.id) == entry
    with pytest.raises(BudgetError, match="already reserved"):
        authorize(ledger, provider, [request])


def test_manual_revision_invalidates_approval_under_same_provider_request(tmp_path):
    from komembench.generation.scene_review import active_draft, revise

    plan, drafts, _ = fixture()
    scene = plan.blueprint.scenes[0]
    draft = drafts[scene.id]
    ledger = Ledger(tmp_path)
    ledger.initialize()
    config = GenerationConfig()
    provider = MockProvider(ledger)
    request = ready([plan], config, DEFAULT_RATES, ledger.read(), tmp_path).requests[0].request
    entry = authorize(ledger, provider, [request])
    provider.rows = [result_row(request, draft.model_dump_json())]
    item = retrieve(ledger, provider, entry.id).items[0]
    review = simulated_review(plan, scene, draft)
    old_path = review_path(tmp_path, request.custom_id, review.draft_hash)
    write_json(old_path, review)
    old_ready = ready([plan], config, DEFAULT_RATES, ledger.read(), tmp_path).requests[0].request
    replacement = draft.model_copy(deep=True)
    replacement.messages[-1].text += " 잠깐만 기다려 줘."
    with ledger.lock():
        revised_hash = revise(
            tmp_path,
            ledger.read(),
            item,
            plan,
            scene,
            replacement,
            review.draft_hash,
            "test editor",
            "simulate a manual change",
        )
    assert revised_hash != review.draft_hash and old_path.exists()
    assert item.result.draft == draft and active_draft(tmp_path, item, plan, scene) == replacement
    waiting = ready([plan], config, DEFAULT_RATES, ledger.read(), tmp_path)
    assert not waiting.requests and list(waiting.excluded.values()) == ["awaiting_human_review"]
    approved = simulated_review(plan, scene, replacement)
    write_json(review_path(tmp_path, request.custom_id, revised_hash), approved)
    new_ready = ready([plan], config, DEFAULT_RATES, ledger.read(), tmp_path).requests[0].request
    assert new_ready.context_hash != old_ready.context_hash
    assert new_ready.scene_id == old_ready.scene_id


def test_actual_pilot_plans_complete_five_mock_batch_waves(tmp_path):
    from komembench.generation.pilot_quality import pilot_quality
    from komembench.validation.alignment import Draft, DraftMessage

    plans = [
        plan_blueprint(path, 42)
        for path in sorted((ROOT / "generation/blueprints").glob("pilot-*.yaml"))
    ]
    by_id = {plan.blueprint.scenario_id: plan for plan in plans}
    config = GenerationConfig()
    ledger = Ledger(tmp_path)
    ledger.initialize()
    provider = MockProvider(ledger)
    for index in range(5):
        provider.batch_id = f"msgbatch_pilotmock{index + 1}"
        wave = ready(plans, config, DEFAULT_RATES, ledger.read(), tmp_path, pilot=True)
        requests = [candidate.request for candidate in wave.requests]
        assert len(requests) == 2
        entry = authorize(ledger, provider, requests)
        drafts = []
        for request in requests:
            plan = by_id[request.scenario_id]
            scene = plan.blueprint.scenes[index]
            assert request.scene_id == scene.id and request.target_messages == 30
            messages = [
                DraftMessage(
                    speaker_id=event.actor,
                    text=event.summary,
                    audience=event.audience,
                    event_ids=[event.id],
                )
                for event in scene.events
            ]
            messages.extend(
                DraftMessage(
                    speaker_id=scene.participants[n % len(scene.participants)],
                    text=f"잠깐, 여기 {n}번째 자리 비었어요?",
                    audience=scene.participants,
                    event_ids=[],
                )
                for n in range(30 - len(messages))
            )
            drafts.append((request, plan, scene, Draft(messages=messages)))
        provider.rows = [
            result_row(request, draft.model_dump_json())
            for request, _, _, draft in reversed(drafts)
        ]
        retrieve(ledger, provider, entry.id)
        assert not ready(plans, config, DEFAULT_RATES, ledger.read(), tmp_path, pilot=True).requests
        for request, plan, scene, draft in drafts:
            review = simulated_review(plan, scene, draft)
            write_json(review_path(tmp_path, request.custom_id, review.draft_hash), review)
    measured = pilot_quality(plans, ledger.read(), tmp_path, [])
    assert measured["drafts_received"] == measured["human_approved_scenes"] == 10
    assert measured["accepted_messages"] == 300 and provider.calls == 5
    assert ledger.read().pilot_actual == Decimal("0.01505")
    assert measured["reviewed_questions"] == 0 and measured["status"] == "NO-GO"


def test_loan_language_is_semantic_review_flag_even_with_matching_annotation():
    from komembench.validation.alignment import inspect_scene, verify_review

    plan, drafts, _ = fixture()
    scene = next(s for s in plan.blueprint.scenes if any(e.kind == "transfer" for e in s.events))
    draft = drafts[scene.id]
    turn = next(m for m in draft.messages if "ex_ev_transfer" in m.event_ids)
    turn.text = "영사기는 이거야. 준호야, 며칠만 빌려줄게."
    quality = inspect_scene(plan, scene, draft)
    assert not quality.errors
    assert any("loan or temporary-use language" in issue for issue in quality.review_flags)
    review = simulated_review(plan, scene, draft)
    review.evidence["ex_ev_transfer"] = [1]
    with pytest.raises(ValueError, match="include its aligned actor"):
        verify_review(scene, draft, review)


def test_interrupted_jsonl_download_can_be_replayed_without_new_submission(tmp_path):
    plan, _, _ = fixture()
    request, draft = opening()
    second = make_request(plan, 0, HAIKU, GenerationConfig()).model_copy(
        update={"scene_key": "mock_second"}
    )

    class BrokenDownload(MockProvider):
        def results(self, batch_id):
            assert batch_id == self.batch_id
            yield self.rows[0]
            if self.interrupted:
                raise ConnectionError("mock interrupted response")
            yield self.rows[1]

    ledger = Ledger(tmp_path)
    ledger.initialize()
    provider = BrokenDownload(ledger)
    provider.interrupted = True
    entry = authorize(ledger, provider, [request, second])
    provider.rows = [
        result_row(second, "{}", reason="max_tokens"),
        result_row(request, draft.model_dump_json()),
    ]
    with pytest.raises(ConnectionError, match="interrupted"):
        retrieve(ledger, provider, entry.id)
    assert ledger.read().find(entry.id).state == "submitted"
    assert ledger.read().pending > 0 and ledger.read().actual == 0
    provider.interrupted = False
    result = retrieve(ledger, provider, entry.id)
    assert result.items[1].result.issue == "generation stopped with max_tokens"
    assert result.items[0].result.raw_response == provider.rows[1]
    assert provider.calls == 1 and ledger.read().actual == Decimal("0.003675")


def test_cli_checks_pricing_tty_and_exact_pay_before_provider_access(tmp_path, monkeypatch):
    from datetime import date

    from komembench.cli import generation_command, parser

    ledger = Ledger(tmp_path)
    ledger.initialize()
    args = ["submit", "--pilot"]

    def unexpected_client():
        pytest.fail("provider access is gated on the exact paid authorization")

    monkeypatch.setattr("komembench.cli.client", unexpected_client)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    with pytest.raises(BudgetError, match="requires --allow-paid"):
        generation_command(parser().parse_args(args), ledger)
    args.append("--allow-paid")
    with pytest.raises(BudgetError, match="confirm current official prices"):
        generation_command(parser().parse_args(args), ledger)
    args.extend(["--prices-checked", date.today().isoformat()])
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    with pytest.raises(BudgetError, match="interactive terminal"):
        generation_command(parser().parse_args(args), ledger)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "PAY wrong-batch")
    with pytest.raises(BudgetError, match="was not authorized"):
        generation_command(parser().parse_args(args), ledger)
    assert ledger.read().entries == []
