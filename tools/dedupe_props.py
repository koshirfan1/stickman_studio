"""Find props that answer to the same name (AI-drawn duplicates like bed / bed_2) and, only when asked, tidy them.

    python tools/dedupe_props.py                 # report only: what would be kept and what would go
    python tools/dedupe_props.py --apply         # move the extra AI-drawn props to props/_removed/ (recoverable)
    python tools/dedupe_props.py --apply --merge # also copy the best AI drawing into a built-in prop that has none

Rules: only props with origin "generated" are ever removed (built-in and the person's own never). The kept prop is the
built-in one when it has a drawing, otherwise the AI drawing with most shapes (an id without a number wins a tie).
A built-in prop WITHOUT a drawing next to an AI drawing of the same name is reported as 'needs a decision': with --merge
the drawing is copied into the built-in prop and the AI copy is moved away.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.assets import ai_props
from core.assets.registry import LIBRARY_ROOT, AssetRegistry


def groups(reg):
    """Connected groups of props that share at least one name."""
    props = {m["id"]: m for m in reg.get_by_kind("prop")}
    parent = {i: i for i in props}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for ids in reg.name_conflicts("prop").values():
        for other in ids[1:]:
            parent[find(other)] = find(ids[0])
    out = {}
    for i in props:
        out.setdefault(find(i), []).append(props[i])
    return [sorted(g, key=lambda m: m["id"]) for g in out.values() if len(g) > 1]


def shapes_of(m):
    return len((m.get("params") or {}).get("shapes") or [])


def decide(group):
    """-> {"keep": manifest, "remove": [manifests], "merge_from": manifest|None, "note": str}"""
    builtin = [m for m in group if m.get("origin") != "generated"]
    generated = [m for m in group if m.get("origin") == "generated"]
    best = sorted(generated, key=lambda m: (-shapes_of(m), bool(m["id"].rsplit("_", 1)[-1].isdigit()), m["id"]))
    if builtin:
        keep = builtin[0]
        if shapes_of(keep) or not generated:
            return {"keep": keep, "remove": generated, "merge_from": None, "note": "built-in prop kept"}
        return {"keep": keep, "remove": generated, "merge_from": best[0],
                "note": "needs a decision: the built-in prop has no drawing (use --merge to copy " + best[0]["id"] + " into it)"}
    return {"keep": best[0], "remove": best[1:], "merge_from": None, "note": "best AI drawing kept"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--library", default=LIBRARY_ROOT)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--merge", action="store_true")
    a = ap.parse_args(argv)
    reg = AssetRegistry(a.library).load()
    plans = [decide(g) for g in groups(reg)]
    if not plans:
        print("No duplicate prop names.")
        return 0
    for p in plans:
        print(f"keep {p['keep']['id']:<28} remove {', '.join(m['id'] for m in p['remove']) or '-':<34} {p['note']}")
    if not a.apply:
        print(f"\n{len(plans)} group(s). Nothing changed (add --apply to tidy up).")
        return 0
    removed = merged = skipped = 0
    for p in plans:
        if p["merge_from"] is not None:
            if not a.merge:
                skipped += 1
                continue
            path = os.path.join(a.library, "props", p["keep"]["id"] + ".json")
            m = dict(p["keep"])
            src = p["merge_from"]["params"]
            m["params"] = dict(m.get("params") or {}, shapes=src["shapes"], size=src.get("size", "medium"))
            m["source"] = "vector"
            with open(path + ".part", "w", encoding="utf-8") as f:
                json.dump(m, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(path + ".part", path)
            merged += 1
        for m in p["remove"]:
            ai_props.remove_prop(a.library, m["id"])
            removed += 1
    print(f"\nmoved {removed} prop(s) to props/_removed/, merged {merged}, left {skipped} for a decision.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
