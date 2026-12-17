# SPDX-License-Identifier: GPL-3.0-or-later
"""The box pass: a quick, exact first answer for easy builds (the owner, 2026-11-24).

Four copies of a socket that fit by their smallest boxes, 2 x 1 x 2, took the full search four
minutes and it still left one out: the voxel grid rounds every part up by about a cell, and with
376 mm of parts on a 380 mm axis that cell is the difference. So before the search: each part is
turned to its smallest bounding box (`minbox`), and the boxes are packed in real millimeters,
`gap` apart and `wall_gap` off the side walls, inside `pack_lo` / `pack_hi`. Boxes that keep their
distance keep their parts at that distance, so a box layout needs no further check.

Identical copies are tried as a grid in each of the box's turns (the fewest layers wins); a mix of
parts with an extreme-point heuristic from several starts. Only a layout that places every copy
counts: anything less is left to the full search, which then starts with the time it would have
had anyway.
"""

import itertools
import math

import numpy as np

from . import minbox, sections, stop
from .problem import z_turn_of, z_turn_ok

_EPS = 1e-6


def _perms(mode, flips=False, z_step=None):
    """The axis permutations a part may take, as 3 x 3 rotations (det +1); with `flips` all 24
    quarter turns (the same boxes, but which way a face points matters for print quality).  In
    mode 'z' the quarter turn only when the Turn Step allows it."""
    if mode == 'fixed':
        return [np.eye(3)]
    if mode == 'z':
        if not z_turn_ok(90.0, z_step):
            return [np.eye(3)]
        return [np.eye(3), np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])]
    out = []
    for p in itertools.permutations(range(3)):
        for signs in (itertools.product((1.0, -1.0), repeat=3) if flips else [(1.0, 1.0, 1.0)]):
            P = np.zeros((3, 3))
            for r, c in enumerate(p):
                P[r, c] = signs[r]
            if np.linalg.det(P) < 0:
                if flips:
                    continue
                P[2] = -P[2]
            out.append(P)
    return out


def _frame(part, z_step=None):
    """(R, posed vertices): the turn into the part's smallest box for its mode."""
    base = np.asarray(part.base, float)[:3, :3]
    V = np.asarray(part.mesh.verts, float) @ base.T
    if part.mode == 'free':
        R = minbox.rotation_min_volume(V)
    elif part.mode == 'z':
        R = _min_rect_z(V, z_step)
    else:
        R = np.eye(3)
    return R, V


def _lohi(W):
    """Per-column minimum and maximum of an (n, k) array: the same numbers as W.min(0), W.max(0),
    several times faster on the millions of rows of a dense mesh."""
    return (np.array([W[:, j].min() for j in range(W.shape[1])]),
            np.array([W[:, j].max() for j in range(W.shape[1])]))


def _min_rect_z(V, z_step=None):
    """A turn about z giving the smallest footprint rectangle: in whole degrees, or with a Turn
    Step only its multiples (#72: a step of 90 turned parts by any angle)."""
    best, bestR = None, np.eye(3)
    if z_step is None:
        degs = np.arange(0.0, 90.0, 1.0)
    else:
        n = max(1, int(round(360.0 / z_step)))
        degs = [k * 360.0 / n for k in range(n) if k * 360.0 / n < (90.0 if z_turn_ok(90.0, z_step) else 180.0) - 1e-9]
    for deg in degs:
        a = np.radians(deg)
        c, s = np.cos(a), np.sin(a)
        R = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
        lo, hi = _lohi(V[:, :2] @ R[:2, :2].T)
        area = float(np.prod(hi - lo))
        if best is None or area < best - 1e-9:
            best, bestR = area, R
    return bestR


class _Kind:
    def __init__(self, i, part, face_cost=None, z_step=None):
        R, V = _frame(part, z_step)
        self.R, self.V, self.part = R, V, part
        self.i = i
        self.turns = []                      # (rotation applied after base, box size, box min corner)
        base = np.asarray(part.base, float)[:3, :3]
        cost = []
        for P in _perms(part.mode, flips=face_cost is not None, z_step=z_step):
            Q = P @ R
            W = V @ Q.T
            lo, hi = _lohi(W)
            self.turns.append((Q @ base, hi - lo, lo))
            if face_cost is not None:
                cost.append(face_cost(i, Q @ base))
        if cost:
            # only the turns that leave the least flat area facing up (a base down, not up: PQ-07)
            least = min(cost)
            self.turns = [t for t, c in zip(self.turns, cost) if c <= least + 1e-6]


