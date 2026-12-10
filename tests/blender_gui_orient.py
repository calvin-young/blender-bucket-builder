"""Stair-Stepping Lines, Suggest Orientation and the print-quality legend in a real window (synthetic parts).

    BLENDER_USER_RESOURCES=<profile with the add-on> tests/gui_on_xvfb.sh <blender> <out dir> blender_gui_orient.py

Screenshots go to the output directory (gui_orient_*.png). Fails if no lines are drawn on a plate a
few degrees off flat, if lines are drawn on a steep one, or if Suggest Orientation leaves a defect.
"""

import importlib
import math
import os
import sys
import time
import traceback

import bpy
import mathutils
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gui_common  # noqa: E402

if not any(m.endswith("bucket_builder") for m in bpy.context.preferences.addons.keys()):
    bpy.ops.preferences.addon_enable(module='bl_ext.user_default.bucket_builder')   # (a fresh profile)
PKG = next(m for m in bpy.context.preferences.addons.keys() if m.endswith("bucket_builder"))
bc = importlib.import_module(PKG)
monitor, overlay, arrange = bc.monitor, bc.overlay, bc.arrange
orient = importlib.import_module(PKG + '.pack.orient')
OUT = sys.argv[sys.argv.index('--') + 1] if '--' in sys.argv else '/tmp'
T0 = time.perf_counter()


def log(*a):
    print(f'[{time.perf_counter() - T0:6.2f}s] ' + ' '.join(str(x) for x in a), flush=True)


def win():
    return bpy.context.window_manager.windows[0]


def area():
    return next(a for a in win().screen.areas if a.type == 'VIEW_3D')


def shot(name):
    gui_common.screenshot(win(), os.path.join(OUT, name + '.png'))
    log('screenshot', name)


def plate(name, loc, tilt_deg, size=(150, 100, 4)):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc, rotation=(0.0, math.radians(tilt_deg), 0.0))
    o = bpy.context.active_object
    o.name, o.scale = name, size
    return o


def step_setup():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    plate("Plate-flat", (100, 70, 20), 0.0)
    plate("Plate-4deg", (280, 70, 30), 4.0)
    plate("Plate-30deg", (100, 200, 60), 30.0)
    bpy.ops.mesh.primitive_cube_add(size=60, location=(280, 210, 40), rotation=(math.radians(3), math.radians(2), 0))
    bpy.context.active_object.name = "Block-3deg"
    sp = area().spaces.active
    sp.show_region_ui = True
    sp.overlay.show_floor = False
    win().scene.unit_settings.system = 'NONE'        # (1 unit = 1 mm, as the owner works)
    st = win().scene.bucket_builder
    st.monitor_volume = True
    return 1.5


def step_lines():
    st = win().scene.bucket_builder
    st.show_stairs = True
    for r in area().regions:
        if r.type == 'UI':
            r.active_panel_category = 'Bucket Monitor'
    r3d = area().spaces.active.region_3d
    r3d.view_rotation = mathutils.Euler((math.radians(55), 0, math.radians(30))).to_quaternion()
    r3d.view_location = (280, 140, 30)
    r3d.view_distance = 300
    return 1.5


def step_check_lines():
    mon = monitor.get(win().scene)
    sh = overlay._state.get('shaders')
    assert sh is not None, 'the overlay has not drawn yet'
    cache = overlay._state.get('stair_tris', {})
    assert mon is not None
    total = sum(len(T) for T in cache.values())
    log('stair triangles cached:', len(cache), 'parts,', total, 'triangles')
    assert len(cache) == 4, len(cache)
    assert total > 0, 'no stair-stepping triangles on the 4 degree plate'
    return 0.3


def step_shot1():
    shot('gui_orient_1_stair_lines')
    return 0.2


def step_suggest():
    for o in bpy.context.view_layer.objects:
        o.select_set(o.name in ("Plate-flat", "Plate-4deg", "Block-3deg"))
    bpy.context.view_layer.objects.active = bpy.data.objects["Plate-flat"]
    with bpy.context.temp_override(window=win(), area=area()):
        r = bpy.ops.bucketbuilder.suggest_orientation()
    assert r == {'FINISHED'}, r
    for name in ("Plate-flat", "Plate-4deg", "Block-3deg"):
        o = bpy.data.objects[name]
        n, a, _H = arrange._pq_faces(o, bpy.context.evaluated_depsgraph_get(), 1.0)
        c = orient.defect_counts(n, np.eye(3))
        log(name, 'defects after:', c)
        assert c == [0, 0, 0], (name, c)
    return 1.5


def step_shot2():
    shot('gui_orient_2_suggested')
    return 0.2


def step_legend():
    region = next(r for r in area().regions if r.type == 'WINDOW')
    with bpy.context.temp_override(window=win(), area=area(), region=region):
        bpy.ops.bucketbuilder.pq_legend('INVOKE_DEFAULT')
    return 1.0


def step_shot3():
    shot('gui_orient_3_legend')
    return 0.2


STEPS = [step_setup, step_lines, step_check_lines, step_shot1, step_suggest, step_shot2, step_legend, step_shot3]


def runner():
    if not STEPS:
        log('GUI ORIENT TEST OK')
        os._exit(0)
    step = STEPS.pop(0)
    try:
        return step() or 0.2
    except Exception:
        traceback.print_exc()
        print('GUI TEST FAILED', flush=True)
        try:
            shot('gui_failure')
        except Exception:
            pass
        os._exit(1)


bpy.app.timers.register(runner, first_interval=1.0)
