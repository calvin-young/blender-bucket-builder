# SPDX-License-Identifier: GPL-3.0-or-later
"""Suggest Orientation's search (pack/orient.py): the turn that leaves large flat faces without the
print-quality defects, as low as that allows. NumPy only.

    python3 tests/test_pack_orient.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'bucket_builder'))

import numpy as np                                      # noqa: E402

from pack import minbox, orient, quality, synthetic     # noqa: E402

FAILS = []


def check(cond, label, detail=''):
    print(('  ok   ' if cond else '  FAIL ') + label + (f'   [{detail}]' if detail else ''))
    if not cond:
        FAILS.append(label)


def run(mesh, A=np.eye(3), count=orient.KINDS):
    V = mesh.verts @ np.asarray(A, float).T
    f = quality.flat_faces(V, mesh.tris, np.eye(3))
    H = minbox.hull(V)[0]
    R, before, after = orient.suggest(f.n, f.area, H, count)
    return f, H, R, before, after


def main():
    plate = synthetic.plate(150.0, 100.0, 4.0)
    f, H, R, b, a = run(plate)
    check(b[0] > 0 and orient.defect_counts(f.n, np.eye(3))[0] == 1, 'a plate lying flat: one Capillary Defect')
    check(not a.any() and orient.defect_counts(f.n, R) == [0, 0, 0], 'turned: none of the three defects')
    h = float(np.ptp(H @ R[2]))
    check(h < 30.0, 'tilted past the stair-stepping limit, not stood on edge', round(h, 1))
    f, H, R, b, a = run(plate, count=('shallow', 'wall'))
    check(abs(float(np.ptp(H @ R[2])) - 4.0) < 1e-6, 'with the Capillary Defect allowed: flat (the lowest)')
    f, H, R, b, a = run(plate, count=())
    check(np.allclose(R, np.eye(3)), 'counting nothing: left as it is')
    cube = synthetic.box(80.0, 80.0, 80.0)
    f, H, R, b, a = run(cube)
    check(b[0] > 0 and b[2] > 0 and not a.any(), 'a cube: capillary and wall faces before, none after', list(b))
    ball = synthetic.sphere(20.0)
    f, H, R, b, a = run(ball)
    check(len(f) == 0 and np.allclose(R, np.eye(3)), 'a ball has no large flat faces: left as it is')
    print()
    if FAILS:
        print('FAILED: %d' % len(FAILS))
        sys.exit(1)
    print('ALL OK')


main()
