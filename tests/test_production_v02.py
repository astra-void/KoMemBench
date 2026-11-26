"""Offline regression for the Sonnet-only v0.2 plan, guarded run, and cumulative export."""

import json
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fixtures.v02_mock import MockV02Batch

from komembench.generation.batch import ProductionAssessment
from komembench.generation.budget import BudgetError, Ledger
from komembench.generation.production_export import V01_RELEASE
from komembench.generation.production_v02 import (
    V02_DIRECTORY,
    V02_MAX_CAP,
    V02Approval,
    build_v02_request,
    judge,
    preview_v02,
    run_v02,
    v02_scope,
)
from komembench.generation.prompts import (
    PRODUCTION_V02_ASSESSMENT_PROMPT,
    PRODUCTION_V02_PROMPT,
    SONNET,
)
from komembench.models import Split
from komembench.planning.production import production_plans
from komembench.planning.v02 import BUCKETS
from komembench.planning.v02_worlds import webtoon
from komembench.planning.world import plan_blueprint
from komembench.validation.dataset import load_dataset

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def scope():
    return v02_scope(ROOT)


def approval(cap: str = "19.5") -> V02Approval:
    return V02Approval(
        scope_hash="test",
        cap_usd=Decimal(cap),
        approved_at=datetime.now(UTC),
        prices_checked="2026-11-23",
    )


def test_v02_plan_adds_ten_independent_scenarios(scope):
    worlds, threads, _ = scope
    blueprints = [w.plan.blueprint for w in worlds]
    assert len(worlds) == 10
    assert sum(s.target_messages for b in blueprints for s in b.scenes) == 10_000
    assert Counter(b.split for b in blueprints) == {Split.DEV: 3, Split.TEST: 7}
    assert len({b.scenario_id for b in blueprints}) == 10
    # Thread plans cover the world scenes exactly and in the same order of time.
    assert sorted(s.id for t in threads for s in t.blueprint.scenes) == sorted(
        s.id for b in blueprints for s in b.scenes
    )
    v01_names = {
        e.name for p in production_plans()[0] for e in p.blueprint.entities if e.kind == "person"
    }
    v01_names |= {
        e.name
        for path in sorted((ROOT / "generation" / "blueprints").glob("pilot-*.yaml"))
        for e in plan_blueprint(path, 42).blueprint.entities
        if e.kind == "person"
    }
    v01_names |= {
        s.name
        for c in load_dataset(ROOT / "datasets" / "examples", include_gold=False).conversations
        for s in c.speakers
    }
    names = [e.name for b in blueprints for e in b.entities if e.kind == "person"]
    assert len(names) == len(set(names)) and not v01_names & set(names)


def test_v02_questions_cover_every_skill_without_cross_split_reuse(scope):
    worlds, _, _ = scope
    buckets = Counter(m.bucket for w in worlds for m in w.meta.values())
    total = sum(buckets.values())
    assert total >= 380 and set(buckets) == set(BUCKETS)
    assert all(count / total >= 0.1 for count in buckets.values())
    for world in worlds:
        for meta in world.meta.values():
            if meta.bucket == "multi_hop":
                assert meta.planned_hops >= 2
    texts = {
        split: {q.text for w in worlds if w.spec.split == split for q in w.plan.blueprint.questions}
        for split in (Split.DEV, Split.TEST)
    }
    assert not texts[Split.DEV] & texts[Split.TEST]
    # Private planning labels never appear in the question text a model sees.
    for world in worlds:
        for question in world.plan.blueprint.questions:
            assert world.meta[question.id].bucket not in question.text


def test_v02_requests_are_sonnet_only_and_versioned(scope):
    _, threads, _ = scope
    request = build_v02_request(threads[0], 0, None, 1, [])
    scene = threads[0].blueprint.scenes[0]
    schema = request.params["output_config"]["format"]["schema"]
    assert request.model == SONNET and request.prompt_version == PRODUCTION_V02_PROMPT
    assert len(schema["properties"]["messages"]["required"]) == scene.target_messages
    assert "previous_scenes" in request.params["messages"][0]["content"]
    assert request == build_v02_request(threads[0], 0, None, 1, [])


