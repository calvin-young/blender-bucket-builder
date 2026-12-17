# SPDX-License-Identifier: GPL-3.0-or-later
"""Pack (experimental): the packer of `pack/` on the objects of the scene
(docs/AUTOPACK.md, Stages 2 and 3).

The operator reads the parts on the main thread and runs a `pack.job.Job`
in a separate process (`pack/worker.py`; a thread if Blender's own Python
cannot be found): a first layout, then better ones for the time set.  The
parts move as the layout fills and improves; at the end the best layout is
applied as one undo step.  Esc stops it; the best layout so far is kept (or
what the first one has placed by then).
"""

import math
import os
import shutil
import subprocess
import tempfile
import threading
import time

import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from bpy.types import Operator

from . import monitor, props
from .pack import job as J, metrics, multi, safe, tempdir, worker
from .pack.meshio import Mesh
from .pack.problem import Part, Settings, group_key

MODE_ITEMS = (
    ('FIXED', "Fixed", "Keep the part's rotation; only move it"),
    ('Z', "About Z", "Turn the part about the vertical axis"),
    ('FREE', "Free", "Any of the 24 axis-aligned orientations of its principal axes"),
    ('TILT', "Tilt Range", "Upright as it is, leaning between Least and Most degrees off vertical, in the "
     "directions the Turn Step allows; with Turn About Z also turned about the vertical"),
)
OBJECT_MODE_ITEMS = (('DEFAULT', "Bucket Default", "Use the rotation of its mesh, its collection or the bucket"),) \
    + MODE_ITEMS
MESH_MODE_ITEMS = (('DEFAULT', "Default", "Use the rotation of the part's collection or the bucket"),) + MODE_ITEMS
COLLECTION_MODE_ITEMS = (('DEFAULT', "Bucket Default", "Use the rotation set in the Autopacking panel"),) + MODE_ITEMS
LAST_RESULT = {}                    # the last pack's numbers (results summary in the panel)
_MODE = {'FIXED': 'fixed', 'Z': 'z', 'FREE': 'free', 'TILT': 'tilt'}
COUNT_ITEMS = (
    ('COPIES', "Copies", "Pack the copies there are"),
    ('AT_LEAST', "At Least", "Pack at least this many: copies are added (linked) when there are fewer"),
    ('FILL', "Fill", "As many as fit, with the other parts in first: copies are added (linked) for every one "
     "that fits"),
)
FILL_MAX = 400                      # copies a Fill part is offered at most


def _mesh_arrays(obj, depsgraph):
    """Vertices (object space) and triangles of the evaluated mesh, read as the build check
    reads them (monitor.read_mesh: straight from the attribute arrays, and no triangulation
    for a mesh of triangles; 40 M triangles took 8 s on the main thread through
    loop_triangles, now about a second)."""
    got = monitor.read_mesh(obj.evaluated_get(depsgraph))
    if got is None:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int32)
    v, t = got
    return v.astype(np.float64), t


def effort_settings(effort, seconds, hours, minutes, overnight_hours=12.0):
    """Settings for the Effort choice: Quick, Normal (the Time given),
    Thorough (until nothing better turns up for `minutes`, at most `hours`)
    or Overnight (until stopped, at most `overnight_hours`)."""
    if effort == 'QUICK':
        return {'time_budget': min(float(seconds), QUICK_SECONDS)}
    if effort == 'OVERNIGHT':
        return {'time_budget': float(overnight_hours) * 3600.0, 'restarts': True}
    if effort == 'BEST':
        return {'time_budget': float(hours) * 3600.0, 'stall_time': float(minutes) * 60.0, 'restarts': True}
    return {'time_budget': float(seconds)}


QUICK_SECONDS = 15.0


def quality_settings(percent, keep_low=False):
    """Settings for the Part Quality dial (percent) and Keep Parts Low."""
    from .pack.problem import dial_settings
    d = dial_settings(percent / 100.0)
    d['spread_z'] = d['spread_z'] and not keep_low
    return d


def rotation_rule(o, st):
    """How the packer may turn an object, as (mode key, (least, most) tilt, turn about Z): the first of
    its own setting, its mesh's (the part list), its collection's, or the bucket's (the Autopacking
    panel) that is not Default (the owner, 2026-12-10: a bucket default, overridden per part or per
    collection). The tilt numbers come from the same place as the mode."""
    def rule(holder, key, prefix):
        return (key, (float(getattr(holder, prefix + 'tilt_min', 0.0)), float(getattr(holder, prefix + 'tilt_max', 0.0))),
                bool(getattr(holder, prefix + 'tilt_spin', True)))
    if o.bucket_builder_pack_mode != 'DEFAULT':
        return rule(o, o.bucket_builder_pack_mode, 'bucket_builder_')
    m = getattr(o.data, 'bucket_builder_pack_mode', 'DEFAULT')
    if m != 'DEFAULT':
        return rule(o.data, m, 'bucket_builder_')
    for c in getattr(o, 'users_collection', ()):
        cm = getattr(c, 'bucket_builder_pack_mode', 'DEFAULT')
        if cm != 'DEFAULT':
            return rule(c, cm, 'bucket_builder_')
    return rule(st, st.pack_mode, 'pack_')


def pack_mode(o, st):
    """How the packer may turn an object (the mode key of rotation_rule)."""
    return rotation_rule(o, st)[0]


_VOL = {}                           # (mesh name, vertex count, face count) -> volume in mesh units


def _mesh_volume(me):
    """A closed mesh's volume (divergence theorem over its triangles), memoized per mesh."""
    key = (me.name, len(me.vertices), len(me.polygons))
    v = _VOL.get(key)
    if v is None:
        me.calc_loop_triangles()
        n = len(me.loop_triangles)
        co = np.empty(len(me.vertices) * 3, np.float64)
        me.vertices.foreach_get('co', co)
        tri = np.empty(n * 3, np.int64)
        me.loop_triangles.foreach_get('vertices', tri)
        P = co.reshape(-1, 3)[tri.reshape(-1, 3)]
        v = abs(float(np.einsum('ij,ij->i', P[:, 0], np.cross(P[:, 1], P[:, 2])).sum()) / 6.0) if n else 0.0
        if len(_VOL) > 2000:
            _VOL.clear()
        _VOL[key] = v
    return v


def estimate(context):
    """Before packing: (height in mm, buckets) the parts to pack need at least at Max Density, from their
    volumes and the bucket's floor (a lower bound: real layouts leave gaps), or None."""
    st = props.settings(context.scene)
    if st.pack_max_density <= 0.0:
        return None
    sel = [o for o in context.selected_objects if o.type == 'MESH']
    try:
        move, _locked = candidates(context, bool(sel))
        k = mm_per_unit(context.scene, move)
        vlo, vhi = volume_mm(context.scene, k)
    except Exception:                                  # noqa: BLE001  (an estimate is never worth an error)
        return None
    vol = 0.0
    for o in move:
        count = 1
        if getattr(o.data, 'bucket_builder_pack_count', 'COPIES') == 'FILL':
            return None
        vol += _mesh_volume(o.data) * abs(o.matrix_world.to_3x3().determinant()) * k ** 3 * count
    size = np.asarray(vhi) - np.asarray(vlo)
    if vol <= 0.0 or size.min() <= 0.0:
        return None
    height = vol / (size[0] * size[1] * st.pack_max_density / 100.0)
    return height, int(np.ceil(height / size[2])) if height > 0 else 1


def pack_count(o):
    """(how many, 'COPIES' / 'AT_LEAST' / 'FILL') for the part an object belongs to (its mesh's setting)."""
    me = o.data
    return int(getattr(me, 'bucket_builder_pack_min', 1)), getattr(me, 'bucket_builder_pack_count', 'COPIES')


def is_essential(o):
    return bool(o.bucket_builder_pack_essential or getattr(o.data, 'bucket_builder_pack_essential', False))


