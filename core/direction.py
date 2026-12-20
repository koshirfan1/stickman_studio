"""What the Director may say about the picture beyond the basics: camera, faces, hands and light. Built from the code (core/camera.py,
core/face.py, core/gesture.py, core/light.py) so the words cannot drift from what the renderer really does.

Offered to the Director when the style is comedy or the brief asks for expressive faces ("faces": "expressive"). Otherwise the fields
`expression`, `gesture` and `light` are taken out of its answer (with a note), exactly as comedy effects are, and the offline planner
never writes them at all.
"""
from core import camera, face, gesture, light

FIELDS = ("expression", "gesture", "light")


def enabled(style, expressive):
    from core import comedy
    return bool(expressive) or comedy.is_comedy(style)


def director_guide():
    sources = ", ".join(light.KINDS)
    return f"""Picture rules for this video (all optional; a shot with nothing special needs none of them):
- "camera": {{"shot": "wide|medium|close", "move": "none|slow_push|pan_left|pan_right"}}. "medium" and "wide" are the plain picture; "close"
  zooms {camera.CLOSE_SCALE}x onto the speaker's head, so use it on a reaction or a punchline, and only when the speaker is in the shot.
  "slow_push" creeps in about {int(camera.PUSH * 100)}% over the shot (tension); a pan slides a little. At most one move per shot.
- "expression": the speaker's face changes on a beat. [{{"at": seconds, "face": "..."}}]. faces: {', '.join(face.IDS)}.
  Each shot's "emotion" already sets its starting face, so add beats only when the face must CHANGE inside the shot (a reaction, a twist).
  At most {MAX_BEATS_PER_SHOT} per shot. Only the characters drawn by code (marked in the library list) can change their face.
- "gesture": the speaker's hands. [{{"at": seconds, "pose": "..."}}]. poses: {', '.join(gesture.POSES)}. A pose stays until the next one; end with "down" to rest.
  At most {MAX_BEATS_PER_SHOT} per shot. Only the characters drawn by code can gesture.
- "light": {{"dark": 0-{light.DARK_MAX}, "sources": [{{"kind": "{sources.replace(', ', '|')}", "x": 0-1, "y": 0-1, "radius": {light.RADIUS[0]}-{light.RADIUS[1]} (optional)}}]}}.
  A "tv" or "window" also throws a beam on the floor. Use it for mood (a dark room lit by a TV: place "tv_room", time "night", a "tv" source on the screen).
  At most {light.MAX_SOURCES} sources; x and y are fractions of the picture.
- Every "at" is seconds from the START OF THE VIDEO and must lie inside that shot's window, like the prop times.
- Use only the ids above. Anything else is thrown away."""


MAX_BEATS_PER_SHOT = 6


def strip(shots, repairs=None):
    """Take expression, gesture and light out of shots (used when the style is not comedy and faces are not expressive)."""
    n = 0
    for sh in shots:
        n += bool([k for k in FIELDS if sh.pop(k, None)])
    if n and repairs is not None:
        repairs.append(f"{n} shot(s) had face, hand or light directions; they were left out because expressive faces are not switched on")
    return n