def test_v02_preview_estimates_with_retry_overhead(tmp_path, scope):
    worlds, threads, scope_hash = scope
    ledger = Ledger(tmp_path)
    ledger.initialize()
    preview = preview_v02(worlds, threads, ledger.read(), scope_hash)
    first = Decimal(preview["first_pass_generation_usd"]) + Decimal(
        preview["first_pass_assessment_usd"]
    )
    assert preview["sonnet_share_of_new_generation"] == 1.0
    assert first < Decimal(preview["expected_usd_at_measured_retry_rate"])
    assert Decimal(preview["expected_usd_at_measured_retry_rate"]) < Decimal(
        preview["pessimistic_usd"]
    )
    assert Decimal(preview["worst_case_commitment_usd"]) == V02_MAX_CAP


def test_judge_rejects_critical_or_unnatural_scenes_and_routes_borderline_to_review():
    base = {"critical_issues": [], "observations": [], "verdict": "pass"}
    clean = ProductionAssessment(
        **base, korean_naturalness=4, speech_levels_consistent=True, benchmark_exposition=False
    )
    assert judge(clean) == ("accepted", [])
    stiff = clean.model_copy(update={"korean_naturalness": 2})
    assert judge(stiff)[0] == "rejected"
    exposition = clean.model_copy(update={"benchmark_exposition": True})
    assert judge(exposition)[0] == "rejected"
    borderline = clean.model_copy(update={"korean_naturalness": 3})
    assert judge(borderline) == ("review", ["naturalness 3/5"])
    drift = clean.model_copy(update={"speech_levels_consistent": False})
    assert judge(drift)[0] == "review"
    # v0.1 assessments keep their original serialization.
    legacy = ProductionAssessment(**base, korean_naturalness=4)
    assert "benchmark_exposition" not in legacy.model_dump(mode="json")


def test_v02_run_retries_rejected_scenes_and_resumes_without_new_requests(tmp_path):
    world = webtoon()
    threads = world.threads
    first = threads[0].blueprint.scenes[0].id
    ledger = Ledger(tmp_path)
    ledger.initialize()
    calls = Counter()

    def assess(request):
        calls[request.scene_id] += 1
        body = {
            "critical_issues": [],
            "observations": [],
            "korean_naturalness": 4,
            "verdict": "pass",
            "speech_levels_consistent": True,
            "benchmark_exposition": False,
        }
        if request.scene_id == f"{first}_qa" and calls[request.scene_id] == 1:
            body.update(verdict="critical", critical_issues=["turn 3 changes the deadline"])
        if request.scene_id.endswith("_s4_qa"):
            body["korean_naturalness"] = 3
        return body

    provider = MockV02Batch(ledger, threads, assess=assess)
    directory = tmp_path / V02_DIRECTORY
    accepted, status = run_v02(
        ledger, provider, directory, threads, approval(), progress=lambda _: None
    )
    assert len(accepted) == len(status) == 15
    scenes = [r for r in provider.posted if r.prompt_version == PRODUCTION_V02_PROMPT]
    assert {r.model for r in provider.posted} == {SONNET}
    retried = [r for r in scenes if r.scene_id == first]
    assert [r.attempt for r in retried] == [1, 2]
    assert "turn 3 changes the deadline" in retried[1].params["messages"][0]["content"]
    assert status[first].status == "accepted" and len(status[first].attempts) == 2
    assert any(s.status == "review" for s in accepted.values())
    assert all(
        r.prompt_version in {PRODUCTION_V02_PROMPT, PRODUCTION_V02_ASSESSMENT_PROMPT}
        for r in provider.posted
    )
    checkpoint = json.loads((directory / "checkpoint.json").read_text())
    assert checkpoint["new_messages_accepted"] == 600
    before, count = ledger.read(), len(provider.posted)
    assert run_v02(ledger, provider, directory, threads, approval(), progress=lambda _: None) == (
        accepted,
        status,
    )
    assert len(provider.posted) == count and ledger.read() == before


