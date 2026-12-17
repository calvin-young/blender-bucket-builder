# SPDX-License-Identifier: GPL-3.0-or-later
"""Packing into several buckets, and layouts to compare (docs/DECISIONS.md, "Overflow into new
buckets" and "Compare Layouts").

`Overflow` drives one `pack.job.Job` per bucket: the parts are packed into the first bucket; the
copies it leaves out are packed into a fresh, empty bucket of the same size, and so on, until every
copy is in, a fresh bucket takes none (a part too large for the printer), the job is stopped, or
`max_buckets` is reached. Every bucket is packed in the same volume (vlo, vhi): the caller places
bucket b where its own bucket b is. Placements carry the bucket they belong to (`Placement.bucket`)
and keep the numbering of the parts given (part, copy).

`ALTERNATIVES` are the preset goals that Compare Layouts packs side by side, each in a process of its
own; `alternative_settings` turns one into packer settings and `summary` gives the numbers the user
weighs them by (buckets, height, density, print-quality notes).

No Blender here (tests/test_engine_boundary.py).
"""

import dataclasses

import numpy as np

from . import job as J
from .problem import Placement, Result, dial_settings

MAX_BUCKETS = 12        # a safety net: a job that would need more is surely a mistake (wrong scale)


def leftovers(parts, placed):
    """The parts holding the copies not in `placed` (a set of (part, copy)), one Part per part with
    copies left, and for each (new part, new copy) the (part, copy) it stands for."""
    new, back = [], {}
    for i, p in enumerate(parts):
        left = [c for c in range(p.quantity) if (i, c) not in placed]
        if not left:
            continue
        for j, c in enumerate(left):
            back[(len(new), j)] = (i, c)
        new.append(dataclasses.replace(p, quantity=len(left)))
    return new, back


class Overflow:
    """A Job per bucket, one after the other, with the interface of a Job that the worker and the
    add-on use (step, run, result, progress, stage_info, phase, version, budget, cancel, close)."""

    def __init__(self, parts, settings, locked=(), start=None, max_buckets=MAX_BUCKETS, **job_kw):
        self.parts = parts
        self.s = settings
        self.max_buckets = max(1, int(max_buckets))
        self.kw = job_kw
        self.total = sum(p.quantity for p in parts)
        self.done_rows = []            # Placements of the buckets already finished (numbering as given)
        self.bucket = 0                # the bucket being packed now
        self.back = None               # (part, copy) of this round's parts -> as given (None: the same)
        self.unplaced = []
        self._cancel = False
        self._offset = 0.0             # seconds the finished rounds took
        self._version0 = 0
        self.finished = False
        self.jb = J.Job(parts, settings, locked, start=start, **job_kw)
        self._locked = bool(locked)

    # (what the worker and the add-on read, as from a Job)
    @property
    def cancel(self):
        return self._cancel

    @cancel.setter
    def cancel(self, value):
        self._cancel = bool(value)
        self.jb.cancel = bool(value)

    @property
    def phase(self):
        return self.jb.phase

    @property
    def version(self):
        return self._version0 + self.jb.version

    @property
    def budget(self):
        return None if self.jb.budget is None else self._offset + self.jb.budget

    @property
    def elapsed(self):
        return self._offset + self.jb.elapsed

    @property
    def iterations(self):
        return self.jb.iterations

    @property
    def log(self):
        return self.jb.log

    @property
    def cur(self):
        return self.jb.cur

    @property
    def best(self):
        return self.jb.best

    @property
    def copies(self):
        return [(i, c) for i, p in enumerate(self.parts) for c in range(p.quantity)]

    @property
    def progress(self):
        return (len(self.done_rows) + self.jb.progress[0], self.total)

    def buckets(self):
        """How many buckets hold parts so far (the one being packed counts once it holds one)."""
        n = len({p.bucket for p in self.done_rows})
        if self.jb.progress[0] or (self.jb.best and len(self.jb.best)):
            n = max(n, self.bucket + 1)
        return n

    def stage_info(self):
        st = dict(self.jb.stage_info())
        st['bucket'] = self.bucket
        if self.bucket:
            # (the earlier buckets' parts count as placed: "all in" means all of them)
            st['all_in'] = bool(st.get('all_in'))
        return st

    def all_in(self):
        return self.jb.all_in()

    def _map(self, p):
        i, c = (p.part, p.copy) if self.back is None else self.back[(p.part, p.copy)]
        return Placement(i, c, p.matrix, p.orientation, p.cell, self.bucket)

    def result(self):
        """Every bucket's placements so far, as one Result (Placement.bucket says where)."""
        res = Result()
        cur = self.jb.result()
        res.placements = list(self.done_rows) + ([] if self.finished else [self._map(p) for p in cur.placements])
        if self.finished:
            res.unplaced = list(self.unplaced)
        else:
            res.unplaced = [((i, c) if self.back is None else self.back[(i, c)]) + (why,)
                            for i, c, why in cur.unplaced]
        res.seconds = self.elapsed
        res.height = cur.height
        res.volume = cur.volume
        res.density = cur.density
        res.log = list(cur.log)
        res.box_only = bool(getattr(cur, 'box_only', False)) and self.bucket == 0
        return res

    def step(self, budget=0.05):
        """Work for about `budget` seconds; True while there is more to do."""
        if self.finished:
            return False
        if self.jb.step(budget):
            return True
        return self._next_round()

    def _next_round(self):
        res = self.jb.result()
        rows = [self._map(p) for p in res.placements]
        self.done_rows.extend(rows)
        placed = {(p.part, p.copy) for p in self.done_rows}
        left = [(i, c) for i, p in enumerate(self.parts) for c in range(p.quantity) if (i, c) not in placed]
        why = {((i, c) if self.back is None else self.back[(i, c)]): w for i, c, w in res.unplaced}
        fresh = self.bucket > 0 or not self._locked
        stop = (not left or self._cancel or (not rows and fresh) or self.bucket + 1 >= self.max_buckets)
        self._offset += self.jb.elapsed
        self._version0 += self.jb.version + 1
        self.jb.close()
        if stop:
            self.unplaced = [(i, c, why.get((i, c), 'no room')) for i, c in left]
            self.finished = True
            return False
        new, back = leftovers(self.parts, placed)
        self.back = back
        self.bucket += 1
        self.jb = J.Job(new, self.s, (), **self.kw)           # (a fresh bucket: nothing locked in it)
        return True

    def run(self, on_update=None, slice_s=0.25):
        while self.step(slice_s):
            if on_update is not None:
                on_update(self)
        if on_update is not None:
            on_update(self)
        return self.result()

    def close(self):
        self.jb.close()

    def _best_height(self):
        return self.jb._best_height() if self.jb.best else 0.0


