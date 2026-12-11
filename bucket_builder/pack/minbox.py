# SPDX-License-Identifier: GPL-3.0-or-later
"""Smallest boxes: the turn that gives a part its smallest bounding box, or its lowest height,
from its own convex hull. NumPy only, so the packer can use it as well as the Arrange tools
(moved here from arrange.py, 2026-11-24, for the packer's box pass).

Bullet's hull (`bmesh.ops.convex_hull`) is missing from some builds, so the hull is our own: on
about 1200 extreme points along a Fibonacci sphere of directions (quickhull in the compiled library,
incremental in NumPy). The smallest box is searched over the hull's face directions, each with the
exact smallest rectangle around its shadow (rotating calipers), plus the principal axes and the
part's own axes (2026-12-01: a fifth of the time of the angle search it replaced; `tools/bench_minbox.py`).
"""

import math

import numpy as np

MAX_NORMALS = 400        # hull face directions tried for the smallest box
BOUND_BATCH = 24         # directions measured at a time, from the lowest bound up
EXTREME_BLOCK = 16384    # points per block in _extremes


def _extremes(points, n=600, axes=False):
    """The points that are furthest out along ``n`` directions spread over
    the sphere: a few hundred points whose hull is close to the hull of all
    of them. With ``axes``, also along the part's own and principal axes, so
    that the hull holds those boxes exactly (2026-12-01)."""
    k = np.arange(n) + 0.5
    phi = np.arccos(1.0 - 2.0 * k / n)
    th = math.pi * (1.0 + 5.0 ** 0.5) * k
    d = np.stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)], axis=1)
    if axes:
        try:
            d = np.concatenate([d, np.eye(3), _principal(np.asarray(points, dtype=np.float64))])
        except np.linalg.LinAlgError:
            d = np.concatenate([d, np.eye(3)])
    pts = points
    from . import native as _nat
    if len(pts) > 200000 and not getattr(_nat.lib, 'has_box', False):
        pts = pts[np.random.default_rng(0).choice(len(pts), 200000, replace=False)]
    pts = np.ascontiguousarray(pts, dtype=np.float64)
    try:
        from .native import extremes as _native
        got = _native(pts, d)
    except ImportError:
        got = None
    if got is not None:
        return pts[np.unique(np.concatenate(got))]
    if len(pts) >= CELL_MIN_POINTS:
        return pts[_extreme_index_cells(pts, d)]
    # by blocks, directions in rows: a reduction along contiguous rows, and no (points x directions)
    # matrix of a gigabyte (2026-11-30: 2.3 s -> 0.2 s on a part of 1 M vertices)
    n = len(d)
    best_hi = np.full(n, -np.inf)
    best_lo = np.full(n, np.inf)
    arg_hi = np.zeros(n, np.int64)
    arg_lo = np.zeros(n, np.int64)
    rows = np.arange(n)
    for s in range(0, len(pts), EXTREME_BLOCK):
        b = pts[s:s + EXTREME_BLOCK]
        pr = _dots(d, b[:, 0], b[:, 1], b[:, 2], outer=True)
        a, b = pr.argmax(axis=1), pr.argmin(axis=1)
        va, vb = pr[rows, a], pr[rows, b]
        up, dn = va > best_hi, vb < best_lo          # (strictly: ties keep the first point, as argmax)
        best_hi[up], arg_hi[up] = va[up], a[up] + s
        best_lo[dn], arg_lo[dn] = vb[dn], b[dn] + s
    idx = np.unique(np.concatenate([arg_hi, arg_lo]))
    return pts[idx]


CELL_MIN_POINTS = 20000  # from this many points, the extremes are found cell by cell (_extreme_index_cells)


def _dots(d, x, y, z, outer=False):
    """d . (x, y, z) summed left to right, as the compiled bb_extremes does (not a matrix product,
    whose order of sums is BLAS's), so that NumPy and the library pick the same points."""
    if outer:
        return d[:, :1] * x[None, :] + d[:, 1:2] * y[None, :] + d[:, 2:] * z[None, :]
    return d[:, 0] * x + d[:, 1] * y + d[:, 2] * z


