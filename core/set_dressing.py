"""Set dressing: a room keeps its furniture from one shot to the next (the brief's `set_lock`, off by default).

The director writes the props of every shot on its own, so the fridge is there in one shot and gone in the next, and the
table jumps because the other props around it changed. With the lock on, the plain (back row) props of a shot are kept
in the shots that follow it in the same place, until the location changes. Objects (signs, things that move) belong to
one shot only and are never carried.
"""
from core import props_plan
from core.agents import vocab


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
