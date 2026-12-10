"""What the renderer can really draw right now (everything else is 'planned': a plan can name it, a video cannot show it
yet). Asked of the renderer itself - never a hard-coded list - so a new painter or a new prop drawing is noticed by
itself. Shared by the studio UI and the Reviewer."""
from core.agents import vocab
from core.assets import prop_art


def drawn():
    from core import scene as scene_mod
    from core import storybook  # noqa: F401  (importing it registers the location painters)
    return {"cast": set(vocab.CAST), "location": set(scene_mod.painted_locations()), "prop": prop_art.drawn_ids(vocab.PROPS)}
