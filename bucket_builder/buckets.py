# SPDX-License-Identifier: GPL-3.0-or-later
"""Several buckets in one file (docs/DECISIONS.md, "Several buckets in one file").

A bucket is a collection, laid out beside the others so their volumes never overlap. The first bucket
has no collection of its own: it holds every part that is in no other bucket's collection, so a file
made with one bucket keeps working as it is, and nothing is moved when a second bucket is added.

One bucket is active at a time. The scene's own settings (printer, volume size, origin, offset) are
always the active bucket's, so the check, the report, the packer and export, which read those settings,
act on the active bucket without knowing about the others; the other buckets keep theirs in
`Settings.buckets`. Making another bucket active swaps them (`activate`). Clicking a part of another
bucket makes that bucket active (`follow_active`, through Blender's message bus).

A file with one bucket has an empty list: nothing changes for it until New Bucket or Duplicate Bucket is
pressed, and deleting buckets down to the first empties the list again.
"""

import bpy
import numpy as np
from bpy.props import BoolProperty
from bpy.types import Operator, UIList

from . import monitor, props

FIELDS = ('printer', 'printer_last', 'volume_size', 'volume_align', 'volume_offset', 'layer_mm')
GAP_MIN_MM = 50.0        # between two buckets side by side (a quarter of the width, at least this)

# Outline colors of buckets packed together (one job's overflow, one alternative of Compare Layouts),
# in the space of the overlay's colors (COLOR_GAMMA). Away from the problem colors (red, orange,
# magenta) and from the default volume blue.
PALETTE = ((0.30, 0.90, 0.45), (1.00, 0.82, 0.20), (0.72, 0.56, 1.00), (0.20, 0.88, 0.85), (0.75, 1.00, 0.30))


def group_color(group):
    """The outline color of a group of buckets (RGBA), or None for no group."""
    if not group:
        return None
    return PALETTE[(group - 1) % len(PALETTE)] + (1.0,)


def color_of(bucket):
    return group_color(getattr(bucket, 'group', 0))


def next_group(st):
    """A group number no bucket or layout on show uses yet."""
    used = {b.group for b in st.buckets} | {a.group for a in getattr(st, 'alternatives', ())}
    g = 1
    while g in used:
        g += 1
    return g


def several(st):
    """True if the scene holds more than one bucket."""
    return st is not None and len(st.buckets) > 1


def active_name(st):
    if not several(st):
        return ""
    i = min(st.bucket_live, len(st.buckets) - 1)
    return st.buckets[i].name


# ---------------------------------------------------------------------------
# geometry, in millimeters
# ---------------------------------------------------------------------------

def _lo_of(size, align, offset):
    size, off = np.asarray(size, float), np.asarray(offset, float)
    if align == 'CORNER':
        return off
    if align == 'CENTER_XY':
        return off - np.array([0.5 * size[0], 0.5 * size[1], 0.0])
    return off - 0.5 * size


def _fields(st, i):
    """The printer and volume of bucket i: the scene's settings for the active one."""
    src = st if i == st.bucket_live else st.buckets[i]
    return {f: (tuple(getattr(src, f)) if f in ('volume_size', 'volume_offset') else getattr(src, f))
            for f in FIELDS}


def box_mm(st, i):
    """(lo, hi) of bucket i's build volume in millimeters."""
    f = _fields(st, i)
    lo = _lo_of(f['volume_size'], f['volume_align'], f['volume_offset'])
    return lo, lo + np.asarray(f['volume_size'], float)


def export_shift_mm(st):
    """How far the active bucket sits from the first bucket's place (mm): taken off the parts'
    coordinates at export, so every bucket's file reads as if its parts sat in the first bucket's
    volume. Zero for the first bucket and for a file with one bucket."""
    if not several(st) or st.bucket_live == 0:
        return np.zeros(3)
    return box_mm(st, st.bucket_live)[0] - box_mm(st, 0)[0]


# ---------------------------------------------------------------------------
# which parts belong to which bucket
# ---------------------------------------------------------------------------

def _uid(obj):
    return monitor._uid(obj)


