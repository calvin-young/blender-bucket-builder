# SPDX-License-Identifier: GPL-3.0-or-later
"""Easy builds pack in seconds, every time (the owner, 2026-11-24): a few identical parts that fit by
their smallest boxes must all go in, at once, whatever orientation they arrive in. The box pass
(pack/boxpack.py) runs before the full search. NumPy only.

    python3 tests/test_pack_boxes.py
"""

import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'bucket_builder'))
sys.path.insert(0, HERE)

import meshes                                           # noqa: E402
from pack import boxpack, job as J, referee             # noqa: E402
from pack.meshio import Mesh                            # noqa: E402
from pack.problem import Part, Settings                 # noqa: E402

FAILS = []


def check(ok, msg):
    print(('  ok   ' if ok else '  FAIL ') + msg, flush=True)
    if not ok:
        FAILS.append(msg)


def socket_like():
    """A part 162 x 255 x 188 mm that is not a box (a block with a deep pocket and a boss), the
    size of the owner's socket: four fit a 380 x 284 x 380 bucket only 2 x 1 x 2, with 376 mm of
    parts on one 380 mm axis, which the voxel grid's rounding loses."""
    v, f = meshes.grid_box((162.0, 255.0, 120.0), 6)
    v2, f2 = meshes.cylinder(radius=60.0, height=68.0, segs=40)
    v2 = v2 + np.array([0.0, 0.0, 60.0 + 34.0])
    V = np.concatenate([v, v2])                       # (the block spans z -60..60, the boss 60..128)
    F = np.concatenate([f, f2 + len(v)])
    V[:, 2] -= V[:, 2].min()
    return Mesh(V.astype(np.float64), F.astype(np.int32), 'socket-like')


def capsule():
    """A round bar 230 mm long and 130 mm across, a few facets short of a cylinder: three side by
    side are wider than the bucket, but two, one, two in its dips fit (a part like the owner's
    socket, whose section is nearly round)."""
    v, f = meshes.cylinder(radius=65.0, height=230.0, segs=40)
    v = v[:, [2, 0, 1]]                                  # (lying along x, as a file might have it)
    return Mesh(np.asarray(v, np.float64), np.asarray(f, np.int32), 'round-bar')


def turned(rng):
    q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
    if np.linalg.det(q) < 0:
        q[:, 0] = -q[:, 0]
    return q


def run(mesh, n, base, wall_gap, mode='free', budget=60.0, gap=1.5):
    s = Settings(vlo=(0, 0, 0), vhi=(380, 284, 380), gap=gap, wall_gap=wall_gap, max_density=None,
                 time_budget=budget)
    parts = [Part('socket', mesh, quantity=n, mode=mode, base=base)]
    job = J.Job(parts, s, workers=1)
    t0 = time.perf_counter()
    first = None
    while job.step(0.25):
        if getattr(job, '_stacks', None) is not None and first is None:
            first = time.perf_counter() - t0
            job.cancel = True
    res = job.result()
    items = [(p.part, mesh, p.matrix) for p in res.placements]
    v = referee.check([('p', m, M) for _, m, M in items], s.vlo, s.vhi, s.gap, s.wall_gap)
    return res, first, v


