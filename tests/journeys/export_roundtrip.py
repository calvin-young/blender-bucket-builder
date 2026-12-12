# SPDX-License-Identifier: GPL-3.0-or-later
"""Journey: docs/GETTING_STARTED.md step 5. Pack a synthetic bucket, File > Export > 3MF (the 3MF add-on,
installed by journeys.sh) with the packed parts selected, remove them, import the file: the same number of
parts in the same places, and the build check is clean. Skipped (passes, with a note) without the add-on."""

import os
import sys
import tempfile
import time

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journey import STATE, bb, check, clear_scene, log, override, run, scene, undo_push, view  # noqa: E402
import socket_part  # noqa: E402


def parts():
    return [o for o in scene().objects if o.type == 'MESH' and not bb.arrange.is_helper(o)]


def centers():
    out = []
    for o in parts():
        P = np.array([o.matrix_world @ v.co for v in o.data.vertices])
        out.append(tuple(np.round((P.min(0) + P.max(0)) / 2, 2)))
    return sorted(out)


def step_setup():
    clear_scene()
    socket_part.linked_copies(6, scale=(1.2, 1.2, 1.2))
    st = scene().bucket_builder
    st.monitor_volume = st.detect_collisions = True
    st.pack_effort = 'QUICK'
    view((300, 200, 80), 1300)
    undo_push('parts')
    with override():
        bpy.ops.object.select_all(action='DESELECT')
        r = bpy.ops.bucketbuilder.pack('INVOKE_DEFAULT', selected_only=False, improve=False, fix='NONE')
    check(r == {'RUNNING_MODAL'}, 'Pack starts', r)
    STATE['t'] = time.perf_counter()
    return 1.0


def step_wait():
    if bb.packing.JOB['running'] and time.perf_counter() - STATE['t'] < 300:
        return 'again'
    check(scene().bucket_builder.pack_last.startswith('Packed 6 of 6'), 'packed', scene().bucket_builder.pack_last)
    return 1.0


def step_export():
    if not hasattr(bpy.ops.export_mesh, 'threemf'):
        log('3MF add-on not installed: export round trip skipped')
        STATE['skip'] = True
        return 0.1
    STATE['before'] = centers()
    path = os.path.join(tempfile.mkdtemp(), 'bucket-01.3mf')
    with override():
        for o in parts():
            o.select_set(True)
        r = bpy.ops.export_mesh.threemf(filepath=path, use_selection=True, export_as='PRINT_FILE')
    check(r == {'FINISHED'} and os.path.getsize(path) > 0, 'File > Export > 3MF', r)
    with override():
        bpy.ops.object.delete()
        r = bpy.ops.import_mesh.threemf(filepath=path)
    check(r == {'FINISHED'}, 'File > Import > 3MF', r)
    return 4.0


def step_check():
    if STATE.get('skip'):
        return 0.1
    after = centers()
    log('parts:', len(STATE['before']), '->', len(after))
    check(len(after) == len(STATE['before']), 'same number of parts after the round trip', len(after))
    if len(after) == len(STATE['before']):
        d = np.abs(np.array(after) - np.array(STATE['before'])).max()
        check(d < 0.05, 'parts in the same places (mm)', d)
    mon = bb.monitor.get(scene())
    s = mon.status() if mon else {}
    if mon is not None and (s.get('busy') or s.get('pending')) and time.perf_counter() - STATE['t'] < 400:
        return 'again'
    rows = [p for p in mon.problems() if not p.get('ignored')] if mon else ['no monitor']
    check(not rows, 'the build check is clean after re-import', [(p['kind'], p['a']) for p in rows][:5])
    return 0.5


run([step_setup, step_wait, step_export, step_check])
