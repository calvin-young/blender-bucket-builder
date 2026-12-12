# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings: per-scene monitor settings, the printer profile library (stored in
the add-on preferences so it is shared by all files) and display options."""

import sys

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
                       FloatVectorProperty, IntProperty, PointerProperty, StringProperty)
from bpy.types import AddonPreferences, PropertyGroup

ADDON_ID = __package__
GIB = float(1 << 30)

# Build volumes in millimeters (X, Y, Z).  These only seed the editable
# profile list; nothing else in the add-on depends on them.  The 580+ is the
# owner's 580 with custom firmware, which builds a little more than the
# 332 x 190 x 248 mm HP publishes for the 500 series; the figure is his.
DEFAULT_PROFILES = (
    ("HP MJF 5600", (380.0, 284.0, 380.0)),
    ("HP MJF 1200", (320.0, 165.0, 230.0)),
    ("HP MJF 580", (332.0, 190.0, 248.0)),
    ("HP MJF 580+", (332.6, 198.7, 267.8)),
)

# The built-in list has changed twice.  Libraries made by an earlier version
# are brought up to date: its built-in entries go (unless their size was
# edited), printers the user saved stay.  Every name the list has had, with
# its size and what that printer is called now (None: it is no longer listed):
PROFILES_VERSION = 3
_PROFILES_OLD = {
    # 1.0
    "HP Jet Fusion 5600": ((380.0, 284.0, 380.0), "HP MJF 5600"),
    "HP Jet Fusion 5200": ((380.0, 284.0, 380.0), "HP MJF 5600"),
    "HP Jet Fusion 5000": ((380.0, 284.0, 250.0), None),
    "HP Jet Fusion 4200": ((380.0, 284.0, 380.0), "HP MJF 5600"),
    "HP Multi Jet Fusion 1200": ((320.0, 165.0, 230.0), "HP MJF 1200"),
    "HP Jet Fusion 580 / 540": ((332.0, 190.0, 248.0), "HP MJF 580"),
    # 1.1
    "HP MJF 4XXX/5XXX": ((380.0, 284.0, 380.0), "HP MJF 5600"),
    "HP MJF 5XX": ((332.0, 190.0, 248.0), "HP MJF 580"),
}


def prefs(context=None):
    context = context or bpy.context
    addon = context.preferences.addons.get(ADDON_ID)
    return addon.preferences if addon else None


def settings(scene):
    return getattr(scene, "bucket_builder", None)


def active(st):
    """True if anything is being monitored in a scene with these settings."""
    return st is not None and (st.detect_collisions or st.monitor_volume)


def report_on(st):
    """Whether the Build Report works out the build: for Evaluate Density, and for Evaluate Part
    Quality, whose defects come from the same evaluation."""
    return st is not None and (st.report_density or getattr(st, 'check_quality', False))


def volume_shown(st):
    """The build volume is drawn: its own checkbox, under the main switch."""
    return st.monitor_volume and st.show_volume


def volume_checked(st):
    """Parts are checked against the build volume."""
    return st.monitor_volume and st.use_volume


SETTINGS_VERSION = 3      # 2: one clearance, one wall gap, the packer's time in minutes (1.9.4)
                          # 3: Evaluate Part Quality is its own switch (1.9.5)


def migrate_settings(scene):
    """Settings stored by 1.9.3 and before under their old meaning. The checker and the packer had a
    clearance and a wall gap each; the shared ones keep the checker's value when it was set, and
    otherwise take the packer's when the packer was the one using it (the checker didn't check). The
    packer's time was in seconds. Values left at their defaults take the new defaults (wall gap 2 mm).
    Returns True if anything was changed."""
    st = settings(scene)
    if st is None or st.get('bb_settings_version', 0) >= SETTINGS_VERSION:
        return False
    old_gap, old_wall, old_time = st.get('pack_gap'), st.get('pack_wall_gap'), st.get('pack_time')
    if old_gap is not None and not st.use_clearance and not st.is_property_set('clearance_mm'):
        st.clearance_mm = float(old_gap)
    if old_wall is not None and not st.use_wall_clearance and not st.is_property_set('wall_clearance_mm'):
        st.wall_clearance_mm = float(old_wall)
    if old_time is not None:
        st.pack_minutes = float(old_time) / 60.0
    if st.get('bb_settings_version', 0) < 3 and st.report_density and st.show_pq:
        st.check_quality = True              # (print-quality notes were part of Evaluate Density)
    for k in ('pack_gap', 'pack_wall_gap', 'pack_time'):
        if k in st:
            del st[k]
    st['bb_settings_version'] = SETTINGS_VERSION
    return True


def migrate_scene(scene):
    """Bring the settings of a scene saved by version 1.0 or 1.1 up to date:
    there was one switch for everything then.  Returns True if anything was
    changed."""
    st = settings(scene)
    if st is None or not st.enabled:
        return False
    st.enabled = False
    if not (st.is_property_set("detect_collisions") or st.is_property_set("monitor_volume")):
        st.detect_collisions = True
        st.monitor_volume = True
    return True


_installed = [False, None]


def installed_memory():
    """Memory installed in the computer in bytes, or None if that cannot be
    found out."""
    if _installed[0]:
        return _installed[1]
    total = None
    try:
        if sys.platform == 'win32':
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            status = MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                total = int(status.ullTotalPhys)
        else:
            import os
            total = int(os.sysconf('SC_PHYS_PAGES')) * int(os.sysconf('SC_PAGE_SIZE'))
    except Exception:
        total = None
    if total is not None and total <= 0:
        total = None
    _installed[0] = True
    _installed[1] = total
    return total


def automatic_memory_limit():
    """What the checker may use when the preference is left on automatic: a
    fifth of the installed memory, but between 1 and 16 GiB."""
    total = installed_memory()
    if total is None:
        return int(3 * GIB)
    return int(min(max(0.2 * total, 1 * GIB), 16 * GIB))


def memory_limit(context=None):
    """Bytes the checker's cached data may take (the Memory preference)."""
    p = prefs(context)
    gb = p.memory_gb if p is not None else 0.0
    if gb <= 0.0:
        return automatic_memory_limit()
    return int(gb * GIB)


# ---------------------------------------------------------------------------
# update callbacks (kept tiny: they only poke the monitor)
# ---------------------------------------------------------------------------

def _poke(self, context):
    from . import monitor
    monitor.on_settings_changed(context.scene if context else None)
    _sync_snap(context)


