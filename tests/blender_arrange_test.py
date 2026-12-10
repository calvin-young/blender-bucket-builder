# SPDX-License-Identifier: GPL-3.0-or-later
"""The arrange tools (bucket_builder/arrange.py), in background Blender.

    blender --background --python tests/blender_arrange_test.py
"""

import importlib
import math
import sys
import time

import bpy
import mathutils
import numpy as np
from mathutils import Euler, Matrix

PKG = next(m for m in bpy.context.preferences.addons.keys() if m.endswith("bucket_builder"))
bb = importlib.import_module(PKG)
arrange, monitor = bb.arrange, bb.monitor
FAILS = []


def check(cond, label, detail=''):
    print(('  ok   ' if cond else '  FAIL ') + label + (f'   [{detail}]' if not (isinstance(detail, str) and detail == '') else ''))
    if not cond:
        FAILS.append(label)


def box(name, size, loc, rot=(0.0, 0.0, 0.0)):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.scale = size
    return o


def world(o):
    bpy.context.view_layer.update()
    return arrange._world_mesh(o, bpy.context.evaluated_depsgraph_get())[0]


def extents(o):
    p = world(o)
    return p.max(axis=0) - p.min(axis=0)


def orient_counts(o):
    """(capillary, stair-stepping, wall) large faces of a part as it is turned now."""
    from importlib import import_module
    orient = import_module(PKG + '.pack.orient')
    bpy.context.view_layer.update()
    n, a, _H = arrange._pq_faces(o, bpy.context.evaluated_depsgraph_get(), 1.0)
    return orient.defect_counts(n, np.eye(3))


def only(*objs):
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]


