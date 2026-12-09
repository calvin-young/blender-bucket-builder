# SPDX-License-Identifier: GPL-3.0-or-later
"""Journey: labels on a fresh scene, as a user makes them, with the newest Decal Press release.

A Suzanne without a material and two linked copies; Labels: Both; Add Label (the button); a click on
the part; every copy shows its own location and rotation; the label looks right in Solid view with
Texture color (1.9.1 showed red, see-through faces under it); move a copy and its code follows;
Ctrl+Z / Ctrl+Shift+Z through it.

    tests/journeys.sh <blender> labels
"""

import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journey import (STATE, at_screen, bb, check, clear_scene, click, key, log, override, region,  # noqa: E402
                     run, scene, shot, undo_push, view, area)
import gui_common  # noqa: E402

labels = bb.labels


def parts():
    return sorted((o for o in scene().objects if o.type == 'MESH'), key=lambda o: o.name)


def text_of(o):
    img = labels.own_image(o)
    return img.get(labels.COPY_KEY) if img is not None else None


def step_setup():
    check(labels.placer_ready(), 'Decal Press is installed and its placer is there')
    clear_scene()
    with override():
        bpy.ops.mesh.primitive_monkey_add(size=60, location=(120, 140, 30))
        bpy.context.active_object.name = 'part-001'
        bpy.ops.object.duplicate_move_linked(TRANSFORM_OT_translate={'value': (90, 0, 0)})
        bpy.ops.object.duplicate_move_linked(TRANSFORM_OT_translate={'value': (0, 0, 120)})
        bpy.ops.object.select_all(action='DESELECT')
    a = scene().objects['part-001']
    a.select_set(True)
    bpy.context.view_layer.objects.active = a
    sp = area().spaces.active
    sp.shading.type = 'SOLID'
    sp.shading.color_type = 'TEXTURE'               # (the owner's viewport)
    view((165, 140, 90), 420, (0.25, -0.75, 0.6))
    undo_push('parts')
    return 1.0


def step_add():
    a = scene().objects['part-001']
    a.data.bucket_builder_label.shows = 'BOTH'
    with override():
        r = bpy.ops.bucketbuilder.label_add('INVOKE_DEFAULT')
    check(r == {'FINISHED'} and labels.placing(), 'Add Label starts the placer', r)
    return 0.5


def step_click():
    a = scene().objects['part-001']
    click(*at_screen(a.matrix_world @ Vector((0.0, -10.0, 22.0))))
    return 1.5


def step_check():
    texts = [text_of(o) for o in parts()]
    check(not labels.placing(), 'the placer has finished')
    check(all(t and '\n' in t for t in texts) and len(set(texts)) == 3,
          'every copy shows its own location and rotation', texts)
    STATE['texts'] = texts
    a = scene().objects['part-001']
    STATE['spot'] = a.matrix_world @ Vector((0.0, -10.0, 22.0))
    rv = area().spaces.active.region_3d
    rv.view_location = STATE['spot']
    rv.view_distance = 90
    return 0.8


def label_pixels(path):
    """The pixels around the label on screen (rows, cols, rgb), from the screenshot at path."""
    px = gui_common.screen_pixels()
    if px is None:
        img = bpy.data.images.load(path)
        w, h = img.size
        a = np.empty(w * h * 4, np.float32)
        img.pixels.foreach_get(a)
        bpy.data.images.remove(img)
        px = (a.reshape(h, w, 4)[::-1, :, :3] * 255).astype(np.uint8)
    x, y = at_screen(STATE['spot'])
    h = px.shape[0]
    return px[h - y - 60:h - y + 60, x - 120:x + 120].astype(int)


def solid_ok(tag):
    name = tag.replace(' ', '_')
    shot(name)
    from journey import OUT, NAME
    p = label_pixels(os.path.join(OUT, f'{NAME}_{name}.png'))
    red = int(((p[..., 0] > 150) & (p[..., 0] > p[..., 1] + 60) & (p[..., 0] > p[..., 2] + 60)).sum())
    dark = int((p.max(axis=2) < 60).sum())            # the viewport's background, seen through the part
    ink = int((p.max(axis=2) < 40).sum())
    log(tag, 'red', red, 'dark', dark)
    check(red < 30, f'{tag}: no red under the label', red)
    check(ink > 50, f'{tag}: the label\'s letters show', ink)


def step_solid():
    solid_ok('solid texture')
    # a user who clicked the label's image node in the Shader Editor (Solid view then shows that image)
    for o in parts():
        for slot in o.material_slots:
            m = slot.material
            if m and m.node_tree:
                for n in m.node_tree.nodes:
                    if n.type == 'TEX_IMAGE':
                        m.node_tree.nodes.active = n
    return 0.8


def step_solid_active():
    solid_ok('solid texture image node active')
    # from behind the head: the label on the forehead must not show through the part
    rv = area().spaces.active.region_3d
    a = scene().objects['part-001']
    rv.view_location = a.matrix_world.translation
    rv.view_rotation = Vector((0.0, 1.0, 0.25)).normalized().to_track_quat('Z', 'Y')
    rv.view_distance = 160
    return 0.8


def step_from_behind():
    name = 'from_behind'
    shot(name)
    from journey import OUT, NAME
    p = label_pixels(os.path.join(OUT, f'{NAME}_{name}.png'))
    ink = int((p.max(axis=2) < 40).sum())
    check(ink < 30, 'from behind, the label doesn\'t show through the part', ink)
    rv = area().spaces.active.region_3d
    rv.view_location, rv.view_distance = (165, 140, 90), 420
    return 0.5


def step_move():
    o = parts()[1]
    STATE['before_move'] = text_of(o)
    with override():
        bpy.ops.object.select_all(action='DESELECT')
        o.select_set(True)
        bpy.context.view_layer.objects.active = o
        bpy.ops.transform.translate(value=(60.0, 0.0, 0.0))
    return 1.5


def step_after_move():
    o = parts()[1]
    check(text_of(o) != STATE['before_move'], 'a moved copy shows its new location', (STATE['before_move'], text_of(o)))
    for _ in range(4):
        key('Z', ctrl=True)
    return 1.5


def step_redo():
    for _ in range(4):
        key('Z', ctrl=True, shift=True)
    return 1.5


def step_end():
    texts = [text_of(o) for o in parts()]
    check(all(texts) and len(set(texts)) == 3, 'after undo and redo every copy has its label again', texts)
    shot('end')
    return 0.2


run([step_setup, step_add, step_click, step_check, step_solid, step_solid_active, step_from_behind, step_move, step_after_move,
     step_redo, step_end])
