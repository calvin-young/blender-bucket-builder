# SPDX-License-Identifier: GPL-3.0-or-later
"""Print-quality rules about large flat faces (docs/AUTOPACK.md §5.2).

The owner's rules for MJF builds (2026-10-21): large flat faces of two parts
parallel and close to each other invite defects ("elephant skin"), and so
do large flat faces parallel to the side walls of the bucket; a good layout
avoids both unless it has to.  These are soft goals: they never cost a part
in the bucket, they are weighed against height in the score.

A part's large flat faces are found once per orientation: its triangles
grouped by normal (within about 3 degrees) and plane (within 0.5 mm),
groups of at least `min_area` kept, each with its normal, plane offset,
area and the rectangle it covers in its own plane.  Placed, a face moves
with the part's translation.

* Facing pair: two faces of different parts within 5 degrees of facing each
  other, the second's center in front of the first by less than the sliding
  limit (pq_rules.near_limit: 10 mm within 1 degree, 5 mm at 5), their
  rectangles overlapping: the overlap counts, more the closer they are.
* Wall face: a face facing a side wall within 5 degrees, its center closer to
  that wall than the same sliding limit: its area counts.
* Top face: a face whose normal is within 1 degree of straight up
  (parallel to the top of the bucket: the "capillary" or "meniscus"
  defect, a cupped face).  Faces facing down do not matter.

The rule IDs (PQ-05, PQ-06, PQ-07) are those of docs/PRINT_QUALITY.md.
"""

import numpy as np

from . import pq_rules

# (the thresholds live in pq_rules: one place for every print-quality number)
MIN_AREA = pq_rules.MIN_AREA_MM2       # a flat face this large counts (50 x 50 mm)
NEAR = pq_rules.FACE_NEAR_MM           # facing faces closer than this count
WALL_COS = pq_rules.WALL_COS
FACING_COS = pq_rules.FACING_COS
TOP_COS = pq_rules.CAPILLARY_COS       # (the owner: a face 1 degree off flat shows no meniscus)
STAIR_COS = pq_rules.STAIR_COS         # ... and up to 10 degrees off it shows the layer steps
WALL_NEAR = pq_rules.NEAR_TIGHT_MM     # the farthest a face by a wall can be and count (pq_rules.near_limit)
WALL_MIN_AREA = MIN_AREA               # (one size of large face for every rule since 2026-12-02)


class Faces:
    """Large flat faces of a part in one orientation, in the posed part's
    frame: n (k, 3) unit normals, d (k,) plane offsets (n . x = d), area
    (k,), u, v (k, 3) in-plane axes, box (k, 4) as (u0, u1, v0, v1)."""
    __slots__ = ('n', 'd', 'area', 'u', 'v', 'box', 'tri', 'pts')   # tri: each face's triangle indices;
                                                                    # pts: its posed triangles (float32)

    def __len__(self):
        return len(self.area)


def _basis(n):
    a = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(n, a)
    u /= np.linalg.norm(u)
    return u, np.cross(n, u)


def flat_faces(verts, tris, A, min_area=None):
    """Faces of the mesh posed by the 3 x 3 map A."""
    min_area = MIN_AREA if min_area is None else min_area
    V = np.asarray(verts, float) @ np.asarray(A, float).T
    T = V[np.asarray(tris)]
    cr = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ar = 0.5 * np.linalg.norm(cr, axis=1)
    f = Faces()
    ok = ar > 1e-9
    if not ok.any() or ar.sum() < min_area:
        f.n = f.u = f.v = np.zeros((0, 3))
        f.d = f.area = np.zeros(0)
        f.box = np.zeros((0, 4))
        f.tri, f.pts = [], []
        return f
    idx = np.nonzero(ok)[0]
    T, cr, ar = T[ok], cr[ok], ar[ok]
    nrm = cr / (2.0 * ar[:, None])
    qn = np.rint(nrm * 20.0).astype(np.int64)                    # (about 3 degrees)
    off = np.einsum('ij,ij->i', nrm, T[:, 0])
    qd = np.rint(off / 0.5).astype(np.int64)
    # one int64 key per triangle in the same lexicographic order as the rows (qn, qd): sorting
    # one column is about 20 x faster than np.unique(axis=0) on millions of triangles
    q0 = qd.min()
    span = int(qd.max() - q0) + 1
    code = ((qn[:, 0] + 20) * 41 + (qn[:, 1] + 20)) * 41 + (qn[:, 2] + 20)
    if span < (2 ** 62) // 68921:
        uniq, inv = np.unique(code * span + (qd - q0), return_inverse=True)
    else:
        uniq, inv = np.unique(np.column_stack([qn, qd]), axis=0, return_inverse=True)
    inv = inv.ravel()
    tot = np.bincount(inv, weights=ar, minlength=len(uniq))
    big = np.nonzero(tot >= min_area)[0]
    ns, ds, areas, us, vs, boxes, tri, pts = [], [], [], [], [], [], [], []
    for g in big:
        m = inv == g
        tri.append(idx[m])
        pts.append(T[m].astype(np.float32))
        n = (nrm[m] * ar[m, None]).sum(0)
        n /= np.linalg.norm(n)
        P = T[m].reshape(-1, 3)
        u, v = _basis(n)
        pu, pv = P @ u, P @ v
        ns.append(n)
        ds.append(float(np.average(off[m], weights=ar[m])))
        areas.append(float(tot[g]))
        us.append(u)
        vs.append(v)
        boxes.append((pu.min(), pu.max(), pv.min(), pv.max()))
    f.n = np.array(ns).reshape(-1, 3)
    f.d = np.array(ds)
    f.area = np.array(areas)
    f.u = np.array(us).reshape(-1, 3)
    f.v = np.array(vs).reshape(-1, 3)
    f.box = np.array(boxes).reshape(-1, 4)
    f.tri, f.pts = tri, pts
    return f


