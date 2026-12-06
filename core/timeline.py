"""Timeline: what is on screen at a given second. One ordered list of segments, each with its time span, text, speaker,
pose kind and Look. The render loop asks `at(now)`; it no longer keeps five parallel lists and an index of its own.

Rules (the same ones the renderer always used):
  - a segment starts .05 s early, so the picture changes just before the voice does
  - its caption shows from .05 s before it starts to .25 s after it ends
  - when the Look changes between two segments, the new one fades in over the first .3 s
"""
from collections import namedtuple

from core import scene as scene_mod

Segment = namedtuple("Segment", "start end text kind speaker theme look")
Moment = namedtuple("Moment", "text kind speaker theme look fade")

LEAD = .05
TAIL = .25
FADE = .3


class Timeline:
    def __init__(self, segments, default_theme="day"):
        self.segments = list(segments)
        self.default_theme = default_theme
        self._idx = 0

    @classmethod
    def build(cls, sents, timings, theme_list, look_list, kinds, speakers, default_theme="day"):
        """Parallel per-sentence lists (the shape the engine builds) -> a Timeline. `timings` may be empty: then there is
        no caption and no change of scene, only the first sentence's look."""
        segs = []
        for k, (s0, s1) in enumerate(timings[:len(sents)]):
            segs.append(Segment(s0, s1, sents[k], kinds[k], speakers[k], theme_list[k], look_list[k]))
        tl = cls(segs, default_theme)
        tl._first = (theme_list[0], look_list[0]) if theme_list else None
        return tl

    _first = None

    def __len__(self):
        return len(self.segments)

    def duration(self):
        return max((s.end for s in self.segments), default=0.0)

    def at(self, now):
        segs = self.segments
        if not segs:
            theme, look = self._first or (self.default_theme, None)
            return Moment("", "n", 0, theme, look, 0)
        if now < segs[self._idx].start - LEAD:   # time went backwards (a preview scrubbed back): start again
            self._idx = 0
        while self._idx + 1 < len(segs) and now >= segs[self._idx + 1].start - LEAD:
            self._idx += 1
        i = self._idx
        seg = segs[i]
        shown = seg.start - LEAD <= now <= seg.end + TAIL
        fade = 0
        if i > 0 and seg.look != segs[i - 1].look and 0 <= now - seg.start < FADE:
            fade = 1 - (now - seg.start) / FADE
        return Moment(seg.text if shown else "", seg.kind if shown else "n", seg.speaker, seg.theme, seg.look, fade)


def looks_for(plan, sents, theme_list):
    """One Look per sentence: from the scene's own location/time/weather, else from its theme (what old projects did)."""
    have = bool(plan) and len(plan) == len(sents)
    return [scene_mod.from_scene(plan[k] if have else None, theme_list[k]) for k in range(len(sents))]