def _sync_snap(context):
    """The snap wireframe follows the build volume (see arrange.sync_snap)."""
    st = settings(context.scene) if context and context.scene else None
    if st is None or not (st.snap_to_volume or _has_helper(context.scene)):
        return
    from . import arrange
    try:
        arrange.sync_snap(context.scene, context)
    except Exception as ex:
        print("Bucket Builder: snap wireframe:", ex)


def _has_helper(scene):
    from . import arrange
    return arrange.find_helper(scene) is not None


def pq_config(st):
    """The Part Quality thresholds and material / mode rules of the scene, as pq_rules.configure takes
    them (also handed to the packer)."""
    extra = []
    if getattr(st, 'pq_pa12w', False):
        extra.append('side_x')
    if getattr(st, 'pq_5200_balanced', False):
        extra.append('vertical')
    return dict(capillary_deg=float(st.pq_capillary_deg), stair_deg=float(st.pq_stair_deg),
                near_mm=float(st.pq_near_mm), min_area_mm2=float(st.pq_min_area_mm2),
                vertical_deg=float(st.pq_vertical_deg), extra=tuple(extra))


def apply_pq(st):
    """Make the scene's thresholds the ones every check uses (cheap when nothing changed)."""
    from .pack import pq_rules
    try:
        cfg = pq_config(st)
    except Exception:                                    # noqa: BLE001  (an old file mid-load)
        return
    if cfg != pq_rules.current():
        pq_rules.configure(**cfg)


def _poke_pq(self, context):
    apply_pq(self)
    _poke(self, context)


def _poke_enabled(self, context):
    from . import monitor
    monitor.on_enabled_changed(context.scene if context else None)
    _sync_snap(context)                   # (the snap wireframe goes with the build volume's monitor)


def _poke_report(self, context):
    from . import monitor
    monitor.on_report_changed(context.scene if context else None)


def _poke_redraw(self, context):
    from . import monitor
    monitor.tag_redraw_all()


def _dense_toggled(self, context):
    from . import ops
    if self.show_dense:
        ops.crosscut_dense(self.id_data)
    else:
        ops.crosscut_clear(self.id_data)
    _poke_redraw(self, context)


def _poke_prefs(self, context):
    from . import monitor
    monitor.on_prefs_changed()


def _poke_volume(self, context):
    """Editing the size by hand turns the selection into a custom volume."""
    scene = context.scene if context else None
    st = settings(scene) if scene else None
    if st is not None and not st.lock_printer_name:
        p = prefs(context)
        match = False
        if p is not None:
            name = current_printer_name(st)
            for prof in p.profiles:
                if prof.name == name and _same_size(prof.size, st.volume_size):
                    match = True
                    break
        if not match and st.printer != "Custom":
            st.lock_printer_name = True
            st.printer_last = name        # (which printer the size was started from)
            st.printer = "Custom"
            st.lock_printer_name = False
    _poke(self, context)


# ---------------------------------------------------------------------------
# property groups
# ---------------------------------------------------------------------------

class BucketBuilderProfile(PropertyGroup):
    """One printer build volume in the user's library"""
    size: FloatVectorProperty(
        name="Build Volume", description="Usable build volume in millimeters",
        size=3, subtype='XYZ', min=1.0, soft_max=1000.0, precision=1, step=100,
        default=(380.0, 284.0, 380.0))
    layer_mm: FloatProperty(
        name="Layer Thickness", default=0.08, min=0.005, max=1.0, precision=3, step=1,
        description="The printer's layer thickness in millimeters (HP MJF: 0.08), for the layer "
                    "numbers of the Layer Density plot")


class BucketBuilderIgnoredProblem(PropertyGroup):
    """A problem the user has chosen to ignore (see ``Monitor.ignored``)"""
    kind: StringProperty()        # 'PAIR' (two parts), 'VOLUME' or 'WALL' (one part)
    a: PointerProperty(type=bpy.types.Object)
    b: PointerProperty(type=bpy.types.Object)
    lock: BoolProperty()          # stays ignored whatever happens to the parts
    # What the problem looked like when it was ignored.  It counts as the same
    # problem, and stays ignored, for as long as this still describes it.
    sig: FloatVectorProperty(size=12)
    aux: FloatVectorProperty(size=8)
    geo: StringProperty()


def _bucket_renamed(self, context):
    from . import buckets
    buckets.renamed(self)


def _bucket_picked(self, context):
    from . import buckets
    buckets.pick(context, self.id_data, self.bucket_index)


def _bucket_hide_get(self):
    from . import buckets
    return buckets.is_hidden(self)


def _bucket_hide_set(self, value):
    from . import buckets
    buckets.set_hidden(self, value)


class BucketBuilderBucket(PropertyGroup):
    """One bucket of a file with several: its collection, and its printer and build volume while
    another bucket is the active one (the active bucket's are the scene's own settings)"""
    name: StringProperty(name="Name", description="The bucket's name (also its collection's)",
                         update=_bucket_renamed)
    # None for the first bucket: it holds every part that is in no other bucket's collection
    collection: PointerProperty(type=bpy.types.Collection)
    printer: StringProperty()
    printer_last: StringProperty()
    volume_size: FloatVectorProperty(size=3, default=DEFAULT_PROFILES[0][1])
    volume_align: StringProperty(default='CORNER')
    volume_offset: FloatVectorProperty(size=3)
    layer_mm: FloatProperty(default=0.08)
    # the eye in the list of buckets: its collection hidden in the view layer (the Outliner's eye)
    hide: BoolProperty(name="Hide in Viewport",
                       description="Hide or show this bucket's parts in the viewport. The active bucket is "
                                   "always shown: it is the one that is checked, packed and exported",
                       get=_bucket_hide_get, set=_bucket_hide_set)
    hide_first: BoolProperty(options={'HIDDEN'})    # the first bucket has no collection: its own state
    # buckets packed together (one job's overflow, or one alternative of Compare Layouts) share a group:
    # one outline color (buckets.color_of); 0: none
    group: IntProperty(options={'HIDDEN'})
    # the alternative of Compare Layouts this bucket shows ('QUALITY', ...; '': a real bucket)
    alt: StringProperty(options={'HIDDEN'})


def _alt_color(self):
    from . import buckets
    return buckets.group_color(self.group)[:3]


class BucketBuilderAlternative(PropertyGroup):
    """One layout of Compare Layouts: what it was packed for and how it came out"""
    key: StringProperty()
    name: StringProperty()
    group: IntProperty()
    color: FloatVectorProperty(name="Color", subtype='COLOR_GAMMA', size=3, get=_alt_color,
                               description="The outline color of this layout's buckets")
    done: BoolProperty()
    buckets: IntProperty()
    placed: IntProperty()
    total: IntProperty()
    height: FloatProperty()
    density: FloatProperty()
    walls: IntProperty()
    pairs: IntProperty()
    up: IntProperty()
    seconds: FloatProperty()