# ---------------------------------------------------------------------------
# alternatives to compare
# ---------------------------------------------------------------------------
# Two goals pull against each other in a dense build: print quality (no large flat faces by the walls
# or facing each other, an even, moderate density) and using as few buckets as possible. Each preset is
# a point between them; 'CURRENT' is whatever the panel is set to. (Calvin's colleague's idea, relayed
# 2026-12-01: "one autopack that prioritizes print quality but splits the job into two buckets, and
# another that squeezes everything into one bucket but sacrifices PQ".)

ALTERNATIVES = (
    # key, name, short name (bucket labels), what it means
    ('QUALITY', "Print Quality First", "Quality",
     "Flat faces kept off the walls and apart, density held to %d %%: more buckets if that is what it takes"),
    ('FEWEST', "Fewest Buckets", "Fewest",
     "As many parts in a bucket as fit, up to %d %% density; flat faces may stand by the walls and face each other"),
    ('CURRENT', "Current Settings", "Current",
     "The Autopacking panel's own settings"),
)
QUALITY_MAX_DENSITY = 0.10      # Print Quality First: at most this density (Calvin, 2026-12-02; the panel's default too)
FEWEST_MAX_DENSITY = 0.20       # Fewest Buckets: up to this density (the owner kept 20 %, 2026-12-01)


def describe(key):
    """(name, short name, what it means) of alternative `key`."""
    for k, name, short, text in ALTERNATIVES:
        if k == key:
            if '%d' in text:
                text = text % round(100 * (QUALITY_MAX_DENSITY if k == 'QUALITY' else FEWEST_MAX_DENSITY))
            return name, short, text
    raise KeyError(key)


def alternative_settings(key, settings):
    """A copy of `settings` (pack.problem.Settings) with the goals of alternative `key`."""
    s = dataclasses.replace(settings)
    if key == 'QUALITY':
        for k, v in dial_settings(1.0).items():
            setattr(s, k, v)
        lim = settings.max_density
        s.max_density = min(lim, QUALITY_MAX_DENSITY) if lim else QUALITY_MAX_DENSITY
        s.preset = 'quality'
    elif key == 'FEWEST':
        for k, v in dial_settings(0.0).items():
            setattr(s, k, v)
        lim = settings.max_density
        s.max_density = max(lim, FEWEST_MAX_DENSITY) if lim else None
        s.spread_aim = None                       # (no final spread: the room is for parts)
    return s


def summary(parts, placements, unplaced, vlo, vhi):
    """The numbers a layout is weighed by: {buckets, placed, total, height (the tallest bucket's),
    density (the mean of the buckets'), walls (flat faces by a wall, PQ-06), pairs (flat faces close,
    PQ-05), up (flat faces up, PQ-07)}. parts: [Part]; placements: [Placement] with .bucket."""
    from . import metrics, quality
    vlo, vhi = np.asarray(vlo, float), np.asarray(vhi, float)
    by = {}
    for p in placements:
        by.setdefault(int(getattr(p, 'bucket', 0) or 0), []).append(p)
    heights, dens = [], []
    walls = pairs = up = 0
    faces = {}
    for b, rows in sorted(by.items()):
        rep = metrics.measure([('p%d' % n, parts[p.part].mesh, p.matrix) for n, p in enumerate(rows)], vlo, vhi)
        heights.append(float(rep.height or 0.0))
        dens.append(float(rep.density or 0.0))
        placed = []
        for n, p in enumerate(rows):
            M = np.asarray(p.matrix, float)
            key = (p.part, tuple(np.round(M[:3, :3], 6).ravel()))
            f = faces.get(key)
            if f is None:
                m = parts[p.part].mesh
                f = faces[key] = quality.flat_faces(m.verts, m.tris, M[:3, :3], min_area=quality.MIN_AREA)
            walls += len(quality.wall_faces(f, M[:3, 3], vlo, vhi))
            placed.append((n, f, M[:3, 3]))
            up += quality.top_area(f)[0]
        pairs += quality.assess(placed)[0]
    total = sum(p.quantity for p in parts)
    return {'buckets': len(by), 'placed': len(placements), 'total': int(total),
            'left': len(unplaced), 'height': max(heights) if heights else 0.0,
            'density': float(np.mean(dens)) if dens else 0.0, 'walls': int(walls), 'pairs': int(pairs),
            'up': int(up)}
