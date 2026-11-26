"""Offline-first benchmark and paid-generation entry points."""

import argparse
import json
import os
import shlex
import sys
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import BaseModel, TypeAdapter
from yaml import YAMLError

from komembench.evaluation.baselines import (
    load_dev_references,
    permitted_messages,
    question_view,
    run_dev_baselines,
)
from komembench.evaluation.llm_batch import (
    count_prompts,
    experiment_entries,
    plan_requests,
    quote,
    read_preflight,
    run_batch,
)
from komembench.evaluation.llm_results import publish
from komembench.evaluation.memory import (
    BUILT_IN,
    SubprocessMemory,
    lexical_reader,
    run_memory_benchmark,
    runner_reader,
)
from komembench.evaluation.metrics import evaluate
from komembench.evaluation.semantic import (
    judgment_from_llm,
    read_judgments,
    rule_judgments,
    semantic_layer,
    semantic_queue,
)
from komembench.evaluation.statistics import add_intervals, paired_comparison, regression_report
from komembench.generation.batch import AnthropicTransport
from komembench.generation.budget import BudgetError, Ledger, LedgerData, entry_id, retrieve, submit
from komembench.generation.pilot import check_budget, preview_pilot_retry, run_pilot, scope
from komembench.generation.pilot_quality import pilot_quality
from komembench.generation.pipeline import (
    BatchPreview,
    artifact_hash,
    bundle,
    collect,
    dry_run,
    export_public,
    ready,
    write_dataset,
)
from komembench.generation.pricing import (
    ABSOLUTE_CAP,
    DEFAULT_RATES,
    ZERO,
    Rates,
)
from komembench.generation.production import (
    PRODUCTION_CAP,
    ProductionApproval,
    check_production_budget,
    preview_production,
    production_entries,
    production_scope,
    run_production,
)
from komembench.generation.production_v02 import (
    V02_DIRECTORY,
    V02_MAX_CAP,
    V02Approval,
    check_v02_budget,
    collect_v02_work,
    preview_v02,
    run_v02,
    v02_entries,
    v02_scope,
    verified_v01_rebase,
)
from komembench.generation.prompts import HAIKU, SONNET, GenerationConfig, allocate
from komembench.generation.question_review import QuestionReview, question_packet
from komembench.generation.scene_review import active_draft, packet, review_path, revise
from komembench.io import atomic_text, canonical, digest, read_jsonl, write_json, write_jsonl
from komembench.models import QuestionCandidate, Submission
from komembench.planning.world import Plan, plan_blueprint
from komembench.privacy import (
    hidden_split,
    reference_certification,
    require_private_destination,
)
from komembench.reporting.markdown import render
from komembench.reporting.public import redact
from komembench.reproducibility import run_manifest
from komembench.validation.alignment import (
    Draft,
    SceneReview,
    draft_hash,
    inspect_scene,
    verify_review,
)
from komembench.validation.dataset import load_dataset, validate_dataset, validate_splits
from komembench.validation.quality import audit_quality
from komembench.validation.reasoning import (
    audit_reasoning,
    superseded_answers,
    validated_depths,
)


def display(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str, allow_nan=False))


def repository() -> Path:
    current = Path.cwd().resolve()
    for parent in [current, *current.parents]:
        if (
            (parent / "pyproject.toml").is_file()
            and (parent / "generation" / "blueprints").is_dir()
            and 'name = "komembench"' in (parent / "pyproject.toml").read_text(encoding="utf-8")
        ):
            return parent
    raise ValueError("generation and ledger commands require a KoMemBench source checkout")


def plans_for(args: argparse.Namespace) -> list[Plan]:
    paths = args.scenario or (
        sorted((repository() / "generation" / "blueprints").glob("pilot-*.yaml"))
        if args.pilot
        else []
    )
    if not paths:
        raise ValueError("select --pilot or supply one or more --scenario files")
    return [plan_blueprint(path, args.seed) for path in paths]


def configuration(args: argparse.Namespace) -> tuple[GenerationConfig, dict[str, Rates]]:
    config = (
        GenerationConfig.model_validate_json(args.config.read_bytes())
        if args.config
        else GenerationConfig()
    )
    if args.sonnet_fraction is not None:
        config = GenerationConfig.model_validate(
            {
                **config.model_dump(),
                "sonnet_fraction": args.sonnet_fraction,
            }
        )
    prices = (
        TypeAdapter(dict[str, Rates]).validate_json(args.rates.read_bytes())
        if args.rates
        else DEFAULT_RATES
    )
    return config, prices


def client() -> AnthropicTransport:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise BudgetError("export ANTHROPIC_API_KEY for live operations")
    return AnthropicTransport(api_key)


def safe_live(operation: Any, label: str) -> Any:
    try:
        return operation()
    except BudgetError:
        raise
    except Exception as exc:
        # Avoid printing SDK request bodies or secrets.
        status = getattr(exc, "status_code", None)
        outcome = f"HTTP {status}" if isinstance(status, int) else type(exc).__name__
        raise BudgetError(f"{label} failed ({outcome}); local state remains recoverable") from exc


