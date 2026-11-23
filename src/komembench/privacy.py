"""Guards for artifacts that contain hidden labels."""

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

PRIVATE_PARTS = {"private", ".komembench"}


def require_private_destination(path: Path, what: str) -> None:
    """Refuse to write label-bearing artifacts outside a private directory.

    The repository ignores ``.komembench/`` and keeps Dev/Test ``private/`` folders out of
    version control; writing elsewhere risks committing or publishing hidden answers.
    """
    parts = path.absolute().parts
    if len(parts) > 2 and parts[1] == "private" and parts[2] in {"var", "tmp", "etc"}:
        parts = parts[2:]  # macOS system symlink root, not a private benchmark folder
    if not PRIVATE_PARTS & set(parts):
        raise ValueError(
            f"refusing to write {what} to {path}: it contains hidden labels; "
            "write it under a private/ or .komembench/ directory"
        )


def hidden_split(conversations: Iterable[Any]) -> bool:
    """Whether the data includes splits whose labels must stay private."""
    return any(c.split.value != "examples" for c in conversations)


def reference_certification(dataset: Path) -> dict[str, Any]:
    """Report the human-review status recorded with the references, if any."""
    provenance = dataset / "private" / "provenance.json"
    status = None
    if provenance.is_file():
        status = json.loads(provenance.read_text(encoding="utf-8")).get("human_review_status")
    level = {
        "independently_certified": "independently_certified",
        "approved": "human_reviewed",
    }.get(str(status), "not_human_reviewed")
    return {"reference_certification": level, "recorded_human_review_status": status}
