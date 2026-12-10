# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare Layouts: the active bucket's parts packed for two or three goals at once, side by side
(docs/DECISIONS.md, "Compare Layouts").

Each layout ("alternative", pack.multi.ALTERNATIVES) is a row of buckets: the first row is the active
bucket with the parts themselves; every other row is a copy of the parts (linked duplicates, sharing
their meshes) in buckets of its own behind it. Each row is packed by a worker process of its own, with
Overflow Into New Buckets on, so the rows fill at the same time and a row grows new buckets to the
right when its goal needs them. A row's buckets share an outline color and carry the layout's name.

Keep This Layout moves the parts themselves to where the chosen row has its copies (in buckets of the
first row, made or deleted to match), then deletes the other rows with their copies. The parts keep
their names and data; nothing else in the file is touched.
"""

import os
import shutil
import subprocess
import time

import bpy
import numpy as np
from bpy.props import IntProperty
from bpy.types import Operator

from . import buckets, monitor, packing, props
from .pack import multi, tempdir, worker

ORIGINAL = "bucket_builder_original"     # on a copy: the part it stands for (an ID property)
LIVE = {'running': False, 'rows': [], 'stopping': False, 't0': 0.0}   # what the panel shows while it runs


def chosen(st):
    return [k for k, *_ in multi.ALTERNATIVES if getattr(st, 'compare_' + k.lower(), False)]


def running():
    return LIVE['running']


def _shift(o, d):
    mw = o.matrix_world.copy()
    mw.translation = mw.translation + type(mw.translation)([float(v) for v in d])
    o.matrix_world = mw


class BUCKETBUILDER_OT_compare_layouts(Operator):
    """Pack the parts of the active bucket for each goal ticked below at once, each layout in its own row
    of buckets, so you can weigh them side by side; then keep one"""
    bl_idname = "bucketbuilder.compare_layouts"
    bl_label = "Compare Layouts"
    bl_options = {'UNDO'}

    # (what packing.BUCKETBUILDER_OT_pack._prepare reads)
    selected_only = False
    improve = False
    fix = 'NONE'

    @classmethod
    def poll(cls, context):
        st = props.settings(context.scene)
        if context.mode != 'OBJECT' or st is None:
            return False
        if packing.JOB['running'] or LIVE['running']:
            cls.poll_message_set("A packing run is already going on")
            return False
        if len(chosen(st)) < 2:
            cls.poll_message_set("Tick at least two layouts to compare")
            return False
        if len(st.alternatives):
            cls.poll_message_set("Keep one of the layouts on show first")
            return False
        return True

    # ------------------------------------------------------------ setting up
    def _setup(self, context):
        sel = [o for o in context.selected_objects if o.type == 'MESH']
        self.selected_only = bool(sel)
        if not packing.BUCKETBUILDER_OT_pack._prepare(self, context, make_job=False):
            return False
        scene = context.scene
        st = props.settings(scene)
        keys = chosen(st)
        buckets._start(st)
        base = st.bucket_live
        self._base = base
        size = np.asarray(st.volume_size, float)
        lo0 = buckets.box_mm(st, base)[0]
        step_y = float(size[1]) + buckets.gap_mm(size)
        k = self._k
        self._rows = []
        st.alternatives.clear()
        for n, key in enumerate(keys):
            name, short, _text = multi.describe(key)
            g = buckets.next_group(st)
            row_y = float(lo0[1]) + n * step_y
            if n == 0:
                first = base
                objs = self._objects
            else:
                first = buckets.new_bucket(scene, like=base, row_y=row_y, name="%s 1" % short)
                coll = st.buckets[first].collection
                d = (buckets.box_mm(st, first)[0] - lo0) / k
                objs = []
                for group in self._objects:
                    row = []
                    for o in group:
                        c = o.copy()                     # (linked: the copy shares the part's mesh)
                        c[ORIGINAL] = o
                        coll.objects.link(c)
                        row.append(c)
                    objs.append(row)
                for o in self._locked_objs:
                    c = o.copy()
                    coll.objects.link(c)
                    _shift(c, d)
            st.buckets[first].group = g
            st.buckets[first].alt = key
            a = st.alternatives.add()
            a.key, a.name, a.group = key, name, g
            a.total = sum(p.quantity for p in self._parts)
            self._rows.append({'key': key, 'name': name, 'short': short, 'group': g, 'row_y': row_y,
                               'bmap': {0: first}, 'objs': objs, 'where': {}, 'result': None, 'version': -1,
                               'shown': 0.0, 'applied': 0, 'proc': None, 'dir': None, 'err': None,
                               'summary': None, 'done': False, 'stage': None,
                               'settings': multi.alternative_settings(key, self._settings)})
        for r in self._rows:
            self._stage(context, r, [o for g in r['objs'] for o in g])
        buckets.rescope(scene)
        return True

    def _first_lo(self, context, r):
        st = props.settings(context.scene)
        return buckets.box_mm(st, r['bmap'][0])

    def _stage(self, context, r, objs):
        """Parts not (yet) placed wait in a row in front of their layout's first bucket."""
        k = self._k
        lo, hi = self._first_lo(context, r)
        x = float(lo[0])
        for o in objs:
            mw = np.array(o.matrix_world, dtype=np.float64)
            pts = np.array([mw @ np.array([*c, 1.0]) for c in o.bound_box])[:, :3] * k
            plo, phi = pts.min(axis=0), pts.max(axis=0)
            shift = np.array([x - plo[0], lo[1] - 20.0 - phi[1], lo[2] - plo[2]])
            mw[:3, 3] += shift / k
            o.matrix_world = packing._matrix(mw)
            x += (phi[0] - plo[0]) + 10.0

    # ------------------------------------------------------------ placing
    def _bucket(self, context, r, b):
        i = r['bmap'].get(b)
        if i is not None:
            return i
        scene = context.scene
        st = props.settings(scene)
        for j in range(1, b + 1):
            if j not in r['bmap']:
                name = None if r is self._rows[0] else "%s %d" % (r['short'], j + 1)
                i = buckets.new_bucket(scene, like=self._base, row_y=r['row_y'], name=name)
                st.buckets[i].group = r['group']
                st.buckets[i].alt = r['key']
                r['bmap'][j] = i
        buckets.rescope(scene)
        return r['bmap'][b]

    def _place(self, context, r, p):
        st = props.settings(context.scene)
        o = r['objs'][p.part][p.copy]
        M = p.matrix.copy()
        b = int(p.bucket or 0)
        i = self._bucket(context, r, b)
        M[:3, 3] += buckets.box_mm(st, i)[0] - buckets.box_mm(st, self._base)[0]
        if r['where'].get(o.as_pointer(), 0) != b:
            buckets.assign(context.scene, o, i)
            r['where'][o.as_pointer()] = b
            buckets.rescope(context.scene)
        M[:3, :] /= self._k
        o.matrix_world = packing._matrix(M)

    def _show(self, context, r, final=False):
        res = r['result']
        if res is None:
            return
        v = r['version']
        if v != r.get('shown_v'):
            if not final and time.perf_counter() - r['shown'] < 0.5:
                return
            r['shown_v'], r['shown'], r['applied'] = v, time.perf_counter(), 0
        for p in res.placements[r['applied']:]:
            self._place(context, r, p)
        r['applied'] = len(res.placements)

    # ------------------------------------------------------------ running
    def execute(self, context):
        """Without a window (scripts, tests): each layout in turn, in this process."""
        if not self._setup(context):
            return {'CANCELLED'}
        for r in self._rows:
            ov = multi.Overflow(self._parts, r['settings'], self._lock)
            try:
                res = ov.run()
            finally:
                ov.close()
            r['result'], r['version'] = res, 1
            r['summary'] = multi.summary(self._parts, res.placements, res.unplaced, r['settings'].vlo,
                                         r['settings'].vhi)
            r['done'] = True
        self._finish(context)
        return {'FINISHED'}

    def invoke(self, context, event):
        exe = packing.python_exe()
        if exe is None:
            self.report({'ERROR'}, "Compare Layouts needs Blender's own Python, which was not found")
            return {'CANCELLED'}
        if not self._setup(context):
            return {'CANCELLED'}
        workers = max(1, min(8, (os.cpu_count() or 1) - 2) // len(self._rows))
        tempdir.sweep_stale()
        addon = os.path.dirname(os.path.abspath(__file__))
        for r in self._rows:
            r['dir'] = tempdir.new_job_folder()
            worker.write_job(r['dir'], self._parts, r['settings'], self._lock, None, 'pack',
                             overflow=multi.MAX_BUCKETS, workers=workers, summary=True)
            code = ("import sys; sys.path.insert(0, %r); from pack.worker import main; sys.exit(main(%r))"
                    % (addon, r['dir']))
            kw = {}
            if os.name == 'nt':
                kw['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | \
                    getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
            else:
                kw['preexec_fn'] = lambda: os.nice(5)
                kw['start_new_session'] = True
            r['err'] = open(os.path.join(r['dir'], 'stderr.txt'), 'wb')
            r['proc'] = subprocess.Popen([exe, '-I', '-c', code], stdout=subprocess.DEVNULL, stderr=r['err'], **kw)
        LIVE.update(running=True, stopping=False, t0=time.perf_counter(), rows=self._live_rows(), stop=False)
        self._stop_t = None
        packing._pause_pairs(context.scene, True)
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.25, window=context.window)
        wm.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _live_rows(self):
        out = []
        for r in self._rows:
            res = r['result']
            placed = len(res.placements) if res is not None else 0
            total = sum(p.quantity for p in self._parts)
            nb = 1 + max([int(p.bucket or 0) for p in res.placements], default=0) if res is not None and \
                res.placements else 1
            out.append({'name': r['name'], 'group': r['group'], 'placed': placed, 'total': total, 'buckets': nb,
                        'done': r['done'], 'stage': r.get('stage')})
        return out

    def modal(self, context, event):
        if ((event.type == 'ESC' and event.value == 'PRESS') or LIVE.get('stop')) and not LIVE['stopping']:
            LIVE['stopping'] = True
            self._stop_t = time.perf_counter()
            for r in self._rows:
                if r['dir']:
                    open(os.path.join(r['dir'], 'stop'), 'w').close()
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        alive = False
        for r in self._rows:
            if r['done']:
                continue
            rep = worker.read_progress(r['dir'])
            if rep is not None:
                r['result'] = packing._result_from(rep)
                r['version'] = rep.get('version', 0)
                r['stage'] = rep.get('phase')
                if rep.get('summary'):
                    r['summary'] = rep['summary']
            running_ = r['proc'].poll() is None
            if running_ and self._stop_t is not None and time.perf_counter() - self._stop_t > 5.0:
                self._kill(r)
                running_ = False
            if not running_:
                r['done'] = True
            alive = alive or running_
            self._show(context, r, final=r['done'])
        LIVE['rows'] = self._live_rows()
        el = time.perf_counter() - LIVE['t0']
        try:
            context.workspace.status_text_set("Comparing %d layouts: %s (%s), Esc to stop" % (
                len(self._rows), ", ".join("%s %d of %d" % (x['name'], x['placed'], x['total'])
                                           for x in LIVE['rows']), packing._duration(el)))
        except Exception:                                   # noqa: BLE001
            pass
        monitor.tag_redraw_all()
        if alive:
            return {'PASS_THROUGH'}
        self._end(context)
        self._finish(context)
        return {'FINISHED'}

    def _kill(self, r):
        p = r['proc']
        try:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=10)
            else:
                os.killpg(p.pid, 9)
        except Exception:                                   # noqa: BLE001
            pass

    def _end(self, context):
        wm = context.window_manager
        if getattr(self, '_timer', None) is not None:
            wm.event_timer_remove(self._timer)
            self._timer = None
        try:
            context.workspace.status_text_set(None)
        except Exception:                                   # noqa: BLE001
            pass
        for r in self._rows:
            if r['proc'] is not None and r['proc'].poll() is None:
                self._kill(r)
            if r['err'] is not None:
                r['err'].close()
            if r['dir']:
                shutil.rmtree(r['dir'], ignore_errors=True)
        LIVE.update(running=False, stopping=False, stop=False)
        packing._pause_pairs(context.scene, False)

    def cancel(self, context):
        self._end(context)

    def _finish(self, context):
        """Every row placed as its worker left it; what didn't fit waits in front of its row; the
        numbers go into the table."""
        scene = context.scene
        st = props.settings(scene)
        for n, r in enumerate(self._rows):
            self._show(context, r, final=True)
            res = r['result']
            placed = set()
            if res is not None:
                placed = {(p.part, p.copy) for p in res.placements}
            rest = [o for i, g in enumerate(r['objs']) for c, o in enumerate(g) if (i, c) not in placed]
            self._stage(context, r, rest)
            a = st.alternatives[n]
            sm = r['summary'] or {}
            a.done = True
            a.buckets = int(sm.get('buckets', len({p.bucket for p in res.placements}) if res else 0))
            a.placed = int(sm.get('placed', len(placed)))
            a.height = float(sm.get('height', 0.0))
            a.density = float(sm.get('density', 0.0))
            a.walls = int(sm.get('walls', 0))
            a.pairs = int(sm.get('pairs', 0))
            a.up = int(sm.get('up', 0))
        buckets.activate(scene, self._base)
        buckets.rescope(scene)
        msg = "Compared %d layouts: " % len(self._rows) + "; ".join(
            "%s %d bucket%s" % (a.name, a.buckets, '' if a.buckets == 1 else 's') for a in st.alternatives)
        st.pack_last = msg
        st.last_message = msg[:200]
        self.report({'INFO'}, msg)
        monitor.tag_redraw_all()