def run_v02_command(args: argparse.Namespace, ledger: Ledger) -> int:
    """Preview, authorize once, and resume the Sonnet-only v0.2 expansion."""
    if (args.target_messages or 20000, args.target_questions or 500) != (20000, 500):
        raise BudgetError("the KoMemBench v0.2 manifest targets 20000 messages and 500 questions")
    root = repository()
    worlds, threads, scope_hash = v02_scope(root)
    directory = ledger.directory / V02_DIRECTORY
    approval_path = directory / "authorization.json"
    data = ledger.read()
    approval = None
    if approval_path.exists():
        approval = V02Approval.model_validate_json(approval_path.read_bytes())
        if approval.scope_hash != scope_hash:
            raise BudgetError("recorded v0.2 authorization does not match the current scope")
    elif v02_entries(data):
        raise BudgetError("the original v0.2 authorization must be restored before resuming")
    preview = preview_v02(worlds, threads, data, scope_hash)
    if getattr(args, "export_only", False):
        # Rebuild the release from settled results only: no network and no spending.
        requests, _, accepted, status = collect_v02_work(threads, data, directory)
        if requests or data.pending:
            raise BudgetError("v0.2 export-only needs every generated request to be settled")
        from komembench.generation.production_v02_export import export_v02

        summary = export_v02(root, ledger, worlds, accepted, status)
        display(summary)
        return 0 if summary["status"] == "auto_validated_complete" else 2
    if not args.allow_paid:
        display(preview)
        return 0
    if verified_v01_rebase(root):
        raise BudgetError(
            "v0.2 was rebased onto a corrected v0.1 release; only --export-only may run"
        )
    if args.prices_checked != date.today():
        raise BudgetError("v0.2 production requires the current --prices-checked date")
    if approval is None:
        cap = args.cap
        remaining = ABSOLUTE_CAP - data.actual - data.pending
        if cap is None or not ZERO < cap <= min(V02_MAX_CAP, remaining):
            raise BudgetError(
                f"pass --cap at most {min(V02_MAX_CAP, remaining)} USD for the v0.2 authorization"
            )
        if not sys.stdin.isatty():
            raise BudgetError("v0.2 production requires one interactive owner authorization")
        display(preview)
        phrase = f"PAY V02 {scope_hash[:16]} UP TO {cap}"
        if input(f"Type {phrase} to authorize the complete v0.2 run: ").strip() != phrase:
            raise BudgetError("the v0.2 run was not authorized")
        approval = V02Approval(
            scope_hash=scope_hash,
            cap_usd=cap,
            approved_at=datetime.now().astimezone(),
            prices_checked=args.prices_checked.isoformat(),
        )
        with ledger.lock():
            check_v02_budget(ledger.read(), approval)
            if not approval_path.exists():
                write_json(approval_path, approval)
                for world in worlds:
                    write_json(
                        directory / "world-plans" / f"{world.plan.blueprint.scenario_id}.json",
                        world.plan,
                    )
    check_v02_budget(data, approval)
    transport = client()
    safe_live(partial(transport.check_model, SONNET, 8262, "between_tools"), "Sonnet metadata")
    accepted, status = safe_live(
        partial(
            run_v02,
            ledger,
            transport,
            directory,
            threads,
            approval,
            progress=lambda row: print(json.dumps(row, ensure_ascii=False), flush=True),
        ),
        "v0.2 generation",
    )
    from komembench.generation.production_v02_export import export_v02

    summary = export_v02(root, ledger, worlds, accepted, status)
    display(summary)
    return 0 if summary["status"] == "auto_validated_complete" else 2


