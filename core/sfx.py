"""Comedy sound effects: a small kit made by code (ffmpeg's built-in generators), so nothing is shipped or downloaded.

Each sound is a short mono WAV (under 1.5 s), made once and cached by id + GENERATOR_VERSION.
Shots ask for them with  sfx: [{"id": "boing", "at": 3.2, "vol": 0.8}]  (`at` = seconds from the start of the video).
"""
import os, subprocess, shutil, tempfile, wave

GENERATOR_VERSION = 1
SR = 44100
ROOT = os.path.join(os.path.expanduser("~"), ".stickman_studio", "sfx")
MAX_CUES_PER_SHOT = 6
MAX_CUES = 60
DEFAULT_VOL = 0.8
DEFAULT_MIX = 0.7      # the brief's `sfx_vol`: how loud the effects are against the voice

# id -> (duration seconds, ffmpeg lavfi source + filters). Every source is deterministic (fixed seeds, no randomness).
_E = "aevalsrc=exprs='{expr}':d={d}:s=44100"
KIT = {
    "pop":            (0.15, _E.format(expr="0.9*sin(2*PI*(300+4000*t)*t)*exp(-38*t)", d=0.15)),
    "whoosh":         (0.70, "anoisesrc=d=0.7:c=pink:r=44100:a=0.9:seed=11,bandpass=f=900:w=1.6,"
                             "tremolo=f=5:d=0.4,afade=t=in:d=0.3,afade=t=out:st=0.35:d=0.35"),
    "boing":          (0.95, _E.format(expr="0.8*sin(2*PI*(180+120*sin(2*PI*7*t))*t)*exp(-3.2*t)", d=0.95)),
    "thud":           (0.50, _E.format(expr="0.95*sin(2*PI*(95-70*t)*t)*exp(-11*t)", d=0.5)),
    "slap":           (0.25, "anoisesrc=d=0.25:c=white:r=44100:a=0.9:seed=5,highpass=f=1200,"
                             "afade=t=out:st=0.02:d=0.2"),
    "ding":           (1.20, _E.format(expr="0.7*(sin(2*PI*1318.5*t)+0.35*sin(2*PI*2637*t))*exp(-4*t)", d=1.2)),
    "record_scratch": (0.70, "anoisesrc=d=0.7:c=brown:r=44100:a=0.9:seed=3,highpass=f=500,"
                             "tremolo=f=40:d=0.8,afade=t=in:d=0.03,afade=t=out:st=0.45:d=0.25"),
    "slurp":          (0.60, _E.format(expr="0.7*sin(2*PI*(250+1100*t+40*sin(2*PI*14*t))*t)*min(1,t*20)*exp(-1.5*t)", d=0.6)),
    "gasp":           (0.50, "anoisesrc=d=0.5:c=pink:r=44100:a=0.9:seed=9,bandpass=f=1800:w=1.2,"
                             "afade=t=in:d=0.18,afade=t=out:st=0.2:d=0.3"),
    "sparkle":        (0.90, _E.format(
        expr="0.35*(sin(2*PI*1760*t)*exp(-6*t)+sin(2*PI*2349*(t-0.12))*exp(-6*(t-0.12))*gt(t,0.12)"
             "+sin(2*PI*3136*(t-0.24))*exp(-6*(t-0.24))*gt(t,0.24))", d=0.9)),
}
IDS = tuple(KIT)


def _ffmpeg():
    p = shutil.which("ffmpeg")
    if p:
        return p
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def path_for(sfx_id, root=None):
    """The cached WAV for a sound, made on first use. Raises KeyError for an id that is not in the kit."""
    if sfx_id not in KIT:
        raise KeyError(sfx_id)
    root = root or ROOT
    out = os.path.join(root, f"{sfx_id}.v{GENERATOR_VERSION}.wav")
    if os.path.exists(out):
        return out
    os.makedirs(root, exist_ok=True)
    dur, src = KIT[sfx_id]
    tmp = os.path.join(root, f".{sfx_id}.{os.getpid()}.{id(out)}.wav")
    try:
        r = subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", src, "-t", str(dur),
                            "-af", "alimiter=limit=0.9", "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", tmp],
                           capture_output=True)
        if r.returncode != 0:
            raise RuntimeError(f"Could not make the '{sfx_id}' sound: " + r.stderr.decode(errors="ignore")[-300:])
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return out


def duration(sfx_id, root=None):
    with wave.open(path_for(sfx_id, root), "rb") as w:
        return w.getnframes() / w.getframerate()


def clean_cues(raw, repairs=None, label="shot"):
    """Plain data in, plain data out: [{"id","at","vol"?}] with unknown ids, non-numbers and negative times dropped.
    Never raises; every drop is noted in `repairs`."""
    rep = repairs if repairs is not None else []
    if raw is None:
        return []
    if not isinstance(raw, list):
        rep.append(f"{label}: 'sfx' must be a list; ignored")
        return []
    out = []
    for c in raw:
        cid = str(c.get("id")).strip().lower().replace(" ", "_").replace("-", "_") if isinstance(c, dict) else None
        if cid not in KIT:
            rep.append(f"{label}: unknown sound effect '{str(c.get('id') if isinstance(c, dict) else c)[:30]}' dropped")
            continue
        at = c.get("at")
        if isinstance(at, bool) or not isinstance(at, (int, float)) or at != at or at < 0 or at > 3600:
            rep.append(f"{label}: sound '{cid}' needs a time 'at' in seconds; dropped")
            continue
        cue = {"id": cid, "at": round(float(at), 3)}
        if "vol" in c:
            v = c.get("vol")
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not 0 <= v <= 1:
                rep.append(f"{label}: sound '{cid}' volume must be 0 to 1; using {DEFAULT_VOL}")
            else:
                cue["vol"] = round(float(v), 3)
        out.append(cue)
    if len(out) > MAX_CUES_PER_SHOT:
        rep.append(f"{label}: too many sound effects, kept {MAX_CUES_PER_SHOT}")
        out = out[:MAX_CUES_PER_SHOT]
    return out


def in_window(cues, start, end, repairs=None, label="shot", what="sound"):
    """Keep the cues that start inside [start, end] (seconds); drop the others with a note."""
    keep = []
    for c in cues:
        if start - 1e-6 <= c["at"] <= end + 1e-6:
            keep.append(c)
        elif repairs is not None:
            repairs.append(f"{label}: {what} '{c.get('id') or c.get('type')}' at {c['at']}s is outside the shot ({start:.2f}-{end:.2f}s); dropped")
    return keep
