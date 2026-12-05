"""Stickman Studio v2 - Asset Registry.

Loads asset manifests from the library folder, indexes them by id/kind/tags/names,
and provides fuzzy search (English + Roman Urdu + Urdu script aliases).

KIND_DIR_MAP: Maps singular kind names to actual library directory names.
Some directories use plural forms (e.g., "locations" for kind "location").
"""
KIND_DIR_MAP = {
import difflib
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from core.assets.manifest import (
    VALID_KINDS,
    validate_manifest,
)

LIBRARY_ROOT = os.path.join(os.path.dirname(__file__), "library")


def _norm(text: str) -> str:
    """Normalize text for matching: lowercase, collapse whitespace."""
    return re.sub(r"\s+", " ", str(text or "").strip().lower())

    "character": "characters",
    "location": "locations",
    "prop": "props",
    "vehicle": "vehicles",
    "effect": "effects",
    "sfx": "sfx",
    "music": "music",
class AssetRegistry:
    """Central asset registry. Loads all asset manifests from the library folder
    and indexes them for fast lookup by id, kind, tags, or name alias."""

    def __init__(self, library_root: Optional[str] = None):
        self.library_root = library_root or LIBRARY_ROOT
        self._by_id: Dict[str, Dict[str, Any]] = {}
        self._by_kind: Dict[str, List[Dict[str, Any]]] = {k: [] for k in VALID_KINDS}
        self._name_index: List[Tuple[str, str]] = []
        self._tag_index: Dict[str, List[str]] = {}
        self._loaded = False

    def load(self) -> None:
        """Load all asset manifests from the library folder."""
        if self._loaded:
            return
        self._by_id = {}
        self._by_kind = {k: [] for k in VALID_KINDS}
        self._name_index = []
        self._tag_index = {}

        if not os.path.isdir(self.library_root):
            self._loaded = True
            return

        for kind in VALID_KINDS:
            dir_name = KIND_DIR_MAP.get(kind, kind)
            kind_dir = os.path.join(self.library_root, dir_name)
            if not os.path.isdir(kind_dir):
                continue
            for fname in os.listdir(kind_dir):
                if not fname.endswith(".json"):
                    continue
                fpath = os.path.join(kind_dir, fname)
                try:
                    with open(fpath, encoding="utf-8") as f:
                        manifest = json.load(f)
                except (json.JSONDecodeError, OSError):
                    continue
                errors = validate_manifest(manifest)
                if errors:
                    continue
                aid = manifest["id"]
                self._by_id[aid] = manifest
                self._by_kind[manifest["kind"]].append(manifest)
                for name in manifest.get("names", []):
                    self._name_index.append((_norm(name), aid))
                for tag in manifest.get("tags", []):
                    self._tag_index.setdefault(_norm(tag), []).append(aid)

        self._loaded = True

    def get(self, asset_id: str) -> Optional[Dict[str, Any]]:
        """Get an asset manifest by exact id."""
        if not self._loaded:
            self.load()
        return self._by_id.get(asset_id)

    def get_by_kind(self, kind: str) -> List[Dict[str, Any]]:
        """Get all manifests of a given kind."""
        if not self._loaded:
            self.load()
        return list(self._by_kind.get(kind, []))

    def resolve(self, value: str, kind: Optional[str] = None) -> Optional[str]:
        """Resolve a free-form value (id, alias, or near-match) to a valid asset id."""
        if not self._loaded:
            self.load()
        v = _norm(value)
        if not v:
            return None

        # 1. Exact id match
        if v in self._by_id:
            return v

        # 2. Exact name alias match
        for norm_name, aid in self._name_index:
            if norm_name == v:
                return aid

        # 3. Substring match on names
        candidates = []
        for norm_name, aid in self._name_index:
            if v in norm_name or norm_name in v:
                candidates.append(aid)
        if candidates:
            candidates = list(dict.fromkeys(candidates))
            return candidates[0]

        # 4. Fuzzy match (difflib, cutoff 0.75)
        all_names = list(dict.fromkeys(n for n, _ in self._name_index))
        close = difflib.get_close_matches(v, all_names, n=1, cutoff=0.75)
        if close:
            for norm_name, aid in self._name_index:
                if norm_name == close[0]:
                    return aid

        return None
    def get(self, asset_id: str) -> Optional[Dict[str, Any]]:
        """Get an asset manifest by exact id."""
        if not self._loaded:
            self.load()
        return self._by_id.get(asset_id)