class BucketBuilderSettings(PropertyGroup):
    """Per-scene settings of the build monitor"""

    # (versions 1.0 and 1.1 had one switch for everything; see migrate_scene)
    enabled: BoolProperty(default=False, options={'HIDDEN'})
    detect_collisions: BoolProperty(
        name="Detect Collisions",
        description="Check every part against its neighbors while you arrange the build: "
                    "parts that touch or cut through each other, and parts that are closer "
                    "than the clearance",
        default=False, update=_poke_enabled)
    monitor_volume: BoolProperty(
        name="Monitor Build Volume",
        description="Show the printer's build volume and check that every part is inside it. "
                    "While this is off the volume is neither drawn nor checked, whatever the "
                    "two checkboxes below say",
        default=False, update=_poke_enabled)

    report_density: BoolProperty(
        name="Evaluate Density",
        description="Work out the build's density, packed height and the density of every "
                    "layer, against the printer's build area, and its print-quality issues. Needs one of the two checks "
                    "above, which read the parts",
        default=False, update=_poke_report)

    # the packer (experimental)
    pack_mode: EnumProperty(
        name="Default Rotation", default='FREE',
        items=(('FIXED', "Fixed", "Keep each part's rotation; only move it"),
               ('Z', "About Z", "Turn parts about the vertical axis"),
               ('FREE', "Free", "Any of the 24 axis-aligned orientations of a part's principal axes"),
               ('TILT', "Tilt Range", "Upright as it is, leaning between Least and Most degrees off vertical, "
                "turned about the vertical with Turn About Z")),
        description="How the packer may turn the parts (a part's own setting overrides this)")
    pack_tilt_min: FloatProperty(
        name="Least Tilt", default=0.0, min=0.0, max=90.0, precision=1,
        description="With Tilt Range: the least a part leans off vertical, in degrees")
    pack_tilt_max: FloatProperty(
        name="Most Tilt", default=20.0, min=0.0, max=90.0, precision=1,
        description="With Tilt Range: the most a part leans off vertical, in degrees")
    pack_tilt_spin: BoolProperty(
        name="Turn About Z", default=True,
        description="With Tilt Range: also turn parts about the vertical, by the Turn Step")
    # Since 1.9.4 the checker and the packer share one clearance and one wall gap (the owner,
    # 2026-12-10): these two names stay for scripts and old files, and read and write the shared ones.
    pack_gap: FloatProperty(
        name="Clearance Between Parts", min=0.0, soft_max=20.0, precision=2,
        get=lambda self: self.clearance_mm, set=lambda self, v: setattr(self, 'clearance_mm', v),
        description="The same setting as Clearance Between Parts (kept for scripts)")
    pack_wall_gap: FloatProperty(
        name="Wall Gap", min=0.0, soft_max=30.0, precision=2,
        get=lambda self: self.wall_clearance_mm, set=lambda self, v: setattr(self, 'wall_clearance_mm', v),
        description="The same setting as Wall Gap (kept for scripts)")
    pack_max_density: FloatProperty(
        name="Max Density", default=10.0, min=0.0, max=100.0, precision=1, subtype='NONE',
        description="Highest 3D density (part volume / build area x packed height) in percent; "
                    "the packer builds higher rather than exceed it. 0: no limit")
    pack_z_step: FloatProperty(
        name="Turn Step", default=30.0, min=1.0, max=180.0, precision=0,
        description="Degrees between the turns about Z the packer tries")
    pack_cell: FloatProperty(
        name="Cell Size", default=1.0, min=0.25, max=5.0, precision=2,
        description="Voxel size of the packer in millimeters; smaller packs tighter and slower")
    pack_effort: EnumProperty(
        name="Search Time", default='STANDARD',
        items=(('QUICK', "Quick", "The first layout and a few seconds of looking for better ones (15 s): "
                "for a quick look, or a day's work that just has to go in"),
               ('STANDARD', "Normal", "Looks for better layouts for the Time given (1 minute by default)"),
               ('BEST', "Thorough", "Keeps looking, starting afresh now and then, and stops by itself once "
                "nothing better has turned up for a while (Give Up After), at most for the Time Limit: for "
                "a build that matters"),
               ('OVERNIGHT', "Overnight", "Keeps looking until it is stopped or the build cannot get lower, "
                "at most for the Overnight Limit: leave it running and take the best layout in the morning")),
        description="How hard the packer tries. It keeps the best layout found so far, so it can be "
                    "stopped at any time")
    pack_minutes: FloatProperty(
        name="Minutes", default=1.0, min=0.0, soft_max=30.0, precision=1, step=10,
        description="How long the packer looks for better layouts after its first one, in minutes "
                    "(it stops sooner when the build cannot get lower). If parts are still left out, or "
                    "the build is near the top, it takes up to this long once more. 0: the first layout only")
    # seconds, for scripts and the files of 1.9.3 and before (the owner typed 10 meaning minutes)
    pack_time: FloatProperty(
        name="Time (s)", min=0.0,
        get=lambda self: self.pack_minutes * 60.0, set=lambda self, v: setattr(self, 'pack_minutes', v / 60.0),
        description="Time in seconds (the same setting as Time in minutes)")
    pack_best_hours: FloatProperty(
        name="Time Limit", default=2.0, min=0.05, soft_max=48.0, precision=2,
        description="Search Time Thorough: the longest the packer may run, in hours")
    pack_jiggle_time: FloatProperty(
        name="Jiggle Time", default=60.0, min=1.0, soft_max=600.0, precision=0, subtype='TIME_ABSOLUTE',
        description="The longest Jiggle may run, in seconds (it stops sooner once every rule is kept)")
    pack_jiggle_minor: BoolProperty(
        name="Small Turns", default=False,
        description="Jiggle may turn a stuck part a few degrees (up to 4) about its own center")
    pack_jiggle_major: BoolProperty(
        name="Quarter Turns", default=False,
        description="Jiggle may turn a stuck part by 90 or 180 degrees where it is")
    pack_jiggle_reseat: BoolProperty(
        name="Move Elsewhere", default=True,
        description="Jiggle may take out a part that small moves cannot free and place it again "
                    "in free room elsewhere in the build (up to three parts)")
    pack_overnight_hours: FloatProperty(
        name="Overnight Limit", default=12.0, min=0.1, soft_max=72.0, precision=1,
        description="Search Time Overnight: the longest the packer may run, in hours")
    pack_stall_minutes: FloatProperty(
        name="Give Up After", default=10.0, min=0.5, soft_max=120.0, precision=1,
        description="Search Time Thorough: stop once no better layout has turned up for this many minutes")
    pack_preset: EnumProperty(
        name="Priority", default='OVERNIGHT',
        items=(('OVERNIGHT', "Big Parts First", "Default. Largest parts are placed first, so if the job doesn't "
                "fit, the small parts are left over (easy to fit in the next build, and a big failed part is "
                "reprinted sooner). Then as low as possible"),
               ('COUNT', "Most Parts", "As many parts as possible, smallest first: when the job doesn't fit, "
                "big parts may be left over. Then as low as possible"),
               ('RUSH', "Lowest Build", "Largest first, then the lowest build height (shortest print), "
                "however uneven the density from layer to layer"),
               ('QUALITY', "Even Layers", "Largest first, then the most even density from layer to layer "
                "(even heat through the build), even if a little taller")),
        description="What counts most when not everything fits, and after that: like the "
                    "packing strategy of other print-prep packers")
    pack_quality: IntProperty(
        name="Part Quality", default=50, min=0, max=100, subtype='PERCENTAGE',
        description="How much part quality counts against packing density. 0 %: fit as much as possible "
                    "and as low as possible, whatever the faces look like. 100 %: large flat "
                    "faces kept apart, off the side walls and not facing up, even layers, and height counts "
                    "little unless the build is close to the top of the volume. Gaps and the density limit "
                    "are kept at every setting")
    pack_keep_low: BoolProperty(
        name="Keep Parts Low", default=False,
        description="Leave every part as low as it goes, even if the layers end up uneven "
                    "(for a build you fill up by hand afterwards). Otherwise parts are lifted where "
                    "that evens out the density from layer to layer")
    pack_last: StringProperty(options={'SKIP_SAVE'})

    use_clearance: BoolProperty(
        name="Clearance Between Parts",
        description="Warn when two parts are closer to each other than the distance beside "
                    "this (in millimeters)",
        default=True, update=_poke)
    clearance_mm: FloatProperty(
        name="Clearance Between Parts",
        description="Minimum gap between parts, in millimeters: the packer keeps it, and the build check "
                    "warns about closer pairs while Clearance Between Parts is ticked",
        default=5.0, min=0.0, soft_max=20.0, precision=2, step=50, update=_poke)

    clearance_aim_mm: FloatProperty(
        name="Preferred Clearance",
        description="The clearance parts should have where there is room, in millimeters: Fix Issues "
                    "with Relax spends spare room raising gaps toward it. The clearance beside "
                    "Clearance Between Parts stays the least, below which a pair is a warning",
        default=10.0, min=0.0, soft_max=30.0, precision=2, step=50)
    pack_leave_room: BoolProperty(
        name="Leave Room for More Parts",
        description="Pack dense and low, leaving the rest of the volume free for parts added later. "
                    "Off: at the end the parts are spread out to take all the room they have, from "
                    "each other and from the walls, without raising the build",
        default=False)
    pack_center: BoolProperty(
        name="Center in Bucket",
        description="At the end, move the packed parts together to the middle of the bucket in X and Y, "
                    "so a build that doesn't fill the floor is not pushed into a corner. The gaps between "
                    "parts and the heights stay as they are. A bucket with locked parts is left in place",
        default=True)
    pack_overflow: BoolProperty(
        name="Overflow Into New Buckets",
        description="Pack From Scratch: parts that don't fit go into a new bucket with the same printer, "
                    "beside this one, and so on until every part is in. Off: they wait beside the bucket",
        default=True)
    compare_quality: BoolProperty(
        name="Print Quality First",
        description="A layout that keeps flat faces off the walls and apart and holds the density low, "
                    "in more buckets if needed", default=True)
    compare_fewest: BoolProperty(
        name="Fewest Buckets",
        description="A layout that fits as many parts in a bucket as it can, at the cost of print quality",
        default=True)
    compare_current: BoolProperty(
        name="Current Settings",
        description="A layout with the settings of this panel", default=False)
    pack_relax: BoolProperty(
        name="Relax",
        description="After fixing, spend spare room raising the gaps between parts toward the Preferred "
                    "Clearance (without tightening the layout)",
        default=True)

    detect_enclosed: BoolProperty(
        name="Parts Inside Parts",
        description="Also report a part that lies completely inside another one although "
                    "their surfaces do not touch. This needs closed meshes: switch it off if "
                    "open shells cause false alarms",
        default=True, update=_poke)
    ignore_hidden: BoolProperty(
        name="Ignore Hidden Parts",
        description="Leave parts that are hidden in the viewport out of the checks, the Build "
                    "Report and packing. A hidden part inside the build volume is still named "
                    "in the verdict. When this is off a hidden part is checked like any other. "
                    "(A part that is disabled in viewports, or whose collection is excluded "
                    "from the view layer, is never checked)",
        default=True, update=_poke)

    unit_mode: EnumProperty(
        name="Units", description="How scene coordinates map to millimeters",
        items=(('AUTO', "Auto", "1 unit = 1 mm, unless the scene's units say otherwise (a unit scale "
                "other than 1). Never guessed from the parts"),
               ('MM', "1 unit = 1 mm", "Coordinates are millimeters, whatever the scene "
                "unit settings say"),
               ('SCENE', "Scene Units", "Use the scene's unit scale as it is")),
        default='AUTO', update=_poke)

    last_message: StringProperty(
        name="Last Result", description="What the last pack or fix did", default="",
        options={'SKIP_SAVE'})
    show_dense: BoolProperty(
        name="Show Dense Layers",
        description="Mark the bands of dense layers (the orange dots of the layer density) in the viewport. "
                    "With Crosscut, also cut the build through the densest band",
        default=False, update=_dense_toggled)
    dense_band: IntProperty(default=0, min=0, options={'HIDDEN'})   # the band the arrows are at (#53)
    check_mesh: BoolProperty(
        name="Check Part Meshes",
        description="Name the parts whose mesh is not a closed solid: open edges, edges shared by more than "
                    "two faces, faces that disagree about which way is out, or a part inside out "
                    "(also from a negative scale). A printer may not make such a part as you expect",
        default=True, update=_poke)
    check_quality: BoolProperty(
        name="Evaluate Part Quality",
        description="Find the print-quality defects the build will have (Capillary Defect, Stair-Stepping, "
                    "Elephant Skin, Wall Elephant Skin), list them in the Problems list and show them in the "
                    "viewport. They are notes: they never fail the build",
        default=False, update=_poke)
    pq_pa12w: BoolProperty(
        name="Avoid Side-Facing Flat Surfaces (PA12W)",
        description="PA12W: large vertical flat faces facing +X or -X can show tiger striping. Count them as a "
                    "defect (Tiger Striping); facing +Y or -Y, or tilted off vertical, is better",
        default=False, update=_poke_pq)
    pq_5200_balanced: BoolProperty(
        name="Avoid Large Flat Vertical Surfaces (5200 Balanced)",
        description="HP 5200 in Balanced mode: large vertical flat faces show. Count them as a defect (Vertical "
                    "Face); about 10 degrees off vertical is better",
        default=False, update=_poke_pq)
    pq_prefer_down: BoolProperty(
        name="Prefer Faces Down",
        description="Large flat faces come out better facing down than up: among orientations with the same "
                    "defects, the packer and Suggest Orientation prefer those that turn them down",
        default=False, update=_poke)
    pq_capillary_deg: FloatProperty(
        name="Capillary Defect", description="A large flat face within this many degrees of pointing up shows "
        "the Capillary Defect", default=1.0, min=0.0, max=10.0, precision=1, update=_poke_pq)
    pq_stair_deg: FloatProperty(
        name="Stair-Stepping", description="A large face up to this many degrees off the layers shows the steps",
        default=10.0, min=0.0, max=45.0, precision=1, update=_poke_pq)
    pq_near_mm: FloatProperty(
        name="Elephant Skin", description="Large flat faces facing each other (or a side wall) closer than this, "
        "in millimeters, count (within 1 degree of parallel; nearer when they are further off parallel)",
        default=10.0, min=0.0, soft_max=50.0, precision=1, update=_poke_pq)
    pq_min_area_mm2: FloatProperty(
        name="Large Faces From", description="A flat face counts in every rule from this area, in square "
        "millimeters (2500: 50 x 50 mm)", default=2500.0, min=1.0, soft_max=20000.0, precision=0, step=10000,
        update=_poke_pq)
    pq_vertical_deg: FloatProperty(
        name="Vertical Face", description="With the 5200 Balanced rule on: a large flat face within this many "
        "degrees of vertical counts", default=10.0, min=0.0, max=45.0, precision=1, update=_poke_pq)
    pq_show: EnumProperty(
        name="Show", options={'ENUM_FLAG'},
        items=(('up', "Capillary Defect", "Large flat faces pointing up (PQ-07)"),
               ('shallow', "Stair-Stepping", "Large faces a few degrees off the layers (PQ-09)"),
               ('close', "Elephant Skin", "Large flat faces of two parts close and parallel (PQ-05)"),
               ('wall', "Wall Elephant Skin", "Large flat faces close and parallel to a side wall (PQ-06)"),
               ('side_x', "Tiger Striping", "Large vertical flat faces facing +-X, with the PA12W rule on (PQ-17)"),
               ('vertical', "Vertical Face", "Large vertical flat faces, with the 5200 Balanced rule on (PQ-16)")),
        default={'up', 'shallow', 'close', 'wall', 'side_x', 'vertical'}, update=_poke,
        description="Which defects are listed and shown (the others are ignored)")
    show_pq: BoolProperty(
        name="Print-Quality Notes",
        description="With Evaluate Density on, list the print-quality defects it expects (Capillary Defect, "
                    "Stair-Stepping, Wall Elephant Skin, Elephant Skin) in the Problems list and shade them in "
                    "the viewport. They are notes: they never fail the build",
        default=True, update=_poke)
    dynamic_bucket_size: BoolProperty(
        name="Dynamic Bucket Sizing",
        description="In a scene whose units leave it open (unit scale 1), decide from the first parts read "
                    "whether a unit is a millimeter or a meter, and size the bucket to match. Off: 1 unit = 1 mm, "
                    "and parts that look 1000 times off are named with a button to scale them",
        default=False, update=_poke)

    use_volume: BoolProperty(
        name="Check Build Volume", description="Warn when parts reach outside the build volume",
        default=True, update=_poke)
    use_wall_clearance: BoolProperty(
        name="Wall Gap",
        description="Warn when a part inside the build volume is closer to a side wall (X "
                    "and Y) than the distance beside this (in millimeters). The top and the "
                    "bottom are not checked",
        default=False, update=_poke)
    wall_clearance_mm: FloatProperty(
        name="Wall Gap", description="Distance parts should keep from the side walls, in millimeters: "
        "the packer keeps it, and the build check warns about parts closer when Wall Gap is ticked",
        default=2.0, min=0.0, soft_max=50.0, precision=2, step=50, update=_poke)
    show_volume: BoolProperty(
        name="Show Build Volume", description="Draw the build volume in the viewport",
        default=True, update=_poke)
    printer: StringProperty(
        name="Printer", description="Name of the printer profile the volume came from",
        default=DEFAULT_PROFILES[0][0])
    lock_printer_name: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    # the printer whose size was edited by hand (the scene's printer is then
    # "Custom"): the one the disk button stores the new size in
    printer_last: StringProperty(default="", options={'HIDDEN'})
    volume_size: FloatVectorProperty(
        name="Size", description="Build volume in millimeters",
        size=3, subtype='XYZ', min=1.0, soft_max=1000.0, precision=1, step=100,
        default=DEFAULT_PROFILES[0][1], update=_poke_volume)
    grid_new_parts: BoolProperty(
        name="Lay Out Imported Parts", default=False,
        description="After an import, put the new parts on a grid beside the bucket, so each can be seen "
                    "and picked before packing (#73)", update=lambda self, ctx: __import__(__package__ + '.parttools', fromlist=['seed']).seed(ctx.scene))
    snap_to_volume: BoolProperty(
        name="Snap to Build Volume",
        description="While this is on, parts snap to the edges and corners of the build volume "
                    "with Blender's own snapping (hold Ctrl while moving). It adds a wireframe "
                    "of the volume that cannot be selected, is not rendered and is not checked",
        default=False, update=lambda self, context: _sync_snap(context))
    volume_align: EnumProperty(
        name="Origin", description="Where the build volume sits relative to the scene origin",
        items=(('CORNER', "Corner", "The scene origin is the lower front left corner"),
               ('CENTER_XY', "Centered", "Centered on the origin in X and Y, standing on Z = 0"),
               ('CENTER', "Centered XYZ", "Centered on the origin in all three axes")),
        default='CORNER', update=_poke)
    volume_offset: FloatVectorProperty(
        name="Offset", description="Extra shift of the build volume in millimeters",
        size=3, subtype='XYZ', precision=1, step=100, default=(0.0, 0.0, 0.0), update=_poke)
    layer_mm: FloatProperty(
        name="Layer Thickness", default=0.08, min=0.005, max=1.0, precision=3, step=1,
        description="The printer's layer thickness in millimeters (HP MJF: 0.08), for the layer "
                    "numbers of the Layer Density plot")

    show_stairs: BoolProperty(
        name="Stair-Stepping Lines",
        description="Draw the printer's layer lines on the parts where they will show as steps: only where "
                    "neighboring lines lie farther apart on the surface than Visible From (faces a few "
                    "degrees off flat). On steep faces the lines lie close and the steps don't show",
        default=True, update=_poke_redraw)
    stair_spacing_mm: FloatProperty(
        name="Visible From",
        description="Layer lines this far apart on the surface, or farther, show as steps and are drawn "
                    "(0.5 mm with 0.08 mm layers: faces under about 9 degrees off flat)",
        default=0.5, min=0.05, soft_max=5.0, precision=2, step=10, unit='NONE', update=_poke_redraw)
    # the problem the user last went to: which one it is, and where it was in the list
    problem_key: StringProperty(default="", options={'HIDDEN', 'SKIP_SAVE'})
    problem_index: IntProperty(default=-1, options={'HIDDEN', 'SKIP_SAVE'})
    isolate: BoolProperty(
        name="Isolate",
        description="Show the parts of the problem you go to on their own (local view)",
        default=False, options={'SKIP_SAVE'})
    ignored_problems: CollectionProperty(type=BucketBuilderIgnoredProblem)
    # several buckets in one file (buckets.py): empty for a file with one bucket, as before
    buckets: CollectionProperty(type=BucketBuilderBucket)
    bucket_index: IntProperty(name="Bucket", description="The bucket that is checked, packed and exported",
                              default=0, min=0, update=_bucket_picked)
    bucket_live: IntProperty(default=0, options={'HIDDEN'})     # whose printer and volume the scene's settings are
    # Compare Layouts (compare.py): the layouts on show, until one is kept
    alternatives: CollectionProperty(type=BucketBuilderAlternative)


