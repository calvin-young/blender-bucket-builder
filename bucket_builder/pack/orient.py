# SPDX-License-Identifier: GPL-3.0-or-later
"""Suggest Orientation (Arrange): the turn of one part that avoids the print-quality defects of its
large flat faces (pack/pq_rules.DEFECTS): the Capillary Defect (a face pointing straight up),
Stair-Stepping (a face a few degrees off the layers, up or down) and Wall Elephant Skin (a face
parallel to a side wall; here by its direction only, since where the part will sit is not known).

The part's large flat faces are found once (pack/quality.flat_faces); a turn only turns their
normals, so thousands of candidate turns are scored on a few normals, and their heights on the
part's convex hull: a 2 M triangle part costs the face search (under a second) and then
milliseconds. Candidates: each large face laid down, or tilted from down past the stair-stepping
limit about two axes, each spun about the vertical; the 24 quarter turns of the part as it is; and
random turns. The best is the one with the least defect area (of the defects counted), then the
lowest, then the smallest turn from where the part is. NumPy only.
"""

import math

import numpy as np

from . import pq_rules
from .problem import cube_group

KINDS = ('up', 'shallow', 'wall', 'side_x', 'vertical')
SPINS = np.radians(np.arange(0.0, 90.0, 7.5))

N_RANDOM = 1500
TOP_FACES = 8


def _rot(axis, a):
    c, s = math.cos(a), math.sin(a)
    if axis == 0:
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if axis == 1:
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def _to(n, t):
    """A rotation taking unit vector n onto unit vector t."""
    n, t = np.asarray(n, float), np.asarray(t, float)
    v = np.cross(n, t)
    c = float(np.dot(n, t))
    if np.linalg.norm(v) < 1e-12:
        if c > 0:
            return np.eye(3)
        a = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
        a = a - n * np.dot(a, n)
        a /= np.linalg.norm(a)
        return 2.0 * np.outer(a, a) - np.eye(3)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K * (1.0 / (1.0 + c))


def _random(n, seed):
    q = np.random.default_rng(seed).normal(size=(n, 4))
    q /= np.linalg.norm(q, axis=1, keepdims=True)
    w, x, y, z = q.T
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], -1),
                     np.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], -1),
                     np.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1)], 1)


def _tilts():
    """Tilts tried from a face down (degrees): flat, just past the stair-stepping limit, a few more, and
    about 10 degrees off vertical (5200 Balanced mode)."""
    st = pq_rules.STAIR_DEG + 0.5
    v = 90.0 - max(pq_rules.VERTICAL_DEG + 0.5, st)
    return sorted({0.0, st, 12.0, 15.0, 20.0, 30.0, 45.0, 60.0, v, 90.0})


def defect_areas(normals, areas, R):
    """For rotations R (m, 3, 3): (m, 5) area in mm^2 of each kind in KINDS, as pack/quality.classify
    names them (a face pointing up within the capillary limit; up or down within the stair limit; a
    vertical face facing +-X (PA12W); a face within the vertical limit (5200 Balanced); else parallel to a
    side wall). A face counts for one kind only, the first of those that fits, as classify does with
    every rule on (the rules a caller does not count simply get weight 0)."""
    N = np.einsum('mij,kj->mki', R, normals)          # (m, k, 3)
    z = N[..., 2]
    az = np.abs(z)
    up = z > pq_rules.CAPILLARY_COS
    shallow = (az > pq_rules.STAIR_COS) & (az <= pq_rules.CAPILLARY_COS)
    rest = az <= pq_rules.STAIR_COS
    side = rest & (az < pq_rules.VERTICAL_SIN) & (np.abs(N[..., 0]) > pq_rules.SIDE_X_COS)
    vert = rest & (az < pq_rules.VERTICAL_SIN)
    wall = rest & ((np.abs(N[..., 0]) > pq_rules.WALL_COS) | (np.abs(N[..., 1]) > pq_rules.WALL_COS))
    a = np.asarray(areas, float)[None, :]
    return np.stack([(up * a).sum(1), (shallow * a).sum(1), (wall * a).sum(1), (side * a).sum(1),
                     (vert * a).sum(1)], 1)


def defect_counts(normals, R, kinds=('up', 'shallow', 'wall')):
    """Number of large faces of each of `kinds` under one rotation R."""
    k = len(normals)
    if not k:
        return [0] * len(kinds)
    A = defect_areas(normals, np.ones(k), np.asarray(R, float)[None])[0]
    return [int(round(A[KINDS.index(x)])) for x in kinds]