def main():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    st = bpy.context.scene.bucket_builder

    # ---- drop to floor: each part on its own
    a = box('PartA', (10, 20, 30), (50, 50, 80), (0.3, 0.2, 0.1))
    b = box('PartB', (15, 15, 15), (120, 50, 150))
    only(a, b)
    check(bpy.ops.bucketbuilder.drop_to_floor() == {'FINISHED'}, 'drop to floor runs')
    za, zb = world(a)[:, 2].min(), world(b)[:, 2].min()
    check(abs(za - 0.001) < 1e-4 and abs(zb - 0.001) < 1e-4, 'each selected part rests 0.001 mm above the floor', (za, zb))
    check(abs(b.location.x - 120) < 1e-9 and abs(b.location.y - 50) < 1e-9, 'and only moved down')
    km = [kmi for km, kmi in arrange._keymaps if kmi.idname == 'bucketbuilder.drop_to_floor']
    check(km and km[0].type == 'DOWN_ARROW' and km[0].ctrl, 'Ctrl+Down Arrow drops to the floor')

    # ---- minimize box volume: a turned box comes back square to the axes
    c = box('PartC', (40, 20, 6), (200, 150, 100), (0.4, 0.7, 1.1))
    vol0 = extents(c).prod()
    only(c)
    bpy.ops.bucketbuilder.minimize_box()
    e = extents(c)
    check(abs(e.prod() - 40 * 20 * 6) < 0.02 * 40 * 20 * 6 and vol0 > 1.5 * e.prod(),
          'the smallest box of a turned box is the box itself', (round(vol0), e.round(2)))
    check(bool(e[2] == e.min()), 'with its shortest side upright', e.round(2))
    center = 0.5 * (world(c).min(axis=0) + world(c).max(axis=0))
    check(np.allclose(center, (200, 150, 100), atol=1e-6), 'turned about its own center', center)

    # ---- minimize height: a standing slab lies down
    d = box('PartD', (30, 4, 50), (250, 60, 100), (0.0, 0.0, 0.5))
    only(d)
    bpy.ops.bucketbuilder.minimize_height()
    check(abs(extents(d)[2] - 4.0) < 1e-3, 'a standing slab is laid flat', extents(d).round(3))
    # a cone: lowest lying on its side, not standing on its base
    bpy.ops.mesh.primitive_cone_add(vertices=64, radius1=10, depth=60, location=(300, 200, 100))
    cone = bpy.context.active_object
    only(cone)
    bpy.ops.bucketbuilder.minimize_height()
    h = extents(cone)[2]
    check(h < 21.0, 'a tall cone ends up on its side', round(h, 2))

    # ---- tilt off axis: a cube's faces leave every axis
    f = box('PartF', (20, 20, 20), (100, 200, 100))
    only(f)
    bpy.ops.bucketbuilder.tilt_off_axis()
    p, tris = arrange._world_mesh(f, bpy.context.evaluated_depsgraph_get(), triangles=True)
    dirs, _ = arrange.flat_faces(p, tris)
    ang = np.degrees(arrange.off_axis_angles(np.eye(3)[None], dirs)[0])
    check(len(dirs) == 6 and ang.min() >= 19.5, 'every face of the cube is at least 20 degrees off axis',
          ang.round(1))
    turn = math.degrees(f.matrix_world.to_quaternion().angle)
    check(turn < 50.0, 'with a modest turn', round(turn, 1))
    bpy.ops.mesh.primitive_uv_sphere_add(radius=10, location=(50, 200, 100))
    ball = bpy.context.active_object
    m0 = ball.matrix_world.copy()
    only(ball)
    bpy.ops.bucketbuilder.tilt_off_axis()
    check(ball.matrix_world == m0, 'a ball has no large flat faces and is left as it is')

    # ---- Suggest Orientation: the print-quality defects of large flat faces
    plate = box("Plate", (150, 100, 4), (300, 200, 50))
    only(plate)
    check(orient_counts(plate)[0] == 1, 'a plate lying flat has a face pointing up (Capillary Defect)')
    check(bpy.ops.bucketbuilder.suggest_orientation() == {'FINISHED'}, 'Suggest Orientation runs')
    check(orient_counts(plate) == [0, 0, 0], 'and leaves no defect of the three', orient_counts(plate))
    h = extents(plate)[2]
    check(h < 40.0, 'tilted just past the stair-stepping limit rather than stood on edge', round(h, 1))
    plate.rotation_euler = (0.0, 0.0, 0.0)
    bpy.ops.bucketbuilder.suggest_orientation(avoid_up=False)
    check(abs(extents(plate)[2] - 4.0) < 1e-3, 'with the Capillary Defect allowed it lies flat, face down or up',
          round(extents(plate)[2], 3))
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=1000, y_subdivisions=1000, size=100, location=(300, 50, 50))
    dense = bpy.context.active_object
    only(dense)
    t0 = time.perf_counter()
    bpy.ops.bucketbuilder.suggest_orientation()
    t1 = time.perf_counter()
    dense.rotation_euler = (0, 0, 0)
    bpy.context.view_layer.update()
    bpy.ops.bucketbuilder.suggest_orientation()
    t2 = time.perf_counter()
    n = len(dense.data.polygons) * 2
    check(t1 - t0 < 5.0 and t2 - t1 < 0.5, 'a part of %.1f M triangles: %.2f s, again from the same turn %.2f s'
          % (n / 1e6, t1 - t0, t2 - t1))

    # ---- snapping to the build volume
    st.detect_collisions = True
    st.monitor_volume = True
    mon = monitor.get(bpy.context.scene, create=True)
    vl = bpy.context.view_layer
    time.sleep(monitor.IDLE_SECONDS + 0.05)
    mon.settle(bpy.context.scene, vl.depsgraph, vl)
    n_parts = mon.status()['objects']
    st.snap_to_volume = True
    helper = arrange.find_helper(bpy.context.scene)
    check(helper is not None and len(helper.data.edges) == 12 and len(helper.data.polygons) == 0,
          'switched on: a wireframe of the volume', helper)
    lo, hi = arrange.volume_box(bpy.context)
    v = np.array([vv.co for vv in helper.data.vertices])
    check(np.allclose(v.min(axis=0), lo + (0.002, 0.002, 0.001)) and np.allclose(v.max(axis=0), hi - 0.002),
          'on the volume, 0.002 mm inside the side walls and the top (snapping lands inside)', (lo, hi))
    check(helper.hide_select and helper.hide_render and not helper.hide_get(), 'not selectable, not rendered, visible')
    mon.need_resync = True
    time.sleep(monitor.IDLE_SECONDS + 0.05)
    mon.settle(bpy.context.scene, vl.depsgraph, vl)
    s = mon.status()
    check(s['objects'] == n_parts and s['ignored_parts'] == 0, 'and neither checked nor counted as ignored', s['objects'])
    check(helper not in bb.ops.ignored_objects(bpy.context.scene), 'nor listed among ignored parts')
    st.volume_size = (300.0, 200.0, 250.0)
    v = np.array([vv.co for vv in helper.data.vertices])
    check(np.allclose(v.max(axis=0) - v.min(axis=0), (299.996, 199.996, 249.997)), 'it follows the volume', v.max(axis=0))
    st.volume_align = 'CENTER_XY'
    v = np.array([vv.co for vv in helper.data.vertices])
    check(np.allclose(v.min(axis=0), (-149.998, -99.998, 0.001)), 'also when the volume moves', v.min(axis=0))
    only(a)
    bpy.ops.object.select_all(action='SELECT')
    check(not helper.select_get(), 'Select All does not pick it')
    # a turned part snapped by its turned box stops short of the wall: settled onto it (#52)
    st.volume_align = 'CORNER'
    lo, hi = arrange.snap_planes(bpy.context.scene)
    bpy.ops.mesh.primitive_cylinder_add(radius=20.0, depth=10.0, location=(150.0, 100.0, 50.0),
                                        rotation=(0.0, 0.0, 0.5))      # (a box's turned corners are its own: a cylinder's stick out)
    t = bpy.context.active_object
    bpy.context.view_layer.update()
    corners = np.array([t.matrix_world @ mathutils.Vector(c) for c in t.bound_box])
    t.location.x += lo[0] - corners[:, 0].min()                  # (as Blender's snap leaves it)
    bpy.context.view_layer.update()
    moved = arrange.settle_snapped(bpy.context, [t])
    bpy.context.view_layer.update()
    check(moved == 1 and abs(world(t).min(axis=0)[0] - lo[0]) < 1e-4, 'a turned part snapped by its box is settled onto the wall',
          (moved, world(t).min(axis=0)[0], lo[0]))
    check(arrange.settle_snapped(bpy.context, [t]) == 0, 'and left alone after that')
    # with a wall gap, the wireframe is the wall gap's box (the owner, 2026-11-23)
    st.use_wall_clearance = True
    st.wall_clearance_mm = 5.0
    lo2, hi2 = arrange.snap_planes(bpy.context.scene)
    check(np.allclose(lo2[:2], lo[:2] + 5.0) and np.allclose(hi2[:2], hi[:2] - 5.0) and abs(lo2[2] - lo[2]) < 1e-9,
          'with a wall gap, parts snap to it', (lo2, hi2))
    st.use_wall_clearance = False
    bpy.data.objects.remove(t)
    # Align to Plane (#50): the face clicked ends facing down, on the floor
    p = box('plate', (60.0, 40.0, 8.0), (120.0, 120.0, 80.0), rot=(0.4, 0.3, 0.2))
    bpy.context.view_layer.update()
    side = p.matrix_world.to_3x3() @ mathutils.Vector((1.0, 0.0, 0.0))    # (the +X face's normal)
    point = p.matrix_world @ mathutils.Vector((30.0, 0.0, 0.0))
    bpy.ops.bucketbuilder.align_to_plane(part=p.name, normal=side, point=point)
    bpy.context.view_layer.update()
    down = (p.matrix_world.to_3x3() @ mathutils.Vector((1.0, 0.0, 0.0))).normalized()
    check(down.z < -0.9999 and abs(world(p).min(axis=0)[2] - lo[2]) < 1e-3,
          'Align to Plane: that face faces down, the part on the floor', (tuple(down), world(p).min(axis=0)[2]))
    bpy.data.objects.remove(p)

    st.monitor_volume = False
    check(arrange.find_helper(bpy.context.scene) is None, 'the build volume monitor off: no wireframe (2026-11-24)')
    st.monitor_volume = True
    check(arrange.find_helper(bpy.context.scene) is not None, 'and back with it')
    st.snap_to_volume = False
    check(arrange.find_helper(bpy.context.scene) is None and not any(
        m.name.startswith(arrange.HELPER_NAME) for m in bpy.data.meshes), 'switched off: gone, mesh and all')

    print(f'\n{"ARRANGE TEST OK" if not FAILS else "ARRANGE TEST FAILED"}')
    if FAILS:
        sys.exit(1)


try:
    main()
except Exception:
    import traceback
    traceback.print_exc()
    print('ARRANGE TEST FAILED')
    sys.exit(1)
