"""Stickman Studio v2 - Asset Registry.

Loads every manifest from core/assets/library/<kind-folder>/<id>.json, indexes them, and resolves names
(English + Roman Urdu + Urdu script) to ids. This is the single source of truth for which cast / locations / props
exist: the agents' vocabulary (core/agents/vocab.py) is built from it.

A broken manifest never disappears silently: it is skipped AND listed in `registry.errors` (the tests require that
the shipped library has none).
"""
import json
import os
from typing import Any, Dict, List, Optional

from core.assets import matching
from core.assets.manifest import VALID_KINDS, validate_manifest

LIBRARY_ROOT = os.path.join(os.path.dirname(__file__), "library")

# kind -> folder name inside the library (some folders are plural)
KIND_DIR_MAP = {
    "character": "characters",
    "location": "locations",
    "prop": "props",
    "vehicle": "vehicles",
    "effect": "effects",
    "sfx": "sfx",
    "music": "music",
}


class AssetRegistry:
    def __init__(self, library_root: Optional[str] = None):
        self.library_root = library_root or LIBRARY_ROOT
        self.errors: List[str] = []
        self._by_id: Dict[str, Dict[str, Any]] = {}
        self._by_kind: Dict[str, List[Dict[str, Any]]] = {k: [] for k in VALID_KINDS}
        self._loaded = False

    # ---------------------------------------------------------------- loading
    def load(self, force: bool = False) -> "AssetRegistry":
        if self._loaded and not force:
            return self
        self.errors, self._by_id = [], {}
        self._by_kind = {k: [] for k in VALID_KINDS}
        if not os.path.isdir(self.library_root):
            self.errors.append(f"library folder not found: {self.library_root}")
        else:
            for kind in VALID_KINDS:
                kind_dir = os.path.join(self.library_root, KIND_DIR_MAP[kind])
                if os.path.isdir(kind_dir):
                    for fname in sorted(os.listdir(kind_dir)):
                        if fname.endswith(".json"):
                            self._load_one(kind, os.path.join(kind_dir, fname), fname)
        for kind in VALID_KINDS:   # characters keep a fixed order: the renderer addresses them by engine_index
            self._by_kind[kind].sort(key=lambda m: (m.get("params", {}).get("engine_index", 999), m["id"]))
        self._loaded = True
        return self

    def _load_one(self, kind: str, path: str, fname: str) -> None:
        try:
            with open(path, encoding="utf-8") as f:
                manifest = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            self.errors.append(f"{fname}: cannot read ({e})")
            return
        errs = validate_manifest(manifest)
        if not errs and manifest["kind"] != kind:
            errs.append(f"kind '{manifest['kind']}' does not match its folder ({kind})")
        if not errs and os.path.splitext(fname)[0] != manifest["id"]:
            errs.append(f"file name must be '{manifest['id']}.json'")
        if not errs and (kind, manifest["id"]) in {(m["kind"], m["id"]) for m in self._by_kind[kind]}:
            errs.append(f"duplicate id '{manifest['id']}'")
        if errs:
            self.errors.extend(f"{fname}: {e}" for e in errs)
            return
        self._by_id[f"{kind}:{manifest['id']}"] = manifest
        self._by_kind[kind].append(manifest)

    def _ensure(self) -> None:
        if not self._loaded:
            self.load()

    # ---------------------------------------------------------------- lookup
    def get(self, asset_id: str, kind: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Manifest by exact id. Ids are only unique within a kind, so pass `kind` when it could be ambiguous."""
        self._ensure()
        if kind:
            return self._by_id.get(f"{kind}:{asset_id}")
        for k in VALID_KINDS:
            if f"{k}:{asset_id}" in self._by_id:
                return self._by_id[f"{k}:{asset_id}"]
        return None

    def get_by_kind(self, kind: str) -> List[Dict[str, Any]]:
        self._ensure()
        return list(self._by_kind.get(kind, []))

    def ids(self, kind: str) -> List[str]:
        return [m["id"] for m in self.get_by_kind(kind)]

    def table(self, kind: str) -> Dict[str, List[str]]:
        """{id: [names]} for one kind, the shape core.assets.matching works on."""
        return {m["id"]: list(m["names"]) for m in self.get_by_kind(kind)}

    def by_tag(self, tag: str, kind: Optional[str] = None) -> List[str]:
        t = matching.norm(tag)
        kinds = [kind] if kind else VALID_KINDS
        return [m["id"] for k in kinds for m in self.get_by_kind(k) if t in [matching.norm(x) for x in m.get("tags", [])]]

    def resolve(self, value: str, kind: str) -> Optional[str]:
        """Free-form value -> id of `kind` (exact id, exact name, then a close spelling), or None."""
        return matching.resolve_in(self.table(kind), value)

    def find_in_text(self, kind: str, text: str, skip=()) -> List[str]:
        return matching.find_in_text(self.table(kind), text, skip)

    def name_conflicts(self, kind: str) -> Dict[str, List[str]]:
        """Names owned by more than one asset of `kind` (they make resolve() ambiguous)."""
        owners: Dict[str, List[str]] = {}
        for m in self.get_by_kind(kind):
            for n in m["names"]:
                owners.setdefault(n, []).append(m["id"])
        return {n: ids for n, ids in owners.items() if len(ids) > 1}


_default: Optional[AssetRegistry] = None


def default_registry() -> AssetRegistry:
    """The shipped library, loaded once per process."""
    global _default
    if _default is None:
        _default = AssetRegistry().load()
    return _default
