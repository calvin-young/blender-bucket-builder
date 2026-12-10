# SPDX-License-Identifier: GPL-3.0-or-later
"""Journey: a rotation label made from Decal Press's own panel (New Decal > Text > Label: Rotation, then
its Place Decal button and a click), listed with the decals, removed there; undo and redo; and the
choice without Bucket Builder (offers to get it). Needs a Decal Press with label providers (0.11+).

    DP_ZIP=<decal press zip> tests/journeys.sh <blender> labels_from_decal_press
"""

import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journey import (STATE, at_screen, bb, check, clear_scene, click, key, override, run, scene,  # noqa: E402
                     shot, undo_push, view, area)

labels = bb.labels
REG = bpy.app.driver_namespace.get(labels.PROVIDERS, {})


def parts():
    return sorted((o for o in scene().objects if o.type == 'MESH'), key=lambda o: o.name)


def text_of(o):
    img = labels.own_image(o)
    return img.get(labels.COPY_KEY) if img is not None else None


def step_setup():
    dp = labels.decal_press()
    check(dp is not None and hasattr(dp, 'label_providers'), 'Decal Press knows label providers')
    check('bucket_builder' in dp.label_providers(), 'Bucket Builder is registered with it')
    clear_scene()
    with override():
        bpy.ops.mesh.primitive_monkey_add(size=60, location=(120, 140, 30))
        bpy.context.active_object.name = 'part-001'
        bpy.ops.object.duplicate_move_linked(TRANSFORM_OT_translate={'value': (90, 0, 0)})
    o2 = scene().objects['part-001.001']
    o2.rotation_euler = (math.radians(90), 0.0, math.radians(270))
    a = scene().objects['part-001']
    with override():
        bpy.ops.object.select_all(action='DESELECT')
    a.select_set(True)
    bpy.context.view_layer.objects.active = a
    view((165, 140, 40), 380, (0.25, -0.75, 0.6))
    undo_push('parts')
    return 1.0


def step_choose():
    new = scene().decal_press_new
    new.kind = 'TEXT'
    new.label = 'ROTATION'                         # (the Label menu of New Decal)
    new.label_prefix = 'R-'
    new.letter_height = 4.0
    with override():
        r = bpy.ops.decal_press.place('INVOKE_DEFAULT')       # (its Place Decal button)
    check(r == {'RUNNING_MODAL'}, 'Place Decal starts', r)
    return 0.5


def step_click():
    a = scene().objects['part-001']
    click(*at_screen(a.matrix_world @ Vector((0.0, -10.0, 22.0))))
    return 1.5


def step_check():
    texts = [text_of(o) for o in parts()]
    check(texts == ['R-AAA', 'R-GAS'], 'each copy shows its rotation, with the prefix', texts)
    info = REG['bucket_builder'].describe(parts()[0])
    check(info and info['kind'] == 'Rotation label' and info['copies'] == 2,
          'Decal Press lists it with the part\'s decals', info)
    shot('1_rotation_labels')
    props = next((a for a in bpy.context.window_manager.windows[0].screen.areas if a.type == 'PROPERTIES'), None)
    if props is not None:
        props.spaces.active.context = 'MATERIAL'      # Decal Press's panel lists the label
    return 1.0


def step_panel_shot():
    dp = labels.decal_press()
    check(not dp.unmatched.get(parts()[0].session_uid), 'Decal Press doesn\'t take the label for a missing 3MF decal')
    shot('2_material_tab')
    return 0.2


def step_remove():
    with override():
        r = bpy.ops.decal_press.remove_label(provider='bucket_builder')
    undo_push('Remove Label')                       # (a button press makes this undo step; a script doesn't)
    check(r == {'FINISHED'} and all(text_of(o) is None for o in parts()), 'Remove Label (in Decal Press) takes it off',
          r)
    key('Z', ctrl=True)
    return 1.5


def step_after_undo():
    check([text_of(o) for o in parts()] == ['R-AAA', 'R-GAS'], 'undo brings the label back',
          [text_of(o) for o in parts()])
    key('Z', ctrl=True, shift=True)
    return 1.5


def step_without_bb():
    check(all(text_of(o) is None for o in parts()), 'redo removes it again')
    STATE['saved'] = REG.pop('bucket_builder')         # as if Bucket Builder weren't installed
    dp = labels.decal_press()
    ids = [i[0] for i in dp._label_items(None, bpy.context)]
    check({'LOCATION', 'ROTATION'} <= set(ids), 'the label kinds are offered without Bucket Builder', ids)
    with override():
        r = bpy.ops.decal_press.place('INVOKE_DEFAULT')
    check(r == {'CANCELLED'}, 'placing one says to install Bucket Builder first', r)
    REG['bucket_builder'] = STATE['saved']
    scene().decal_press_new.label = 'NONE'
    return 0.3


run([step_setup, step_choose, step_click, step_check, step_panel_shot, step_remove, step_after_undo, step_without_bb])
