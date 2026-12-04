# SPDX-License-Identifier: GPL-3.0-or-later
"""Replace Part (bucket_builder/swap.py), in background Blender: copies found by mesh and by shape,
the replacement placed by its own coordinates or fitted, everything else about each copy kept,
nothing else in the file changed, one undo step, and the live check seeing the new meshes.

    blender --background --python tests/blender_swap_test.py
"""

import importlib
import os
import sys
import time

import bpy
import numpy as np
from mathutils import Euler, Matrix

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meshes  # noqa: E402

PKG = next(m for m in bpy.context.preferences.addons.keys() if m.endswith("bucket_builder"))
bb = importlib.import_module(PKG)
swap, monitor, match = bb.swap, bb.monitor, bb.pack.match
FAILS = []


def check(cond, label, detail=''):
    print(('  ok   ' if cond else '  FAIL ') + label
          + (f'   [{detail}]' if not (isinstance(detail, str) and detail == '') else ''))
    if not cond:
        FAILS.append(label)


def mesh_object(name, v, f, coll=None, matrix=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(x) for x in v], [], [tuple(int(i) for i in t) for t in f])
    me.update()
    o = bpy.data.objects.new(name, me)
    (coll or bpy.context.scene.collection).objects.link(o)
    if matrix is not None:
        o.matrix_world = Matrix(matrix)
    return o


def blob(seed, segs=20, rings=10, size=(15.0, 12.0, 10.0)):
    v, f = meshes.blob(np.random.default_rng(seed), radius=1.0, segs=segs, rings=rings, noise=0.3)
    return v * size, f


def world(o):
    co, tri = swap.mesh_arrays(o.data)
    return swap._world(co, o.matrix_world), tri


def gap(o, ref_world):
    """How far o's surface is from a reference surface (world arrays)."""
    w, t = world(o)
    return match.score(np.eye(4), w, t, *ref_world)


def at(x, y, z, rx=0.0, ry=0.0, rz=0.0):
    return Matrix.Translation((x, y, z)) @ Euler((rx, ry, rz)).to_matrix().to_4x4()


