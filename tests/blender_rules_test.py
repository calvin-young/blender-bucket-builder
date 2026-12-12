"""Rotation rules (bucket default, per collection, per mesh, per object; Tilt Range) and quantities (At Least,
Fill) in Blender.

    blender --background --python tests/blender_rules_test.py
"""

import importlib
import math
import sys

import bpy
import numpy as np

PKG = next(m for m in bpy.context.preferences.addons.keys() if m.endswith("bucket_builder"))
bb = importlib.import_module(PKG)
pk = bb.packing
FAILS = []


def check(cond, label, detail=''):
    print(('  ok   ' if cond else '  FAIL ') + label + (f'   [{detail}]' if detail != '' else ''))
    if not cond:
        FAILS.append(label)


def cube(name, size, loc, coll):
    me = bpy.data.meshes.get('mesh-' + name) or bpy.data.meshes.new('mesh-' + name)
    if not me.vertices:
        x, y, z = (0.5 * s for s in size)
        v = [(-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z), (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)]
        f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        me.from_pydata(v, [], f)
        me.update()
    o = bpy.data.objects.new(name, me)
    o.location = loc
    coll.objects.link(o)
    return o


def main():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    scene = bpy.context.scene
    scene.unit_settings.system = 'NONE'
    st = scene.bucket_builder
    st.pack_mode = 'FREE'
    top = scene.collection
    leaning = bpy.data.collections.new('leaning')
    top.children.link(leaning)
    a1 = cube('a1', (60, 20, 80), (600, 0, 40), leaning)
    a2 = cube('a2', (60, 20, 80), (700, 0, 40), leaning)
    b1 = cube('b1', (40, 40, 10), (800, 0, 5), top)
    c1 = cube('c1', (30, 30, 30), (900, 0, 15), top)
    # the rule's sources, in order
    check(pk.rotation_rule(b1, st)[0] == 'FREE', 'the bucket default', pk.rotation_rule(b1, st))
    leaning.bucket_builder_pack_mode = 'TILT'
    leaning.bucket_builder_tilt_min, leaning.bucket_builder_tilt_max = 10.0, 20.0
    check(pk.rotation_rule(a1, st) == ('TILT', (10.0, 20.0), True), 'the collection overrides it', pk.rotation_rule(a1, st))
    c1.data.bucket_builder_pack_mode = 'Z'
    check(pk.rotation_rule(c1, st)[0] == 'Z', 'the mesh overrides the bucket')
    a2.bucket_builder_pack_mode = 'FIXED'
    check(pk.rotation_rule(a2, st)[0] == 'FIXED', 'the object overrides its collection')
    a2.bucket_builder_pack_mode = 'DEFAULT'
    # quantities: at least 4 of a, b fills; a small volume so that b cannot be endless
    a1.data.bucket_builder_pack_count = 'AT_LEAST'
    a1.data.bucket_builder_pack_min = 4
    b1.data.bucket_builder_pack_count = 'FILL'
    st.volume_size = (250.0, 200.0, 120.0)
    st.pack_time = 12.0
    st.pack_max_density = 0.0
    st.pack_z_step = 90.0
    r = bpy.ops.bucketbuilder.pack(selected_only=False)
    print('  ', st.pack_last)
    a_objs = [o for o in bpy.data.objects if o.data == a1.data]
    b_objs = [o for o in bpy.data.objects if o.data == b1.data]
    check(r == {'FINISHED'} and len(a_objs) >= 4, 'At Least 4: copies added', len(a_objs))
    check(len(b_objs) > 3, 'Fill: as many b as fit, copies added for them', len(b_objs))
    check(all(o.users_collection[0] == b1.users_collection[0] for o in b_objs), 'in the same collection')
    lo, hi = np.zeros(3), np.array(st.volume_size)
    inside = sum(1 for o in b_objs if np.all(np.array([o.matrix_world @ v.co for v in o.data.vertices]).min(0) >= lo - 1e-6))
    check(inside == len(b_objs), 'every b made is placed in the bucket', (inside, len(b_objs)))
    tilts = []
    for o in a_objs:
        z = np.array(o.matrix_world.to_3x3().normalized().col[2])
        tilts.append(math.degrees(math.acos(max(-1.0, min(1.0, z[2])))))
    check(all(9.9 <= t <= 20.1 for t in tilts), 'Tilt Range 10 - 20: every a leans that much', [round(t, 1) for t in tilts])
    print('\n' + ('RULES TEST OK' if not FAILS else 'RULES TEST FAILED'))
    if FAILS:
        sys.exit(1)


try:
    main()
except Exception:
    import traceback
    traceback.print_exc()
    print('RULES TEST FAILED')
    sys.exit(1)
