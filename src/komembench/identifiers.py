"""The public release's ID namespace, shared by export and private audits."""

import re
from typing import Any

RELEASE_PREFIX = re.compile(r"^(?:pilot|v01|v02)_")


def release_id(value: str) -> str:
    return RELEASE_PREFIX.sub("", value)


def release_identifiers(value: Any) -> Any:
    """Map an in-memory blueprint/alignment without altering its signed source plan."""
    if isinstance(value, str):
        return release_id(value)
    if isinstance(value, list):
        return [release_identifiers(item) for item in value]
    if isinstance(value, dict):
        return {release_id(key): release_identifiers(item) for key, item in value.items()}
    return value