def main():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    sc = bpy.context.scene
    coll = bpy.data.collections.new("bucket-01")
    sc.collection.children.link(coll)

    # part-001: three linked duplicates, one parented child (a label), one with a packing flag
    va, fa = blob(1)
    a1 = mesh_object("part-001", va, fa, coll, at(40, 40, 20, 0.2, 0.1, 0.3))
    a2 = bpy.data.objects.new("part-001.001", a1.data)
    coll.objects.link(a2)
    a2.matrix_world = at(90, 40, 20, 1.0, 0.0, 2.0)
    a3 = bpy.data.objects.new("part-001.002", a1.data)
    coll.objects.link(a3)
    a3.matrix_world = at(140, 40, 20, 0.0, 2.5, 0.0)
    a3.bucket_builder_pack_lock = True
    a3["note"] = "kept"
    label = mesh_object("label-001", *meshes.box((3.0, 3.0, 1.0)), coll, at(140, 40, 32))
    label.parent = a3
    label.matrix_parent_inverse = a3.matrix_world.inverted()
    label_mw = label.matrix_world.copy()
    # separate copies of part-001 with their own meshes: transform applied, vertices in another order
    rng = np.random.default_rng(7)
    M = np.array(at(40, 100, 20, 0.5, 1.5, 0.2))
    perm = rng.permutation(len(va))
    inv = np.empty_like(perm)
    inv[perm] = np.arange(len(va))
    a4 = mesh_object("part-001.003", (va @ M[:3, :3].T + M[:3, 3])[perm], inv[fa], coll)
    a5 = mesh_object("part-001.004", va, fa, coll, at(90, 100, 20, 2.0, 0.3, 1.0))
    # a mirror image (another part: left and right) and another blob, both left alone
    mirror = mesh_object("part-002", va * (1, 1, -1), fa[:, ::-1], coll, at(140, 100, 20))
    other = mesh_object("part-003", *blob(2), coll, at(40, 160, 20))
    keep = {o.name: (o.matrix_world.copy(), o.data.name) for o in (mirror, other)}
    before = {o.name: world(o) for o in (a1, a2, a3, a4, a5)}

    # the rebuild: finer triangles, modelled in part-001's own coordinates, imported off to the side
    rv, rf = blob(1, segs=48, rings=24)
    rebuild = mesh_object("rebuild-001", rv, rf, None, at(300, 300, 0))
    rebuild_mw = rebuild.matrix_world.copy()
    n_objects = len(bpy.data.objects)

    # ---- finding copies
    copies = swap.find_copies(sc, a1, by_shape=True, exclude={rebuild})
    names = sorted(o.name for o, _ in copies)
    check(names == sorted(o.name for o in (a1, a2, a3, a4, a5)),
          'copies by shape: the linked duplicates and the separate copies, not the mirror image', names)
    copies = swap.find_copies(sc, a1, by_shape=False)
    check(sorted(o.name for o, _ in copies) == sorted(o.name for o in (a1, a2, a3)),
          'copies by mesh data: the linked duplicates only')

    # ---- the operator
    bpy.ops.object.select_all(action='DESELECT')
    a1.select_set(True)
    bpy.context.view_layer.objects.active = a1
    try:
        bpy.ops.ed.undo_push(message='before replace')
        can_undo = True
    except RuntimeError:
        can_undo = False
    res = bpy.ops.bucketbuilder.replace_part(part=a1.name, replacement=rebuild.name)
    check(res == {'FINISHED'}, 'Replace Part runs')
    objs = {n: bpy.data.objects[n] for n in before}
    check(all(o.data == rebuild.data for o in objs.values()), 'every copy now has the rebuild\'s mesh')
    diag = match.diagonal(before["part-001"][0])
    gaps = {n: round(gap(o, before[n]), 3) for n, o in objs.items()}
    check(all(g < 0.01 * diag for g in gaps.values()),
          'each copy in its place (modelled in the same coordinates: Automatic keeps them)', (gaps, round(diag, 1)))
    check(np.allclose(np.array(objs["part-001.001"].matrix_world), np.array(at(90, 40, 20, 1.0, 0.0, 2.0)), atol=1e-5),
          'a linked duplicate keeps its own transform exactly')
    check(all(o.users_collection[0] == coll for o in objs.values()), 'and its collection (the bucket)')
    check(objs["part-001.002"].bucket_builder_pack_lock and objs["part-001.002"].get("note") == "kept",
          'and its packing settings and custom properties')
    check(np.allclose(np.array(label.matrix_world), np.array(label_mw), atol=1e-5) and label.parent == objs["part-001.002"],
          'a child (a label) stays where it was, still parented')
    check(all(keep[o.name] == (o.matrix_world.copy(), o.data.name) for o in (mirror, other)),
          'the mirror image and the other part are untouched')
    check(rebuild.matrix_world == rebuild_mw and rebuild.name == "rebuild-001", 'the replacement itself is untouched')
    check(len(bpy.data.objects) == n_objects, 'no object added or removed')
    check(not any(me.users for me in bpy.data.meshes if me.name.startswith("part-001")),
          'the old meshes are no longer used (Blender drops them on save)')

    check('UNDO' in swap.BUCKETBUILDER_OT_replace_part.bl_options, 'the operator is one undo step')
    try:
        if not can_undo:
            raise RuntimeError('no undo stack')
        bpy.ops.ed.undo()
        check(all(bpy.data.objects[n].data.name.startswith("part-001") for n in before),
              'undo brings every old mesh back')
    except RuntimeError as ex:
        print('       (undo not available in this mode:', str(ex).strip()[:60], ')')

    # ---- a rebuild modelled elsewhere: Automatic fits it
    sc = bpy.context.scene
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    p = mesh_object("part-010", *blob(5), None, at(60, 60, 20, 0.3, 0.6, 0.9))
    q = bpy.data.objects.new("part-010.001", p.data)
    sc.collection.objects.link(q)
    q.matrix_world = at(120, 60, 20, 1.2, 0.1, 0.4)
    ref = {o.name: world(o) for o in (p, q)}
    rv, rf = blob(5, segs=40, rings=20)
    R = np.array(at(0, 0, 0, 0.9, 0.2, 1.7))
    far = mesh_object("rebuild-010", rv @ R[:3, :3].T + (7.0, -3.0, 5.0), rf, None, at(400, 0, 0))
    r = swap.replace(sc, p, far, 'AUTO')
    gaps = {n: round(gap(bpy.data.objects[n], ref[n]), 3) for n in ref}
    diag = match.diagonal(ref["part-010"][0])
    check(r['mode'] == 'FIT' and all(g < 0.01 * diag for g in gaps.values()),
          'modelled in other coordinates: fitted to every copy', (r['mode'], gaps))

    # ---- Rename Copies (off by default): the copies take the replacement's name, in name order
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    k = mesh_object("part-030", *meshes.box((10.0, 10.0, 10.0)), None, at(20, 20, 10))
    for i, x in enumerate((60, 40)):
        c = bpy.data.objects.new(f"part-030.00{i + 1}", k.data)
        sc.collection.objects.link(c)
        c.matrix_world = at(x, 20, 10)
    stand = mesh_object("part-A", *meshes.box((10.0, 10.0, 10.0)), None, at(300, 0, 10))
    check(not swap.BUCKETBUILDER_OT_replace_part.__annotations__['rename'].keywords['default'],
          'Rename Copies is off by default')
    swap.replace(sc, k, stand, 'COORDS', rename=True)
    names = {o.name: tuple(round(v) for v in o.matrix_world.translation) for o in bpy.data.objects}
    check(stand.name == "part-A" and names.get("part-A.001") == (20, 20, 10) and names.get("part-A.002") == (60, 20, 10)
          and names.get("part-A.003") == (40, 20, 10),
          'Rename Copies: part-A.001, .002, .003 in the order of the old names; the replacement keeps part-A',
          sorted(names))

    # ---- the live check sees the new meshes: a larger stand-in collides with its neighbor
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    st = sc.bucket_builder
    st.check_mesh = False
    st.detect_collisions = True
    st.monitor_volume = True
    s1 = mesh_object("part-020", *meshes.box((20.0, 20.0, 20.0)), None, at(50, 50, 20))
    s2 = mesh_object("part-020.001", *meshes.box((20.0, 20.0, 20.0)), None, at(76, 50, 20))
    big = mesh_object("rebuild-020", *meshes.box((30.0, 30.0, 30.0)), None, at(300, 300, 20))
    big.bucket_builder_ignore = True
    mon = monitor.get(sc, create=True)
    vl = bpy.context.view_layer

    def settle():
        vl.update()
        time.sleep(monitor.IDLE_SECONDS + 0.05)
        mon.settle(sc, vl.depsgraph, vl)
        return mon.status()

    s = settle()
    check(s['collisions'] == 0, 'two 20 mm boxes 6 mm apart: no collision', s['collisions'])
    swap.replace(sc, s1, big, 'COORDS')
    s = settle()
    check(s['collisions'] == 1, 'swapped for 30 mm boxes in place: the live check flags the collision',
          s['collisions'])

    print(f'{len(FAILS)} failed' if FAILS else 'all passed')
    sys.stdout.flush()
    os._exit(1 if FAILS else 0)


try:
    main()
except Exception:                                            # noqa: BLE001
    import traceback
    traceback.print_exc()
    sys.stdout.flush()
    os._exit(1)
