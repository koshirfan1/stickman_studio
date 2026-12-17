"""When does each line start and end? Director v2 plans motion against these seconds, so they must be the ones the render uses.

  from_voices   one ElevenLabs clip per line: engine.tts_eleven_build itself makes the clips (each billed once, then cached,
                so the render afterwards costs nothing) and reports each line's (start, end). The planner and the render
                therefore can never disagree. Natural speed: the video follows the audio.
  estimate      no voices yet (a silent video): the same proportional split the silent render uses, from the text length.
  from_audio    one finished audio file: the pauses between lines (ffmpeg silencedetect) say where each line is; if the
                number of speech blocks does not match the number of lines the lines are spread by text length and a
                warning says so.

timing.json:  {"schema_version", "source": "voices" | "estimate" | "audio", "lines": [{"id", "start", "end"}], "total",
               "texts": hash of the words (the times belong to this script), "inputs": hash of words + voices (a change of either
               makes the shots stale), "warnings": [...], "characters": {"new", "cached"}?}
total = the end of the last line + the gap after it + a short tail of silence.
A shot's picture is on screen from .05 s before its first line starts until .05 s before the next shot's first line starts
(core/timeline.py), which is the window shot_windows() returns.
"""
import hashlib
import json
import tempfile

from core import voice_lines
from core.timeline import LEAD

SCHEMA_VERSION = 1
LEAD_IN, TAIL_OUT = 0.4, 0.35          # the silence the voice render puts before the first line and after the last


def _texts(script):
    """[(line id, text to speak, pause after it)] for the lines that have words, exactly as the render reads them."""
    out = []
    for ln in script.get("lines") or []:
        if str(ln.get("text") or "").strip():
            spoken, pause = voice_lines.clean_line(ln["text"])
            out.append((ln["id"], spoken, pause))
    return out


def texts_hash(script):
    """The words (and pauses) of the lines only: what makes timing.json belong to THIS script."""
    return hashlib.sha256(json.dumps([[i, t, p] for i, t, p in _texts(script)], ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def inputs_hash(script, extra=None):
    """What the times depend on: the words (and pauses) of each line, and the voices/settings given in `extra`."""
    blob = json.dumps([[i, t, p] for i, t, p in _texts(script)] + [extra], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _doc(source, script, spans, total, extra=None, warnings=(), **more):
    ids = [i for i, _, _ in _texts(script)]
    return dict({"schema_version": SCHEMA_VERSION, "source": source,
                 "lines": [{"id": i, "start": round(a, 3), "end": round(b, 3)} for i, (a, b) in zip(ids, spans)],
                 "total": round(float(total), 3), "texts": texts_hash(script), "inputs": inputs_hash(script, extra),
                 "warnings": list(warnings)}, **more)


def from_voices(script, scenes, tts_cfg, fallback_voice, progress=None):
    """Make (or find in the cache) the clip of every line and return the timing document.
    `scenes` = [{"text", "role", "speaker_id"}] for the lines with words (what voice_lines.pick_voice reads);
    `tts_cfg` = the project's ElevenLabs settings (role_voices, narrator_voice, speaker_voices, line_gap ...).
    Raises tts_eleven.VoiceBatchStopped when a limit stops the batch (the finished lines stay cached)."""
    from core import engine
    rows = _texts(script)
    cfg = dict(tts_cfg, natural_timing=True)
    with tempfile.TemporaryDirectory() as tmp:
        audio, timings, _, chars = engine.tts_eleven_build([t for _, t, _ in rows], fallback_voice, 60, tmp, cfg, progress, scenes,
                                                           [p for _, _, p in rows])
    extra = {"voices": [cfg.get(k) for k in ("role_voices", "narrator_voice", "speaker_voices", "model", "line_gap", "line_settings")],
             "fallback": fallback_voice}
    return _doc("voices", script, timings, len(audio) / engine.SR, extra, characters={"new": chars["new"], "cached": chars["cached"]})


def estimate(script, duration=None):
    """Times for a video without voices: the silent render's split (text length decides how long each line is)."""
    rows = _texts(script)
    total = float(duration) if duration else max(6.0, round(sum(len(t.split()) for _, t, _ in rows) / 2.5, 1))
    weights = [max(len(t), 1) for _, t, _ in rows]
    cum, acc = [0.0], 0.0
    for w in weights:
        acc += w
        cum.append(acc / sum(weights))
    spans = [(.5 + (total - 1.0) * cum[i], .5 + (total - 1.0) * cum[i + 1] - .15) for i in range(len(rows))]
    return _doc("estimate", script, spans, total, extra={"duration": total},
                warnings=["No voices yet: these times are an estimate. Make the voices and plan again for exact times."])


def from_audio(script, audio_path):
    """Times of the lines of a script that was read into one audio file."""
    from core import engine
    import os
    rows = _texts(script)
    w = os.path.join(tempfile.mkdtemp(), "in.wav")
    engine.to_wav(audio_path, w)
    sr, x = engine.read_wav(w)
    total = max(0.1, len(x) / sr)
    blocks = engine.speech_blocks(audio_path, total)
    spans = voice_lines.timings_from_blocks(blocks, len(rows)) if rows else []
    warnings = []
    if not spans:
        weights = [max(len(t), 1) for _, t, _ in rows]
        cum, acc = [0.0], 0.0
        for wt in weights:
            acc += wt
            cum.append(acc / sum(weights))
        spans = [(total * cum[i], total * cum[i + 1] - .05) for i in range(len(rows))]
        warnings.append(f"The audio has {len(blocks)} speech blocks for {len(rows)} lines, so the line times are estimated "
                        "from the text length. Check the shots against the audio.")
    return _doc("audio", script, spans, total, extra={"audio": os.path.basename(str(audio_path)), "size": os.path.getsize(audio_path)},
                warnings=warnings)


# ---------------------------------------------------------------- reading it back
def by_line(timing):
    """{line id: (start, end)}."""
    return {r["id"]: (r["start"], r["end"]) for r in (timing or {}).get("lines") or []}


def fits(timing, script):
    """True when timing.json belongs to this script: the same lines with the same words, in order. A script whose words changed
    after the times were made does not fit (the times would be those of other sentences)."""
    ids = [i for i, _, _ in _texts(script)]
    return bool(timing) and [r["id"] for r in timing.get("lines") or []] == ids and timing.get("texts") == texts_hash(script)


def shot_windows(shots, timing):
    """{shot id: (from, to)} in seconds: the shot's picture is shown from .05 s before its first line starts until .05 s before
    the next shot's first line starts (the last shot until the end). {} when the times are not known."""
    times = by_line(timing)
    firsts = []
    for sh in shots:
        t = times.get(sh["line_ids"][0])
        if t is None:
            return {}
        firsts.append(t[0])
    out = {}
    for k, sh in enumerate(shots):
        start = 0.0 if k == 0 else max(0.0, firsts[k] - LEAD)
        end = max(0.0, firsts[k + 1] - LEAD) if k + 1 < len(shots) else float(timing["total"])
        out[sh["id"]] = (round(start, 3), round(max(end, start), 3))
    return out


def line_times(script, timing):
    """[{"id", "speaker", "text", "start", "end"}] for the planner's prompt."""
    t = by_line(timing)
    return [{"id": ln["id"], "speaker": ln.get("role") or ln.get("speaker"), "text": ln["text"],
             "start": t[ln["id"]][0], "end": t[ln["id"]][1]} for ln in script.get("lines") or [] if ln["id"] in t]
