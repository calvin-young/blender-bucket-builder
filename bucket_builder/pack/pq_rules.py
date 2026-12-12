# SPDX-License-Identifier: GPL-3.0-or-later
"""Every print-quality threshold in one place (the owner, 2026-11-19: "one central place for every
print-quality rule and threshold, changed in one place").

`pack/quality.py` (the packer's soft goals and the Build Report), the Problems list and the
viewport's highlighting all read these. `docs/PRINT_QUALITY.md` carries the table that
`markdown_table()` makes, between the markers `<!-- pq-table -->` and `<!-- /pq-table -->`;
`tests/test_pq_rules.py` fails when the two differ, so the doc can't drift from the code.
"""

import math

import numpy as np

# (rule id, name in the Problems list, threshold name, value, unit, what it means, source)
RULES = (
    ('PQ-05/06', "Elephant Skin, Wall Elephant Skin", 'PARALLEL_TIGHT_DEG', 1.0, "degrees",
     "two large flat faces facing each other, or a face and the side wall it faces, within this of "
     "parallel count when closer than NEAR_TIGHT_MM", "Calvin, 2026-12-02"),
    ('PQ-05/06', "Elephant Skin, Wall Elephant Skin", 'NEAR_TIGHT_MM', 10.0, "mm",
     "... the distance for faces within PARALLEL_TIGHT_DEG of parallel", "Calvin, 2026-12-02"),
    ('PQ-05/06', "Elephant Skin, Wall Elephant Skin", 'PARALLEL_LOOSE_DEG', 5.0, "degrees",
     "at this far off parallel they count only closer than NEAR_LOOSE_MM (linear in between); "
     "beyond it they don't count", "Calvin, 2026-12-02"),
    ('PQ-05/06', "Elephant Skin, Wall Elephant Skin", 'NEAR_LOOSE_MM', 5.0, "mm",
     "... the distance for faces PARALLEL_LOOSE_DEG off parallel", "Calvin, 2026-12-02"),
    ('PQ-07', "Capillary Defect", 'CAPILLARY_DEG', 1.0, "degrees",
     "a large flat face facing up within this of flat: the capillary (meniscus) defect", "practitioner"),
    ('PQ-09', "Stair-Stepping", 'STAIR_DEG', 10.0, "degrees",
     "a large flat face tilted more than the capillary limit but less than this: stair-stepping, "
     "worse than the capillary defect; 10 degrees and more is fine", "the owner, 2026-11-19"),
    ('PQ-15', "Sharp Density Change", 'STEP_CHANGE_PCT', 15.0, "% points",
     "layer density changing by more than this within STEP_WINDOW_MM (up or down; the empty powder above "
     "the build counts): a thermal shock. A taper of 20 % to 0 over about 7 mm passes, a stop at one "
     "height does not", "the owner's rule, 2026-12-02; numbers proposed (Claude)"),
    ('PQ-15', "Sharp Density Change", 'STEP_WINDOW_MM', 5.0, "mm",
     "... the height over which the change is measured", "the owner (5 - 10 mm), 2026-12-02; 5 proposed"),
    ('PQ-05 - 09', "(all face rules)", 'MIN_AREA_MM2', 2500.0, "mm^2",
     "a flat face counts from this area (50 x 50 mm), in every rule", "Calvin, 2026-12-02"),
)

_VALUES = {r[2]: r[3] for r in RULES}
PARALLEL_TIGHT_DEG = _VALUES['PARALLEL_TIGHT_DEG']
NEAR_TIGHT_MM = _VALUES['NEAR_TIGHT_MM']
PARALLEL_LOOSE_DEG = _VALUES['PARALLEL_LOOSE_DEG']
NEAR_LOOSE_MM = _VALUES['NEAR_LOOSE_MM']
CAPILLARY_DEG = _VALUES['CAPILLARY_DEG']
STAIR_DEG = _VALUES['STAIR_DEG']
MIN_AREA_MM2 = _VALUES['MIN_AREA_MM2']
STEP_CHANGE = _VALUES['STEP_CHANGE_PCT'] / 100.0
STEP_WINDOW_MM = _VALUES['STEP_WINDOW_MM']