def main():
    mesh = socket_like()
    ext = np.ptp(np.asarray(mesh.verts), axis=0)
    check(np.allclose(sorted(ext), [162.0, 188.0, 255.0], atol=0.5), 'the test part is %s mm' % np.round(ext, 1))
    rng = np.random.default_rng(7)
    for trial in range(3):
        for wall_gap in (0.0, 5.0):
            base = turned(rng)
            res, first, v = run(mesh, 4, base, wall_gap)
            check(len(res.placements) == 4 and not res.unplaced and first is not None and first < 10.0 and v.ok,
                  'four socket-sized parts, turned at random (trial %d, wall gap %g): all in, %.1f s, referee %s'
                  % (trial, wall_gap, first or -1, v.ok))
    # too many by their boxes: the box pass says so, and leaves it to the search
    s = Settings(vlo=(0, 0, 0), vhi=(380, 284, 380), gap=1.5, wall_gap=0.0, max_density=None)
    parts = [Part('socket', mesh, quantity=5, mode='free')]
    got = boxpack.pack(parts, [(0, c) for c in range(5)], s.pack_lo, s.pack_hi, s.gap, s.wall_gap)
    check(got is None, 'five do not fit by their boxes (nor by their square sections): no box layout')
    # five round-sectioned parts (the owner's socket case, 2026-11-30): as boxes on a grid 2 x 2, but
    # lying side by side two, one, two, each row in the dips of the one below, all five go in
    caps = capsule()
    for trial in range(2):
        base = turned(rng)
        t0 = time.perf_counter()
        res, first, v = run(caps, 5, base, 5.0, gap=5.0)
        check(len(res.placements) == 5 and not res.unplaced and first is not None and first < 5.0 and v.ok,
              'five round parts 230 x 130 x 130 mm, turned at random (trial %d): all in by their sections, '
              'first layout %.1f s, referee %s' % (trial, first or -1, v.ok))
    # too many: the most that fit are the first layout, at once, and the rest are named as left out
    res, first, v = run(caps, 12, turned(rng), 5.0, gap=5.0)
    check(5 <= len(res.placements) < 12 and len(res.placements) + len(res.unplaced) == 12 and first is not None
          and first < 5.0 and v.ok, 'twelve round parts: %d in at once, %d left out, referee %s'
          % (len(res.placements), len(res.unplaced), v.ok))
    s5 = Settings(vlo=(0, 0, 0), vhi=(380, 284, 380), gap=5.0, wall_gap=5.0, max_density=None)
    got = boxpack.pack([Part('c', caps, quantity=5, mode='free')], [(0, c) for c in range(5)],
                       s5.pack_lo, s5.pack_hi, 5.0, 5.0)
    check(got is not None and got['what'] == 'rows of sections', 'the box pass names the rows: %s'
          % (got and got['what']))
    six = boxpack.pack([Part('c', caps, quantity=6, mode='free')], [(0, c) for c in range(6)],
                       s5.pack_lo, s5.pack_hi, 5.0, 5.0)
    if six is not None:
        v = referee.check([('p', caps, M) for M in six['M'].values()], s5.vlo, s5.vhi, 5.0, 5.0)
        check(v.ok, 'six round parts: whatever the box pass gives is clean')
    # a mix: two kinds of boxes, every copy in, none closer than the gap, none outside
    a = Mesh(*[np.asarray(x) for x in meshes.box((60.0, 40.0, 30.0))], 'a')
    b = Mesh(*[np.asarray(x) for x in meshes.box((100.0, 80.0, 50.0))], 'b')
    parts = [Part('a', a, quantity=10, mode='free', base=turned(rng)), Part('b', b, quantity=6, mode='z')]
    copies = [(i, c) for i, p in enumerate(parts) for c in range(p.quantity)]
    got = boxpack.pack(parts, copies, s.pack_lo, s.pack_hi, s.gap, 2.0)
    ok = got is not None and len(got['M']) == len(copies)
    if ok:
        v = referee.check([('p', parts[q[0]].mesh, M) for q, M in got['M'].items()], s.vlo, s.vhi, s.gap, 2.0)
        ok = v.ok
    check(ok, 'a mix of two kinds: every copy placed, referee clean')

    # a part turned about Z (object rotation, not applied) with a Turn Step of 90 degrees:
    # the box pass may only turn it by quarter turns (#72: it squared it to its box by any angle)
    from pack.problem import rot_z, z_turn_of, z_turn_ok
    plate = Mesh(*[np.asarray(x) for x in meshes.box((60.0, 30.0, 4.0))], 'plate')
    if True:
        for step in (90.0, 45.0):
            parts = [Part('plate', plate, 6, 'z', base=rot_z(20.0))]
            copies = [(0, c) for c in range(6)]
            got = boxpack.pack(parts, copies, s.pack_lo, s.pack_hi, s.gap, 2.0, z_step=step)
            angs = [z_turn_of(M[:3, :3], parts[0].base) for M in got['M'].values()] if got else []
            check(got is not None and angs and all(a is not None and z_turn_ok(a, step) for a in angs),
                  'Turn Step %g: the box pass turns only by its multiples (%s)'
                  % (step, sorted({round(a, 1) for a in angs if a is not None})))

    # three tapered bowls in a row, turned alternately up and down, need 160.1 mm of row exactly;
    # the 0.5 mm section cells needed 162.5 mm and left the third to the search (the owner's 6th
    # socket, 2026-12-04): finer cells when not every copy fits
    from pack import synthetic
    bw = synthetic.ribbed_bowl()
    for X in (161.0, 162.0):
        sb = Settings(vlo=np.zeros(3), vhi=np.array([X, 61.0, 47.0]), gap=2.0, wall_gap=0.0)
        got = boxpack.pack([Part('bowl', bw, 3, 'free')], [(0, c) for c in range(3)], sb.pack_lo, sb.pack_hi,
                           2.0, 0.0, allow_partial=True)
        ok = got is not None and len(got['M']) == 3 and not got.get('partial')
        if ok:
            v = referee.check([('p', bw, M) for M in got['M'].values()], sb.vlo, sb.vhi, 2.0, 0.0)
            ok = v.ok
        check(ok, 'three tapered bowls up, down, up in a %g mm row, referee clean' % X)

    # #62: no two boxes closer than the gap on every axis, on either side (the gap was kept on the
    # + sides only: boxes placed on the - side of an earlier one came out 0.08 mm apart)
    mix = synthetic.random_mix(11, 14, copies=8, fixed=False)
    sm = Settings(gap=3.0, wall_gap=5.0)
    cp = [(i, c) for i, p in enumerate(mix) for c in range(p.quantity)]
    got = boxpack.pack(mix, cp, sm.pack_lo, sm.pack_hi, 3.0, 5.0)
    worst = np.inf
    if got is not None:
        B = list(got['boxes'].values())
        for x in range(len(B)):
            for y in range(x + 1, len(B)):
                (a0, d0), (a1, d1) = B[x], B[y]
                sep = np.maximum(a1 - (a0 + d0), a0 - (a1 + d1)).max()
                worst = min(worst, sep)
    check(got is None or worst >= 3.0 - 1e-6, 'a mix of %d copies: every pair of boxes at least the gap apart (%s)'
          % (len(cp), 'closest %.3f mm' % worst if got is not None else 'no box layout'))