def keep(scene, index):
    """Keep layout `index` of the alternatives on show: the parts themselves go where its copies are,
    in buckets of the first row (made or deleted to match), and every other row is deleted with its
    copies. Returns the number of buckets the kept layout has."""
    st = props.settings(scene)
    alts = list(st.alternatives)
    key = alts[index].key
    key0 = alts[0].key
    group = alts[index].group

    def row(k):
        idx = [i for i, b in enumerate(st.buckets) if b.alt == k]
        return sorted(idx, key=lambda i: float(buckets.box_mm(st, i)[0][0]))

    first = row(key0)[0]
    buckets.activate(scene, first)
    mon = monitor.get(scene)
    kmm = mon.mm_per_unit if mon is not None else 1.0
    if index > 0:
        src = row(key)
        dst = row(key0)
        row_y = float(buckets.box_mm(st, dst[0])[0][1])
        while len(dst) < len(src):
            i = buckets.new_bucket(scene, like=dst[0], row_y=row_y)
            st.buckets[i].alt = key0
            dst = row(key0)
        names_dst = [st.buckets[i].name for i in dst]
        names_src = [st.buckets[i].name for i in src]
        moved = set()
        for j, nsrc in enumerate(names_src):
            si = next(i for i, b in enumerate(st.buckets) if b.name == nsrc)
            di = next(i for i, b in enumerate(st.buckets) if b.name == names_dst[j])
            d = (buckets.box_mm(st, di)[0] - buckets.box_mm(st, si)[0]) / kmm
            coll = st.buckets[si].collection
            for c in list(coll.all_objects) if coll is not None else []:
                o = c.get(ORIGINAL)
                if o is None or o.name not in scene.objects:
                    continue
                o.matrix_world = c.matrix_world.copy()
                _shift(o, d)
                buckets.assign(scene, o, di)
                moved.add(o.name)
        # the first row's buckets the kept layout doesn't fill go (only the parts that were in them
        # move: by now none are)
        extra = names_dst[len(names_src):]
        for nm in reversed(extra):
            i = next(i for i, b in enumerate(st.buckets) if b.name == nm)
            coll = st.buckets[i].collection
            if coll is not None:
                for o in list(coll.objects):
                    buckets.assign(scene, o, first)
            buckets.delete_bucket(scene, i)
    # every other row goes, with its copies
    for k_ in [a.key for a in alts if a.key != key0]:
        for i in reversed(row(k_)):
            buckets.delete_bucket(scene, i)
    for b in st.buckets:
        if b.alt:
            b.alt = ''
            b.group = group
    st.alternatives.clear()
    # numbered again in order ("Bucket 3" next to "Bucket 1" after the other rows went)
    taken = {b.name for b in st.buckets} | set(bpy.data.collections.keys())
    for i, b in enumerate(st.buckets):
        want = "Bucket %d" % (i + 1)
        if b.name.startswith("Bucket ") and b.name != want and want not in taken:
            taken.discard(b.name)
            b.name = want
            taken.add(b.name)
    n = len([b for b in st.buckets if b.group == group]) if buckets.several(st) else 1
    buckets.activate(scene, min(first, len(st.buckets) - 1) if len(st.buckets) else 0)
    buckets.rescope(scene)
    return n


