"""Change Data Capture (CDC) via DOM text normalization and SHA-256 content hashing."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from bs4 import BeautifulSoup

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_dom_text(html: str) -> str:
    """Extract visible text from HTML, stripping volatile script/style/noscript tags
    and collapsing whitespace so cosmetic formatting changes don't trigger false CDC events.
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "meta", "link"]):
        tag.decompose()
    text = soup.get_text(separator=" ")
    return _WHITESPACE_RE.sub(" ", text).strip().lower()


def compute_content_hash(html: str) -> str:
    """Return a deterministic SHA-256 hex digest of the normalized DOM text."""
    normalized = normalize_dom_text(html)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class ContentHashStore:
    """Tracks the last-seen content hash per resource key to implement CDC deduplication.

    Supports pure in-memory operation (for tests/ephemeral runs) or optional
    JSON-file persistence on disk.
    """

    def __init__(self, storage_path: str | Path | None = None) -> None:
        self._storage_path = Path(storage_path) if storage_path is not None else None
        self._hashes: dict[str, str] = {}
        if self._storage_path is not None and self._storage_path.exists():
            self._load()

    def _load(self) -> None:
        assert self._storage_path is not None
        raw = self._storage_path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if isinstance(data, dict):
            self._hashes = {str(k): str(v) for k, v in data.items()}

    def _persist(self) -> None:
        if self._storage_path is None:
            return
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        self._storage_path.write_text(
            json.dumps(self._hashes, indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def get_hash(self, resource_key: str) -> str | None:
        """Return the last recorded SHA-256 hash for `resource_key`, or None."""
        return self._hashes.get(resource_key)

    def has_changed(self, resource_key: str, html: str) -> tuple[bool, str]:
        """Compute the normalized hash of `html` and report whether it differs from stored state.

        Does NOT mutate stored state; call `commit(resource_key, content_hash)` after
        downstream processing/publishing succeeds (at-least-once safety).
        """
        new_hash = compute_content_hash(html)
        previous_hash = self._hashes.get(resource_key)
        return (previous_hash != new_hash), new_hash

    def commit(self, resource_key: str, content_hash: str) -> None:
        """Persist `content_hash` for `resource_key`."""
        self._hashes[resource_key] = content_hash
        self._persist()

    def clear(self) -> None:
        """Reset all stored hashes."""
        self._hashes.clear()
        self._persist()

    def __len__(self) -> int:
        return len(self._hashes)
