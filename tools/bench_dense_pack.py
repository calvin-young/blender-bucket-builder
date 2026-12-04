# SPDX-License-Identifier: GPL-3.0-or-later
"""Where a build of dense meshes spends the packer's time: synthetic bumpy
parts of many triangles each, packed with a short budget, with the time spent
reading the meshes (volume, openness), voxelizing (per call), in the first
layout and in the referee printed separately.

    python3 tools/bench_dense_pack.py [--parts 20] [--tris 2000000] [--copies 1]
                                      [--mode z|free|fixed] [--time 30] [--workers N] [--quality 50]
"""

import argparse
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'bucket_builder'))

from pack import boxpack, job as J, metrics, quality, referee, stack, voxel  # noqa: E402
from pack.meshio import Mesh  # noqa: E402
from pack.problem import Part, Settings, dial_settings  # noqa: E402


def blob(rng, tris, size):
    """A closed bumpy surface of about `tris` triangles, about `size` mm across, a little
    longer than wide (so that its turns differ)."""
    n = max(8, int(np.sqrt(tris / 2.0)))
    segs, rings = n, n
    th = np.linspace(0, np.pi, rings + 1)[1:-1]
    ph = np.linspace(0, 2 * np.pi, segs, endpoint=False)
    T, P = np.meshgrid(th, ph, indexing='ij')
    d = np.stack([np.sin(T) * np.cos(P), np.sin(T) * np.sin(P), np.cos(T)], -1).reshape(-1, 3)
    d = np.vstack([d, [[0, 0, 1.0], [0, 0, -1.0]]])
    k = rng.normal(size=(4, 3))
    bump = sum(np.sin(3.0 * d @ k[i] + i) for i in range(4)) / 4.0
    v = d * (1.0 + 0.25 * bump)[:, None] * (0.5 * size) * np.array([1.0, 0.7, 0.5])
    idx = np.arange((rings - 1) * segs).reshape(rings - 1, segs)
    a, b = idx[:-1], np.roll(idx[:-1], -1, axis=1)
    c, e = idx[1:], np.roll(idx[1:], -1, axis=1)
    f = [np.stack([a, c, b], -1).reshape(-1, 3), np.stack([b, c, e], -1).reshape(-1, 3)]
    top, bot = len(d) - 2, len(d) - 1
    r0, r1 = idx[0], idx[-1]
    f.append(np.stack([np.full(segs, top), r0, np.roll(r0, -1)], -1))
    f.append(np.stack([np.full(segs, bot), np.roll(r1, -1), r1], -1))
    return Mesh(v.astype(np.float64), np.vstack(f).astype(np.int32), 'blob')


class Clock:
    def __init__(self):
        self.t = {}
        self.n = {}

    def wrap(self, mod, name, label):
        fn = getattr(mod, name)

        def w(*a, **k):
            t0 = time.perf_counter()
            try:
                return fn(*a, **k)
            finally:
                self.t[label] = self.t.get(label, 0.0) + time.perf_counter() - t0
                self.n[label] = self.n.get(label, 0) + 1
        setattr(mod, name, w)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--parts', type=int, default=20)
    ap.add_argument('--tris', type=int, default=2_000_000)
    ap.add_argument('--copies', type=int, default=1)
    ap.add_argument('--mode', default='z')
    ap.add_argument('--time', type=float, default=30.0)
    ap.add_argument('--workers', type=int, default=None)
    ap.add_argument('--quality', type=float, default=50.0, help="Part Quality dial, %% (Blender's default 50)")
    ap.add_argument('--no-referee', action='store_true')
    a = ap.parse_args()
    rng = np.random.default_rng(7)
    t0 = time.perf_counter()
    parts = [Part('part-%03d' % (j + 1), blob(rng, a.tris, float(rng.uniform(40, 90))), a.copies, a.mode)
             for j in range(a.parts)]
    nt = sum(p.mesh.nt for p in parts)
    print('%d parts x %d copies, %.1f M triangles in all, mode %s (meshes made in %.1f s)'
          % (a.parts, a.copies, nt / 1e6, a.mode, time.perf_counter() - t0))
    clk = Clock()
    clk.wrap(voxel, 'voxelize', 'voxelize')
    clk.wrap(voxel, 'Cloud', 'cloud (once per part)')
    clk.wrap(voxel, 'Soup', 'soup (once per part)')
    clk.wrap(metrics, 'mesh_stats', 'mesh_stats')
    clk.wrap(metrics, 'measure_parts', 'measure_parts')
    clk.wrap(quality, 'flat_faces', 'flat faces (quality)')
    clk.wrap(stack, 'build', 'stacks (stack.build)')
    clk.wrap(boxpack, 'pack', 'box pass (boxpack.pack)')
    clk.wrap(J.Job, '_wall_turns', 'wall turns (job)')
    for name in ('lower_bound', '_first_allowed', '_families', '_extents_class', '_compact_phase', '_spread',
                 '_final_check', '_finish', '_improve'):
        clk.wrap(J.Job, name, 'job.' + name)
    for name in ('orients', '_may_fit', 'pose', 'place_one'):
        clk.wrap(J.Greedy, name, 'greedy.' + name)
    s = Settings(gap=2.0, max_density=None, time_budget=a.time, **dial_settings(a.quality / 100.0))
    first = []
    t0 = time.perf_counter()

    def upd(j):
        if not first and (j.best is not None or j.version > 0):
            first.append(time.perf_counter() - t0)
    jb = J.Job(parts, s, workers=a.workers)
    try:
        res = jb.run(upd)
    finally:
        jb.close()
    wall = time.perf_counter() - t0
    items = res.items(parts)
    rep = metrics.measure(items, s.vlo, s.vhi)
    print('placed %d of %d, height %.1f mm; first layout %.1f s, whole run %.1f s (budget %.0f s)'
          % (len(res.placements), a.parts * a.copies, rep.height, first[0] if first else float('nan'), wall, a.time))
    print('main process (the parallel workers are not counted):')
    for k in sorted(clk.t, key=lambda k: -clk.t[k]):
        print('    %-24s %4d calls %7.2f s' % (k, clk.n[k], clk.t[k]))
    if not a.no_referee:
        t1 = time.perf_counter()
        ok = referee.check(items, s.vlo, s.vhi, s.gap, s.wall_gap).ok
        print('referee %s in %.1f s' % ('clean' if ok else 'NOT CLEAN', time.perf_counter() - t1))
    for line in jb.log:
        print('   ', line)


if __name__ == '__main__':
    main()
