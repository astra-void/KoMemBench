"""Build a frozen release candidate from fully bound structural audits."""

from collections import Counter
from pathlib import Path
from typing import Any

from komembench.evaluation.metrics import SCORING_VERSION
from komembench.io import atomic_text, canonical, write_json, write_jsonl
from komembench.models import Category, QuestionCandidate, Split
from komembench.privacy import require_private_destination
from komembench.reproducibility import file_sha256
from komembench.validation.dataset import Dataset, validate_dataset, validate_splits
from komembench.validation.reasoning import AUDIT_VERSION, audit_input_digest


def prepare_candidate(
    datasets: dict[Split, Dataset],
    references: dict[Split, list[QuestionCandidate]],
    audits: dict[Split, dict[str, Any]],
    destination: Path,
) -> dict[str, Any]:
    require_private_destination(destination, "a provisional release candidate")
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("candidate destination must be empty; use a new version")
    if not datasets.keys() == references.keys() == audits.keys():
        raise ValueError("candidate splits, references and audits must match")
    if validate_splits(list(datasets.values())).errors:
        raise ValueError("candidate splits are not isolated")
    dispositions: list[dict[str, Any]] = []
    corrected: dict[Split, list[QuestionCandidate]] = {}
    regeneration: list[dict[str, Any]] = []
    for split, data in datasets.items():
        refs = references[split]
        audit = audits[split]
        if audit.get("audit_version") != AUDIT_VERSION or audit.get(
            "input_sha256"
        ) != audit_input_digest(data, refs):
            raise ValueError("candidate audit is stale or from an incompatible implementation")
        quality = validate_dataset(data.model_copy(update={"gold": None}), references=refs)
        if quality.errors:
            raise ValueError(f"candidate inputs invalid: {quality.errors[:5]}")
        rows = {row["question_id"]: row for row in audit["questions"]}
        if rows.keys() != {g.question_id for g in refs} or not all(
            r["world_tier"] for r in rows.values()
        ):
            raise ValueError("candidate requires full question-level world-plan coverage")
        corrected[split] = []
        for gold in refs:
            row = rows[gold.question_id]
            demote = (
                gold.category == Category.MULTIHOP
                and gold.reasoning_depth < 2
                and row.get("world_depth_bound") == 1
            )
            if demote:
                fixed = gold.model_copy(update={"category": Category.FACT})
                status = "retain_as_factual_recall"
                regeneration.append(
                    {
                        "question_id": gold.question_id,
                        "split": split.value,
                        "scenario_id": row["scenario_id"],
                        "source_plan": audit["world_plan_sources"][row["scenario_id"]],
                        "hops": row.get("hops", []),
                        "action": "design_competing_realized_values_before_regeneration",
                        "requirements": [
                            "at least one accessible, realized competing value for every later hop",
                            "different scenes for the required links",
                            "no answer-bearing turn that restates the full chain",
                            "check alternative evidence before judging a hop necessary",
                        ],
                    }
                )
            else:
                fixed = gold
                status = (
                    "structural_chain_pending_human_review"
                    if gold.reasoning_depth >= 2
                    else "pending_independent_human_review"
                )
            corrected[split].append(fixed)
            dispositions.append(
                {
                    "question_id": gold.question_id,
                    "split": split.value,
                    "old_category": gold.category.value,
                    "category": fixed.category.value,
                    "reasoning_depth": fixed.reasoning_depth,
                    "disposition": status,
                    "audit_flags": [f["code"] for f in row["flags"]],
                    "human_certified": False,
                }
            )
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    for split, data in datasets.items():
        folder = destination / "dataset" / split.value
        write_jsonl(folder / "conversations.jsonl", data.conversations)
        write_jsonl(folder / "questions.jsonl", data.questions)
        write_jsonl(folder / "private" / "identities.jsonl", data.identities or [])
        write_jsonl(folder / "private" / "provisional-gold.jsonl", corrected[split])
    for name, values in [("dispositions", dispositions), ("regeneration-queue", regeneration)]:
        atomic_text(
            destination / "organizer" / f"{name}.jsonl",
            "".join(canonical(row) + "\n" for row in values),
        )
    files = {
        str(path.relative_to(destination)): file_sha256(path)
        for path in sorted((destination / "dataset").rglob("*"))
        if path.is_file()
    }
    manifest = {
        "dataset_version": "v0.3.0-rc1",
        "status": "frozen_candidate_awaiting_independent_review",
        "scoring_version": SCORING_VERSION,
        "reasoning_audit_version": AUDIT_VERSION,
        "questions": len(dispositions),
        "reclassified_questions": len(regeneration),
        "multi_hop_questions": sum(
            g.category == Category.MULTIHOP for rows in corrected.values() for g in rows
        ),
        "dispositions": dict(Counter(row["disposition"] for row in dispositions)),
        "source_audit_inputs": {s.value: a["input_sha256"] for s, a in audits.items()},
        "files_sha256": files,
        "implementation_sha256": {
            name: file_sha256(Path(__file__).resolve().parents[1] / name)
            for name in [
                "cli.py",
                "identifiers.py",
                "models.py",
                "io.py",
                "evaluation/metrics.py",
                "evaluation/memory.py",
                "validation/reasoning.py",
                "validation/dataset.py",
                "review/readiness.py",
                "review/blind.py",
            ]
        },
        "human_certified_questions": 0,
        "publishable_leaderboard": False,
    }
    write_json(destination / "freeze.json", manifest)
    for path in destination.rglob("*"):
        path.chmod(
            0o700
            if path.is_dir()
            else 0o400
            if path.is_relative_to(destination / "dataset")
            else 0o600
        )
    return manifest
