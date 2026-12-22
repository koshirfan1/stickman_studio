"""Studio API (v2): projects, the step runner, shot pictures, the asset library and render jobs.

The redesigned frontend talks to these routes. They are a thin layer over core.agents (script -> shots -> review),
core.project (project folders) and the engine; nothing here draws or plans by itself.
"""
import base64
import io
import os
import re
import shutil
import threading
import uuid

from flask import Blueprint, jsonify, request

from core.agents import pipeline, schemas, vocab
from core.agents.schemas import SchemaError
from core.assets import prop_art
from core.assets.registry import LIBRARY_ROOT, AssetRegistry
from core.project import format as pfmt
from core import comedy, direction, face, fx, gesture, light, props_plan, set_dressing, sfx, sign_art, tts_eleven, voice_casting, voice_library, voice_lines, voice_timing
from core.agents import voice_caster
from core.character_profiles import load_profiles, voice_route

bp = Blueprint("studio", __name__, url_prefix="/v2")
_host = None                 # backend.api module: config, job table (set by register())
_registry = None
_THUMBS = {}
THUMB_SIZE = (189, 336)       # drawn at 1.5x so the strip stays sharp on high-density screens

def _drawn():
    """What the renderer can really draw right now (see core.assets.drawn)."""
    from core.assets import drawn as drawn_mod
    return drawn_mod.drawn()


RENDER_LOOKS = ("storybook", "stickman")
BRIEF_FIELDS = ("topic", "script", "language", "style", "minutes", "notes", "use_ai", "mode", "size", "platform", "mouth", "sfx", "sfx_vol", "faces", "loudness", "set_lock")


def register(app, host):
    global _host
    _host = host
    app.register_blueprint(bp)


# ------------------------------------------------------------------ project folders
def projects_root():
    root = os.environ.get("STICKMAN_PROJECTS") or os.path.join(os.path.expanduser("~"), ".stickman_studio", "projects")
    os.makedirs(root, exist_ok=True)
    return root


_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def _slug(name):
    """A folder-safe, URL-safe id: ASCII letters, digits, '_' and '-' only (an Urdu-only name becomes 'video').
    The readable title is taken from the script, not from this id."""
    s = re.sub(r"[^A-Za-z0-9_\- ]+", "", str(name or "")).strip().replace(" ", "_")[:60].strip("_-") or "video"
    return f"v-{s}" if s.upper() in _WINDOWS_RESERVED else s


def _dir(pid, must_exist=True):
    """Folder of project `pid`. The id is a plain slug, so it can never point outside the projects folder."""
    if not pid or pid != _slug(pid):
        raise ValueError("Invalid project id")
    d = os.path.join(projects_root(), pid)
    if must_exist and not os.path.isfile(os.path.join(d, "brief.json")):
        raise LookupError(f"Project '{pid}' was not found")
    return d


@bp.errorhandler(LookupError)
def _not_found(e):
    return jsonify({"error": str(e)}), 404


@bp.errorhandler(tts_eleven.ElevenError)
def _eleven_rejected(e):            # a bad voice id, a rejected key...: the person fixes the input, it is not a server fault
    return jsonify({"error": str(e)}), 400


@bp.errorhandler(SchemaError)
def _bad_schema(e):
    return jsonify({"error": str(e)}), 400


@bp.errorhandler(pfmt.ProjectFileError)
def _bad_file(e):
    return jsonify({"error": str(e)}), 400


def _rd(d, name, default=None):
    return pipeline.read(d, name, default)


# ------------------------------------------------------------------ the project as the UI sees it
def _step_states(d):
    state = _rd(d, "project.json", {"steps": {}}) or {"steps": {}}
    out = {}
    for step in pipeline.STEPS:
        try:
            _, h = pipeline._inputs(d, step)
        except RuntimeError:
            out[step] = {"status": "todo"}
            continue
        info = state.get("steps", {}).get(step)
        have = all(os.path.exists(os.path.join(d, f)) for f in pipeline.OUTPUTS[step])
        if not info or not have:
            out[step] = {"status": "todo"}
        else:
            out[step] = {"status": "done" if info.get("hash") == h else "stale", "source": info.get("source", ""),
                         "warnings": info.get("warnings", []), "at": info.get("at")}
    return out


def view(d):
    script, shots = _rd(d, "script.json"), _rd(d, "shots.json")
    last = pfmt.get_step_status(d, "render")
    render = None
    if last.get("out"):
        render = {"out": last["out"], "exists": os.path.exists(last["out"]), "at": last.get("at"),
                  "message": last.get("message", ""),
                  "stale": bool(script and shots and last.get("plan") != pipeline.plan_hash(script, shots, pipeline.project_mouth(d), pipeline.project_sfx(d)[0], pipeline.project_faces(d), pipeline.project_set_lock(d)))}
    out = {"id": os.path.basename(d), "brief": _rd(d, "brief.json"), "script": script, "analysis": _rd(d, "analysis.json"),
           "shots": shots, "review": _rd(d, "review.json"), "steps": _step_states(d), "render": render}
    win = _windows(d, script, shots)
    if win:                                  # only when exact line times exist: when each shot is on screen, for the effect times
        out["windows"] = win
    return out


def _windows(d, script, shots):
    """{shot id: [start, end]} in seconds from the start of the video, or {} when the line times are not known."""
    try:
        timing = pipeline.timing_for(d, script) if script and shots else None
        return voice_timing.shot_windows(shots["shots"], timing) if timing else {}
    except Exception:                        # a missing or old timing file is not a reason to fail the whole project view
        return {}


def _refresh_review(d):
    if _rd(d, "script.json") and _rd(d, "shots.json"):
        try:
            pipeline.run_step(d, "review", force=True)
        except (RuntimeError, ValueError, KeyError):
            pass


# ------------------------------------------------------------------ vocabulary + library
def _label(i):
    return i.split(".")[-1].replace("_", " ").title()


def _also(aliases, own):
    return ", ".join([a for a in aliases if a.isascii() and a != own][:2])


def _cast_parts(character_id):
    description = vocab.CAST_INFO[character_id]
    name, separator, info = description.partition(":")
    return (name.strip(), info.strip()) if separator else (_label(character_id), description)


@bp.get("/vocab")
def get_vocab():
    drawn = _drawn()
    cast = [{"id": c, "name": _cast_parts(c)[0], "info": _cast_parts(c)[1], "drawn": c in drawn["cast"],
             "expressive": c in drawn["expressive"]} for c in vocab.CAST]
    return jsonify({
        "cast": cast, "default_speaker": vocab.DEFAULT_SPEAKER,
        "locations": [{"id": i, "label": _label(i), "also": _also(a, i), "drawn": i in drawn["location"]} for i, a in vocab.LOCATIONS.items()],
        "props": [{"id": i, "label": _label(i), "also": _also(a, i), "drawn": i in drawn["prop"]} for i, a in vocab.PROPS.items()],
        "times": list(vocab.TIMES), "weathers": list(vocab.WEATHERS), "emotions": list(vocab.EMOTIONS),
        "camera_shots": list(vocab.CAMERA_SHOTS), "camera_moves": list(vocab.CAMERA_MOVES), "transitions": list(vocab.TRANSITIONS),
        "max_props": vocab.MAX_PROPS_PER_SHOT,
        "engine_poses": list(vocab.ENGINE_POSES),
        "comedy": {"style": comedy.STYLE, "sign_id": props_plan.SIGN_ID, "text_max": sign_art.MAX_TEXT, "sfx_max": sfx.MAX_CUES_PER_SHOT,
                   "fx_max": fx.MAX_PER_SHOT, "sfx_default_volume": sfx.DEFAULT_MIX,
                   "sfx": [{"id": i, "label": _label(i)} for i in sfx.IDS],
                   "fx": [{"id": "punch", "label": "Punch in"}, {"id": "shake", "label": "Shake"}, {"id": "label", "label": "Pop-up words"}]},
        "look": {"faces": [{"id": i, "label": _label(i)} for i in face.IDS], "poses": [{"id": i, "label": _label(i)} for i in gesture.POSES],
                 "light_kinds": [{"id": i, "label": _label(i)} for i in light.KINDS], "beats_max": direction.MAX_BEATS_PER_SHOT,
                 "dark_max": light.DARK_MAX, "dark_default": light.DARK_DEFAULT, "light_max": light.MAX_SOURCES,
                 "radius": list(light.RADIUS), "radius_default": light.RADIUS_DEFAULT},
    })


