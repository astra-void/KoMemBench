"""Offline Batch transport that answers v0.2 requests with plain synthetic drafts."""

from collections.abc import Callable
from typing import Any

from komembench.generation.batch import RemoteBatch
from komembench.generation.budget import Ledger
from komembench.generation.prompts import PRODUCTION_V02_ASSESSMENT_PROMPT
from komembench.io import canonical
from komembench.planning.world import Plan, Scene

FILLER = (
    "아 그거 아까 말한 거 맞지?",
    "잠깐만, 나 지금 밖이라 이따 볼게.",
    "오늘 진짜 덥다 ㅋㅋ",
    "그럼 그렇게 하자.",
    "응 알겠어, 나중에 다시 얘기해.",
    "헐 진짜? 몰랐네.",
)


class MockV02Batch:
    """Writes each event as one tagged turn and fills the rest with small talk."""

    def __init__(
        self,
        ledger: Ledger,
        threads: list[Plan],
        assess: Callable[[Any], dict[str, Any]] | None = None,
        drop_event: Callable[[Any], bool] | None = None,
    ) -> None:
        self.ledger = ledger
        self.scenes: dict[str, Scene] = {
            scene.id: scene for thread in threads for scene in thread.blueprint.scenes
        }
        self.titles = {
            entity.id: entity for thread in threads for entity in thread.blueprint.entities
        }
        self.assess = assess
        self.drop_event = drop_event
        self.posted: list[Any] = []
        self.responses: dict[str, list[dict[str, Any]]] = {}

    def body(self, request: Any) -> dict[str, Any]:
        if request.prompt_version == PRODUCTION_V02_ASSESSMENT_PROMPT:
            default = {
                "critical_issues": [],
                "observations": [],
                "korean_naturalness": 4,
                "verdict": "pass",
                "speech_levels_consistent": True,
                "benchmark_exposition": False,
            }
            return self.assess(request) if self.assess else default
        scene = self.scenes[request.scene_id]
        events = [e for e in scene.events if not (self.drop_event and self.drop_event(request))]
        messages = [
            {
                "speaker_id": e.actor,
                "text": f"{e.summary} {' '.join(e.evidence_terms)}",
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
                    "text": f"{FILLER[i % len(FILLER)]} ({i})",
                    "audience": scene.participants,
                    "event_ids": [],
                }
            )
        slots = request.params["output_config"]["format"]["schema"]["properties"]["messages"].get(
            "required"
        )
        return {"messages": dict(zip(slots, messages, strict=True)) if slots else messages}

    def create(self, requests: list[dict[str, Any]]) -> RemoteBatch:
        provider_id = f"msgbatch_v02mock{len(self.responses) + 1:05d}"
        entry = self.ledger.read().entries[-1]
        rows = []
        for item in entry.items:
            request = item.request
            self.posted.append(request)
            rows.append(
                {
                    "custom_id": request.custom_id,
                    "result": {
                        "type": "succeeded",
                        "message": {
                            "id": "msg_mock",
                            "model": request.model,
                            "stop_reason": "end_turn",
                            "content": [{"type": "text", "text": canonical(self.body(request))}],
                            "usage": {"input_tokens": 1000, "output_tokens": 300},
                        },
                    },
                }
            )
        self.responses[provider_id] = rows
        return RemoteBatch(provider_id, "in_progress")

    def retrieve(self, batch_id: str) -> RemoteBatch:
        return RemoteBatch(batch_id, "ended")

    def results(self, batch_id: str) -> Any:
        return iter(self.responses[batch_id])