def scope(scene):
    """What the active bucket holds, for the monitor's pass over the scene: None (a file with one
    bucket: every part), ('in', uids) or ('out', uids of the parts that are in other buckets)."""
    st = props.settings(scene)
    if not several(st):
        return None
    live = min(st.bucket_live, len(st.buckets) - 1)
    coll = st.buckets[live].collection
    if live > 0 and coll is not None:
        return ('in', {_uid(o) for o in coll.all_objects})
    out = set()
    for i, b in enumerate(st.buckets):
        if i != live and b.collection is not None:
            out.update(_uid(o) for o in b.collection.all_objects)
    return ('out', out)


def in_scope(sc, obj):
    if sc is None:
        return True
    kind, uids = sc
    return (_uid(obj) in uids) == (kind == 'in')


def bucket_of(scene, obj):
    """The index of the bucket obj belongs to, or None in a file with one bucket."""
    st = props.settings(scene)
    if not several(st):
        return None
    for i, b in enumerate(st.buckets):
        if i > 0 and b.collection is not None and b.collection.all_objects.get(obj.name) == obj:
            return i
    return 0


def members(scene, objects):
    """The objects of `objects` that belong to the active bucket."""
    sc = scope(scene)
    return [o for o in objects if in_scope(sc, o)]


# ---------------------------------------------------------------------------
# switching
# ---------------------------------------------------------------------------

def _store(st, i):
    b = st.buckets[i]
    for f in FIELDS:
        setattr(b, f, getattr(st, f))


def _load(st, i):
    b = st.buckets[i]
    st.lock_printer_name = True               # (the size must not turn the printer into "Custom")
    try:
        st.printer_last = b.printer_last
        st.printer = b.printer
        st.volume_align = b.volume_align or 'CORNER'
        st.volume_offset = tuple(b.volume_offset)
        st.volume_size = tuple(b.volume_size)
    finally:
        st.lock_printer_name = False


def activate(scene, i):
    """Make bucket i the active one: the scene's settings become its printer and volume, and the
    check, report and packer move to its parts."""
    st = props.settings(scene)
    if st is None or not several(st):
        return
    i = max(0, min(i, len(st.buckets) - 1))
    if st.bucket_index != i:
        st['bucket_index'] = i                 # (no update: that is a pick in the list, `pick`)
    if is_hidden(st.buckets[i]):
        set_hidden(st.buckets[i], False)       # the active bucket is always shown (DECISIONS)
    if i == st.bucket_live:
        return
    if 0 <= st.bucket_live < len(st.buckets):
        _store(st, st.bucket_live)
    st.bucket_live = i                         # (first: the update callbacks below see the new bucket)
    _load(st, i)
    # what belongs to the bucket that was checked, not to this one
    st.problem_key = ""
    st.problem_index = -1
    rescope(scene)


def pick(context, scene, i):
    """Bucket i was chosen in the list: it is shown if it was hidden, made active, and the viewport
    frames its volume, as View Build Volume does. The selection is left as it is."""
    st = props.settings(scene)
    if st is None or not several(st):
        return
    activate(scene, max(0, min(i, len(st.buckets) - 1)))
    frame(context, scene)


def frame(context, scene):
    """Point the viewport at the active bucket's volume."""
    from .ops import frame as _frame
    try:
        lo, hi = box_mm(props.settings(scene), props.settings(scene).bucket_live)
        mon = monitor.get(scene)
        k = 1.0 / (mon.mm_per_unit if mon is not None else 1.0)
        lo, hi = lo * k, hi * k
        _frame(context, 0.5 * (lo + hi), 0.5 * float(np.linalg.norm(hi - lo)) * 0.6)
    except Exception as ex:                             # noqa: BLE001  (no viewport: a script)
        print("Bucket Builder: frame bucket:", ex)


# ---------------------------------------------------------------------------
# hiding a bucket (the eye in the list)
# ---------------------------------------------------------------------------
# A bucket is hidden as the Outliner's eye hides a collection (LayerCollection.hide_viewport): its
# parts are not drawn, which is what costs in a viewport full of large parts, and it is instant to
# undo. Excluding the collection would also stop Blender evaluating them, but bringing them back
# re-evaluates every part and it takes them out of the view layer (docs/DECISIONS.md). The first
# bucket has no collection, so its parts are hidden one by one (H).

