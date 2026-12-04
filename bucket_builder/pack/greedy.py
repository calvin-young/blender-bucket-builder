# SPDX-License-Identifier: GPL-3.0-or-later
"""Greedy placement, the fast tier of the solvers (docs/AUTOPACK.md §8.2).

Parts go in by tier, then largest first; copies of a part one after the
other.  For every allowed orientation the coarse grid gives all feasible
offsets at once; the lowest few are refined at full resolution (moved down,
then back, then left, a cell at a time, while they fit) and scored:

    score = height of the part's bottom (mm)
            + layer_weight * sum over layers of max(0, density - layer_cap)^2

subject to the 3D density limit, which is a lower bound on the packed
height: with V placed, a new part of volume v must leave the build at least
(V + v) / (area * max_density) high.
"""

import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import metrics, stop, voxel
from .bucket import Bucket
from .problem import Placement, Result, extreme_points, orientations

CLOUD_FROM = 200_000          # triangles: larger meshes that turn are voxelized from a cloud
CLOUD_MAX_CELLS = 300_000_000  # local cells: beyond this the cloud's grid is too big


class _Pose:
    """A part in one orientation, ready to place."""
    __slots__ = ('A', 'grid', 'profile', 'volume', 'z_lo', 'z_hi', 'key', 'same_as', 'penalty')


def _open(mesh):
    _, openness = metrics.mesh_stats(mesh)
    return openness > metrics.OPEN_TOL


# Pinned parts voxelized once: Jiggle's re-seating packs one part at a time
# into the same build, where every other part is pinned again each time
# (0.5 s each for parts of 200 k triangles).  Keyed by mesh, matrix, origin
# and cell; the grids are only read.
PIN_CACHE_SIZE = 512
_PIN_CACHE = {}


