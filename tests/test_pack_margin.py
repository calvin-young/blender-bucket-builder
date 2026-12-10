# SPDX-License-Identifier: GPL-3.0-or-later
"""A pack the packer calls clean is clean to the build check (the owner, 2026-12-10; #62): the referee
lets a pair through a hair under the gap (its threshold sits 1e-6 of the volume below it), the build
check flags anything under the clearance, so the add-on packs to the clearance + PACK_MARGIN. NumPy only.

    python3 tests/test_pack_margin.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'bucket_builder'))

import numpy as np                                      # noqa: E402

from pack import referee, synthetic                     # noqa: E402
from pack.problem import PACK_MARGIN                    # noqa: E402

FAILS = []
VLO, VHI = np.zeros(3), np.array([380.0, 284.0, 380.0])


def check(cond, label, detail=''):
    print(('  ok   ' if cond else '  FAIL ') + label + (f'   [{detail}]' if detail else ''))
    if not cond:
        FAILS.append(label)


def pair(d):
    """Two 50 mm cubes d mm apart along x, as (name, mesh, 4 x 4) items."""
    cube = synthetic.box(50.0, 50.0, 50.0)
    out = []
    for i, x in enumerate((100.0, 150.0 + d)):
        M = np.eye(4)
        M[:3, 3] = (x, 100.0, 30.0)
        out.append(('p%d' % i, cube, M))
    return out


def strict(items, gap):
    """The build check's verdict: too close is anything under the clearance itself."""
    return referee.check(items, VLO, VHI, gap + 1e-6 * float(np.max(VHI - VLO)), 0.0).too_close == 0


def main():
    gap = 5.0
    hair = pair(gap - 0.0003)
    check(referee.check(hair, VLO, VHI, gap, 0.0).ok and not strict(hair, gap),
          'the old way: a pair 0.0003 mm under the gap passes the packer but not the build check')
    # whatever passes the packer's referee at gap + margin is at least gap + margin - 1e-6 * size apart
    worst = gap + PACK_MARGIN - 1e-6 * float(np.max(VHI - VLO)) + 1e-9
    near = pair(worst)
    check(referee.check(near, VLO, VHI, gap + PACK_MARGIN, 0.0).ok and strict(near, gap),
          'packed to the gap + %g mm: the closest pair the packer passes is clean to the build check' % PACK_MARGIN)
    print()
    if FAILS:
        print('FAILED: %d' % len(FAILS))
        sys.exit(1)
    print('ALL OK')


main()