def _library():
    """Every asset the person can see: registry manifests plus what the vocabulary knows (marked ready or planned)."""
    global _registry
    if _registry is None:
        _registry = AssetRegistry()
        _registry.load()
    drawn, items, seen = _drawn(), [], set()
    for kind in ("location",):
        for m in _registry.get_by_kind(kind):
            seen.add(("location", m["id"]))
            items.append({"id": m["id"], "kind": "location", "names": m.get("names", []), "tags": m.get("tags", []),
                          "origin": m.get("origin", "builtin"), "drawn": m["id"] in drawn["location"]})
    for i, a in vocab.LOCATIONS.items():
        if ("location", i) not in seen:
            items.append({"id": i, "kind": "location", "names": [i] + a, "tags": [], "origin": "builtin", "drawn": i in drawn["location"]})
    for c, a in vocab.CAST.items():
        items.append({"id": c, "kind": "character", "names": a, "tags": [_cast_parts(c)[1]], "origin": "builtin", "drawn": c in drawn["cast"],
                      "expressive": c in drawn["expressive"]})
    for i, a in vocab.PROPS.items():
        items.append({"id": i, "kind": "prop", "names": a, "tags": [], "origin": "builtin", "drawn": i in drawn["prop"]})
    return items


def _match(q, item):
    q = q.strip().lower()
    if not q:
        return True
    hay = [item["id"].lower()] + [str(n).lower() for n in item["names"]] + [str(t).lower() for t in item["tags"]]
    if any(q in h for h in hay):
        return True
    import difflib
    return bool(difflib.get_close_matches(q, [h for h in hay if " " not in h], n=1, cutoff=.8))


@bp.get("/assets")
def list_assets():
    q, kind = request.args.get("q", ""), request.args.get("kind", "")
    items = [i for i in _library() if (not kind or i["kind"] == kind) and _match(q, i)]
    return jsonify({"assets": items, "total": len(items)})


def _draw_prop(data):
    """Returns (payload, http status). Draw a prop with AI (Gemini when a Gemini key is saved), check it, save it, and from then on use it in videos.
    Body: {"name": "chai stall", "context": "street market" (optional), "id": "prop.chair" (optional: redraw this prop)}."""
    from core import ai
    from core.agents import llm
    from core.assets import ai_props
    name = re.sub(r"\s+", " ", str(data.get("name") or "")).strip()
    if not name or len(name) > 40:
        return {"error": "Type what to draw, for example: chai stall (up to 40 characters)."}, 400
    context = str(data.get("context") or "").strip()[:120]
    pid = data.get("id") if data.get("id") in vocab.PROPS else vocab.resolve("prop", name)    # a name the library knows is a redraw
    cfg = _host.load_cfg()
    if not (ai.split_keys(cfg.get("gemini_api_key")) or llm.ai_available(cfg)):
        return {"error": "No AI is set up yet. Open Settings and add a Gemini key, then try again."}, 400
    try:
        res = ai_props.generate_prop(ai_props.props_ask_fn(cfg), name, context)
    except (ai.AIError, RuntimeError) as e:          # no key, no internet, key rejected, text blocked...
        return {"error": str(e)}, 502
    if not res["ok"]:
        why = "; ".join(res["errors"][:2])
        return {"error": f"The AI could not draw a good {name} in {res['attempts']} tries ({why}). Try again, or a simpler name."}, 422
    spec, new = dict(res["spec"]), pid is None
    if new:
        english = name if re.search("[A-Za-z]", name) else spec["name"]
        spec["name"] = english.lower()
        pid = vocab.resolve("prop", spec["name"])     # the AI may have recognised a prop the library already has under another name
        new = pid is None
    if new:
        try:
            pid = ai_props.save_prop(LIBRARY_ROOT, spec, names=[name, spec["name"]], on_duplicate="reuse")
        except ai_props.DuplicateProp as dup:           # a prop already answers to this name: draw onto it, no second one
            pid, new = dup.existing, False
        except OSError:
            return {"error": "The new prop could not be saved in the library folder (is it read-only?)."}, 500
        vocab.refresh_props()
    prop_art.save(pid, spec)
    return {"ok": True, "id": pid, "label": _label(pid), "new": new, "attempts": res["attempts"],
                    "image": _png(ai_props.render_prop(spec, 320))}, 200

@bp.post("/assets/draw")
def draw_asset():
    payload, code = _draw_prop(request.get_json() or {})
    return jsonify(payload), code


@bp.get("/assets/figure-bases")
def figure_bases():
    """The characters a figure can be drawn from, and the poses."""
    from core.assets import figures
    return jsonify({"bases": figures.bases(), "poses": list(figures.ORDER) + ["holding:<object>"]})


@bp.post("/assets/figure")
def draw_figure():
    """A library character in a new pose, drawn once by the AI and saved for every later video.
    Body: {"base": "school_girl", "pose": "back+walking" | "seated" | "holding:bat" ..., "name": optional, "context": optional}.
    A figure that is already in the library is returned as it is, without asking the AI."""
    from core import ai
    from core.agents import llm
    from core.assets import ai_props, figures
    data = request.get_json() or {}
    base = str(data.get("base") or "")
    try:
        pose = figures.normalize_pose(data.get("pose"))
        figures.base_shapes(base)
    except ai_props.PropError as e:
        return jsonify({"error": str(e)}), 400
    name = re.sub(r"\s+", " ", str(data.get("name") or "")).strip()[:40]
    cfg = _host.load_cfg()
    if not figures.find_figure(LIBRARY_ROOT, base, pose) and not (ai.split_keys(cfg.get("gemini_api_key")) or llm.ai_available(cfg)):
        return jsonify({"error": "No AI is set up yet. Open Settings and add a Gemini key, then try again."}), 400
    try:
        res = figures.ensure_figure(ai_props.props_ask_fn(cfg, 3000), LIBRARY_ROOT, base, pose, name, str(data.get("context") or "")[:120])
    except (ai.AIError, RuntimeError) as e:
        return jsonify({"error": str(e)}), 502
    except OSError:
        return jsonify({"error": "The new figure could not be saved in the library folder (is it read-only?)."}), 500
    if not res["ok"]:
        why = "; ".join(res["errors"][:2])
        return jsonify({"error": f"The AI could not draw a good figure in {res['attempts']} tries ({why}). Try again."}), 422
    vocab.refresh_props()
    shapes = (res.get("spec") or (AssetRegistry(LIBRARY_ROOT).load().get(res["id"], "prop") or {}).get("params") or {}).get("shapes")
    return jsonify({"ok": True, "id": res["id"], "label": _label(res["id"]), "new": res["created"], "attempts": res["attempts"],
                    "image": _png(ai_props.render_prop({"shapes": shapes}, 320)) if shapes else ""})