def _cells(pts, lo, span, res, parent=None):
    """Points sorted into a res^3 grid: (order, starts, counts, box min, box max) per occupied cell.
    With ``parent`` (cell ids of a coarser grid), cells are sorted within their parent first."""
    q = np.minimum((pts - lo) * (res / span), res - 1).astype(np.int64)
    cid = (q[:, 0] * res + q[:, 1]) * res + q[:, 2]
    if parent is not None:
        cid = parent * (res ** 3) + cid
    order = np.argsort(cid, kind='stable')
    cs = cid[order]
    starts = np.r_[0, np.nonzero(np.diff(cs))[0] + 1]
    counts = np.diff(np.r_[starts, len(pts)])
    ps = pts[order]
    return order, cs, starts, counts, np.minimum.reduceat(ps, starts, axis=0), np.maximum.reduceat(ps, starts, axis=0)


def _expand(starts, counts):
    """For runs (start, count): (run index of each element, element index)."""
    tot = int(counts.sum())
    run = np.repeat(np.arange(len(counts)), counts)
    return run, np.repeat(starts - np.r_[0, np.cumsum(counts)[:-1]], counts) + np.arange(tot)


def _extreme_index_cells(pts, d):
    """The indices of the points furthest out along each direction of ``d`` and against it, as
    `_extremes` finds them over every point, from far fewer products (2026-11-30: the products of
    every point with every direction were most of a smallest box's time, 0.5 s for 170 k points).
    The points are sorted into coarse cells, each split into finer ones; a cell's box bounds what
    any of its points can reach along a direction, so per direction only the coarse cells, then the
    fine cells in them, that can reach past a point already known are searched."""
    m = len(pts)
    lo = pts.min(axis=0)
    span = np.maximum(pts.max(axis=0) - lo, 1e-30)
    eps = 1e-9 * float(span.max())
    rc = int(np.clip(round((m / 300.0) ** (1.0 / 3.0)), 3, 24))
    q = np.minimum((pts - lo) * (rc / span), rc - 1).astype(np.int64)
    coarse = (q[:, 0] * rc + q[:, 1]) * rc + q[:, 2]
    order, cs, starts, counts, bmin, bmax = _cells(pts, lo, span, 4 * rc, parent=coarse)
    ps = pts[order]
    par = cs[starts] // ((4 * rc) ** 3)                  # each fine cell's coarse cell (fine cells sorted by it)
    pstart = np.r_[0, np.nonzero(np.diff(par))[0] + 1]   # the fine cells of each occupied coarse cell
    pcount = np.diff(np.r_[pstart, len(par)])
    cmin = np.minimum.reduceat(bmin, pstart, axis=0)
    cmax = np.maximum.reduceat(bmax, pstart, axis=0)
    fctr, fhalf = 0.5 * (bmin + bmax), 0.5 * (bmax - bmin)
    ad = np.abs(d)
    # a real point near each coarse cell's outside: the far ends of its fine cells' boxes are not
    # points, so take the point of each coarse cell furthest along each axis
    cell_of = np.repeat(np.arange(len(pstart)), np.add.reduceat(counts, pstart))
    reps = []
    for b, f in ((cmin, np.minimum), (cmax, np.maximum)):
        for a in range(3):
            hit = np.nonzero(ps[:, a] == b[cell_of, a])[0]
            _, first = np.unique(cell_of[hit], return_index=True)
            reps.append(hit[first])
    reps = ps[np.unique(np.concatenate(reps))]
    c_up = d @ (0.5 * (cmin + cmax)).T
    c_reach = ad @ (0.5 * (cmax - cmin)).T
    r_proj = d @ reps.T
    out = []
    big = np.iinfo(np.int64).max
    for sign in (1.0, -1.0):
        low = (sign * r_proj).max(axis=1)
        di, ci = np.nonzero(sign * c_up + c_reach >= low[:, None] - eps)      # (direction, coarse cell)
        run, fi = _expand(pstart[ci], pcount[ci])                             # its fine cells
        fd = di[run]
        up = sign * np.einsum('ij,ij->i', d[fd], fctr[fi]) + np.einsum('ij,ij->i', ad[fd], fhalf[fi])
        keep = up >= low[fd] - eps
        fd, fi, up = fd[keep], fi[keep], up[keep]
        # a tighter known point: the points of each direction's most promising fine cell
        fb = np.r_[0, np.nonzero(np.diff(fd))[0] + 1]
        seg = np.repeat(np.arange(len(fb)), np.diff(np.r_[fb, len(fd)]))
        top = np.nonzero(up >= np.maximum.reduceat(up, fb)[seg])[0]
        top = top[np.r_[True, np.diff(fd[top]) != 0]]
        run, idx = _expand(starts[fi[top]], counts[fi[top]])
        np.maximum.at(low, fd[top][run], sign * _dots(d[fd[top][run]], ps[idx, 0], ps[idx, 1], ps[idx, 2]))
        keep = up >= low[fd] - eps
        fd, fi = fd[keep], fi[keep]
        run, idx = _expand(starts[fi], counts[fi])                            # their points
        dd = fd[run]
        val = sign * _dots(d[dd], ps[idx, 0], ps[idx, 1], ps[idx, 2])
        bounds = np.r_[0, np.nonzero(np.diff(dd))[0] + 1]
        best = np.maximum.reduceat(val, bounds)
        seg = np.repeat(np.arange(len(bounds)), np.diff(np.r_[bounds, len(dd)]))
        # (ties: the first point, as argmax does)
        out.append(np.minimum.reduceat(np.where(val >= best[seg], order[idx], big), bounds))
    return np.unique(np.concatenate(out))