def generation_command(args: argparse.Namespace, ledger: Ledger) -> int:
    if args.command == "run-production" and args.version == "v0.2":
        return run_v02_command(args, ledger)
    if args.command == "run-production":
        args.target_messages = args.target_messages or 10000
        args.target_questions = args.target_questions or 200
        if (args.target_messages, args.target_questions) != (10000, 200):
            raise BudgetError(
                "the KoMemBench v0.1 manifest targets 10000 messages and 200 questions"
            )
        worlds, threads, selected, scope_hash = production_scope(ledger.directory)
        directory = ledger.directory / "production-v01"
        approval_path = directory / "authorization.json"
        approval = ProductionApproval(scope_hash=scope_hash, cap_usd=PRODUCTION_CAP)
        data = ledger.read()
        if approval_path.exists():
            if ProductionApproval.model_validate_json(approval_path.read_bytes()) != approval:
                raise BudgetError(
                    "recorded production authorization does not match the current scope"
                )
        elif production_entries(data):
            raise BudgetError(
                "the original production authorization must be restored before resuming"
            )
        if not args.allow_paid:
            display(preview_production(threads, selected, data, approval))
            return 0
        if args.prices_checked != date.today():
            raise BudgetError("production requires the current --prices-checked date")
        check_production_budget(data, approval)
        if not approval_path.exists():
            if not sys.stdin.isatty():
                raise BudgetError("production requires one interactive run authorization")
            display(preview_production(threads, selected, data, approval))
            phrase = f"PAY PRODUCTION {scope_hash[:16]}"
            if input(f"Type {phrase} to authorize the complete production run: ").strip() != phrase:
                raise BudgetError("the production run was not authorized")
            with ledger.lock():
                check_production_budget(ledger.read(), approval)
                if not approval_path.exists():
                    write_json(approval_path, approval)
                    for world in worlds:
                        write_json(
                            directory / "world-plans" / f"{world.blueprint.scenario_id}.json", world
                        )
        transport = client()
        for model, mode in [(SONNET, "between_tools"), (HAIKU, "disabled")]:
            safe_live(partial(transport.check_model, model, 8262, mode), f"metadata for {model}")
        accepted, blocked = safe_live(
            partial(
                run_production,
                ledger,
                transport,
                directory,
                threads,
                selected,
                approval,
                progress=lambda row: print(json.dumps(row, ensure_ascii=False), flush=True),
            ),
            "production generation",
        )
        from komembench.generation.production_export import export_production

        summary = export_production(repository(), ledger, worlds, accepted, blocked)
        display(summary)
        return 2 if blocked else 0
    if args.command == "run-pilot":
        plans = plans_for(args)
        assignments = scope(plans)
        check_budget(ledger.read())
        if not args.allow_paid or args.prices_checked != date.today() or not sys.stdin.isatty():
            raise BudgetError(
                "the full pilot requires --allow-paid, current prices and interactive authorization"
            )
        identity = digest([[p.fingerprint for p in plans], sorted(assignments.items()), "2.00"])
        phrase = f"PAY PILOT {identity[:16]}"
        if (
            input(
                f"Type {phrase} to authorize up to $2.00 for the five-wave, 300-message pilot: "
            ).strip()
            != phrase
        ):
            raise BudgetError("the full paid pilot was not authorized")
        transport = client()
        for model, mode in [(SONNET, "between_tools"), (HAIKU, "disabled")]:
            safe_live(partial(transport.check_model, model, 5012, mode), f"metadata for {model}")
        safe_live(partial(run_pilot, plans, ledger, transport, confirmed=True), "exploratory pilot")
        return 0
    if args.command == "check-provider":
        if not args.live:
            raise ValueError(
                "account model availability requires --live for read-only Models API calls"
            )
        plans = plans_for(args)
        config, _ = configuration(args)
        assignments = allocate(plans, config)
        limits: dict[str, int] = {}
        for plan in plans:
            for scene in plan.blueprint.scenes:
                model = assignments[plan.blueprint.scenario_id, scene.id]
                limits[model] = max(
                    limits.get(model, 0),
                    512 + config.output_tokens_per_message * scene.target_messages,
                )
        transport = client()
        thinking = {SONNET: "between_tools", HAIKU: "disabled"}
        display(
            {
                "operation": "GET Models API metadata only",
                "models": [
                    safe_live(
                        partial(transport.check_model, model, cap, thinking.get(model)),
                        f"metadata for {model}",
                    )
                    for model, cap in sorted(limits.items())
                ],
            }
        )
        return 0
    if args.command == "pilot-quality":
        initialized = ledger.path.exists() or ledger.marker.exists()
        data = ledger.read() if initialized else LedgerData(ceiling_usd=ABSOLUTE_CAP)
        report = pilot_quality(plans_for(args), data, ledger.directory, args.approved)
        if args.output:
            write_json(args.output, report)
        else:
            display(report)
        return 0
    if args.command == "budget":
        if args.action == "init":
            ledger.initialize(args.ceiling)
        elif args.action == "set-pilot":
            ceiling = args.pilot_ceiling
            if ceiling is None or not ceiling.is_finite() or not 0 < ceiling <= ABSOLUTE_CAP:
                raise BudgetError("specify a positive pilot ceiling up to $30")
            data = ledger.read()
            if ceiling > data.ceiling_usd:
                raise BudgetError("pilot ceiling must fit within the project ceiling")
            phrase = f"SET PILOT {ceiling:.2f}"
            if (
                ceiling != round(ceiling, 2)
                or not sys.stdin.isatty()
                or input(f"Type {phrase} to approve the pilot allocation: ").strip() != phrase
            ):
                raise BudgetError("pilot allocation change requires interactive owner approval")
            ledger.set_pilot_ceiling(ceiling)
        elif args.pilot_ceiling is not None:
            raise BudgetError("--pilot-ceiling is only available with budget set-pilot")
        display(ledger.read().summary())
        return 0
    if args.command in {"preview", "submit"}:
        plans = plans_for(args)
        config, rates = configuration(args)
        initialized = ledger.path.exists() or ledger.marker.exists()
        data = (
            LedgerData(ceiling_usd=ABSOLUTE_CAP)
            if args.command == "preview" and not initialized
            else ledger.read()
        )
        if args.sonnet_retry and not args.provisional_retry:
            raise BudgetError("--sonnet-retry requires --provisional-retry")
        if args.provisional_retry and (
            not args.pilot
            or not args.retry
            or args.seed != 42
            or args.config
            or args.rates
            or args.sonnet_fraction is not None
        ):
            raise BudgetError(
                "--provisional-retry requires --pilot --retry and the fixed pilot configuration"
            )

        def prepare(current: LedgerData) -> BatchPreview:
            if args.provisional_retry:
                return preview_pilot_retry(
                    plans, current, ledger.directory, args.retry, sonnet_retry=args.sonnet_retry
                )
            return ready(
                plans, config, rates, current, ledger.directory, args.retry, pilot=args.pilot
            )

        batch = prepare(data)
        batch_requests = [c.request for c in batch.requests]
        local_id = entry_id(batch_requests) if batch_requests else None
        budget = data.summary()
        pilot_reserved = sum(
            (c.forecast.reserved_usd for c in batch.requests if c.request.in_pilot), ZERO
        )
        reserved = Decimal(batch.reserved_usd)
        projected = data.actual + data.pending + reserved
        fits = True
        try:
            data.commit(reserved, pilot_reserved)
        except BudgetError:
            if args.command == "submit":
                raise
            fits = False
        if args.command == "preview":
            display(
                {
                    **batch.model_dump(mode="json"),
                    "local_batch_id": local_id,
                    "budget": budget,
                    "ledger_initialized": initialized,
                    "fits": fits,
                }
            )
            return 0
        if not args.allow_paid:
            raise BudgetError("live submission requires --allow-paid and interactive confirmation")
        if bool(args.retry) != bool(args.retry_reason):
            raise BudgetError("explicit retry needs both --retry and --retry-reason")
        if not batch_requests:
            raise BudgetError(f"no scenes ready: {batch.excluded}")
        if args.prices_checked != date.today() or not sys.stdin.isatty():
            raise BudgetError(
                "confirm current official prices with --prices-checked YYYY-MM-DD in an interactive terminal"
            )
        display(
            {
                "local_batch_id": local_id,
                "requests": len(batch_requests),
                "scenes": [
                    {
                        "scenario_id": c.request.scenario_id,
                        "scene_id": c.request.scene_id,
                        "model": c.request.model,
                        **c.forecast.model_dump(mode="json"),
                    }
                    for c in batch.requests
                ],
                "estimated_usd": batch.estimated_usd,
                "reserved_usd": batch.reserved_usd,
                "budget": budget,
                "projected_commitment_usd": projected,
                "excluded": batch.excluded,
            }
        )
        token = f"PAY {local_id}"
        if input(f"Type {token} to authorize this paid batch: ").strip() != token:
            raise BudgetError("paid batch was not authorized")

        def recheck(current: LedgerData) -> None:
            latest = prepare(current)
            if [
                c.request for c in latest.requests
            ] != batch_requests or latest.expected_previous != batch.expected_previous:
                raise BudgetError(
                    "ready requests changed during authorization; preview and confirm again"
                )

        transport = client()
        for request in {
            r.model: r for r in sorted(batch_requests, key=lambda r: r.max_tokens)
        }.values():
            safe_live(
                partial(
                    transport.check_model,
                    request.model,
                    request.max_tokens,
                    request.params.get("thinking", {}).get("type"),
                ),
                f"metadata for {request.model}",
            )
        submitted = submit(
            ledger,
            transport,
            batch_requests,
            rates,
            allowed=True,
            confirmed=True,
            retry_reason=args.retry_reason,
            expected_previous=batch.expected_previous,
            recheck=recheck,
        )
        display({"local_batch_id": submitted.id, "provider_batch_id": submitted.provider_id})
        return 0
    if args.command in {"status", "retrieve", "reconcile", "resume"}:
        entry = ledger.read().find(args.batch) if args.batch else None
        if args.command == "status" and args.live:
            if entry is None or entry.provider_id is None:
                raise BudgetError("live status requires a recorded provider batch ID")
            remote = safe_live(lambda: client().retrieve(entry.provider_id), "status")
            display({"provider_batch_id": remote.id, "processing_status": remote.status})
        elif args.command == "resume" and not args.live:
            display(ledger.read().summary())
        elif args.command == "status" or (args.command == "reconcile" and not args.live):
            if entry is None:
                raise BudgetError("specify a local batch ID")
            display(
                {
                    "local_batch_id": entry.id,
                    "provider_batch_id": entry.provider_id,
                    "state": entry.state,
                    "requests": [
                        i.model_dump(
                            mode="json", exclude={"request": {"params"}, "result": {"raw_response"}}
                        )
                        for i in entry.items
                    ],
                    "actual_usd": [str(i.actual) for i in entry.items],
                }
            )
        else:
            if entry is None or not args.live:
                raise BudgetError("remote retrieval requires a local batch ID and --live")
            local_id = entry.id
            if not entry.settled:
                entry = safe_live(
                    lambda: retrieve(ledger, client(), local_id, args.recover_provider_id),
                    "retrieval and reconciliation",
                )
            display(
                {
                    "local_batch_id": entry.id,
                    "state": entry.state,
                    "issues": [i.result.issue for i in entry.items if i.result and i.result.issue],
                    "budget": ledger.read().summary(),
                }
            )
        return 0
    if args.command in {"inspect-scene", "review-scene", "revise-scene"}:
        plan = plan_blueprint(args.scenario, args.seed)
        data = ledger.read()
        entry = data.find(args.batch)
        item = next((i for i in entry.items if i.request.custom_id == args.request_id), None)
        if (
            item is None
            or item.request.plan_hash != plan.fingerprint
            or (item.result is None or item.result.draft is None)
        ):
            raise ValueError("no draft for this batch, request and scenario plan")
        scene = next(s for s in plan.blueprint.scenes if s.id == item.request.scene_id)
        draft = active_draft(ledger.directory, item, plan, scene)
        assert draft is not None
        if args.command == "inspect-scene":
            value = packet(plan, scene, item, draft, data, ledger.directory)
            if args.output:
                write_json(args.output, value)
            else:
                display(value)
            return 0
        with ledger.lock():
            data = ledger.read()
            if args.command == "revise-scene":
                hashed = revise(
                    ledger.directory,
                    data,
                    item,
                    plan,
                    scene,
                    Draft.model_validate_json(args.draft.read_bytes()),
                    args.draft_hash,
                    args.editor,
                    args.notes,
                )
                display({"draft_hash": hashed, "status": "awaiting_human_review"})
                return 0
            if item != data.latest(item.request.scene_key):
                raise ValueError("only the current attempt can be reviewed")
            draft = active_draft(ledger.directory, item, plan, scene)
            assert draft is not None
            hashed = draft_hash(plan, scene, draft)
            review = SceneReview.model_validate_json(args.review.read_bytes())
            if review.draft_hash != hashed or (
                review.decision == "approved" and inspect_scene(plan, scene, draft).errors
            ):
                raise ValueError("review hash mismatch or automatic validation failed")
            verify_review(scene, draft, review)
            path = review_path(ledger.directory, item.request.custom_id, hashed)
            if path.exists():
                raise ValueError("this draft already has a recorded review")
            write_json(path, review)
        return 0
    if args.command == "assemble":
        plan = plan_blueprint(args.scenario, args.seed)
        question_plan = (
            plan_blueprint(args.questions_from, args.seed) if args.questions_from else None
        )
        supplemental = (
            TypeAdapter(dict[str, list[str]]).validate_json(args.supplemental_evidence.read_bytes())
            if args.supplemental_evidence
            else None
        )
        with ledger.lock():
            dataset, provenance = collect(
                plan, ledger.read(), ledger.directory, question_plan, supplemental
            )
            if args.review is not None and args.output is not None:
                question_review = QuestionReview.model_validate_json(args.review.read_bytes())
                write_dataset(args.output, dataset, provenance, question_review)
                return 0
        if args.review is None:
            candidates = [
                QuestionCandidate.model_validate(row) for row in provenance["question_candidates"]
            ]
            value = {
                "artifact_hash": artifact_hash(dataset, provenance),
                "status": "awaiting_human_review",
                "questions": question_packet(dataset, candidates, blind=args.blind),
            }
            if args.output:
                write_json(args.output, value)
            else:
                display(value)
        else:
            raise ValueError("--review requires --output")
        return 0
    raise ValueError("unknown generation command")