def pack_gaps(st, margin=True):
    """(gap, wall gap) in mm for the packer: the checker's own clearances when
    they are on, so a pack the packer calls clean is clean to the checker too
    (the owner, 2026-11-19: 5 mm in the checker and 3 mm in the packer gave a
    'successful' pack full of clearance warnings); the packer's own values only
    when the checker does not check that distance."""
    gap, wall = float(st.clearance_mm), float(st.wall_clearance_mm)     # (one setting each since 1.9.4)
    # a hair more than asked (PACK_MARGIN): a pair packed at exactly the clearance can measure a few
    # ten-thousandths under it, and the build check must never complain about a pack that succeeded
    from .pack.problem import PACK_MARGIN
    m = PACK_MARGIN if margin else 0.0
    return gap + (m if gap > 0 else 0.0), wall + (m if wall > 0 else 0.0)


def mm_per_unit(scene, objects):
    mon = monitor.get(scene)
    if mon is not None:
        return mon.mm_per_unit
    st = props.settings(scene)
    us = scene.unit_settings
    scale = float(f"{us.scale_length:.7g}") if us.system != 'NONE' else 1.0
    if st.unit_mode == 'MM':
        return 1.0
    if st.unit_mode == 'SCENE' or (us.system != 'NONE' and abs(scale - 1.0) > 1e-9):
        return scale * 1000.0
    return 1.0                                   # (as the monitor: never guessed from the parts)


def volume_mm(scene, k):
    """The build volume (lo, hi) in mm, as the monitor would place it."""
    st = props.settings(scene)
    size = np.array(st.volume_size, float)
    off = np.array(st.volume_offset, float)
    if st.volume_align == 'CORNER':
        lo = off
    elif st.volume_align == 'CENTER_XY':
        lo = off + np.array([-0.5 * size[0], -0.5 * size[1], 0.0])
    else:
        lo = off - 0.5 * size
    return lo, lo + size


def candidates(context, selected_only, obstacles=False):
    """The mesh objects to pack and the locked ones.  With `obstacles`, when
    only the selected parts are packed, every other visible part in the
    build volume stays where it is too (the selection is packed around the
    build that is there; parts parked beside the volume do not count)."""
    from . import buckets
    from .arrange import is_helper          # (the snap wireframe is no part: 1.9.1 packed it, "0 of 10")
    # (several buckets: the active one's parts only)
    objs = buckets.members(context.scene, [o for o in (context.selected_objects if selected_only else context.scene.objects)
                                           if o.type == 'MESH' and not o.bucket_builder_ignore and o.visible_get()
                                           and not is_helper(o)])
    move = [o for o in objs if not o.bucket_builder_pack_lock]
    locked = buckets.members(context.scene, [o for o in context.scene.objects
                                             if o.type == 'MESH' and o.bucket_builder_pack_lock and not o.bucket_builder_ignore
                                             and not is_helper(o)])
    if obstacles and selected_only:
        scene = context.scene
        k = mm_per_unit(scene, move or locked)
        vlo, vhi = volume_mm(scene, k)
        taken = {o.as_pointer() for o in move} | {o.as_pointer() for o in locked}
        for o in buckets.members(scene, scene.objects):
            if o.type != 'MESH' or o.bucket_builder_ignore or not o.visible_get() or o.as_pointer() in taken:
                continue
            mw = np.array(o.matrix_world, dtype=np.float64)
            P = np.array([mw @ np.array([*c, 1.0]) for c in o.bound_box])[:, :3] * k
            if np.all(P.max(0) > vlo) and np.all(P.min(0) < vhi):
                locked.append(o)
    return move, locked


