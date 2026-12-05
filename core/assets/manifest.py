"""
Stickman Studio v2 - Asset Manifest.

Defines the structure of every asset in the library. Each asset is a JSON file
with fields: id, kind, names, tags, anchor, size, params, source, origin.

Sources:
  - procedural: drawn by Python code (Pillow)
  - vector: SVG-based, scalable
  - raster: PNG layers

Origins:
  - builtin: ships with the app
  - generated: built by the Asset Builder
  - user: imported by the user
"""

from typing import Any, Dict, List, Optional


VALID_KINDS = (
    "character",
    "location",
    "prop",
    "vehicle",
    "effect",
    "sfx",
    "music",
)

VALID_SOURCES = ("procedural", "vector", "raster")
VALID_ORIGINS = ("builtin", "generated", "user")

DEFAULT_PARAMS: Dict[str, Any] = {
    "character": {
        "scale": [0.5, 2.0],
        "emotions": ["neutral", "happy", "sad", "angry", "surprised", "scared", "thinking", "shy"],
    },
    "location": {
        "times": ["subah", "din", "shaam", "raat"],
        "weathers": ["saaf", "badal", "baarish", "dhund"],
    },
    "prop": {
        "scale": [0.5, 2.0],
        "season": ["green", "autumn", "bare"],
    },
    "vehicle": {
        "scale": [0.5, 2.0],
    },
    "effect": {
        "intensity": [0.0, 1.0],
        "duration": [0.5, 10.0],
    },
    "sfx": {},
    "music": {},
}


def validate_manifest(manifest: Dict[str, Any]) -> List[str]:
    """
    Validate an asset manifest. Returns a list of error messages (empty if valid).
    """
    errors: List[str] = []

    aid = manifest.get("id", "")
    if not aid or not isinstance(aid, str):
        errors.append("asset id is missing or invalid")

    kind = manifest.get("kind", "")
    if kind not in VALID_KINDS:
        errors.append(f"invalid kind '{kind}'; must be one of {VALID_KINDS}")

    names = manifest.get("names", [])
    if not names or not isinstance(names, list) or len(names) == 0:
        errors.append("names must be a non-empty list")

    tags = manifest.get("tags", [])
    if not isinstance(tags, list):
        errors.append("tags must be a list")

    source = manifest.get("source", "procedural")
    if source not in VALID_SOURCES:
        errors.append(f"invalid source '{source}'; must be one of {VALID_SOURCES}")

    origin = manifest.get("origin", "builtin")
    if origin not in VALID_ORIGINS:
        errors.append(f"invalid origin '{origin}'; must be one of {VALID_ORIGINS}")

    params = manifest.get("params", {})
    if not isinstance(params, dict):
        errors.append("params must be a dict")

    size = manifest.get("size")
    if size is not None:
        if not isinstance(size, list) or len(size) != 2:
            errors.append("size must be [width, height]")

    return errors


def make_manifest(
    *,
    id: str,
    kind: str,
    names: List[str],
    tags: Optional[List[str]] = None,
    anchor: str = "bottom-center",
    size: Optional[List[int]] = None,
    params: Optional[Dict[str, Any]] = None,
    source: str = "procedural",
    origin: str = "builtin",
) -> Dict[str, Any]:
    """Build a validated asset manifest dict."""
    if params is None:
        params = dict(DEFAULT_PARAMS.get(kind, {}))
    manifest = {
        "id": id,
        "kind": kind,
        "names": names,
        "tags": tags or [],
        "anchor": anchor,
        "size": size,
        "params": params,
        "source": source,
        "origin": origin,
    }
    errors = validate_manifest(manifest)
    if errors:
        raise ValueError("Invalid manifest: " + "; ".join(errors))
    return manifest
