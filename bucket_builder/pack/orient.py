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

KINDS = ('up', 'shallow', 'wall')
SPINS = np.radians(np.arange(0.0, 90.0, 7.5))
TILTS = (0.0, pq_rules.STAIR_DEG + 0.5, 15.0, 20.0, 30.0, 45.0, 60.0, 90.0)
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


def defect_areas(normals, areas, R):
    """For rotations R (m, 3, 3): (m, 3) area in mm^2 of each kind in KINDS, as pack/quality.classify
    names them (a face pointing up within the capillary limit; up or down within the stair limit;
    else parallel to a side wall)."""
    N = np.einsum('mij,kj->mki', R, normals)          # (m, k, 3)
    z = N[..., 2]
    up = z > pq_rules.CAPILLARY_COS
    shallow = (np.abs(z) > pq_rules.STAIR_COS) & (np.abs(z) <= pq_rules.CAPILLARY_COS)
    wall = ~up & ~shallow & (np.abs(z) <= pq_rules.STAIR_COS) & \
        ((np.abs(N[..., 0]) > pq_rules.WALL_COS) | (np.abs(N[..., 1]) > pq_rules.WALL_COS))
    a = np.asarray(areas, float)[None, :]
    return np.stack([(up * a).sum(1), (shallow * a).sum(1), (wall * a).sum(1)], 1)


def defect_counts(normals, R):
    """(3,) number of large faces of each kind in KINDS under one rotation R."""
    k = len(normals)
    if not k:
        return [0, 0, 0]
    A = defect_areas(normals, np.ones(k), np.asarray(R, float)[None])[0]
    return [int(round(x)) for x in A]


def candidates(normals, areas, seed=0):
    """Candidate world rotations (m, 3, 3)."""
    out = [np.eye(3)] + list(cube_group())
    order = np.argsort(-np.asarray(areas, float))[:TOP_FACES]
    for j in order:
        D = _to(normals[j], [0.0, 0.0, -1.0])              # the face down
        for t in TILTS:
            for ax in (0, 1):
                out.append(_rot(ax, math.radians(t)) @ D)
    base = np.array(out)
    spun = np.einsum('sij,mjk->smik', np.array([_rot(2, a) for a in SPINS]), base).reshape(-1, 3, 3)
    return np.concatenate([spun, _random(N_RANDOM, seed)])


def suggest(normals, areas, hull, count=('up', 'shallow', 'wall'), seed=0):
    """The world rotation (3 x 3) for a part whose large flat faces have these unit normals and areas
    (mm^2) and whose convex hull has these points (mm), counting only the defect kinds in `count`.
    Returns (R, before (3,) areas, after (3,) areas). With no large flat face it returns the identity."""
    normals = np.asarray(normals, float).reshape(-1, 3)
    areas = np.asarray(areas, float).ravel()
    I = np.eye(3)
    if not len(areas):
        z = np.zeros(3)
        return I, z, z
    R = candidates(normals, areas, seed)
    A = defect_areas(normals, areas, R)
    w = np.array([1.0 if k in count else 0.0 for k in KINDS])
    bad = np.round(A @ w, 0)                                # (to a square millimeter)
    H = np.asarray(hull, float)
    Z = np.einsum('mj,kj->mk', R[:, 2, :], H)
    height = np.round(Z.max(1) - Z.min(1), 1)
    turn = np.arccos(np.clip((np.einsum('mii->m', R) - 1.0) / 2.0, -1.0, 1.0))
    best = np.lexsort((turn, height, bad))[0]
    before = defect_areas(normals, areas, I[None])[0]
    return R[best], before, A[best]
