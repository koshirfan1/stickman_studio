"""Comedy mode: what "style: comedy" changes. Only words for the AI and checks; no new drawing or sound code lives here.

The brief's `style` is free text ("Storytelling" by default). Any style that reads "comedy" (any case) switches this on. A project in
another style is planned, drawn and checked exactly as before: effects an AI adds anyway are left out with a note (see `strip`).
Nothing here is copied from any channel: it is the general shape of a short comedy story, written fresh.
"""
from core import fx, sfx, sign_art

STYLE = "comedy"


def is_comedy(style):
    return isinstance(style, str) and style.strip().lower() == STYLE


SCRIPT_GUIDE = """Comedy structure (this is a comedy):
- Open with a hook in the first line: a funny claim, a question or a situation that makes the viewer want the answer.
- Then a short baseline: one or two lines that make the normal situation clear, so the joke has something to break.
- Then a chain of small scenes (vignettes), each one a short setup and a punchline. Each is a little worse, bigger or sillier than the last.
- Keep escalating: change the stakes, the place or the people so it never repeats itself. Do not explain a joke.
- One peak: the biggest, most absurd moment of the story, about three quarters of the way through.
- End on the last punchline, in the last line. No moral, no summary after it, no "thanks for watching".
- Short spoken lines, one idea per line, the funny word at the end of the line. Plain words a voice actor can say fast.
- Write original jokes and original characters' situations; do not copy any existing show, channel or comedian."""


def director_guide():
    """The Director's extra rules for a comedy, built from what the code really supports so the words cannot drift from it."""
    return f"""Comedy rules for this video (all optional, use them sparingly; a shot with nothing special needs none of them):
- "sfx": a short sound on a beat. [{{"id": "...", "at": seconds, "vol": 0.0-1.0 (optional)}}]. ids: {', '.join(sfx.IDS)}.
  At most one or two per shot, on the funny word or the action (a fall: thud; a bounce: boing; a surprise: gasp or record_scratch).
- "fx": camera effects on the finished picture. At most two per shot.
  {{"type": "punch", "at": s, "scale": {fx.PUNCH_SCALE[0]}-{fx.PUNCH_SCALE[1]} (default {fx.PUNCH_DEFAULT}), "hold": 0-{fx.HOLD_MAX} s (default {fx.HOLD_DEFAULT})}} zooms into the middle on the punchline.
  {{"type": "shake", "at": s, "amp": 0-{fx.AMP_MAX} (default {fx.AMP_DEFAULT}), "dur": 0.05-{fx.DUR_MAX} s (default {fx.DUR_DEFAULT})}} for an impact.
  {{"type": "label", "text": "1-{fx.LABEL_MAX_TEXT} characters", "at": s, "dur": {fx.LABEL_DUR[0]}-{fx.LABEL_DUR[1]} s (default {fx.LABEL_DUR_DEFAULT}), "pos": "auto|top|middle|bottom"}} pops words up; leave pos out so it avoids faces.
- A sign gag: a prop object {{"id": "prop.sign", "text": "1-{sign_art.MAX_TEXT} characters", "x", "y", "height"}} (it needs no entry in "needs"). Use at most one per video, for a joke the picture can tell.
- Every "at" is seconds from the START OF THE VIDEO and must lie inside that shot's window, like the prop times.
- Put the strongest effect on the peak and the last punchline. Do not put an effect on every line: a gag that happens every time is no gag.
- Pacing: shots of about 2 to 6 seconds work well for a comedy; mostly hard cuts ("transition_in": "cut"). Use "slide" only now and then for a change of place.
  When the story allows it, cut away and come back to the same place (place A, place B, back to A, then C, back to A): the return is a joke of its own.
- Use only the ids and types above. Anything else is thrown away."""


def strip(shots, repairs=None):
    """Take the comedy effects out of shots (used when the style is not comedy). -> number of shots changed."""
    n = 0
    for sh in shots:
        gone = [k for k in ("sfx", "fx") if sh.pop(k, None)]
        n += bool(gone)
    if n and repairs is not None:
        repairs.append(f"{n} shot(s) had sound or camera effects; they were left out because the style is not comedy")
    return n
