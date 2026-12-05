"""
Stickman Studio v2 - Asset Registry.

Loads asset manifests from the library folder, indexes them by id/kind/tags/names,
and provides fuzzy search (English + Roman Urdu + Urdu script aliases).
"""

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


class AssetRegistry:
    """
    Central asset registry. Loads all asset manifests from the library folder
    and indexes them for fast lookup by id, kind, tags, or name alias.
    """

    def __init__(self, library_root: Optional[str] = None):
        self.library_root = library_root or LIBRARY_ROOT
        self._by_id: Dict[str, Dict[str, Any]] = {}
        self._by_kind: Dict[str, List[Dict[str, Any]]] = {k: [] for k in VALID_KINDS}
        self._name_index: List[Tuple[str, str]] = []
        self._tag_index: Dict[str, List[str]] = {}
        self._loaded = False

    # ------------------------------------------------------------------ load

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
            kind_dir = os.path.join(self.library_root, kind)
            if not os.path.isdir(kind_dir):
                continue
            for fname in os.listdir(kind_dir):
                if not fname.endswith(".json"):
                    continue
                fpath = os.path.join(kind_dir, fname)
                try:
                    with open(fpath, encoding="utf-8") as f:

    # ------------------------------------------------------------------ lookup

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
        """
        Resolve a free-form value (id, alias, or near-match) to a valid asset id.
        Returns None if no good match found.
        """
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

    def search(
        self,
        query: str = "",
        kind: Optional[str] = None,
        tags: Optional[List[str]] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """
        Search assets by query string, kind, and/or tags.
        Returns list of manifests (sorted by relevance).
        """
        if not self._loaded:
            self.load()

        q = _norm(query)
        tag_set = set(_norm(t) for t in (tags or []))

        results = []
        for aid, manifest in self._by_id.items():
            if kind and manifest["kind"] != kind:
                continue
            if tag_set:
                manifest_tags = set(_norm(t) for t in manifest.get("tags", []))
                if not tag_set.issubset(manifest_tags):
                    continue
            if q:
                haystack = " ".join(
                    [manifest.get("id", "")]
                    + manifest.get("names", [])
                    + manifest.get("tags", [])
                )
                haystack = _norm(haystack)
                if q not in haystack:
                    continue
            results.append(manifest)

        def score(m: Dict[str, Any]) -> Tuple[int, int, str]:
            name_match = 2
            if q:
                for n in m.get("names", []):
                    nn = _norm(n)
                    if nn == q:
                        name_match = 0
                        break
                    if nn.startswith(q):
                        name_match = 1
                        break
                    if q in nn:
                        name_match = 2
                        break
            id_exact = 0 if m.get("id", "") == q else 1
            return (id_exact, name_match, m.get("id", ""))

        results.sort(key=score)
        return results[:limit]

    def get_random(self, kind: str, count: int = 1) -> List[Dict[str, Any]]:
        """Get random assets of a kind (useful for variety)."""
        import random
        items = self.get_by_kind(kind)
        random.shuffle(items)
        return items[:count]

    def stats(self) -> Dict[str, Any]:
        """Return registry statistics."""
        if not self._loaded:
            self.load()
        return {
            "total": len(self._by_id),
            "by_kind": {k: len(v) for k, v in self._by_kind.items()},
            "library_root": self.library_root,
        }


# Global registry instance
registry = AssetRegistry()

                    self._tag_index.setdefault(_norm(tag), []).append(aid)

        self._loaded = True