class BUCKETBUILDER_OT_pack(Operator):
    """Arrange the parts in the build volume automatically. Parts marked Locked
    stay where they are and the others are packed around them"""
    bl_idname = "bucketbuilder.pack"
    bl_label = "Pack Parts"
    bl_options = {'UNDO'}          # (no redo panel: redoing would pack again, without progress)

    selected_only: BoolProperty(name="Selected Only", default=True,
                                description="Pack the selected parts (otherwise every visible part)")
    improve: BoolProperty(name="Improve Current Layout", default=False,
                          description="Start from where the parts are now: nudge those that break a rule, "
                                      "pack again the ones that still do, then look for a better layout")
    fix: EnumProperty(name="Jiggle", default='NONE',
                      items=(('NONE', "None", "Pack (or improve) as usual"),
                             ('FIX', "Fix Issues", "Small moves until no part collides, sits too close or past a "
                              "wall (and, with Relax, gaps raised toward the aim where there is room)"),
                             ('FIX_TIGHTEN', "Jiggle and Tighten", "Small moves until every rule is kept, then "
                              "every part moved down, back and left as far as the gap allows")),
                      options={'SKIP_SAVE'})

    _thread = None
    _timer = None
    _job = None

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None

    def execute(self, context):
        """Without a window (scripts, tests): pack in one go."""
        if not self._prepare(context):
            return {'CANCELLED'}
        if self._mode != 'pack':
            self._result = self._fix_here()
        else:
            try:
                self._result = self._job.run()
            finally:
                self._job.close()
        self._apply(context)
        return {'FINISHED'}

    def _fix_here(self, stop=None):
        """Jiggle in this process (scripts, or no separate Python)."""
        from .pack import jiggle
        from .pack.problem import Placement, Result
        keys, Ms, _jg = jiggle.fix(self._parts, self._start, self._settings, self._lock,
                                   self._mode == 'fix_tighten', stop=stop)
        res = Result()
        res.placements = [Placement(i, c, np.asarray(M, float), -1) for (i, c), M in zip(keys, Ms)]
        return res

    def invoke(self, context, event):
        from . import compare
        if JOB['running'] or compare.running():
            self.report({'WARNING'}, "A packing run is already going on")
            return {'CANCELLED'}
        if not self._prepare(context):
            return {'CANCELLED'}
        self._proc = None
        exe = python_exe()
        if exe is not None:
            try:
                self._start_process(exe)
            except Exception as ex:                  # no separate Python: threads, as before
                print("Bucket Builder: packing in a separate process failed (%s); using a thread" % ex)
                self._proc = None
        if self._proc is None:
            def work():
                try:
                    if self._mode != 'pack':
                        self._result = self._fix_here(stop=lambda: JOB.get('stopping'))
                    else:
                        self._result = self._job.run()
                except Exception as ex:          # reported by the modal handler
                    self._error = ex

            self._thread = threading.Thread(target=work, name='bucket_builder_pack', daemon=True)
            self._thread.start()
        if self._mode == 'pack' and not self.improve:
            # Pack From Scratch: every part to pack first goes beside the volume, so the bucket is
            # seen empty and then filling, one part at a time (the owner, 2026-11-24)
            self._stage_beside([o for objs in self._objects for o in objs])
            context.view_layer.update()
        self._applied = 0
        self._shown = (0, 0.0)                   # (version of the layout shown, when)
        self._stop_t = None
        LEFT.clear()
        SPLIT.clear()
        JOB.update(running=True, done=0, total=sum(p.quantity for p in self._parts), eta=None,
                   elapsed=0.0, stopping=False, phase='greedy', height=0.0, first_height=None,
                   budget=self._settings.time_budget, budget0=self._settings.time_budget, time_left=None, stage=None, seconds=0.0,
                   mode=self._mode, placed=0, phase_t=0.0,
                   spread_s=float(getattr(self._settings, 'spread_seconds', 0.0) or 0.0))
        _pause_pairs(context.scene, True)
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.2, window=context.window)
        wm.modal_handler_add(self)
        self._status(context)
        return {'RUNNING_MODAL'}

    def _start_process(self, exe):
        tempdir.sweep_stale()                  # (what an earlier run left if Blender was killed)
        self._dir = tempdir.new_job_folder()
        worker.write_job(self._dir, self._parts, self._settings, self._lock, self._start, self._mode,
                         overflow=multi.MAX_BUCKETS if self._overflow else 0)
        addon = os.path.dirname(os.path.abspath(__file__))
        code = ("import sys; sys.path.insert(0, %r); from pack.worker import main; sys.exit(main(%r))"
                % (addon, self._dir))
        kw = {}
        if os.name == 'nt':
            kw['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | \
                getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
        else:
            kw['preexec_fn'] = lambda: os.nice(5)
            kw['start_new_session'] = True     # (its worker processes go with it: _kill)
        # errors to a file, not a pipe: a pipe that the worker's own processes hold open made
        # reading it wait for ever after a stop (Blender froze), and a full pipe can stall the worker
        self._err = open(os.path.join(self._dir, 'stderr.txt'), 'wb')
        self._proc = subprocess.Popen([exe, '-I', '-c', code], stdout=subprocess.DEVNULL,
                                      stderr=self._err, **kw)

    def _kill(self):
        """Stop the worker and the processes it started."""
        p = self._proc
        try:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                               timeout=10)
            else:
                os.killpg(p.pid, 9)
        except Exception:                               # noqa: BLE001
            pass
        try:
            p.kill()
        except Exception:                               # noqa: BLE001
            pass

    def _stderr_tail(self):
        try:
            self._err.flush()
            with open(os.path.join(self._dir, 'stderr.txt'), 'rb') as f:
                return f.read()[-500:].decode('utf-8', 'replace')
        except Exception:                               # noqa: BLE001
            return ''

    def _prepare(self, context, make_job=True):
        scene = context.scene
        st = props.settings(scene)
        move, locked = candidates(context, self.selected_only, obstacles=True)
        if not move:
            self.report({'WARNING'}, "No parts to pack: select mesh objects (or untick Selected Only)")
            return False
        k = mm_per_unit(scene, move)
        vlo, vhi = volume_mm(scene, k)
        dg = context.evaluated_depsgraph_get()
        cache, groups = {}, {}
        self._wanted = {}
        start = {}
        any_essential = any(is_essential(o) for o in move)
        for o in move:
            key_mesh = (o.data.as_pointer(), bool(o.modifiers)) if not o.modifiers else ('obj', o.as_pointer())
            if key_mesh not in cache:
                v, t = _mesh_arrays(o, dg)
                cache[key_mesh] = Mesh(v, t, o.data.name)
            mw = np.array(o.matrix_world, dtype=np.float64)
            L = mw[:3, :3] * k
            mode, tilt, spin = rotation_rule(o, st)
            n_want, how = pack_count(o)
            tier = 1 if (is_essential(o) or not any_essential) else 2
            if how == 'FILL':
                tier = max(tier, 2) + (1 if any_essential else 0)   # (filled after every other part)
            gkey = (key_mesh, group_key(L, _MODE[mode]), tier, tilt if mode == 'TILT' else None, spin)
            if gkey not in groups:
                groups[gkey] = (Part(o.name, cache[key_mesh], 0, _MODE[mode], tier=tier, base=L.copy(),
                                     tilt=tilt, spin=spin), [])
                self._wanted[gkey] = (n_want, how)
            groups[gkey][0].quantity += 1
            groups[gkey][1].append(o)
            M = mw.copy()
            M[:3, :] *= k                           # (mm)
            start[(list(groups).index(gkey), len(groups[gkey][1]) - 1)] = M
        # quantities beyond the copies there are (At Least, Fill; the owner's "fit N of M", 2026-12-10):
        # more copies offered to the packer; objects are made (linked) only for those it places
        self._fill = False
        vol_room = float(np.prod(np.asarray(vhi, float) - np.asarray(vlo, float)))
        for gkey, (part, objs) in groups.items():
            n_want, how = self._wanted.get(gkey, (1, 'COPIES'))
            if how == 'AT_LEAST':
                part.quantity = max(part.quantity, n_want)
            elif how == 'FILL':
                pv = abs(float(metrics.mesh_stats(part.mesh)[0]) * float(np.linalg.det(part.base))) or 1.0
                part.quantity = max(part.quantity, min(FILL_MAX, int(0.6 * vol_room / pv) + 1))
                self._fill = True
        lock = []
        for o in locked:
            v, t = _mesh_arrays(o, dg)
            M = np.array(o.matrix_world, dtype=np.float64)
            M[:3, :] *= k
            lock.append((Mesh(v, t, o.name), M))
        self._parts = [g[0] for g in groups.values()]
        self._objects = [g[1] for g in groups.values()]
        self._k = k
        self._vlo, self._vhi = vlo, vhi
        gap, wall_gap = pack_gaps(st)
        s = Settings(vlo=vlo, vhi=vhi, gap=gap, wall_gap=wall_gap,
                     h=st.pack_cell, z_step=st.pack_z_step,
                     max_density=(st.pack_max_density / 100.0) or None,
                     preset=st.pack_preset.lower(), **quality_settings(st.pack_quality, st.pack_keep_low),
                     **effort_settings(st.pack_effort, st.pack_minutes * 60.0, st.pack_best_hours, st.pack_stall_minutes,
                                      st.pack_overnight_hours))
        if self.fix == 'NONE' and not st.pack_leave_room:
            # (the final Spread: parts take the room they have, within the packed height)
            s.spread_aim = float(st.clearance_aim_mm) if st.use_clearance and st.clearance_aim_mm > gap else max(10.0, gap)
            s.spread_seconds = float(min(120.0, max(15.0, 0.25 * (s.time_budget or 240.0))))
        cfg = props.pq_config(st)
        s.pq_extra = cfg.pop('extra')
        s.pq_thresholds = cfg
        # (Prefer Faces Down is left out for now: a large flat face is often the back of the cosmetic one, a
        # plaque lies face down; an open question, the owner 2026-12-11. pq_prefer_down stays as the hook)
        s.center_xy = bool(st.pack_center) and self.fix == 'NONE'     # (#60; Fix Issues moves parts only a little)
        if self.fix == 'FIX' and st.pack_relax and st.use_clearance and st.clearance_aim_mm > gap:
            s.gap_aim = float(st.clearance_aim_mm)      # (Relax: Jiggle toward the aim, never below the least)
        self._settings = s
        self._start = start if (self.improve or self.fix != 'NONE') else None
        self._mode = 'pack' if self.fix == 'NONE' else self.fix.lower()
        # Pack From Scratch: parts that don't fit go on into new buckets (the owner, 2026-12-01)
        self._overflow = bool(st.pack_overflow and self._mode == 'pack' and not self.improve) and not self._fill
        from . import buckets
        self._base = st.bucket_live if buckets.several(st) else 0
        self._bmap = {0: self._base}            # the job's bucket -> the file's bucket
        self._where = {}                        # object pointer -> the job's bucket it was put in
        self._group = 0
        if self._mode != 'pack':
            s.time_budget = float(st.pack_jiggle_time)
            s.jiggle_turns = 4.0 if st.pack_jiggle_minor else 0.0
            s.jiggle_major = bool(st.pack_jiggle_major)
            s.jiggle_reseat = 3 if st.pack_jiggle_reseat else 0
            self._job = None
        elif not make_job:
            self._job = None                    # (Compare Layouts makes its own)
        elif self._overflow:
            self._job = multi.Overflow(self._parts, s, lock, start=self._start)
        else:
            self._job = J.Job(self._parts, s, lock, start=self._start)
        self._result = None
        self._error = None
        self._t0 = time.perf_counter()
        self._lock = lock
        self._locked_objs = list(locked)
        return True

    def _status(self, context):
        JOB['elapsed'] = time.perf_counter() - self._t0
        if getattr(self, '_result', None) is not None:
            JOB['placed'] = len(self._result.placements)
        title, detail, _frac = progress_view()
        try:
            context.workspace.status_text_set("%s, %s" % (title, detail) if detail else title)
        except Exception:
            pass
        _redraw_views()

    def _end(self, context):
        wm = context.window_manager
        if self._timer is not None:
            wm.event_timer_remove(self._timer)
            self._timer = None
        try:
            context.workspace.status_text_set(None)
        except Exception:
            pass
        if self._job is not None:
            self._job.close()
        if getattr(self, '_proc', None) is not None:
            if self._proc.poll() is None:
                self._kill()
        if getattr(self, '_err', None) is not None:
            self._err.close()
            self._err = None
        if getattr(self, '_dir', None):
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = None
        JOB.update(running=False, stopping=False)
        _pause_pairs(context.scene, False)
        _redraw_views()

    def _poll_process(self):
        """Take what the worker has reported.  Returns True when it is done."""
        r = worker.read_progress(self._dir)
        alive = self._proc.poll() is None
        if r is not None:
            JOB['done'] = r['done']
            JOB['stage'] = r.get('stage')
            JOB['seconds'] = r.get('seconds', 0.0)
            self._take_state(r.get('phase', 'greedy'), r.get('height', 0.0), r.get('budget'),
                             r.get('seconds', 0.0))
            self._result = _result_from(r)
            self._version = r.get('version', 0)
            if r.get('error'):
                self._error = r['error'].strip().splitlines()[-1]
        if not alive and (r is None or not r.get('finished')):
            err = self._stderr_tail()
            if not JOB['stopping']:
                self._error = self._error or ('the packing process ended unexpectedly. ' + err).strip()
        return not alive

    def modal(self, context, event):
        if ((event.type == 'ESC' and event.value == 'PRESS') or JOB.get('stop_request')) \
                and not JOB['stopping']:
            JOB['stop_request'] = False
            JOB['stopping'] = True
            self._stop_t = time.perf_counter()
            if self._proc is not None:
                open(os.path.join(self._dir, 'stop'), 'w').close()
            elif self._job is not None:
                self._job.cancel = True
            self._status(context)
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}          # (the user goes on working meanwhile)
        if self._proc is not None:
            done = self._poll_process()
            if not done and self._stop_t is not None and time.perf_counter() - self._stop_t > 5.0:
                self._kill()                     # (it did not stop at the next part: stop it now)
            self._show_progress(context)
        elif self._job is None:                  # (jiggling in a thread)
            self._take_state('jiggling', 0.0, self._settings.time_budget, time.perf_counter() - self._t0)
            done = not self._thread.is_alive()
        else:
            jb = self._job
            JOB['done'] = jb.progress[0]
            JOB['stage'] = jb.stage_info()
            JOB['seconds'] = time.perf_counter() - self._t0
            self._take_state(jb.phase, jb._best_height() if jb.best else 0.0, jb.budget, jb.elapsed)
            done = not self._thread.is_alive()
        if not done:
            self._status(context)
            return {'PASS_THROUGH'}
        self._end(context)
        if self._error is not None and self._result is None:
            self.report({'ERROR'}, "Packing failed: %s" % safe.tidy(str(self._error)))
            return {'CANCELLED'}
        self._apply(context)
        return {'FINISHED'}

    def _take_state(self, phase, height, budget, seconds):
        if phase != JOB.get('phase'):
            JOB['phase_t'] = time.perf_counter() - self._t0     # (this side's clock: the worker is quiet then)
        if phase != 'greedy' and JOB['first_height'] is None and height:
            JOB['first_height'] = height
        JOB['phase'] = phase
        JOB['height'] = height
        JOB['budget'] = budget
        JOB['time_left'] = None if budget is None else max(0.0, budget - seconds)

    def _show_progress(self, context):
        """Move the parts into place as the packer goes: while the first
        layout fills, the new ones; when a better layout turns up, all of
        them (at most twice a second).  The final layout is applied, and made
        one undo step, at the end."""
        res = self._result
        if res is None:
            return
        k = self._k
        v = getattr(self, '_version', 0)
        if v != self._shown[0]:
            if time.perf_counter() - self._shown[1] < 0.5:
                return
            self._shown = (v, time.perf_counter())
            self._applied = 0
        for p in res.placements[self._applied:]:
            if p.copy < len(self._objects[p.part]):     # (copies to be added wait for the final layout)
                self._place(context, p)
        self._applied = len(res.placements)

    def _bucket(self, context, b):
        """The file's bucket for the job's bucket b: made beside the others, with the printer of the
        bucket packed, when the first part goes into it. Buckets of one job share a color."""
        from . import buckets
        i = self._bmap.get(b)
        if i is not None:
            return i
        scene = context.scene
        st = props.settings(scene)
        if not self._group:
            self._group = buckets.next_group(st) if buckets.several(st) else 1
        for j in range(1, b + 1):
            if j not in self._bmap:
                self._bmap[j] = buckets.new_bucket(scene, like=self._base)
                st.buckets[self._bmap[j]].group = self._group
        st.buckets[self._base].group = self._group
        buckets.rescope(scene)
        return self._bmap[b]

    def _copy_for(self, part, copy):
        """The object for copy `copy` of a part: one of its own, or a linked copy made now (At Least,
        Fill), in the same collections, with the same packer settings."""
        objs = self._objects[part]
        while len(objs) <= copy:
            src = objs[0]
            o = src.copy()                          # (the same mesh: a linked copy, as Alt+D makes)
            self._made = getattr(self, '_made', set()) | {o.as_pointer()}
            for c in src.users_collection:
                c.objects.link(o)
            objs.append(o)
        return objs[copy]

    def _place(self, context, p):
        """Put the object of placement p where the job put it, in the bucket it went into."""
        o = self._copy_for(p.part, p.copy)
        M = p.matrix.copy()
        b = int(getattr(p, 'bucket', 0) or 0)
        if b:
            from . import buckets
            st = props.settings(context.scene)
            i = self._bucket(context, b)
            M[:3, 3] += buckets.box_mm(st, i)[0] - buckets.box_mm(st, self._base)[0]
        if self._where.get(o.as_pointer(), 0) != b:
            from . import buckets
            buckets.assign(context.scene, o, self._bmap[b])
            self._where[o.as_pointer()] = b
            buckets.rescope(context.scene)
        M[:3, :] /= self._k                     # mm -> scene units
        o.matrix_world = _matrix(M)
        return o

    def _stage_beside(self, objs):
        """Put objects in a row beside the volume (+X side), out of the way."""
        k = self._k
        x = self._vhi[0] + 20.0
        for o in objs:
            mw = np.array(o.matrix_world, dtype=np.float64)
            pts = np.array([mw @ np.array([*c, 1.0]) for c in o.bound_box])[:, :3] * k
            lo, hi = pts.min(axis=0), pts.max(axis=0)
            shift = np.array([x - lo[0], self._vlo[1] - lo[1], self._vlo[2] - lo[2]])
            mw[:3, 3] += shift / k
            o.matrix_world = _matrix(mw)
            x += (hi[0] - lo[0]) + 10.0

    def _apply(self, context):
        res = self._result
        k = self._k
        placed = set()
        for p in res.placements:
            o = self._place(context, p)
            placed.add(o.as_pointer())
        # (copies added for At Least / Fill that the final layout doesn't use are not kept)
        for objs in self._objects:
            for o in [o for o in objs if o.as_pointer() in getattr(self, '_made', ()) and o.as_pointer() not in placed]:
                objs.remove(o)
                bpy.data.objects.remove(o)
        # parts that did not fit go in a row beside the volume, out of the way
        n_buckets = 1 + max([int(getattr(p, 'bucket', 0) or 0) for p in res.placements], default=0)
        rest = [o for objs in self._objects for o in objs if o.as_pointer() not in placed]
        missing = len(rest)
        self._stage_beside(rest)
        context.view_layer.update()
        LEFT.clear()
        SPLIT.clear()
        if n_buckets > 1:
            # the badge says "Packed into N buckets" until anything changes
            objs = [o for objs in self._objects for o in objs]
            SPLIT.update(scene=context.scene.name, n=n_buckets, names=[o.name for o in objs],
                         sig=_fingerprint(context.scene, [o.name for o in objs]), checked=time.perf_counter())
        if missing and self._mode == 'pack':
            # the badge says "N parts didn't fit" instead of "staged outside" until anything changes
            objs = [o for objs in self._objects for o in objs]
            LEFT.update(scene=context.scene.name, n=missing, names=[o.name for o in objs],
                        sig=_fingerprint(context.scene, [o.name for o in objs]), checked=time.perf_counter())
        first = [p for p in res.placements if not getattr(p, 'bucket', 0)]
        rep = metrics.measure([('%d' % n, self._parts[p.part].mesh, p.matrix) for n, p in enumerate(first)]
                              + [('locked', m, M) for m, M in self._lock],
                              self._vlo, self._vhi)              # (the whole build: locked parts too)
        total = sum(len(objs) for objs in self._objects)
        if n_buckets > 1:
            msg = "Packed %d of %d parts into %d buckets in %.1f s: the first %.1f mm high, density %.1f %%" % (
                len(res.placements), total, n_buckets, time.perf_counter() - self._t0, rep.height,
                100.0 * (rep.density or 0.0))
        else:
            msg = "%s %d of %d parts in %.1f s: height %.1f mm, density %.1f %%" % (
                "Jiggled" if self._mode != 'pack' else "Packed", len(res.placements), total,
                time.perf_counter() - self._t0, rep.height, 100.0 * (rep.density or 0.0))
        first_h = JOB.get('first_height')
        if first_h and first_h > rep.height + 0.05 and n_buckets == 1:
            msg += " (first layout %.1f mm)" % first_h
        if getattr(res, 'box_only', False) and self._mode == 'pack' and n_buckets == 1:
            # (#83: the quick layout of parts by their boxes, well above what they could reach)
            msg += "; quick layout only: needs more Search Time for a denser layout"
        if missing:
            why = sorted({u[2] for u in res.unplaced}) or ['stopped']
            msg += "; %d left beside the volume (%s)" % (missing, ", ".join(why))
        self.report({'WARNING'} if missing else {'INFO'}, msg)
        # the numbers behind the line, for the panel's results summary (shown while pack_last starts with msg)
        per_mesh, per_bucket = {}, {}
        for objs in self._objects:
            for o in objs:
                n_in, n_all = per_mesh.get(o.data.as_pointer(), (0, 0))
                per_mesh[o.data.as_pointer()] = (n_in + (o.as_pointer() in placed), n_all + 1)
        for p in res.placements:
            b = int(getattr(p, 'bucket', 0) or 0)
            per_bucket[b] = per_bucket.get(b, 0) + 1
        LAST_RESULT.clear()
        LAST_RESULT.update(per_mesh=per_mesh, per_bucket=[per_bucket[b] for b in sorted(per_bucket)],scene=context.scene.name, msg=msg, mode=self._mode, placed=len(res.placements),
                           total=total, buckets=n_buckets, height=rep.height, density=100.0 * (rep.density or 0.0),
                           seconds=time.perf_counter() - self._t0, first_height=first_h or 0.0,
                           left=missing, why=sorted({u[2] for u in res.unplaced}) if missing else [])
        props.settings(context.scene).pack_last = msg
        props.settings(context.scene).last_message = msg[:200]
        if self._mode != 'pack':
            # say what is left once the live check has caught up (#32: the owner could not tell what a
            # fix had left unresolved)
            name, t_end = context.scene.name, time.time() + 60.0
            bpy.app.timers.register(lambda: report_left(name, msg, t_end), first_interval=1.0)
        monitor.tag_redraw_all()

    def cancel(self, context):
        if self._job is not None:
            self._job.cancel = True
        self._end(context)


