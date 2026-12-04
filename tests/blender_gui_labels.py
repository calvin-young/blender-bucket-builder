# SPDX-License-Identifier: GPL-3.0-or-later
"""Labels and undo in a real Blender window (Decal Press installed and enabled in the profile).

    tests/gui_on_xvfb.sh <blender> <output directory> blender_gui_labels.py

What the owner did with 1.9.0, from a fresh scene and only the interface's operators:
* a Suzanne without a material and two linked copies, Labels: Both, Add Label, a click on the
  part (simulated): the label shows on all three copies, each with its own code;
* Ctrl+Z / Ctrl+Shift+Z several times (simulated keys): Blender survives, the labels match again;
* the Build Report and the build check running while parts move and Wall Gap is switched on and
  off and set to 50 mm, then undo over and over: Blender crashed in 1.9.0 (the report kept the
  scene's settings struct, which undo frees).
Screenshots go to the output directory (gui_labels_*.png).
"""

import importlib
import os
import sys
import time
import traceback

import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gui_common  # noqa: E402

PKG = next(m for m in bpy.context.preferences.addons.keys() if m.endswith("bucket_builder"))
bb = importlib.import_module(PKG)
labels, monitor = bb.labels, bb.monitor
OUT = sys.argv[sys.argv.index('--') + 1] if '--' in sys.argv else '/tmp'
T0 = time.perf_counter()
FAILS = []


def log(*a):
    print(f'[{time.perf_counter() - T0:6.2f}s] ' + ' '.join(str(x) for x in a), flush=True)


def check(cond, label, detail=''):
    log(('ok   ' if cond else 'FAIL ') + label + (f'  [{detail}]' if detail != '' else ''))
    if not cond:
        FAILS.append(label)


def win():
    return bpy.context.window_manager.windows[0]


def view_area():
    return next(a for a in win().screen.areas if a.type == 'VIEW_3D')


def view_region():
    return next(r for r in view_area().regions if r.type == 'WINDOW')


def override():
    return bpy.context.temp_override(window=win(), area=view_area(), region=view_region())


def at_screen(co):
    region = view_region()
    p = location_3d_to_region_2d(region, view_area().spaces.active.region_3d, Vector(co))
    return int(region.x + p.x), int(region.y + p.y)


def click(x, y):
    w = win()
    w.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    w.event_simulate(type='LEFTMOUSE', value='PRESS', x=x, y=y)
    w.event_simulate(type='LEFTMOUSE', value='RELEASE', x=x, y=y)


def key(kind, **mods):
    region = view_region()
    x, y = region.x + region.width // 2, region.y + region.height // 2
    w = win()
    w.event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)
    w.event_simulate(type=kind, value='PRESS', x=x, y=y, **mods)
    w.event_simulate(type=kind, value='RELEASE', x=x, y=y, **mods)


def shot(name):
    gui_common.screenshot(win(), os.path.join(OUT, name + '.png'))


def own_text(o):
    for s in o.material_slots:
        if s.link == 'OBJECT' and s.material is not None and s.material.get(labels.COPY_KEY):
            img = s.material.get(labels.IMAGE_KEY)
            return img.get(labels.COPY_KEY) if img is not None else None
    return None


def parts():
    return sorted((o for o in win().scene.objects if o.type == 'MESH'), key=lambda o: o.name)


def step_setup():
    with override():
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete()
        bpy.ops.mesh.primitive_monkey_add(size=60, location=(120, 140, 30))
        a = bpy.context.active_object
        a.name = 'part-001'
        bpy.ops.object.duplicate_move_linked(TRANSFORM_OT_translate={'value': (90, 0, 0)})
        bpy.ops.object.duplicate_move_linked(TRANSFORM_OT_translate={'value': (0, 0, 120)})
        bpy.ops.object.select_all(action='DESELECT')
        a.select_set(True)
        bpy.context.view_layer.objects.active = a
        bpy.ops.ed.undo_push(message='parts')
    space = view_area().spaces.active
    rv3d = space.region_3d
    rv3d.view_perspective = 'PERSP'
    rv3d.view_location = (165, 140, 90)
    rv3d.view_rotation = Vector((0.25, -0.75, 0.6)).normalized().to_track_quat('Z', 'Y')
    rv3d.view_distance = 420
    space.clip_end = 20000.0
    space.shading.color_type = 'TEXTURE'          # (the owner's viewport: Solid, Texture)
    st = win().scene.bucket_builder
    st.monitor_volume = True
    st.report_density = True
    check(all(o.active_material is None for o in parts()), 'the parts have no material')
    return 1.0


