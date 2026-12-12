# SPDX-License-Identifier: GPL-3.0-or-later
"""Journey: the part tools of Manual Packing (#73 #74 #76 #78) and the orange mesh-defect tint (#75).
Parts made on top of each other are laid out beside the bucket; an STL import with Lay Out Imported Parts
on lands on the grid; Turn 90; Hide Unselected / Show All; a heavy part is warned about and decimated; a
part with a hole is named with its severity."""

import os
import sys
import tempfile

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journey import STATE, area, bb, check, clear_scene, log, override, run, scene, shot, undo_push, view  # noqa: E402


def boxes():
    out = {}
    for o in scene().objects:
        if o.type == 'MESH' and not bb.arrange.is_helper(o):
            P = np.array([o.matrix_world @ __import__('mathutils').Vector(c) for c in o.bound_box])
            out[o.name] = (P.min(0), P.max(0))
    return out


def step_setup():
    clear_scene()
    with override():
        for i in range(4):
            bpy.ops.mesh.primitive_cube_add(size=40.0, location=(0, 0, 20))
        bpy.ops.mesh.primitive_uv_sphere_add(radius=30.0, segments=128, ring_count=96, location=(0, 0, 30))
    bpy.context.active_object.name = 'heavy'
    st = scene().bucket_builder
    st.monitor_volume = True
    st.detect_collisions = True
    st.check_mesh = True
    view((500, 200, 100), 1600)
    undo_push('parts made')
    return 1.0


def step_tab():
    for r in area().regions:
        if r.type == 'UI':
            r.active_panel_category = 'Bucket Packer'
    return 1.0


def step_grid():
    with override():
        bpy.ops.object.select_all(action='DESELECT')
        r = bpy.ops.bucketbuilder.grid_beside()
    check(r == {'FINISHED'}, 'Lay Out Beside Bucket runs', r)
    b = list(boxes().values())
    lo, hi = np.array(scene().bucket_builder.volume_size) * 0, np.array(scene().bucket_builder.volume_size)
    apart = all(np.any(b[i][1] <= b[j][0] + 1e-3) or np.any(b[j][1] <= b[i][0] + 1e-3)
                for i in range(len(b)) for j in range(i + 1, len(b)))
    check(apart, 'laid-out parts do not overlap')
    return 0.5


def step_import():
    path = os.path.join(tempfile.mkdtemp(), 'part-001.stl')
    with override():
        bpy.ops.object.select_all(action='DESELECT')
        bpy.data.objects['Cube'].select_set(True)
        bpy.ops.wm.stl_export(filepath=path, export_selected_objects=True)
    scene().bucket_builder.grid_new_parts = True
    bb.parttools.ANY_NEW = True
    STATE['path'] = path
    return 1.0


def step_import2():
    with override():
        bpy.ops.wm.stl_import(filepath=STATE['path'])
    return 1.5


def step_import_check():
    o = bpy.data.objects.get('part-001')
    ops = bpy.context.window_manager.operators
    log('last operator:', ops[-1].bl_idname if len(ops) else None)
    check(o is not None, 'imported part exists')
    if o is not None:
        b = boxes()
        mine = b.pop('part-001')
        clear = all(np.any(mine[1] <= v[0] + 1e-3) or np.any(v[1] <= mine[0] + 1e-3) for v in b.values())
        check(clear, 'the imported part landed on the grid, clear of the others', mine)
    scene().bucket_builder.grid_new_parts = False
    return 0.5


def step_turn_hide():
    o = bpy.data.objects['Cube']
    with override():
        bpy.ops.object.select_all(action='DESELECT')
        o.select_set(True)
        bpy.context.view_layer.objects.active = o
        bpy.ops.bucketbuilder.turn_90(axis='Z', angle=90.0)
    check(abs(o.rotation_euler.z - 1.5708) < 1e-3, 'Turn 90 about Z', tuple(o.rotation_euler))
    with override():
        bpy.ops.object.hide_view_set(unselected=True)
    hidden = sum(not x.visible_get() for x in scene().objects if x.type == 'MESH')
    check(hidden >= 5, 'Hide Unselected hides the others', hidden)
    with override():
        bpy.ops.object.hide_view_clear(select=False)
    check(all(x.visible_get() for x in scene().objects if x.type == 'MESH'), 'Show All')
    return 0.5


def step_heavy():
    p = bb.props.prefs(bpy.context)
    p.warn_part_tris_m = 0.01
    heavy, total = bb.parttools.heavy_parts(bpy.context)
    check([o.name for o, _n in heavy] == ['heavy'], 'the heavy part is warned about', [(o.name, n) for o, n in heavy])
    shot('panel')
    with override():
        bpy.ops.object.select_all(action='DESELECT')
        bpy.ops.bucketbuilder.decimate(preset='PLANAR')
    check(bpy.data.objects['heavy'].modifiers.get('BB Decimate') is not None, 'Decimate modifier added')
    return 0.5


def step_hole():
    o = bpy.data.objects['Cube.001']
    me = o.data.copy()
    o.data = me
    o.location = (150.0, 140.0, 30.0)               # (inside: parts staged beside the bucket aren't checked)
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[0]], context='FACES_ONLY')
    bm.to_mesh(me)
    bm.free()
    me.update()
    return 3.0


def step_hole_check():
    mon = bb.monitor.get(scene())
    rows = [p['mesh'] for p in mon.problems() if p['kind'] == 'MESH'] if mon else []
    log('mesh rows:', rows)
    check(any(r.startswith('Likely fine: 4 open edges') for r in rows), 'an open part named with its severity', rows)
    shot('mesh_tint')
    return 0.5


run([step_setup, step_tab, step_grid, step_import, step_import2, step_import_check, step_turn_hide, step_heavy,
     step_hole, step_hole_check])