def _hull(points, faces=False):
    return _hull_core(_extremes(np.asarray(points, dtype=np.float64), axes=True), with_faces=faces)


def _hull_core(pts, with_faces=False):
    """Convex hull of a part: (vertices (k, 3), outward face normals (f, 3),
    face areas (f,)).  Made from the part's extreme points (see
    ``_extremes``), incrementally: what it is for is choosing an
    orientation, and the final box is measured on all points."""
    span = float(np.ptp(pts, axis=0).max()) if len(pts) else 0.0
    eps = 1e-9 * max(span, 1e-30)
    if len(pts) < 4 or span <= 0.0:
        raise ValueError("the part is flat or empty")
    # a first tetrahedron of points far apart
    i0 = int(np.argmin(pts[:, 0]))
    i1 = int(np.argmax(np.linalg.norm(pts - pts[i0], axis=1)))
    line = pts[i1] - pts[i0]
    i2 = int(np.argmax(np.linalg.norm(np.cross(pts - pts[i0], line), axis=1)))
    nrm0 = np.cross(line, pts[i2] - pts[i0])
    i3 = int(np.argmax(np.abs((pts - pts[i0]) @ nrm0)))
    if abs(float((pts[i3] - pts[i0]) @ nrm0)) <= eps * float(np.linalg.norm(nrm0)):
        raise ValueError("the part is flat")
    inside = pts[[i0, i1, i2, i3]].mean(axis=0)
    try:
        from .native import hull as _native, quickhull as _quick
        got = _quick(pts, (i0, i1, i2, i3), inside, eps)
        if got is None:
            got = _native(pts, (i0, i1, i2, i3), inside, eps)
    except ImportError:
        got = None
    if got is not None:
        return _hull_result(pts, got[0], got[1], with_faces)
    # faces as rows of arrays (a removed face is marked dead), so that which faces a point sees is
    # one product, not a Python loop over every face (2026-11-30: 1.2 s -> 0.2 s); the faces kept,
    # and their order, are those of the list this replaced
    cap = 256
    F = np.zeros((cap, 3), np.int64)
    N = np.zeros((cap, 3))
    C = np.zeros(cap)
    alive = np.zeros(cap, bool)
    count = [0]

    P = pts.tolist()
    ins = inside.tolist()

    def add(a, b, c):
        # (plain floats: numpy's per-call overhead was most of the hull's time)
        nonlocal F, N, C, alive, cap
        pa, pb, pc = P[a], P[b], P[c]
        u0, u1, u2 = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
        v0, v1, v2 = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
        n0, n1, n2 = u1 * v2 - u2 * v1, u2 * v0 - u0 * v2, u0 * v1 - u1 * v0
        if n0 * (pa[0] - ins[0]) + n1 * (pa[1] - ins[1]) + n2 * (pa[2] - ins[2]) < 0.0:
            b, c = c, b
            n0, n1, n2 = -n0, -n1, -n2
        ln = math.sqrt(n0 * n0 + n1 * n1 + n2 * n2)
        if ln > 0:
            n0, n1, n2 = n0 / ln, n1 / ln, n2 / ln
        if count[0] == cap:
            cap *= 2
            F = np.resize(F, (cap, 3))
            N = np.resize(N, (cap, 3))
            C = np.resize(C, cap)
            alive = np.concatenate([alive, np.zeros(cap - len(alive), bool)])
        j = count[0]
        F[j] = (a, b, c)
        N[j] = (n0, n1, n2)
        C[j] = n0 * pa[0] + n1 * pa[1] + n2 * pa[2]
        alive[j] = True
        count[0] += 1

    for f in ((i0, i1, i2), (i0, i1, i3), (i0, i2, i3), (i1, i2, i3)):
        add(*f)
    for p in range(len(pts)):
        if p in (i0, i1, i2, i3):
            continue
        q = pts[p]
        m = count[0]
        # (summed left to right, as the compiled hull does: not BLAS's order)
        seen = np.nonzero(alive[:m] & ((N[:m, 0] * q[0] + N[:m, 1] * q[1] + N[:m, 2] * q[2]) - C[:m] > eps))[0]
        if not len(seen):
            continue
        edges = {}
        for a, b, c in F[seen].tolist():
            for e in ((a, b), (b, c), (c, a)):
                if (e[1], e[0]) in edges:
                    del edges[(e[1], e[0])]
                else:
                    edges[e] = True
        alive[seen] = False
        for a, b in edges:
            add(a, b, p)
    keep = np.nonzero(alive[:count[0]])[0]
    return _hull_result(pts, F[keep].copy(), N[keep].copy(), with_faces)


