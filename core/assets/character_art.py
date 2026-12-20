"""Load vector artwork stored in character library manifests."""
from PIL import Image


def load(character_id):
    """Return a trimmed RGBA drawing for a vector character, or None when it has no artwork."""
    from core.assets import ai_props
    from core.assets.registry import default_registry

    manifest = default_registry().get(character_id, "character")
    if not manifest or manifest.get("source") != "vector":
        return None
    shapes = (manifest.get("params") or {}).get("shapes")
    if ai_props.validate_shapes(shapes):
        return None
    return ai_props.render_prop({"shapes": shapes}, 512, trim=True)


def has_art(character_id):
    """Does this character have a usable drawing in the library? (Checked without painting it.)"""
    from core.assets import ai_props
    from core.assets.registry import default_registry

    manifest = default_registry().get(character_id, "character")
    return bool(manifest) and manifest.get("source") == "vector" and not ai_props.validate_shapes((manifest.get("params") or {}).get("shapes"))


def image(character_id, height_px):
    """Return the character drawing resized to a target height while preserving its aspect ratio."""
    art = load(character_id)
    if art is None:
        return None
    height = max(2, int(height_px))
    width = max(1, round(art.width * height / art.height))
    return art.resize((width, height), Image.LANCZOS)
