"""Persistent identity resolution module with file locking and YAML persistence.

Owner: A4
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml
from filelock import FileLock


class PersistentIdentityResolver:
    """Persistent identity resolver mapping external accounts to canonical user IDs using YAML storage.

    Uses a YAML file to store ``(surface, external_id) -> canonical_user_id``
    mappings.  All file operations are protected by a cross‑platform ``FileLock``
    to avoid TOCTOU races.  The lock is acquired once per public operation so
    that the load‑modify‑save cycle is atomic.
    """

    def __init__(self, config_path: str | Path = "config/identity_links.yaml") -> None:
        self._config_path = Path(config_path)
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = FileLock(str(self._config_path) + ".lock")

    # ------------------------------------------------------------------
    # Internal helpers — callers MUST hold ``self._lock`` before calling.
    # ------------------------------------------------------------------

    def _load_unlocked(self) -> Dict[Tuple[str, str], str]:
        """Read and parse the YAML identity file.  Caller must hold the lock."""
        if not self._config_path.exists():
            return {}

        try:
            content = self._config_path.read_text(encoding="utf-8")
        except Exception as e:
            raise ValueError(f"Malformed identity storage: unable to read file: {e}") from e

        if not content.strip():
            return {}

        try:
            data = yaml.safe_load(content)
        except yaml.YAMLError as e:
            raise ValueError(f"Malformed identity storage: {e}") from e

        if data is None:
            return {}

        if not isinstance(data, dict):
            raise ValueError(
                f"Malformed identity storage: expected dictionary at root, got {type(data).__name__}"
            )

        links = data.get("links")
        if links is None:
            return {}

        if not isinstance(links, list):
            raise ValueError(
                f"Malformed identity storage: 'links' must be a list, got {type(links).__name__}"
            )

        mappings: Dict[Tuple[str, str], str] = {}
        for item in links:
            if not isinstance(item, dict):
                raise ValueError(
                    f"Malformed identity storage: link entry must be a dictionary, got {type(item).__name__}"
                )
            if (
                "surface" not in item
                or "external_id" not in item
                or "canonical_user_id" not in item
            ):
                raise ValueError(
                    f"Malformed identity storage: link entry missing required fields: {item}"
                )
            surface = str(item["surface"]).lower()
            external_id = str(item["external_id"])
            canonical_user_id = str(item["canonical_user_id"])
            mappings[(surface, external_id)] = canonical_user_id

        return mappings

    def _save_unlocked(self, mappings: Dict[Tuple[str, str], str]) -> None:
        """Serialize and write mappings to the YAML file.  Caller must hold the lock."""
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        links_list: List[Dict[str, str]] = [
            {
                "surface": surface,
                "external_id": external_id,
                "canonical_user_id": canonical_user_id,
            }
            for (surface, external_id), canonical_user_id in mappings.items()
        ]
        payload: Dict[str, Any] = {"links": links_list}
        dumped = yaml.safe_dump(payload, sort_keys=False)
        self._config_path.write_text(dumped, encoding="utf-8")

    # ------------------------------------------------------------------
    # Public API — each method acquires the lock exactly once.
    # ------------------------------------------------------------------

    def resolve_user(self, surface: str, external_id: str) -> str:
        """Resolve a surface + external identifier into a canonical user ID.

        If the identity is unknown, a deterministic canonical ID is generated,
        persisted, and returned.
        """
        with self._lock:
            mappings = self._load_unlocked()
            key = (surface.lower(), external_id)
            if key in mappings:
                return mappings[key]

            canonical_id = f"usr-{surface.lower()}-{external_id}"
            mappings[key] = canonical_id
            self._save_unlocked(mappings)
            return canonical_id

    def link_account(self, surface: str, external_id: str, canonical_user_id: str) -> None:
        """Link an external account to a canonical user ID.

        Raises ``ValueError`` if the mapping already exists for a *different*
        canonical user ID, preventing silent identity merges.
        """
        with self._lock:
            mappings = self._load_unlocked()
            key = (surface.lower(), external_id)
            existing = mappings.get(key)
            if existing is not None and existing != canonical_user_id:
                raise ValueError(
                    f"Cannot link: ({surface}, {external_id}) already mapped to '{existing}', "
                    f"refusing to overwrite with '{canonical_user_id}'"
                )
            mappings[key] = canonical_user_id
            self._save_unlocked(mappings)

    def register_mapping(self, surface: str, external_id: str, canonical_user_id: str) -> None:
        """Register a known mapping for testing or seeding."""
        with self._lock:
            mappings = self._load_unlocked()
            mappings[(surface.lower(), external_id)] = canonical_user_id
            self._save_unlocked(mappings)
