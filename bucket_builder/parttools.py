# SPDX-License-Identifier: GPL-3.0-or-later
"""Small part tools of the Manual Packing panel: lay parts out on a grid beside the bucket (#73, also after
an import), turn parts 90 degrees (#78), triangle counts and decimate presets (#74). Hide Unselected and
Show All (#76) are Blender's own operators, shown in the panel."""

import math

import bpy
import numpy as np
from bpy.props import EnumProperty, FloatProperty
from mathutils import Matrix

from . import props

GAP_MM = 10.0


def _parts(objs):
    from .arrange import is_helper
    return [o for o in objs if o.type == 'MESH' and not is_helper(o) and not o.bucket_builder_ignore]


def _box(o, k):
    mw = np.array(o.matrix_world, dtype=np.float64)
    P = np.array([mw @ np.array([*c, 1.0]) for c in o.bound_box])[:, :3] * k
    return P.min(0), P.max(0)


def grid_beside(scene, objs, avoid=()):
    """Put the parts on a grid on the floor beside the bucket (+X side), biggest first, GAP_MM apart, in
    rows after those of the parts in `avoid` that already sit there."""
    from .packing import mm_per_unit, volume_mm
    objs = list(objs)
    if not objs:
        return 0
    k = mm_per_unit(scene, objs)
    vlo, vhi = volume_mm(scene, k)
    boxes = {o.as_pointer(): _box(o, k) for o in objs}
    objs.sort(key=lambda o: -np.prod(boxes[o.as_pointer()][1] - boxes[o.as_pointer()][0]))
    cols = max(1, int(math.ceil(math.sqrt(len(objs)))))
    x0, y = vhi[0] + 30.0, vlo[1]
    for o in avoid:
        lo, hi = _box(o, k)
        if hi[0] > vhi[0]:
            y = max(y, hi[1] + GAP_MM)
    for r in range(0, len(objs), cols):
        row = objs[r:r + cols]
        x, depth = x0, 0.0
        for o in row:
            lo, hi = boxes[o.as_pointer()]
            mw = o.matrix_world.copy()
            shift = np.array([x - lo[0], y - lo[1], vlo[2] - lo[2]]) / k
            mw.translation = mw.translation + type(mw.translation)(shift)
            o.matrix_world = mw
            x += (hi[0] - lo[0]) + GAP_MM
            depth = max(depth, hi[1] - lo[1])
        y += depth + GAP_MM
    return len(objs)


def outside_volume(context):
    """The parts whose middle is not inside the build volume."""
    from .packing import mm_per_unit, volume_mm
    objs = _parts(context.scene.objects)
    k = mm_per_unit(context.scene, objs)
    vlo, vhi = volume_mm(context.scene, k)
    out = []
    for o in objs:
        lo, hi = _box(o, k)
        c = (lo + hi) * 0.5
        if not (np.all(c > vlo) and np.all(c < vhi)):
            out.append(o)
    return out


class BUCKETBUILDER_OT_grid_beside(bpy.types.Operator):
    """Lay the selected parts (none selected: every part outside the bucket) on a grid beside the bucket,
    biggest first, so each can be seen and picked"""
    bl_idname = "bucketbuilder.grid_beside"
    bl_label = "Lay Out Beside Bucket"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sel = _parts(context.selected_objects)
        objs = sel or outside_volume(context)
        mine = {o.as_pointer() for o in objs}
        n = grid_beside(context.scene, objs, [o for o in outside_volume(context) if o.as_pointer() not in mine])
        self.report({'INFO'}, "Laid out %d parts" % n)
        return {'FINISHED'}