@bp.delete("/assets/<path:asset_id>")
def remove_asset(asset_id):
    """Take an AI-drawn prop out of the library. The file is moved to props/_removed/ (recoverable)."""
    from core.assets import ai_props
    try:
        ai_props.remove_prop(LIBRARY_ROOT, asset_id)
    except ai_props.PropError as e:
        return jsonify({"error": str(e)}), 400
    vocab.refresh_props()
    return jsonify({"ok": True, "id": asset_id})


# ------------------------------------------------------------------ projects
@bp.get("/projects")
def list_projects():
    root, rows = projects_root(), []
    for name in os.listdir(root):
        d = os.path.join(root, name)
        if not os.path.isfile(os.path.join(d, "brief.json")):
            continue
        updated = int(os.path.getmtime(os.path.join(d, "brief.json")))
        try:
            brief = _rd(d, "brief.json")
            script, shots = _rd(d, "script.json") or {}, _rd(d, "shots.json") or {}
            last = pfmt.get_step_status(d, "render")
        except pfmt.ProjectFileError:     # one hand-edited file with a typo must not hide every other project
            rows.append({"id": name, "title": f"{name.replace('_', ' ')} (a file in it cannot be read)", "lines": 0,
                         "shots": 0, "has_video": False, "updated": updated, "broken": True})
            continue
        first = (script.get("lines") or [{}])[0].get("text", "")
        rows.append({"id": name, "title": script.get("title") or (first or brief.get("topic") or name.replace("_", " "))[:60],
                     "lines": len(script.get("lines", [])), "shots": len(shots.get("shots", [])),
                     "has_video": bool(last.get("out") and os.path.exists(last["out"])), "updated": updated})
    rows.sort(key=lambda r: -r["updated"])
    return jsonify({"projects": rows})


@bp.post("/projects")
def create_project():
    data = request.get_json() or {}
    base = _slug(data.get("name") or (data.get("topic") or data.get("script") or "")[:40] or "video")
    pid, n = base, 1
    while os.path.exists(os.path.join(projects_root(), pid)):
        n += 1
        pid = f"{base}-{n}"
    fields = {k: data[k] for k in ("topic", "script", "language", "style", "minutes", "notes", "use_ai", "mode", "platform") if k in data}
    if data.get("size"):
        fields["size"] = tuple(int(x) for x in data["size"])
    d = _dir(pid, must_exist=False)
    try:
        pfmt.init_project(d, **fields)
    except ValueError:
        shutil.rmtree(d, ignore_errors=True)
        raise
    if fields.get("script"):                      # their own script needs no AI: split it into lines right away
        pipeline.run_step(d, "script")
    return jsonify(view(d)), 201


@bp.get("/projects/<pid>")
def get_project(pid):
    return jsonify(view(_dir(pid)))


@bp.delete("/projects/<pid>")
def delete_project(pid):
    shutil.rmtree(_dir(pid))
    return jsonify({"deleted": pid})


@bp.put("/projects/<pid>/brief")
def put_brief(pid):
    d, data = _dir(pid), request.get_json() or {}
    brief = _rd(d, "brief.json")
    for k in BRIEF_FIELDS:
        if k in data:
            brief[k] = data[k]
    brief["minutes"] = float(brief.get("minutes", 1.0))
    if not 0.2 <= brief["minutes"] <= 30:
        raise ValueError("Length must be between 0.2 and 30 minutes.")
    if not (str(brief.get("topic", "")).strip() or str(brief.get("script", "")).strip()):
        raise ValueError("Give a topic or your own script.")
    if brief.get("mode") not in ("step", "auto"):
        brief["mode"] = "step"
    if "mouth" in brief and brief["mouth"] not in ("audio", "still"):
        raise ValueError("Mouth must be 'audio' (follows the voice) or 'still'.")
    if "faces" in brief and brief["faces"] not in ("natural", "expressive"):
        raise ValueError("Faces must be 'natural' (the faces the characters always had) or 'expressive'.")
    if "loudness" in brief and not isinstance(brief["loudness"], bool):
        raise ValueError("Even loudness must be on (true) or off (false).")
    if "set_lock" in brief and not isinstance(brief["set_lock"], bool):
        raise ValueError("Keeping the furniture the same must be on (true) or off (false).")
    if "sfx" in brief and not isinstance(brief["sfx"], bool):
        raise ValueError("Sound effects must be on (true) or off (false).")
    if "sfx_vol" in brief and (isinstance(brief["sfx_vol"], bool) or not isinstance(brief["sfx_vol"], (int, float))
                               or not 0 <= brief["sfx_vol"] <= 1):
        raise ValueError("Sound effect volume must be a number from 0 to 1.")
    pipeline._write(d, "brief.json", brief)
    return jsonify(view(d))


@bp.put("/projects/<pid>/script")
def put_script(pid):
    """Save the edited script. Shots follow along: unchanged lines keep their shot settings, new lines inherit the nearest shot."""
    d, data = _dir(pid), request.get_json() or {}
    cur = _rd(d, "script.json") or {}
    rows = [r for r in (data.get("lines") or []) if isinstance(r, dict) and str(r.get("text") or "").strip()]
    repairs = []
    script = schemas.normalize_script({
        "lines": rows, "language": cur.get("language", ""),
        "title": data.get("title", cur.get("title", "")), "subtitle": data.get("subtitle", cur.get("subtitle", "")),
        "description": data.get("description", cur.get("description", "")), "hashtags": data.get("hashtags", cur.get("hashtags", []))},
        repairs)
    pipeline._write(d, "script.json", script)
    shots_doc = _rd(d, "shots.json")
    if shots_doc:
        remap = {}
        for new_id, r in enumerate(rows, 1):
            try:
                remap[int(r["prev_id"])] = new_id
            except (KeyError, TypeError, ValueError):
                pass
        moved = []
        for sh in shots_doc["shots"]:
            ids = [remap[x] for x in sh["line_ids"] if x in remap]
            if ids:
                moved.append(dict(sh, line_ids=ids))
        analysis = _rd(d, "analysis.json") or {}
        out = schemas.normalize_shots({"shots": moved, "cast": analysis.get("cast"), "mood": analysis.get("mood")}, script, repairs)
        pipeline._write(d, "analysis.json", dict(out["analysis"], source="edited"))
        pipeline._write(d, "shots.json", dict(out["shots"], source="edited"))
        try:   # the shots now match the new script, so they are not stale
            h = pipeline._inputs(d, "shots")[1]
            pfmt.mark_step_done(d, "shots", h, "edited")
            pfmt.mark_step_done(d, "analysis", h, "edited")
        except RuntimeError:
            pass
        _refresh_review(d)
    return jsonify(dict(view(d), repairs=repairs))


@bp.put("/projects/<pid>/shots")
def put_shots(pid):
    d, data = _dir(pid), request.get_json() or {}
    script = _rd(d, "script.json")
    if not script:
        raise ValueError("There is no script yet.")
    analysis, repairs = _rd(d, "analysis.json") or {}, []
    out = schemas.normalize_shots({"shots": data.get("shots"), "cast": analysis.get("cast"), "mood": analysis.get("mood")}, script, repairs)
    pipeline._write(d, "analysis.json", dict(out["analysis"], source="edited"))
    pipeline._write(d, "shots.json", dict(out["shots"], source="edited"))
    _refresh_review(d)
    return jsonify(dict(view(d), repairs=repairs))