def _tab(source, name, description):
    """The color of a kind of problem as the list of problems shows it: a
    slim tab at the left end of a row.  Blender has no way to give a row of a
    panel a color, and its text can only be red; what it does have is the
    color swatch, which shows any color and, grayed out, shows it mutedly.
    These properties exist to be drawn like that.  They follow the color the
    kind has in the viewport and cannot be set."""
    def get(self):
        if source is None:
            return (0.5, 0.5, 0.5)
        c = getattr(self, source)
        return (c[0], c[1], c[2])

    def set(self, value):
        pass

    return FloatVectorProperty(name=name, description=description, subtype='COLOR_GAMMA', size=3,
                               min=0.0, max=1.0, get=get, set=set, options={'SKIP_SAVE'})


class BucketBuilderRow(PropertyGroup):
    """A row of the list of problems.  Blender's list widget wants a
    collection to go through; what a row shows comes from the monitor (see
    ui.BUCKETBUILDER_UL_problems), so these hold nothing."""


ROW_STEP = 64
ROW_MAX = 4096


def ensure_rows(n):
    """Have at least ``n`` rows for the list of problems to show (never from
    a draw function: this writes)."""
    try:
        rows = bpy.context.window_manager.bucket_builder_rows
    except Exception:
        return
    have = len(rows)
    if have >= min(n, ROW_MAX):
        return
    for _ in range(min(ROW_MAX, (n // ROW_STEP + 1) * ROW_STEP) - have):
        rows.add()


def _row_get(self):
    """The row of the list that is lit: the problem the user is at."""
    from . import monitor
    try:
        scene = bpy.context.scene
        mon = monitor.get(scene)
        if mon is None:
            return -1
        obj = bpy.context.view_layer.objects.active
        return mon.list_index(settings(scene), obj.name if obj is not None and obj.select_get() else None)
    except Exception:
        return -1


def _row_set(self, value):
    """A click on a row of the list: go to that problem."""
    from . import ops
    try:
        ops.pick_problem(bpy.context, int(value))
    except Exception:
        import traceback
        traceback.print_exc()


def _relocate(self, context):
    from . import ui
    ui.relocate()


class BucketBuilderPreferences(AddonPreferences):
    bl_idname = ADDON_ID

    # where the panels live (#38; the same names as Crosscut's, portfolio decision D3)
    panel_location: EnumProperty(
        name="Panel Location",
        description="Where Bucket Builder's panels are: the 3D Viewport's sidebar, or the Scene tab of "
                    "the Properties editor",
        items=(('SIDEBAR', "Sidebar", "In the 3D Viewport's sidebar (N)"),
               ('SCENE', "Scene Properties", "In the Properties editor, Scene tab")),
        default='SIDEBAR', update=_relocate)
    sidebar_tab: StringProperty(
        name="Sidebar Tab", description="The sidebar tab of the checks, the build volume and the report "
                                        "(the same name as Packer Tab puts everything in one tab)",
        default="Bucket Monitor", update=_relocate)
    packer_tab: StringProperty(
        name="Packer Tab", description="The sidebar tab of Autopacking and Manual Packing",
        default="Bucket Packer", update=_relocate)

    display_migrated: BoolProperty(default=False)
    profiles: CollectionProperty(type=BucketBuilderProfile)
    profiles_seeded: BoolProperty(default=False)
    profiles_version: IntProperty(default=0)

    # 'COLOR_GAMMA': these are colors of the screen, as theme colors are,
    # and the overlay draws exactly these values.  (As plain 'COLOR' Blender
    # took them for scene colors and showed them paler here than in the
    # viewport.)
    # what the viewport shows: preferences since 1.12 (the owner, 2026-12-11); the scene names stay
    # as aliases (DISPLAY_SETTINGS)
    show_overlay: BoolProperty(
        name="Problem Overlay", description="Draw collision, clearance and out-of-volume regions",
        default=True, update=_poke_redraw)
    show_tint: BoolProperty(
        name="Tint Colliding Parts",
        description="Shade every part that collides with another one, so the parts at fault "
                    "stand out in a crowded build",
        default=True, update=_poke_redraw)
    show_curves: BoolProperty(
        name="Intersection Outlines",
        description="Draw the curve along which two colliding parts cut through each other",
        default=False, update=_poke_redraw)
    show_gap_lines: BoolProperty(
        name="Closest-Distance Lines",
        description="Draw a line between the two closest points of parts that are too close",
        default=True, update=_poke_redraw)
    show_markers_collision: BoolProperty(
        name="Collision Markers",
        description="Mark every collision, and every part outside the build volume, with a ring",
        default=False, update=_poke_redraw)
    show_markers_clearance: BoolProperty(
        name="Clearance Markers",
        description="Mark every clearance and wall-gap warning with a ring",
        default=True, update=_poke_redraw)
    show_labels_clearance: BoolProperty(
        name="Clearance Distance Labels",
        description="Write the distance next to every clearance and wall-gap warning",
        default=True, update=_poke_redraw)
    local_view_mode: EnumProperty(
        name="In Local View",
        description="What a viewport shows while it is in local view (isolating a problem "
                    "puts its parts in local view)",
        items=(('SHOWN', "Parts in View",
                "The problems of the parts in the view. A part outside the view that one of "
                "them runs into appears as a ghost, so nothing new goes unnoticed"),
               ('ALL', "Whole Build",
                "Every problem of the build, also those among parts that are not in the view")),
        default='SHOWN', update=_poke_redraw)
    show_hud: BoolProperty(
        name="Status Badge", description="Show the large pass / fail badge in the viewport",
        default=True, update=_poke_redraw)

    color_collision: FloatVectorProperty(
        name="Collision", subtype='COLOR_GAMMA', size=4, min=0.0, max=1.0,
        default=(1.0, 0.08, 0.05, 1.0), update=_poke_redraw)
    color_clearance: FloatVectorProperty(
        name="Clearance", subtype='COLOR_GAMMA', size=4, min=0.0, max=1.0,
        default=(1.0, 0.72, 0.0, 1.0), update=_poke_redraw)
    color_outside: FloatVectorProperty(
        name="Outside Volume", subtype='COLOR_GAMMA', size=4, min=0.0, max=1.0,
        default=(0.95, 0.1, 0.85, 1.0), update=_poke_redraw)
    color_quality: FloatVectorProperty(
        name="Print Quality", subtype='COLOR_GAMMA', size=4, min=0.0, max=1.0,
        default=(0.2, 0.8, 0.75, 1.0), update=_poke_redraw)
    color_volume: FloatVectorProperty(
        name="Build Volume", subtype='COLOR_GAMMA', size=4, min=0.0, max=1.0,
        default=(0.35, 0.75, 1.0, 1.0), update=_poke_redraw)
    tab_outside: _tab("color_outside", "Outside Build Volume",
                      "The part sticks out of the printer's build volume, or lies outside it")
    tab_collision: _tab("color_collision", "Collision",
                        "The parts touch or cut through each other")
    tab_clearance: _tab("color_clearance", "Clearance Warning",
                        "The parts are closer to each other than the clearance")
    tab_wall: _tab("color_clearance", "Within Wall Gap",
                   "The part is closer to a wall of the build volume than the wall gap")
    tab_quality: _tab("color_quality", "Print Quality",
                      "A print-quality note from the density evaluation: it does not fail the build")
    tab_ignored: _tab(None, "Ignored", "This problem is ignored: it does not count and is not drawn")
    hatch_pixels: IntProperty(
        name="Hatch Spacing", description="Distance between hatch lines in pixels (whole "
        "pixels: anything else shimmers)",
        default=4, min=2, max=10, update=_poke_redraw)
    use_xray: BoolProperty(
        name="Hatch X-Ray", description="Let hatched regions that are hidden behind geometry "
        "show through",
        default=True, update=_poke_redraw)
    xray: FloatProperty(
        name="Strength", description="How strongly hatched regions hidden behind geometry "
        "show through",
        default=0.45, min=0.05, max=1.0, subtype='FACTOR', update=_poke_redraw)
    tint_strength: FloatProperty(
        name="Tint Strength", description="How strongly colliding parts are shaded",
        default=0.25, min=0.0, max=1.0, subtype='FACTOR', update=_poke_redraw)
    tint_budget: FloatProperty(
        name="Tint Detail", description="Colliding parts are shaded until this many million "
        "triangles are being drawn; parts beyond that get an outline box instead, so the "
        "shading never slows the viewport down. 0 uses outline boxes only",
        default=4.0, min=0.0, max=200.0, update=_poke_redraw)
    volume_fill: FloatProperty(
        name="Volume Fill", description="How strongly the faces of the build volume are tinted "
        "(0 draws the edges only)",
        default=0.25, min=0.0, max=1.0, subtype='FACTOR', update=_poke_redraw)
    wall_gap_line: EnumProperty(
        name="Wall Gap Line", description="How the inner volume (the build volume less the wall gap) "
        "is drawn while Wall Gap is on",
        items=(('DASHED', "Dashed", "A dashed line as strong as the bucket's outline"),
               ('SOLID', "Solid", "A solid line as strong as the bucket's outline"),
               ('THIN', "Thin", "A thin, faint line (as before 1.9.1)")),
        default='DASHED', update=_poke_redraw)
    volume_outline_gap: FloatProperty(
        name="Outline With Wall Gap", description="Opacity of the build volume's outline while Wall Gap "
        "is on (the inner volume is then the line to watch)",
        default=0.2, min=0.0, max=1.0, subtype='FACTOR', update=_poke_redraw)
    color_stairs: FloatVectorProperty(
        name="Stair-Stepping Lines", description="Color and opacity of the layer lines drawn where steps will show",
        subtype='COLOR_GAMMA', size=4, min=0.0, max=1.0,
        default=(0.95, 0.35, 0.1, 0.9), update=_poke_redraw)
    color_dense: FloatVectorProperty(
        name="Dense Layers", description="Color and opacity of the dense layers shaded across the volume",
        subtype='COLOR_GAMMA', size=4, min=0.0, max=1.0,
        default=(1.0, 0.55, 0.1, 0.05), update=_poke_redraw)
    badge_scale: FloatProperty(
        name="Badge Size", description="Size of the pass / fail badge in the viewport",
        default=1.0, min=0.5, max=3.0, subtype='FACTOR', update=_poke_redraw)
    budget_ms: FloatProperty(
        name="Background Time", description="Milliseconds per update spent on background "
        "analysis (first scan of a scene, exact refinement). Live edits are always processed",
        default=12.0, min=2.0, max=100.0)
    warn_part_tris_m: FloatProperty(
        name="Warn Above (Part)", description="Manual Packing warns about parts with more triangles than this, "
        "in millions: they slow packing and checking, and print no better (#74)", default=1.0, min=0.01, soft_max=50.0)
    warn_scene_tris_m: FloatProperty(
        name="Warn Above (Build)", description="Manual Packing warns when all the parts together have more "
        "triangles than this, in millions", default=10.0, min=0.1, soft_max=500.0)
    max_tris_millions: FloatProperty(
        name="Largest Part", description="Parts with more triangles than this (in millions) "
        "are skipped and listed as not checked",
        default=50.0, min=0.1, max=1000.0, update=_poke_prefs)
    memory_gb: FloatProperty(
        name="Memory (GB)", description="Most memory the checker may use for the data that "
        "makes it fast. 0 is automatic: a fifth of the installed memory. When it runs short, "
        "the data of the parts that were not looked at for longest is dropped and built again "
        "when needed, which makes checking slower but not less exact; a part too large for it "
        "is listed as not checked",
        default=0.0, min=0.0, soft_max=64.0, step=100, precision=1, update=_poke_prefs)

    def draw(self, context):
        # Everything that was Settings in the sidebar, laid out in sections (the owner, 2026-12-11)
        from . import ui
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        col = layout.column()
        col.prop(self, "panel_location")
        sub = col.column()
        sub.active = self.panel_location == 'SIDEBAR'
        sub.prop(self, "sidebar_tab")
        sub.prop(self, "packer_tab")
        for idname, title, closed, fn in (("bucketbuilder_prefs_display", "Display", False, ui.draw_display),
                                          ("bucketbuilder_prefs_units", "Units", True, ui.draw_units),
                                          ("bucketbuilder_prefs_performance", "Performance", True,
                                           ui.draw_performance)):
            header, body = layout.panel(idname, default_closed=closed)
            header.label(text=title)
            if body is not None:
                fn(body, context, self)
        layout.separator()
        layout.label(text="Printer profiles are edited in the Build Volume panel of the 3D viewport sidebar.")


def _same_size(a, b):
    return all(abs(x - y) < 1e-3 for x, y in zip(a, b))


def seed_profiles(p):
    """Give the profile library the built-in printers: once for a new
    library, and once more for one made by an earlier version, whose built-in
    entries are replaced while the printers the user saved are kept.  A
    built-in printer whose size the user has changed keeps that size."""
    if p is None or (p.profiles_seeded and p.profiles_version >= PROFILES_VERSION):
        return
    builtin = {name for name, _ in DEFAULT_PROFILES}
    keep = []
    sizes = {}
    for prof in p.profiles:
        old = _PROFILES_OLD.get(prof.name)
        if prof.name in builtin:
            sizes[prof.name] = tuple(prof.size)
        elif old is None or not _same_size(prof.size, old[0]):
            keep.append((prof.name, tuple(prof.size)))
    p.profiles.clear()
    for name, size in [(n, sizes.get(n, sz)) for n, sz in DEFAULT_PROFILES] + keep:
        item = p.profiles.add()
        item.name = name
        item.size = size
    p.profiles_seeded = True
    p.profiles_version = PROFILES_VERSION
    try:
        bpy.context.preferences.is_dirty = True       # (so that it is saved with the preferences)
    except Exception:
        pass


def current_printer_name(st):
    """The name to show for a scene's printer.  Scenes saved with an earlier
    version carry its printer names; where the volume is still that printer's,
    the present name is shown instead."""
    old = _PROFILES_OLD.get(st.printer)
    if old is not None and old[1] is not None and _same_size(st.volume_size, old[0]):
        return old[1]
    return st.printer or "Custom"


CLASSES = (BucketBuilderProfile, BucketBuilderIgnoredProblem, BucketBuilderBucket, BucketBuilderAlternative,
           BucketBuilderSettings,
           BucketBuilderRow, BucketBuilderPreferences)


DISPLAY_SETTINGS = ('show_overlay', 'show_tint', 'show_curves', 'show_gap_lines', 'show_markers_collision',
                    'show_markers_clearance', 'show_labels_clearance', 'local_view_mode', 'show_hud')


def _display_alias(name):
    """A scene setting that reads and writes the preference of the same name (scripts and old code
    keep using st.<name>)."""
    rna = BucketBuilderPreferences.__annotations__[name]
    kind = rna.function
    kw = dict(rna.keywords)
    default = kw.get('default')

    def get(self):
        p = prefs()
        v = getattr(p, name) if p is not None else default
        if kind is EnumProperty:
            return [i[0] for i in kw['items']].index(v)
        return v

    def set(self, value):
        p = prefs()
        if p is not None:
            if kind is EnumProperty:
                value = kw['items'][value][0]
            setattr(p, name, value)

    out = {k: v for k, v in kw.items() if k in ('name', 'description', 'items')}
    return kind(get=get, set=set, **out)


def migrate_display(scene):
    """Display settings saved in a scene by 1.11 and before: those set there go to the preferences,
    once (the first such file opened), then the scene's copies are dropped."""
    st, p = settings(scene), prefs()
    if st is None or p is None:
        return False
    found = {n: st[n] for n in DISPLAY_SETTINGS if n in st}
    if not found:
        return False
    if not p.display_migrated:
        for n, v in found.items():
            rna = BucketBuilderPreferences.__annotations__[n]
            if rna.function is EnumProperty:
                v = [i[0] for i in rna.keywords['items']][int(v)]
            setattr(p, n, bool(v) if rna.function is BoolProperty else v)
        p.display_migrated = True
    for n in found:
        del st[n]
    return True


def register():
    for n in DISPLAY_SETTINGS:
        BucketBuilderSettings.__annotations__[n] = _display_alias(n)
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.bucket_builder = PointerProperty(type=BucketBuilderSettings)
    bpy.types.WindowManager.bucket_builder_rows = CollectionProperty(type=BucketBuilderRow)
    bpy.types.WindowManager.bucket_builder_row = IntProperty(
        name="Problem", description="Frame this problem in the viewport and select the parts involved",
        get=_row_get, set=_row_set, options={'SKIP_SAVE'})
    bpy.types.WindowManager.bucket_builder_xray = BoolProperty(
        name="X-Ray", description="See through parts: Blender's X-ray and the hatching behind geometry, together",
        default=False, options={'SKIP_SAVE'})
    bpy.types.Object.bucket_builder_ignore = BoolProperty(
        name="Ignore in Bucket Builder",
        description="Leave this object out of collision, clearance and build-volume checks",
        default=False, update=_poke)


def unregister():
    del bpy.types.Object.bucket_builder_ignore
    del bpy.types.WindowManager.bucket_builder_xray
    del bpy.types.WindowManager.bucket_builder_row
    del bpy.types.WindowManager.bucket_builder_rows
    del bpy.types.Scene.bucket_builder
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
