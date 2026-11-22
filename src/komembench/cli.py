"""Offline-first benchmark and paid-generation entry points."""

import argparse
import json
import os
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from pydantic import BaseModel, TypeAdapter
from yaml import YAMLError

from komembench.evaluation.metrics import evaluate
from komembench.generation.batch import AnthropicTransport
from komembench.generation.budget import BudgetError, Ledger, entry_id, retrieve, submit
from komembench.generation.pipeline import (
    QuestionReview,
    artifact_hash,
    bundle,
    collect,
    dry_run,
    export_public,
    ready,
    review_path,
    write_dataset,
)
from komembench.generation.pricing import ABSOLUTE_CAP, DEFAULT_RATES, Rates
from komembench.generation.prompts import GenerationConfig
from komembench.io import atomic_text, read_jsonl, write_json
from komembench.models import Submission
from komembench.planning.world import Plan, plan_blueprint
from komembench.reporting.markdown import render
from komembench.validation.alignment import SceneReview, draft_hash, inspect_scene
from komembench.validation.dataset import load_dataset, validate_dataset, validate_splits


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
        raise BudgetError(
            f"{label} failed ({type(exc).__name__}); local state remains recoverable"
        ) from exc


def phase_one(args: argparse.Namespace, ledger: Ledger) -> int:
    if args.command == "budget":
        if args.action == "init":
            ledger.initialize(args.ceiling)
        display(ledger.read().summary())
        return 0
    if args.command in {"preview", "submit"}:
        plans = plans_for(args)
        config, rates = configuration(args)
        data = ledger.read()
        batch = ready(plans, config, rates, data, ledger.directory, args.retry)
        batch_requests = [c.request for c in batch.requests]
        local_id = entry_id(batch_requests) if batch_requests else None
        budget = data.summary()
        projected = data.actual + data.pending + Decimal(batch.reserved_usd)
        if args.command == "preview":
            display(
                {
                    **batch.model_dump(mode="json"),
                    "local_batch_id": local_id,
                    "budget": budget,
                    "fits": projected <= data.ceiling_usd,
                }
            )
            return 0
        if not args.allow_paid:
            raise BudgetError("live submission requires --allow-paid and interactive confirmation")
        if bool(args.retry) != bool(args.retry_reason):
            raise BudgetError("explicit retry needs both --retry and --retry-reason")
        if not batch_requests:
            raise BudgetError(f"no scenes ready: {batch.excluded}")
        if projected > data.ceiling_usd:
            raise BudgetError(f"projected commitment ${projected} exceeds ${data.ceiling_usd}")
        if args.prices_checked != date.today() or not sys.stdin.isatty():
            raise BudgetError(
                "confirm current official prices with --prices-checked YYYY-MM-DD in an interactive terminal"
            )
        display(
            {
                "local_batch_id": local_id,
                "requests": len(batch_requests),
                "scenes": [f"{r.scenario_id}/{r.scene_id}" for r in batch_requests],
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
        submitted = submit(
            ledger,
            client(),
            batch_requests,
            rates,
            allowed=True,
            confirmed=True,
            retry_reason=args.retry_reason,
            expected_previous=batch.expected_previous,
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
                        i.model_dump(mode="json", exclude={"request": {"params"}})
                        for i in entry.items
                    ],
                    "actual_usd": [str(i.actual) for i in entry.items],
                }
            )
        else:
            if entry is None or not args.live:
                raise BudgetError("remote retrieval requires a local batch ID and --live")
            local_id = entry.id
            if entry.state != "reconciled":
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
    if args.command in {"inspect-scene", "review-scene"}:
        plan = plan_blueprint(args.scenario, args.seed)
        entry = ledger.read().find(args.batch)
        item = next((i for i in entry.items if i.request.custom_id == args.request_id), None)
        if (
            item is None
            or item.request.plan_hash != plan.fingerprint
            or (item.result is None or item.result.draft is None)
        ):
            raise ValueError("no draft for this batch, request and scenario plan")
        scene = next(s for s in plan.blueprint.scenes if s.id == item.request.scene_id)
        draft = item.result.draft
        hashed = draft_hash(plan, scene, draft)
        quality = inspect_scene(plan, scene, draft)
        if args.command == "inspect-scene":
            display(
                {
                    "draft_hash": hashed,
                    "quality": quality.model_dump(mode="json"),
                    "planned_scene": scene.model_dump(mode="json"),
                    "dialogue": draft.model_dump(mode="json"),
                    "canonical_scene_input": json.loads(
                        item.request.params["messages"][0]["content"]
                    ),
                }
            )
            return 0
        if args.draft_hash != hashed or (args.decision == "approved" and quality.errors):
            raise ValueError("review hash mismatch or automatic validation failed")
        review = SceneReview(
            draft_hash=hashed,
            reviewer=args.reviewer,
            decision=args.decision,
            notes=args.notes,
        )
        with ledger.lock():
            if review_path(ledger.directory, item.request.custom_id).exists():
                raise ValueError("this draft already has a recorded review")
            write_json(review_path(ledger.directory, item.request.custom_id), review)
        return 0
    if args.command == "assemble":
        plan = plan_blueprint(args.scenario, args.seed)
        dataset, provenance = collect(plan, ledger.read(), ledger.directory)
        if args.review is None:
            display(
                {
                    "artifact_hash": artifact_hash(dataset, provenance),
                    "dataset": dataset.model_dump(mode="json"),
                    "provenance": provenance,
                }
            )
        elif args.output is not None:
            question_review = QuestionReview.model_validate_json(args.review.read_bytes())
            write_dataset(args.output, dataset, provenance, question_review)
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
    if args.command == "plan":
        plan = plan_blueprint(args.scenario, args.seed)
        if args.output:
            write_json(args.output, plan)
        else:
            display(plan.model_dump(mode="json"))
    elif args.command == "generate":
        config, rates = configuration(args)
        display(dry_run(plans_for(args), config, rates, args.output))
    elif args.command == "schemas":
        schemas(args.output)
    elif args.command in {"validate", "audit-splits"}:
        if args.command == "validate":
            report = validate_dataset(load_dataset(args.dataset))
        else:
            datasets = [load_dataset(path) for path in args.datasets]
            report = validate_splits(datasets)
            for data in datasets:
                quality = validate_dataset(data)
                report.checks_passed += quality.checks_passed
                report.errors.extend(quality.errors)
                report.review_flags.extend(quality.review_flags)
        value = {
            **report.model_dump(mode="json"),
            "checks_failed": len(report.errors),
            "requires_review": len(report.review_flags),
        }
        if args.output:
            write_json(args.output, value)
        display(value)
        return int(bool(report.errors))
    elif args.command == "evaluate":
        data = load_dataset(args.dataset)
        scores = evaluate(data, read_jsonl(args.predictions, Submission))
        if args.output:
            write_json(args.output, scores)
        else:
            display(scores)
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
        conversation = next(c for c in data.conversations if c.scenario_id == question.scenario_id)
        messages = [
            m
            for m in conversation.messages
            if m.turn <= question.evaluation_turn
            and (question.perspective is None or question.perspective in m.audience)
        ]
        present = {p for m in messages for p in m.audience}
        if question.perspective:
            present.add(question.perspective)
        display(
            {
                "question": question.model_dump(mode="json"),
                "speakers": [
                    s.model_dump(mode="json") for s in conversation.speakers if s.id in present
                ],
                "messages": [m.model_dump(mode="json") for m in messages],
            }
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
    output(validate)
    audit = commands.add_parser("audit-splits")
    audit.add_argument("datasets", type=Path, nargs="+")
    output(audit)
    evaluation = commands.add_parser("evaluate")
    evaluation.add_argument("--dataset", type=Path, required=True)
    evaluation.add_argument("--predictions", type=Path, required=True)
    output(evaluation)
    report = commands.add_parser("report")
    report.add_argument("--input", type=Path, required=True)
    output(report)
    view = commands.add_parser("view")
    view.add_argument("--dataset", type=Path, required=True)
    view.add_argument("--question-id", required=True)
    combined = commands.add_parser("bundle")
    combined.add_argument("datasets", type=Path, nargs="+")
    combined.add_argument("--output", type=Path, required=True)
    export = commands.add_parser("export-public")
    export.add_argument("--dataset", type=Path, required=True)
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("--compare", type=Path, action="append", default=[])
    budget = commands.add_parser("budget")
    budget.add_argument("action", choices=["init", "show"])
    budget.add_argument("--ceiling", type=Decimal, default=ABSOLUTE_CAP)
    for command in ("preview", "submit"):
        child = commands.add_parser(command)
        generation(child)
        child.add_argument("--retry", metavar="SCENARIO/SCENE")
        if command == "submit":
            child.add_argument("--retry-reason")
            child.add_argument("--allow-paid", action="store_true")
            child.add_argument("--prices-checked", type=date.fromisoformat)
    for command in ("status", "retrieve", "reconcile", "resume"):
        child = commands.add_parser(command)
        child.add_argument("--batch", required=command != "resume")
        child.add_argument("--live", action="store_true")
        child.add_argument("--recover-provider-id")
    for command in ("inspect-scene", "review-scene"):
        child = commands.add_parser(command)
        scenario(child)
        child.add_argument("--batch", required=True)
        child.add_argument("--request-id", required=True)
        if command == "review-scene":
            child.add_argument("--draft-hash", required=True)
            child.add_argument("--decision", choices=["approved", "rejected"], required=True)
            child.add_argument("--reviewer", required=True)
            child.add_argument("--notes", required=True)
    assemble = commands.add_parser("assemble")
    scenario(assemble)
    assemble.add_argument("--review", type=Path)
    output(assemble)
    return root


def main() -> int:
    args = parser().parse_args()
    try:
        result = offline(args)
        if result is None:
            result = phase_one(args, Ledger(repository() / ".komembench"))
        return result
    except (ValueError, OSError, ImportError, EOFError, InvalidOperation, YAMLError) as exc:
        print(f"komembench: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
