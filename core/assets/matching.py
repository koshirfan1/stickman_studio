"""Name matching shared by the asset registry and the agents' vocabulary (one implementation, not two).

A *table* is {id: [names...]}. Names are English, Roman Urdu or Urdu script. Matching is deliberately strict:
exact id, exact name, then a close spelling (>= 4 letters). There is no substring matching, so 'workshop' can never
turn into 'shop' and 'a' can never turn into anything.
"""
import difflib
import re

FUZZY_CUTOFF = 0.78
FUZZY_MIN_LEN = 4


def norm(text):
    """Lowercase, trim and collapse whitespace."""
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _index(table):
    idx = {}
    for _id, names in table.items():
        for n in list(names) + [_id]:
            idx.setdefault(norm(n), _id)
    return idx


def resolve_in(table, value):
    """Free-form value (id, name, small misspelling) -> id in `table`, or None."""
    v = norm(value)
    if not v:
        return None
    if v in table:
        return v
    idx = _index(table)
    if v in idx:
        return idx[v]
    if len(v) >= FUZZY_MIN_LEN:
        close = difflib.get_close_matches(v, [k for k in idx if len(k) >= FUZZY_MIN_LEN], n=1, cutoff=FUZZY_CUTOFF)
        if close:
            return idx[close[0]]
    return None


def find_in_text(table, text, skip=()):
    """Ids from `table` whose names appear as whole words in `text`, in order of first appearance."""
    t = norm(text)
    hits = []
    for _id, names in table.items():
        pos = [m.start() for n in names if n not in skip and n
               for m in re.finditer(r"(?<!\w)" + re.escape(norm(n)) + r"(?!\w)", t)]
        if pos:
            hits.append((min(pos), _id))
    return [i for _, i in sorted(hits)]