def _layer_collection(coll, view_layer=None):
    try:
        view_layer = view_layer or bpy.context.view_layer
    except Exception:                                   # noqa: BLE001
        return None
    if view_layer is None or coll is None:
        return None
    todo = [view_layer.layer_collection]
    while todo:
        lc = todo.pop()
        if lc.collection == coll:
            return lc
        todo.extend(lc.children)
    return None


def _first_members(scene, view_layer):
    out = set()
    st = props.settings(scene)
    for b in list(st.buckets)[1:]:
        if b.collection is not None:
            out.update(_uid(o) for o in b.collection.all_objects)
    return [o for o in view_layer.objects if o.type == 'MESH' and _uid(o) not in out]


def is_hidden(bucket):
    if bucket.collection is not None:
        lc = _layer_collection(bucket.collection)
        return bool(lc is not None and lc.hide_viewport)
    return bool(bucket.hide_first)


def set_hidden(bucket, value):
    value = bool(value)
    scene = bucket.id_data
    st = props.settings(scene)
    if value and several(st) and st.buckets[min(st.bucket_live, len(st.buckets) - 1)] == bucket:
        return                                  # (the active bucket is always shown)
    try:
        view_layer = bpy.context.view_layer
    except Exception:                                   # noqa: BLE001
        return
    if bucket.collection is not None:
        lc = _layer_collection(bucket.collection, view_layer)
        if lc is not None:
            lc.hide_viewport = value
    else:
        bucket.hide_first = value
        from .arrange import is_helper
        for o in _first_members(scene, view_layer):
            if not is_helper(o):
                try:
                    o.hide_set(value, view_layer=view_layer)
                except RuntimeError:
                    pass
    monitor.tag_redraw_all()


def rescope(scene):
    mon = monitor.get(scene)
    if mon is not None:
        mon.need_resync = True
        mon.need_scan = True
        mon.params_dirty = True
        mon.report.invalidate()
    monitor.on_settings_changed(scene)
    monitor.tag_redraw_all()


def follow_active(scene=None, view_layer=None):
    """The active object is a part of another bucket: make that bucket the active one."""
    try:
        scene = scene or bpy.context.scene
        view_layer = view_layer or bpy.context.view_layer
    except Exception:                                   # noqa: BLE001
        return
    st = props.settings(scene)
    if not several(st):
        return
    obj = view_layer.objects.active if view_layer is not None else None
    if obj is None or obj.type != 'MESH':
        return
    i = bucket_of(scene, obj)
    if i is not None and i != st.bucket_live:
        activate(scene, i)


def follow_selection(scene=None, view_layer=None):
    """The selection decides the active bucket when the active object doesn't: when the active
    object isn't among the selected parts (a box selection keeps the old active object) and every
    selected part is in one bucket, that bucket becomes the active one (the owner, 2026-12-07:
    box-selected parts of bucket 2 could only snap to bucket 1). DECISIONS "Several buckets"."""
    try:
        scene = scene or bpy.context.scene
        view_layer = view_layer or bpy.context.view_layer
    except Exception:                                   # noqa: BLE001
        return
    st = props.settings(scene)
    if not several(st) or view_layer is None:
        return
    from .arrange import is_helper
    sel = [o for o in view_layer.objects.selected if o.type == 'MESH' and not is_helper(o)]
    if not sel:
        return
    act = view_layer.objects.active
    if act is not None and act in sel:
        return follow_active(scene, view_layer)
    found = {bucket_of(scene, o) for o in sel}
    if len(found) == 1:
        i = found.pop()
        if i is not None and i != st.bucket_live:
            activate(scene, i)


_seen_selection = [None]


def _selection_key(view_layer):
    try:
        return hash(tuple(sorted(o.session_uid for o in view_layer.objects.selected)))
    except Exception:                                   # noqa: BLE001
        return None


def _follow_later():
    try:
        follow_selection()
    except Exception as ex:                             # noqa: BLE001
        print("Bucket Builder: bucket switch:", ex)
    return None


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    """A selection change (a box, a click on empty space, Select All): let the active bucket follow,
    from a timer, never from inside the handler."""
    try:
        if not several(props.settings(scene)):
            return
        key = _selection_key(depsgraph.view_layer)
    except Exception:                                   # noqa: BLE001
        return
    if key != _seen_selection[0]:
        _seen_selection[0] = key
        if not bpy.app.timers.is_registered(_follow_later):
            bpy.app.timers.register(_follow_later, first_interval=0.05)


