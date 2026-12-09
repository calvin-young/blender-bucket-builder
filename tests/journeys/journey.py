# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared harness of the user-journey window tests (tests/journeys/*.py, run by tests/journeys.sh).

A journey does what a user does, through the interface: simulated keys and mouse in a real window
(operators are called with INVOKE_DEFAULT where a button would be pressed), then checks what the user
would see. Steps are functions returning the seconds to wait before the next one."""

import importlib
import os
import sys
import time
import traceback

import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import gui_common  # noqa: E402

PKG = next(m for m in bpy.context.preferences.addons.keys() if m.endswith("bucket_builder"))
bb = importlib.import_module(PKG)
OUT = sys.argv[sys.argv.index('--') + 1] if '--' in sys.argv else '/tmp'
NAME = os.path.splitext(os.path.basename(sys.argv[sys.argv.index('--python') + 1]))[0] \
    if '--python' in sys.argv else 'journey'
T0 = time.perf_counter()
FAILS = []
STATE = {}


def log(*a):
    print(f'[{time.perf_counter() - T0:6.2f}s] ' + ' '.join(str(x) for x in a), flush=True)


def check(cond, label, detail=''):
    log(('ok   ' if cond else 'FAIL ') + label + (f'  [{detail}]' if detail != '' else ''))
    if not cond:
        FAILS.append(label)
    return cond


def win():
    return bpy.context.window_manager.windows[0]


def scene():
    return win().scene


def area():
    return next(a for a in win().screen.areas if a.type == 'VIEW_3D')


def region():
    return next(r for r in area().regions if r.type == 'WINDOW')


def override():
    return bpy.context.temp_override(window=win(), area=area(), region=region())


def at_screen(co):
    r = region()
    p = location_3d_to_region_2d(r, area().spaces.active.region_3d, Vector(co))
    return int(r.x + p.x), int(r.y + p.y)


def move(x, y):
    win().event_simulate(type='MOUSEMOVE', value='NOTHING', x=x, y=y)


def click(x, y, **mods):
    w = win()
    move(x, y)
    w.event_simulate(type='LEFTMOUSE', value='PRESS', x=x, y=y, **mods)
    w.event_simulate(type='LEFTMOUSE', value='RELEASE', x=x, y=y, **mods)


def drag(x0, y0, x1, y1, **mods):
    """A left-button drag (the Select Box tool, the default)."""
    w = win()
    move(x0, y0)
    w.event_simulate(type='LEFTMOUSE', value='PRESS', x=x0, y=y0, **mods)
    for k in range(1, 9):
        move(int(x0 + (x1 - x0) * k / 8), int(y0 + (y1 - y0) * k / 8))
    w.event_simulate(type='LEFTMOUSE', value='RELEASE', x=x1, y=y1, **mods)


def key(kind, **mods):
    r = region()
    x, y = r.x + r.width // 2, r.y + r.height // 2
    w = win()
    move(x, y)
    w.event_simulate(type=kind, value='PRESS', x=x, y=y, **mods)
    w.event_simulate(type=kind, value='RELEASE', x=x, y=y, **mods)


def undo_push(message):
    with override():
        bpy.ops.ed.undo_push(message=message)


def shot(name):
    gui_common.screenshot(win(), os.path.join(OUT, f'{NAME}_{name}.png'))


def view(location, distance, direction=(0.35, -0.8, 0.55)):
    sp = area().spaces.active
    sp.show_region_ui = True
    sp.clip_end = 20000.0
    rv = sp.region_3d
    rv.view_perspective = 'PERSP'
    rv.view_location = location
    rv.view_distance = distance
    rv.view_rotation = Vector(direction).normalized().to_track_quat('Z', 'Y')


def clear_scene():
    with override():
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete()


def wait_pack(next_wait=0.5, limit=600.0):
    """A step that waits for the packer to finish (returns the wait, or None when done)."""
    if bb.packing.JOB['running'] and time.perf_counter() - STATE.get('pack_t', T0) < limit:
        return 0.5
    return None


def run(steps):
    """Run the steps on a timer; exit 0 when all passed, 1 otherwise."""
    queue = list(steps)

    def runner():
        if not queue:
            log(NAME.upper(), 'FAILED' if FAILS else 'OK', FAILS)
            os._exit(1 if FAILS else 0)
        step = queue[0]
        try:
            wait = step()
        except Exception:
            traceback.print_exc()
            log(NAME.upper(), 'FAILED (exception in', step.__name__ + ')')
            try:
                shot('failure')
            except Exception:
                pass
            os._exit(1)
        if wait == 'again':
            return 0.5
        queue.pop(0)
        return wait or 0.2

    bpy.app.timers.register(runner, first_interval=1.5)