def step_add_label():
    a = win().scene.objects['part-001']
    a.data.bucket_builder_label.shows = 'BOTH'
    with override():
        res = bpy.ops.bucketbuilder.label_add('INVOKE_DEFAULT')
    check(res == {'FINISHED'} and labels.placing(), 'Add Label starts Decal Press\'s placer', res)
    return 0.5


def step_click():
    a = win().scene.objects['part-001']
    top = a.matrix_world @ Vector((0.0, -10.0, 22.0))     # the forehead, about
    click(*at_screen(top))
    return 1.5


def step_check_label():
    objs = parts()
    texts = [own_text(o) for o in objs]
    check(not labels.placing(), 'the placer has finished')
    check(all(t and '\n' in t for t in texts) and len(set(texts)) == 3,
          'every copy shows its own location and rotation', texts)
    shot('gui_labels_1_added')
    rv3d = view_area().spaces.active.region_3d
    STATE['view'] = (rv3d.view_location.copy(), rv3d.view_distance)
    rv3d.view_location = win().scene.objects['part-001'].matrix_world @ Vector((0.0, -10.0, 22.0))
    rv3d.view_distance = 90
    return 0.6


def step_close_shots():
    shot('gui_labels_1b_close_solid_texture')
    view_area().spaces.active.shading.type = 'MATERIAL'
    return 2.0


def step_close_material():
    shot('gui_labels_1c_close_material')
    space = view_area().spaces.active
    space.shading.type = 'SOLID'
    space.region_3d.view_location, space.region_3d.view_distance = STATE['view']
    return 0.3


def step_undo_label():
    STATE['before'] = [own_text(o) for o in parts()]
    for _ in range(3):
        key('Z', ctrl=True)
    return 1.5


def step_after_undo():
    texts = [own_text(o) for o in parts()]
    log('after 3 undos:', texts, 'label on mesh:', labels.label_of(parts()[0].data) is not None)
    shot('gui_labels_2_undone')
    for _ in range(3):
        key('Z', ctrl=True, shift=True)
    return 1.5


def step_after_redo():
    texts = [own_text(o) for o in parts()]
    check(texts == STATE['before'], 'redo brings every label back, codes and all', texts)
    return 0.2


def step_wall_gap():
    """The owner's crash: moves, Wall Gap on and off and 50 mm, undo steps between, the report on."""
    st = win().scene.bucket_builder
    objs = parts()
    with override():
        for i in range(6):
            objs[i % 3].location.x += 7.0
            bpy.ops.ed.undo_push(message=f'move {i}')
            st.use_wall_clearance = not st.use_wall_clearance
            bpy.ops.ed.undo_push(message=f'wall gap {i}')
        st.wall_clearance_mm = 50.0
        bpy.ops.ed.undo_push(message='wall gap 50')
    return 0.6


def step_report_kept():
    mon = monitor.get(win().scene)
    rep = mon.report if mon is not None else None
    check(rep is not None and rep.settings is not None and not isinstance(rep.settings, bpy.types.bpy_struct),
          'before the undos: the report holds a plain copy of its settings',
          type(getattr(rep, 'settings', None)).__name__)
    return 0.1


def step_undo_storm():
    for _ in range(4):
        key('Z', ctrl=True)
    return 0.4


def step_finish():
    mon = monitor.get(win().scene)
    st = win().scene.bucket_builder
    check(mon is not None or not st.monitor_volume, 'the build check follows the undone settings')
    rep = mon.report if mon is not None else None
    check(rep is None or not isinstance(rep.settings, bpy.types.bpy_struct),
          'the Build Report keeps plain values, never the scene\'s settings struct (freed by undo)',
          type(getattr(rep, 'settings', None)).__name__)
    check([own_text(o) is not None for o in parts()].count(True) in (0, 3), 'labels consistent after undo')
    shot('gui_labels_3_after_undo')
    return 0.2


STATE = {}
STEPS = [step_setup, step_add_label, step_click, step_check_label, step_close_shots, step_close_material, step_undo_label, step_after_undo,
         step_after_redo, step_wall_gap, step_report_kept] + [step_undo_storm] * 6 + [step_finish]


def runner():
    if not STEPS:
        log('GUI LABELS TEST', 'FAILED' if FAILS else 'OK', FAILS)
        os._exit(1 if FAILS else 0)
    step = STEPS.pop(0)
    try:
        return step() or 0.2
    except Exception:
        traceback.print_exc()
        print('GUI LABELS TEST FAILED', flush=True)
        try:
            shot('gui_labels_failure')
        except Exception:
            pass
        os._exit(1)


bpy.app.timers.register(runner, first_interval=1.5)