def test_v02_run_stops_at_the_authorized_cap(tmp_path):
    threads = webtoon().threads
    ledger = Ledger(tmp_path)
    ledger.initialize()
    provider = MockV02Batch(ledger, threads)
    with pytest.raises(BudgetError):
        run_v02(
            ledger,
            provider,
            tmp_path / V02_DIRECTORY,
            threads,
            approval("0.01"),
            progress=lambda _: None,
        )
    assert provider.posted == []


def test_v02_approval_cannot_exceed_the_code_ceiling():
    with pytest.raises(ValueError):
        approval(str(V02_MAX_CAP + Decimal("0.01")))


@pytest.mark.skipif(
    not (ROOT / V01_RELEASE / "dev" / "private" / "identities.jsonl").exists(),
    reason="the local v0.1 release is not present",
)
def test_v02_export_keeps_v01_and_withholds_unsupported_questions(tmp_path):
    from komembench.generation.production_v02_export import export_v02

    world = webtoon()
    ledger = Ledger(tmp_path)
    ledger.initialize()
    dropped = world.threads[1].blueprint.scenes[1].id

    provider = MockV02Batch(
        ledger,
        world.threads,
        # The model never realizes one scene's events, so it is retried and then rejected.
        drop_event=lambda request: request.scene_id == dropped,
    )
    accepted, status = run_v02(
        ledger,
        provider,
        tmp_path / V02_DIRECTORY,
        world.threads,
        approval(),
        progress=lambda _: None,
    )
    assert status[dropped].status == "rejected" and len(status[dropped].attempts) == 5
    summary = export_v02(ROOT, ledger, [world], accepted, status, release=tmp_path / "release")
    assert summary["status"] == "blocked_partial"
    assert summary["incomplete_scenarios"]
    assert summary["provenance_counts"]["human_certified_questions"] == 0

    clean = Ledger(tmp_path / "clean")
    clean.initialize()
    provider = MockV02Batch(clean, world.threads)
    accepted, status = run_v02(
        clean,
        provider,
        clean.directory / V02_DIRECTORY,
        world.threads,
        approval(),
        progress=lambda _: None,
    )
    summary = export_v02(ROOT, clean, [world], accepted, status, release=tmp_path / "release")
    counts = summary["provenance_counts"]
    assert counts["v01_preserved_messages"] == 10_000 and counts["v01_preserved_questions"] == 184
    assert counts["v02_generated_messages"] == 600
    assert counts["v02_auto_validated_questions"] + counts["v02_withheld_questions"] == len(
        world.meta
    )
    partial = clean.directory / V02_DIRECTORY / "partial"
    public = (partial / "test" / "questions.jsonl").read_text(encoding="utf-8")
    assert "canonical_answer" not in public and "bucket" not in public
    assert "[웹툰 '달빛 세탁소' 제작팀]" in public
    # Released records carry no pilot_/v01_/v02_ prefix; the plan keeps its own IDs.
    assert '"scenario_id":"webtoon"' in public and '"scenario_id":"family"' in public
    for name in ("questions.jsonl", "conversations.jsonl", "private/identities.jsonl"):
        text = (partial / "test" / name).read_text(encoding="utf-8")
        assert '"v01_' not in text and '"v02_' not in text and '"pilot_' not in text
    assert world.plan.blueprint.scenario_id == "v02_webtoon"
    manifest = json.loads((partial / "MANIFEST.json").read_text(encoding="utf-8"))
    assert not any("private" in path for path in manifest["files"])
    # The public manifest describes one dataset, not the stages that produced it.
    assert not any(k.startswith(("v01", "v02")) for k in manifest)
    assert not any(k.startswith(("v01", "v02")) for k in manifest["provenance_counts"])
    assert isinstance(manifest["certification"], str)
    queue = (clean.directory / V02_DIRECTORY / "private" / "review-queue.jsonl").read_text()
    assert queue.count('"human_review":"required"') == len(world.meta)


