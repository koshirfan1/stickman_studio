"""AssetBuilder: Director v2 names things the library may not have ("girl batting", "broken heart"); this gives each name an id.

For every need, in this order (library first, AI last, and the AI at most MAX_NEW_ASSETS times per video):
  1. the library already has it (by name)                      -> reused, free
  2. a figure of a library character in a pose                  -> the saved figure when there is one (free), else drawn once
  3. a recoloured version of a prop it has ("blue bench")       -> made by code, free
  4. a very similar drawn prop (spelling and shared words)      -> reused, free
  5. the AI draws it with core.assets.ai_props                  -> one request (up to 3 redraws), saved forever
A need that cannot be met (no AI set up, the cap is reached, the drawing keeps failing) is left out of the plan and says why in
`log`; the video is still made. Nothing the AI returns is executed: it is validated shape data, drawn by our code.
"""
from core.agents import asset_planner, vocab
from core.assets import ai_props, figures, matching, prop_art

MAX_NEW_ASSETS = 8
AUTO_SIMILAR = .8            # a similar prop is used without asking only when it is this close (0..1)


def key(name):
    return matching.norm(name)


class Builder:
    def __init__(self, library_root, ask_fn=None, max_new=MAX_NEW_ASSETS, drawn=None):
        """ask_fn(system, user) -> text: the AI that draws (ai_props.props_ask_fn(cfg)); None = no AI, nothing is drawn.
        drawn = the props the renderer can draw (asked of the renderer when not given)."""
        self.root, self.ask_fn, self.max_new = library_root, ask_fn, max_new
        self.created, self.log, self._memo = [], [], {}
        if drawn is None:
            from core.assets import drawn as drawn_mod
            drawn = drawn_mod.drawn()["prop"]
        self.drawn = set(drawn)

    # ------------------------------------------------------------ bookkeeping
    def _note(self, need, how, pid=None, note=""):
        self.log.append({"name": need["name"], "kind": need["kind"], "how": how, "id": pid, "note": note})
        return pid

    def _room(self):
        return len(self.created) < self.max_new

    def _made(self, pid):
        self.created.append(pid)
        vocab.refresh_props()
        self.drawn.add(pid)
        return pid

    # ------------------------------------------------------------ one need
    def resolve(self, need):
        """need = {"name", "kind": "prop" | "figure", "base"?, "pose"?} -> the id to use, or None. A name asked twice (a retry
        after a validation error) is answered from memory, so nothing is paid for twice."""
        ident = (need["kind"], key(need["name"]), need.get("base"), need.get("pose"))
        if ident not in self._memo:
            self._memo[ident] = self._resolve(need)
        return self._memo[ident]

    def _resolve(self, need):
        name = need["name"]
        if need["kind"] == "figure":
            pid, as_prop = self._figure(need)
            if not as_prop:
                return pid
        known = vocab.resolve("prop", name)
        if known:
            return self._note(need, "library", known, "" if known in self.drawn else "in the library but not drawn yet")
        var = asset_planner.variant_for(name, self.drawn)
        if var and self._room():
            try:
                spec = asset_planner.make_variant(var["base"], var["color"])
                pid = ai_props.save_prop(self.root, spec, names=asset_planner.variant_names(name, var["base"], var["color"]), on_duplicate="number")
                return self._note(need, "variant", self._made(pid))
            except ValueError as e:
                self._note(need, "variant_failed", None, str(e))
        near = [s for s in asset_planner.similar(name, self.drawn) if s["drawn"] and s["score"] >= AUTO_SIMILAR]
        if near:
            return self._note(need, "similar", near[0]["id"], f"used {near[0]['label']}")
        return self._draw(need)

    def _figure(self, need):
        """A figure: the saved one, else draw it. Returns (id or None, try_as_prop): the name is tried as an ordinary prop only
        when the request itself was invalid (an unknown base or pose), never after a failed drawing."""
        try:
            pose = figures.normalize_pose(need.get("pose"))
            figures.base_shapes(need.get("base"))
        except ai_props.PropError as e:
            self._note(need, "figure_invalid", None, str(e))
            return None, True
        have = figures.find_figure(self.root, need["base"], pose)
        if have:
            return self._note(need, "figure_reused", have), False
        if not self._room():
            return self._note(need, "skipped", None, f"{self.max_new} new assets is the limit for one video"), False
        if not self.ask_fn:
            return self._note(need, "skipped", None, "no AI is set up to draw the figure"), False
        res = figures.ensure_figure(self.ask_fn, self.root, need["base"], pose, need["name"])
        if not res["ok"]:
            return self._note(need, "failed", None, "the AI could not draw a good figure: " + "; ".join(res["errors"][:2])), False
        return self._note(need, "figure_drawn", self._made(res["id"])), False

    def _draw(self, need):
        if not self._room():
            return self._note(need, "skipped", None, f"{self.max_new} new assets is the limit for one video")
        if not self.ask_fn:
            return self._note(need, "skipped", None, "not in the library, and no AI is set up to draw it")
        res = ai_props.generate_prop(self.ask_fn, need["name"], need.get("context", ""))
        if not res["ok"]:
            return self._note(need, "failed", None, "the AI could not draw a good picture: " + "; ".join(res["errors"][:2]))
        try:
            pid = ai_props.save_prop(self.root, res["spec"], names=[need["name"]], on_duplicate="number")
        except OSError:
            return self._note(need, "failed", None, "the library folder could not be written")
        return self._note(need, "drawn", self._made(pid))

    # ------------------------------------------------------------ many
    def resolve_all(self, needs):
        """{key(name): id} for the needs that could be met."""
        out = {}
        for n in needs:
            pid = self.resolve(n)
            if pid:
                out[key(n["name"])] = pid
        return out