def _hull_result(pts, tri, nrm, with_faces):
    area = 0.5 * np.linalg.norm(np.cross(pts[tri[:, 1]] - pts[tri[:, 0]], pts[tri[:, 2]] - pts[tri[:, 0]]), axis=1)
    used = np.unique(tri)
    if with_faces:
        return pts[used], nrm, area, np.searchsorted(used, tri)
    return pts[used], nrm, area


_CORNERS = {}


def _corners(tri):
    """The triangles' corners sorted by vertex: (order, sorted vertex, start of each vertex's run),
    kept for the last mesh (`_silhouettes` is asked for it batch after batch)."""
    key = (id(tri), tri.shape)
    got = _CORNERS.get(key)
    if got is None or got[0] is not tri:
        v = tri.ravel()
        order = np.argsort(v, kind='stable')
        vs = v[order]
        got = (tri, order, vs, np.r_[0, np.nonzero(np.diff(vs))[0] + 1])
        _CORNERS.clear()
        _CORNERS[key] = got
    return got[1:]


def _silhouettes(nrm, tri, k, dirs, tol=1e-9):
    """(k, directions) bool: the hull vertices on the outline seen along each direction (a face
    on each side of it). A rectangle around the shadow only ever touches those, so the angle
    search can skip the rest (the same areas, from a tenth of the points)."""
    s = nrm @ np.asarray(dirs).T
    order, vs, starts = _corners(tri)
    vals = np.ascontiguousarray(s.T[:, order // 3])         # (directions in rows: contiguous reductions)
    mn = np.minimum.reduceat(vals, starts, axis=1)
    mx = np.maximum.reduceat(vals, starts, axis=1)
    out = np.zeros((k, len(dirs)), bool)
    out[vs[starts]] = ((mn <= tol) & (mx >= -tol)).T
    return out


def _directions(nrm, area, limit):
    """Distinct directions among face normals (to about a degree), the ones
    with the most area first."""
    key = np.round(nrm * 60.0).astype(np.int64) + 64
    # (one integer per row, in the order np.unique(axis=0) sorts the rows, and far quicker)
    _, inv = np.unique((key[:, 0] * 256 + key[:, 1]) * 256 + key[:, 2], return_inverse=True)
    inv = inv.ravel()
    tot = np.bincount(inv, weights=area)
    vec = np.stack([np.bincount(inv, weights=area * nrm[:, c]) for c in range(3)], axis=1)
    vec /= np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-30)
    order = np.argsort(-tot)[:limit]
    return vec[order], tot[order]


def _basis(n):
    """Two unit vectors that make (u, v, n) a right-handed frame."""
    a = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(a, n)
    u /= np.linalg.norm(u)
    return u, np.cross(n, u)


def _min_rect(p2):
    """The angle at which a 2-D point set has the smallest bounding rectangle,
    and that area.  (The best angle is that of an edge of the convex hull;
    a fine search over a quarter turn finds it closely enough.)"""
    def areas(angles):
        c, s = np.cos(angles), np.sin(angles)
        x = p2[:, :1] * c + p2[:, 1:] * s
        y = -p2[:, :1] * s + p2[:, 1:] * c
        return (x.max(axis=0) - x.min(axis=0)) * (y.max(axis=0) - y.min(axis=0))
    a = np.linspace(0.0, 0.5 * math.pi, 91)
    best = a[np.argmin(areas(a))]
    a = best + np.linspace(-math.radians(1.0), math.radians(1.0), 81)
    ar = areas(a)
    k = int(np.argmin(ar))
    return float(a[k]), float(ar[k])


def _frame(n, hv):
    """Rows (u, v, n): n, and in its plane the directions of the smallest
    rectangle around the points ``hv``."""
    u, v = _basis(n)
    ang, _ = _min_rect(np.stack([hv @ u, hv @ v], axis=1))
    c, s = math.cos(ang), math.sin(ang)
    return np.array([c * u + s * v, -s * u + c * v, n])


def rotation_min_height(points):
    """A rotation (3, 3) that makes the part as low as possible: a face of its
    hull on the floor, and its footprint turned to the smallest rectangle."""
    hv, nrm, area = hull(points)
    dirs, _ = _directions(nrm, area, 100000)
    proj = hv @ dirs.T
    width = proj.max(axis=0) - proj.min(axis=0)
    n = dirs[int(np.argmin(width))]
    F = _frame(n, hv)
    F[2] = -n                     # (that face down: its outward normal points to the floor)
    F[1] = np.cross(F[2], F[0])   # keep it a rotation
    return F


def shadow_areas(dirs, nrm, area):
    """The area of a convex hull's shadow (its projection) along each direction: for a convex body,
    half the sum over its faces of |n . d| times the face's area. (k,) for dirs (k, 3)."""
    return 0.5 * np.abs(np.asarray(dirs, float) @ np.asarray(nrm, float).T) @ np.asarray(area, float)


def _sphere(n):
    """n directions spread evenly over the sphere (a Fibonacci lattice)."""
    i = np.arange(n) + 0.5
    z = 1.0 - 2.0 * i / n
    r = np.sqrt(np.maximum(0.0, 1.0 - z * z))
    t = math.pi * (3.0 - math.sqrt(5.0)) * i
    return np.stack([r * np.cos(t), r * np.sin(t), z], axis=1)


def rotation_min_shadow(points, samples=4000):
    """A rotation (3, 3) that gives the part the smallest footprint seen from above (its shadow on the
    floor): the direction along which its hull's projection is smallest turned upright, of its two
    sides the one with more flat area to stand on facing down, and the footprint turned to its
    smallest rectangle. Tried over the hull's face normals and an even spread of directions."""
    hv, nrm, area = hull(points)
    cand = np.concatenate([nrm, _sphere(samples)])
    k = int(np.argmin(shadow_areas(cand, nrm, area)))
    n = cand[k] / np.linalg.norm(cand[k])
    # stand on the side with more area facing down (within about 8 degrees)
    up = float(area[nrm @ n > 0.99].sum())
    down = float(area[nrm @ n < -0.99].sum())
    if up > down:
        n = -n
    F = _frame(n, hv)
    F[2] = -n                     # (that side down)
    F[1] = np.cross(F[2], F[0])
    return F


_CACHE = {}
_CACHE_SIZE = 16


def _digest(points):
    """A key for the memo: shape, a checksum of the bytes and the sum (2026-12-01: SHA-1 was a
    tenth of a smallest box's time on a large part; this is plenty for the last few meshes)."""
    import zlib
    a = np.ascontiguousarray(points, dtype=np.float64)
    return (a.shape, zlib.crc32(a.data), float(a.sum()))


def _key(points, tag, digest=None):
    return (tag,) + (digest or _digest(points))


def rotation_min_volume(points, with_hull=False):
    """A rotation that makes the part's bounding box smallest; of its three
    sides the shortest is put upright (lowest too).  Remembered for the last
    few point sets (the box pass and the search's frames ask for the same part).
    With ``with_hull``, also the hull's vertices (its box is the part's, nearly)."""
    digest = _digest(points)
    key = _key(points, 'vol', digest)
    got = _CACHE.get(key)
    if got is None:
        got = _rotation_min_volume(points, digest)
        if len(_CACHE) >= _CACHE_SIZE:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = got
    if with_hull:
        return got.copy(), _hull_faces(points, digest)[0]
    return got.copy()


def hull(points):
    """``_hull`` remembered for the last few point sets: (vertices, normals, areas)."""
    return _hull_faces(points)[:3]


def _hull_faces(points, digest=None):
    key = _key(points, 'hull', digest)
    got = _CACHE.get(key)
    if got is None:
        got = _hull(points, faces=True)
        if len(_CACHE) >= _CACHE_SIZE:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = got
    return got


def _bases(N):
    """`_basis` for every row of N: (U, V)."""
    A = np.where((np.abs(N[:, 0]) < 0.9)[:, None], np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]))
    U = np.cross(A, N)
    U /= np.linalg.norm(U, axis=1)[:, None]
    return U, np.cross(N, U)


