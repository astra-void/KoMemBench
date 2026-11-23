"""Owner review tests use temporary stores; never manufacture real human reviews."""

import json
import threading
from http.client import HTTPConnection

import pytest
from fixtures.build_example import ROOT

from komembench.generation.pipeline import export_public
from komembench.models import QuestionCandidate, Split
from komembench.review.checks import diagnose
from komembench.review.server import ReviewServer
from komembench.review.workflow import ConflictError, ReviewStore, ReviewWorkflow, SaveRequest
from komembench.validation.dataset import load_dataset


@pytest.fixture
def workflow(tmp_path):
    data = load_dataset(ROOT / "datasets/examples")
    candidates = [
        QuestionCandidate.model_validate(
            g.model_dump(exclude={"evidence_sufficiency", "review_status"})
        )
        for g in data.gold
    ]
    return ReviewWorkflow(
        data.model_copy(update={"gold": None}),
        candidates,
        ReviewStore(tmp_path / "private/reviews.sqlite3"),
    )


def request_for(workflow, ident="ex_q_early_private", reviewer="테스트 검토자", **changes):
    return SaveRequest.model_validate(
        {
            "question_id": ident,
            "reviewer": reviewer,
            "artifact_hash": workflow.hashes[ident],
            "revision": 0,
            "action": "approve",
            "notes": "테스트 전용 기록",
            **changes,
        }
    )


def test_every_message_surface_respects_cutoff_and_perspective(workflow):
    for question in workflow.data.questions:
        detail = workflow.detail(question.question_id)
        by_id = {m.id: m for m in workflow.conversations[question.scenario_id].messages}
        for surface in ("evidence", "context", "dialogue"):
            for row in detail[surface]:
                source = by_id[row["id"]]
                assert row["text"] == source.text
                assert row["turn"] == source.turn <= question.evaluation_turn
                assert question.perspective is None or question.perspective in source.audience
        assert not detail["mine"]
    private = workflow.detail("ex_q_early_private")
    assert len(private["dialogue"]) < private["evaluation_turn"]


def test_invalid_evidence_is_flagged_but_never_displayed(workflow):
    question = workflow.questions["ex_q_early_private"]
    conversation = workflow.conversations[question.scenario_id]
    hidden = next(
        m
        for m in conversation.messages
        if m.turn <= question.evaluation_turn and question.perspective not in m.audience
    )
    future = next(m for m in conversation.messages if m.turn > question.evaluation_turn)
    candidate = workflow.candidates[question.question_id].model_copy(
        update={
            "answerable": True,
            "canonical_answer": "금지된 답",
            "reasoning_depth": 1,
            "required_evidence_ids": [hidden.id, future.id, "missing_message"],
        }
    )
    workflow.candidates[question.question_id] = candidate
    diag = diagnose(conversation, question, candidate)
    assert diag["checks"]["audience"]["status"] == "fail"
    assert diag["checks"]["temporal"]["status"] == "fail"
    assert diag["checks"]["evidence"]["status"] == "fail"
    assert not diag["auto_clear"]
    detail = workflow.detail(question.question_id)
    assert detail["evidence"] == []
    assert hidden.text not in json.dumps(detail, ensure_ascii=False)
    assert future.text not in json.dumps(detail, ensure_ascii=False)


def test_approve_reject_unsure_resume_draft_and_history(workflow):
    ident = "ex_q_early_private"
    first = workflow.save(request_for(workflow, action="unsure"))
    assert first["decision"] == "unsure" and first["decision_at"]
    second = workflow.save(request_for(workflow, revision=1, action="draft", notes="메모 수정"))
    assert second["decision"] == "unsure"
    assert second["decision_at"] == first["decision_at"]
    workflow.save(request_for(workflow, revision=2, action="reject"))
    last = workflow.save(request_for(workflow, revision=3, action="approve"))
    resumed = ReviewWorkflow(
        workflow.data, list(workflow.candidates.values()), ReviewStore(workflow.store.path)
    )
    assert resumed.detail(ident, "테스트 검토자")["mine"] == last
    with workflow.store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 4
    assert ident not in [r["question_id"] for r in resumed.queue("테스트 검토자")["rows"]]
    assert resumed.data.gold is None  # No Gold was fabricated from an owner decision.
    assert resumed.store.path.stat().st_mode & 0o777 == 0o600


def test_blank_identity_stale_artifact_and_concurrent_edit_rejected(workflow):
    with pytest.raises(ValueError):
        request_for(workflow, reviewer="  ")
    with pytest.raises(ConflictError, match="바뀌었습니다"):
        workflow.save(request_for(workflow, artifact_hash="a" * 64))
    workflow.save(request_for(workflow))
    with pytest.raises(ConflictError, match="다른 창"):
        workflow.save(request_for(workflow, reviewer="테스트 검토자"))


def test_changed_dialogue_does_not_inherit_approval(workflow):
    workflow.save(request_for(workflow))
    conversation = workflow.data.conversations[0]
    changed = conversation.messages[0].model_copy(update={"text": "수정된 원문 대사입니다."})
    data = workflow.data.model_copy(
        update={
            "conversations": [
                conversation.model_copy(update={"messages": [changed, *conversation.messages[1:]]})
            ]
        }
    )
    new = ReviewWorkflow(data, list(workflow.candidates.values()), workflow.store)
    assert new.hashes != workflow.hashes
    assert new.detail("ex_q_early_private", "테스트 검토자")["mine"] is None