_LEFT_WORDS = {'COLLIDE': 'collision', 'CLEAR': 'too close', 'PARTIAL': 'partly outside', 'OUTSIDE': 'outside',
               'WALL': 'too close to a wall'}


def report_left(scene_name, msg, t_end, wait=True):
    """After Fix Issues: once the live check has settled, add what is still wrong to the last result
    line and select those parts (nothing left: say so). A timer (returns the seconds to the next try)."""
    scene = bpy.data.scenes.get(scene_name)
    mon = monitor.get(scene) if scene is not None else None
    if mon is None:
        return None
    s = mon.status()
    if wait and (s.get('busy') or s.get('pending')) and time.time() < t_end:
        return 0.5
    rows = [p for p in mon.problems() if not p.get('ignored') and p['kind'] in _LEFT_WORDS]
    if not rows:
        text = msg + ". Nothing left to fix."
    else:
        said = ["%s x %s (%s)" % (p['names'][0], p['names'][1], _LEFT_WORDS[p['kind']]) if p['names'][1]
                else "%s (%s)" % (p['names'][0], _LEFT_WORDS[p['kind']]) for p in rows[:3]]
        more = " and %d more" % (len(rows) - 3) if len(rows) > 3 else ""
        text = msg + ". Still to fix, selected: " + "; ".join(said) + more
        names = {n for p in rows for n in p['names'] if n}
        try:
            vl = bpy.context.view_layer
            for o in scene.objects:
                o.select_set(o.name in names, view_layer=vl)
        except Exception:                               # noqa: BLE001  (no view layer here: no selection)
            pass
    st = props.settings(scene)
    st.pack_last = text
    st.last_message = text[:200]
    monitor.tag_redraw_all()
    return None