def _frames(dirs, hv, sil, group=64):
    """`_frame` for every direction at once, each on its silhouette's points: (k, 3, 3). The same
    sums in the same order, so the same frames (2026-11-30: 400 calls were a quarter of a smallest
    box's time)."""
    U, V = _bases(dirs)
    out = np.empty((len(dirs), 3, 3))
    A1 = np.linspace(0.0, 0.5 * math.pi, 91)
    A2 = np.linspace(-math.radians(1.0), math.radians(1.0), 81)
    cnt = sil.sum(axis=0)
    by_size = np.argsort(cnt, kind='stable')            # (groups of like sizes: little padding)
    for g in range(0, len(dirs), group):
        js = by_size[g:g + group]
        k = int(cnt[js].max())
        # each direction's silhouette points, padded with its first one (it changes no max or min)
        idx = np.zeros((len(js), k), np.int64)
        for r, j in enumerate(js):
            w = np.flatnonzero(sil[:, j])
            idx[r, :len(w)] = w
            idx[r, len(w):] = w[0]
        P = hv[idx]                                          # (g, k, 3)
        px = np.einsum('gkc,gc->gk', P, U[js], optimize=False)[..., None]
        py = np.einsum('gkc,gc->gk', P, V[js], optimize=False)[..., None]

        def areas(ang):                                      # ang (g, a)
            c, s_ = np.cos(ang)[:, None, :], np.sin(ang)[:, None, :]
            x = px * c + py * s_
            y = -px * s_ + py * c
            return (x.max(axis=1) - x.min(axis=1)) * (y.max(axis=1) - y.min(axis=1))
        a1 = np.broadcast_to(A1, (len(js), len(A1)))
        best = A1[np.argmin(areas(a1), axis=1)]
        a2 = best[:, None] + A2[None, :]
        ang = a2[np.arange(len(js)), np.argmin(areas(a2), axis=1)]
        c, s_ = np.cos(ang)[:, None], np.sin(ang)[:, None]
        out[js, 0] = c * U[js] + s_ * V[js]
        out[js, 1] = -s_ * U[js] + c * V[js]
        out[js, 2] = dirs[js]
    return out


