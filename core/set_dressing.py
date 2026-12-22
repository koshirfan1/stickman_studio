"""Set dressing: a room keeps its furniture from one shot to the next (the brief's `set_lock`, off by default).

The director writes the props of every shot on its own, so the fridge is there in one shot and gone in the next, and the
table jumps because the other props around it changed. With the lock on, the plain (back row) props of a shot are kept
in the shots that follow it in the same place, until the location changes, and each one stays where it first stood. Objects (signs, things that move) belong to
one shot only and are never carried.
"""
from core import props_plan
from core.agents import vocab
from core.assets import prop_art


def locked_props(shots, limit=None):
    """For each shot (same order), its props with the room's earlier plain props added. The input is not changed.

    A shot's own props always stay; the room's older props come first and are dropped (oldest first) only when the
    back row would pass `limit`. A new location starts an empty room.
    """
    limit = vocab.MAX_PROPS_PER_SHOT if limit is None else limit
    out, room, place = [], [], object()
    for sh in shots:
        own = list(sh.get("props") or [])
        if sh.get("location") != place:
            room, place = [], sh.get("location")
        mine = props_plan.plain(own)
        for p in mine:
            if p not in room:
                room.append(p)
        while len(room) > limit:                 # too many: the oldest one the shot does not name itself goes
            gone = next((p for p in room if p not in mine), None)
            if gone is None:
                break
            room.remove(gone)
        out.append([p for p in room if p not in mine] + own)
    return out


def locked_slots(shots):
    """locked_props() with a fixed place for every back-row prop: plain ids come out as {"id": ..., "slot": n}.

    A prop takes a slot the first time it is seen in a room and has it until the location changes. When the room is full,
    a newcomer takes the slot of the prop that left. A prop with no drawing takes no slot. Objects are not touched.
    """
    from core.storybook import PROP_SLOTS
    out, used, seen, place = [], {}, {}, object()      # used: id -> slot now; seen: id -> the slot it last had here
    for sh, props in zip(shots, locked_props(shots)):
        if sh.get("location") != place:
            used, seen, place = {}, {}, sh.get("location")
        here = [p for p in dict.fromkeys(props_plan.plain(props)) if prop_art.has_art(p)][:len(PROP_SLOTS)]
        used = {p: k for p, k in used.items() if p in here}
        new = sorted((p for p in here if p not in used), key=lambda p: prop_art.SIZES.index(prop_art.size_of(p)))
        for p in new:
            free = [k for k in range(len(PROP_SLOTS)) if k not in used.values()]
            used[p] = seen[p] = seen[p] if seen.get(p) in free else free[0]
        pinned = sorted(({"id": p, "slot": used[p]} for p in here), key=lambda e: e["slot"])
        out.append(pinned + props_plan.objects(props))
    return out