@bp.post("/projects/<pid>/run")
def run_step(pid):
    d, data = _dir(pid), request.get_json() or {}
    step = data.get("step")
    try:
        result = pipeline.run_step(d, step, cfg=_host.load_cfg(), force=bool(data.get("force")))
    except RuntimeError as e:           # e.g. no AI key for a topic-only brief
        return jsonify({"error": str(e)}), 400
    if step in ("script", "shots"):
        _refresh_review(d)
    return jsonify({"result": result, "project": view(d)})


# ------------------------------------------------------------------ pictures of shots
def _png(img, fmt="PNG", **kw):
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kw)
    mime = "jpeg" if fmt == "JPEG" else "png"
    return f"data:image/{mime};base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _shot_pictures(script, shots, size, captions, only=None, fmt="JPEG", room=None):
    """`room` = the props of each shot id when the set lock is on (see _room_props); the pictures then match the video."""
    from core import engine
    R = engine.make_renderer(size[0], size[1], "", "", captions, {"look": "storybook"})
    order, by_id, out = list(vocab.CAST), {ln["id"]: ln for ln in script["lines"]}, {}
    for sh in shots:
        if only and sh["id"] not in only:
            continue
        if hasattr(R, "focus"):
            R.focus = [None] * len(R.focus)       # every picture starts from rest, not from the previous shot's movement
        text = by_id[sh["line_ids"][0]]["text"] if captions else ""
        cast_present = sh.get("cast_present") or []
        custom_cast = (() if sh.get("cast") == [] and not cast_present else
                       tuple(cast_present) if any(cid not in ("chacha", "gulu", "khala") for cid in cast_present) else None)
        props = room.get(sh["id"], sh.get("props")) if room else sh.get("props")
        img = R.frame(40, props_plan.first_moment(props, 1.3), .7, sh.get("talk") is not False, vocab.to_engine_theme(sh["time"], sh["weather"]), text,
                      engine.POSES.get(vocab.to_engine_pose(sh["emotion"]), "n"), 0, order.index(sh["speaker"]),
                      (sh["location"], sh["time"], sh["weather"]), tuple(props or ()), custom_cast)
        out[sh["id"]] = _png(img, fmt, **({"quality": 82} if fmt == "JPEG" else {}))
    return out


def _room_props(d, shots):
    """{shot id: props} with the room's furniture kept in place, or None when the brief's set lock is off."""
    if not pipeline.project_set_lock(d):
        return None
    return {sh["id"]: props for sh, props in zip(shots, set_dressing.locked_slots(shots))}


@bp.post("/projects/<pid>/thumbs")
def thumbs(pid):
    d = _dir(pid)
    script, shots = _rd(d, "script.json"), _rd(d, "shots.json")
    if not (script and shots):
        return jsonify({"thumbs": {}})
    art = prop_art.fingerprint([p for s in shots["shots"] for p in props_plan.ids(s.get("props"))])    # a redrawn prop changes the pictures
    room = _room_props(d, shots["shots"])
    key = (pid, pipeline._hash(script["lines"], shots["shots"], art, room))
    if key not in _THUMBS:
        if len(_THUMBS) > 24:
            _THUMBS.clear()
        _THUMBS[key] = _shot_pictures(script, shots["shots"], THUMB_SIZE, False, room=room)
    return jsonify({"thumbs": _THUMBS[key]})


@bp.post("/projects/<pid>/preview")
def preview_shot(pid):
    d, data = _dir(pid), request.get_json() or {}
    script, shots = _rd(d, "script.json"), _rd(d, "shots.json")
    if not (script and shots):
        raise ValueError("Plan the scenes first.")
    sid = data.get("shot")
    if not any(s["id"] == sid for s in shots["shots"]):
        raise LookupError(f"Shot '{sid}' was not found")
    # preview a shot as the editor currently shows it (unsaved changes included), falling back to the saved one
    shot = dict(next(s for s in shots["shots"] if s["id"] == sid))
    for k in ("time", "weather", "emotion", "location"):
        if isinstance(data.get(k), str):
            shot[k] = data[k]
    for k, allowed in (("time", vocab.TIMES), ("weather", vocab.WEATHERS), ("emotion", vocab.EMOTIONS)):
        if shot[k] not in allowed:
            raise ValueError(f"Unknown {k} '{shot[k]}'")
    room = _room_props(d, [shot if s["id"] == sid else s for s in shots["shots"]])      # the lock needs the shots before it
    pics = _shot_pictures(script, [shot], (360, 640), bool(data.get("captions", True)), fmt="PNG", room=room)
    thumb = _shot_pictures(script, [shot], THUMB_SIZE, False, room=room)
    return jsonify({"image": pics[sid], "thumb": thumb[sid]})


# ------------------------------------------------------------------ VoiceCaster: cast sheet check and line delivery
@bp.get("/projects/<pid>/voice-cast")
def voice_cast(pid):
    """Cast sheet problems (no voice, wrong gender, shared voice, Urdu on a model without Urdu) and, for ?delivery=light|full,
    the voice settings each line would get. Free: it never speaks anything. Voice names need the saved ElevenLabs key."""
    d = _dir(pid)
    script, shots = _rd(d, "script.json"), _rd(d, "shots.json")
    if not script:
        raise ValueError("Write the script before checking the cast.")
    cfg = _host.load_cfg()
    ecfg = _host._eleven_cfg(cfg)
    voices = None
    if (ecfg.get("api_key") or "").strip():
        try:
            voices = tts_eleven.list_voices(ecfg)
        except Exception:
            voices = None                 # offline or key rejected: the report still works, without gender checks
    profiles = load_profiles()
    out = voice_caster.cast_report(script, profiles, voices, tts_eleven.resolve_model(ecfg))
    out["voices_checked"] = voices is not None
    strength = voice_caster.strength_of(request.args.get("delivery"))
    if strength > 0 and shots:
        out["delivery"] = voice_caster.plan_delivery(script, shots, profiles, strength)
    return jsonify(out)


# ------------------------------------------------------------------ AssetPlanner: what the plan still needs, and how to get it
def _can_build():
    from core import ai
    from core.agents import llm
    cfg = _host.load_cfg()
    return bool(ai.split_keys(cfg.get("gemini_api_key")) or llm.ai_available(cfg))


@bp.get("/projects/<pid>/asset-plan")
def asset_plan_get(pid):
    return jsonify(pipeline.asset_plan(_dir(pid), can_build=_can_build()))


@bp.post("/projects/<pid>/asset-plan/wanted")
def asset_plan_want(pid):
    d, data = _dir(pid), request.get_json() or {}
    pipeline.add_wanted(d, data.get("name"), data.get("shots") or [])
    return jsonify(pipeline.asset_plan(d, can_build=_can_build())), 201