VERTICAL_DEG = 10.0     # 5200 Balanced mode (PQ-16): a large flat face this close to vertical shows; about
                        # 10 degrees off vertical is the way out (the owner, 2026-12-10)
VERTICAL_SIN = math.sin(math.radians(VERTICAL_DEG))
SIDE_X_COS = math.cos(math.radians(5.0))    # PA12W (PQ-17): a large vertical face within 5 degrees of facing
                        # +-X may show tiger striping; facing +-Y or tilted off vertical is better (the owner,
                        # 2026-12-10 and 12-11)

# How much each defect of the turn alone weighs in the packer's score, against the Part Quality dial's weight
# (provisional, to be resolved as more experts weigh in; a slider per defect can set these later). Stair-
# stepping weighs little: it only shows above about 50 % (the owner, 2026-12-11).
WEIGHTS = {'up': 1.0, 'shallow': 0.25, 'side_x': 1.0, 'vertical': 1.0}

FACE_NEAR_MM = NEAR_TIGHT_MM            # the farthest any two faces (or a face and a wall) can count
WALL_COS = math.cos(math.radians(PARALLEL_LOOSE_DEG))     # within this of parallel to a wall: may count
FACING_COS = -math.cos(math.radians(PARALLEL_LOOSE_DEG))  # within this of facing each other: may count
CAPILLARY_COS = math.cos(math.radians(CAPILLARY_DEG))
STAIR_COS = math.cos(math.radians(STAIR_DEG))


# The print-quality defects by the defect, not its cause (the owner's colleagues, 2026-12-09): kind ->
# (rule, name, cause in a line, what it looks like and what to do). The names of PQ-05 and PQ-07 are the
# practitioners' (docs/PRINT_QUALITY.md); "Wall Elephant Skin" (PQ-06) and "Stair-Stepping" (PQ-09)
# were proposed by Claude, waiting for the owner to confirm.
DEFECTS = {
    'up': ('PQ-07', "Capillary Defect",
           "A large flat face points straight up",
           "The face comes out cupped: its edges sharp and turned up, its middle sagging a little. "
           "Turn the part so the face does not point up, or tilt it well away (a small tilt shows "
           "Stair-Stepping instead). Faces pointing down are fine."),
    'shallow': ('PQ-09', "Stair-Stepping",
                "A large face lies only a few degrees off the layers",
                "The layers show as steps across the face, worse than the Capillary Defect. Tilt the part "
                "so the face is well away from flat (10 degrees and more), or lay it exactly flat."),
    'wall': ('PQ-06', "Wall Elephant Skin",
             "A large flat face is close to a side wall and parallel to it",
             "The face comes out wrinkled and rough, as with Elephant Skin between two parts. Turn the "
             "part about the vertical (45 degrees is the first thing to try) or move it off the wall."),
    'close': ('PQ-05', "Elephant Skin",
              "Large flat faces of two parts are close together and parallel",
              "Both faces come out wrinkled and rough. Move or turn one of the parts so the faces are "
              "farther apart or no longer parallel."),
}


DEFECTS['vertical'] = ('PQ-16', "Vertical Face (5200 Balanced)",
                       "A large flat face stands within %g degrees of vertical" % VERTICAL_DEG,
                       "In the 5200's Balanced mode large vertical faces show. Tilt the part so the face is "
                       "about 10 degrees off vertical (neither flat, nor a few degrees off flat).")
DEFECTS['side_x'] = ('PQ-17', "Tiger Striping (PA12W)",
                     "A large vertical flat face faces +X or -X",
                     "In PA12W such faces can show stripes. Turn the part so the face faces +Y or -Y, or "
                     "tilt it off vertical.")
EXTRA_KINDS = ('vertical', 'side_x')     # defects that count only when their checkbox is on
EXTRA_ON = ()                            # those switched on (configure(extra=...))
SERIAL = 0                               # goes up with every configure(): what was found before is stale