def test_self_named_evidence_term_is_met_by_first_person_speech():
    from komembench.generation.production import LocalDecision
    from komembench.generation.production_v02 import v02_issues
    from komembench.planning.v02_worlds import startup
    from komembench.validation.alignment import Draft

    thread = next(t for t in startup().threads if t.blueprint.scenes[0].id.endswith("card_s0"))
    scene = thread.blueprint.scenes[0]
    event = next(e for e in scene.events if e.id.endswith("holder_item5"))

    def decision(text):
        messages = [
            {
                "speaker_id": event.actor,
                "text": text,
                "audience": event.audience,
                "event_ids": [event.id],
            }
        ]
        for i in range(1, scene.target_messages):
            speaker = scene.participants[i % len(scene.participants)]
            messages.append(
                {
                    "speaker_id": speaker,
                    "text": f"네 알겠어요 {i}",
                    "audience": scene.participants,
                    "event_ids": [],
                }
            )
        draft = Draft.model_validate({"messages": messages})
        return LocalDecision(
            source_hash=None,
            draft=draft,
            initial_validation=None,
            validation=None,
            issues=["stale"],
        )

    assert not v02_issues(thread, scene, decision("팀 법인카드는 제가 들고 있을게요."))
    assert v02_issues(thread, scene, decision("팀 법인카드는 그냥 서랍에 둘게요."))


def test_inconsistent_assessments_lead_to_regeneration_not_acceptance(tmp_path):
    threads = webtoon().threads[:1]
    first = threads[0].blueprint.scenes[0].id
    ledger = Ledger(tmp_path)
    ledger.initialize()
    calls = Counter()

    def assess(request):
        calls[request.scene_id] += 1
        body = {
            "critical_issues": [],
            "observations": [],
            "korean_naturalness": 4,
            "verdict": "pass",
            "speech_levels_consistent": True,
            "benchmark_exposition": False,
        }
        scene_attempts = sum(
            r.scene_id == first and r.prompt_version == PRODUCTION_V02_PROMPT
            for r in provider.posted
        )
        if request.scene_id == f"{first}_qa" and scene_attempts == 1:
            body["critical_issues"] = ["turn 4 contradicts the agreed deadline"]
        return body

    provider = MockV02Batch(ledger, threads, assess=assess)
    accepted, status = run_v02(
        ledger, provider, tmp_path / V02_DIRECTORY, threads, approval(), progress=lambda _: None
    )
    scenes = [r for r in provider.posted if r.scene_id == first]
    assert [r.attempt for r in scenes] == [1, 2]
    assert "turn 4 contradicts" in scenes[1].params["messages"][0]["content"]
    assert calls[f"{first}_qa"] == 4 and status[first].status == "accepted"
    assert len(accepted) == len(threads[0].blueprint.scenes)


def test_recovery_adds_attempts_guidance_and_first_person_place_names():
    from komembench.generation.production import LocalDecision
    from komembench.generation.production_v02 import (
        MAX_SCENE_ATTEMPTS,
        RECOVERIES,
        assessor_note,
        attempt_limit,
        retry_feedback,
        v02_issues,
    )
    from komembench.planning.v02_worlds import oldfriends
    from komembench.validation.alignment import Draft

    scene_id = "v02_oldfriends_things_s1"
    assert attempt_limit(scene_id) == MAX_SCENE_ATTEMPTS + 3
    assert attempt_limit("v02_webtoon_cover_s0") == MAX_SCENE_ATTEMPTS
    assert retry_feedback(scene_id, 5, ["x"]) == ["x"]
    assert retry_feedback(scene_id, 6, ["x"])[: len(RECOVERIES[scene_id].guidance)] == list(
        RECOVERIES[scene_id].guidance
    )
    assert assessor_note(scene_id, 5) is None and assessor_note(scene_id, 6)

    thread = next(
        t for t in oldfriends().threads if any(s.id == scene_id for s in t.blueprint.scenes)
    )
    scene = next(s for s in thread.blueprint.scenes if s.id == scene_id)
    messages = [
        {"speaker_id": e.actor, "text": text, "audience": e.audience, "event_ids": [e.id]}
        for e, text in zip(
            scene.events,
            ["필름 카메라는 우리 회사 1층 무인함에 넣어 둘게.", "나 부산에서 흰색 레이 샀다!"],
            strict=True,
        )
    ]
    for i in range(len(messages), scene.target_messages):
        speaker = scene.participants[i % 2]
        messages.append(
            {
                "speaker_id": speaker,
                "text": f"응 그래 {i}",
                "audience": scene.participants,
                "event_ids": [],
            }
        )
    decision = LocalDecision(
        source_hash=None,
        draft=Draft.model_validate({"messages": messages}),
        initial_validation=None,
        validation=None,
        issues=[],
    )
    assert not [i for i in v02_issues(thread, scene, decision) if "needs" in i]


