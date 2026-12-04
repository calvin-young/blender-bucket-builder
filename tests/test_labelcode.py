# SPDX-License-Identifier: GPL-3.0-or-later
"""The codes dynamic labels print (bucket_builder/labelcode.py), without Blender.

    python3 tests/test_labelcode.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'bucket_builder'))
import labelcode as lc  # noqa: E402

FAILS = []


def check(cond, label):
    print(('  ok   ' if cond else '  FAIL ') + label)
    if not cond:
        FAILS.append(label)


lo, hi = np.zeros(3), np.array([380.0, 284.0, 380.0])     # the default 5600 volume
check(lc.location_code(lo, lo, hi) == "000000", "origin corner is 000000")
check(lc.location_code(hi, lo, hi) == "999999", "far corner is 999999")
check(lc.location_code((lo + hi) / 2, lo, hi) == "505050", "middle is 505050")
check(lc.location_code(hi + 10, lo, hi) == "999999" and lc.location_code(lo - 10, lo, hi) == "000000",
      "outside the volume is clamped")
check(lc.location_code((3.79, 2.83, 3.81), lo, hi) == "000001", "one cell is 3.8 / 2.84 / 3.8 mm")
check(lc.location_code((190.0, 142.0, 0.0), lo - (190, 142, 0), hi - (190, 142, 0)) == "999900",
      "a volume centered on the origin")
rng = np.random.default_rng(1)
ok = True
for p in rng.uniform(lo, hi, (500, 3)):
    code = lc.location_code(p, lo, hi)
    c = lc.location_center(code, lo, hi)
    ok &= bool(np.all(np.abs(c - p) <= (hi - lo) / 200 + 1e-9)) and lc.location_code(c, lo, hi) == code
check(ok, "a code read back lands within half a cell, and codes the same")
check(not lc.is_inside(hi + 1, lo, hi) and lc.is_inside(hi / 3, lo, hi), "is_inside")

check(lc.rotation_code(np.eye(3)) == ("AAA", True), "no rotation is AAA")
check(lc.rotation_code(lc.matrix_xyz(90, 0, 270)) == ("GAS", True), "90 X, 0 Y, 270 Z is GAS (owner's example)")
check(lc.rotation_angles("GAS") == (90.0, 0.0, 270.0), "GAS reads back")
check(lc.rotation_code(lc.matrix_xyz(15, 30, 345))[0] == "BCX", "15 / 30 / 345")
code, grid = lc.rotation_code(lc.matrix_xyz(7, 0, 0))
check(code == "A*AA" and not grid, "7 degrees rounds to A, with an asterisk")
code, grid = lc.rotation_code(lc.matrix_xyz(8, 0, 0))
check(code == "B*AA" and not grid, "8 degrees rounds to B")
check(lc.rotation_code(lc.matrix_xyz(30.09, 0, 0)) == ("CAA", True), "30.09 degrees: plain C (owner's threshold)")
check(lc.rotation_code(lc.matrix_xyz(30.1, 0, 0)) == ("C*AA", False), "30.1 degrees: C* (owner's threshold)")
check(lc.rotation_code(lc.matrix_xyz(0, 0, 89.8))[0] == "AAG*", "the asterisk follows its own letter")
check(lc.rotation_code(lc.matrix_xyz(90, 180, 0))[0] == "GMA", "90 / 180 / 0 is GMA, not SAM (X under 180)")
check(lc.rotation_code(lc.matrix_xyz(90, 180, 270))[0] == "GMS", "90 / 180 / 270 is GMS")
check(lc.rotation_code(lc.matrix_xyz(0, 270, 0))[0] == "ASA", "0 / 270 / 0 is ASA")
m = np.diag([2.0, 3.0, 0.5, 1.0]); m[:3, :3] = lc.matrix_xyz(90, 0, 270) @ np.diag([2.0, 3.0, 0.5])
check(lc.rotation_code(lc.rotation_part(m))[0] == "GAS", "scale is taken out of an object matrix")
ok = True
for _ in range(300):
    a = rng.integers(0, 24, 3) * 15.0
    code, grid = lc.rotation_code(lc.matrix_xyz(*a))
    ok &= grid and lc.rotation_angles_of(lc.matrix_xyz(*lc.rotation_angles(code)))[0] < 180 and np.allclose(lc.matrix_xyz(*lc.rotation_angles(code)), lc.matrix_xyz(*a), atol=1e-9)
check(ok, "every 15 degree rotation codes to a code that names the same rotation")
# Euler angles are not unique: 180 / 180 / 180 is the identity
check(lc.rotation_code(lc.matrix_xyz(180, 180, 180))[0] == "AAA", "180/180/180 = AAA (one code per rotation)")
check(lc.rotation_code(lc.matrix_xyz(0, 90, 0))[0] == "AGA", "gimbal lock: Y 90 keeps X at A")

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
