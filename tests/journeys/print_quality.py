# SPDX-License-Identifier: GPL-3.0-or-later
"""Journey: print-quality notes as a user sees them (the owner's notes on 1.9.3).

Two plates tilted a few degrees (stair-stepping) in the bucket and one staged beside it, the build check
and Evaluate Density on: one Problems row per part and defect (not one per face); a click on a row selects
its part; in local view the hidden plates' faces and stair lines aren't drawn; the staged plate gets no
notes at all; Stair-Stepping Lines are on by default; the packer tab shows the build check's Clearance
and Wall Gap (one setting each) and Time in minutes; undo / redo.

    tests/journeys.sh <blender> print_quality
"""

import math
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journey import (STATE, bb, check, clear_scene, key, log, override, run, scene, shot,  # noqa: E402
                     undo_push, view)

monitor, overlay, props = bb.monitor, bb.overlay, bb.props


def plate(name, loc):
    with override():
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc, rotation=(math.radians(4), 0, 0))
    o = bpy.context.active_object
    o.name = name
    o.scale = (80, 60, 6)
    with override():
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    # two separate stair-stepping faces on the same part: its top, and a second shelf
    return o


def step_setup():
    clear_scene()
    plate('plate-001', (120, 100, 40))
    plate('plate-002', (260, 180, 40))
    plate('plate-003', (700, 100, 40))                 # staged beside the bucket
    st = scene().bucket_builder
    check(st.show_stairs, 'Stair-Stepping Lines are on by default')
    check(abs(st.wall_clearance_mm - 2.0) < 1e-6, 'Wall Gap is 2 mm by default', st.wall_clearance_mm)
    st.monitor_volume = True
    st.detect_collisions = True
    st.report_density = True
    st.check_quality = True
    view((300, 142, 60), 1100)
    undo_push('plates')
    return 6.0


def pq_rows():
    mon = monitor.get(scene())
    return [p for p in mon.problems() if p['kind'] == 'PQ'] if mon else []


def step_rows():
    rows = pq_rows()
    log('PQ rows:', [(p['names'][0], p['pq']) for p in rows])
    keys = [(p['names'], p['rule']) for p in rows]
    check(rows and len(keys) == len(set(keys)), 'one row per part and defect', keys)
    check(not any('plate-003' in p['names'] for p in rows), 'the staged plate gets no notes')
    mon = monitor.get(scene())
    check(not any(mon.name_of(s) == 'plate-003' for s, _t, _f in mon.mesh_issues()), 'nor mesh warnings')
    STATE['rows'] = rows
    return 0.3


def step_click():
    mon = monitor.get(scene())
    problems = mon.problems()
    i = next(i for i, p in enumerate(problems) if p['kind'] == 'PQ' and p['names'][0] == 'plate-002')
    with override():
        bpy.ops.object.select_all(action='DESELECT')
        bpy.context.window_manager.bucket_builder_row = i        # (what a click on the row does)
    sel = [o.name for o in bpy.context.selected_objects]
    check(sel == ['plate-002'], 'a click on its row selects the part', sel)
    shot('1_row_clicked')
    return 0.3


def step_local():
    scene().bucket_builder.show_stairs = False      # (with the lines off, the faces are shaded)
    STATE['all'] = [q['a'] for q in overlay.pq_drawn(monitor.get(scene()))]
    with override():
        bpy.ops.view3d.localview(frame_selected=False)
    return 1.0


def step_local_check():
    mon = monitor.get(scene())
    st = scene().bucket_builder
    only = {s for s in mon.world._slot_of.values() if mon.name_of(s) == 'plate-002'}
    check(len(only) == 1, 'local view shows one part', len(only))
    drawn = overlay.pq_drawn(mon, only)
    check(drawn and all(q['a'] == 'plate-002' for q in drawn) and 'plate-001' in STATE['all'],
          'in local view only its part\'s faces are shaded', ([q['a'] for q in drawn], STATE['all']))
    st.show_stairs = True
    check(not [q for q in overlay.pq_drawn(mon) if q.get('kind') == 'shallow'],
          'with Stair-Stepping Lines on, stair-stepping faces aren\'t filled')
    shot('2_local_view')
    with override():
        bpy.ops.view3d.localview(frame_selected=False)
    return 0.5


def step_defects():
    st = scene().bucket_builder
    st.pq_show = {'up', 'close', 'wall'}               # (Stair-Stepping unticked in Part Quality > Show)
    return 0.6


def step_defects_after():
    st = scene().bucket_builder
    check(not [p for p in pq_rows() if p['pq'] == 'Stair-Stepping'], 'an unticked defect is not listed')
    st.pq_show = {'up', 'shallow', 'close', 'wall'}
    # stair lines are hidden where the viewport clips (Crosscut's section, Alt+B)
    import numpy as np
    pos = np.array([[0, 0, 0], [1, 0, 0], [0, 0, 5], [1, 0, 5]], np.float32)
    kept = overlay._clip_segments(pos, np.array([[0.0, 0.0, -1.0, 2.0]]))      # keep z <= 2
    check(len(kept) == 2 and kept[:, 2].max() == 0.0, 'stair lines past a clipping plane are dropped')
    return 0.6


def step_packer_tab():
    st = scene().bucket_builder
    st.clearance_mm = 4.0
    check(bb.packing.pack_gaps(st, margin=False) == (4.0, st.wall_clearance_mm), 'the packer uses the same Clearance')
    st.pack_minutes = 10.0
    check(abs(st.pack_time - 600.0) < 1e-6, 'Time is in minutes (10 min = 600 s)', st.pack_time)
    undo_push('settings')
    key('Z', ctrl=True)
    return 1.0


def step_undo():
    st = scene().bucket_builder
    check(abs(st.clearance_mm - 4.0) > 1e-6 or abs(st.pack_minutes - 10.0) > 1e-6, 'undo takes the settings back')
    key('Z', ctrl=True, shift=True)
    return 1.0


def step_end():
    st = scene().bucket_builder
    check(abs(st.clearance_mm - 4.0) < 1e-6 and abs(st.pack_minutes - 10.0) < 1e-6, 'redo brings them again')
    return 0.2


run([step_setup, step_rows, step_click, step_local, step_local_check, step_defects, step_defects_after, step_packer_tab, step_undo, step_end])