def _edges(tri):
    """The hull's edges (e, 2) and the two faces on either side of each (e, 2); None unless every
    edge has exactly two faces (a closed hull)."""
    a = tri.ravel()
    b = tri[:, [1, 2, 0]].ravel()
    face = np.repeat(np.arange(len(tri)), 3)
    key = np.minimum(a, b) * (int(tri.max()) + 1) + np.maximum(a, b)
    o = np.argsort(key, kind='stable')
    ks = key[o]
    if len(o) % 2 or not np.array_equal(ks[0::2], ks[1::2]) or (len(o) > 2 and np.any(ks[2::2] == ks[1:-1:2])):
        return None
    first, second = o[0::2], o[1::2]
    return (np.ascontiguousarray(np.stack([a[first], b[first]], 1)),
            np.ascontiguousarray(np.stack([face[first], face[second]], 1)))


SIDE_TOL = 1e-9          # a face counts as turned toward a direction above this (n . d)


def _box_dirs_numpy(hv, ev, ef, nrm, dirs, bound, tol=SIDE_TOL, group=24):
    """`native.box_dirs` in NumPy: per direction (in the order given), the smallest rectangle around
    the shadow, tried at the angle of every outline edge (one side of the smallest rectangle lies on
    an edge of the outline), over the outline's vertices. Stops once a direction's bound passes the
    best volume. (frames, volumes, how many measured)."""
    U, V = _bases(dirs)
    out = np.zeros((len(dirs), 3, 3))
    vols = np.full(len(dirs), np.inf)
    E = hv[ev[:, 1]] - hv[ev[:, 0]]
    done = 0
    while done < len(dirs):
        if np.isfinite(vols).any() and bound[done] > vols.min() * (1.0 + 1e-9):
            break
        sl = slice(done, min(done + group, len(dirs)))
        D, Ug, Vg = dirs[sl], U[sl], V[sl]
        g = len(D)
        front = (nrm @ D.T) > tol
        sil = front[ef[:, 0]] != front[ef[:, 1]]                     # (edges, g): the outline
        ex, ey = E @ Ug.T, E @ Vg.T
        ln = np.hypot(ex, ey)
        ok = sil & (ln > 0)
        ln = np.where(ln > 0, ln, 1.0)
        cx, cy = ex / ln, ey / ln
        on = np.zeros((len(hv), g), bool)
        ri, ci = np.nonzero(sil)
        on[ev[ri, 0], ci] = True
        on[ev[ri, 1], ci] = True
        px, py = hv @ Ug.T, hv @ Vg.T
        ie = np.zeros((g, max(1, int(ok.sum(0).max()))), np.int64)
        iv = np.zeros((g, max(1, int(on.sum(0).max()))), np.int64)
        for j in range(g):                                            # (padded with a repeat)
            w = np.flatnonzero(ok[:, j])
            ie[j, :len(w)] = w
            ie[j, len(w):] = w[0] if len(w) else 0
            w = np.flatnonzero(on[:, j])
            iv[j, :len(w)] = w
            iv[j, len(w):] = w[0] if len(w) else 0
        gj = np.arange(g)[:, None]
        C, S = cx[ie, gj], cy[ie, gj]
        X, Y = px[iv, gj], py[iv, gj]
        xr = C[:, :, None] * X[:, None, :] + S[:, :, None] * Y[:, None, :]
        yr = -S[:, :, None] * X[:, None, :] + C[:, :, None] * Y[:, None, :]
        area = (xr.max(2) - xr.min(2)) * (yr.max(2) - yr.min(2))
        b = np.argmin(area, 1)
        r = np.arange(g)
        c, s_ = C[r, b][:, None], S[r, b][:, None]
        out[sl, 0] = c * Ug + s_ * Vg
        out[sl, 1] = -s_ * Ug + c * Vg
        out[sl, 2] = D
        w = hv @ D.T
        vols[sl] = area[r, b] * (w.max(0) - w.min(0))
        done += g
    # keep exactly the directions the compiled search measures (it stops at the first direction
    # whose bound passes the best so far), so both offer the same candidates
    best = np.minimum.accumulate(np.r_[np.inf, vols[:-1]])
    stop = np.flatnonzero(bound > best * (1.0 + 1e-9))
    if len(stop):
        vols[stop[0]:] = np.inf
        done = int(stop[0])
    return out, vols, done