class Greedy:
    def __init__(self, parts, settings, threads=None):
        self.parts = parts
        self.s = settings
        self._poses = {}            # (part index, orientation index) -> _Pose
        self._pregrid = {}          # grids voxelized ahead, in threads, until pose() takes them
        self._orients = {}
        self._volume = {}
        self._close = {}
        self._sigs = {}
        self._clouds = {}
        self._soups = {}
        self._turn_base = {}        # part -> (orientation, grid) its quarter turns are made from
        self.pose_penalty = None    # (part, orientation) -> mm added to every score of that pose
        self.nudge = None           # (bucket, part, orientation, cell) -> cell: a last move of the choice
        self.wall_cost = None       # (bucket, pose, cell) -> mm added to that candidate's score (flat faces by a wall)
        self._extent = {}
        self.progress = (0, 0)
        self.cancel = False
        self.on_place = None          # called with the Result so far after every placement
        self.cap = False              # density limit instead of the settings' (None: none), for trial runs
        n = metrics.default_workers() if threads is None else threads
        self._pool = ThreadPoolExecutor(max_workers=n) if n > 1 else None

    # ------------------------------------------------------------ poses
    def _voxelize(self, i, A):
        part = self.parts[i]
        cloud = self._cloud(i)
        return voxel.voxelize(part.mesh.verts, part.mesh.tris, A, self.s.h, self.s.gap, self._close[i],
                              cloud=cloud, align='min', soup=None if cloud is not None else self._soup(i))

    def _prefetch(self, bucket, i, ks):
        """Voxelize the orientations of part i that will be needed and are not
        yet, side by side in the threads (most of a voxelization is NumPy
        work that releases the GIL).  pose() then takes the grids in order,
        so the result is the same as voxelizing one by one."""
        if self._pool is None:
            return
        todo = [k for k in ks if (i, k) not in self._poses and (i, k) not in self._pregrid
                and self._may_fit(bucket, i, k)]
        if len(todo) < 2:
            return
        self._part_volume(i)                      # (fills _close[i])
        if self._cloud(i) is None:
            self._soup(i)                         # (made once, before the threads share it)
        todo = [k for k in todo if self._turned_grid(i, self.orients(i)[k]) is None]
        if len(todo) < 2:
            return
        for k, g in zip(todo, self._pool.map(lambda A: self._voxelize(i, A), [self.orients(i)[k] for k in todo])):
            self._pregrid[(i, k)] = g
            stop.check()                          # (the threads' grids still to come are dropped)

    def _part_volume(self, i):
        if i not in self._volume:
            vol, openness = metrics.mesh_stats(self.parts[i].mesh)
            self._volume[i] = abs(vol)
            self._close[i] = self.parts[i].close_cells
            if self._close[i] is None:
                self._close[i] = 2 if openness > metrics.OPEN_TOL else 0
        return self._volume[i]

    def _cloud(self, i):
        """A surface cloud for a large mesh that is turned (made once, used
        by every orientation), or None."""
        part = self.parts[i]
        if part.mesh.nt < CLOUD_FROM or len(self.orients(i)) < 2:
            return None
        if i not in self._clouds:
            sigma = float(np.linalg.svd(np.asarray(part.base, float), compute_uv=False)[0])
            hl = voxel.cloud_cell(self.s.h, sigma)
            ext = (part.mesh.verts.max(0) - part.mesh.verts.min(0)) / hl
            self._clouds[i] = None if float(np.prod(ext + 2)) > CLOUD_MAX_CELLS else \
                voxel.Cloud(part.mesh.verts, part.mesh.tris, hl)
        return self._clouds[i]

    def _soup(self, i):
        """The part's triangles cut short once, for all its orientations
        (voxel.Soup), or None for a part with one orientation."""
        if i not in self._soups:
            part = self.parts[i]
            self._soups[i] = None
            if len(self.orients(i)) > 1:
                sp = voxel.Soup(part.mesh.verts, part.mesh.tris, part.base, self.s.h)
                self._soups[i] = sp if sp.ok else None
        return self._soups[i]

    def orients(self, i):
        if i not in self._orients:
            self._orients[i] = orientations(self.parts[i], self.s.z_step)
            self._n_base = getattr(self, '_n_base', {})
            self._n_base[i] = len(self._orients[i])
        return self._orients[i]

    def add_orientations(self, i, extra):
        """Orientations beyond the mode's set (the job's turned probes), in
        the order given: `extra` is the whole list so far, so that every
        process numbers them alike.  Returns their indices."""
        o = self.orients(i)
        n0 = self._n_base[i]
        for A in extra[len(o) - n0:]:
            o.append(np.asarray(A, float))
        return list(range(n0, n0 + len(extra)))

    def pose(self, i, k):
        key = (i, k)
        p = self._poses.get(key)
        if p is not None:
            return p
        part = self.parts[i]
        A = self.orients(i)[k]
        s = self.s
        vol = self._part_volume(i) * abs(np.linalg.det(A))
        cloud = self._cloud(i)
        g = self._turned_grid(i, A)
        if g is None:
            g = self._pregrid.pop(key, None)
        if g is None:
            g = self._voxelize(i, A)
            if g.solid.size >= self.TURN_FROM:
                self._turn_base.setdefault(i, (np.asarray(A, float), g))
        p = _Pose()
        p.A = A
        p.grid = g
        p.volume = vol
        nz = g.shape[2]
        if self._cloud(i) is None:
            # exact volume per band of h, from the grid's cell 0
            M = np.eye(4)
            M[:3, :3] = A
            M[:3, 3] = -g.origin
            r = metrics.measure_parts([('p', part.mesh, M)], [0, 0, 0], [1, 1, nz * s.h], band=s.h,
                                      nbands=nz)[0]
            p.profile = np.maximum(np.diff(r.bounds), 0.0)
            p.z_lo = float(r.lo[2])            # exact extent, from cell 0's corner
            p.z_hi = float(r.hi[2])
        else:
            # a large mesh: the profile from the solid cells, scaled to the
            # exact volume (a pass over all triangles per orientation would
            # cost more than the search); the extent from the vertices
            cnt = g.solid.sum(axis=(0, 1)).astype(np.float64)
            p.profile = cnt * (vol / max(cnt.sum(), 1.0))
            z = extreme_points(part.mesh) @ A[2]
            p.z_lo = float(z.min()) - g.origin[2]
            p.z_hi = float(z.max()) - g.origin[2]
        p.key = ('pose', id(self), i, k)
        p.penalty = float(self.pose_penalty(i, k)) if self.pose_penalty is not None else 0.0
        # an orientation whose grids are those of an earlier one (a symmetric
        # part turned onto itself) is not searched again
        p.same_as = None
        sig = self._shape_sig(i, A)
        if sig is None:
            sig = (g.shape, g.solid.tobytes())        # (the origin does not matter to the search)
        seen = self._sigs.setdefault(i, {})
        if sig in seen:
            p.same_as = seen[sig]
        else:
            seen[sig] = k
        self._poses[key] = p
        return p

    TURN_FROM = 1_500_000     # cells: a grid this large is voxelized once; its quarter turns are made from it

    def _turned_grid(self, i, A):
        """A large part's grid in orientation A made from the grid of its
        first orientation, when A is that one turned by quarter turns about
        the axes (free rotation: always): its arrays permuted and flipped,
        no voxelizing (a large part cost seconds per orientation).  The
        cells are still a superset of the part, but on a flipped axis the
        part's lowest point is no longer at the bottom of its lowest cell:
        up to a cell of slack there, which the exact compaction takes back
        sideways."""
        base = self._turn_base.get(i)
        if base is None:
            return None
        A0, g0 = base
        G = np.asarray(A, float) @ np.linalg.inv(A0)
        R = np.rint(G)
        if np.abs(G - R).max() > 1e-9 or not np.all(np.abs(R).sum(axis=1) == 1) or \
                not np.all(np.abs(R).sum(axis=0) == 1):
            return None
        axes = [int(np.nonzero(R[r])[0][0]) for r in range(3)]
        signs = [int(R[r, axes[r]]) for r in range(3)]
        solid = np.transpose(g0.solid, axes)
        kernel = np.transpose(g0.kernel, axes)
        origin = np.zeros(3)
        h = g0.h
        for r in range(3):
            j = axes[r]
            if signs[r] < 0:
                solid = np.flip(solid, r)
                kernel = np.flip(kernel, r)
                origin[r] = -(g0.origin[j] + g0.solid.shape[j] * h)
            else:
                origin[r] = g0.origin[j]
        return voxel.PartGrid(np.ascontiguousarray(solid), np.ascontiguousarray(kernel), origin, h, g0.gap,
                              g0.closed)

    def _shape_sig(self, i, A):
        """The posed vertex set, rounded and sorted (equal for two turns that
        map the part onto itself), or None for a large mesh."""
        V = np.asarray(self.parts[i].mesh.verts, float)
        if len(V) > 200_000:
            return None
        W = V @ np.asarray(A, float).T
        n = np.rint((W - W.min(axis=0)) * 1e4).astype(np.int64)      # (0.1 micrometre)
        return ('verts', n[np.lexsort(n.T[::-1])].tobytes())

    # ------------------------------------------------------------ one part
    def _top(self, bucket, p, b):
        return (b[2] - bucket.M) * bucket.h + p.z_hi

    def _bottom(self, bucket, p, b):
        return (b[2] - bucket.M) * bucket.h + p.z_lo

    def _need(self, bucket, p):
        """Lowest top this part may have (the density limit), mm above the floor."""
        cap = self.s.max_density if self.cap is False else self.cap
        if not cap:
            return -np.inf
        req = (bucket.volume + p.volume) / (bucket.area * cap)
        return req if bucket.height < req else -np.inf

    def _layer_penalty(self, bucket, p, b):
        s = self.s
        z0 = int(b[2] - bucket.M)
        prof = p.profile
        lo, hi = max(z0, 0), min(z0 + len(prof), len(bucket.profile))
        if hi <= lo:
            return 0.0
        cap = s.layer_cap * bucket.area * bucket.h
        before = bucket.profile[lo:hi]
        after = before + prof[lo - z0:hi - z0]
        norm = bucket.area * bucket.h
        ex_a = np.maximum(after - cap, 0.0) / norm
        ex_b = np.maximum(before - cap, 0.0) / norm
        return float((ex_a * ex_a).sum() - (ex_b * ex_b).sum())

    def _score(self, bucket, p, b):
        """Lowest bottom first; but raising the build costs too (a rod placed
        late would stand up in a gap on the floor rather than lie on top)."""
        sc = self._bottom(bucket, p, b) + self.s.layer_weight * self._layer_penalty(bucket, p, b)
        if self.s.overshoot_weight:
            sc += self.s.overshoot_weight * max(0.0, self._top(bucket, p, b) - bucket.height)
        return sc

    def _ok(self, bucket, p, b, need):
        return (bucket.in_range(p.grid, b) and self._top(bucket, p, b) >= need - 1e-9
                and bucket.fits(p.grid, b))

    def _refine(self, bucket, p, b, need):
        """Move down, back, left while the part still fits (b must fit)."""
        b = np.array(b, dtype=np.int64)
        limit = 6 * bucket.f + 8
        g = p.grid
        for _ in range(4):
            moved = False
            for ax in (2, 1, 0):
                room = int(b[ax] + g.s_lo[ax] - bucket.ilo[ax])         # cells to the wall
                if ax == 2 and need > -np.inf:
                    room = min(room, int(np.floor((self._top(bucket, p, b) - need) / bucket.h + 1e-9)))
                n = bucket.slide(g, b, ax, min(limit, room))
                if n > 0:
                    b[ax] -= n
                    moved = True
            if not moved:
                break
        return b

    def _phases(self, f):
        if self.s.phases > 1:
            half = f // 2
            return [(x, y, z) for x in (0, half) for y in (0, half) for z in (0, half)]
        return [(0, 0, 0)]

    def _coarse(self, bucket, p):
        return [(ph,) + tuple(bucket.coarse_feasible(p.grid, p.key, ph)) for ph in self._phases(bucket.f)]

    PRUNE = 2           # coarse blocks: a candidate this much above the best so far is not refined

    def _lowest(self, bucket, p, coarse):
        """The bottom (mm) of the lowest coarse candidate of a pose, or None."""
        f = bucket.f
        low = None
        for phase, mask, c0 in coarse:
            if mask is None:
                continue
            zs = np.nonzero(mask.any(axis=(0, 1)))[0]
            if zs.size:
                z = ((zs[0] + c0[2]) * f + phase[2] - bucket.M) * bucket.h + p.z_lo
                low = z if low is None else min(low, z)
        return low

    def _best_for_pose(self, bucket, p, need, coarse=None, cutoff=None):
        """Best (score, cell) of a pose; candidates whose bottom is more than
        PRUNE blocks above `cutoff` (the best score of other poses) are not
        refined: refining moves a part a few cells, not blocks."""
        s = self.s
        f = bucket.f
        best = None
        margin = self.PRUNE * f * bucket.h
        for phase, mask, c0 in (coarse if coarse is not None else self._coarse(bucket, p)):
            if mask is None or not mask.any():
                continue
            # the lowest coarse layers that hold candidates (the density
            # limit wants the top at least `need` high)
            cz_top = ((np.arange(mask.shape[2]) + c0[2]) * f + phase[2] - bucket.M) * bucket.h + p.z_hi
            zs = np.nonzero(mask.any(axis=(0, 1)))[0]
            if not zs.size:
                continue
            ok_z = zs[cz_top[zs] >= need - (f + 1) * bucket.h]
            zs = ok_z if ok_z.size else zs[-1:]
            got = []
            n = 0
            for z in zs:
                xy = np.argwhere(mask[:, :, z])
                got.append(np.column_stack([xy, np.full(len(xy), z)]))
                n += len(xy)
                if n >= s.candidates:
                    break
            idx = np.concatenate(got)
            b = (idx + c0) * f + np.array(phase)
            key = b[:, 2] * 1e6 + b[:, 1] * 1e3 + b[:, 0]
            k = min(s.candidates, len(key))
            pick = np.argpartition(key, k - 1)[:k]
            for j in pick[np.argsort(key[pick])]:
                stop.check()
                cand = b[j]
                lim = cutoff if best is None else (best[0] if cutoff is None else min(cutoff, best[0]))
                if lim is not None and self._bottom(bucket, p, cand) - margin > lim:
                    break                                    # (the others are higher still)
                if not self._ok(bucket, p, cand, need):
                    # the density limit may hold it up: lift it until it is met
                    lifted = cand.copy()
                    while self._top(bucket, p, lifted) < need - 1e-9:
                        lifted[2] += 1
                    if not (bucket.in_range(p.grid, lifted) and bucket.fits(p.grid, lifted)):
                        continue
                    cand = lifted
                cand = self._refine(bucket, p, cand, need)
                sc = self._score(bucket, p, cand) + p.penalty
                if self.wall_cost is not None:
                    sc += self.wall_cost(bucket, p, cand)
                if best is None or sc < best[0]:
                    best = (sc, cand)
        return best

    def _may_fit(self, bucket, i, k):
        """Whether part i in orientation k is no larger than the volume less
        the wall gap (from its vertices: cheap, and exact)."""
        key = (i, k)
        ext = self._extent.get(key)
        if ext is None:
            V = extreme_points(self.parts[i].mesh) @ np.asarray(self.orients(i)[k]).T
            ext = self._extent[key] = V.max(axis=0) - V.min(axis=0)
        room = (bucket.ihi - bucket.ilo + 1) * bucket.h
        return bool(np.all(ext <= room + 1e-9))

    def place_one(self, bucket, i, allowed=None):
        """Best placement of part i over its orientations (or those in
        `allowed`), as (score, orientation, cell offset), and why not if
        None.  The coarse searches of the orientations run in threads (the
        FFTs release the GIL); refinement is sequential."""
        why = 'too large for the volume'
        todo = []
        ks = list(range(len(self.orients(i))) if allowed is None else allowed)
        self._prefetch(bucket, i, ks)
        for k in ks:
            stop.check()
            if not self._may_fit(bucket, i, k):
                continue                                    # (decided before voxelizing it)
            p = self.pose(i, k)
            if p.same_as is not None and (allowed is None or p.same_as in allowed):
                continue
            g = p.grid
            if np.any(g.s_hi - g.s_lo > bucket.ihi - bucket.ilo + 1):
                continue                                    # does not fit the empty volume this way
            need = self._need(bucket, p)
            if why == 'too large for the volume':
                why = 'no room'
            if need > -np.inf and why == 'no room':
                full = bucket.vhi[2] - bucket.vlo[2]
                why = ('over the density limit even at full height' if need > full + 1e-9
                       else 'no room within the density limit')
            todo.append((k, p, need))
        if not todo:
            return None, why
        for _, p, _ in todo:                                 # (the bucket's spectra, once, before the threads)
            kc = p.grid.coarse(bucket.f)
            bucket.spectrum(bucket._dtype(p.grid.coarse_count(bucket.f)), bucket.search_shape(kc.shape[2]))
        if self._pool is not None and len(todo) > 1:
            coarse = list(self._pool.map(lambda t: self._coarse(bucket, t[1]), todo))
        else:
            coarse = [self._coarse(bucket, t[1]) for t in todo]
        best = None
        # the lowest-looking orientations first, so that the others can be
        # cut short (their candidates are not refined when they are higher)
        lows = [self._lowest(bucket, t[1], co) for t, co in zip(todo, coarse)]
        order = sorted(range(len(todo)), key=lambda j: (np.inf if lows[j] is None else lows[j], j))
        for j in order:
            stop.check()
            (k, p, need), co = todo[j], coarse[j]
            if lows[j] is None:
                continue
            r = self._best_for_pose(bucket, p, need, co, None if best is None else best[0])
            if r is not None and (best is None or r[0] < best[0]):
                best = (r[0], k, r[1])
        if best is not None and self.nudge is not None:
            best = (best[0], best[1], self.nudge(bucket, i, best[1], best[2]))
        return best, why

    def put(self, bucket, i, k, b):
        """Mark part i in orientation k at cell offset b as taken."""
        p = self.pose(i, k)
        bucket.place(p.grid, b, p.profile, p.volume, self._top(bucket, p, b))

    def take(self, bucket, i, k, b):
        """The inverse of `put` (the caller sets the bucket's height)."""
        p = self.pose(i, k)
        bucket.remove(p.grid, b, p.profile, p.volume)

    def placement(self, bucket, i, c, k, b):
        p = self.pose(i, k)
        M = np.eye(4)
        M[:3, :3] = p.A
        M[:3, 3] = bucket.translation(p.grid, b)
        return Placement(i, c, M, k, tuple(int(x) for x in b))

    def new_bucket(self, locked=()):
        s = self.s
        close = max([2 if (p.close_cells is None) else p.close_cells for p in self.parts] + [0])
        margin = voxel.gap_cells(s.gap, s.h) + close + 2
        bucket = Bucket(s.pack_lo, s.pack_hi, s.h, s.wall_gap, margin, s.coarse)
        for mesh, M in locked:
            self.lock(bucket, mesh, M)
        return bucket

    # ------------------------------------------------------------ the run
    def order(self):
        """(part index, copy) in the order they go in."""
        keys = []
        for i, part in enumerate(self.parts):
            V = extreme_points(part.mesh) @ np.asarray(part.base, float).T
            size = float(np.prod(V.max(0) - V.min(0))) if len(V) else 0.0
            keys.append((part.tier, -size, i))
        out = []
        for _, _, i in sorted(keys):
            out += [(i, c) for c in range(self.parts[i].quantity)]
        return out

    def pin(self, bucket, mesh, M):
        """A part exactly where it is (mm, 4 x 4), voxelized in the bucket's
        own grid: (grid, cell, profile, volume, top)."""
        M = np.asarray(M, float)
        key = (id(mesh), M.tobytes(), np.asarray(bucket.vlo, float).tobytes(), float(bucket.h))
        hit = _PIN_CACHE.get(key)
        if hit is not None and hit[0] is mesh:
            g, prof, vol, top = hit[1:]
        else:
            V = np.asarray(mesh.verts, float) @ M[:3, :3].T + M[:3, 3] - bucket.vlo
            g = voxel.voxelize(V, mesh.tris, np.eye(3), bucket.h, 0.0)
            vol = abs(metrics.mesh_stats(mesh)[0] * np.linalg.det(M[:3, :3]))
            cnt = g.solid.sum(axis=(0, 1)).astype(np.float64)
            prof, top = cnt * (vol / max(cnt.sum(), 1.0)), float(V[:, 2].max())
            if len(_PIN_CACHE) >= PIN_CACHE_SIZE:
                _PIN_CACHE.pop(next(iter(_PIN_CACHE)))
            _PIN_CACHE[key] = (mesh, g, prof, vol, top)
        b = tuple(int(x) for x in np.rint(g.origin / bucket.h).astype(int) + bucket.M)
        return g, b, prof, vol, top

    def lock(self, bucket, mesh, M):
        """A part that stays where it is (mm, 4 x 4): its solid becomes taken
        cells, and its volume and height count for the limits."""
        bucket.place(*self.pin(bucket, mesh, M))

    def run(self, bucket=None, locked=()):
        """Place every part.  `locked`: [(mesh, 4 x 4 matrix)] that stay put.
        `self.progress` is (done, total) while it runs; setting `self.cancel`
        stops it after the part at hand (the rest are reported unplaced)."""
        s = self.s
        t0 = time.perf_counter()
        if bucket is None:
            bucket = self.new_bucket(locked)
        else:
            for mesh, M in locked:
                self.lock(bucket, mesh, M)
        self.bucket = bucket
        res = Result()
        order = self.order()
        self.progress = (0, len(order))
        for n, (i, c) in enumerate(order):
            self.progress = (n, len(order))
            if self.cancel:
                res.unplaced.append((i, c, 'stopped'))
                continue
            if s.time_limit is not None and time.perf_counter() - t0 > s.time_limit:
                res.unplaced.append((i, c, 'time limit'))
                continue
            try:
                best, why = self.place_one(bucket, i)
            except stop.Stopped:
                self.cancel = True
                res.unplaced.append((i, c, 'stopped'))
                continue
            if best is None:
                res.unplaced.append((i, c, why))
                continue
            _, k, b = best
            self.put(bucket, i, k, b)
            res.placements.append(self.placement(bucket, i, c, k, b))
            if self.on_place is not None:
                self.on_place(res)
        self.progress = (len(order), len(order))
        res.seconds = time.perf_counter() - t0
        res.volume = bucket.volume
        res.height = bucket.height
        res.density = bucket.volume / (bucket.area * bucket.height) if bucket.height > 0 else None
        return res


def solve(parts, settings, threads=None):
    g = Greedy(parts, settings, threads)
    try:
        return g.run()
    finally:
        if g._pool is not None:
            g._pool.shutdown()