def renamed(bucket):
    """A bucket's name is its collection's."""
    c = bucket.collection
    if c is not None and bucket.name and c.name != bucket.name:
        c.name = bucket.name
        if c.name != bucket.name:
            bucket.name = c.name                # (Blender made it unique)


def tidy(scene):
    """Buckets whose collection the user deleted are dropped (a timer job). True if any was."""
    st = props.settings(scene)
    if st is None or not len(st.buckets):
        return False
    gone = [i for i, b in enumerate(st.buckets) if i > 0 and b.collection is None]
    if not gone:
        return False
    if st.bucket_live in gone:
        activate(scene, 0)                     # (the first bucket's settings back in the scene)
    for i in reversed(gone):
        _remove_entry(st, i)
    rescope(scene)
    return True


def _remove_entry(st, i):
    """Take bucket i off the list (not the active one), keeping the active bucket active."""
    if i == st.bucket_live:
        return
    st.buckets.remove(i)
    if st.bucket_live > i:
        st.bucket_live -= 1
    if len(st.buckets) <= 1:
        st.buckets.clear()                     # one bucket: a file as before
        st.bucket_live = 0
    st['bucket_index'] = st.bucket_live        # (no switch: it is already the active one)


# ---------------------------------------------------------------------------
# making buckets
# ---------------------------------------------------------------------------

def _start(st):
    """A file with one bucket gets its list: the first bucket, holding every part there is."""
    if len(st.buckets):
        return
    b = st.buckets.add()
    b.name = "Bucket 1"
    st.bucket_live = 0
    st['bucket_index'] = 0
    _store(st, 0)


def _unique_name(st):
    taken = {b.name for b in st.buckets} | set(bpy.data.collections.keys())
    n = len(st.buckets) + 1
    while "Bucket %d" % n in taken:
        n += 1
    return "Bucket %d" % n


def gap_mm(size):
    """The gap between two buckets of this size side by side."""
    return max(GAP_MIN_MM, round(0.25 * float(size[0]) / 10.0) * 10.0)


def new_bucket(scene, like=None, row_y=None, name=None):
    """Add a bucket with the printer of bucket `like` (the active one by default), to the right of
    the rightmost bucket, and its collection. Returns its index (not made active). With `row_y` (mm),
    the bucket goes into the row of buckets whose volume starts at that y: right of the rightmost
    of them, or above the first bucket if the row is empty (Compare Layouts' rows)."""
    st = props.settings(scene)
    _start(st)
    like = st.bucket_live if like is None else like
    f = _fields(st, like)
    size = np.asarray(f['volume_size'], float)
    first = box_mm(st, 0)[0]
    gap = gap_mm(size)
    if row_y is None:
        right = max(float(box_mm(st, i)[1][0]) for i in range(len(st.buckets)))
        lo = np.array([right + gap, first[1], first[2]])
    else:
        row = [box_mm(st, i) for i in range(len(st.buckets)) if abs(float(box_mm(st, i)[0][1]) - row_y) < 1e-3]
        x = max(float(hi[0]) for _lo, hi in row) + gap if row else float(box_mm(st, like)[0][0])
        lo = np.array([x, float(row_y), first[2]])
    off = lo - _lo_of(size, f['volume_align'], (0.0, 0.0, 0.0))
    name = name or _unique_name(st)
    coll = bpy.data.collections.new(name)
    scene.collection.children.link(coll)
    b = st.buckets.add()
    b.collection = coll
    b.name = coll.name
    b.printer, b.printer_last = f['printer'], f['printer_last']
    b.volume_size = tuple(size)
    b.volume_align = f['volume_align']
    b.volume_offset = tuple(float(v) for v in off)
    return len(st.buckets) - 1