def test_box_cut():
    """#83: when every part is in by its box, the search gets only half the time set, unless the box
    layout is far above what the parts could reach; then it keeps all of it, and a result that is still
    the box layout says so (box_only). workshop: 253 mm with the cut, under 100 mm without."""
    from pack import synthetic
    _d, parts, kw = synthetic.library()['workshop']
    s = Settings(gap=kw['gap'], wall_gap=5.0, max_density=None, preset='rush', seed=0)
    jb = J.Job(parts, s, workers=1, time_budget=1.0)
    try:
        res = jb.run()
    finally:
        jb.close()
    loose = any('the search keeps all its time' in line for line in jb.log)
    check(loose, 'workshop: the box layout is far above the bound, the search keeps its time')
    check(res.box_only == (res.height > 150.0), 'with 1 s the result says whether it is the box layout (%.1f mm, %s)'
          % (res.height, res.box_only))
    jb = J.Job(parts, Settings(gap=kw['gap'], wall_gap=5.0, max_density=None, preset='rush', seed=0), workers=1,
               time_budget=30.0)
    try:
        res = jb.run()
    finally:
        jb.close()
    check(res.height < 100.0 and not res.box_only and not res.unplaced,
          'with 30 s the search finds a denser layout (%.1f mm)' % res.height)
    # a box layout already near its bound keeps the cut (sockets: tall parts, the box layout is the answer)
    every = {**synthetic.buckets(), **synthetic.library()}
    _d, parts, kw = every['sockets']
    jb = J.Job(parts, Settings(gap=kw.get('gap', 2.0), wall_gap=5.0, max_density=None, preset='rush', seed=0),
               workers=1, time_budget=10.0)
    try:
        res = jb.run()
    finally:
        jb.close()
    check(not any('the search keeps all its time' in line for line in jb.log) and not res.box_only,
          'sockets: the box layout is near the bound, the cut stays (%.1f mm)' % res.height)


main()
test_box_cut()
print()
if FAILS:
    print('FAILED: %d' % len(FAILS))
    sys.exit(1)
print('ALL OK')
