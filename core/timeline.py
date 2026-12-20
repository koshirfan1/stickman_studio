"""Timeline: what is on screen at a given second. One ordered list of segments, each with its time span, text, speaker,
pose kind and Look. The render loop asks `at(now)`; it no longer keeps five parallel lists and an index of its own.

Rules (the same ones the renderer always used):
  - a segment starts .05 s early, so the picture changes just before the voice does
  - its caption shows from .05 s before it starts to .25 s after it ends
  - when the Look changes between two segments, the new one fades in over the first .3 s
  - a segment marked `slide` (the first line of a shot with transition_in "slide") slides in from the right over the first .25 s
"""
from collections import namedtuple

from core import scene as scene_mod

Segment = namedtuple("Segment", "start end text kind speaker theme look props cast_present talk slide face beats gestures light", defaults=((), None, True, False, None, (), (), None))
Moment = namedtuple("Moment", "text kind speaker theme look fade props cast_present talk face beats gestures light", defaults=((), None, True, None, (), (), None))

LEAD = .05
TAIL = .25
FADE = .3
SLIDE = .25


class Timeline:
    def __init__(self, segments, default_theme="day"):
        self.segments = list(segments)
        self.default_theme = default_theme
        self._idx = 0

    @classmethod
    def build(cls, sents, timings, theme_list, look_list, kinds, speakers, default_theme="day", props_list=None,
              cast_list=None, talk_list=None, slide_list=None, face_list=None, gesture_list=None, light_list=None):
        """Parallel per-sentence lists (the shape the engine builds) -> a Timeline. `timings` may be empty: then there is
        no caption and no change of scene, only the first sentence's look."""
        segs = []
        for k, (s0, s1) in enumerate(timings[:len(sents)]):
            segs.append(Segment(s0, s1, sents[k], kinds[k], speakers[k], theme_list[k], look_list[k],
                                tuple(props_list[k]) if props_list and k < len(props_list) else (),
                                tuple(cast_list[k]) if cast_list and k < len(cast_list) and cast_list[k] is not None else None,
                                bool(talk_list[k]) if talk_list and k < len(talk_list) else True,
                                bool(slide_list[k]) if slide_list and k < len(slide_list) else False,
                                *((face_list[k] if k < len(face_list) else (None, ())) if face_list else (None, ())),
                                tuple(gesture_list[k]) if gesture_list and k < len(gesture_list) else (),
                                light_list[k] if light_list and k < len(light_list) else None))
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
            return Moment("", "n", 0, theme, look, 0, (), None)
        if now < segs[self._idx].start - LEAD:   # time went backwards (a preview scrubbed back): start again
            self._idx = 0
        while self._idx + 1 < len(segs) and now >= segs[self._idx + 1].start - LEAD:
            self._idx += 1
        return self._moment(self._idx, now)

    def _moment(self, i, now):
        segs = self.segments
        seg = segs[i]
        shown = seg.start - LEAD <= now <= seg.end + TAIL
        fade = 0
        if i > 0 and seg.look != segs[i - 1].look and 0 <= now - seg.start < FADE:
            fade = 1 - (now - seg.start) / FADE
        return Moment(seg.text if shown else "", seg.kind if shown else "n", seg.speaker, seg.theme, seg.look, fade,
                      seg.props, seg.cast_present, seg.talk, seg.face, seg.beats, seg.gestures, seg.light)

    def slide_at(self, now):
        """During the first SLIDE seconds of a `slide` segment: (what the old shot still shows, how far the new one has come 0..1);
        else None. A pure function of `now`: the same second always gives the same answer."""
        segs = self.segments
        for i in range(1, len(segs)):
            if segs[i].slide and 0 <= now - (segs[i].start - LEAD) < SLIDE:
                if now < segs[i].start - LEAD or (i + 1 < len(segs) and now >= segs[i + 1].start - LEAD):
                    return None
                x = (now - (segs[i].start - LEAD)) / SLIDE
                return self._moment(i - 1, now), x * x * (3 - 2 * x)
        return None


def props_for(plan, sents):
    """The props to draw in each sentence's picture (ids; v2 plans only, older scenes have none)."""
    have = bool(plan) and len(plan) == len(sents)
    return [tuple(plan[k].get("props") or ()) if have else () for k in range(len(sents))]


def cast_for(plan, sents):
    """Cast ids per sentence, preserving the legacy renderer when no custom character is present."""
    have = bool(plan) and len(plan) == len(sents)
    if not have:
        return [None] * len(sents)
    builtin = {"chacha", "gulu", "khala"}
    result = []
    for scene in plan:
        cast = scene.get("cast_present")
        if isinstance(cast, (list, tuple)) and not cast:
            result.append(())                      # an empty list is "nobody on screen", not "the default three"
        elif not isinstance(cast, (list, tuple)) or not any(cid not in builtin for cid in cast):
            result.append(None)
        else:
            result.append(tuple(cast))
    return result


def talk_for(plan, sents):
    """Does the speaker's mouth follow the audio in each sentence's picture? (True unless the scene says talk: False.)"""
    have = bool(plan) and len(plan) == len(sents)
    return [bool(plan[k].get("talk", True)) if have else True for k in range(len(sents))]


def looks_for(plan, sents, theme_list):
    """One Look per sentence: from the scene's own location/time/weather, else from its theme (what old projects did)."""
    have = bool(plan) and len(plan) == len(sents)
    return [scene_mod.from_scene(plan[k] if have else None, theme_list[k]) for k in range(len(sents))]


def slide_for(plan, sents):
    """True for the sentence that starts a shot whose transition is `slide` (only written into scenes by the v2 plan)."""
    have = bool(plan) and len(plan) == len(sents)
    return [bool(plan[k].get("transition") == "slide") if have else False for k in range(len(sents))]


def face_for(plan, sents):
    """(base face id, beats) per sentence, or None when no scene asks for faces (then nothing is drawn differently)."""
    have = bool(plan) and len(plan) == len(sents)
    if not have or not any(sc.get("face") for sc in plan):
        return None
    return [(sc.get("face"), tuple(sc.get("expression") or ())) for sc in plan]


def gesture_for(plan, sents):
    """The gesture beats per sentence, or None when no scene has any (then the arms are drawn as they always were)."""
    have = bool(plan) and len(plan) == len(sents)
    if not have or not any(sc.get("gesture") for sc in plan):
        return None
    return [tuple(sc.get("gesture") or ()) for sc in plan]


def light_for(plan, sents):
    """The light of each sentence's shot, or None when no scene has any (then every picture is drawn as it always was)."""
    have = bool(plan) and len(plan) == len(sents)
    if not have or not any(sc.get("light") for sc in plan):
        return None
    return [sc.get("light") for sc in plan]