class BUCKETBUILDER_OT_pack_stop(Operator):
    """Stop the packing run (the parts placed so far stay where they are)"""
    bl_idname = "bucketbuilder.pack_stop"
    bl_label = "Stop Packing"

    def execute(self, context):
        JOB['stop_request'] = True
        return {'FINISHED'}


class BUCKETBUILDER_OT_pack_timing(Operator):
    """Measure how fast the packer is on this computer (a few minutes, in the
    background). The result goes to the clipboard and to a text called
    "Bucket Builder speed", to paste into a message"""
    bl_idname = "bucketbuilder.pack_timing"
    bl_label = "Measure Packer Speed"

    def invoke(self, context, event):
        if TIMING.get('proc') is not None:
            self.report({'WARNING'}, "Already measuring")
            return {'CANCELLED'}
        exe = python_exe()
        if exe is None:
            self.report({'ERROR'}, "Packing needs the Python that comes with Blender, which was not found: try reinstalling Blender")
            return {'CANCELLED'}
        addon = os.path.dirname(os.path.abspath(__file__))
        self._out = tempfile.NamedTemporaryFile(prefix='bucket_builder_speed_', suffix='.txt', delete=False)
        code = ("import sys; sys.path.insert(0, %r); from pack.timing import main; main(['--greedy'])" % addon)
        kw = {}
        if os.name == 'nt':
            kw['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        TIMING['proc'] = subprocess.Popen([exe, '-I', '-c', code], stdout=self._out,
                                          stderr=subprocess.STDOUT, **kw)
        TIMING['t0'] = time.perf_counter()
        TIMING['fraction'] = 0.0
        TIMING['eta'] = None
        TIMING['done_at'] = None
        self._timer = context.window_manager.event_timer_add(0.5, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        proc = TIMING['proc']
        TIMING['fraction'] = _last_progress(self._out.name, TIMING.get('fraction', 0.0))
        el = time.perf_counter() - TIMING['t0']
        f = TIMING['fraction']
        TIMING['eta'] = el / f * (1.0 - f) if f > 0.02 else None
        try:
            context.workspace.status_text_set("Measuring the packer's speed: %d %%, %s   (it runs in the background)"
                                              % (round(100 * f), _duration(el)))
        except Exception:
            pass
        _redraw_views()
        if proc.poll() is None:
            return {'PASS_THROUGH'}
        context.window_manager.event_timer_remove(self._timer)
        try:
            context.workspace.status_text_set(None)
        except Exception:
            pass
        TIMING['proc'] = None
        self._out.close()
        with open(self._out.name, encoding='utf-8', errors='replace') as f:
            text = ''.join(line for line in f if not line.startswith('@@'))
        os.unlink(self._out.name)
        from . import ops
        text = "Bucket Builder %s packer speed\n\n%s" % (ops.addon_version(), text)
        txt = bpy.data.texts.get("Bucket Builder speed") or bpy.data.texts.new("Bucket Builder speed")
        txt.clear()
        txt.write(text)
        context.window_manager.clipboard = text
        TIMING['done_at'] = time.perf_counter()
        _redraw_views()
        bpy.app.timers.register(_redraw_views, first_interval=DONE_SHOWN + 0.5)    # (to take the badge away)

        def popup(menu, context):
            menu.layout.label(text="The table is on the clipboard: paste it into the chat.", icon='COPYDOWN')
            menu.layout.label(text="It is also in the text \"Bucket Builder speed\".", icon='TEXT')

        context.window_manager.popup_menu(popup, title="Packer speed measured", icon='CHECKMARK')
        self.report({'INFO'}, "Packer speed measured: copied to the clipboard (and the text "
                              "\"Bucket Builder speed\")")
        return {'FINISHED'}


DONE_SHOWN = 60.0      # seconds the "measured" badge stays in the viewport


def _last_progress(path, old):
    """The last "@@progress f" line the timing run has written so far."""
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - 4096))
            tail = f.read().decode('utf-8', 'replace')
        lines = [ln for ln in tail.splitlines() if ln.startswith('@@progress')]
        return float(lines[-1].split()[1]) if lines else old
    except (OSError, ValueError, IndexError):
        return old