@bp.post("/projects/<pid>/asset-plan/apply")
def asset_plan_apply(pid):
    """Apply ONE choice the plan offered: {"asset": "hospital", "action": "use_location", "to": "drawing_room"} |
    {"asset": "want:glass showcase", "action": "use_similar", "id": "prop.shelf"} | {"asset": "prop.rickshaw", "action": "draw"} |
    {"asset": "want:glass showcase", "action": "build"}. Only what the plan offered is accepted."""
    from core.agents import asset_planner
    d, data = _dir(pid), request.get_json() or {}
    plan = pipeline.asset_plan(d, can_build=_can_build())
    entry = next((e for e in plan["assets"] if e["id"] == data.get("asset")), None)
    if entry is None:
        return jsonify({"error": "That asset is not in this project's plan."}), 404
    action = data.get("action")
    offered = next((o for o in entry["options"] if o["action"] == action and (
        action in ("draw", "build") or (action == "variant" and o.get("base") == data.get("base"))
        or (action == "use_location" and o.get("to") == data.get("to"))
        or (action == "use_similar" and o.get("id") == data.get("id")))), None)
    if offered is None:
        return jsonify({"error": "That choice is not one the plan offered."}), 400
    shots = _rd(d, "shots.json")
    note = ""
    if action == "use_location":
        pipeline.save_shots(d, asset_planner.swap_location(shots, entry["id"], offered["to"], entry["shots"]))
        note = f"{entry['label']} replaced by {offered['to']} in {len(entry['shots'])} shot(s)."
    elif action == "use_similar":
        new, added, full = asset_planner.attach_prop(shots, offered["id"], entry["shots"])
        pipeline.save_shots(d, new)
        pipeline.drop_wanted(d, entry["label"])
        note = f"{asset_planner.label(offered['id'])} added to {len(added)} shot(s)." + (f" Full shots skipped: {', '.join(full)}." if full else "")
    elif action == "variant":                               # no AI: the same prop in another colour
        from core.assets import ai_props
        try:
            spec = asset_planner.make_variant(offered["base"], offered["color"])
        except ValueError as e:
            return jsonify({"error": str(e)}), 422
        try:
            pid_new = ai_props.save_prop(LIBRARY_ROOT, spec, names=asset_planner.variant_names(entry["label"], offered["base"], offered["color"]))
        except OSError:
            return jsonify({"error": "The new prop could not be saved in the library folder (is it read-only?)."}), 500
        vocab.refresh_props()
        prop_art.save(pid_new, spec)
        new, added, full = asset_planner.attach_prop(shots, pid_new, entry["shots"])
        pipeline.save_shots(d, new)
        pipeline.drop_wanted(d, entry["label"])
        note = (f"New prop '{_label(pid_new)}' made from {asset_planner.label(offered['base'])} and added to {len(added)} shot(s)."
                + (f" Full shots skipped: {', '.join(full)}." if full else ""))
        return jsonify({"applied": note, "image": _png(ai_props.render_prop(spec, 320)), "plan": pipeline.asset_plan(d, can_build=_can_build())})
    else:                                                   # draw (a library prop without a drawing) or build (a new prop)
        prop = offered.get("id") or entry["id"]
        body = {"name": entry["label"] if action == "build" else asset_planner.label(prop), "context": str(data.get("context") or "")[:120]}
        if action == "draw":
            body["id"] = prop
        payload, code = _draw_prop(body)
        if code != 200:
            return jsonify(payload), code
        if action == "build":
            new, added, full = asset_planner.attach_prop(shots, payload["id"], entry["shots"])
            pipeline.save_shots(d, new)
            pipeline.drop_wanted(d, entry["label"])
            note = f"New prop '{payload['label']}' built, saved in the library and added to {len(added)} shot(s)."
        else:
            note = f"'{payload['label']}' now has a drawing."
        return jsonify({"applied": note, "image": payload.get("image"), "plan": pipeline.asset_plan(d, can_build=_can_build())})
    return jsonify({"applied": note, "plan": pipeline.asset_plan(d, can_build=_can_build())})


# ------------------------------------------------------------------ what a project uses, and whether it can be drawn
@bp.get("/projects/<pid>/assets")
def project_assets(pid):
    d = _dir(pid)
    shots = (_rd(d, "shots.json") or {}).get("shots", [])
    drawn, used = _drawn(), {"cast": {}, "location": {}, "prop": {}}
    for sh in shots:
        for c in sh["cast_present"]:
            used["cast"][c] = used["cast"].get(c, 0) + 1
        used["location"][sh["location"]] = used["location"].get(sh["location"], 0) + 1
        for p in props_plan.ids(sh["props"]):
            used["prop"][p] = used["prop"].get(p, 0) + 1
    rows = []
    for kind, counts in used.items():
        for i, n in sorted(counts.items(), key=lambda t: -t[1]):
            label = vocab.CAST_INFO[i].split(":")[0] if kind == "cast" else _label(i)
            rows.append({"kind": "character" if kind == "cast" else kind, "id": i, "label": label, "shots": n, "drawn": i in drawn[kind]})
    return jsonify({"assets": rows, "planned": sum(1 for r in rows if not r["drawn"]), "total": len(rows)})


# ------------------------------------------------------------------ render
def _int_range(v, lo, hi, what):
    v = int(v)
    if not lo <= v <= hi:
        raise ValueError(f"{what} must be between {lo} and {hi}")
    return v


def _run_render(job_id, d, kw):
    host = _host
    try:
        def progress(f, msg):
            with host.JOBS_LOCK:
                if job_id in host.JOBS:
                    host.JOBS[job_id].update(progress=int(f * 100), message=msg)

        res = pipeline.render(d, progress=progress, **kw)
        done = {"status": "completed", "progress": 100, "message": res["message"], "error": None, "output": res["output"],
                "cached": res["status"] == "cached"}
    except Exception as e:                       # the job table is the only place the UI can read a failure from
        done = {"status": "failed", "progress": 0, "message": "", "error": str(e), "output": None}
        if isinstance(e, tts_eleven.VoiceBatchStopped):   # which lines are finished and saved, so the screen can say so
            done.update(done_lines=e.done, stopped_at_line=e.line, total_lines=e.total)
    with host.JOBS_LOCK:
        host.JOBS[job_id] = done
        host._prune_jobs()

# ------------------------------------------------------------------ voices of a project: which voice speaks which role
MAX_ROLES = 30


def _voice_cfg(d):
    """voices.json as the keys the voice engine reads (see core.voice_lines.pick_voice)."""
    v = _rd(d, "voices.json") or {}
    out = {"role_voices": {voice_lines.norm_role(k): str(x) for k, x in (v.get("voices") or {}).items() if x},
           "narrator_voice": str(v.get("narrator") or ""), "line_gap": voice_lines.clean_gap(v.get("gap"))}
    if v.get("model"):
        out["model"] = str(v["model"])
    return out


def _clean_voices(data):
    voices = {}
    for role, vid in (data.get("voices") or {}).items():
        role = re.sub(r"\s+", " ", str(role or "")).strip()
        if not role or len(role) > 40 or not voice_lines.norm_role(role):
            raise ValueError(f"Invalid role name: {role[:40]!r}")
        if vid:
            voices[role] = tts_eleven.check_voice_id(vid)
    if len(voices) > MAX_ROLES:
        raise ValueError(f"At most {MAX_ROLES} roles.")
    narrator = str(data.get("narrator") or "").strip()
    model = str(data.get("model") or "").strip()
    if model and not tts_eleven.MODEL_RE.fullmatch(model):
        raise ValueError("Invalid model id.")
    out = {"voices": voices, "narrator": tts_eleven.check_voice_id(narrator) if narrator else "",
           "gap": voice_lines.clean_gap(data.get("gap")), "model": model}
    refs = {}                                  # which saved library voice each role came from (local ids, never a key)
    for role, lid in (data.get("refs") or {}).items():
        if lid and re.fullmatch(r"vl-[0-9a-f]{8}", str(lid)) and role in voices:
            refs[role] = str(lid)
    if refs:
        out["refs"] = refs
    if re.fullmatch(r"vl-[0-9a-f]{8}", str(data.get("narrator_ref") or "")) and narrator:
        out["narrator_ref"] = data["narrator_ref"]
    return out


