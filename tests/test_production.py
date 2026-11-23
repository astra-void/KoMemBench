"""Offline regression for production scope, correction and Batch replay."""

from decimal import Decimal

from komembench.generation.batch import ProductionAssessment, RemoteBatch
from komembench.generation.budget import Ledger
from komembench.generation.production import ProductionApproval, resolved_assessment, run_production
from komembench.generation.prompts import PRODUCTION_ASSESSMENT_PROMPT, PRODUCTION_PROMPT
from komembench.io import canonical
from komembench.planning.production import production_models, production_plans


def test_production_scope_matches_authorized_targets():
    worlds, threads = production_plans()
    selected = production_models(threads)
    assert len(worlds) + 2 == 10
    assert len(threads) == 48
    assert sum(s.target_messages for p in worlds for s in p.blueprint.scenes) + 300 == 10000
    assert (
        sum(s.target_messages for p in worlds for s in p.blueprint.scenes if s.id in selected) + 180
        == 4000
    )
    assert sum(len(p.blueprint.questions) for p in worlds) + 12 == 200


def test_assessment_retains_open_issues_and_downgrades_explicitly_withdrawn_ones():
    withdrawn = (
        "Turn 20 has the expected audience. No confirmed contract violation found in turns 20–21."
    )
    unresolved = (
        "No critical issue with the tag, but turn 6 independently discloses the measurement."
    )
    assessment = ProductionAssessment(
        critical_issues=[withdrawn, unresolved], observations=[], korean_naturalness=4
    )
    reviewed = resolved_assessment(assessment)
    assert reviewed.critical_issues == [unresolved]
    assert reviewed.observations == [withdrawn]
    assert assessment.critical_issues == [withdrawn, unresolved]


def test_production_retries_critical_scene_and_reuses_existing_batches(tmp_path):
    _, threads = production_plans()
    thread = threads[0]
    ledger = Ledger(tmp_path)
    ledger.initialize()
    approval = ProductionApproval(scope_hash="test", cap_usd=Decimal("1"))
    scenes = {scene.id: scene for scene in thread.blueprint.scenes}

    class MockBatch:
        def __init__(self):
            self.posted = []
            self.responses = {}

        def create(self, requests):
            provider_id = f"msgbatch_productionmock{len(self.posted) + 1}"
            entry = ledger.read().entries[-1]
            rows = []
            for item in entry.items:
                request = item.request
                self.posted.append(request)
                if request.prompt_version == PRODUCTION_ASSESSMENT_PROMPT:
                    body = {
                        "critical_issues": [],
                        "observations": [],
                        "korean_naturalness": 4,
                        "verdict": "pass",
                    }
                else:
                    scene = scenes[request.scene_id]
                    events = (
                        []
                        if request.scene_id == thread.blueprint.scenes[0].id
                        and request.attempt == 1
                        else scene.events
                    )
                    messages = [
                        {
                            "speaker_id": e.actor,
                            "text": e.summary,
                            "audience": e.audience,
                            "event_ids": [e.id],
                        }
                        for e in events
                    ]
                    for i in range(len(messages), scene.target_messages):
                        speaker = scene.participants[i % len(scene.participants)]
                        messages.append(
                            {
                                "speaker_id": speaker,
                                "text": f"저기 작업대 {i}번도 확인해요.",
                                "audience": scene.participants,
                                "event_ids": [],
                            }
                        )
                    slots = request.params["output_config"]["format"]["schema"]["properties"][
                        "messages"
                    ].get("required")
                    body = {
                        "messages": dict(zip(slots, messages, strict=True)) if slots else messages
                    }
                rows.append(
                    {
                        "custom_id": request.custom_id,
                        "result": {
                            "type": "succeeded",
                            "message": {
                                "id": "msg_mock",
                                "model": request.model,
                                "stop_reason": "end_turn",
                                "content": [{"type": "text", "text": canonical(body)}],
                                "usage": {"input_tokens": 1000, "output_tokens": 500},
                            },
                        },
                    }
                )
            self.responses[provider_id] = rows
            return RemoteBatch(provider_id, "in_progress")

        def retrieve(self, batch_id):
            return RemoteBatch(batch_id, "ended")

        def results(self, batch_id):
            return iter(self.responses[batch_id])

    provider = MockBatch()
    accepted, blocked = run_production(
        ledger, provider, tmp_path, [thread], set(), approval, progress=lambda _: None
    )
    assert not blocked and len(accepted) == 5
    generation = [r for r in provider.posted if r.prompt_version == PRODUCTION_PROMPT]
    assert [r.attempt for r in generation] == [1, 2, 1, 1, 1, 1]
    assert "mandatory event missing" in generation[1].params["messages"][0]["content"]
    assert any(s.assessment and s.assessment["korean_naturalness"] == 4 for s in accepted.values())
    before = ledger.read()
    count = len(provider.posted)
    assert run_production(
        ledger, provider, tmp_path, [thread], set(), approval, progress=lambda _: None
    ) == (accepted, blocked)
    assert len(provider.posted) == count
    assert ledger.read() == before