def assign(scene, obj, i, home=None):
    """Make obj a part of bucket i, as Move to Collection does: into its collection and out of
    every other bucket's. The first bucket has no collection: obj leaves the other buckets' and goes
    back to `home` (its collections from before, if given) or the scene's collection when it is in
    no other collection."""
    st = props.settings(scene)
    if not several(st):
        return
    target = st.buckets[i].collection if i > 0 else None
    bucket_colls = {b.collection for b in st.buckets if b.collection is not None}
    for c in list(obj.users_collection):
        if c != target and (target is not None or c in bucket_colls):
            c.objects.unlink(obj)
    if target is not None:
        if target.objects.get(obj.name) != obj:
            target.objects.link(obj)
        return
    if not obj.users_collection:
        for c in (home or ()):
            if c is not None and c not in bucket_colls and c.objects.get(obj.name) != obj:
                try:
                    c.objects.link(obj)
                except RuntimeError:
                    pass
        if not obj.users_collection:
            scene.collection.objects.link(obj)


def duplicate_parts(scene, src, dst, view_layer):
    """Copy the parts of bucket src into bucket dst's collection, at the same place in its volume.
    Meshes are shared or copied as Blender's own Duplicate does (Preferences > Editing >
    Duplicate Data > Mesh)."""
    st = props.settings(scene)
    from .arrange import is_helper
    delta = box_mm(st, dst)[0] - box_mm(st, src)[0]
    mon = monitor.get(scene)
    k = 1.0 / (mon.mm_per_unit if mon is not None else 1.0)
    shift = delta * k
    keep = st.bucket_live
    st.bucket_live = src                       # (scope() reads the live bucket; nothing else is touched)
    try:
        sc = scope(scene)
    finally:
        st.bucket_live = keep
    objs = [o for o in view_layer.objects
            if o.type == 'MESH' and not is_helper(o) and in_scope(sc, o)]
    copy_mesh = bool(getattr(bpy.context.preferences.edit, 'use_duplicate_mesh', True))
    coll = st.buckets[dst].collection
    made = {}
    for o in objs:
        c = o.copy()
        if copy_mesh and o.data is not None:
            c.data = o.data.copy()
        coll.objects.link(c)
        made[o] = c
    for o, c in made.items():
        if o.parent in made:
            c.parent = made[o.parent]          # (follows its copied parent)
        else:
            mw = o.matrix_world.copy()
            mw.translation = mw.translation + type(mw.translation)([float(v) for v in shift])
            c.matrix_world = mw
    return list(made.values())


def delete_bucket(scene, i):
    """Delete bucket i (not the first) with its collection and the parts that are only in it, as the
    Outliner's Delete Hierarchy does. Another bucket becomes active first if it was the active one."""
    st = props.settings(scene)
    b = st.buckets[i]
    if i == st.bucket_live:
        activate(scene, i - 1)
    coll = b.collection
    if coll is not None:
        tree = [coll] + list(coll.children_recursive)
        inside = set(c.name for c in tree)
        for o in list(coll.all_objects):
            if all(c.name in inside for c in o.users_collection):
                bpy.data.objects.remove(o, do_unlink=True)
        for c in reversed(tree):
            bpy.data.collections.remove(c)
    _remove_entry(st, i)
    rescope(scene)


# ---------------------------------------------------------------------------
# interface
# ---------------------------------------------------------------------------

class BUCKETBUILDER_UL_buckets(UIList):
    """The buckets of the file; the highlighted one is checked, packed and exported"""

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0,
                  flt_flag=0):
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False,
                 icon='OUTLINER_COLLECTION' if item.collection is not None else 'SCENE_DATA')
        st = data
        printer = props.current_printer_name(st) if index == st.bucket_live else (item.printer or "Custom")
        sub = row.row()
        sub.alignment = 'RIGHT'
        sub.label(text=printer)
        eye = row.row()
        eye.enabled = index != st.bucket_live           # (the active bucket is always shown)
        eye.prop(item, "hide", text="", emboss=False, icon='HIDE_ON' if is_hidden(item) else 'HIDE_OFF')

    def filter_items(self, context, data, propname):
        return [self.bitflag_filter_item] * len(getattr(data, propname)), []


def draw_list(layout, context):
    """The list of buckets with its buttons, at the top of the Bucket Builder panel. A file with one
    bucket shows just the two buttons that make a second."""
    st = props.settings(context.scene)
    if not several(st):
        row = layout.row(align=True)
        row.operator("bucketbuilder.bucket_add", text="New Bucket", icon='ADD')
        row.operator("bucketbuilder.bucket_duplicate", text="Duplicate", icon='DUPLICATE')
        return
    row = layout.row()
    row.template_list("BUCKETBUILDER_UL_buckets", "", st, "buckets", st, "bucket_index",
                      rows=3, maxrows=6)
    col = row.column(align=True)
    col.operator("bucketbuilder.bucket_add", text="", icon='ADD')
    col.operator("bucketbuilder.bucket_remove", text="", icon='REMOVE')
    col.separator()
    col.operator("bucketbuilder.bucket_duplicate", text="", icon='DUPLICATE')