class BUCKETBUILDER_OT_keep_layout(Operator):
    """Keep this layout: the parts move to where it has them, in as many buckets as it uses, and the
    other layouts are deleted with their copies"""
    bl_idname = "bucketbuilder.keep_layout"
    bl_label = "Keep This Layout"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        st = props.settings(context.scene)
        if LIVE['running']:
            cls.poll_message_set("Wait until the layouts are packed, or press Esc")
            return False
        return st is not None and len(st.alternatives) > 0

    def execute(self, context):
        st = props.settings(context.scene)
        if not 0 <= self.index < len(st.alternatives):
            return {'CANCELLED'}
        name = st.alternatives[self.index].name
        n = keep(context.scene, self.index)
        msg = "Kept %s: %d bucket%s" % (name, n, '' if n == 1 else 's')
        st.pack_last = msg
        st.last_message = msg
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class BUCKETBUILDER_OT_compare_stop(Operator):
    """Stop comparing: each layout keeps what it has placed so far"""
    bl_idname = "bucketbuilder.compare_stop"
    bl_label = "Stop"

    def execute(self, context):
        LIVE['stop'] = True
        return {'FINISHED'}


def draw(layout, st):
    """The Compare Layouts part of the Autopacking panel: the goals to compare, the button, and while
    layouts are on show, a row per layout with its numbers and Keep."""
    if LIVE['running']:
        box = layout.box()
        for x in LIVE['rows']:
            row = box.row()
            row.progress(factor=x['placed'] / max(x['total'], 1), type='BAR',
                         text="%s: %d of %d in %d bucket%s%s" % (x['name'], x['placed'], x['total'], x['buckets'],
                                                                '' if x['buckets'] == 1 else 's',
                                                                ", done" if x['done'] else ""))
        box.operator("bucketbuilder.compare_stop", icon='CANCEL')
        return
    if len(st.alternatives):
        box = layout.box()
        box.label(text="Layouts to Compare", icon='SPLIT_HORIZONTAL')
        for n, a in enumerate(st.alternatives):
            col = box.column(align=True)
            row = col.row(align=True)
            sw = row.row()
            sw.ui_units_x = 1.2
            sw.enabled = False
            sw.prop(a, "color", text="")
            row.label(text=a.name)
            row.operator("bucketbuilder.keep_layout", text="Keep", icon='CHECKMARK').index = n
            sub = col.column(align=True)
            sub.active = False
            left = a.total - a.placed
            sub.label(text="%d bucket%s, tallest %.0f mm, density %.1f %%%s" % (
                a.buckets, '' if a.buckets == 1 else 's', a.height, 100.0 * a.density,
                ", %d didn't fit" % left if left > 0 else ""))
            sub.label(text="Wall elephant skin %d, elephant skin %d, capillary %d" % (a.walls, a.pairs, a.up))
        return
    row = layout.row(align=True)
    row.operator("bucketbuilder.compare_layouts", icon='SPLIT_HORIZONTAL')
    header, body = layout.panel("bucketbuilder_compare_options", default_closed=True)
    header.label(text="Layouts to Compare")
    if body is not None:
        for k, name, _short, _t in multi.ALTERNATIVES:
            body.prop(st, "compare_" + k.lower())


CLASSES = (BUCKETBUILDER_OT_compare_layouts, BUCKETBUILDER_OT_keep_layout, BUCKETBUILDER_OT_compare_stop)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
