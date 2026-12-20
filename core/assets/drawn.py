"""What the renderer can really draw right now (everything else is 'planned': a plan can name it, a video cannot show it
yet). Asked of the renderer itself - never a hard-coded list - so a new painter or a new prop drawing is noticed by
itself. Shared by the studio UI and the Reviewer."""
from core.agents import vocab
from core.assets import prop_art


# The characters the code draws itself, so their face and hands can change (core/face.py, core/gesture.py). Every other
# character is a still picture: it can stand in a shot and speak (its mouth opens), but its face and arms never change.
CODE_DRAWN = ("chacha", "gulu", "khala")


def cast_ready():
    """The characters the renderer can really show: the code-drawn ones, and those with a drawing in the library."""
    from core.assets import character_art
    return {c for c in vocab.CAST if c in CODE_DRAWN or character_art.has_art(c)}


def drawn():
    from core import scene as scene_mod
    from core import storybook  # noqa: F401  (importing it registers the location painters)
    return {"cast": cast_ready(), "expressive": set(CODE_DRAWN), "location": set(scene_mod.painted_locations()), "prop": prop_art.drawn_ids(vocab.PROPS)}
