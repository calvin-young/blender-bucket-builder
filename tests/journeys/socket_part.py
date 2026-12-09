# SPDX-License-Identifier: GPL-3.0-or-later
"""A synthetic stand-in for a socket-like part: a rounded bowl about 114 x 104 x 104 mm, open at the top,
3 mm walls, three ribs inside (shaped like the owner's part that failed to pack in 1.9.1)."""

import bmesh
import bpy
from mathutils import Matrix


def socket_mesh(name='socket', scale=(1.0, 1.0, 1.0)):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=24, radius=1.0)
    for v in bm.verts:
        x, y, z = v.co
        v.co = (57 * x * (1 + 0.08 * y), 52 * y, 75 * z)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.z > 30], context='VERTS')
    import os
    if not os.environ.get('JOURNEY_OPEN_SHELL'):
        bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=3.0)
    for a in (0.0, 2.1, 4.2):
        r = bmesh.ops.create_cube(bm, size=1.0)
        m = Matrix.Rotation(a, 4, 'Z') @ Matrix.Translation((25, 0, -20)) @ Matrix.Diagonal((50, 3, 60, 1))
        bmesh.ops.transform(bm, matrix=m, verts=r['verts'])
    bmesh.ops.scale(bm, vec=scale, verts=bm.verts)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return me


def linked_copies(n, name='socket', start=(500.0, 0.0, 80.0), step=130.0, scale=(1.0, 1.0, 1.0)):
    """n linked copies of the stand-in, in a row beside the bucket (as imported parts often sit)."""
    me = socket_mesh(name, scale)
    objs = []
    for i in range(n):
        o = bpy.data.objects.new(f'{name}.{i:03}' if i else name, me)
        bpy.context.scene.collection.objects.link(o)
        o.location = (start[0] + step * (i % 3), start[1] + step * (i // 3), start[2])
        objs.append(o)
    return objs