def _rows(kind, n, lo, hi, gap, restricted, z_step=None):
    """Copies of one part lying side by side, by their sections (pack/sections.py), when they do
    not fit as boxes on a grid; None if not every copy fits."""
    part = kind.part
    if part.mode not in ('free', 'z'):
        return None
    base = np.asarray(part.base, float)[:3, :3]
    if part.mode == 'z':
        def allowed(L):                      # a turn about z only, by a multiple of the Turn Step
            a = z_turn_of(L, base)
            return a is not None and z_turn_ok(a, z_step)
    elif restricted:
        ok = [t[0] for t in kind.turns]

        def allowed(L):                      # the turns the flat-face rule left
            return any(np.allclose(L, A, atol=1e-6) for A in ok)
    else:
        allowed = None
    hv = minbox.hull(kind.V)[0] if part.mode == 'free' else kind.V[::max(1, len(kind.V) // 5000)]
    got = sections.pack_rows(np.asarray(part.mesh.verts, float), base, kind.R, hv, n, lo, hi, gap, allowed)
    # The section grids cost up to a cell of room per contact: three cups turned alternately up
    # and down needed 162.5 mm of row at 0.5 mm cells against 160.1 mm exactly, so a copy that
    # fits by hand was left to the search. When not every copy fits, finer cells (a few tenths of
    # a second for a part this size), as long as a section stays under FINE_CELLS cells across.
    size = float(np.ptp(kind.V, axis=0).max())
    h = sections.H
    while got is not None and got['partial'] and h / 2 >= max(FINE_MIN, size / FINE_CELLS):
        stop.check()
        h /= 2
        finer = sections.pack_rows(np.asarray(part.mesh.verts, float), base, kind.R, hv, n, lo, hi, gap, allowed,
                                   h=h)
        if finer is not None and len(finer['M']) > len(got['M']):
            got = finer
    return got


FINE_MIN = 0.125      # mm: the finest section cell tried
FINE_CELLS = 800      # cells across a section at most, for the finer tries


def _matrix(L, lo_box, corner):
    M = np.eye(4)
    M[:3, :3] = L
    M[:3, 3] = np.asarray(corner, float) - lo_box
    return M


def _grid(kind, n, lo, hi, gap):
    """Identical copies on a grid: {copy index: 4 x 4} and height, or None."""
    best = None
    room = hi - lo
    for L, d, blo in kind.turns:
        if np.any(d > room + _EPS):
            continue
        cnt = np.floor((room + gap + _EPS) / (d + gap)).astype(int)
        per_layer = int(cnt[0] * cnt[1])
        if per_layer == 0 or per_layer * int(cnt[2]) < n:
            continue
        layers = -(-n // per_layer)
        height = layers * d[2] + (layers - 1) * gap
        if best is None or height < best[0] - _EPS:
            best = (height, L, d, blo, cnt)
    if best is None:
        return None
    height, L, d, blo, cnt = best
    out, boxes = {}, {}
    for c in range(n):
        z, r = divmod(c, int(cnt[0] * cnt[1]))
        y, x = divmod(r, int(cnt[0]))
        corner = lo + np.array([x, y, z]) * (d + gap)
        out[c] = _matrix(L, blo, corner)
        boxes[c] = (corner, d)
    return out, float(lo[2] + height), boxes


def _extreme_points(items, lo, hi, gap, prefer):
    """items: [(copy key, kind)], largest first. Places each box at the lowest free extreme point
    (z, then y, then x) in the first turn of `prefer` order that fits. Returns ({key: 4 x 4}, top) or
    None if a copy is left over."""
    PA = np.empty((len(items), 3))           # (min, max) of the placed boxes, the first n rows
    PB = np.empty((len(items), 3))
    n = 0
    points = [lo.copy()]
    out, boxes = {}, {}
    top = lo[2]
    for key, kind in items:
        stop.check()
        turns = sorted(kind.turns, key=lambda t: prefer(t[1]))
        done = False
        for pi in sorted(range(len(points)), key=lambda j: (points[j][2], points[j][1], points[j][0])):
            p = points[pi]
            for L, d, blo in turns:
                a, b = p, p + d
                if np.any(b > hi + _EPS):
                    continue
                # (closer than the gap on every axis to a placed box: too close, on either side of
                # it; #62: the gap was kept on the +x / +y / +z sides only, and boxes placed on the
                # other side came out 0.08 mm apart)
                if n and np.any(np.all(a < PB[:n] + gap - _EPS, 1) & np.all(b > PA[:n] - gap + _EPS, 1)):
                    continue
                PA[n], PB[n] = a, b
                n += 1
                out[key] = _matrix(L, blo, a)
                boxes[key] = (a.copy(), d)
                top = max(top, float(b[2]))
                del points[pi]
                for ax in range(3):
                    q = a.copy()
                    q[ax] = b[ax] + gap
                    if np.all(q < hi - _EPS):
                        points.append(q)
                done = True
                break
            if done:
                break
        if not done:
            return None
    return out, top, boxes


def pack(parts, copies, pack_lo, pack_hi, gap, wall_gap=0.0, face_cost=None, on_step=None, allow_partial=False,
         z_step=None):
    """Every copy placed by its box, or None. Returns {'M': {(part, copy): 4 x 4 mm}, 'height': mm,
    'what': text}; with `allow_partial`, the most copies rows of sections could take ('partial': True)
    when not all fit. face_cost(part, 3 x 3) -> a cost of a turn (flat area facing up), if it counts."""
    lo = np.asarray(pack_lo, float) + np.array([wall_gap, wall_gap, 0.0])
    hi = np.asarray(pack_hi, float) - np.array([wall_gap, wall_gap, 0.0])
    if np.any(hi <= lo):
        return None
    ids = sorted({q[0] for q in copies})
    step = on_step or (lambda k, n: None)
    kinds = {}
    for k, i in enumerate(ids):                # (the smallest box of each kind: the slow part)
        stop.check()
        step(k, len(ids) + 1)
        kinds[i] = _Kind(i, parts[i], face_cost, z_step)
    step(len(ids), len(ids) + 1)
    partial = None
    if len(kinds) == 1:
        (i, kind), = kinds.items()
        qs = [q for q in copies if q[0] == i]
        got = _grid(kind, len(qs), lo, hi, gap)
        if got is not None:
            M, top, B = got
            return {'M': {q: M[n] for n, q in enumerate(qs)}, 'height': top, 'what': 'boxes on a grid',
                    'boxes': {q: B[n] for n, q in enumerate(qs)}, 'limit': float(hi[2])}
        rows = _rows(kind, len(qs), lo, hi, gap, face_cost is not None, z_step)
        if rows is not None:
            qs = qs[:len(rows['M'])]
            got = {'M': {q: rows['M'][n] for n, q in enumerate(qs)}, 'height': rows['height'],
                   'what': rows['what'], 'boxes': {q: rows['boxes'][n] for n, q in enumerate(qs)},
                   'limit': float(hi[2]), 'rows': rows, 'order': list(qs)}
            if not rows['partial']:
                return got
            partial = got
    vol = {i: float(np.prod(k.turns[0][1])) for i, k in kinds.items()}
    items = sorted(((q, kinds[q[0]]) for q in copies), key=lambda t: -vol[t[0][0]])
    best = None
    # several starts: lowest box first, then the turn that leaves most room along x or y
    for prefer in (lambda d: (d[2], -d[0]), lambda d: (d[2], -d[1]), lambda d: (-d[2],), lambda d: (d[2],)):
        got = _extreme_points(items, lo, hi, gap, prefer)
        if got is not None and (best is None or got[1] < best[1] - _EPS):
            best = got
    if best is None:
        if allow_partial and partial is not None:
            partial['partial'] = True       # (not every copy: a start the search may beat)
            return partial
        return None
    return {'M': best[0], 'height': best[1], 'what': 'boxes', 'boxes': best[2], 'limit': float(hi[2])}


def stretch(got, need):
    """Lift the boxes of a `pack` result so that they fill `need` mm of height from the lowest box:
    each box's low corner rises in proportion to its height above the lowest (boxes apart in z stay
    at least as far apart, those apart in x or y are not moved closer). Changes `got` in place and
    returns True, or False when nothing can rise (one layer) or it would pass `got['limit']`."""
    boxes = got['boxes']
    z0 = min(a[2] for a, _ in boxes.values())
    if need <= got['height'] - z0 + _EPS:
        return True
    def top(f):
        return max(z0 + f * (a[2] - z0) + d[2] for a, d in boxes.values())
    if top(1e6) < z0 + need - _EPS:
        return False                          # (a single layer: lifting cannot spread it)
    lo_f, hi_f = 1.0, 2.0
    while top(hi_f) < z0 + need:
        hi_f *= 2.0
    for _ in range(60):
        mid = 0.5 * (lo_f + hi_f)
        lo_f, hi_f = (mid, hi_f) if top(mid) < z0 + need else (lo_f, mid)
    f = hi_f
    if 'rows' in got:
        # sections may sit in each other's dips: lift by whole cells and check the grids again
        h = got['rows']['h']
        lifts = {k: math.ceil((f - 1.0) * (a[2] - z0) / h - 1e-9) * h for k, (a, _) in boxes.items()}
        if max(boxes[k][0][2] + boxes[k][1][2] + lifts[k] for k in boxes) > got['limit'] + _EPS:
            return False
        if not sections.lift_ok(got['rows'], [lifts[k] for k in got['order']]):
            return False
        for k, (a, d) in boxes.items():
            got['M'][k][2, 3] += lifts[k]
            boxes[k] = (a + np.array([0.0, 0.0, lifts[k]]), d)
        got['height'] = max(a[2] + d[2] for a, d in boxes.values())
        return True
    if top(f) > got['limit'] + _EPS:
        return False
    for k, (a, d) in boxes.items():
        dz = (f - 1.0) * (a[2] - z0)
        got['M'][k][2, 3] += dz
        boxes[k] = (a + np.array([0.0, 0.0, dz]), d)
    got['height'] = top(f)
    return True