def classify(f, extra=None):
    """For each face of f: 'up' (capillary, PQ-07), 'shallow' (stair-stepping, PQ-09); with 'side_x' in
    `extra` (PA12W, PQ-17) a vertical face facing +-X, with 'vertical' (5200 Balanced mode, PQ-16) a face
    within VERTICAL_DEG of vertical; 'wall' (PQ-06) or '' (fine), by its normal alone. `extra` None: the
    rules switched on (pq_rules.EXTRA_ON)."""
    extra = pq_rules.EXTRA_ON if extra is None else extra
    out = []
    for n, area in zip(f.n, f.area):
        z = abs(n[2])
        if area < MIN_AREA:
            out.append('')                   # (found for the wall rule only: see wall_faces)
        elif n[2] > TOP_COS:
            out.append('up')                 # (facing down and flat is fine: PQ-08)
        elif STAIR_COS < z <= TOP_COS:
            out.append('shallow')            # (up or down: the steps show on both)
        elif 'side_x' in extra and z < pq_rules.VERTICAL_SIN and abs(n[0]) > pq_rules.SIDE_X_COS:
            out.append('side_x')
        elif 'vertical' in extra and z < pq_rules.VERTICAL_SIN:
            out.append('vertical')
        elif abs(n[0]) > WALL_COS or abs(n[1]) > WALL_COS:
            out.append('wall')
        else:
            out.append('')
    return out


POSE_KINDS = ('up', 'shallow', 'side_x', 'vertical')


def pose_defects(f, extra=None):
    """(count, weighted area) of the faces of f with a defect that depends on the turn alone (the
    capillary defect, stair-stepping, and the material / mode rules in `extra`), each area times its
    pq_rules.WEIGHTS: what the packer weighs per orientation (faces by a wall depend on where it goes)."""
    if f is None or not len(f):
        return 0, 0.0
    kinds = classify(f, extra)
    w = np.array([pq_rules.WEIGHTS.get(k, 0.0) if k in POSE_KINDS else 0.0 for k in kinds])
    return int((w > 0).sum()), float((f.area * w).sum())


def turned(f, R):
    """Faces f of a part turned by the rotation R."""
    g = Faces()
    g.n, g.u, g.v = f.n @ R.T, f.u @ R.T, f.v @ R.T
    g.d, g.area, g.box = f.d.copy(), f.area.copy(), f.box.copy()
    g.tri = getattr(f, 'tri', [])
    g.pts = [(P.astype(float) @ R.T).astype(np.float32) for P in getattr(f, 'pts', [])]
    return g