def schemas(directory: Path) -> None:
    from komembench.models import Conversation, Gold, Question

    models: dict[str, type[BaseModel]] = {
        "conversation": Conversation,
        "question": Question,
        "submission": Submission,
        "gold": Gold,
    }
    for name, model in models.items():
        schema = model.model_json_schema()
        schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
        schema["$id"] = f"https://komembench.invalid/schema/0.1/{name}.schema.json"
        if name == "submission":
            schema["if"] = {"required": ["abstained"], "properties": {"abstained": {"const": True}}}
            schema["then"] = {"properties": {"answer": {"type": "null"}}}
            schema["else"] = {
                "required": ["answer"],
                "properties": {"answer": {"not": {"type": "null"}}},
            }
        write_json(directory / f"{name}.schema.json", schema)


def offline(args: argparse.Namespace) -> int | None:
    if args.command == "gold-review":
        from komembench.review.server import serve
        from komembench.review.workflow import ReviewWorkflow, summary_json

        if args.check_only:
            print(summary_json(ReviewWorkflow.from_repository(repository())))
        else:
            serve(repository(), port=args.port, open_browser=not args.no_browser)
    elif args.command == "plan":
        plan = plan_blueprint(args.scenario, args.seed)
        if args.output:
            write_json(args.output, plan)
        else:
            display(plan.model_dump(mode="json"))
    elif args.command == "generate":
        config, rates = configuration(args)
        display(dry_run(plans_for(args), config, rates, args.output, pilot=args.pilot))
    elif args.command == "schemas":
        schemas(args.output)
    elif args.command in {"validate", "audit-splits"}:
        if args.command == "validate":
            data = load_dataset(args.dataset, include_gold=not args.provisional_dev)
            references = load_dev_references(args.dataset, data) if args.provisional_dev else None
            report = validate_dataset(data, provisional=references)
        else:
            datasets = [load_dataset(path) for path in args.datasets]
            report = validate_splits(datasets)
            for data in datasets:
                quality = validate_dataset(data)
                report.checks_passed += quality.checks_passed
                report.errors.extend(quality.errors)
                report.review_flags.extend(quality.review_flags)
        value: dict[str, Any] = {
            **report.model_dump(mode="json"),
            "checks_failed": len(report.errors),
            "requires_review": len(report.review_flags),
        }
        if args.output:
            write_json(args.output, value)
        display(value)
        return int(bool(report.errors))
    elif args.command == "evaluate":
        data = load_dataset(args.dataset, include_gold=not args.provisional_dev)
        references = load_dev_references(args.dataset, data) if args.provisional_dev else None
        audit = json.loads(args.reasoning_audit.read_bytes()) if args.reasoning_audit else None
        scores = evaluate(
            data,
            read_jsonl(args.predictions, Submission),
            track=args.track,
            provisional=references,
            superseded=superseded_answers(audit) if audit else None,
            validated_depths=validated_depths(audit) if audit else None,
        )
        scores.update(reference_certification(args.dataset))
        add_intervals(scores, seed=args.seed)
        scores["manifest"] = run_manifest(
            args.dataset,
            data,
            command=sys.argv[1:],
            configuration={"track": args.track, "bootstrap_seed": args.seed},
            metadata=json.loads(args.run_metadata.read_bytes()) if args.run_metadata else None,
        )
        if audit:
            scores["reasoning_audit_version"] = audit["audit_version"]
        if args.judgments:
            scores["semantic"] = semantic_layer(
                scores, read_judgments(args.judgments), require_hashes=True
            )
        if args.public:
            scores = redact(scores)
        elif args.output and hidden_split(data.conversations):
            require_private_destination(args.output, "a per-question Dev/Test evaluation")
        if args.output:
            write_json(args.output, scores)
        else:
            display(scores)
    elif args.command == "semantic-queue":
        require_private_destination(args.output, "the semantic review queue")
        data = load_dataset(args.dataset, include_gold=not args.provisional_dev)
        references = load_dev_references(args.dataset, data) if args.provisional_dev else None
        annotations = list(references if references is not None else data.gold or [])
        predictions = read_jsonl(args.predictions, Submission)
        scores = evaluate(data, predictions, provisional=references)
        by_question = {q.question_id: q for q in data.questions}
        by_gold = {g.question_id: g for g in annotations}
        by_prediction = {p.question_id: p for p in predictions}
        queue = semantic_queue(scores, by_question, by_gold, by_prediction)
        atomic_text(args.output, "".join(canonical(row) + "\n" for row in queue))
        rules = rule_judgments(scores["questions"], by_prediction, by_gold)
        if args.rule_judgments:
            require_private_destination(args.rule_judgments, "rule judgments")
            write_jsonl(args.rule_judgments, rules)
        display({"queued": len(queue), "rule_equivalent": len(rules)})
    elif args.command == "semantic-import":
        require_private_destination(args.output, "LLM judgments")
        queued = {
            (row["question_id"], row["prediction_answer_sha256"]): row
            for row in map(json.loads, args.queue.read_text(encoding="utf-8").splitlines())
        }
        imported = []
        for line in args.responses.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            response = json.loads(line)
            item = queued.get((response["question_id"], response["prediction_answer_sha256"]))
            if item is None:
                raise ValueError(f"{response['question_id']}: response does not match the queue")
            imported.append(
                judgment_from_llm(
                    item,
                    response["output"],
                    provider=args.provider,
                    model=args.model,
                    configuration=json.loads(args.configuration),
                    created_at=datetime.fromisoformat(response["created_at"]),
                )
            )
        write_jsonl(args.output, imported)
        display({"imported": len(imported)})
    elif args.command == "compare":
        baseline = json.loads(args.baseline.read_bytes())
        candidate = json.loads(args.candidate.read_bytes())
        if "questions" not in baseline or "questions" not in candidate:
            raise ValueError("comparison needs private evaluation files with per-question rows")
        if args.mode == "paired":
            comparison = paired_comparison(baseline, candidate, metric=args.metric, seed=args.seed)
        else:
            comparison = regression_report(baseline, candidate, metric=args.metric)
            if args.public:
                comparison["regressed_question_ids"] = len(comparison["regressed_question_ids"])
                comparison["improved_question_ids"] = len(comparison["improved_question_ids"])
        if args.public:
            for groups in comparison.get("groups", {}).values():
                for key in [k for k, v in groups.items() if v["small_sample"]]:
                    groups.pop(key)
        elif args.output:
            require_private_destination(args.output, "a per-question comparison")
        if args.output:
            write_json(args.output, comparison)
        display(comparison)
    elif args.command == "memory-run":
        data = load_dataset(args.dataset, include_gold=not args.provisional_dev)
        references = load_dev_references(args.dataset, data) if args.provisional_dev else None
        labels = list(references) if references is not None else data.gold
        if validate_dataset(data, provisional=references).errors:
            raise ValueError("dataset validation failed")
        if labels is not None and hidden_split(data.conversations):
            require_private_destination(args.output, "per-question Dev/Test memory results")
        system: Any
        if args.system_command:
            system = SubprocessMemory(args.system_command)
        else:
            system = BUILT_IN[args.system]()
        prices = (
            {"input_per_mtok": float(args.price_input), "output_per_mtok": float(args.price_output)}
            if args.price_input is not None and args.price_output is not None
            else None
        )
        try:
            result = run_memory_benchmark(
                data,
                system,
                answer=runner_reader(shlex.split(args.reader_runner))
                if args.reader_runner
                else lexical_reader,
                k=args.k,
                references=list(labels) if labels is not None else None,
                prices=prices,
            )
        finally:
            if isinstance(system, SubprocessMemory):
                system.close()
        predictions = result.pop("predictions")
        write_jsonl(args.output / "predictions.jsonl", predictions)
        atomic_text(
            args.output / "retrieval.jsonl", "".join(canonical(r) + "\n" for r in result["rows"])
        )
        manifest = run_manifest(
            args.dataset,
            data,
            command=sys.argv[1:],
            system=result["system"],
            configuration={
                "k": args.k,
                "reader": args.reader_runner or "lexical",
                "track": args.track,
                "prices_usd_per_mtok": prices,
            },
            metadata=json.loads(args.run_metadata.read_bytes()) if args.run_metadata else None,
        )
        summary = {key: result[key] for key in result if key != "rows"}
        if labels is not None:
            scores = evaluate(data, predictions, track=args.track, provisional=references)
            scores.update(reference_certification(args.dataset))
            write_json(args.output / "evaluation.json", scores)
            summary["evaluation"] = redact(scores)
        summary["manifest"] = manifest
        write_json(args.output / "summary.json", summary)
        display(summary["summary"])
    elif args.command == "audit-quality":
        data = load_dataset(args.dataset, include_gold=not args.provisional_dev)
        references = load_dev_references(args.dataset, data) if args.provisional_dev else None
        labels = list(references) if references is not None else data.gold
        if args.dialogue_only:
            labels = None
        if labels is not None and args.output:
            require_private_destination(args.output, "a quality audit with question labels")
        diagnostics = audit_quality(data, list(labels) if labels is not None else None)
        if args.output:
            write_json(args.output, diagnostics)
        display(
            diagnostics.get("summary")
            or {d["scenario_id"]: d["near_repeat_rate"] for d in diagnostics["dialogue"]}
        )
    elif args.command == "audit-references":
        from komembench.validation.references import audit_references, reasoning_controls

        require_private_destination(args.output, "reference triage and reasoning controls")
        data = load_dataset(args.dataset, include_gold=False)
        labels = read_jsonl(args.references, QuestionCandidate)
        diagnostics = audit_references(data, labels)
        controls = None
        if args.reasoning_audit:
            audit = json.loads(args.reasoning_audit.read_bytes())
            controls = reasoning_controls(data, labels, audit)
        write_json(args.output / "references.json", diagnostics)
        if controls is not None:
            atomic_text(
                args.output / "reasoning-controls.jsonl",
                "".join(canonical(row) + "\n" for row in controls),
            )
        display(diagnostics["summary"])
    elif args.command == "prepare-leaderboard":
        from komembench.models import Split
        from komembench.review.readiness import prepare_candidate

        candidate_datasets = {
            s: load_dataset(args.dataset / s.value, include_gold=False)
            for s in (Split.DEV, Split.TEST)
        }
        refs = {
            Split.DEV: read_jsonl(
                args.dataset / "dev/private/provisional-gold.jsonl", QuestionCandidate
            ),
            Split.TEST: read_jsonl(args.test_references, QuestionCandidate),
        }
        audits = {
            Split.DEV: json.loads(args.dev_audit.read_bytes()),
            Split.TEST: json.loads(args.test_audit.read_bytes()),
        }
        display(prepare_candidate(candidate_datasets, refs, audits, args.output))
    elif args.command == "prepare-blind-review":
        from komembench.review.blind import prepare_blind_review

        data = load_dataset(args.dataset, include_gold=args.references is None)
        candidates = (
            read_jsonl(args.references, QuestionCandidate)
            if args.references
            else [
                QuestionCandidate.model_validate(
                    g.model_dump(exclude={"review_status", "evidence_sufficiency"})
                )
                for g in data.gold or []
            ]
        )
        display(prepare_blind_review(data, candidates, args.output))
    elif args.command == "audit-reasoning":
        require_private_destination(args.output, "the reasoning audit")
        data = load_dataset(
            args.dataset, include_gold=not (args.provisional_dev or args.references)
        )
        references = load_dev_references(args.dataset, data) if args.provisional_dev else None
        organizer = read_jsonl(args.references, QuestionCandidate) if args.references else None
        audited: list[QuestionCandidate] = list(
            organizer
            if organizer is not None
            else references
            if references is not None
            else data.gold or []
        )
        if (
            not audited
            or validate_dataset(data, provisional=references, references=organizer).errors
        ):
            raise ValueError("the reasoning audit requires a valid dataset with references")
        result = audit_reasoning(
            data,
            audited,
            plans=load_plans(args.plan, args.seed),
            alignment=load_alignment(args.provenance) if args.provenance else None,
            top_k=args.top_k,
            min_hop_gap=args.min_hop_gap,
            require_world_coverage=bool(args.plan) and not args.allow_gold_only,
        )
        write_json(args.output, result)
        display(result["summary"])
    elif args.command == "dev-baseline":
        if not args.llm_batch and (
            args.approved_max_usd or args.recover_provider_id or args.diagnostic_review
        ):
            raise ValueError("paid, recovery, and diagnostic flags require --llm-batch")
        if args.recover_provider_id and args.approved_max_usd is None:
            raise ValueError("provider recovery needs --approved-max-usd to enable provider access")
        data = load_dataset(args.dataset, include_gold=False)
        if args.count_llm_prompts:
            document = safe_live(partial(count_prompts, data, client()), "free Dev token counting")
            planned, blocked = plan_requests(data, document)
            write_json(args.count_llm_prompts, document)
            display(
                {
                    "questions_counted": len(document.questions),
                    "model": document.model,
                    "blockers": blocked,
                    **quote(planned),
                }
            )
        elif args.llm_batch:
            ledger = Ledger(repository() / ".komembench")
            preflight = read_preflight(args.llm_batch)
            requests, blocked = plan_requests(data, preflight)
            references = load_dev_references(args.dataset, data)
            quality = validate_dataset(data, provisional=references)
            if quality.errors:
                raise ValueError(f"Dev validation failed: {quality.errors}")
            if args.approved_max_usd is not None:
                entry = safe_live(
                    partial(
                        run_batch,
                        ledger,
                        client(),
                        requests,
                        args.approved_max_usd,
                        recovery_id=args.recover_provider_id,
                    ),
                    "Dev LLM batch",
                )
            else:
                history = experiment_entries(ledger.read())
                if len(history) != 1 or [i.request for i in history[0].items] != requests:
                    raise ValueError("no matching Dev batch is recorded")
                entry = history[0]
            review = (
                json.loads(args.diagnostic_review.read_bytes()) if args.diagnostic_review else None
            )
            llm_report = publish(
                data,
                references,
                preflight,
                entry,
                ledger.read(),
                blocked,
                args.output,
                review=review,
            )
            display(
                {
                    k: llm_report[k]
                    for k in (
                        "prediction_status_counts",
                        "usage",
                        "actual_usd",
                        "project_remaining_usd",
                    )
                }
            )
        else:
            references = load_dev_references(args.dataset, data)
            display(run_dev_baselines(data, references, args.output, runner=args.runner))
    elif args.command == "report":
        markdown = render(json.loads(args.input.read_text(encoding="utf-8")))
        if args.output:
            atomic_text(args.output, markdown)
        else:
            print(markdown, end="")
    elif args.command == "view":
        data = load_dataset(args.dataset)
        if validate_dataset(data).errors:
            raise ValueError("dataset validation failed")
        question = next((q for q in data.questions if q.question_id == args.question_id), None)
        if question is None:
            raise ValueError("unknown question ID")
        if args.recent_context is not None and (
            args.phase != "question" or args.recent_context < 0
        ):
            raise ValueError("--recent-context requires --phase question and a nonnegative size")
        conversation = next(c for c in data.conversations if c.scenario_id == question.scenario_id)
        messages = permitted_messages(conversation, question)
        if args.phase == "question":
            window = args.recent_context or 0
            messages = messages[-window:] if window else []
        display(
            question_view(conversation, question, messages, ingestion=args.phase == "ingestion")
        )
    elif args.command == "bundle":
        bundle(args.datasets, args.output)
    elif args.command == "export-public":
        export_public(
            load_dataset(args.dataset),
            args.output,
            [load_dataset(p) for p in args.compare],
        )
    else:
        return None
    return 0


