"""Stickman Studio v2 - Asset Manifest.

Every asset is one JSON file: id, kind, names, tags, anchor, size, params, source, origin (+ optional description).

Sources:  procedural (drawn by Python/Pillow) | vector (SVG) | raster (PNG layers)
Origins:  builtin (ships with the app) | generated (made by the Asset Builder) | user (imported)

Rules checked by validate_manifest (they exist because real mistakes happened):
  - ids are lowercase slugs without spaces ('drawing_room', 'prop.lamp_post') and match the file name
  - names are normalised (lowercase, trimmed), unique, and never mix Urdu script with Latin letters in one word
  - `source` lives at the top level, not inside params
"""
import re
from typing import Any, Dict, List, Optional

VALID_KINDS = ("character", "location", "prop", "vehicle", "effect", "sfx", "music")
VALID_SOURCES = ("procedural", "vector", "raster")
VALID_ORIGINS = ("builtin", "generated", "user")

# Scene vocabulary shared by the library, the agents and (later) the renderer.
TIMES = ("morning", "day", "evening", "night")
WEATHERS = ("clear", "cloudy", "rain", "fog")
EMOTIONS = ("neutral", "happy", "sad", "angry", "surprised", "scared", "thinking", "shy")

# Fallbacks when a plan names nothing usable.
DEFAULT_LOCATION = "street"
DEFAULT_SPEAKER = "chacha"

DEFAULT_PARAMS: Dict[str, Any] = {
    "character": {"scale": [0.5, 2.0], "emotions": list(EMOTIONS)},
    "location": {"times": list(TIMES), "weathers": list(WEATHERS)},
    "prop": {"scale": [0.5, 2.0], "season": ["green", "autumn", "bare"]},
    "vehicle": {"scale": [0.5, 2.0]},
    "effect": {"intensity": [0.0, 1.0], "duration": [0.5, 10.0]},
    "sfx": {},
    "music": {},
}

_ID_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
_ARABIC = re.compile(r"[\u0600-\u06ff]")
_LATIN = re.compile(r"[A-Za-z]")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def validate_manifest(manifest: Dict[str, Any]) -> List[str]:
    """Return a list of error messages (empty if valid)."""
    errors: List[str] = []
    if not isinstance(manifest, dict):
        return ["manifest must be a JSON object"]

    aid = manifest.get("id", "")
    if not aid or not isinstance(aid, str):
        errors.append("asset id is missing or invalid")
    elif not _ID_RE.match(aid):
        errors.append(f"id '{aid}' must be a lowercase slug like 'drawing_room' or 'prop.lamp_post' (no spaces)")

    kind = manifest.get("kind", "")
    if kind not in VALID_KINDS:
        errors.append(f"invalid kind '{kind}'; must be one of {VALID_KINDS}")

    names = manifest.get("names", [])
    if not isinstance(names, list) or not names:
        errors.append("names must be a non-empty list")
    else:
        seen = set()
        for n in names:
            if not isinstance(n, str) or not n.strip():
                errors.append("names must be non-empty strings")
                continue
            if n != _norm(n):
                errors.append(f"name {n!r} must be lowercase with no leading/trailing spaces")
            if n in seen:
                errors.append(f"duplicate name {n!r}")
            seen.add(n)
            if any(_ARABIC.search(w) and _LATIN.search(w) for w in n.split()):
                errors.append(f"name {n!r} mixes Urdu script and Latin letters in one word")

    tags = manifest.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(t, str) and t for t in tags):
        errors.append("tags must be a list of non-empty strings")

    source = manifest.get("source", "procedural")
    if source not in VALID_SOURCES:
        errors.append(f"invalid source '{source}'; must be one of {VALID_SOURCES}")

    origin = manifest.get("origin", "builtin")
    if origin not in VALID_ORIGINS:
        errors.append(f"invalid origin '{origin}'; must be one of {VALID_ORIGINS}")

    params = manifest.get("params", {})
    if not isinstance(params, dict):
        errors.append("params must be a dict")
    else:
        if "source" in params:
            errors.append("'source' belongs at the top level of the manifest, not inside params")
        for key, allowed in (("times", TIMES), ("weathers", WEATHERS), ("emotions", EMOTIONS)):
            bad = [v for v in params.get(key, []) if v not in allowed] if isinstance(params.get(key, []), list) else ["?"]
            if bad:
                errors.append(f"params.{key} has unknown values {bad}; allowed: {allowed}")

    size = manifest.get("size")
    if size is not None and not (isinstance(size, list) and len(size) == 2
                                 and all(isinstance(x, int) and x > 0 for x in size)):
        errors.append("size must be [width, height] (positive integers)")

    desc = manifest.get("description")
    if desc is not None and not isinstance(desc, str):
        errors.append("description must be a string")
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
    description: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a validated asset manifest dict."""
    if params is None:
        params = dict(DEFAULT_PARAMS.get(kind, {}))
    manifest = {"id": id, "kind": kind, "names": names, "tags": tags or [], "anchor": anchor, "size": size,
                "params": params, "source": source, "origin": origin}
    if description:
        manifest["description"] = description
    errors = validate_manifest(manifest)
    if errors:
        raise ValueError("Invalid manifest: " + "; ".join(errors))
    return manifest