def draw_active(layout, st):
    """One line naming the active bucket, in panels away from the list (packing, export)."""
    if several(st):
        layout.label(text=active_name(st), icon='OUTLINER_COLLECTION')


class BUCKETBUILDER_OT_bucket_add(Operator):
    """Add an empty bucket beside the others, with the active bucket's printer, and make it the
    active one"""
    bl_idname = "bucketbuilder.bucket_add"
    bl_label = "New Bucket"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        i = new_bucket(scene)
        activate(scene, i)
        self.report({'INFO'}, "%s added" % props.settings(scene).buckets[i].name)
        return {'FINISHED'}


class BUCKETBUILDER_OT_bucket_duplicate(Operator):
    """Copy the active bucket, its parts in their places, into a new bucket beside the others, and
    make it the active one"""
    bl_idname = "bucketbuilder.bucket_duplicate"
    bl_label = "Duplicate Bucket"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        st = props.settings(scene)
        src = st.bucket_live if several(st) else 0
        i = new_bucket(scene, like=src)
        made = duplicate_parts(scene, src, i, context.view_layer)
        activate(scene, i)
        self.report({'INFO'}, "%s: %d part%s copied" % (st.buckets[i].name, len(made), '' if len(made) == 1 else 's'))
        return {'FINISHED'}


class BUCKETBUILDER_OT_bucket_remove(Operator):
    """Delete the selected bucket with its collection and the parts in it. (The first bucket holds
    the parts that are in no bucket's collection and cannot be deleted)"""
    bl_idname = "bucketbuilder.bucket_remove"
    bl_label = "Delete Bucket"
    bl_options = {'REGISTER', 'UNDO'}

    confirm: BoolProperty(default=True, options={'SKIP_SAVE', 'HIDDEN'})

    @classmethod
    def poll(cls, context):
        st = props.settings(context.scene)
        if not several(st):
            return False
        if st.bucket_index == 0:
            cls.poll_message_set("The first bucket holds every part that is in no bucket's collection")
            return False
        return True

    def invoke(self, context, event):
        st = props.settings(context.scene)
        b = st.buckets[st.bucket_index]
        n = len([o for o in b.collection.all_objects]) if b.collection is not None else 0
        return context.window_manager.invoke_confirm(
            self, event, title="Delete %s?" % b.name,
            message="Its collection and %d object%s go with it" % (n, '' if n == 1 else 's'),
            confirm_text="Delete", icon='WARNING')

    def execute(self, context):
        scene = context.scene
        st = props.settings(scene)
        name = st.buckets[st.bucket_index].name
        delete_bucket(scene, st.bucket_index)
        self.report({'INFO'}, "%s deleted" % name)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# clicking a part makes its bucket active
# ---------------------------------------------------------------------------

_OWNER = object()


def _on_active_changed(*_args):
    try:
        follow_active()
    except Exception as ex:                             # noqa: BLE001  (never raise into Blender)
        print("Bucket Builder: bucket switch:", ex)


def subscribe():
    bpy.msgbus.clear_by_owner(_OWNER)
    bpy.msgbus.subscribe_rna(key=(bpy.types.LayerObjects, "active"), owner=_OWNER, args=(),
                             notify=_on_active_changed, options={'PERSISTENT'})


@bpy.app.handlers.persistent
def _on_load_post(*_args):
    subscribe()


CLASSES = (BUCKETBUILDER_UL_buckets, BUCKETBUILDER_OT_bucket_add, BUCKETBUILDER_OT_bucket_duplicate,
           BUCKETBUILDER_OT_bucket_remove)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    subscribe()
    bpy.app.handlers.load_post.append(_on_load_post)
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)


def unregister():
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    if bpy.app.timers.is_registered(_follow_later):
        bpy.app.timers.unregister(_follow_later)
    bpy.msgbus.clear_by_owner(_OWNER)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