def test_human_disagreements_are_first_and_machine_acceptance_is_not_human(workflow):
    ident = "ex_q_early_private"
    workflow.save(request_for(workflow, reviewer="한 사람", action="approve"))
    workflow.save(request_for(workflow, reviewer="다른 사람", action="reject"))
    assert workflow.queue(mode="all")["rows"][0]["question_id"] == ident
    assert workflow.detail(ident)["human_disagreement"]
    assert workflow.queue("새 사람")["totals"]["approve"] == 0
    for diag in workflow.diagnostics.values():
        diag["auto_clear"] = True
    sample = workflow.queue("새 사람", "sample", seed=7, sample_size=3)
    assert sample == workflow.queue("새 사람", "sample", seed=7, sample_size=3)
    assert len(sample["rows"]) == 3
    assert all(row["decision"] is None for row in sample["rows"])
    assert sample["rows"] != workflow.queue("새 사람", "sample", seed=8, sample_size=3)["rows"]


def test_blind_extraction_does_not_receive_proposed_answer(workflow, monkeypatch):
    import komembench.review.checks as checks

    original = checks.lexical_answer
    inputs = []

    def spy(question, messages):
        inputs.append((question.model_dump(), [m.model_dump() for m in messages]))
        return original(question, messages)

    monkeypatch.setattr(checks, "lexical_answer", spy)
    question = workflow.data.questions[0]
    candidate = workflow.candidates[question.question_id]
    conversation = workflow.conversations[question.scenario_id]
    first = diagnose(conversation, question, candidate)
    first_inputs = list(inputs)
    inputs.clear()
    changed = candidate.model_copy(update={"canonical_answer": "전혀 다른 답"})
    second = diagnose(conversation, question, changed)
    assert inputs == first_inputs
    assert first["blind_answer"] == second["blind_answer"]


def test_audit_followups_raise_priority_without_exposing_unscoped_notes(workflow, tmp_path):
    ident = next(c.question_id for c in workflow.candidates.values() if c.answerable)
    candidate = workflow.candidates[ident]
    audit = tmp_path / ".komembench/production-v01/validation-audit"
    audit.mkdir(parents=True)
    (audit / "scene-dispositions.json").write_text(
        json.dumps(
            {
                "scenes": [
                    {
                        "follow_up": True,
                        "message_ids": candidate.required_evidence_ids,
                        "note": "SECRET_FUTURE_AUDIT_TEXT",
                    }
                ]
            }
        )
    )
    before = workflow.diagnostics[ident]["risk"]
    workflow.apply_audit_followups(tmp_path)
    assert workflow.diagnostics[ident]["risk"] == before + 60
    assert not workflow.diagnostics[ident]["auto_clear"]
    assert "기존 감사의 후속 확인 대상" in workflow.diagnostics[ident]["reasons"]
    assert "SECRET_FUTURE_AUDIT_TEXT" not in json.dumps(workflow.detail(ident))


def test_label_free_summary_and_existing_public_exports(workflow, tmp_path):
    workflow.save(request_for(workflow, notes="외부 공개 금지 메모"))
    summary = workflow.public_summary("테스트 검토자")
    assert set(summary) == {"questions", "review_decisions", "certified_gold_created", "scope"}
    assert "테스트 검토자" not in json.dumps(summary, ensure_ascii=False)
    assert "외부 공개 금지" not in json.dumps(summary, ensure_ascii=False)
    source = load_dataset(ROOT / "datasets/examples")
    for split in (Split.DEV, Split.TEST):
        data = source.model_copy(
            update={
                "conversations": [
                    c.model_copy(update={"split": split}) for c in source.conversations
                ],
                "identities": [i.model_copy(update={"split": split}) for i in source.identities],
            }
        )
        dest = tmp_path / split.value
        export_public(data, dest, [])
        assert {p.name for p in dest.iterdir()} == {"questions.jsonl", "conversations.jsonl"}
        assert "canonical_answer" not in (dest / "questions.jsonl").read_text()


def test_private_api_session_origin_host_and_route_guards(workflow):
    with ReviewServer(workflow, 0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def get(path, **headers):
            connection = HTTPConnection("127.0.0.1", server.server_port)
            connection.request("GET", path, headers=headers)
            response = connection.getresponse()
            body = response.read()
            connection.close()
            return response.status, body, dict(response.getheaders())

        try:
            assert server.server_address[0] == "127.0.0.1"
            assert get("/api/queue")[0] == 403
            headers = {"X-Review-Token": server.token}
            assert get("/api/queue", **headers, Origin="https://untrusted.example")[0] == 403
            assert get("/api/queue", **headers, Host="untrusted.example")[0] == 403
            status, body, response_headers = get("/api/queue", **headers)
            assert status == 200
            assert json.loads(body)["total"] == len(workflow.questions)
            assert response_headers["Cache-Control"] == "no-store"
            for path in ("/.env", "/../.env", "/datasets/test/private/gold.jsonl", "/api/export"):
                assert get(path, **headers)[0] == 404
            status, body, _ = get("/")
            assert status == 200 and server.token.encode() not in body
            assert b"canonical_answer" not in body
            connection = HTTPConnection("127.0.0.1", server.server_port)
            request = request_for(workflow)
            connection.request(
                "POST",
                "/api/review",
                request.model_dump_json().encode(),
                {**headers, "Content-Type": "application/json", "Origin": server.origin},
            )
            response = connection.getresponse()
            assert response.status == 200
            assert json.loads(response.read())["decision"] == "approve"
            connection.close()
        finally:
            server.shutdown()
            thread.join(timeout=5)