class BUCKETBUILDER_OT_turn_90(bpy.types.Operator):
    """Turn the selected parts 90 degrees about a world axis, each about its own middle"""
    bl_idname = "bucketbuilder.turn_90"
    bl_label = "Turn 90°"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(items=(('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")), default='Z')
    angle: FloatProperty(default=90.0)

    @classmethod
    def description(cls, context, props_):
        return "Turn the selected parts %+.0f° about %s, each about its own middle" % (props_.angle, props_.axis)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(_parts(context.selected_objects))

    def execute(self, context):
        R = Matrix.Rotation(math.radians(self.angle), 4, self.axis)
        for o in _parts(context.selected_objects):
            lo, hi = _box(o, 1.0)
            c = Matrix.Translation(((lo + hi) * 0.5).tolist())
            o.matrix_world = c @ R @ c.inverted() @ o.matrix_world
        return {'FINISHED'}


def _tris_text(n):
    return "%.1f M" % (n / 1e6) if n >= 1e6 else "%d k" % round(n / 1e3)


def triangles(me):
    """Triangles of a mesh, from its counts (no triangulation)."""
    return len(me.loops) - 2 * len(me.polygons)


def heavy_parts(context):
    """([(object, triangles)] over the part limit, heaviest first; the build's triangles)."""
    p = props.prefs(context)
    limit = (p.warn_part_tris_m if p else 1.0) * 1e6
    total, heavy = 0, []
    for o in _parts(context.scene.objects):
        n = triangles(o.data)
        total += n
        if n > limit:
            heavy.append((o, n))
    heavy.sort(key=lambda t: -t[1])
    return heavy, total


class BUCKETBUILDER_OT_decimate(bpy.types.Operator):
    """Add a Decimate modifier to the selected parts and every copy of their meshes (none selected: every
    part over the triangle limit). It is a modifier: change or remove it any time, or apply it"""
    bl_idname = "bucketbuilder.decimate"
    bl_label = "Decimate"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Preset", items=(
        ('500K', "To 500 k Triangles", "Collapse edges until about 500,000 triangles are left"),
        ('200K', "To 200 k Triangles", "Collapse edges until about 200,000 triangles are left"),
        ('PLANAR', "Planar", "Merge flat areas only (within 1 degree): the shape does not change")),
        default='500K')

    def execute(self, context):
        objs = _parts(context.selected_objects) or [o for o, _n in heavy_parts(context)[0]]
        meshes = {o.data for o in objs}
        done = 0
        for o in _parts(context.scene.objects):
            if o.data not in meshes:
                continue
            m = o.modifiers.get("BB Decimate") or o.modifiers.new("BB Decimate", 'DECIMATE')
            if self.preset == 'PLANAR':
                m.decimate_type = 'DISSOLVE'
                m.angle_limit = math.radians(1.0)
            else:
                m.decimate_type = 'COLLAPSE'
                target = 500_000 if self.preset == '500K' else 200_000
                m.ratio = min(1.0, target / max(triangles(o.data), 1))
            done += 1
        self.report({'INFO'}, "Decimate added to %d parts" % done)
        return {'FINISHED'}


_KNOWN = {}
ANY_NEW = False          # (tests: operators run from Python are not in the operator history)


def seed(scene):
    """The parts there are now: only parts that arrive after this are laid out."""
    _KNOWN[scene.name] = {o.as_pointer() for o in scene.objects}


def _after_import():
    """After an import with Lay Out Imported Parts on: the new parts go on the grid."""
    scene = bpy.context.scene
    st = props.settings(scene)
    known = _KNOWN.get(scene.name)
    now = {o.as_pointer() for o in scene.objects}
    _KNOWN[scene.name] = now
    if known is None or not getattr(st, 'grid_new_parts', False):
        return None
    new = [o for o in scene.objects if o.as_pointer() not in known]
    ops = bpy.context.window_manager.operators
    last = ops[-1].bl_idname if len(ops) else ''
    if new and ('IMPORT' in last.upper() or ANY_NEW):
        mine = {o.as_pointer() for o in new}
        grid_beside(scene, _parts(new), [o for o in _parts(scene.objects) if o.as_pointer() not in mine])
        bpy.ops.ed.undo_push(message="Lay Out Imported Parts")
    return None


@bpy.app.handlers.persistent
def _on_update(scene, depsgraph):
    if not getattr(props.settings(scene), 'grid_new_parts', False):
        _KNOWN.pop(scene.name, None)            # (off: nothing to watch; turned on, the scene as it is counts)
        return
    if not bpy.app.timers.is_registered(_after_import):
        bpy.app.timers.register(_after_import, first_interval=0.3)


def draw(layout, context):
    """The part tools' rows in the Manual Packing panel."""
    st = props.settings(context.scene)
    col = layout.column(align=True)
    col.label(text="Turn 90°")
    row = col.row(align=True)
    for ax in 'XYZ':
        for sign in (1, -1):
            op = row.operator("bucketbuilder.turn_90", text=("+" if sign > 0 else "−") + ax)
            op.axis, op.angle = ax, 90.0 * sign
    col = layout.column(align=True)
    col.label(text="Layout and Visibility")
    col.operator("bucketbuilder.grid_beside", icon='MESH_GRID')
    col.prop(st, "grid_new_parts")
    row = col.row(align=True)
    row.operator("object.hide_view_set", text="Hide Unselected", icon='HIDE_ON').unselected = True
    row.operator("object.hide_view_clear", text="Show All", icon='HIDE_OFF').select = False
    heavy, total = heavy_parts(context)
    p = props.prefs(context)
    over = total > (p.warn_scene_tris_m if p else 10.0) * 1e6
    if heavy or over:
        box = layout.box()
        box.alert = True
        if over:
            box.label(text="Build: %s triangles" % _tris_text(total), icon='ERROR')
        for o, n in heavy[:3]:
            box.label(text="%s: %s triangles" % (o.name, _tris_text(n)), icon='MESH_DATA')
        if len(heavy) > 3:
            box.label(text="and %d more parts" % (len(heavy) - 3), icon='BLANK1')
        box.alert = False
        box.operator_menu_enum("bucketbuilder.decimate", "preset", text="Decimate...", icon='MOD_DECIM')


CLASSES = (BUCKETBUILDER_OT_grid_beside, BUCKETBUILDER_OT_turn_90, BUCKETBUILDER_OT_decimate)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.app.handlers.depsgraph_update_post.append(_on_update)


def unregister():
    if _on_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_update)
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