def test_revised_recovery_leaves_text_already_sent_unchanged():
    from komembench.generation.production_v02 import RECOVERIES, assessor_note, retry_feedback

    recovery = RECOVERIES["v02_startup_retro_s5"]
    assert recovery.revision is not None
    first = recovery.revision.from_attempt
    original = list(recovery.guidance)
    revised = list(recovery.revision.guidance)
    for attempt in range(6, first):
        assert retry_feedback("v02_startup_retro_s5", attempt, [])[: len(original)] == original
        assert assessor_note("v02_startup_retro_s5", attempt) == recovery.assessor_note == ""
    assert retry_feedback("v02_startup_retro_s5", first, [])[: len(revised)] == revised
    assert "critical_issues" in (assessor_note("v02_startup_retro_s5", first) or "")
    midterm = RECOVERIES["v02_uniproj_midterm_s1"]
    assert assessor_note("v02_uniproj_midterm_s1", 8) == midterm.assessor_note
    assert "4월 9일" in (assessor_note("v02_uniproj_midterm_s1", 9) or "")


def test_agent_review_applies_only_to_the_reviewed_draft():
    from komembench.generation.production_v02 import AGENT_REVIEWS, agent_review

    review = AGENT_REVIEWS["v02_startup_retro_s5"]
    assert agent_review("v02_startup_retro_s5", review.request_id) is review
    assert agent_review("v02_startup_retro_s5", "kmb_other") is None
    assert agent_review("v02_webtoon_cover_s0", review.request_id) is None