def _redraw_views():
    """Ask every 3D viewport of every window to redraw (for the badge)."""
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# the badge at the top of the viewport while the packer (or its speed
# measurement) works in the background, and for a minute after a measurement
# ---------------------------------------------------------------------------

ACCENT = (0.33, 0.62, 1.0, 1.0)
DONE = (0.3, 0.86, 0.4, 1.0)


def badge_state(now=None):
    """(title, detail, fraction or None, color) of what to show, or None."""
    now = time.perf_counter() if now is None else now
    if JOB['running']:
        title, detail, frac = progress_view()
        return (title, detail, frac, DONE if title == ALL_FIT else ACCENT)
    if TIMING.get('proc') is not None:
        f = TIMING.get('fraction', 0.0)
        left = "" if TIMING.get('eta') is None else "about %s left, " % _duration(TIMING['eta'])
        return ("Measuring packer speed: %d %%" % round(100 * f), left + "runs in the background", f, ACCENT)
    t = TIMING.get('done_at')
    if t is not None and now - t < DONE_SHOWN:
        return ("Packer speed measured", "copied to the clipboard: paste it into the chat", 1.0, DONE)
    return None


def _wedge(cx, cy, r, frac, n=48):
    """Triangles of a pie slice from 12 o'clock, clockwise."""
    k = max(1, int(round(n * frac)))
    a = math.pi / 2 - np.linspace(0.0, 2 * math.pi * frac, k + 1)
    ring = np.stack([cx + r * np.cos(a), cy + r * np.sin(a)], axis=1)
    tri = np.empty((k, 3, 2), dtype=np.float32)
    tri[:, 0] = (cx, cy)
    tri[:, 1] = ring[:-1]
    tri[:, 2] = ring[1:]
    return tri.reshape(-1, 2)


def _hud_shown(scene):
    st = props.settings(scene)
    return st is not None and props.active(st) and st.show_hud and monitor.get(scene) is not None


def draw_badge():
    if JOB['running'] and _hud_shown(bpy.context.scene):
        return                                   # (the build check's badge shows the packer's progress)
    state = badge_state()
    if state is None:
        return
    try:
        import gpu
        from gpu_extras.batch import batch_for_shader
        from . import overlay
        title, detail, frac, color = state
        context = bpy.context
        region = context.region
        ui = context.preferences.system.ui_scale
        r = 20.0 * ui
        big, small = 17.0 * ui, 12.0 * ui
        tw = max(overlay._text_width(title, big), overlay._text_width(detail, small))
        w = 2 * r + 14 * ui + tw + 28 * ui
        h = 2 * r + 20 * ui
        x0 = 0.5 * (region.width - w)
        y0 = region.height - h - 46 * ui                 # (below the header and its tools)
        sh = gpu.shader.from_builtin('UNIFORM_COLOR')
        gpu.state.blend_set('ALPHA')
        quad = np.array([[x0, y0], [x0 + w, y0], [x0 + w, y0 + h],
                         [x0, y0], [x0 + w, y0 + h], [x0, y0 + h]], dtype=np.float32)
        sh.bind()
        sh.uniform_float("color", (0.08, 0.08, 0.08, 0.78))
        batch_for_shader(sh, 'TRIS', {"pos": quad}).draw(sh)
        sh.uniform_float("color", color[:3] + (1.0,))
        edge = np.array([[x0, y0], [x0 + 3 * ui, y0], [x0 + 3 * ui, y0 + h],
                         [x0, y0], [x0 + 3 * ui, y0 + h], [x0, y0 + h]], dtype=np.float32)
        batch_for_shader(sh, 'TRIS', {"pos": edge}).draw(sh)
        cx, cy = x0 + 14 * ui + r, y0 + 0.5 * h
        sh.uniform_float("color", (0.35, 0.35, 0.35, 0.9))
        batch_for_shader(sh, 'TRIS', {"pos": overlay._fan(cx, cy, r)}).draw(sh)
        if frac is not None and frac > 0:
            sh.uniform_float("color", color)
            batch_for_shader(sh, 'TRIS', {"pos": _wedge(cx, cy, r, min(frac, 1.0))}).draw(sh)
        tx = cx + r + 14 * ui
        overlay._text_shadow(True)
        overlay._text(tx, y0 + 0.5 * h + 3 * ui, title, big, (1.0, 1.0, 1.0, 1.0))
        overlay._text(tx, y0 + 0.5 * h - small - 4 * ui, detail, small, (0.85, 0.85, 0.85, 1.0))
        overlay._text_shadow(False)
        gpu.state.blend_set('NONE')
    except Exception as ex:                      # a badge must never break the viewport
        print("Bucket Builder: badge not drawn:", ex)


_badge_handle = []


TIMING = {'proc': None, 't0': 0.0, 'fraction': 0.0, 'eta': None, 'done_at': None}


JOB = {'running': False, 'done': 0, 'total': 0, 'eta': None, 'elapsed': 0.0, 'stopping': False,
       'phase': 'greedy', 'height': 0.0, 'first_height': None, 'budget': None, 'time_left': None,
       'stage': None, 'seconds': 0.0, 'mode': None, 'placed': 0, 'budget0': None}


LEFT = {}       # the last pack's parts that did not fit: {scene, n, names, sig, checked}


def _fingerprint(scene, names):
    """What a change to the packed parts (moved, added, removed) would change."""
    objs = scene.objects
    out = [len(objs)]
    for nm in names:
        o = objs.get(nm)
        if o is None:
            out.append(None)
            continue
        out.append(tuple(round(v, 5) for row in o.matrix_world for v in row))
    return tuple(out)


def didnt_fit(scene):
    """How many parts the last pack could not fit, while nothing has changed since (moved, added,
    removed parts, or a new run); 0 otherwise."""
    if not LEFT or JOB['running'] or scene is None or LEFT.get('scene') != scene.name:
        return 0
    now = time.perf_counter()
    if now - LEFT['checked'] > 0.25:              # (at most four times a second: it reads every part)
        LEFT['checked'] = now
        try:
            same = _fingerprint(scene, LEFT['names']) == LEFT['sig']
        except Exception:                         # noqa: BLE001
            same = False
        if not same:
            LEFT.clear()
            return 0
    return LEFT['n']


SPLIT = {}      # the last pack's overflow into new buckets: {scene, n, names, sig, checked}


