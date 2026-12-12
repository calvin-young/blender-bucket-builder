# SPDX-License-Identifier: GPL-3.0-or-later
"""Glue between Blender and the collision world.

A ``Monitor`` exists for every scene that has monitoring switched on.  It
mirrors the scene's visible mesh objects into a ``core.World`` and keeps it up
to date from three sources:

* ``depsgraph_update_post`` -- fires on every step of a modal transform, so
  moved objects are re-checked before the viewport redraws,
* a timer -- background work (first scan, exact refinement, a slow safety
  resync) in small time slices so the interface never blocks,
* undo / redo / file load -- full resync.

Taking in a mesh has an expensive part, sorting its triangles into a tree
(a quarter of a microsecond per triangle).  For large meshes that is done by
worker threads, which only ever see NumPy arrays: Blender data is read, and
the scene is touched, on the main thread alone.  A large mesh is put into
the world before it is sorted: where the part is, and so whether it is inside
the build volume and what it is nowhere near, is known at once, and the
meshes that results are waiting for are sorted first.

Collisions and the build volume are two switches.  With only the volume
monitored no pairs are looked for and hardly a mesh needs sorting.  With
both off the monitor is paused, not thrown away: it keeps its meshes, notes
what changes meanwhile, and picks up where it left off.

What the world finds is not all shown: the user can ignore a problem
(``Monitor.view``).  Everything that reports or draws goes by that view.

Blender data is only ever read here; the scene is never modified.

When it may be read is a matter of life and death.  A dependency graph is
only safe to read while it matches the data: between an operator that frees
objects (delete, undo, a change in the "Adjust Last Operation" panel) and the
moment Blender rebuilds the graph, it still lists the freed objects, and
walking it, its instances above all, reads freed memory.  Timers fire in
exactly that gap: Blender runs them first in each pass of its main loop and
refreshes the graph last.  So the handler works on the graph it is handed,
which has just been evaluated, and the timer brings the graph up to date
itself before it looks at anything (``_tick_scene``).
"""

import concurrent.futures
import hashlib
import os as _os
import threading
import time
import zlib
from collections import deque

import bpy
import numpy as np
from bpy.app.handlers import persistent

from . import props, report
from .core import World, OK, CLEAR, COLLIDE, PARTIAL, OUTSIDE, bvh
from .core.world import INSIDE_MARGIN

_monitors = {}          # scene.session_uid -> Monitor
_timer_running = False
_pool = None            # worker threads, made when first needed
_stop = threading.Event()   # set to make running sorts give up (add-on switched off)
HOT_SECONDS = 0.35      # an object counts as "being edited" this long after a change
IDLE_SECONDS = 0.15     # quiet time before quick results get their exact pass
# How the background work shares the main thread with the user (see _tick_scene):
ACTIVE_SECONDS = 0.4    # the user counts as busy this long after an edit or after turning the view
ACTIVE_PAUSE = 0.02     # pause between background slices while the user is busy
BOOST = 2.5             # background slices are this much longer while the user is not ...
SHARE = 0.5             # ... or this share of what Blender itself takes for a pass of its main loop,
MAX_SLICE = 0.2         # if that is more (a heavy scene on a slow graphics card), up to this
REDRAW_MIN = 0.1        # while analyzing, the viewport is redrawn at most this often ...
REDRAW_MAX = 1.0        # ... but this often at least, however long a redraw takes
WORKER_POLL = 0.03      # how often finished worker jobs are looked for when nothing else is to do
RESYNC_SECONDS = 1.5    # safety net: compare the scene with the mirror this often
LIVE_RESYNC_SECONDS = 0.25   # at most this often while something is being edited
SYNC_TRIS = 60000       # meshes up to this size are sorted at once, larger ones by a worker
MAX_INFLIGHT = 40000000  # triangles being sorted at a time (the sort needs memory of its own)
SHARED_SORT = 500000    # a mesh larger than this is shared out between idle worker threads
SIG_ROT = 1e-5          # how far two placements may differ and still be "the same problem" ...
SIG_POS = 1e-5          # ... in rotation and scale, and in position as a fraction of the build
SCAN_SECONDS = 2.0      # the scene is searched for unchecked things at most this often
SCAN_INSTANCES = 20000  # instances looked at per search
NON_MESH = {'CURVE', 'SURFACE', 'FONT', 'META'}   # objects with faces that are not read
# the order of the list of problems: the most serious kind first
WALL_NAMES = ('the left wall (X)', 'the front wall (Y)', 'the floor', 'the right wall (X)', 'the back wall (Y)', 'the top')
PROBLEM_RANK = {'PARTIAL': 0, 'OUTSIDE': 1, 'COLLIDE': 2, 'CLEAR': 3, 'WALL': 4, 'MESH': 5, 'PQ': 6}
BIG_SKIPS = ('too many triangles', 'not enough memory', 'error')


TINY_MM = 0.5            # parts smaller than this across are named: likely imported in meters
HUGE_MM = 1000.0         # ... and larger than this: likely 1000 times too big (the PPP template's numbers)
HEALTH_SYNC_TRIS = 5000  # meshes checked for holes on the spot (about 3 ms); larger ones in a worker thread

def mesh_health(co, tri):
    """What is wrong with a mesh as a printable solid (#29): {'volume': signed, 'open': boundary edges,
    'nonmanifold': edges used by more than two faces, 'flipped': edges whose faces disagree about which
    way they face}. NumPy only; runs in a worker thread for large meshes."""
    import types
    from .pack import metrics
    m = types.SimpleNamespace(verts=np.asarray(co, np.float64).reshape(-1, 3), tris=np.asarray(tri).reshape(-1, 3))
    vol, _open = metrics.mesh_stats(m, workers=1)
    t = metrics.topology(m)
    return {'volume': float(vol), 'open': t['boundary_edges'], 'nonmanifold': t['nonmanifold_edges'],
            'flipped': t['flipped_edges']}


def health_text(h, det):
    """The short description of a mesh's problems, or '' (det: the object's matrix, whose sign can turn
    a part inside out)."""
    if h is None:
        return ''
    said = []
    if h['volume'] * det < 0:
        said.append('inside out')
    if h['open']:
        said.append('%d open edge%s' % (h['open'], 's' if h['open'] != 1 else ''))
    # Named as the 3D Print Toolbox names them (the owner, 2026-12-10: "non-manifold" here, nothing
    # there): edges of more than two faces are Non Manifold Edges; edges where two faces disagree about
    # which side is out are its Bad Contiguous Edges (flipped normals), which this called non-manifold.
    if h['nonmanifold']:
        n = h['nonmanifold']
        said.append('%d non-manifold edge%s' % (n, 's' if n != 1 else ''))
    if h['flipped']:
        n = h['flipped']
        said.append('flipped normals at %d edge%s' % (n, 's' if n != 1 else ''))
    # (shells within a part, touching or overlapping, are not named, 2026-12-01: slicing fuses them
    # into one solid; see docs/DECISIONS.md)
    return ', '.join(said)


# Provisional triage of mesh defects by what they do to a print (#75; docs/DECISIONS.md "Mesh defects by
# severity"). Not measured on prints yet: the owner or a tester should correct the thresholds.
OPEN_MINOR = 10          # open edges up to this many: a small gap that slicers close, likely prints fine
SEVERITY_WORDS = {'MINOR': "Likely fine", 'RISKY': "Unpredictable", 'SEVERE': "May be rejected"}


def mesh_severity(h, det):
    """'MINOR' (likely prints fine), 'RISKY' (unpredictable) or 'SEVERE' (may be rejected by the
    printer software), or '' with nothing wrong."""
    if h is None:
        return ''
    if h['open'] > OPEN_MINOR:
        return 'SEVERE'           # real holes: inside and outside are not defined
    if h['nonmanifold'] or h['flipped'] or h['volume'] * det < 0:
        return 'RISKY'            # which side is solid depends on how the slicer repairs it
    if h['open']:
        return 'MINOR'
    return ''


class ObjState:
    __slots__ = ('uid', 'name', 'in_world', 'skipped', 'data_uid', 'shareable', 'ntri', 'sig',
                 'hidden')

    def __init__(self, uid, name):
        self.uid = uid
        self.name = name
        self.hidden = False       # checked although it is hidden in the viewport
        self.in_world = False
        self.skipped = ''
        self.data_uid = None
        self.shareable = False
        self.ntri = 0
        self.sig = None


class _Job:
    """A mesh being sorted by a worker thread.  ``geom`` is what the world
    calls the mesh the job was started for: if that has gone or been replaced
    by the time the job is done, its result is for nothing."""
    __slots__ = ('future', 'geom', 'ntri', 'stop')

    def __init__(self, future, geom, ntri, stop):
        self.future = future
        self.geom = geom
        self.ntri = ntri
        self.stop = stop          # set: the result is not wanted any more


def problem_id(kind, a, b=''):
    """What a problem is known by across changes of the list: its kind
    ('P' two parts, 'V' the volume, 'W' a wall) and the names of its parts."""
    return '\x1f'.join((kind, a, b))


class View:
    """What the world has found, as it is to be shown: without the problems
    the user ignores, and without pair results while collisions are not
    being checked.  ``muted`` maps what is ignored to 1, or 2 if for good:
    pair keys, and ('V', slot) / ('W', slot)."""
    __slots__ = ('stamp', 'viol', 'oob', 'wall', 'muted', 'counts', 'staged')


def _executor():
    global _pool
    if _pool is None:
        _stop.clear()
        _pool = concurrent.futures.ThreadPoolExecutor(max_workers=worker_count(),
                                                      thread_name_prefix='bucket_builder')
    return _pool