def configure(capillary_deg=None, stair_deg=None, near_mm=None, min_area_mm2=None, vertical_deg=None, extra=None):
    """Change the thresholds (Part Quality > Thresholds; the owner, 2026-12-10): every module that
    reads them (quality, orient, the packer) sees the new values. None leaves one as it is."""
    global CAPILLARY_DEG, STAIR_DEG, NEAR_TIGHT_MM, MIN_AREA_MM2, VERTICAL_DEG
    global CAPILLARY_COS, STAIR_COS, FACE_NEAR_MM, VERTICAL_SIN, EXTRA_ON, SERIAL
    old = current()
    if capillary_deg is not None:
        CAPILLARY_DEG = float(capillary_deg)
    if stair_deg is not None:
        STAIR_DEG = max(float(stair_deg), CAPILLARY_DEG)
    if near_mm is not None:
        NEAR_TIGHT_MM = float(near_mm)
    if min_area_mm2 is not None:
        MIN_AREA_MM2 = float(min_area_mm2)
    if vertical_deg is not None:
        VERTICAL_DEG = float(vertical_deg)
    if extra is not None:
        EXTRA_ON = tuple(k for k in EXTRA_KINDS if k in extra)
    CAPILLARY_COS = math.cos(math.radians(CAPILLARY_DEG))
    STAIR_COS = math.cos(math.radians(STAIR_DEG))
    FACE_NEAR_MM = NEAR_TIGHT_MM
    VERTICAL_SIN = math.sin(math.radians(VERTICAL_DEG))
    from . import quality
    quality.MIN_AREA = quality.WALL_MIN_AREA = MIN_AREA_MM2
    quality.NEAR = FACE_NEAR_MM
    quality.WALL_NEAR = NEAR_TIGHT_MM
    quality.TOP_COS = CAPILLARY_COS
    quality.STAIR_COS = STAIR_COS
    if current() != old:
        SERIAL += 1


def current():
    """The thresholds configure() takes, as they are now."""
    return dict(capillary_deg=CAPILLARY_DEG, stair_deg=STAIR_DEG, near_mm=NEAR_TIGHT_MM,
                min_area_mm2=MIN_AREA_MM2, vertical_deg=VERTICAL_DEG, extra=EXTRA_ON)


def defect_name(kind):
    return DEFECTS[kind][1]


def defect_cause(kind):
    return DEFECTS[kind][2]


def near_limit(off_deg):
    """How close two flat faces (or a face and the wall it faces) must be to count, in mm, for faces
    `off_deg` degrees off parallel (PQ-05, PQ-06; Calvin, 2026-12-02): NEAR_TIGHT_MM up to
    PARALLEL_TIGHT_DEG, falling linearly to NEAR_LOOSE_MM at PARALLEL_LOOSE_DEG, and 0 (never) beyond.
    Works on arrays."""
    a = np.asarray(off_deg, float)
    f = np.clip((a - PARALLEL_TIGHT_DEG) / max(PARALLEL_LOOSE_DEG - PARALLEL_TIGHT_DEG, 1e-9), 0.0, 1.0)
    out = NEAR_TIGHT_MM + f * (NEAR_LOOSE_MM - NEAR_TIGHT_MM)
    out = np.where(a > PARALLEL_LOOSE_DEG + 1e-9, 0.0, out)
    return float(out) if out.ndim == 0 else out


def near_limit_cos(cos_off):
    """near_limit for the cosine of the angle off parallel (|cos|, 1 = parallel)."""
    c = np.clip(np.abs(np.asarray(cos_off, float)), -1.0, 1.0)
    return near_limit(np.degrees(np.arccos(c)))


def markdown_table():
    """The table of thresholds as docs/PRINT_QUALITY.md carries it."""
    out = ["| Rule | Shown as | Threshold | Value | Meaning | Source |",
           "| --- | --- | --- | --- | --- | --- |"]
    for rid, shown, name, value, unit, meaning, source in RULES:
        out.append(f"| {rid} | {shown} | `{name}` | {value:g} {unit} | {meaning} | {source} |")
    return "\n".join(out)