def split_into(scene):
    """How many buckets the last pack filled, while nothing has changed since; 0 otherwise (and for
    a pack into one bucket)."""
    if not SPLIT or JOB['running'] or scene is None or SPLIT.get('scene') != scene.name:
        return 0
    now = time.perf_counter()
    if now - SPLIT['checked'] > 0.25:
        SPLIT['checked'] = now
        try:
            same = _fingerprint(scene, SPLIT['names']) == SPLIT['sig']
        except Exception:                         # noqa: BLE001
            same = False
        if not same:
            SPLIT.clear()
            return 0
    return SPLIT['n']


ALL_FIT = "All parts fit"


def progress_view():
    """progress_view_one, saying which bucket the packer fills when it has gone on into new ones
    (Overflow Into New Buckets)."""
    title, detail, frac = _progress_view()
    st = JOB.get('stage') or {}
    b = int(st.get('bucket') or 0) if isinstance(st, dict) else 0
    if b and JOB['running'] and not JOB['stopping'] and JOB.get('phase') != 'spreading':
        detail = "new bucket %d; %s" % (b + 1, detail) if detail else "new bucket %d" % (b + 1)
    return title, detail, frac


def _progress_view():
    """(headline, detail, fraction 0 - 1 or None) of the packer's progress: one wording for the
    badge, the panel and the status bar (the owner, 2026-11-30: say which step it is on, let the pie
    move during each step, and give a time only where it is honest)."""
    done, total = JOB['done'], max(JOB['total'], 1)
    st = JOB.get('stage') or {}
    key = st.get('key', 'prepare')
    phase = JOB.get('phase', 'greedy')
    seconds = JOB.get('seconds') or JOB.get('elapsed') or 0.0
    budget = JOB.get('budget') or 0.0
    esc = "Esc keeps the best layout"
    if JOB['stopping']:
        return "Stopping the packer", "the parts placed so far stay", None
    if phase == 'jiggling' or (JOB.get('mode') not in (None, 'pack') and phase != 'spreading'):
        frac = min(1.0, seconds / budget) if budget > 0 else None
        left = max(0.0, budget - seconds) if budget > 0 else None
        return ("Fixing issues", ("up to %s left, " % _duration(left) if left else "") + "Esc to stop", frac)
    if phase == 'spreading':
        took, span = (JOB.get('elapsed') or 0.0) - (JOB.get('phase_t') or 0.0), JOB.get('spread_s') or 0.0
        if 0 < span and took < span:
            return ("Spreading the parts out", "evening out the gaps; about %s left" % _duration(span - took),
                    took / span)
        return "Spreading the parts out", "evening out the gaps", None
    if key == 'prepare' and not st.get('all_in'):
        return "Getting ready", "Esc to stop", 0.0
    if key == 'analyze':
        n = st['total'] - 1
        if st['done'] < n:
            return ("Analyzing mesh %d of %d" % (st['done'] + 1, n), "finding its smallest box",
                    st['done'] / max(st['total'], 1))
        return "Trying simple layouts", "boxes and rows of parts", n / max(st['total'], 1)
    if key == 'stacks' and not st.get('all_in'):
        return "Trying stacks of parts", "Esc to stop", 0.0
    if key == 'kinds' and not st.get('all_in'):
        return ("Laying out part kind %d of %d" % (min(st['done'] + 1, st['total']), st['total']),
                "Esc to stop", st['done'] / max(st['total'], 1))
    if key == 'packing' and not st.get('all_in') and not st.get('layout'):
        d, n = st['done'], max(st['total'], 1)
        el = JOB.get('elapsed') or seconds
        eta = (el / d * (n - d)) if d >= 2 else None
        return ("Packing part %d of %d" % (min(d + 1, n), n),
                ("about %s left, " % _duration(eta) if eta is not None else "") + "Esc to stop", d / n)
    # a layout is at hand: the rest of the time looks for a better one
    placed = JOB.get('placed') or (total if st.get('all_in') else done)
    what = ("all %d parts in" % total if placed >= total else "%d of %d parts in" % (placed, total))
    if JOB.get('height') and placed >= total:
        what += ", %.0f mm high" % JOB['height']
    if key == 'compacting' or budget <= 0:
        return "Finishing up", what, 1.0 if key == 'compacting' else None
    left = budget - seconds
    if left < 1.0:
        return "Finishing up", what, 1.0
    extra = ""
    set_ = JOB.get('budget0')
    if set_ and budget > set_ * 1.01:
        # (the job adds time once when parts are left out or the build nears the top: say so, or the
        # bar seems to lie; the owner, 2026-11-24, on honest estimates)
        extra = " (extra time: %s)" % ("parts left out" if placed < total else "near the top")
    if (JOB.get('placed') or 0) >= total:
        # every part is in (in the layout the parts have been moved to, not just the job's word): stopping now gives a complete build; the rest only makes it denser or lower
        # (the owner, 2026-11-30: say so, and color the ring)
        high = " (%.0f mm high)" % JOB['height'] if JOB.get('height') else ""
        return (ALL_FIT, "Esc to keep it%s, or let it improve: up to %s left%s"
                % (high, _duration(left), extra), min(1.0, seconds / budget))
    return ("Improving layout", "%s; up to %s left%s, %s" % (what, _duration(left), extra, esc),
            min(1.0, seconds / budget))


def all_fit():
    """True while the packer runs with a layout at hand that holds every part: Esc now gives a
    complete build."""
    if not JOB.get('running') or JOB.get('stopping'):
        return False
    try:
        return progress_view()[0] == ALL_FIT
    except Exception:                                   # noqa: BLE001
        return False