def _principal(points):
    """The principal axes (rows) of the points (of every few of them on a large part: the same axes
    to a fraction of a degree, in a fraction of the time)."""
    q = points[::max(1, len(points) // 20000)]
    q = q - q.mean(axis=0)
    return np.linalg.eigh(q.T @ q)[1].T[::-1].copy()


def _rotation_min_volume(points, digest=None):
    hv, nrm, area, tri = _hull_faces(points, digest)
    dirs, _ = _directions(nrm, area, MAX_NORMALS)
    got, E = None, _edges(tri)
    if E is not None:
        from . import native
        got = native.box_dirs(hv, E[0], E[1], nrm, area, dirs, SIDE_TOL)
        if got is None:
            # A box on direction n is at least the hull's width along n times the area of its
            # shadow (the rectangle holds the shadow): directions are measured from the lowest such
            # bound up, and the rest skipped once their bound passes the best box (2026-11-30).
            proj = hv @ dirs.T
            lower = (proj.max(axis=0) - proj.min(axis=0)) * (0.5 * np.abs(nrm @ dirs.T).T @ area)
            order = np.argsort(lower, kind='stable')
            F_, v_, n_ = _box_dirs_numpy(hv, E[0], E[1], nrm, dirs[order], lower[order])
            got = (np.empty_like(F_), np.empty_like(v_), n_)
            got[0][order], got[1][order] = F_, v_
    if got is not None:
        Fs, vols = got[0], got[1]
    else:                                                    # (an open hull: the angle search)
        Fs = _frames(dirs, hv, _silhouettes(nrm, tri, len(hv), dirs))
        p = np.matmul(hv[None], Fs.transpose(0, 2, 1))
        vols = (p.max(axis=1) - p.min(axis=1)).prod(axis=1)
    # Also the principal axes (what other tools call an oriented box; best for round parts, whose
    # hull faces only approximate their axis) and the part's own axes (a part already square). The
    # best few are measured on every point (compiled: one pass, a few ms): the hull is made of
    # extreme points along sampled directions, and the box tightest on it is not always the
    # tightest on the part.
    cands = [Fs[j] for j in np.argsort(vols, kind='stable')[:3] if np.isfinite(vols[j])]
    try:
        cands.append(_principal(np.asarray(points, dtype=np.float64)))
    except np.linalg.LinAlgError:
        pass
    cands.append(np.eye(3))
    from . import native
    P = np.asarray(points, dtype=np.float64)
    ext = native.box_extents(P, np.stack(cands))
    if ext is None:
        ext = []
        for F in cands:
            p = P @ F.T
            ext.append(p.max(axis=0) - p.min(axis=0))
    best = None
    for F, e in zip(cands, ext):                             # (the first of near ties)
        vol = float(np.prod(e))
        if best is None or vol < best[0] * (1.0 - 1e-9):
            best = (vol, F)
    F = best[1].copy()
    p = hv @ F.T
    ext = p.max(axis=0) - p.min(axis=0)
    F = F[np.argsort(-ext)]       # longest along X, shortest along Z
    if np.linalg.det(F) < 0.0:
        F[1] = -F[1]
    return F
