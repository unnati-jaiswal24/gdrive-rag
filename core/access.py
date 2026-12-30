"""Shared default-deny path policy for ingestion and retrieval."""

import re

from core.config import PUBLIC_PATH_PREFIXES

_RESTRICTED = re.compile(r"(restricted|compensation|salary|payroll|confidential)", re.I)


def denial_reason(path: str, prefixes: tuple[str, ...] | None = None) -> str | None:
    clean_path = path.strip("/")
    if _RESTRICTED.search(clean_path):
        return "restricted_path"
    if prefixes is None:
        prefixes = PUBLIC_PATH_PREFIXES
    if any(clean_path == prefix or clean_path.startswith(prefix + "/") for prefix in prefixes if prefix):
        return None
    return "not_in_public_allowlist"