@bp.get("/projects/<pid>/voices")
def voices_get(pid):
    d = _dir(pid)
    doc = _rd(d, "voices.json") or {"voices": {}, "narrator": "", "gap": voice_lines.DEFAULT_GAP, "model": ""}
    problems = voice_library.project_problems(doc, voice_library.load())     # a library voice that was deleted since
    return jsonify(dict(doc, problems=problems) if problems else doc)


@bp.put("/projects/<pid>/voices")
def voices_put(pid):
    """Save the voice map: {voices: {role: voice_id}, narrator, gap, model}. Only ids, never an API key."""
    d = _dir(pid)
    saved = _clean_voices(request.get_json() or {})
    before = pipeline.voice_roles(d)
    pipeline._write(d, "voices.json", saved)
    return jsonify(dict(saved, roles_changed=before != pipeline.voice_roles(d)))   # True: run the script step again


# ------------------------------------------------------------------ Voice Library: the person's own saved voices
NARRATOR = "Narrator"


def _lib_view(doc):
    return {"voices": doc["voices"], "default_narrator": doc["default_narrator"], "count": len(doc["voices"])}


@bp.get("/voice-library")
def vl_list():
    return jsonify(_lib_view(voice_library.load()))


@bp.post("/voice-library/lookup")
def vl_lookup():
    """Ask ElevenLabs for the details of a Voice ID and return them as form fields. A failed lookup is not an error
    for the person: they can still save the voice by typing its name and gender."""
    vid = tts_eleven.check_voice_id((request.get_json() or {}).get("voice_id"))     # a bad id never reaches the network
    twin = voice_library.find(voice_library.load(), vid)
    base = {"prefill": {"voice_id": vid}, "already_saved": twin["name"] if twin else ""}
    hand = " You can still save the voice: type its name and gender yourself."
    cfg = _host._eleven_cfg(_host.load_cfg())
    if not (cfg.get("api_key") or "").strip():
        return jsonify(dict(base, ok=False, error="No ElevenLabs API key is saved, so the voice details cannot be read." + hand))
    try:
        info = tts_eleven.get_voice(cfg, vid)
    except tts_eleven.ElevenError as e:
        return jsonify(dict(base, ok=False, error=str(e) + hand))
    except Exception:
        return jsonify(dict(base, ok=False, error="The voice details could not be read." + hand))
    return jsonify(dict(base, ok=True, prefill=voice_library.prefill_from_api(info)))


@bp.post("/voice-library")
def vl_add():
    entry = voice_library.add(request.get_json() or {})
    return jsonify(dict(_lib_view(voice_library.load()), voice=entry)), 201


@bp.put("/voice-library/<lid>")
def vl_update(lid):
    entry = voice_library.update(lid, request.get_json() or {})
    return jsonify(dict(_lib_view(voice_library.load()), voice=entry))


@bp.delete("/voice-library/<lid>")
def vl_delete(lid):
    """A voice that saved projects use is only deleted after the person confirms (?confirm=1 or {"confirm": true})."""
    entry = voice_library.find(voice_library.load(), lid)
    if not entry:
        raise LookupError("That voice is not in your library.")
    users = voice_library.used_by(projects_root(), entry)
    # confirmed by ?confirm=1 (the screen) or {"confirm": true} in the body: a DELETE body does not always arrive (see electron/main.js)
    confirmed = request.args.get("confirm") in ("1", "true") or bool((request.get_json(silent=True) or {}).get("confirm"))
    if users and not confirmed:
        return jsonify({"error": f"'{entry['name']}' is used by {len(users)} saved project(s). Delete it anyway?",
                        "needs_confirm": True, "used_by": users}), 409
    voice_library.delete(lid)
    return jsonify(dict(_lib_view(voice_library.load()), deleted=entry["id"], used_by=users))


@bp.post("/voice-library/sample")
def vl_sample():
    """Play sample: one short line in that voice. Without {"confirm": true} nothing is spent: the answer says how many
    characters it would cost (0 when the same line was made before). The clip is cached by (voice, model, text)."""
    data = request.get_json() or {}
    entry = voice_library.find(voice_library.load(), data.get("id") or data.get("voice_id"))
    vid = entry["voice_id"] if entry else tts_eleven.check_voice_id(data.get("voice_id"))
    text = re.sub(r"\s+", " ", str(data.get("text") or voice_library.SAMPLE_TEXT)).strip()
    if not 5 <= len(text) <= 120:
        raise ValueError("The sample text must be 5 to 120 characters.")
    cfg = _host._eleven_cfg(_host.load_cfg())
    if not (cfg.get("api_key") or "").strip():
        raise ValueError("No ElevenLabs API key. Add one in Settings to hear a sample.")
    model = str(data.get("model") or cfg.get("model") or "").strip() or tts_eleven.resolve_model(cfg)
    status = tts_eleven.cache_status(cfg, [(vid, text, model)])
    if not data.get("confirm"):
        return jsonify({"needs_confirm": True, "characters": len(text), "new_characters": status["new_characters"],
                        "cached": status["new_characters"] == 0, "text": text})
    path, cached = tts_eleven.synth_cached(cfg, vid, text, model)
    return jsonify({"ok": True, "path": path, "cached": cached, "characters": len(text), "notes": tts_eleven.pop_notes()})


def _project_roles(d, asked=None):
    """Roles to cast: the ones the screen sent, else the roles of the voice map and the script, and the narrator."""
    names = list(asked) if isinstance(asked, list) else (
        list(((_rd(d, "voices.json") or {}).get("voices") or {}).keys()) +
        [str(ln.get("role")) for ln in (_rd(d, "script.json") or {}).get("lines") or [] if ln.get("role")] + [NARRATOR])
    roles = []
    for r in names:
        r = re.sub(r"\s+", " ", str(r or "")).strip()
        if not r or len(r) > 40 or not voice_lines.norm_role(r):
            raise ValueError(f"Invalid role name: {r[:40]!r}")
        if all(voice_lines.norm_role(r) != voice_lines.norm_role(x) for x in roles):
            roles.append(NARRATOR if voice_lines.norm_role(r) == "narrator" else r)
    if len(roles) > MAX_ROLES:
        raise ValueError(f"At most {MAX_ROLES} roles.")
    return roles