def load_plans(paths: list[Path], seed: int) -> list[Plan]:
    plans = []
    for path in paths:
        if path.suffix in {".yaml", ".yml"}:
            plans.append(plan_blueprint(path, seed))
        else:
            plans.append(Plan.model_validate_json(path.read_bytes()))
    return plans


def load_alignment(path: Path | list[Path]) -> dict[str, dict[str, list[str]]]:
    """Read event alignments from single-scenario or multi-scenario provenance."""
    if isinstance(path, list):
        merged: dict[str, dict[str, list[str]]] = {}
        for source in path:
            for scenario, events in load_alignment(source).items():
                current = merged.setdefault(scenario, {})
                for event, ids in events.items():
                    if event in current and current[event] != ids:
                        raise ValueError(f"conflicting event alignment: {scenario}/{event}")
                    current[event] = ids
        return merged
    provenance = json.loads(path.read_bytes())
    alignment = provenance.get("event_alignment")
    if not isinstance(alignment, dict):
        raise ValueError(f"{path}: no event_alignment")
    if "scenario_id" in provenance:
        return {provenance["scenario_id"]: alignment}
    return alignment


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="komembench")
    commands = root.add_subparsers(dest="command", required=True)

    def output(command: argparse.ArgumentParser, default: Path | None = None) -> None:
        command.add_argument("--output", type=Path, default=default)

    def scenario(command: argparse.ArgumentParser, *, multiple: bool = False) -> None:
        if multiple:
            source = command.add_mutually_exclusive_group(required=True)
            source.add_argument("--scenario", type=Path, action="append")
            source.add_argument("--pilot", action="store_true")
        else:
            command.add_argument("--scenario", type=Path, required=True)
        command.add_argument("--seed", type=int, default=42)

    def generation(command: argparse.ArgumentParser) -> None:
        scenario(command, multiple=True)
        command.add_argument("--config", type=Path)
        command.add_argument("--rates", type=Path)
        command.add_argument("--sonnet-fraction", type=float)

    review = commands.add_parser(
        "gold-review", help="open the private local Gold owner-review workflow"
    )
    review.add_argument("--port", type=int, default=8765)
    review.add_argument("--no-browser", action="store_true")
    review.add_argument(
        "--check-only", action="store_true", help="run offline checks and print label-free counts"
    )
    plan = commands.add_parser("plan", help="build and validate a deterministic world plan")
    scenario(plan)
    output(plan)
    generate = commands.add_parser("generate", help="render a complete offline batch plan")
    generation(generate)
    generate.add_argument("--dry-run", action="store_true", required=True)
    output(generate, Path("results/pilot-dry-run"))
    output(commands.add_parser("schemas"), Path("schema"))
    validate = commands.add_parser("validate")
    validate.add_argument("dataset", type=Path)
    validate.add_argument("--provisional-dev", action="store_true")
    output(validate)
    audit = commands.add_parser("audit-splits")
    audit.add_argument("datasets", type=Path, nargs="+")
    output(audit)
    evaluation = commands.add_parser("evaluate")
    evaluation.add_argument("--dataset", type=Path, required=True)
    evaluation.add_argument("--predictions", type=Path, required=True)
    evaluation.add_argument("--track", choices=["long-term-memory", "full-context", "no-memory"])
    evaluation.add_argument("--provisional-dev", action="store_true")
    evaluation.add_argument(
        "--reasoning-audit",
        type=Path,
        help="audit-reasoning output; adds validated-depth groups and stale-answer diagnostics",
    )
    evaluation.add_argument(
        "--judgments", type=Path, help="semantic judgment JSONL; adds a separate semantic layer"
    )
    evaluation.add_argument("--seed", type=int, default=0, help="bootstrap seed")
    evaluation.add_argument("--run-metadata", type=Path, help="JSON: model, provider, sampling")
    evaluation.add_argument(
        "--public",
        action="store_true",
        help="withhold per-question rows and small groups for publication",
    )
    queue = commands.add_parser(
        "semantic-queue", help="list lexical mismatches for semantic review (private output)"
    )
    queue.add_argument("--dataset", type=Path, required=True)
    queue.add_argument("--provisional-dev", action="store_true")
    queue.add_argument("--predictions", type=Path, required=True)
    queue.add_argument("--output", type=Path, required=True)
    queue.add_argument("--rule-judgments", type=Path)
    imports = commands.add_parser(
        "semantic-import", help="record externally obtained LLM judge outputs as judgments"
    )
    imports.add_argument("--queue", type=Path, required=True)
    imports.add_argument("--responses", type=Path, required=True)
    imports.add_argument("--provider", required=True)
    imports.add_argument("--model", required=True)
    imports.add_argument("--configuration", default="{}", help="JSON sampling configuration")
    imports.add_argument("--output", type=Path, required=True)
    memory = commands.add_parser(
        "memory-run", help="stream permitted turns into a memory system and score it offline"
    )
    memory.add_argument("--dataset", type=Path, required=True)
    memory.add_argument("--provisional-dev", action="store_true")
    engine = memory.add_mutually_exclusive_group(required=True)
    engine.add_argument("--system", choices=sorted(BUILT_IN))
    engine.add_argument("--system-command", nargs=argparse.REMAINDER)
    memory.add_argument("--k", type=int, default=10)
    memory.add_argument(
        "--reader-runner", help="quoted answer-generator command; reads one view on stdin"
    )
    memory.add_argument("--run-metadata", type=Path, help="JSON: model, provider, seed, sampling")
    memory.add_argument("--track", default="long-term-memory")
    memory.add_argument("--price-input", type=Decimal, help="USD per million input tokens")
    memory.add_argument("--price-output", type=Decimal, help="USD per million output tokens")
    memory.add_argument("--output", type=Path, required=True)
    quality_audit = commands.add_parser(
        "audit-quality", help="measure repetition, leakage, temporal distance and balance"
    )
    quality_audit.add_argument("--dataset", type=Path, required=True)
    quality_audit.add_argument("--provisional-dev", action="store_true")
    quality_audit.add_argument(
        "--dialogue-only", action="store_true", help="skip label-based checks (public output)"
    )
    quality_audit.add_argument("--output", type=Path)
    references_audit = commands.add_parser(
        "audit-references", help="offline reference triage; never creates human approvals"
    )
    references_audit.add_argument("--dataset", type=Path, required=True)
    references_audit.add_argument("--references", type=Path, required=True)
    references_audit.add_argument("--reasoning-audit", type=Path)
    references_audit.add_argument("--output", type=Path, required=True)
    compare = commands.add_parser(
        "compare", help="paired comparison of two systems or regression across versions"
    )
    compare.add_argument("--baseline", type=Path, required=True)
    compare.add_argument("--candidate", type=Path, required=True)
    compare.add_argument("--mode", choices=["paired", "regression"], default="paired")
    compare.add_argument("--metric", default="answer_exact")
    compare.add_argument("--seed", type=int, default=0)
    compare.add_argument("--public", action="store_true")
    compare.add_argument("--output", type=Path)
    candidate = commands.add_parser(
        "prepare-leaderboard", help="freeze an audited, uncertified release candidate"
    )
    candidate.add_argument("--dataset", type=Path, required=True)
    candidate.add_argument("--test-references", type=Path, required=True)
    candidate.add_argument("--dev-audit", type=Path, required=True)
    candidate.add_argument("--test-audit", type=Path, required=True)
    candidate.add_argument("--output", type=Path, required=True)
    blind_review = commands.add_parser(
        "prepare-blind-review", help="prepare two unanswered independent human review passes"
    )
    blind_review.add_argument("--dataset", type=Path, required=True)
    blind_review.add_argument("--references", type=Path)
    blind_review.add_argument("--output", type=Path, required=True)
    reasoning = commands.add_parser(
        "audit-reasoning", help="check declared multi-hop depth against the dialogue"
    )
    reasoning.add_argument("--dataset", type=Path, required=True)
    reference_source = reasoning.add_mutually_exclusive_group()
    reference_source.add_argument("--provisional-dev", action="store_true")
    reference_source.add_argument(
        "--references",
        type=Path,
        help="organizer-only candidate references, including Test; does not certify Gold",
    )
    reasoning.add_argument(
        "--plan", type=Path, action="append", default=[], help="world plan JSON or blueprint YAML"
    )
    reasoning.add_argument("--seed", type=int, default=42)
    reasoning.add_argument(
        "--provenance",
        type=Path,
        action="append",
        default=[],
        help="repeat for each provenance JSON with event_alignment",
    )
    reasoning.add_argument(
        "--allow-gold-only",
        action="store_true",
        help="explicitly permit unmatched questions when plans are supplied",
    )
    reasoning.add_argument("--top-k", type=int, default=10)
    reasoning.add_argument("--min-hop-gap", type=int, default=2)
    reasoning.add_argument("--output", type=Path, required=True)
    output(evaluation)
    baseline = commands.add_parser("dev-baseline", help="run or score isolated Dev baselines")
    baseline.add_argument("--dataset", type=Path, default=Path("datasets/dev"))
    baseline.add_argument("--output", type=Path, default=Path("results/dev-baselines"))
    mode = baseline.add_mutually_exclusive_group()
    mode.add_argument("--runner", nargs=argparse.REMAINDER, default=[])
    mode.add_argument("--count-llm-prompts", type=Path, metavar="PREFLIGHT_JSON")
    mode.add_argument("--llm-batch", type=Path, metavar="PREFLIGHT_JSON")
    baseline.add_argument("--approved-max-usd", type=Decimal)
    baseline.add_argument("--recover-provider-id")
    baseline.add_argument("--diagnostic-review", type=Path)
    report = commands.add_parser("report")
    report.add_argument("--input", type=Path, required=True)
    output(report)
    view = commands.add_parser("view")
    view.add_argument("--dataset", type=Path, required=True)
    view.add_argument("--question-id", required=True)
    view.add_argument(
        "--phase", choices=["ingestion", "question", "full-context"], default="full-context"
    )
    view.add_argument("--recent-context", type=int)
    combined = commands.add_parser("bundle")
    combined.add_argument("datasets", type=Path, nargs="+")
    combined.add_argument("--output", type=Path, required=True)
    export = commands.add_parser("export-public")
    export.add_argument("--dataset", type=Path, required=True)
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("--compare", type=Path, action="append", default=[])
    budget = commands.add_parser("budget")
    budget.add_argument("action", choices=["init", "show", "set-pilot"])
    budget.add_argument("--ceiling", type=Decimal, default=ABSOLUTE_CAP)
    budget.add_argument("--pilot-ceiling", type=Decimal)
    for command in ("preview", "submit"):
        child = commands.add_parser(command)
        generation(child)
        child.add_argument("--retry", metavar="SCENARIO/SCENE")
        child.add_argument(
            "--provisional-retry",
            action="store_true",
            help="retry one failed exploratory pilot scene",
        )
        child.add_argument(
            "--sonnet-retry",
            action="store_true",
            help="use Sonnet for a separately authorized gallery recovery",
        )
        if command == "submit":
            child.add_argument("--retry-reason")
            child.add_argument("--allow-paid", action="store_true")
            child.add_argument("--prices-checked", type=date.fromisoformat)
    provider = commands.add_parser(
        "check-provider", help="check model availability with read-only API requests"
    )
    generation(provider)
    provider.add_argument("--live", action="store_true")
    run = commands.add_parser("run-pilot", help="run the fixed paid exploratory pilot sequentially")
    run.set_defaults(pilot=True, scenario=None, seed=42)
    run.add_argument("--allow-paid", action="store_true")
    run.add_argument("--prices-checked", type=date.fromisoformat)
    production = commands.add_parser(
        "run-production", help="preview, generate or resume a versioned production dataset"
    )
    production.add_argument("--version", choices=["v0.1", "v0.2"], default="v0.1")
    production.add_argument("--target-messages", type=int)
    production.add_argument("--target-questions", type=int)
    production.add_argument("--allow-paid", action="store_true")
    production.add_argument("--prices-checked", type=date.fromisoformat)
    production.add_argument(
        "--cap", type=Decimal, help="v0.2 only: USD authorization, entered once by the owner"
    )
    production.add_argument(
        "--export-only",
        action="store_true",
        help="v0.2 only: rebuild the release from settled results without any API call",
    )
    quality = commands.add_parser(
        "pilot-quality", help="report measured outcomes and release gates"
    )
    quality.set_defaults(pilot=True, scenario=None)
    quality.add_argument("--seed", type=int, default=42)
    quality.add_argument("--approved", type=Path, action="append", default=[])
    output(quality)
    for command in ("status", "retrieve", "reconcile", "resume"):
        child = commands.add_parser(command)
        child.add_argument("--batch", required=command != "resume")
        child.add_argument("--live", action="store_true")
        child.add_argument("--recover-provider-id")
    for command in ("inspect-scene", "review-scene", "revise-scene"):
        child = commands.add_parser(command)
        scenario(child)
        child.add_argument("--batch", required=True)
        child.add_argument("--request-id", required=True)
        if command == "review-scene":
            child.add_argument("--review", type=Path, required=True)
        elif command == "revise-scene":
            child.add_argument("--draft-hash", required=True)
            child.add_argument("--draft", type=Path, required=True)
            child.add_argument("--editor", required=True)
            child.add_argument("--notes", required=True)
        else:
            output(child)
    assemble = commands.add_parser("assemble")
    scenario(assemble)
    assemble.add_argument("--review", type=Path)
    assemble.add_argument("--blind", action="store_true")
    assemble.add_argument("--questions-from", type=Path)
    assemble.add_argument("--supplemental-evidence", type=Path)
    output(assemble)
    return root


def main() -> int:
    args = parser().parse_args()
    try:
        result = offline(args)
        if result is None:
            result = generation_command(args, Ledger(repository() / ".komembench"))
        return result
    except (ValueError, OSError, ImportError, EOFError, InvalidOperation, YAMLError) as exc:
        print(f"komembench: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
