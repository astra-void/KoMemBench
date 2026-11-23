"""Run manifests that pin data, code, configuration and external models."""

import hashlib
import platform
import subprocess
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from komembench.evaluation.memory import HARNESS_VERSION
from komembench.evaluation.metrics import SCORING_VERSION
from komembench.evaluation.retrieval import RETRIEVAL_VERSION
from komembench.evaluation.semantic import SEMANTIC_VERSION
from komembench.validation.dataset import Dataset
from komembench.validation.quality import QUALITY_VERSION
from komembench.validation.reasoning import AUDIT_VERSION

MANIFEST_VERSION = "run-manifest-1"
PUBLIC_FILES = ("conversations.jsonl", "questions.jsonl")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def dataset_fingerprint(directory: Path) -> dict[str, Any]:
    """Content hashes for public inputs and, separately, private references.

    Hashes of private files reveal nothing useful about their contents but let two runs
    prove they were scored against identical references.
    """
    public = {
        name: file_sha256(directory / name) for name in PUBLIC_FILES if (directory / name).is_file()
    }
    private_dir = directory / "private"
    private = (
        {
            path.name: file_sha256(path)
            for path in sorted(private_dir.glob("*"))
            if path.is_file() and path.suffix in {".jsonl", ".json"}
        }
        if private_dir.is_dir()
        else {}
    )
    combined = hashlib.sha256(
        "".join(f"{k}:{v}\n" for k, v in sorted(public.items())).encode()
    ).hexdigest()
    return {"public_sha256": public, "private_sha256": private, "public_combined": combined}


def git_state(root: Path) -> dict[str, Any]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = bool(
            subprocess.run(
                ["git", "status", "--porcelain", "--untracked-files=no"],
                cwd=root,
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        )
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}
    return {"commit": commit, "dirty": dirty}


def package_version() -> str | None:
    try:
        return version("komembench")
    except PackageNotFoundError:
        return None


def run_manifest(
    dataset: Path,
    data: Dataset,
    *,
    command: list[str],
    system: dict[str, Any] | None = None,
    configuration: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Record everything needed to rerun or audit an evaluation.

    ``metadata`` is caller-supplied: model and provider identifiers, prompt versions,
    random seeds and sampling parameters of any external system. KoMemBench cannot
    observe those itself, so they are stored verbatim and marked as declared.
    """
    return {
        "manifest_version": MANIFEST_VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "command": command,
        "dataset": {
            "path": str(dataset),
            "schema_version": data.conversations[0].schema_version if data.conversations else None,
            "splits": sorted({c.split.value for c in data.conversations}),
            "scenarios": len(data.conversations),
            "messages": sum(len(c.messages) for c in data.conversations),
            "questions": len(data.questions),
            **dataset_fingerprint(dataset),
        },
        "implementation": {
            "package_version": package_version(),
            "scoring_version": SCORING_VERSION,
            "semantic_version": SEMANTIC_VERSION,
            "retrieval_version": RETRIEVAL_VERSION,
            "memory_harness_version": HARNESS_VERSION,
            "reasoning_audit_version": AUDIT_VERSION,
            "quality_version": QUALITY_VERSION,
            "python": platform.python_version(),
            **git_state(Path(__file__).resolve().parents[2]),
        },
        "system": system,
        "configuration": configuration or {},
        "declared_external_metadata": metadata,
    }