def shape_class(areas, hull):
    """'plate', 'prismatic' or 'organic', and the turn to its smallest box (world 3 x 3): organic when
    large flat faces cover under a third of the convex hull's surface; of the others, a plate when the
    box's shortest side is under a third of its middle one."""
    from . import minbox
    H = np.asarray(hull, float)
    try:
        Hv, _n, ha = minbox.hull(H)
        R = minbox.rotation_min_volume(H)
    except Exception:                                   # noqa: BLE001  (flat or tiny: no hull)
        return 'organic', np.eye(3)
    share = float(np.sum(areas)) / max(float(np.sum(ha)), 1e-9)
    d = np.sort(np.ptp(H @ R.T, axis=0))
    if share < 1.0 / 3.0:
        return 'organic', R
    return ('plate' if d[0] < d[1] / 3.0 else 'prismatic'), R


def box_tilts(Rbox):
    """The smallest box's 24 quarter turns, each tilted about one horizontal axis by the _tilts() and
    spun about the vertical: the owner's way with prismatic parts and plates (2026-12-10: minimize the
    box, then tilt about 10 degrees about one axis), rather than a turn about several axes."""
    out = []
    for G in cube_group():
        F = G @ Rbox
        for t in _tilts():
            for ax in ((0,) if t == 0.0 else (0, 1)):
                out.append(_rot(ax, math.radians(t)) @ F)
    base = np.array(out)
    spins = np.radians(np.arange(0.0, 90.0, 15.0))
    return np.einsum('sij,mjk->smik', np.array([_rot(2, a) for a in spins]), base).reshape(-1, 3, 3)


def candidates(normals, areas, seed=0):
    """Candidate world rotations (m, 3, 3)."""
    out = [np.eye(3)] + list(cube_group())
    order = np.argsort(-np.asarray(areas, float))[:TOP_FACES]
    for j in order:
        D = _to(normals[j], [0.0, 0.0, -1.0])              # the face down
        for t in _tilts():
            for ax in (0, 1):
                out.append(_rot(ax, math.radians(t)) @ D)
    base = np.array(out)
    spun = np.einsum('sij,mjk->smik', np.array([_rot(2, a) for a in SPINS]), base).reshape(-1, 3, 3)
    return np.concatenate([spun, _random(N_RANDOM, seed)])


def _pick(R, A, w, H, normals, areas, prefer_down):
    bad = np.round(A @ w, 0)                                # (to a square millimeter)
    Z = np.einsum('mj,kj->mk', R[:, 2, :], H)
    height = np.round(Z.max(1) - Z.min(1), 1)
    turn = np.arccos(np.clip((np.einsum('mii->m', R) - 1.0) / 2.0, -1.0, 1.0))
    keys = [turn, height]
    if prefer_down:
        # large faces pointing down rather than up, among turns with the same defects (light version)
        up = np.einsum('mk,k->m', np.clip(np.einsum('mj,kj->mk', R[:, 2, :], normals), 0.0, None) > 0.5, areas)
        keys.append(np.round(up, 0))
    best = np.lexsort(tuple(keys) + (bad,))[0]
    return best, bad[best]


def suggest(normals, areas, hull, count=('up', 'shallow', 'wall'), seed=0, prefer_down=False, info=None):
    """The world rotation (3 x 3) for a part whose large flat faces have these unit normals and areas
    (mm^2) and whose convex hull has these points (mm), counting only the defect kinds in `count`.
    Prismatic parts and plates (shape_class) try their smallest box tilted about one axis first, and a
    freer search only if that leaves a defect; organic parts go straight to the freer search.
    Returns (R, before (5,) areas, after (5,) areas); `info` (a dict) gets 'shape' and 'how'.
    With no large flat face it returns the identity."""
    normals = np.asarray(normals, float).reshape(-1, 3)
    areas = np.asarray(areas, float).ravel()
    I = np.eye(3)
    info = {} if info is None else info
    if not len(areas):
        z = np.zeros(len(KINDS))
        info.update(shape='organic', how='no large flat faces')
        return I, z, z
    w = np.array([1.0 if k in count else 0.0 for k in KINDS])
    H = np.asarray(hull, float)
    before = defect_areas(normals, areas, I[None])[0]
    shape, Rbox = shape_class(areas, H)
    info['shape'] = shape
    if shape != 'organic':
        R = np.concatenate([I[None], box_tilts(Rbox)])
        A = defect_areas(normals, areas, R)
        j, bad = _pick(R, A, w, H, normals, areas, prefer_down)
        if bad == 0:
            info['how'] = 'smallest box, tilted about one axis'
            return R[j], before, A[j]
    R = candidates(normals, areas, seed)
    if shape != 'organic':
        R = np.concatenate([R, box_tilts(Rbox)])
    A = defect_areas(normals, areas, R)
    j, bad = _pick(R, A, w, H, normals, areas, prefer_down)
    info['how'] = 'turns about any axis' + ('' if bad == 0 else ' (some defects left)')
    return R[j], before, A[j]
