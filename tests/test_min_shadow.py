# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimize Shadow (pack/minbox.rotation_min_shadow): the turn with the smallest footprint seen from above.

    python3 tests/test_min_shadow.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'bucket_builder'))
from pack import minbox  # noqa: E402

FAILS = []


def check(cond, label, detail=''):
    print(('  ok   ' if cond else '  FAIL ') + label + (f'  [{detail}]' if detail != '' else ''))
    if not cond:
        FAILS.append(label)


def random_rotation(rng):
    q = rng.normal(size=4)
    w, x, y, z = q / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


rng = np.random.default_rng(0)
box = np.array([[x, y, z] for x in (0, 100) for y in (0, 40) for z in (0, 10)], float)
ok = True
for _ in range(10):
    P = box @ random_rotation(rng).T
    F = minbox.rotation_min_shadow(P)
    Q = P @ F.T
    e = np.sort(Q.max(0) - Q.min(0))
    up = (Q.max(0) - Q.min(0))[2]
    ok &= abs(np.linalg.det(F) - 1) < 1e-9 and abs(up - 100) < 0.5 and abs(e[0] * e[1] - 400) < 5
print('  plate footprint after:', (Q.max(0) - Q.min(0)).round(2))
check(ok, 'a 100 x 40 x 10 plate stands on its 40 x 10 end, however it was turned')
# the shadow formula against a box seen along its axes
nrm = np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], float)
area = np.array([400, 400, 1000, 1000, 4000, 4000], float)
check(np.allclose(minbox.shadow_areas(np.eye(3), nrm, area), [400, 1000, 4000]), 'shadow areas of a box')
print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