def test_release_reset_keeps_readmes_and_the_example_split(tmp_path):
    from komembench.generation.production_v02_export import file_hashes, reset_release

    (tmp_path / "dev" / "private").mkdir(parents=True)
    (tmp_path / "dev" / "questions.jsonl").write_text("{}\n")
    (tmp_path / "dev" / "README.md").write_text("# dev\n")
    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / "questions.jsonl").write_text("{}\n")
    (tmp_path / "MANIFEST.json").write_text("{}")
    (tmp_path / "README.md").write_text("# release\n")
    assert set(file_hashes(tmp_path)) == {"README.md", "dev/README.md", "dev/questions.jsonl"}
    reset_release(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["README.md", "dev", "examples"]
    assert [p.name for p in (tmp_path / "dev").iterdir()] == ["README.md"]
    assert (tmp_path / "examples" / "questions.jsonl").exists()


def test_release_ids_drop_only_the_release_prefix():
    from komembench.generation.production_v02_export import release_id

    assert release_id("v02_bookclub_m00001") == "bookclub_m00001"
    assert release_id("v01_family") == "family"
    assert release_id("pilot_radio_m00001") == "radio_m00001"
    assert release_id("rad_nari") == "rad_nari"
    assert release_id("world_v02_x") == "world_v02_x"
    assert release_id("kmb_q_521972470f40df2259b383c4") == "kmb_q_521972470f40df2259b383c4"


def test_v02_release_refuses_the_v01_archive(tmp_path):
    from komembench.generation.production_v02_export import export_v02

    ledger = Ledger(tmp_path)
    ledger.initialize()
    with pytest.raises(ValueError, match=r"v0\.1 archive"):
        export_v02(ROOT, ledger, [], {}, {}, release=ROOT / V01_RELEASE)


def test_question_reviews_name_planned_questions_and_stay_uncertified(scope):
    from komembench.generation.v02_question_reviews import QUESTION_REVIEWS

    worlds, _, _ = scope
    planned = {q.id for w in worlds for q in w.plan.blueprint.questions}
    assert set(QUESTION_REVIEWS) <= planned
    for review in QUESTION_REVIEWS.values():
        assert review.note
        # A restore must say which automatic reason it overrules; a drop never rewrites text.
        assert review.verdict != "restore" or review.waive
        assert review.verdict != "drop" or (review.question is None and review.variants is None)


def test_export_applies_question_reviews_without_certifying_them(tmp_path, monkeypatch):
    from komembench.generation import production_v02_export
    from komembench.generation.v02_question_reviews import AgentQuestionReview

    world = webtoon()
    ledger = Ledger(tmp_path)
    ledger.initialize()
    accepted, status = run_v02(
        ledger,
        MockV02Batch(ledger, world.threads),
        ledger.directory / V02_DIRECTORY,
        world.threads,
        approval(),
        progress=lambda _: None,
    )
    private = ledger.directory / V02_DIRECTORY / "private" / "review-queue.jsonl"
    partial = ledger.directory / V02_DIRECTORY / "partial" / "test" / "questions.jsonl"
    release = tmp_path / "release"
    production_v02_export.export_v02(ROOT, ledger, [world], accepted, status, release=release)
    before = [json.loads(line) for line in private.read_text(encoding="utf-8").splitlines()]
    retained = [r for r in before if r["status"] == "retained" and r["bucket"] != "abstention"]
    fixed, dropped = retained[0], retained[1]
    reviews = {
        fixed["plan_question_id"]: AgentQuestionReview(
            "fix", "clearer wording", question="리뷰로 고친 질문은 무엇인가?"
        ),
        dropped["plan_question_id"]: AgentQuestionReview("drop", "unsupported by the dialogue"),
    }
    monkeypatch.setattr(production_v02_export, "question_review", reviews.get)
    summary = production_v02_export.export_v02(
        ROOT, ledger, [world], accepted, status, release=release
    )

    after = {
        r["question_id"]: r
        for r in map(json.loads, private.read_text(encoding="utf-8").splitlines())
    }
    public = [json.loads(line) for line in partial.read_text(encoding="utf-8").splitlines()]
    texts = {q["question_id"]: q["question"] for q in public}
    assert texts[fixed["question_id"]].endswith("리뷰로 고친 질문은 무엇인가?")
    assert dropped["question_id"] not in texts
    assert after[dropped["question_id"]]["status"] == "withheld"
    assert after[dropped["question_id"]]["reasons"] == ["agent review: unsupported by the dialogue"]
    for record in (after[fixed["question_id"]], after[dropped["question_id"]]):
        assert record["agent_review"]["human_certified"] is False
        assert record["human_review"] == "required"
    assert summary["agent_question_reviews"]["applied"] == {"fix:retained": 1, "drop:withheld": 1}
    assert summary["provenance_counts"]["human_certified_questions"] == 0


def test_rebase_keeps_the_authorized_scope_only_for_the_recorded_v01_correction(
    tmp_path, monkeypatch
):
    from komembench.generation import production_v02

    record = tmp_path / "corrections.json"
    record.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(production_v02, "v01_release_digest", lambda _: "authorized")
    authorized = production_v02.v02_scope(tmp_path)[2]

    # Without a recorded rebase, any change to v0.1 changes the scope.
    monkeypatch.setattr(production_v02, "v01_release_digest", lambda _: "corrected")
    assert production_v02.verified_v01_rebase(tmp_path) is None
    assert production_v02.v02_scope(tmp_path)[2] != authorized

    rebase = production_v02.V01Rebase(
        authorized_digest="authorized",
        corrected_digest="corrected",
        corrections="corrections.json",
        corrections_sha256=production_v02.sha256(b"{}").hexdigest(),
        questions_changed=1,
        note="test",
    )
    monkeypatch.setattr(production_v02, "V01_REBASES", (rebase,))
    assert production_v02.v02_scope(tmp_path)[2] == authorized
    assert production_v02.verified_v01_rebase(tmp_path) == rebase

    # A different change is not covered, and neither is an altered corrections record.
    monkeypatch.setattr(production_v02, "v01_release_digest", lambda _: "something else")
    assert production_v02.v02_scope(tmp_path)[2] != authorized
    monkeypatch.setattr(production_v02, "v01_release_digest", lambda _: "corrected")
    record.write_text("{ }", encoding="utf-8")
    with pytest.raises(BudgetError, match="corrections record"):
        production_v02.verified_v01_rebase(tmp_path)


def test_paid_v02_run_is_refused_on_a_rebased_v01_release(tmp_path, monkeypatch):
    import argparse

    from komembench import cli

    monkeypatch.setattr(cli, "repository", lambda: ROOT)
    monkeypatch.setattr(cli, "verified_v01_rebase", lambda _: object())
    ledger = Ledger(tmp_path)
    ledger.initialize()
    args = argparse.Namespace(
        target_messages=None,
        target_questions=None,
        export_only=False,
        allow_paid=True,
        prices_checked=None,
        cap=None,
    )
    with pytest.raises(BudgetError, match="only --export-only may run"):
        cli.run_v02_command(args, ledger)


def test_manifest_certification_is_one_label_that_says_when_questions_were_corrected():
    from komembench.generation.production_v02 import V01_REBASES
    from komembench.generation.production_v02_export import certification_label

    plain = certification_label(None, None)
    assert "no question is human-certified" in plain and "corrected" not in plain
    for rebase in V01_REBASES:
        label = certification_label(rebase, None)
        assert "corrected" in label and "conversations unchanged" in label
        assert ".komembench" not in label and "v0." not in label


def test_every_recorded_rebase_starts_from_the_authorized_v01_release():
    from komembench.generation.production_v02 import V01_REBASES

    assert len({rebase.authorized_digest for rebase in V01_REBASES}) == 1
    corrected = [rebase.corrected_digest for rebase in V01_REBASES]
    assert len(set(corrected)) == len(corrected)
    assert V01_REBASES[0].authorized_digest not in corrected


V02_BUILDERS = (
    "uniproj",
    "moving",
    "bookclub",
    "startup",
    "bakery",
    "oldfriends",
    "jeju",
    "webtoon",
    "lab",
    "bazaar",
)


def test_v02_plans_stay_frozen_for_the_paid_release(scope):
    from komembench.io import digest

    worlds, _, _ = scope
    # The v0.2 release was authorized and generated against these exact plans; question
    # wording is part of each fingerprint. Changing the shared templates must not move it.
    assert (
        digest([w.plan.fingerprint for w in worlds])
        == "9fe5662695c4019586179a6c61b9e06045316c732300d78a7bd1793318128b58"
    )
    assert all(w.spec.phrasing == "v0.2" for w in worlds)


def test_revised_phrasing_fixes_wording_without_changing_questions():
    import re

    from komembench.planning import v02_worlds
    from komembench.planning.v02 import ATTACH, REVISED_TEMPLATES

    for kind in ("hop_code", "hop_owner", "hop_owner_first", "hop_keeper", "hop_unknown"):
        for phrasing in REVISED_TEMPLATES[kind]:
            assert not re.search(r"들고 있|놓인|\|이\} 있는 곳", phrasing), phrasing
    for name in V02_BUILDERS:
        before = getattr(v02_worlds, name)().plan.blueprint.questions
        after = getattr(v02_worlds, name)("revised").plan.blueprint.questions
        assert [(q.id, q.scene_id, q.facts, q.perspective) for q in before] == [
            (q.id, q.scene_id, q.facts, q.perspective) for q in after
        ]
        for question in after:
            text = question.text
            assert not any(f"의 {label}" in text for label, p in ATTACH.items() if p != "의")
            assert "다들" not in text and "라고 부르는 사람" not in text
            assert not re.search(r"(\S+)[이가] 들은 \1의 ", text), text
