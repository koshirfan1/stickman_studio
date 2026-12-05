"""Reviewer: deterministic checks on the finished plan (no AI call, so it is free, instant and always the same)."""
from core.agents import vocab

MAX_WORDS_PER_LINE = 22
MAX_CAPTION_CHARS = 140


def review(script, shots_doc):
    """-> {"ok": bool, "issues": [{"level": "error|warn", "where": "...", "message": "..."}]}"""
    issues = []

    def add(level, where, msg):
        issues.append({"level": level, "where": where, "message": msg})

    shots = shots_doc.get("shots", [])
    lines = {ln["id"]: ln for ln in script.get("lines", [])}
    if not lines:
        add("error", "script", "The script has no lines.")
    if not shots:
        add("error", "shots", "There are no shots.")

    seen = []
    for sh in shots:
        seen.extend(sh["line_ids"])
        if sh["speaker"] not in sh["cast_present"]:
            add("error", sh["id"], "The speaker is not in the shot.")
        if sh["location"] not in vocab.LOCATIONS:
            add("error", sh["id"], f"Unknown location '{sh['location']}'.")
        if len(sh["props"]) > vocab.MAX_PROPS_PER_SHOT:
            add("warn", sh["id"], "Too many props in one shot.")
        if len(sh["cast_present"]) > 3:
            add("warn", sh["id"], "More characters than fit on screen.")
    missing = [i for i in lines if i not in seen]
    if missing:
        add("error", "shots", f"Lines without a shot: {missing}")
    if len(seen) != len(set(seen)):
        add("error", "shots", "A line appears in more than one shot.")
    if seen != sorted(seen):
        add("error", "shots", "Shots are out of order.")

    for ln in lines.values():
        words = len(ln["text"].split())
        if words > MAX_WORDS_PER_LINE or len(ln["text"]) > MAX_CAPTION_CHARS:
            add("warn", f"line {ln['id']}", f"Long caption ({words} words); it may not fit the screen. Consider splitting it.")

    jumps = sum(1 for a, b in zip(shots, shots[1:]) if a["location"] != b["location"])
    if len(shots) >= 4 and jumps > len(shots) // 2:
        add("warn", "shots", f"The location changes {jumps} times in {len(shots)} shots; it may feel jumpy.")
    if len(shots) >= 6 and len({s["location"] for s in shots}) == 1 and len({s["time"] for s in shots}) == 1 \
            and not any(s["props"] for s in shots):
        add("warn", "shots", "Every shot looks the same (one place, one time, no props).")
    return {"ok": not any(i["level"] == "error" for i in issues), "issues": issues}