def assess(placed, near=None, pairs_out=None, faces_out=None, vlo=None, vhi=None):
    """placed: [(part id (an integer), Faces, translation (3,))].  Returns
    (facing pairs, facing area, wall faces, wall area); facing area is the
    overlap weighted by closeness (1 at contact, 0 at the pair's limit: pq_rules.near_limit of how
    far off facing they are, or `near` for every pair). Wall faces: with the volume (vlo, vhi), those
    by a wall as wall_faces counts them; without it, every face nearly parallel to a side wall.  With a list
    as `pairs_out`, each facing pair is appended to it as (part id of the
    first face, part id of the second, the first face's normal, how far
    apart, overlap); with a list as `faces_out`, (part id, face index, part id, face index)."""
    rows = []
    for pid, f, t in placed:
        t = np.asarray(t, float)
        for j in range(len(f)):
            if f.area[j] < MIN_AREA:
                continue
            rows.append((pid, f.n[j], f.d[j] + f.n[j] @ t, f.area[j], f.u[j], f.v[j],
                         f.box[j] + np.array([f.u[j] @ t, f.u[j] @ t, f.v[j] @ t, f.v[j] @ t]), j))
    if not rows:
        return 0, 0.0, 0, 0.0
    pid = np.array([r[0] for r in rows])
    n = np.array([r[1] for r in rows])
    d = np.array([r[2] for r in rows])
    area = np.array([r[3] for r in rows])
    u = np.array([r[4] for r in rows])
    v = np.array([r[5] for r in rows])
    box = np.array([r[6] for r in rows])
    if vlo is not None and vhi is not None:
        n_wall, a_wall = 0, 0.0
        for _pid, f, t in placed:
            for j, _w, _d in wall_faces(f, t, vlo, vhi):
                n_wall += 1
                a_wall += float(f.area[j])
    else:
        wall = (np.abs(n[:, 0]) > WALL_COS) | (np.abs(n[:, 1]) > WALL_COS)
        n_wall, a_wall = int(wall.sum()), float(area[wall].sum())
    lim_max = NEAR if near is None else near
    # each face's center (its rectangle's middle in its plane): for faces a little off parallel the
    # distance between the planes depends on where it is measured
    cen = n * d[:, None] + (0.5 * (box[:, 0] + box[:, 1]))[:, None] * u + (0.5 * (box[:, 2] + box[:, 3]))[:, None] * v
    pairs, a_pair = 0, 0.0
    # candidates: faces of different parts with opposite normals; the
    # rest is a few vector operations per face
    for a in range(len(rows)):
        cos = n @ n[a]
        s = cen @ n[a] - d[a]                           # (how far face b's center is in front of a's plane)
        c = np.nonzero((cos < FACING_COS) & (pid != pid[a]) & (s > -1e-6) & (s < lim_max))[0]
        c = c[c > a] if len(c) else c                   # (each pair once: faces of b see a the same way)
        if len(c):
            lim = pq_rules.near_limit_cos(cos[c]) if near is None else np.full(len(c), float(near))
            keep = s[c] < lim
            c, lim = c[keep], lim[keep]
        for b, lim_b in zip(c, lim if len(c) else ()):
            # b's rectangle in a's plane: its four corners projected
            U = np.array([box[b, 0], box[b, 1]])
            Vv = np.array([box[b, 2], box[b, 3]])
            corners = np.array([U[i] * u[b] + Vv[j] * v[b] for i in (0, 1) for j in (0, 1)])
            cu, cv = corners @ u[a], corners @ v[a]
            ou = min(box[a, 1], cu.max()) - max(box[a, 0], cu.min())
            ov = min(box[a, 3], cv.max()) - max(box[a, 2], cv.min())
            if ou > 0 and ov > 0:
                pairs += 1
                a_pair += ou * ov * (1.0 - max(0.0, s[b]) / lim_b)
                if pairs_out is not None:
                    pairs_out.append((int(pid[a]), int(pid[b]), n[a].copy(), float(s[b]), float(ou * ov)))
                if faces_out is not None:
                    faces_out.append((int(pid[a]), rows[a][7], int(pid[b]), rows[b][7]))
    return pairs, a_pair, n_wall, a_wall


def wall_faces(f, t, vlo, vhi, near=None, min_area=None):
    """The faces of f (placed with translation t) that stand by a side wall of the
    volume (vlo, vhi) (PQ-06, in the Problems list and the packer's soft goal): facing the wall, at
    least `min_area`, and their center closer to it than pq_rules.near_limit allows for how far off
    parallel they are (Calvin, 2026-12-02: 10 mm within 1 degree, 5 mm at 5, none beyond), at most
    `near`. A face parallel to a wall far from it is no problem.
    Returns [(face index, wall 0 - 3 for x low, y low, x high, y high, distance)]."""
    near = WALL_NEAR if near is None else near
    min_area = WALL_MIN_AREA if min_area is None else min_area
    out = []
    if f is None or not len(f):
        return out
    t = np.asarray(t, float)
    vlo = np.asarray(vlo, float)
    vhi = np.asarray(vhi, float)
    for j in range(len(f)):
        if f.area[j] < min_area:
            continue
        n = f.n[j]
        pts = f.pts[j] if j < len(getattr(f, 'pts', ())) else None
        if pts is None or not len(pts):
            continue
        c = np.asarray(pts, float).reshape(-1, 3).mean(0) + t
        for ax in (0, 1):
            if n[ax] < -WALL_COS:
                wall, d = ax, c[ax] - vlo[ax]
            elif n[ax] > WALL_COS:
                wall, d = ax + 2, vhi[ax] - c[ax]
            else:
                continue
            lim = min(near, pq_rules.near_limit_cos(n[ax]))
            if -lim < d < lim:
                out.append((j, wall, float(d)))
    return out


def top_area(f):
    """Area of the faces of f that face up (PQ-07): (count, area)."""
    if f is None or not len(f):
        return 0, 0.0
    up = (f.n[:, 2] > TOP_COS) & (f.area >= MIN_AREA)
    return int(up.sum()), float(f.area[up].sum())


def top_faces(placed):
    """(faces facing up, their area) of placed (as for assess)."""
    n, a = 0, 0.0
    for _, f, _ in placed:
        k, x = top_area(f)
        n += k
        a += x
    return n, a
