"""Per-line voices: pause markers, which voice speaks a line, and finding lines in one finished audio file.

Pure functions, no network. The pause gap is always made locally (silence between the clips), and no pause tag is ever
sent to ElevenLabs: its docs say `<break>` tags do not work with Eleven v3 / v4, and `[pause]` is not a documented tag,
so this works the same on every model. A line that ends in '...' keeps its dots in the spoken text (the models use
them for weight) and also gets a longer gap.
"""
import re

DEFAULT_GAP = 0.4        # seconds of silence between two lines
PAUSE_TAG_GAP = 1.0      # a line ending in [pause]
PAUSE_DOTS_GAP = 0.8     # a line ending in ... or the single character
MAX_GAP = 3.0            # ElevenLabs itself only handles pauses up to about 3 s

_PAUSE_TAG = re.compile(r"\[\s*pause(?:\s*[=:]?\s*(\d+(?:\.\d+)?)\s*s?)?\s*\]", re.I)   # [pause]  [pause 1.5]  [pause=2s]
_DOTS_END = re.compile(r"(?:\.{3,}|…)\s*$")


def clean_gap(value, default=DEFAULT_GAP):
    try:
        return round(min(MAX_GAP, max(0.0, float(value))), 3)
    except (TypeError, ValueError):
        return default


def clean_line(text):
    """(spoken text, pause after in seconds or None). Pause tags are removed from the text; a tag in the middle of a
    line only separates words (no pause); a tag at the end, or trailing dots, make the gap after the line longer."""
    text = str(text or "")
    tags = list(_PAUSE_TAG.finditer(text))
    pause = None
    if tags:
        last = tags[-1]
        if not text[last.end():].strip():                       # the marker is the last thing on the line
            pause = clean_gap(last.group(1), PAUSE_TAG_GAP) if last.group(1) else PAUSE_TAG_GAP
        text = re.sub(r"[ \t]{2,}", " ", _PAUSE_TAG.sub(" ", text)).strip()
    if _DOTS_END.search(text):
        pause = max(pause or 0.0, PAUSE_DOTS_GAP)
    return text, pause


def line_gap(pause, default=DEFAULT_GAP):
    """Silence after a line: the longer of the project gap and the line's own pause."""
    return max(default, pause) if pause else default


def norm_role(name):
    """'  Girl. ' -> 'girl'. Roles match without caring about case, spaces or end punctuation."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s؀-ۿ'-]", " ", str(name or "").lower())).strip()


def pick_voice(scene, cfg, routes=None, fallback=""):
    """The route {voice_id, model, settings} that speaks one line, first match wins:
        1. the line's role in the project voice map ('Girl' -> voice), or 'narrator' -> the narrator voice
        2. the line's character id in the voice map
        3. a line with no role: the narrator voice, when the project has one
        4. the saved character profile (how it worked before)
        5. `fallback` (the single voice picked for the whole video)
    Returns {} when nothing matches. cfg keys: role_voices {norm role or character id: voice_id}, narrator_voice."""
    cfg = cfg or {}
    voices = {norm_role(k): str(v) for k, v in (cfg.get("role_voices") or {}).items() if v}
    narrator = str(cfg.get("narrator_voice") or "")
    role = norm_role(scene.get("role"))
    sid = str(scene.get("speaker_id") or "")
    vid = ""
    if role:
        vid = (narrator if role == "narrator" else "") or voices.get(role, "")
    vid = vid or voices.get(norm_role(sid), "")
    if not vid and not role:
        vid = narrator
    if vid:
        return {"voice_id": vid}
    route = (routes or {}).get(sid)
    if isinstance(route, dict) and route.get("voice_id"):
        return route
    return {"voice_id": fallback} if fallback else {}


def uncovered(scenes, cfg, routes=None, fallback=""):
    """Characters (ids) that have lines but no voice at all, in order."""
    out = []
    for sc in scenes:
        if not pick_voice(sc, cfg, routes, fallback):
            sid = str(sc.get("speaker_id") or "")
            if sid not in out:
                out.append(sid)
    return out


# ------------------------------------------------------------------ one finished audio file: where is each line?
def silence_blocks(ffmpeg_stderr, total):
    """Speech blocks [(start, end)] from the stderr of `ffmpeg -af silencedetect`, which prints silence_start / silence_end.
    The first speech starts at 0 when the file does not begin with silence; a trailing silence ends the last block."""
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", ffmpeg_stderr)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*(-?[\d.]+)", ffmpeg_stderr)]
    blocks, cursor = [], 0.0
    for i, s in enumerate(starts):
        s = max(0.0, s)
        if s - cursor > 0.05:
            blocks.append((cursor, s))
        cursor = ends[i] if i < len(ends) else total
    if total - cursor > 0.05:
        blocks.append((cursor, total))
    return blocks


def timings_from_blocks(blocks, n_lines, lead=0.05):
    """Line i = speech block i, or None when the number of blocks does not match the number of lines (the caller then
    falls back to Whisper or proportional timing and tells the person). A caption appears `lead` s before its audio."""
    if n_lines <= 0 or len(blocks) != n_lines:
        return None
    return [(max(0.0, a - lead), b) for a, b in blocks]