def worker_count():
    """How many worker threads there are, or would be: half the processor's
    threads, the main thread and Blender's own need the rest."""
    return max(1, min(8, (_os.cpu_count() or 2) // 2))


def _order_job(verts, tris, threads, stop=None):
    """What a worker thread runs: nothing but NumPy on arrays it was given.
    ``stop``: an event that says this one job is for nothing."""
    if stop is None:
        return bvh.order_mesh(verts, tris, _stop.is_set, threads)
    return bvh.order_mesh(verts, tris, lambda: _stop.is_set() or stop.is_set(), threads)


def _uid(idblock):
    try:
        return idblock.session_uid
    except AttributeError:      # very old versions
        return idblock.as_pointer()


def _matrix(obj):
    return np.array(obj.matrix_world, dtype=np.float64)


def _visible(obj, view_layer):
    try:
        return obj.visible_get(view_layer=view_layer)
    except Exception:
        return not obj.hide_viewport


def _staged(r, volume):
    """Whether an out-of-volume result is a part staged outside: wholly out.
    A part that is out only in part is a problem, however little or much."""
    return r.state == OUTSIDE        # (any part partly out is loud: the owner, 2026-11-19, over the 50 % first tried)


def _reaches_into(obj, lo, hi):
    """True if the object's bounding box reaches into the box lo, hi (scene units)."""
    try:
        M = np.array(obj.matrix_world, dtype=np.float64)
        B = np.array([c[:] for c in obj.bound_box], dtype=np.float64) @ M[:3, :3].T + M[:3, 3]
    except Exception:
        return False
    return bool(np.all(B.max(axis=0) > lo) and np.all(B.min(axis=0) < hi))


def _evaluated(obj, depsgraph):
    """True if the dependency graph evaluates the object at all.  It does so
    for an object that is merely hidden (the eye in the Outliner, H), with its
    modifiers and its place up to date; it does not for one that is disabled
    in viewports (the screen icon), whose world matrix is then stale or was
    never worked out.  Such an object cannot be checked."""
    try:
        return bool(obj.evaluated_get(depsgraph).is_evaluated)
    except Exception:
        return False


def _signature(obj):
    """Cheap fingerprint of an object's geometry, to notice changes that did
    not come through the dependency graph (undo, scripts)."""
    me = obj.data
    bb = obj.bound_box
    return (_uid(me), len(me.vertices), len(me.polygons), len(obj.modifiers),
            round(bb[0][0], 5), round(bb[0][1], 5), round(bb[0][2], 5),
            round(bb[6][0], 5), round(bb[6][1], 5), round(bb[6][2], 5), _vertex_sum(me))


def _vertex_sum(me):
    """A checksum of up to 4096 of the mesh's vertex positions, evenly spread: a mesh edited in
    place with the same counts and bounds changes it (a suspect for #19, where the world held
    other geometry than the scene). Only computed when signatures are compared (resume, undo)."""
    n = len(me.vertices)
    if n == 0:
        return 0
    co = np.empty(n * 3, dtype=np.float32)
    try:
        me.vertices.foreach_get('co', co)
    except Exception:                                    # noqa: BLE001
        return 0
    step = max(1, n // 4096)
    return int(zlib.crc32(co.reshape(-1, 3)[::step].tobytes()))


def read_mesh(obj_eval):
    """Evaluated geometry of an object as (float32 (nv, 3), int32 (nt, 3)).

    The arrays are copied out by Blender, not by a Python loop, and where
    possible straight from the attribute arrays: that is a plain memory copy,
    a hundred times faster than going through ``vertices`` and
    ``loop_triangles`` (5 M triangles: 1.3 s that way).  A mesh that consists
    of triangles only, which imported parts do, needs no triangulation: its
    face corners are its triangles.
    """
    me = obj_eval.to_mesh()
    try:
        nv = len(me.vertices)
        nf = len(me.polygons)
        if nv == 0 or nf == 0:
            return None
        co = np.empty(nv * 3, dtype=np.float32)
        try:
            me.attributes['position'].data.foreach_get('vector', co)
        except Exception:
            me.vertices.foreach_get("co", co)
        nl = len(me.loops)
        corner = None
        try:
            corner = np.empty(nl, dtype=np.int32)
            me.attributes['.corner_vert'].data.foreach_get('value', corner)
        except Exception:
            corner = None
        if nl == 3 * nf:
            if corner is None:
                corner = np.empty(nl, dtype=np.int32)
                me.loops.foreach_get("vertex_index", corner)
            idx = corner
        else:
            me.calc_loop_triangles()
            tris = me.loop_triangles
            nt = len(tris)
            if nt == 0:
                return None
            idx = np.empty(nt * 3, dtype=np.int32)
            if corner is None:
                tris.foreach_get("vertices", idx)
            else:
                tris.foreach_get("loops", idx)
                idx = np.take(corner, idx)
    finally:
        obj_eval.to_mesh_clear()
    return co.reshape(nv, 3), idx.reshape(-1, 3)


class Monitor:
    def __init__(self, scene):
        self.scene_uid = _uid(scene)
        self.scene_name = scene.name
        self.world = World()
        # A mesh whose last part has left the check is kept while there is
        # room (a part hidden and shown again costs nothing).  The key of a
        # mesh is a hash of its data, so a kept mesh can never stand for
        # other geometry; what must not go stale is ``data_geom`` below.
        self.world.keep_unused = True
        self.paused = False       # monitoring is switched off: nothing is worked out (see pause)
        self.stale = set()        # uids whose geometry changed while paused
        self.pairs_on = True      # collisions and clearance are being checked
        self.volume_on = True     # the build volume is being checked
        self.objs = {}            # uid -> ObjState
        self.queue = {}           # uid -> None: geometry to (re)read, in order
        self.queue_total = 0
        self.need_resync = True
        self.check_sigs = False
        self.params_dirty = True
        self.last_hot = 0.0
        self.last_resync = 0.0
        self.hot = {}             # world slot -> time of last live change
        self.mm_per_unit = 1.0
        self.unit_note = ''
        self.report = report.BuildReport()
        self.packing = False      # the packer is moving parts: pair checks wait
        # mesh data uid -> geometry key, for unmodified shared meshes: a
        # shortcut that saves reading a mesh again.  It is dropped whenever
        # the mesh may have changed, also when no part that is checked uses it.
        self.data_geom = {}
        self.jobs = {}            # geometry key -> _Job (meshes being sorted)
        self.unsorted = {}        # geometry key -> triangles: in the world, not sorted yet
        # uid -> (mesh data uid, triangle rows, vertex rows, pose rows): about how
        # much storage what is still to be read is going to take
        self.coming = {}
        self.left_out = set()     # uids of the mesh objects that are left out on purpose
        self.prune = False        # parts have gone: look whether ignored problems went with them
        self.rows = 0             # rows the list of problems has been given for this build
        self.mem_limit = -1       # the cache limit last given to the world
        self.unchecked = {}       # what the scene holds that is not checked: kind -> count
        self.ignore_hidden = True     # the scene's setting, as last applied
        self.disabled = 0         # mesh objects disabled in viewports (they are not checked)
        self.ignored_parts = 0    # mesh objects left out with the Ignore switch
        self.hidden_skipped = 0   # hidden mesh objects left out by Ignore Hidden Parts
        self.hidden_inside = 0    # ... of which reach into the build volume (named in the verdict)
        self.ignore = {}          # problems the user ignores (see _read_ignored)
        self.ignore_serial = 0
        self._view = None
        self.printer = ''         # what the badge says about the printer
        self._hidden_slots = None     # world slots of the hidden parts (None: work it out)
        self._redraw = False          # the overlay is out of date although no result changed
        self.redraw_due = False       # results changed that the viewport has not been asked to show
        self._queue_stalled = False   # nothing in the geometry queue can be read right now
        self._instancers = set()      # parts seen with instances (for when they are hidden)
        self._walls = (None, None)
        self.need_scan = True
        self.last_scan = 0.0
        self._faces = {}          # non-mesh object uid -> (signature, has faces)
        self.seen_version = -1
        self.move_serial = 0      # any transform change
        self.cold_serial = 0      # transform changes found by polling (not live edits)
        self.error = ''
        self.last_tick_ms = 0.0
        # recent cost of live updates and of drawing, in milliseconds (shown in
        # the Parts panel so slow scenes can be diagnosed)
        self.live_ms = deque(maxlen=240)
        self.live_parts = deque(maxlen=240)   # how many parts were being edited at each of those
        self.draw_ms = deque(maxlen=240)
        self.frame_ms = deque(maxlen=240)     # time from one redraw to the next while editing
        self.bg_ms = deque(maxlen=240)        # background slices that had work to do
        self.draw_tris = [0, 0]   # triangles of the last overlay draw: shading, hatching
        self.t_start = time.perf_counter()
        self.ready_s = None       # seconds from the start to the first complete verdict
        self._problems = (None, [])
        self._active = (None, '', -1)
        self._follow = (None, '', None)  # (selected part, problem key then, its first row)
        self._scale_cache = (None, None)
        self.health = {}                 # geometry key -> mesh_health(...) (#29)
        self._health_jobs = {}           # geometry key -> future, for large meshes
        self.check_mesh = True           # (the scene's check_mesh; set by tick)
        self._mesh_cache = None
        self.show_pq = False             # (the scene's report_density and show_pq; set by tick)
        self._auto_mm = None

    # ------------------------------------------------------------ parameters
    def _resolve_units(self, scene, st):
        """(millimeters per scene unit, a note for the Units panel). By default never guessed from
        the parts: up to 1.6.2 a default scene was read as meters when the first parts the monitor
        saw were small, so the bucket shrank 1000 times without a word, and which way it went
        depended on whether the parts came before the monitor. The owner (2026-11-23) kept the
        guess as an option, off by default: Dynamic Bucket Sizing. Parts that look 1000 times off
        are named in the verdict instead, with a button to scale them (`scale_problem`)."""
        us = scene.unit_settings
        # scale_length is single precision: 0.001 arrives as 0.0010000000475
        scale = float(f"{us.scale_length:.7g}") if us.system != 'NONE' else 1.0
        if st.unit_mode == 'MM':
            return 1.0, "1 unit = 1 mm"
        if st.unit_mode == 'SCENE':
            return scale * 1000.0, "scene units"
        if us.system != 'NONE' and abs(scale - 1.0) > 1e-9:
            return scale * 1000.0, "scene units"
        if not getattr(st, 'dynamic_bucket_size', False):
            self._auto_mm = None
            return 1.0, "1 unit = 1 mm"
        # Dynamic Bucket Sizing: decide once from the size of the first parts read (printable
        # parts measured in meters are well below 1 unit; millimeter numbers well above)
        w = self.world
        slots = list(w._slot_of.values())
        if slots and self._auto_mm is None:
            ext = (w.O_HI[slots] - w.O_LO[slots]).max(axis=1)
            self._auto_mm = 1.0 if float(np.median(ext)) > 1.5 else 1000.0
        if self._auto_mm == 1000.0:
            return 1000.0, "meters (Dynamic Bucket Sizing)"
        return 1.0, "1 unit = 1 mm" + (" (Dynamic Bucket Sizing)" if self._auto_mm else "")

    def scale_problem(self):
        """Parts that look imported in the wrong unit, as (factor, [names]) or None: under
        TINY_MM across (likely read as meters: scale x1000) or over HUGE_MM (/1000). The same
        thresholds and wording as the PPP template's check after an import; small parts win when
        there are both. Cached per result version."""
        w = self.world
        key = (w.version, self.mm_per_unit, len(w._slot_of))
        if self._scale_cache[0] == key:
            return self._scale_cache[1]
        out = None
        slots = list(w._slot_of.values())
        if slots:
            ext = (w.O_HI[slots] - w.O_LO[slots]).max(axis=1) * self.mm_per_unit
            for factor, mask in ((1000.0, (ext > 0) & (ext < TINY_MM)), (0.001, ext > HUGE_MM)):
                if mask.any():
                    names = []
                    for slot, m in zip(slots, mask):
                        os = self.objs.get(w.uid(slot)) if m else None
                        if os is not None:
                            names.append(os.name)
                    out = (factor, names)
                    break
        self._scale_cache = (key, out)
        return out

    def volume_box(self, st):
        """Build volume as (lo, hi) in scene units."""
        k = 1.0 / self.mm_per_unit
        size = np.array(st.volume_size, dtype=np.float64) * k
        off = np.array(st.volume_offset, dtype=np.float64) * k
        if st.volume_align == 'CORNER':
            lo = off
        elif st.volume_align == 'CENTER_XY':
            lo = off + np.array([-0.5 * size[0], -0.5 * size[1], 0.0])
        else:
            lo = off - 0.5 * size
        return lo, lo + size

    def margin_box(self, st):
        """The volume shrunk by the wall clearance in X and Y (scene units), or
        None while that check is off."""
        if not (props.volume_checked(st) and st.use_wall_clearance) or st.wall_clearance_mm <= 0.0:
            return None
        lo, hi = self.volume_box(st)
        m = np.array([st.wall_clearance_mm, st.wall_clearance_mm, 0.0]) / self.mm_per_unit
        mid = 0.5 * (lo + hi)
        return np.minimum(lo + m, mid), np.maximum(hi - m, mid)

    def apply_scope(self, st):
        """Take over the settings that decide which objects are parts.  (Before
        the scene is compared with the mirror, which goes by them.)"""
        if st.ignore_hidden != self.ignore_hidden:
            self.ignore_hidden = st.ignore_hidden
            self.need_resync = True
            self.need_scan = True

    def apply_params(self, scene, st):
        self.params_dirty = False
        self.mm_per_unit, self.unit_note = self._resolve_units(scene, st)
        if st.monitor_volume and (st.show_volume or st.use_volume):
            name = props.current_printer_name(st)
            if name == "Custom":
                name = "Custom volume, " + " x ".join(f"{v:g}" for v in st.volume_size) + " mm"
            self.printer = name
        else:
            self.printer = ''
        self._read_ignored(st)
        k = 1.0 / self.mm_per_unit
        w = self.world
        lo, hi = self.volume_box(st)
        size = float(np.abs(hi - lo).max())
        slots = list(w._slot_of.values())
        if slots:
            size = max(size, float((w.O_HI[slots] - w.O_LO[slots]).max()))
        w.set_scale(size, 0.5 * k)
        # (parts count as colliding when they touch or cut through each other;
        # the engine could also call a gap below some distance a collision)
        w.set_thresholds(0.0, st.clearance_mm * k if st.use_clearance else 0.0)
        w.set_detect_enclosed(st.detect_enclosed)
        pairs = bool(st.detect_collisions) and not self.packing    # (paused while the packer works)
        if pairs != self.pairs_on:
            self.pairs_on = pairs
            w.set_pair_check(pairs)
            if not pairs:
                w.flush_poses()               # what is fitted for pairs: memory nobody needs now
            self._redraw = True
        self.volume_on = props.volume_checked(st)
        if self.volume_on:
            w.set_volume(lo, hi, st.wall_clearance_mm * k if st.use_wall_clearance else 0.0, INSIDE_MARGIN * k)
        else:
            w.set_volume(None, None)
        limit = props.memory_limit()
        if limit != self.mem_limit:
            self.mem_limit = limit
            w.set_cache_limit(limit)

    # ------------------------------------------------------ ignored problems
    def _read_ignored(self, st):
        """Take over the scene's list of ignored problems as a table:
        ('P', uid a, uid b) or ('V' / 'W', uid) -> (lock, signature, geometry,
        extra).  Entries about objects that are gone match nothing."""
        table = {}
        for item in st.ignored_problems:
            a = item.a
            if a is None:
                continue
            entry = (bool(item.lock), tuple(item.sig), item.geo, tuple(item.aux))
            if item.kind == 'PAIR':
                if item.b is not None:
                    table[('P', _uid(a), _uid(item.b))] = entry
            elif item.kind in {'VOLUME', 'WALL'}:
                table[(item.kind[0], _uid(a))] = entry
        if table != self.ignore:
            self.ignore = table
            self.ignore_serial += 1
            self._redraw = True

    def _short(self, slot):
        """A few characters that stand for the mesh of a part."""
        key = self.world.part_mesh(slot)[0]
        return key[:6].hex() if isinstance(key, (bytes, bytearray)) else str(key)[:12]

    def _collides(self, a, b):
        """Whether two parts (world slots) collide as things stand."""
        pr = self.world.pairs.get((a, b) if a < b else (b, a))
        return pr is not None and not pr.stale and pr.state == COLLIDE

    def signature(self, kind, a, b=None):
        """What makes a problem this problem and not another one: (twelve
        numbers, a word for the geometry, eight numbers).  For two parts it
        is where the second one is as seen from the first, which stays the
        same when both are moved together, and whether they collide or are
        only too close; for a part and the build volume, where the part is
        and what the volume is.

        Lengths are in scene units (the offset of the second part is turned
        into the first one's frame but keeps its size), so that one tolerance
        fits whatever scale the objects carry: a part imported in meters with
        a scale of 0.001 is compared like any other."""
        w = self.world
        Ma = w.part_matrix(a)
        aux = [0.0] * 8
        if kind == 'P':
            Mb = w.part_matrix(b)
            La = Ma[:3, :3]
            M = np.empty((3, 4))
            M[:, :3] = np.linalg.solve(La, Mb[:3, :3])
            s = abs(float(np.linalg.det(La))) ** (1.0 / 3.0)
            M[:, 3] = s * np.linalg.solve(La, Mb[:3, 3] - Ma[:3, 3])
            geo = self._short(a) + self._short(b)
            aux[7] = 1.0 if self._collides(a, b) else 0.0
        else:
            M = Ma[:3, :]
            geo = self._short(a)
            if w.volume is not None:
                aux[:3] = [float(v) for v in w.volume[0]]
                aux[3:6] = [float(v) for v in w.volume[1]]
                aux[6] = float(w.wall_margin) if kind == 'W' else 0.0
        if not np.isfinite(M).all():
            raise ValueError('a part without a size')
        return [float(v) for v in M.ravel()], geo, aux

    def _same(self, entry, sig, geo, aux):
        """Whether an ignored problem is still the one that was ignored.
        (What was stored went through single precision: the tolerances allow
        for that as well as for the rounding of a part that is moved.)"""
        if entry[2] != geo:
            return False
        was = entry[1]
        size = self.world.scene_size
        turn = SIG_ROT * max(1e-30, max(abs(sig[i]) for i in range(12) if i % 4 != 3))
        for i in range(12):
            tol = max(SIG_POS * size, 2e-6 * abs(sig[i])) if i % 4 == 3 else turn
            if abs(was[i] - sig[i]) > tol:
                return False
        if aux[7] > entry[3][7]:
            return False                  # ignored as "too close"; now they collide
        return all(abs(x - y) <= max(SIG_POS * size, 2e-6 * abs(y))
                   for x, y in zip(entry[3][:7], aux[:7]))

    def ignored(self, kind, a, b=None):
        """0 if the problem counts, 1 if the user ignores it, 2 if for good
        (a lock).  ``a`` and ``b`` are world slots.  A lock on two parts that
        were too close does not cover a collision between them: that is
        another problem, and a worse one."""
        table = self.ignore
        if not table:
            return 0
        w = self.world
        ua = w.uid(a)
        if kind == 'P':
            ub = w.uid(b)
            entry = table.get(('P', ua, ub))
            if entry is None:
                entry = table.get(('P', ub, ua))
                a, b = b, a
        else:
            entry = table.get((kind, ua))
        if entry is None:
            return 0
        if entry[0]:
            if kind == 'P' and entry[3][7] < 0.5 and self._collides(a, b):
                return 0
            return 2
        try:
            return 1 if self._same(entry, *self.signature(kind, a, b)) else 0
        except Exception:                 # (a part that cannot be turned back: scale 0)
            return 0

    def view(self):
        """The results as they are to be shown (see ``View``), worked out
        when the results or the list of ignored problems change."""
        w = self.world
        stamp = (w.version, self.ignore_serial, self.pairs_on)
        v = self._view
        if v is not None and v.stamp == stamp:
            return v
        v = View()
        v.stamp = stamp
        v.muted = {}
        if not self.pairs_on:
            v.viol = {}
        elif not self.ignore:
            v.viol = w.viol
        else:
            v.viol = {}
            for key, pr in w.viol.items():
                level = self.ignored('P', key[0], key[1])
                if level:
                    v.muted[key] = level
                else:
                    v.viol[key] = pr
        v.oob, v.wall = w.oob, w.wall
        if self.ignore:
            v.oob, v.wall = {}, {}
            for kind, src, dst in (('V', w.oob, v.oob), ('W', w.wall, v.wall)):
                for slot, r in src.items():
                    level = self.ignored(kind, slot)
                    if level:
                        v.muted[(kind, slot)] = level
                    else:
                        dst[slot] = r
        # Parts wholly outside are staged there on purpose (the owner, 2026-11-19):
        # a quiet note and a faint box, not the purple of a part that is partly out.
        v.staged = {slot: r for slot, r in v.oob.items() if _staged(r, w.volume)}
        if v.staged:
            # and nothing else is checked on them: no collisions, clearances or wall gaps (the owner,
            # 2026-12-10; mesh health and print quality go by `staged_names`)
            st = v.staged
            v.oob = {slot: r for slot, r in v.oob.items() if slot not in st}
            v.viol = {key: pr for key, pr in v.viol.items() if key[0] not in st and key[1] not in st}
            v.wall = {slot: r for slot, r in v.wall.items() if slot not in st}
        nc = sum(1 for pr in v.viol.values() if pr.state == COLLIDE)
        npart = sum(1 for r in v.oob.values() if r.state == PARTIAL)
        v.counts = (nc, len(v.viol) - nc, npart, len(v.oob) - npart, len(v.wall))
        self._view = v
        return v

    # ---------------------------------------------------------------- pause
    def drop(self):
        """This monitor is being thrown away (another file, Recheck, its scene
        deleted): what its worker threads are doing is for nothing, and
        nothing that is drawn may go on holding it."""
        for job in self.jobs.values():
            job.stop.set()
        self.jobs.clear()
        self.report.close()
        try:
            from . import overlay
            overlay.forget()
        except Exception:
            pass

    def pause(self):
        """Monitoring was switched off.  From here on nothing is worked out,
        but the meshes and the results stay for when it is switched on again.
        The fitted trees go: they are most of the memory, and quick to make
        again for the pairs that then need them."""
        if self.paused:
            return
        self.paused = True
        self.hot.clear()
        self.world.flush_poses()

    def resume(self):
        """Switched on again: find out what has changed meanwhile."""
        self.paused = False
        self.need_resync = True
        self.check_sigs = True
        self.need_scan = True
        self.params_dirty = True
        for uid in self.stale:
            if uid in self.objs:
                self._enqueue(uid)
        self.stale.clear()
        self.t_start = time.perf_counter()
        self.ready_s = None
        self._count_waiting()

    def note_paused(self, obj_eval):
        """The geometry of an object changed while the monitor is paused."""
        try:
            obj = obj_eval.original
        except AttributeError:
            obj = obj_eval
        if obj.type != 'MESH':
            return
        uid = _uid(obj)
        if uid in self.objs:
            self.stale.add(uid)
        if obj.data is not None:
            self.data_geom.pop(_uid(obj.data), None)

    # ----------------------------------------------------------------- sync
    def _remove(self, uid):
        os = self.objs.pop(uid, None)
        self.queue.pop(uid, None)
        self.coming.pop(uid, None)
        self._hidden_slots = None
        if os is None:
            return
        if os.in_world:
            self.hot.pop(self.world.slot(uid), None)
            self.world.remove_object(uid)
        # Once no part that is checked uses a mesh, nobody tells us when it
        # changes: what we know about it is forgotten.  (The mesh itself may
        # be kept in the world.  If the part comes back unchanged, reading
        # and hashing it finds the kept mesh again, and nothing is sorted.)
        data = os.data_uid
        if data in self.data_geom and not any(o.data_uid == data for o in self.objs.values()):
            del self.data_geom[data]

    def _enqueue(self, uid):
        """Have an object's geometry read (again)."""
        self.queue[uid] = None
        self._queue_stalled = False

    def _expect(self):
        """Tell the world how much is still to come, so that it sizes its
        storage once instead of growing it, and copying it, as each mesh
        arrives."""
        t = v = p = 0
        meshes = set()
        known = self.data_geom
        for data, rows_t, rows_v, rows_p in self.coming.values():
            p += rows_p
            if data not in meshes and data not in known:
                meshes.add(data)
                t += rows_t
                v += rows_v
        # (Copies that each have their own, identical mesh data come out as
        # one mesh in the world: six hundred of them must not reserve six
        # hundred times the room.  The memory limit bounds the guess.)
        if self.mem_limit and self.mem_limit > 0:
            cap = max(int(self.mem_limit) // 48, 1 << 16)
            t, v = min(t, cap), min(v, cap)
        self.world.incoming = (t, v, p)

    def _waiting(self):
        """Parts that are not ready: their geometry is still to be read, or
        its tree is still to be made and something is waiting for it."""
        n = len(self.queue)
        if self.unsorted:
            w = self.world
            n += sum(w.geom_users(key) for key in w.wanted())
        return n

    def _count_waiting(self):
        n = self._waiting()
        self.queue_total = max(self.queue_total, n) if n else 0

    def resync(self, depsgraph, view_layer):
        """Compare every object of the view layer with the mirror."""
        self.need_resync = False
        self.last_resync = time.perf_counter()
        check_sigs = self.check_sigs
        self.check_sigs = False
        seen = set()
        left_out = set()
        w = self.world
        ignore_hidden = self.ignore_hidden
        scope = getattr(self, 'scope', None)
        disabled = ignored = skipped = inside = 0
        vol = w.volume                # (scene units; None when the volume is not checked)
        for obj in view_layer.objects:
            if obj is None or obj.type != 'MESH' or obj.get("bucket_builder_helper"):
                continue          # (the snap wireframe is not part of the build)
            if scope is not None and (_uid(obj) in scope[1]) != (scope[0] == 'in'):
                left_out.add(_uid(obj))
                continue          # (a part of another bucket)
            if obj.bucket_builder_ignore:
                ignored += 1
                left_out.add(_uid(obj))
                continue
            hidden = not _visible(obj, view_layer)
            if hidden:
                # A hidden part is still in the build, so it is checked unless
                # the user says otherwise.  One that is disabled in viewports
                # is not evaluated by Blender and cannot be.
                if not _evaluated(obj, depsgraph):
                    disabled += 1
                    left_out.add(_uid(obj))
                    continue
                if ignore_hidden:
                    skipped += 1
                    if vol is not None and _reaches_into(obj, *vol):
                        inside += 1
                    left_out.add(_uid(obj))
                    continue
            uid = _uid(obj)
            seen.add(uid)
            os = self.objs.get(uid)
            if os is None:
                os = ObjState(uid, obj.name)
                os.hidden = hidden
                self.objs[uid] = os
                self._enqueue(uid)
                self._hidden_slots = None
                # about how large it is going to be (exact for a mesh without modifiers)
                me = obj.data
                self.coming[uid] = (_uid(me),) + World.rows_for(
                    len(me.vertices), max(len(me.loops) - 2 * len(me.polygons), 1))
                continue
            if os.name != obj.name:
                os.name = obj.name
                self.move_serial += 1         # (the list of problems names it)
                self._redraw = True
            if os.hidden != hidden:
                os.hidden = hidden
                self._hidden_slots = None
                self.move_serial += 1         # what is drawn for it changes
                self.cold_serial += 1
                self._redraw = True
            if not os.in_world:
                if check_sigs and uid not in self.queue and not os.skipped:
                    self._enqueue(uid)
                continue
            if check_sigs and uid not in self.queue and _signature(obj) != os.sig:
                self.data_geom.pop(os.data_uid, None)
                self._enqueue(uid)
            ob_eval = obj.evaluated_get(depsgraph)
            if w.set_matrix(uid, _matrix(ob_eval), hot=False):
                self.move_serial += 1
                self.cold_serial += 1
        gone = [u for u in self.objs if u not in seen]
        for uid in gone:
            self._remove(uid)
        if gone and self.ignore:
            self.prune = True                 # (an ignored problem may have lost its part)
        self.left_out = left_out
        if self.coming or any(w.incoming):
            self._expect()
        if (disabled, ignored, skipped, inside) != (self.disabled, self.ignored_parts, self.hidden_skipped,
                                                    self.hidden_inside):
            self.disabled, self.ignored_parts, self.hidden_skipped = disabled, ignored, skipped
            self.hidden_inside = inside
            self._redraw = True               # the badge says how many are left out
        self._count_waiting()

    def hidden_slots(self):
        """World slots of the parts that are checked although they are hidden."""
        if self._hidden_slots is None:
            w = self.world
            self._hidden_slots = {w.slot(uid) for uid, os in self.objs.items()
                                  if os.hidden and os.in_world}
        return self._hidden_slots

    def walls(self, only=None):
        """Which walls have something going through them, and which side
        walls have something too close: (six flags, four flags), each in the
        order x low, y low, [z low,] x high, y high[, z high].  ``only``: the
        slots to go by (a viewport in local view), all parts otherwise."""
        w = self.world
        key = (w.version, self.ignore_serial, None if only is None else hash(frozenset(only)))
        if self._walls[0] != key:
            out = [False] * 6
            near = [False] * 4
            if w.volume is not None:
                vlo, vhi = w.volume
                e = w.eps_len
                view = self.view()
                for slot, r in view.oob.items():
                    if only is not None and slot not in only:
                        continue
                    for c in range(3):
                        if r.lo[c] < vlo[c] - e:
                            out[c] = True
                        if r.hi[c] > vhi[c] + e:
                            out[3 + c] = True
                    touch = getattr(r, 'touch', None)
                    if touch is not None:              # touching a wall: that wall is lit too
                        out[touch[0]] = True
                m = w.wall_margin - e
                for slot, r in view.wall.items():
                    if only is not None and slot not in only:
                        continue
                    for c in range(2):
                        if r.lo[c] - vlo[c] < m:
                            near[c] = True
                        if vhi[c] - r.hi[c] < m:
                            near[2 + c] = True
            self._walls = (key, (tuple(out), tuple(near)))
        return self._walls[1]

    def note_update(self, obj_eval, transform, geometry, now):
        """A dependency-graph update for one object (called from the handler)."""
        try:
            obj = obj_eval.original
        except AttributeError:
            obj = obj_eval
        uid = _uid(obj)
        os = self.objs.get(uid)
        if os is None:
            if obj.type == 'MESH':
                # One that is left out on purpose (ignored, hidden with Ignore
                # Hidden Parts, disabled) may move as it likes: going through
                # the whole scene on every step of such a drag is not needed.
                # (That it is taken in again is a change of the scene, or of
                # a setting, and comes another way.)
                if uid not in self.left_out or geometry:
                    self.need_resync = True
                    self.need_scan = True
                if geometry and obj.data is not None:
                    # not a part right now (ignored, hidden), but its mesh may
                    # be one we have read for another object, or kept
                    self.data_geom.pop(_uid(obj.data), None)
            else:
                self.need_scan = True
            return
        if geometry:
            self.data_geom.pop(os.data_uid, None)
            self._enqueue(uid)
            self._count_waiting()
            self.need_scan = True
        if transform and os.in_world:
            if self.world.set_matrix(uid, _matrix(obj_eval), hot=True):
                self.hot[self.world.slot(uid)] = now
                self.last_hot = now
                self.move_serial += 1

    def _too_big(self, nv, nt, max_tris):
        """Why a mesh of this size is left out, or ''."""
        if nt > max_tris:
            return 'too many triangles'
        limit = self.mem_limit
        if limit is not None and limit > 0 and (
                World.geom_size(nv, nt) + World.pose_size(nv, nt) > 0.5 * limit):
            return 'not enough memory'
        return ''

    def _load_geometry(self, obj, depsgraph, max_tris, now):
        """Read one object's evaluated mesh and put it in the world.  A small
        mesh is sorted on the spot; a large one goes in as it is and is
        sorted by a worker thread when its turn comes (``_schedule``)."""
        uid = _uid(obj)
        os = self.objs[uid]
        w = self.world
        me = obj.data
        if self.coming.pop(uid, None) is not None:
            self._expect()
        os.data_uid = _uid(me)
        os.shareable = (len(obj.modifiers) == 0 and me.shape_keys is None)
        ob_eval = obj.evaluated_get(depsgraph)
        key = self.data_geom.get(os.data_uid) if os.shareable else None
        if key is not None and not w.has_geom(key):
            key = None
        os.skipped = ''
        if key is None:
            data = read_mesh(ob_eval)
            if data is None:
                os.skipped = 'no faces'
            else:
                co, tri = data
                os.skipped = self._too_big(co.shape[0], tri.shape[0], max_tris)
                if not os.skipped:
                    h = hashlib.sha1()
                    h.update(co)
                    h.update(tri)
                    key = h.digest()
                    os.ntri = int(tri.shape[0])
                    if os.shareable:
                        self.data_geom[os.data_uid] = key
                    if key not in self.health and key not in self._health_jobs:
                        if tri.shape[0] <= HEALTH_SYNC_TRIS:
                            self.health[key] = mesh_health(co, tri)
                        else:
                            self._health_jobs[key] = _executor().submit(mesh_health, co, tri)
                    if not w.has_geom(key):
                        if tri.shape[0] <= SYNC_TRIS:
                            w.add_geom(key, co, tri)
                        else:
                            w.add_raw(key, *bvh.clean_mesh(co, tri))
                            self.unsorted[key] = int(tri.shape[0])
        if key is None:
            if os.in_world:
                self.hot.pop(w.slot(uid), None)
                w.remove_object(uid)
                os.in_world = False
                self._hidden_slots = None
            return
        self._install(obj, os, key, ob_eval, now)

    def _install(self, obj, os, key, ob_eval, now):
        """Give an object its geometry in the world."""
        w = self.world
        os.sig = _signature(obj)
        if os.in_world:
            if w.set_geometry(os.uid, key):
                self.hot[w.slot(os.uid)] = now
                self.last_hot = now
                self.move_serial += 1         # what is drawn for it changes
        else:
            w.add_object(os.uid, key, _matrix(ob_eval))
            os.in_world = True
            self._hidden_slots = None

    def _schedule(self):
        """Hand unsorted meshes to the worker threads: those that results are
        waiting for first, the more the sooner.  While collisions are checked
        the others follow, the small ones first (sooner or later every part
        meets a neighbor, and that should not be the moment its tree has to
        be made).  With only the build volume monitored nothing else is
        sorted: a part's place is known without its tree."""
        w = self.world
        workers = worker_count()
        # A job whose mesh has gone or been replaced (a modifier being
        # dragged makes a new mesh on every step) is told to stop: it would
        # only keep a thread from the mesh that is wanted now.
        for key, job in self.jobs.items():
            if w.geom_token(key) is not job.geom:
                job.stop.set()
        if len(self.jobs) >= workers:
            return
        for key in [k for k in self.unsorted if not w.has_geom(k) or w.geom_ready(k)]:
            del self.unsorted[key]
        todo = [k for k in self.unsorted if k not in self.jobs]
        if not todo:
            return
        wanted = w.wanted()
        if not self.pairs_on:
            todo = [k for k in todo if k in wanted]
        todo.sort(key=lambda k: (-wanted.get(k, 0), self.unsorted[k]))
        inflight = sum(j.ntri for j in self.jobs.values())
        for i, key in enumerate(todo):
            if len(self.jobs) >= workers:
                break
            nt = self.unsorted[key]
            if self.jobs and inflight + nt > MAX_INFLIGHT:
                break
            # a large mesh gets the threads that would otherwise have nothing to do
            idle = workers - len(self.jobs) - (len(todo) - i - 1)
            threads = max(1, idle) if nt > SHARED_SORT else 1
            verts, tris = w.geom_views(key)
            stop = threading.Event()
            self.jobs[key] = _Job(_executor().submit(_order_job, verts, tris, threads, stop),
                                  w.geom_token(key), nt, stop)
            inflight += nt

    def _collect_jobs(self):
        """Take over the meshes the worker threads have finished sorting.
        Returns how many jobs were done."""
        done = [(key, job) for key, job in self.jobs.items() if job.future.done()]
        if not done:
            return 0
        w = self.world
        for key, job in done:
            del self.jobs[key]
            same = w.geom_token(key) is job.geom      # still the mesh the job was for
            try:
                tris = job.future.result()
            except Exception as ex:
                if not same or isinstance(ex, bvh.Cancelled):
                    continue
                # a mesh that cannot be sorted cannot be checked: say so
                self.unsorted.pop(key, None)
                self.error = f'sorting a mesh failed: {ex}'
                for uid in w.geom_uids(key):
                    os = self.objs.get(uid)
                    self.hot.pop(w.slot(uid), None)
                    w.remove_object(uid)
                    if os is not None:
                        os.in_world = False
                        os.skipped = 'error'
                self._hidden_slots = None
                continue
            if same and not w.geom_ready(key):
                w.set_sorted(key, tris)
                self.unsorted.pop(key, None)
        self._count_waiting()
        return len(done)

    def wait_jobs(self, timeout=None):
        """Block until the worker threads are done (for tests and scripts;
        the results are taken over by the next ``tick``)."""
        if self.jobs:
            concurrent.futures.wait([j.future for j in self.jobs.values()], timeout=timeout)

    def process_queue(self, view_layer, depsgraph, deadline, max_tris, now):
        """Read queued geometry until the deadline (always at least one)."""
        done = 0
        by_uid = {_uid(o): o for o in view_layer.objects if o is not None and o.type == 'MESH'}
        for uid in list(self.queue):
            os = self.objs.get(uid)
            obj = by_uid.get(uid)
            if os is None or obj is None:
                del self.queue[uid]
                self.coming.pop(uid, None)
                if os is not None:
                    self.need_resync = True      # object left the view layer
                continue
            if obj.data is None or obj.data.is_editmode:
                continue            # wait until edit mode is left
            del self.queue[uid]
            try:
                self._load_geometry(obj, depsgraph, max_tris, now)
            except Exception as ex:      # never let one odd object stop the monitor
                os.skipped = 'error'
                self.error = f'{os.name}: {ex}'
                if os.in_world:
                    # (listed as not checked: then its old shape is not checked either)
                    try:
                        self.hot.pop(self.world.slot(uid), None)
                        self.world.remove_object(uid)
                    except Exception:
                        pass
                    os.in_world = False
                    self._hidden_slots = None
            done += 1
            if time.perf_counter() > deadline:
                break
        self._count_waiting()
        # (what is left is waiting for Edit Mode to be left)
        self._queue_stalled = done == 0
        return done

    # ------------------------------------------------------- what is not checked
    def _has_faces(self, obj, depsgraph):
        """True if an object that is not a mesh would come out as one with faces."""
        bb = obj.bound_box
        sig = (_uid(obj.data) if obj.data is not None else 0,
               round(bb[0][0], 5), round(bb[0][1], 5), round(bb[0][2], 5),
               round(bb[6][0], 5), round(bb[6][1], 5), round(bb[6][2], 5))
        uid = _uid(obj)
        hit = self._faces.get(uid)
        if hit is not None and hit[0] == sig:
            return hit[1]
        faces = False
        try:
            ob_eval = obj.evaluated_get(depsgraph)
            me = ob_eval.to_mesh()
            try:
                faces = me is not None and len(me.polygons) > 0
            finally:
                ob_eval.to_mesh_clear()
        except Exception:
            faces = False
        self._faces[uid] = (sig, faces)
        return faces

    def _hidden_instances(self, obj, depsgraph):
        """True if a hidden part makes instances.  (The dependency graph does
        not list the instances of something hidden.)"""
        if not any(m.type == 'NODES' and m.show_viewport for m in obj.modifiers):
            return False
        try:
            geometry = obj.evaluated_get(depsgraph).evaluated_geometry()
        except AttributeError:                # before Blender 4.4: what was seen while it showed
            return _uid(obj) in self._instancers
        except Exception:
            return False
        try:
            cloud = geometry.instances_pointcloud()
            return cloud is not None and len(cloud.points) > 0
        except Exception:
            return False

    def scan_unchecked(self, depsgraph, view_layer):
        """Count what the scene shows but the check does not cover.  Only real
        mesh data of mesh objects is read, so that leaves out instances
        (from geometry nodes that do not realize them, or collection
        instances) and objects that are not meshes.  Returns True if the
        counts changed."""
        self.need_scan = False
        self.last_scan = time.perf_counter()
        parts = set()
        collections = set()
        try:
            n = 0
            for inst in depsgraph.object_instances:
                if not inst.is_instance:
                    continue
                n += 1
                if n > SCAN_INSTANCES:
                    break
                parent = inst.parent
                ob = inst.object
                if parent is None or ob is None or ob.type != 'MESH':
                    continue
                po = parent.original
                if po is None or po.bucket_builder_ignore:
                    continue
                uid = _uid(po)
                if uid in self.objs:
                    parts.add(uid)
                elif po.type == 'EMPTY':
                    collections.add(uid)
        except Exception:
            pass
        other = 0
        seen = set()
        instancers = set(parts)
        for obj in view_layer.objects:
            if obj is None or obj.bucket_builder_ignore:
                continue
            kind = obj.type
            if kind == 'MESH':
                # Hidden parts are checked like any other; their instances
                # were not listed above.
                os = self.objs.get(_uid(obj))
                if os is not None and os.hidden and self._hidden_instances(obj, depsgraph):
                    parts.add(os.uid)
                    instancers.add(os.uid)
                continue
            if kind != 'EMPTY' and kind not in NON_MESH:
                continue
            if not _visible(obj, view_layer):
                if self.ignore_hidden or not _evaluated(obj, depsgraph):
                    continue
                if kind == 'EMPTY':
                    # a hidden collection instance (not listed above either)
                    coll = obj.instance_collection if obj.instance_type == 'COLLECTION' else None
                    if coll is not None and any(o.type == 'MESH' for o in coll.all_objects):
                        collections.add(_uid(obj))
            if kind == 'EMPTY':
                continue
            seen.add(_uid(obj))
            if self._has_faces(obj, depsgraph):
                other += 1
        self._instancers = instancers
        for uid in [u for u in self._faces if u not in seen]:
            del self._faces[uid]
        new = {k: v for k, v in (('instances', len(parts)), ('collections', len(collections)),
                                 ('other', other)) if v}
        if new != self.unchecked:
            self.unchecked = new
            return True
        return False

    # ----------------------------------------------------------------- tick
    def tick(self, scene, depsgraph, view_layer, live, relaxed=False, pace=0.0):
        """One update slice.  ``live`` is True when called from the dependency
        graph handler in the middle of an edit: then only the changed objects
        are handled, quickly; background work is left to the timer.

        ``relaxed``: the user is not doing anything, so background work may
        take longer slices: ``BOOST`` times the usual, or a share of ``pace``,
        the time Blender itself needs for a pass of its main loop, if that is
        more.  (With redraws that take a second, a slice of a few
        milliseconds between them gets nowhere, and one of a few tenths of a
        second is not what makes Blender slow.)"""
        st = props.settings(scene)
        p = props.prefs()
        base = (p.budget_ms if p else 12.0) / 1000.0
        budget = max(base * BOOST, min(SHARE * pace, MAX_SLICE)) if relaxed else base
        max_tris = int((p.max_tris_millions if p else 50.0) * 1e6)
        t0 = time.perf_counter()
        now = t0
        changed = False
        had_work = self.busy
        if self.params_dirty:
            self.apply_scope(st)
        if self.need_resync and not (live and now - self.last_resync < LIVE_RESYNC_SECONDS):
            from . import buckets
            self.scope = buckets.scope(scene)     # (several buckets: only the active one's parts)
            self.resync(depsgraph, view_layer)
        if self.params_dirty:
            self.apply_params(scene, st)
        if self._redraw:
            self._redraw = False              # something changed that only the overlay shows
            changed = True
        had = len(self.world._slot_of)
        if self.jobs and self._collect_jobs():
            changed = True
        if self.queue and not (live and now - self.last_hot < HOT_SECONDS and self._only_new()):
            self.process_queue(view_layer, depsgraph, t0 + budget, max_tris, now)
        if had == 0 and self.world._slot_of:
            self.apply_params(scene, st)        # units may now be detectable
        if self.unsorted:
            self._schedule()
        idle = (not live) and (time.perf_counter() - self.last_hot) > IDLE_SECONDS
        # (what a live edit left unsolved gets the long slice too, once the user has let go)
        self.world.step(budget=budget, hot_budget=budget if relaxed else max(0.016, base), idle=idle)
        if self.need_scan and idle and time.perf_counter() - self.last_scan > SCAN_SECONDS:
            if self.scan_unchecked(depsgraph, view_layer):
                changed = True
        self.last_tick_ms = (time.perf_counter() - t0) * 1000.0
        if had_work and not live:
            self.bg_ms.append(self.last_tick_ms)
        if (self.ready_s is None and self.world.object_count and not self.queue
                and not self.world.unsettled):
            self.ready_s = time.perf_counter() - self.t_start
        cutoff = now - HOT_SECONDS
        if self.hot:
            for slot in [s for s, t in self.hot.items() if t < cutoff]:
                del self.hot[slot]
        check_mesh = bool(getattr(st, 'check_mesh', True))
        done = [k for k, f in self._health_jobs.items() if f.done()]
        for key in done:
            try:
                self.health[key] = self._health_jobs.pop(key).result()
            except Exception:                           # noqa: BLE001  (a mesh that cannot be judged)
                self.health[key] = None
        if done or check_mesh != self.check_mesh:
            self.check_mesh = check_mesh
            self._mesh_cache = None
            sync_rows(self)
            changed = True
        props.apply_pq(st)                       # (thresholds and material rules: Part Quality)
        show_pq = bool(getattr(st, 'check_quality', False))
        kinds = set(getattr(st, 'pq_show', ()) or ())
        if show_pq != self.show_pq or kinds != getattr(self, 'pq_kinds', None):
            self.show_pq = show_pq
            self.pq_kinds = kinds
            sync_rows(self)
            changed = True
        report_on = props.report_on(st)
        if report_on and not live and self.report.step(self, st):
            from . import icons
            icons.set_profile(self.report.pixels)
            sync_rows(self)                       # (print-quality rows come and go with the result)
            changed = True
        if report_on and not live:
            try:
                picked = [o.name for o in view_layer.objects.selected if o.type == 'MESH']
            except Exception:                           # noqa: BLE001
                picked = []
            if self.report.pick(picked):
                from . import icons
                icons.set_profile(self.report.pixels)   # (the selected parts' layers, marked)
                changed = True
            from . import figure
            if figure.resizing():
                pass                                    # (the sidebar is being resized: figure.restyle_soon)
            elif self.report.restyle(st):               # (the interface scale or the density limit changed)
                from . import icons
                icons.set_profile(self.report.pixels)
                changed = True
        if self.world.version != self.seen_version:
            self.seen_version = self.world.version
            sync_rows(self)
            return True
        return changed

    def settle(self, scene, depsgraph, view_layer, timeout=300.0):
        """Run background slices until nothing is left to do, waiting for the
        worker threads as needed.  For tests and scripts: in the interface
        the timer does this, a slice at a time.  Returns True if it got
        there."""
        end = time.perf_counter() + timeout
        wait = self.last_hot + IDLE_SECONDS - time.perf_counter()
        if wait > 0.0:
            time.sleep(wait + 0.01)
        while self.busy and time.perf_counter() < end:
            self.tick(scene, depsgraph, view_layer, live=False)
            if self.jobs:
                self.wait_jobs(0.02)
        if self.need_scan and not self.busy:
            self.scan_unchecked(depsgraph, view_layer)
        return not self.busy

    def _only_new(self):
        """True if the geometry queue holds only objects not yet in the world
        (first scan), which can wait while something is being dragged."""
        for uid in self.queue:
            os = self.objs.get(uid)
            if os is not None and os.in_world:
                return False
        return True

    @property
    def busy(self):
        return (bool(self.queue) or bool(self.jobs) or self.need_resync or self.params_dirty
                or self.world.busy or self._to_sort())

    def _to_sort(self):
        """True while a mesh is waiting for a worker thread to take it."""
        if not self.unsorted:
            return False
        return self.pairs_on or self.world.waiting

    @property
    def has_work(self):
        """True while there is something for the main thread to do right now,
        as opposed to waiting for worker threads or for Edit Mode to be left."""
        return (self.need_resync or self.params_dirty or self.world.busy
                or (bool(self.queue) and not self._queue_stalled))

    # -------------------------------------------------------------- reports
    def name_of(self, slot):
        uid = self.world.uid(slot)
        os = self.objs.get(uid)
        return os.name if os else '?'

    def status(self):
        """Summary for the panel and the viewport badge.  The counts are of
        the problems that count: not of those the user ignores."""
        w = self.world
        view = self.view()
        nc, ncl, npart, nout, nwall = view.counts
        skipped = sum(1 for o in self.objs.values() if o.skipped in BIG_SKIPS)
        waiting = self._waiting()
        hidden = self.hidden_slots()
        return {
            'objects': w.object_count,
            'hidden': len(hidden),
            # problems that involve a part the user cannot see
            'hidden_problems': (sum(1 for a, b in view.viol if a in hidden or b in hidden)
                                + sum(1 for s in view.oob if s in hidden)
                                + sum(1 for s in view.wall if s in hidden)) if hidden else 0,
            'printer': self.printer,
            'collisions': nc,
            'clearance': ncl,
            'partly_out': npart,
            'touching': sum(1 for r in w.oob.values() if getattr(r, 'touch', None)),
            'staged': len(view.staged),
            'outside': nout,
            'near_wall': nwall,
            'skipped': skipped,
            'pairs': self.pairs_on,
            'volume': w.volume is not None,
            # what is left out on purpose: nobody should finish a build
            # without having been reminded of it
            'ignored_problems': len(view.muted),
            'ignored_parts': self.ignored_parts,
            'hidden_skipped': self.hidden_skipped,
            'hidden_inside': self.hidden_inside,
            'scale_off': self.scale_problem(),
            'mesh': len(self.mesh_issues()),
            'tiny': len(self.scale_problem()[1]) if self.scale_problem() and self.scale_problem()[0] > 1 else 0,
            'huge': len(self.scale_problem()[1]) if self.scale_problem() and self.scale_problem()[0] < 1 else 0,
            'pq': len({(q['rule'], q['a'], q['b']) for q in self.pq_issues()}),   # (rows: one per part and defect)
            # the verdict is final once every part is read and every pair has a
            # result; exact-distance refinement and the periodic resync that
            # may still be queued do not make it provisional
            'busy': bool(self.queue) or self.params_dirty or w.unsettled,
            'preparing': (max(self.queue_total - waiting, 0), self.queue_total) if waiting else None,
            'unchecked': self.unchecked,
            'pending': (len(w._pend_hot) + len(w._pend_cold) + len(w._pend_scan)) if self.pairs_on else 0,
            'refining': len(w._pend_refine) if self.pairs_on else 0,
            'clearance_on': self.pairs_on and w.clear_thr > 0.0,
        }

    def problems(self):
        """The problems for the panel and for navigation, the most serious
        first: out of the build volume, collisions, clearance, wall gap.
        Problems the user ignores are in the list too (``ignored`` is 1, or 2
        if for good): they stay where they are and are shown grayed."""
        ver = (self.world.version, self.move_serial, self.ignore_serial, self.pairs_on, self.report.serial,
               self.show_pq, frozenset(getattr(self, 'pq_kinds', ()) or ()))
        if self._problems[0] == ver:
            return self._problems[1]
        w = self.world
        k = self.mm_per_unit
        out = []
        hidden = self.hidden_slots()
        muted = self.view().muted

        def name(slot):
            return self.name_of(slot) + (" (hidden)" if slot in hidden else "")

        for key, pr in (w.viol.items() if self.pairs_on else ()):
            if pr.center is None:
                continue
            a, b = key
            out.append({
                'kind': 'COLLIDE' if pr.state == COLLIDE else 'CLEAR',
                'a': name(a), 'b': name(b),
                'dist_mm': pr.dist * k,
                'center': np.asarray(pr.center) + w.O_T[a],
                'radius': float(pr.radius),
                'approx': pr.approx or pr.refine,
                'inside': pr.enclosed,
                'key': ('P', w.uid(a), w.uid(b)),
                'names': (self.name_of(a), self.name_of(b)),
                'slots': key,
                'ignored': muted.get(key, 0),
            })
        staged = self.view().staged
        for slot, r in w.oob.items():
            if slot in staged:
                continue                     # (staged outside: a note in the verdict, not a problem)
            c = 0.5 * (r.lo + r.hi)
            touch = getattr(r, 'touch', None)
            out.append({
                'kind': 'PARTIAL' if r.state == PARTIAL else 'OUTSIDE',
                'a': name(slot), 'b': '',
                'dist_mm': touch[1] * self.mm_per_unit if touch else 0.0,
                'touch': WALL_NAMES[touch[0]] if touch else None,
                'center': c,
                'radius': 0.5 * float(np.linalg.norm(r.hi - r.lo)),
                'approx': False,
                'inside': 0,
                'key': ('V', w.uid(slot)),
                'names': (self.name_of(slot), ''),
                'slots': (slot,),
                'ignored': muted.get(('V', slot), 0),
            })
        for slot, r in w.wall.items():
            out.append({
                'kind': 'WALL',
                'a': name(slot), 'b': '',
                'dist_mm': r.dist * k,
                'center': r.center,
                'radius': float(r.radius),
                'approx': False,
                'inside': 0,
                'key': ('W', w.uid(slot)),
                'names': (self.name_of(slot), ''),
                'slots': (slot,),
                'ignored': muted.get(('W', slot), 0),
            })
        # meshes that are not closed, consistent solids (#29): after the placement problems
        for slot, text, fix in self.mesh_issues():
            lo, hi = w.O_LO[slot], w.O_HI[slot]
            out.append({
                'kind': 'MESH',
                'a': self.name_of(slot), 'b': '',
                'dist_mm': 0.0,
                'center': (lo + hi) * 0.5,
                'radius': float(np.linalg.norm(hi - lo)) * 0.5,
                'approx': False,
                'inside': 0,
                'mesh': text,
                'fix': fix,                                   # (repair.fix_text: what clears it)
                'key': ('M', w.uid(slot)),
                'names': (self.name_of(slot), ''),
                'slots': (slot,),
                'ignored': 0,
            })
        # print-quality issues from the density evaluation (#51): notes, after every real problem;
        # they never fail the build
        # one row per part (or pair) and defect, however many of its faces have it (the owner,
        # 2026-12-10: the same part listed twice for Stair-Stepping)
        merged = {}
        for q in self.pq_issues():
            c, r = np.asarray(q['center'], float), float(q['radius'])
            g = merged.get((q['rule'], q['a'], q['b']))
            if g is None:
                merged[(q['rule'], q['a'], q['b'])] = dict(q, lo=c - r, hi=c + r, area=q.get('area', 0.0))
            else:
                g['lo'], g['hi'] = np.minimum(g['lo'], c - r), np.maximum(g['hi'], c + r)
                g['area'] += q.get('area', 0.0)
        for q in merged.values():
            out.append({
                'kind': 'PQ',
                'a': q['a'], 'b': q['b'],
                'dist_mm': -q['area'],                        # (the largest area first)
                'center': (q['lo'] + q['hi']) * 0.5 / k,
                'radius': float(np.linalg.norm(q['hi'] - q['lo'])) * 0.5 / k,
                'approx': False,
                'inside': 0,
                'pq': q['text'], 'rule': q['rule'], 'pqkind': q.get('kind', ''),
                'key': ('Q', q['rule'], q['a'], q['b']),
                'names': (q['a'], q['b']),
                'slots': (),
                'ignored': 0,
            })
        out.sort(key=lambda d: (PROBLEM_RANK[d['kind']], d['dist_mm'], d['a'], d['b']))
        for d in out:
            d['id'] = problem_id(d['key'][0], *d['names'])
        self._problems = (ver, out)
        return out

    def active_index(self, st):
        """Where the problem the user last went to is in the list now, or -1
        if it is gone.  (The list changes under the user's hands: what was
        the second problem a moment ago may be the first now, or solved.)"""
        problems = self.problems()
        key = st.problem_key
        hit = self._active
        if hit[0] is problems and hit[1] == key:
            return hit[2]
        index = -1
        if key:
            guess = st.problem_index
            if 0 <= guess < len(problems) and problems[guess]['id'] == key:
                index = guess
            else:
                index = next((i for i, d in enumerate(problems) if d['id'] == key), -1)
        self._active = (problems, key, index)
        return index

    def mesh_issues(self):
        """[(slot, text, fix)] of the checked parts whose mesh is open, non-manifold or inside out (#29),
        with Check Part Meshes on. Cached per state of the world."""
        if not self.check_mesh:
            return []
        staged = self.view().staged                  # (parts staged outside are not checked)
        return [m for m in self._mesh_issues() if m[0] not in staged]

    def staged_names(self):
        """Names of the parts staged wholly outside the build volume."""
        try:
            return {self.name_of(slot) for slot in self.view().staged}
        except Exception:                              # noqa: BLE001
            return set()

    def _mesh_issues(self):
        w = self.world
        # (O_VER: a part whose mesh or scale changed, even to a mesh whose record is known: a part
        # repaired into a copy of another one)
        key = (w.version, len(self.health), len(w._slot_of), int(w.O_VER[:len(w._obj)].sum()))
        cached = getattr(self, '_mesh_cache', None)
        if cached is not None and cached[0] == key:
            return cached[1]
        from . import repair
        out = []
        for slot in sorted(w._slot_of.values()):
            g = w._obj[slot][1]
            h = self.health.get(g.key)
            det = float(np.linalg.det(w.O_L[slot]))
            text = health_text(h, det)
            if text:
                sev = mesh_severity(h, det)
                text = "%s: %s" % (SEVERITY_WORDS[sev], text) if sev else text
                out.append((slot, text, repair.fix_text(repair.steps_for(h, det))))
        self._mesh_cache = (key, out)
        return out

    def pq_issues(self):
        """The print-quality issues of the last density evaluation, or [] while it is off, stale
        or the issues are hidden."""
        if not self.show_pq:
            return []
        rep = getattr(self, 'report', None)
        res = rep.result if rep is not None else None
        if res is None or rep.result_sig != rep.guard_sig:
            return []
        out = getattr(res, 'pq', None) or []
        kinds = getattr(self, 'pq_kinds', None)
        if kinds is not None:
            out = [q for q in out if q.get('kind') in kinds]   # (the defects shown: Part Quality panel)
        staged = self.staged_names()
        return [q for q in out if q['a'] not in staged and q['b'] not in staged] if staged else out

    def list_index(self, st, active=None):
        """The row the list lights: the problem the user last went to, or, when a part has been
        selected in the viewport since then, that part's first problem (the owner, 2026-11-20).
        Only the lit row follows the selection: nothing moves and the view does not jump."""
        key = st.problem_key
        follow = self._follow
        if active != follow[0]:
            problems = self.problems()
            hit = next((i for i, d in enumerate(problems) if active in d['names']), None) if active else None
            follow = self._follow = (active, key, hit)
        if follow[2] is not None and follow[1] == key:
            problems = self.problems()
            i = follow[2]
            if i < len(problems) and active in problems[i]['names']:
                return i
            hit = next((i for i, d in enumerate(problems) if active in d['names']), None)
            self._follow = (active, key, hit)
            if hit is not None:
                return hit
        return self.active_index(st)


# ---------------------------------------------------------------------------
# module-level plumbing
# ---------------------------------------------------------------------------

def get(scene, create=False):
    """The monitor that is at work for a scene, or None.  With ``create`` one
    is made, or a paused one is woken up."""
    if scene is None:
        return None
    uid = _uid(scene)
    mon = _monitors.get(uid)
    if mon is None:
        if not create:
            return None
        mon = Monitor(scene)
        _monitors[uid] = mon
    elif mon.paused:
        if not create:
            return None
        mon.resume()
    return mon


# What the timer knows about the main loop it shares with the user.
_pace = {
    'user': 0.0,        # when the user was last seen turning a view
    'tagged': False,    # a redraw was asked for since the timer last ran
    'shown': 0.0,       # when the timer first ran again after a redraw: what was asked for is on screen
    'left': 0.0,        # when the timer last returned
    'asked': 0.0,       # the interval it asked for then
    'redraw': 0.0,      # how long a redraw keeps the timer waiting (measured)
    'pass': 0.0,        # how long Blender itself took between the timer's last two runs
    'inside': False,    # the timer is running right now
}


def sync_rows(mon):
    """Have the list of problems as many rows as it may need (see
    props.ensure_rows; called where results come in, never while drawing)."""
    w = mon.world
    n = len(w.viol) + len(w.oob) + len(w.wall) + len(mon.pq_issues())
    if n > mon.rows:
        mon.rows = n
        props.ensure_rows(n)


def tag_redraw_all():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    _pace['tagged'] = True
    for win in wm.windows:
        screen = win.screen
        if screen is None:
            continue
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def user_active():
    """The user is doing something the dependency graph does not report
    (the overlay calls this when a view is turned, moved or zoomed)."""
    _pace['user'] = time.perf_counter()


def redraw_gap():
    """While work is going on in the background, its results are shown this
    often: ten times a second if redraws are cheap, less often if they are
    not, so that drawing the progress never takes more time than making it."""
    return min(REDRAW_MAX, max(REDRAW_MIN, 2.0 * _pace['redraw']))


def on_enabled_changed(scene):
    """One of the two main switches was flipped."""
    if scene is None:
        return
    st = props.settings(scene)
    if props.active(st):
        mon = get(scene, create=True)
        mon.params_dirty = True
        mon.need_scan = True
        _ensure_timer()
    else:
        mon = _monitors.get(_uid(scene))
        if mon is not None:
            mon.pause()
    tag_redraw_all()


def on_report_changed(scene):
    """The density report was switched on or off."""
    mon = get(scene)
    if mon is not None:
        mon.report.invalidate()
        _ensure_timer()
    tag_redraw_all()


def on_settings_changed(scene):
    mon = get(scene)
    if mon is not None:
        mon.params_dirty = True
        mon.need_resync = True
        mon.need_scan = True
        _ensure_timer()
    tag_redraw_all()


def on_prefs_changed():
    """A preference that the monitors act on was edited."""
    for mon in _monitors.values():
        mon.params_dirty = True
        # (a part left out as too large, or for want of memory, may fit now)
        for uid, os in mon.objs.items():
            if os.skipped:
                mon._enqueue(uid)
    if _monitors:
        _ensure_timer()
    tag_redraw_all()


def force_recheck(scene):
    """Throw the mirror away and start again (the "Recheck" button)."""
    if scene is None:
        return
    old = _monitors.pop(_uid(scene), None)
    if old is not None:
        old.drop()
    if props.active(props.settings(scene)):
        get(scene, create=True)
        _ensure_timer()
    tag_redraw_all()


def _window_for(scene):
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return None
    for win in wm.windows:
        if win.scene == scene:
            return win
    return None


@persistent
def _on_depsgraph_update(scene, depsgraph):
    st = props.settings(scene)
    if st is None:
        return
    try:
        if depsgraph.mode != 'VIEWPORT':
            return
    except AttributeError:
        pass
    # Only the graph the viewport shows.  An exporter builds one of its own
    # (also in viewport mode, also of a single collection), in which every
    # object counts as changed and whatever is not exported is missing: taken
    # at its word, every part would be read again after an export and parts
    # would drop out of the check.  With two view layers of one scene on
    # screen, the one the timer mirrors is the one that counts.
    try:
        view_layer = depsgraph.view_layer
        own = view_layer.depsgraph
        if own is None or own.as_pointer() != depsgraph.as_pointer():
            return
        win = _window_for(scene)
        if win is not None and win.view_layer != view_layer:
            return
    except Exception:
        pass
    if not props.active(st):
        # Switched off.  A monitor that is paused only notes whose geometry
        # changes, so that it knows what to read again.
        mon = _monitors.get(_uid(scene))
        if mon is not None:
            mon.pause()
            try:
                for upd in depsgraph.updates:
                    if upd.is_updated_geometry and isinstance(upd.id, bpy.types.Object):
                        mon.note_paused(upd.id)
            except Exception:
                pass
        return
    mon = get(scene, create=True)
    now = time.perf_counter()
    try:
        for upd in depsgraph.updates:
            idd = upd.id
            if isinstance(idd, bpy.types.Object):
                tr = upd.is_updated_transform
                ge = upd.is_updated_geometry
                if tr or ge:
                    mon.note_update(idd, tr, ge, now)
            elif isinstance(idd, (bpy.types.Scene, bpy.types.Collection)):
                mon.need_resync = True
                mon.need_scan = True
        view_layer = depsgraph.view_layer
        if mon.tick(scene, depsgraph, view_layer, live=True):
            mon.redraw_due = False
            sync_rows(mon)
            tag_redraw_all()
        if mon.busy:
            _ensure_timer()
        if mon.hot:
            mon.live_ms.append((time.perf_counter() - now) * 1000.0)
            mon.live_parts.append(len(mon.hot))
    except Exception as ex:          # a handler must never raise into Blender
        mon.error = str(ex)
        import traceback
        traceback.print_exc()


@persistent
def _on_undo_redo(scene, *_args):
    for mon in _monitors.values():
        mon.need_resync = True
        mon.need_scan = True
        mon.check_sigs = True
        mon.params_dirty = True           # (the list of ignored problems is undone too)
        mon.data_geom.clear()
    _ensure_timer()


@persistent
def _on_frame_change(scene, *_args):
    mon = get(scene)
    if mon is not None:
        mon.need_resync = True
        _ensure_timer()


@persistent
def _on_save_pre(*_args):
    """An ignored problem points at its parts, and what is pointed at is kept
    in the file: entries about parts that are gone are dropped before saving,
    so that deleted parts do not live on in it."""
    from . import ops
    try:
        for scene in bpy.data.scenes:
            ops.prune_ignored(scene)
    except Exception:
        pass


def migrate_scenes():
    """Scenes saved by an earlier version get the settings of this one."""
    try:
        for scene in bpy.data.scenes:
            props.migrate_settings(scene)
            props.migrate_display(scene)
            if props.migrate_scene(scene):
                on_enabled_changed(scene)
    except Exception:           # (data that cannot be written right now: the timer tries again)
        pass


@persistent
def _on_load_post(*_args):
    for mon in _monitors.values():
        mon.drop()
    _monitors.clear()
    migrate_scenes()
    # what belongs to a session, not to a file (Blender saves it all the same)
    for scene in bpy.data.scenes:
        st = props.settings(scene)
        if st is not None and (st.isolate or st.problem_key or st.problem_index != -1):
            st.isolate = False
            st.problem_key = ""
            st.problem_index = -1
    try:
        props.seed_profiles(props.prefs())     # (the printer library, if Blender was started with a file)
    except Exception:
        pass
    _ensure_timer()


def _rendering():
    """True while a render or a bake is running.  Blender may then have locked
    the interface so that nothing touches the data the render reads, and it
    leaves its dependency graphs alone; so do we."""
    try:
        return bpy.app.is_job_running('RENDER') or bpy.app.is_job_running('OBJECT_BAKE')
    except Exception:
        return False


def _tick_scene(scene, view_layer):
    """One background slice for a monitored scene.  Returns the number of
    seconds after which the timer should come back, or None if it has no
    wish of its own.

    The dependency graph is brought up to date first.  Blender does that
    itself at the end of every pass of its main loop, but timers run at the
    start of the pass: after an operator that freed objects the graph still
    lists them, and reading it then is how Blender is crashed (see the top
    of this file).  Updating costs nothing when nothing changed; when
    something did, it is the work Blender was about to do anyway.  (It makes
    ``_on_depsgraph_update`` run, here and now, before the slice below.)

    How much of the main thread the slice takes depends on what the user is
    doing.  While they edit or turn the view, slices are short and come with
    pauses, so that Blender stays as smooth as it can be.  While they do
    nothing (they wait for the result, most likely) slices are longer and
    follow each other directly; Blender still handles its events between
    them.  The viewport is asked to show progress only every so often
    (``redraw_gap``): a redraw of a heavy scene costs more than a slice, and
    one after every slice was most of the time a result took to appear.
    """
    try:
        view_layer.update()
    except RuntimeError:
        return 0.1                    # the graph is being evaluated: later
    mon = get(scene, create=True)
    depsgraph = view_layer.depsgraph
    now = time.perf_counter()
    quiet = now - mon.last_hot > HOT_SECONDS
    if quiet and now - mon.last_resync > max(RESYNC_SECONDS, 2e-5 * 50 * len(mon.objs)):
        mon.need_resync = True
    relaxed = now - max(mon.last_hot, _pace['user']) > ACTIVE_SECONDS
    had_hot = bool(mon.hot)
    try:
        from . import buckets
        buckets.tidy(scene)           # (a bucket whose collection was deleted leaves the list)
    except Exception:                 # noqa: BLE001
        pass
    if mon.prune:
        # (the one thing the timer writes to the scene: entries about parts
        # that are no longer in it, which would keep those parts in the file)
        mon.prune = False
        try:
            from . import ops
            if ops.prune_ignored(scene):
                mon._read_ignored(props.settings(scene))
        except Exception:
            pass
    if mon.tick(scene, depsgraph, view_layer, live=False, relaxed=relaxed, pace=_pace['pass']):
        mon.redraw_due = True
    if had_hot and not mon.hot:
        mon.redraw_due = True
    if mon.redraw_due and (not mon.busy or time.perf_counter() - _pace['shown'] >= redraw_gap()):
        mon.redraw_due = False
        tag_redraw_all()
    if mon.has_work:
        # (a slice that did next to nothing must not turn into a spinning loop)
        return 0.0 if relaxed and mon.last_tick_ms > 1.0 else ACTIVE_PAUSE
    if mon.jobs:
        return WORKER_POLL
    st = props.settings(scene)
    if st is not None and props.report_on(st) and (mon.report.pending or mon.report.guard != mon.report._guard(mon, st)):
        return 0.1                    # (the report is worked out in a thread: look at it often)
    if mon.hot:
        return 0.1
    if mon.busy or mon.need_scan:
        return 0.25                   # (a queue that waits for Edit Mode to be left)
    return None


def _timer():
    """Background slice: runs often while there is work, slowly otherwise."""
    global _timer_running
    t_in = time.perf_counter()
    _pace['pass'] = 0.0
    if _pace['left'] > 0.0 and _pace['asked'] <= 0.05:
        # What kept the timer from coming back when it wanted to is what
        # Blender did in between: handling events, and above all redrawing.
        # (Only measured while the timer is cycling quickly: a long sleep can
        # hold anything.)
        late = t_in - _pace['left'] - _pace['asked']
        if 0.0 <= late < 3.0:
            _pace['pass'] = late
            if _pace['tagged']:
                _pace['redraw'] = late if late > _pace['redraw'] else 0.5 * (_pace['redraw'] + late)
    if _pace['tagged']:
        _pace['shown'] = t_in
    _pace['tagged'] = False
    _pace['inside'] = True
    interval = 0.5
    try:
        any_enabled = False
        rendering = _rendering()
        for scene in bpy.data.scenes:
            st = props.settings(scene)
            if st is not None and st.enabled:
                props.migrate_scene(scene)        # a scene from version 1.0 or 1.1
            if not props.active(st):
                mon = _monitors.get(_uid(scene))
                if mon is not None:
                    mon.pause()
                continue
            any_enabled = True
            win = None if rendering else _window_for(scene)
            if win is None:
                continue
            try:
                wish = _tick_scene(scene, win.view_layer)
            except Exception as ex:      # one scene in trouble must not stop the others
                mon = get(scene)
                if mon is not None:
                    mon.error = str(ex)
                import traceback
                traceback.print_exc()
                wish = 1.0
            if wish is not None:
                interval = min(interval, wish)
        # monitors of scenes that no longer exist
        alive = {_uid(s) for s in bpy.data.scenes}
        for uid in [u for u in _monitors if u not in alive]:
            _monitors.pop(uid).drop()
        if not any_enabled:
            _timer_running = False
            interval = None
    except Exception:
        import traceback
        traceback.print_exc()
        interval = 1.0
    _pace['inside'] = False
    _pace['left'] = time.perf_counter()
    _pace['asked'] = interval or 0.0
    return interval


def _ensure_timer():
    """Make sure the timer runs, and soon: one that is in the middle of a
    long sleep (nothing was going on) is started afresh."""
    global _timer_running
    if _timer_running and bpy.app.timers.is_registered(_timer):
        due = _pace['left'] + _pace['asked'] - time.perf_counter()
        if due < 0.12 or _pace['inside']:
            return
        bpy.app.timers.unregister(_timer)
    _timer_running = True
    if not bpy.app.timers.is_registered(_timer):
        bpy.app.timers.register(_timer, first_interval=0.01, persistent=True)


_HANDLERS = (
    ('depsgraph_update_post', _on_depsgraph_update),
    ('undo_post', _on_undo_redo),
    ('redo_post', _on_undo_redo),
    ('frame_change_post', _on_frame_change),
    ('load_post', _on_load_post),
    ('save_pre', _on_save_pre),
)


def register():
    for name, fn in _HANDLERS:
        lst = getattr(bpy.app.handlers, name)
        if fn not in lst:
            lst.append(fn)
    _ensure_timer()


def unregister():
    global _timer_running, _pool
    for name, fn in _HANDLERS:
        lst = getattr(bpy.app.handlers, name)
        if fn in lst:
            lst.remove(fn)
    if bpy.app.timers.is_registered(_timer):
        bpy.app.timers.unregister(_timer)
    _timer_running = False
    _monitors.clear()
    if _pool is not None:
        # sorts that are running give up at their next level; nothing waits
        _stop.set()
        _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None