@bp.post("/projects/<pid>/voices/cast")
def voices_cast(pid):
    """Cast the project's roles from the Voice Library: {roles?, overrides?: {role: library id}, apply?}. Never uses a stock
    voice: a role nothing fits is reported as needs_voice. With apply, the choices are saved in the project (ids only)."""
    d, data = _dir(pid), request.get_json() or {}
    lib = voice_library.load()
    if not lib["voices"]:
        raise ValueError("Your Voice Library is empty. Add a voice first (Voices > Add by Voice ID).")
    roles = _project_roles(d, data.get("roles"))
    chars = load_profiles()
    over = {r: str(v) for r, v in (data.get("overrides") or {}).items() if r in roles and v}
    rows = voice_casting.suggest_from_library([voice_library.profile_for_role(r, chars) for r in roles], lib["voices"],
                                              lib["default_narrator"], over)
    warnings = [f"{r['role']} shares a voice: your library has no other fitting voice." for r in rows if r["status"] == "shared"]
    warnings += [f"{r['role']} needs a voice: pick one or add a voice to your library." for r in rows if r["status"] == "needs_voice"]
    out = {"assignments": rows, "warnings": warnings, "needs_voice": [r["role"] for r in rows if r["status"] == "needs_voice"]}
    if data.get("apply"):
        cur = _rd(d, "voices.json") or {}
        have = {r["role"]: r for r in rows if r["voice_id"]}
        keep = {k: v for k, v in (cur.get("voices") or {}).items() if k not in have and k not in roles}
        saved = _clean_voices({
            "voices": dict(keep, **{r: x["voice_id"] for r, x in have.items() if r != NARRATOR}),
            "refs": {r: x["local_id"] for r, x in have.items() if r != NARRATOR},
            "narrator": (have.get(NARRATOR) or {}).get("voice_id") or cur.get("narrator") or "",
            "narrator_ref": (have.get(NARRATOR) or {}).get("local_id") or cur.get("narrator_ref") or "",
            "gap": cur.get("gap", voice_lines.DEFAULT_GAP), "model": cur.get("model") or ""})
        before = pipeline.voice_roles(d)
        pipeline._write(d, "voices.json", saved)
        out.update(saved=saved, roles_changed=before != pipeline.voice_roles(d))
    return jsonify(out)


def _speaker_routes(data):
    """{character id: {voice_id, model, settings}}: saved character profiles, overridden by what the screen sends
    (it only ever changes voice and model; the profile's stability / style / speed always apply)."""
    routes = {p["id"]: voice_route(p) for p in load_profiles() if p["voice_id"]}
    sent = data.get("speaker_voices") if isinstance(data.get("speaker_voices"), dict) else {}
    for sid, route in sent.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(sid)) or not isinstance(route, dict):
            continue
        vid = str(route.get("voice_id") or "").strip()
        if not vid:
            continue
        try:
            vid = tts_eleven.check_voice_id(vid)
        except Exception:
            continue
        routes[str(sid)] = {"voice_id": vid, "model": str(route.get("model") or "").strip(),
                            "settings": (routes.get(str(sid)) or {}).get("settings", {})}
    return routes


@bp.post("/projects/<pid>/voice-estimate")
def voice_estimate(pid):
    d, data = _dir(pid), request.get_json() or {}
    script = _rd(d, "script.json")
    if not script:
        raise ValueError("Write the script before estimating voice usage.")
    routes = _speaker_routes(data)
    voice = str(data.get("voice") or "")
    global_voice = voice.split(":", 1)[1] if voice.startswith("eleven:") else ""
    global_voice = "" if global_voice == "auto" else global_voice
    cfg = _host._eleven_cfg(_host.load_cfg())
    lines, characters, unassigned = [], {}, []
    strength = voice_caster.strength_of(data.get("delivery"))
    delivery = {e["line_id"]: e["settings"] for e in voice_caster.plan_delivery(
        script, _rd(d, "shots.json") or {"shots": []}, load_profiles(), strength)} if strength > 0 else {}
    vcfg = _voice_cfg(d)
    if vcfg.get("model"):
        cfg = dict(cfg, model=vcfg["model"])
    pauses = 0
    for line in script.get("lines") or []:
        text, pause = voice_lines.clean_line(str(line.get("text") or "").strip())
        if not text:
            continue
        pauses += 1 if pause else 0
        speaker = str(line.get("speaker") or "")
        route = dict(voice_lines.pick_voice({"role": line.get("role"), "speaker_id": speaker}, vcfg, routes, global_voice))
        if line.get("id") in delivery:
            route["settings"] = delivery[line["id"]]
        vid = str(route.get("voice_id") or "").strip()
        model = str(route.get("model") or cfg.get("model") or "").strip()
        if vid:
            lines.append((vid, text, model, route.get("settings") or None))
        elif speaker not in unassigned:
            unassigned.append(speaker)     # will be cast automatically (by gender) when rendering
        characters[speaker] = characters.get(speaker, 0) + len(text)
    estimate = tts_eleven.cache_status(cfg, lines)
    # Flash / Turbo models cost about half a credit per character, the others one; plans differ, so this is a guide
    rate = 0.5 if any(w in str(cfg.get("model") or "").lower() for w in ("flash", "turbo")) else 1.0
    unassigned_chars = sum(characters[sp] for sp in unassigned)
    needed = int(round((estimate["new_characters"] + unassigned_chars) * rate))
    estimate.update({
        "total_characters": sum(characters.values()),
        "lines": len(script.get("lines") or []),
        "lines_with_longer_pause": pauses,
        "gap_seconds": vcfg["line_gap"],
        "character_characters": characters,
        "unassigned_speakers": unassigned,
        "credit_rate": rate,
        "estimated_credits": needed,
        "note": "Estimate: about 1 credit per character (about 0.5 for Flash/Turbo models). Your plan decides the exact rate.",
    })
    try:                                   # compare with what the keys really have left (skipped if it cannot be read)
        rows = [r for r in tts_eleven.subscriptions(cfg) if r.get("ok") and r.get("limit")]
        if rows:
            estimate["credits_left"] = sum(r["remaining"] for r in rows)
            estimate["enough_credits"] = estimate["credits_left"] >= needed
    except Exception:
        pass
    return jsonify(estimate)


def _voice_setup(d, data, voice, natural):
    """The ElevenLabs side of a render or of the line times, for voice "eleven:auto" (cast every character by itself) or
    "eleven:<voice id>": checks the key, casts characters that have no voice, and returns ("eleven:<fallback id>", tts settings).
    natural=True: the video follows the audio (no speeding up to fit a length)."""
    cfg = _host.load_cfg()
    if not (cfg.get("eleven_api_key") or "").strip():
        raise ValueError("No ElevenLabs API key. Add one in Settings or choose another voice.")
    ecfg = _host._eleven_cfg(cfg)
    vcfg = _voice_cfg(d)                  # the project's voice map: role -> voice, narrator, gap
    ecfg.update(vcfg)
    ecfg["natural_timing"] = natural
    script = _rd(d, "script.json") or {}
    speakers = list(dict.fromkeys(str(ln.get("speaker") or "") for ln in script.get("lines") or [] if ln.get("text")))
    spoken = [{"role": ln.get("role"), "speaker_id": str(ln.get("speaker") or "")} for ln in script.get("lines") or [] if ln.get("text")]
    routes = _speaker_routes(data)
    fallback = voice.split(":", 1)[1]
    fallback = "" if fallback == "auto" else tts_eleven.check_voice_id(fallback)
    missing = voice_lines.uncovered(spoken, vcfg, routes, fallback)
    if missing and not fallback:
        # Nobody picked a voice for these characters: choose by gender / storyteller and remember it, so the
        # same character keeps the same voice (and the cached audio stays valid) in every later render.
        # With a Voice Library the choice is made among the person's own voices only (never a stock voice).
        try:
            _host.auto_cast(missing, cfg=ecfg)
        except Exception as e:
            raise ValueError("These characters have no voice yet: " + ", ".join(missing) +
                             ". Assign one in Audio > Character voices. (" + str(e) + ")")
        routes = _speaker_routes(data)
        missing = voice_lines.uncovered(spoken, vcfg, routes, fallback)
        if missing:
            raise ValueError("No voice could be chosen for: " + ", ".join(missing) + ".")
    if not fallback:
        fallback = (routes[speakers[0]]["voice_id"] if speakers and speakers[0] in routes else
                    vcfg["narrator_voice"] or next(iter(vcfg["role_voices"].values()), "") or
                    next(iter(routes.values()), {}).get("voice_id", ""))
        if not fallback:
            raise ValueError("No voice is set. Give every role a voice, or choose one voice for the whole video.")
    ecfg["speaker_voices"] = routes
    strength = voice_caster.strength_of(data.get("delivery"))
    if strength > 0:                       # opt-in: the feeling of each shot shapes how its line is spoken
        shots_doc = _rd(d, "shots.json") or {}
        ecfg["line_settings"] = [e["settings"] for e in voice_caster.plan_delivery(script, shots_doc, load_profiles(), strength)]
    return "eleven:" + fallback, ecfg


