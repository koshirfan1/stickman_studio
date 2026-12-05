"""Offline planner: keywords -> location / time / weather / emotion / props. Used when no AI is configured or it fails.

It is deliberately simple and predictable: settings are 'sticky' (a place stays until a new place is mentioned).
"""
import re

from core.agents import schemas, vocab

_PUNCT_EMOTION = (("?", "thinking"), ("؟", "thinking"), ("!", "surprised"))


def _emotion(text):
    found = vocab.find_all("emotion", text)
    if found:
        return found[0]
    t = text.rstrip()
    for ch, emo in _PUNCT_EMOTION:
        if t.endswith(ch):
            return emo
    return "neutral"


def plan(script):
    """script.json content -> {"analysis", "shots"} (same shape as the AI director returns, already validated)."""
    loc, tm, wx = vocab.DEFAULT_LOCATION, "day", "clear"
    shots = []
    for ln in script["lines"]:
        text = ln["text"]
        loc = (vocab.find_all("location", text) or [loc])[0]
        tm = (vocab.find_all("time", text) or [tm])[0]
        found_wx = vocab.find_all("weather", text)
        if found_wx:
            wx = found_wx[0]
        elif re.search(r"\b(sunny|dhoop|دھوپ)\b", text.lower()):
            wx = "clear"
        mentioned = [c for c in vocab.find_all("cast", text, skip=("narrator",)) if c != ln["speaker"]]
        shot = {"line_ids": [ln["id"]], "location": loc, "time": tm, "weather": wx, "cast_present": mentioned,
                "emotion": _emotion(text), "props": vocab.find_all("prop", text)[:3]}
        prev = shots[-1] if shots else None
        keys = ("location", "time", "weather", "emotion")
        same_speaker = prev and script["lines"][prev["line_ids"][-1] - 1]["speaker"] == ln["speaker"]
        if prev and same_speaker and len(prev["line_ids"]) < 2 and all(prev[k] == shot[k] for k in keys):
            prev["line_ids"].append(ln["id"])
            prev["props"] = list(dict.fromkeys(prev["props"] + shot["props"]))[:3]
            prev["cast_present"] = list(dict.fromkeys(prev["cast_present"] + mentioned))
        else:
            shots.append(shot)
    out = schemas.normalize_shots({"shots": shots, "mood": "offline plan"}, script, [])
    out["repairs"] = []
    return out
