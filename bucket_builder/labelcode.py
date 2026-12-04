# SPDX-License-Identifier: GPL-3.0-or-later
"""The codes that dynamic labels print (docs/proposals/dynamic-labels.md).

Plain Python and NumPy, no Blender, so the math is tested without it
(tests/test_labelcode.py).

* Location: XXYYZZ, two digits per axis, 00 at the volume's low corner and
  99 at its high one; 505050 is the middle.
* Rotation: three letters, A = 0 deg, B = 15 deg ... X = 345 deg, about X, Y
  and Z in Blender's default XYZ Euler order (rotate about X, then Y, then Z,
  all about the world's axes). A letter whose angle is more than 0.1 deg off
  its 15 deg step gets an asterisk after it (owner, 2026-12-04). Of the two
  Euler triples that name one rotation, the one with X under 180 deg is used
  (checked against the owner's coded example plates).
"""

import math

import numpy as np

STEPS = 100                     # per axis: two digits
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWX"   # 24 steps of 15 degrees
STEP_DEG = 15.0
ON_GRID_DEG = 0.1               # further than this from a 15 degree step: an asterisk (owner)


def location_cells(center, lo, hi, steps=STEPS):
    """The cell (0 .. steps-1) of `center` along each axis of the box lo..hi.

    The box is cut into `steps` equal slices per axis; a point exactly on a
    slice boundary goes to the higher slice, so the middle is 50 and the high
    face 99. Points outside the box are clamped to 0 or steps-1."""
    c, lo, hi = (np.asarray(a, dtype=float) for a in (center, lo, hi))
    size = np.maximum(hi - lo, 1e-12)
    cells = np.floor((c - lo) / size * steps + 1e-9).astype(int)
    return tuple(int(v) for v in np.clip(cells, 0, steps - 1))


def location_code(center, lo, hi, steps=STEPS):
    """'XXYYZZ' for `center` in the box lo..hi (see location_cells)."""
    width = len(str(steps - 1))
    return "".join(f"{v:0{width}d}" for v in location_cells(center, lo, hi, steps))


def is_inside(center, lo, hi):
    c, lo, hi = (np.asarray(a, dtype=float) for a in (center, lo, hi))
    return bool(np.all(c >= lo) and np.all(c <= hi))


def location_center(code, lo, hi, steps=STEPS):
    """The middle of the cell a location code names (to read a part's code back)."""
    width = len(str(steps - 1))
    cells = np.array([int(code[i:i + width]) for i in range(0, 3 * width, width)], float)
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    return lo + (cells + 0.5) / steps * (hi - lo)


def euler_xyz(rot):
    """Blender's XYZ Euler angles (degrees) of a 3 x 3 rotation matrix: R = Rz @ Ry @ Rx.

    Y comes out in -90 .. 90; at Y = +-90 (gimbal lock) X is set to 0."""
    r = np.asarray(rot, dtype=float)[:3, :3]
    sy = -r[2, 0]
    if abs(sy) < 1.0 - 1e-9:
        x = math.atan2(r[2, 1], r[2, 2])
        y = math.asin(max(-1.0, min(1.0, sy)))
        z = math.atan2(r[1, 0], r[0, 0])
    else:
        x = 0.0
        y = math.copysign(math.pi / 2, sy)
        z = math.atan2(-r[0, 1], r[1, 1])
    return tuple(math.degrees(a) for a in (x, y, z))


def matrix_xyz(x_deg, y_deg, z_deg):
    """The rotation matrix of XYZ Euler angles in degrees (R = Rz @ Ry @ Rx)."""
    x, y, z = (math.radians(a) for a in (x_deg, y_deg, z_deg))
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return rz @ ry @ rx


def rotation_angles_of(rot):
    """The XYZ Euler angles (degrees) the code uses for a rotation: X in [0, 180) after rounding
    to its step, Y and Z as they come out. (x, y, z) and (x + 180, 180 - y, z + 180) are the same
    rotation; the owner's plates (2026-12-04) name e.g. 90 / 180 / 0 'GMA', not 270 / 0 / 180."""
    x, y, z = euler_xyz(rot)
    if round(x / STEP_DEG) * STEP_DEG % 360.0 >= 180.0:
        x, y, z = x - 180.0, 180.0 - y, z + 180.0
    return x, y, z


def rotation_code(rot):
    """(code, on_grid) for a rotation relative to the part's reference orientation.

    Each Euler angle is rounded to the nearest 15 degrees; a letter more than ON_GRID_DEG off its
    step is followed by '*' ('GA*S'), and on_grid is then False."""
    out, on_grid = [], True
    for a in rotation_angles_of(rot):
        k = round(a / STEP_DEG)
        out.append(LETTERS[k % len(LETTERS)])
        if abs(a - k * STEP_DEG) > ON_GRID_DEG - 1e-6:
            out.append("*")
            on_grid = False
    return "".join(out), on_grid


def rotation_part(m4):
    """The rotation of a 4 x 4 (or 3 x 3) object matrix with its scale taken out."""
    r = np.asarray(m4, dtype=float)[:3, :3]
    u, _s, vt = np.linalg.svd(r)
    q = u @ vt
    if np.linalg.det(q) < 0:          # mirrored: keep the rotation of the mirror image
        u[:, -1] *= -1
        q = u @ vt
    return q


def rotation_angles(code):
    """The XYZ Euler angles (degrees) a rotation code names (asterisks ignored)."""
    return tuple(LETTERS.index(ch) * STEP_DEG for ch in code.upper() if ch != "*")