# ------------------------------------------------------------------ exact line times and the one-click design (Director v2)
def _spoken_scenes(script):
    """What voice_lines.pick_voice reads for each line that has words, in order (the lines of the voice batch)."""
    return [{"text": ln["text"], "role": ln.get("role"), "speaker_id": str(ln.get("speaker") or "")}
            for ln in script.get("lines") or [] if str(ln.get("text") or "").strip()]


def _make_timing(d, data, progress=None):
    """timing.json for the project: from the voices ("voice": "eleven:auto" | "eleven:<id>": each line is made once and cached, so
    the render afterwards costs nothing) or an estimate from the text ("estimate", the default)."""
    script = _rd(d, "script.json")
    if not script:
        raise ValueError("Write the script first.")
    voice = str(data.get("voice") or "estimate")
    if not re.fullmatch(r"[\w:.\-]{1,80}", voice):
        raise ValueError("Invalid voice")
    if not voice.startswith("eleven:"):
        return voice_timing.estimate(script, float(data["duration"]) if data.get("duration") else None)
    voice, ecfg = _voice_setup(d, data, voice, natural=True)
    return voice_timing.from_voices(script, _spoken_scenes(script), ecfg, voice.split(":", 1)[1], progress)


def _stopped(e):
    """A voice batch that stopped (quota, rate limit): which lines are finished, so the screen can say so."""
    return jsonify({"error": str(e), "stopped_at_line": e.line, "finished_lines": e.done}), (429 if e.status_code == 429 else 502)


def _start_job(work):
    """Run work(progress) in the background and return the job id; the screen polls GET /status/<id> (as for a render). The
    finished job carries `result`; a failure carries `error` (and, for a stopped voice batch, done_lines / stopped_at_line)."""
    host = _host
    job_id = str(uuid.uuid4())
    with host.JOBS_LOCK:
        host.JOBS[job_id] = {"status": "processing", "progress": 0, "message": "Starting...", "error": None, "output": None}

    def progress(f, msg):
        with host.JOBS_LOCK:
            if job_id in host.JOBS:
                host.JOBS[job_id].update(progress=int(max(0.0, min(1.0, f)) * 100), message=msg)

    def run():
        try:
            done = {"status": "completed", "progress": 100, "message": "Done", "error": None, "output": None, "result": work(progress)}
        except Exception as e:
            done = {"status": "failed", "progress": 0, "message": "", "error": str(e), "output": None}
            if isinstance(e, tts_eleven.VoiceBatchStopped):
                done.update(done_lines=e.done, stopped_at_line=e.line, total_lines=e.total)
        with host.JOBS_LOCK:
            host.JOBS[job_id] = done
            host._prune_jobs()
    threading.Thread(target=run, daemon=True).start()
    return job_id


@bp.post("/projects/<pid>/timing")
def timing_make(pid):
    """Body {"voice": ..., "async": true?}. With async the answer is {"job_id"} and the finished job's `result` is the timing."""
    d, data = _dir(pid), request.get_json() or {}
    if data.get("async"):
        return jsonify({"job_id": _start_job(lambda progress: pipeline.save_timing(d, _make_timing(d, data, progress)))})
    try:
        doc = _make_timing(d, data)
    except tts_eleven.VoiceBatchStopped as e:
        return _stopped(e)
    return jsonify(pipeline.save_timing(d, doc))


@bp.get("/projects/<pid>/timing")
def timing_get(pid):
    d = _dir(pid)
    script = _rd(d, "script.json")
    return jsonify((script and pipeline.timing_for(d, script)) or {"source": "none", "lines": []})


def _design(d, data, progress=None):
    """voices -> exact times -> Director v2 -> review. progress(f, message) is optional."""
    note = progress or (lambda f, m: None)
    cfg = _host.load_cfg()
    pipeline.run_step(d, "script", cfg)
    timing = _make_timing(d, data, (lambda f, m: note(f * .6, m)) if progress else None)
    note(.62, "The AI is designing every shot...")
    out = pipeline.design(d, cfg, timing=timing)
    note(.97, "Checking the plan...")
    vocab.refresh_props()
    return dict(out, project=view(d))


@bp.post("/projects/<pid>/design")
def design(pid):
    """Voices -> exact line times -> every shot designed by the AI director -> review, in one call. Body: {"voice": "estimate" |
    "eleven:auto" | "eleven:<id>", "async": true?}. Without an AI the simple planner makes the shots and the answer says so
    (used_ai_director). With async the answer is {"job_id"} and the finished job's `result` is this answer."""
    d, data = _dir(pid), request.get_json() or {}
    if data.get("async"):
        return jsonify({"job_id": _start_job(lambda progress: _design(d, data, progress))})
    try:
        return jsonify(_design(d, data))
    except tts_eleven.VoiceBatchStopped as e:
        return _stopped(e)


@bp.post("/projects/<pid>/render")
def render(pid):
    d, data = _dir(pid), request.get_json() or {}
    if not (_rd(d, "script.json") and _rd(d, "shots.json")):
        raise ValueError("Write the script and plan the scenes before rendering.")
    size = data.get("size") or [720, 1280]
    voice = str(data.get("voice") or "silent")
    if not re.fullmatch(r"[\w:.\-]{1,80}", voice):
        raise ValueError("Invalid voice")
    look = data.get("look") or "storybook"
    if look not in RENDER_LOOKS:
        raise ValueError("Unknown look")
    music = data.get("music") or None
    if music and not os.path.isfile(music):
        raise ValueError("The background music file was not found.")
    kw = dict(voice=voice, size=(_int_range(size[0], 144, 4096, "Width"), _int_range(size[1], 144, 4096, "Height")),
              fps=_int_range(data.get("fps", 30), 8, 60, "Frame rate"), look=look, captions=bool(data.get("captions", True)),
              music=music, music_vol=min(1.0, max(0.0, float(data.get("music_vol", .15)))),
              cap_scale=min(2.0, max(.5, float(data.get("cap_scale", 1.0)))), force=bool(data.get("force")))
    if data.get("duration"):
        kw["duration"] = float(data["duration"])
    # A voice the person chose is respected: silent / offline stay as they are and never spend ElevenLabs
    # credits. Only an ElevenLabs voice ("eleven:<id>", or "eleven:auto" = cast every character by itself) does.
    if voice.startswith("eleven:"):
        kw["voice"], kw["tts_cfg"] = _voice_setup(d, data, voice, natural=not data.get("duration"))   # the video follows the audio unless a length was asked for
    job_id = str(uuid.uuid4())
    with _host.JOBS_LOCK:
        _host.JOBS[job_id] = {"status": "processing", "progress": 0, "message": "Starting...", "error": None, "output": None}
    threading.Thread(target=_run_render, args=(job_id, d, kw), daemon=True).start()
    return jsonify({"job_id": job_id, "status": "processing"})