def _duration(s):
    s = int(round(s))
    return "%d s" % s if s < 90 else "%d min %02d s" % (s // 60, s % 60)


def _result_from(r):
    from .pack.problem import Placement, Result
    res = Result()
    res.placements = [Placement(int(row[0]), int(row[1]), np.array(row[3], float).reshape(4, 4), int(row[2]), None,
                                int(row[4]) if len(row) > 4 else 0) for row in r['placements']]
    res.unplaced = [(int(i), int(c), why) for i, c, why in r['unplaced']]
    res.seconds = r.get('seconds', 0.0)
    res.box_only = bool(r.get('box_only', False))
    return res


def python_exe():
    """Blender's own Python interpreter (it has NumPy), or None."""
    import glob
    import sys
    exe = sys.executable or ''
    if os.path.basename(exe).lower().startswith('python') and os.path.exists(exe):
        return exe
    base = os.path.dirname(bpy.app.binary_path)
    ver = "%d.%d" % bpy.app.version[:2]
    for pat in (os.path.join(base, ver, 'python', 'bin', 'python*'),
                os.path.join(base, '..', 'Resources', ver, 'python', 'bin', 'python*')):
        hits = sorted(h for h in glob.glob(pat) if os.path.isfile(h))
        if hits:
            return hits[0]
    return None


def _pause_pairs(scene, flag):
    """Collision checks wait while parts fly into place (the packer keeps
    them apart; the monitor looks again at the end)."""
    mon = monitor.get(scene)
    if mon is not None:
        mon.packing = flag
        mon.params_dirty = True


def _matrix(M):
    from mathutils import Matrix
    return Matrix([list(map(float, row)) for row in M])


def draw_rotation_rule(layout, holder, prop='bucket_builder_pack_mode', prefix='bucket_builder_'):
    """The rotation rule of an object, mesh, collection or the bucket: the mode, and with Tilt Range its
    numbers (one look everywhere)."""
    layout.prop(holder, prop)
    if getattr(holder, prop) == 'TILT':
        row = layout.row(align=True)
        row.prop(holder, prefix + 'tilt_min', text="Least")
        row.prop(holder, prefix + 'tilt_max', text="Most")
        layout.prop(holder, prefix + 'tilt_spin')


class BUCKETBUILDER_PT_collection_packing(bpy.types.Panel):
    """The packer's rotation rule for the parts of a collection (Properties > Collection)."""
    bl_label = "Bucket Packer"
    bl_idname = "BUCKETBUILDER_PT_collection_packing"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'collection'
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return getattr(context, 'collection', None) is not None

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        draw_rotation_rule(layout, context.collection)


class BUCKETBUILDER_PT_object_packing(bpy.types.Panel):
    """The packer's settings of one part (Properties > Object)."""
    bl_label = "Bucket Packer"
    bl_idname = "BUCKETBUILDER_PT_object_packing"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'object'
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        o = getattr(context, 'object', None)
        return o is not None and o.type == 'MESH'

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        o = context.object
        draw_rotation_rule(layout, o)
        layout.prop(o, "bucket_builder_pack_lock")
        layout.prop(o, "bucket_builder_pack_essential")
        col = layout.column(heading="Every Copy of the Mesh")
        draw_rotation_rule(col, o.data)
        col.prop(o.data, "bucket_builder_pack_count")
        if o.data.bucket_builder_pack_count == 'AT_LEAST':
            col.prop(o.data, "bucket_builder_pack_min")


class BUCKETBUILDER_OT_pack_lock_packed(bpy.types.Operator):
    """Lock every part that is inside the bucket, so the next pack leaves them where they are and only
    places the parts waiting beside it (unlock: every locked part of the bucket is free again)"""
    bl_idname = "bucketbuilder.pack_lock_packed"
    bl_label = "Lock Packed Parts"
    bl_options = {'REGISTER', 'UNDO'}

    unlock: BoolProperty(default=False, options={'SKIP_SAVE'})

    def execute(self, context):
        from . import buckets
        scene = context.scene
        if self.unlock:
            objs = [o for o in buckets.members(scene, scene.objects) if o.type == 'MESH' and o.bucket_builder_pack_lock]
            for o in objs:
                o.bucket_builder_pack_lock = False
            self.report({'INFO'}, "Unlocked %d parts" % len(objs))
            return {'FINISHED'}
        move, _locked = candidates(context, False)
        k = mm_per_unit(scene, move)
        vlo, vhi = volume_mm(scene, k)
        n = 0
        for o in move:
            mw = np.array(o.matrix_world, dtype=np.float64)
            P = np.array([mw @ np.array([*c, 1.0]) for c in o.bound_box])[:, :3] * k
            c = P.mean(0)                       # (a turned part's box corners can poke out: its middle counts)
            if np.all(c > np.asarray(vlo)) and np.all(c < np.asarray(vhi)):
                o.bucket_builder_pack_lock = True
                n += 1
        self.report({'INFO'}, "Locked %d packed parts: the next pack places only the others" % n)
        return {'FINISHED'}


# SHA-256 of starter presets as earlier versions shipped them: a copy still exactly like one of these was
# never edited by the user, so a newer starter replaces it (#83: Quick Check got 1.5 minutes in 1.16.2)
OLD_STARTERS = {
    'Quick_Check.py': {'5726fe11434aa037c2485a4bc2ac413bbf54a2c5b2a49df94807a6db97904698'},   # Search Time Quick
}


def install_presets():
    """Copy the starter packing presets into the user's preset folder, never over one the user made or
    edited; an unedited copy of an older starter is brought up to date."""
    import hashlib
    import shutil
    src = os.path.join(os.path.dirname(__file__), "presets")
    try:
        dst = bpy.utils.user_resource('SCRIPTS', path=os.path.join("presets", "bucket_builder", "packing"),
                                      create=True)
        for f in os.listdir(src):
            if not f.endswith('.py'):
                continue
            there = os.path.join(dst, f)
            if os.path.exists(there):
                with open(there, 'rb') as fh:
                    if hashlib.sha256(fh.read()).hexdigest() not in OLD_STARTERS.get(f, ()):
                        continue                # (the user's own, or already this version's)
            shutil.copyfile(os.path.join(src, f), there)
    except OSError:
        pass                                    # (a read-only profile: no starter presets)


CLASSES = (BUCKETBUILDER_OT_pack, BUCKETBUILDER_OT_pack_lock_packed, BUCKETBUILDER_OT_pack_stop, BUCKETBUILDER_OT_pack_timing,
           BUCKETBUILDER_PT_collection_packing, BUCKETBUILDER_PT_object_packing)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    _badge_handle.append(bpy.types.SpaceView3D.draw_handler_add(draw_badge, (), 'WINDOW', 'POST_PIXEL'))
    bpy.types.Object.bucket_builder_pack_mode = EnumProperty(
        name="Pack Rotation", items=OBJECT_MODE_ITEMS, default='DEFAULT',
        description="How the packer may turn this part")
    bpy.types.Object.bucket_builder_pack_lock = BoolProperty(
        name="Locked", default=False,
        description="The packer leaves this part where it is and packs the others around it")
    bpy.types.Mesh.bucket_builder_pack_mode = EnumProperty(
        name="Pack Rotation", items=MESH_MODE_ITEMS, default='DEFAULT',
        description="How the packer may turn every part made of this mesh (a part's own setting "
                    "overrides this)")
    bpy.types.Collection.bucket_builder_pack_mode = EnumProperty(
        name="Pack Rotation", items=COLLECTION_MODE_ITEMS, default='DEFAULT',
        description="How the packer may turn the parts in this collection (a part's or its mesh's own "
                    "setting overrides this)")
    for t in (bpy.types.Object, bpy.types.Mesh, bpy.types.Collection):
        t.bucket_builder_tilt_min = FloatProperty(
            name="Least Tilt", default=0.0, min=0.0, max=90.0, precision=1,
            description="With Tilt Range: the least the part leans off vertical, in degrees")
        t.bucket_builder_tilt_max = FloatProperty(
            name="Most Tilt", default=20.0, min=0.0, max=90.0, precision=1,
            description="With Tilt Range: the most the part leans off vertical, in degrees")
        t.bucket_builder_tilt_spin = BoolProperty(
            name="Turn About Z", default=True,
            description="With Tilt Range: also turn the part about the vertical, by the Turn Step")
    bpy.types.Mesh.bucket_builder_pack_count = EnumProperty(
        name="Quantity", items=COUNT_ITEMS, default='COPIES',
        description="How many of this part to pack: the copies there are, at least a number, or as many as fit")
    bpy.types.Mesh.bucket_builder_pack_min = IntProperty(
        name="At Least", default=1, min=1, soft_max=200,
        description="With At Least: how many copies of this part to pack (copies are added when there are fewer)")
    bpy.types.Mesh.bucket_builder_pack_essential = BoolProperty(
        name="Essential", default=False,
        description="Every part made of this mesh is essential: placed before the others")
    bpy.types.WindowManager.bucket_builder_pack_part = bpy.props.IntProperty(default=-1, options={'SKIP_SAVE'})
    bpy.types.Object.bucket_builder_pack_essential = BoolProperty(
        name="Essential", default=False,
        description="When some parts are marked essential, the packer places all of them first, "
                    "and the others only where there is room left")
    tempdir.sweep_stale()                      # (job folders left by a crashed session)
    install_presets()


def unregister():
    while _badge_handle:
        bpy.types.SpaceView3D.draw_handler_remove(_badge_handle.pop(), 'WINDOW')
    for t in (bpy.types.Object, bpy.types.Mesh, bpy.types.Collection):
        del t.bucket_builder_tilt_min, t.bucket_builder_tilt_max, t.bucket_builder_tilt_spin
    del bpy.types.Collection.bucket_builder_pack_mode
    del bpy.types.Mesh.bucket_builder_pack_count
    del bpy.types.Mesh.bucket_builder_pack_min
    del bpy.types.Object.bucket_builder_pack_essential
    del bpy.types.WindowManager.bucket_builder_pack_part
    del bpy.types.Mesh.bucket_builder_pack_essential
    del bpy.types.Mesh.bucket_builder_pack_mode
    del bpy.types.Object.bucket_builder_pack_lock
    del bpy.types.Object.bucket_builder_pack_mode
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
