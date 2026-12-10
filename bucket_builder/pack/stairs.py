# SPDX-License-Identifier: GPL-3.0-or-later
"""Stair-Stepping Lines: where the printer's layers will show as steps on a part's surface (the owner's
colleagues, 2026-12-09: "you need the printer's layer height and the geometry; essentially drawing
topography lines, but only where they're spaced beyond a certain threshold, since they become less
visible when densely spaced and invisible when stacked as on a vertical surface").

On a face whose normal makes the angle a with the vertical, two neighboring layer planes cut the
surface `layer / sin(a)` apart: a vertical wall shows them a layer apart (invisible), a face a few
degrees off flat shows them far apart (the steps of PQ-09). So: the triangles where that spacing is
over the threshold (found once per mesh and turn), then the lines where the layer planes cut them,
for where the part sits (the planes are the printer's: z = floor + k * layer). NumPy only.
"""

import numpy as np

MAX_SEGMENTS = 400_000        # per part: beyond this the lines would be a fill, not lines


def steep_enough(verts, tris, L, layer, spacing):
    """The triangles of the mesh posed by the 3 x 3 L (corners (m, 3, 3), float64) on which neighboring
    layer lines lie more than `spacing` apart (same units as `layer`)."""
    V = np.asarray(verts, float) @ np.asarray(L, float).T
    T = V[np.asarray(tris)]
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ln = np.sqrt(np.einsum('ij,ij->i', n, n))
    ok = ln > 1e-12
    s = np.zeros(len(T))
    s[ok] = np.sqrt(np.maximum(0.0, 1.0 - (n[ok, 2] / ln[ok]) ** 2))    # sin of the angle off flat
    keep = ok & (s * spacing < layer)
    return T[keep]


def segments(T, dz, floor, layer, cap=MAX_SEGMENTS):
    """Where the layer planes z = floor + k * layer cut the triangles T raised by dz: (n, 2, 3) segments
    (in T's frame, not raised). At most `cap` of them (the first triangles'), so a huge part never
    stalls the viewport."""
    if not len(T):
        return np.zeros((0, 2, 3))
    z = T[..., 2] + dz
    lo = np.ceil((z.min(1) - floor) / layer)
    hi = np.floor((z.max(1) - floor) / layer)
    cnt = np.maximum(hi - lo + 1, 0).astype(np.int64)
    if cnt.sum() > cap:
        keep = np.cumsum(cnt) <= cap
        T, z, lo, cnt = T[keep], z[keep], lo[keep], cnt[keep]
    tot = int(cnt.sum())
    if not tot:
        return np.zeros((0, 2, 3))
    idx = np.repeat(np.arange(len(T)), cnt)
    start = np.repeat(np.cumsum(cnt) - cnt, cnt)
    k = lo[idx] + (np.arange(tot) - start)
    h = floor + k * layer
    d = z[idx] - h[:, None]                               # (tot, 3): above the plane where > 0
    up = d > 0
    P = T[idx]
    out = np.zeros((tot, 2, 3))
    found = np.zeros(tot, np.int64)
    for a, b in ((0, 1), (1, 2), (2, 0)):
        x = up[:, a] != up[:, b]
        da, db = d[x, a], d[x, b]
        t = (da / (da - db))[:, None]
        pt = P[x, a] + t * (P[x, b] - P[x, a])
        j = found[x]
        rows = np.nonzero(x)[0]
        sel = j < 2
        out[rows[sel], j[sel]] = pt[sel]
        found[rows] += 1
    ok = found == 2
    return out[ok]
