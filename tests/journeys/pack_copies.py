# SPDX-License-Identifier: GPL-3.0-or-later
"""Journey: 9 linked copies of a socket-like part, default settings, Pack From Scratch (the button),
wait, everything placed; then box-select the parts of one bucket and check that bucket becomes the
active one (and the snap target); Ctrl+Z / Ctrl+Shift+Z through it; no outline of a bucket that
doesn't exist. (1.9.1: "fit 0 parts" at once, a ghost bucket outline, box selection not followed.)

    tests/gui_on_xvfb.sh <blender> <out> journeys/pack_copies.py
"""

import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journey import (FAILS, STATE, bb, check, drag, key, log, override, run, scene, shot,  # noqa: E402,F401
                     undo_push, view, at_screen, clear_scene)
import socket_part  # noqa: E402

N = int(os.environ.get('JOURNEY_N', '9'))
SCALE = tuple(float(v) for v in os.environ.get('JOURNEY_SCALE', '1.4,1.4,1.4').split(','))


def parts():
    return sorted((o for o in scene().objects if o.type == 'MESH' and not bb.arrange.is_helper(o)),
                  key=lambda o: o.name)


def step_setup():
    clear_scene()
    objs = socket_part.linked_copies(N, scale=SCALE, step=130.0 * max(SCALE))
    if os.environ.get('JOURNEY_STACKED'):
        for o in objs:                          # copies made in place (Alt+D, Esc), inside the bucket
            o.location = (190.0, 142.0, 80.0 * max(SCALE))
    st = scene().bucket_builder
    st.monitor_volume = True                    # (the owner works with the build check on)
    st.snap_to_volume = True                    # (and Snap to Build Volume on)
    view((400, 200, 100), 1400)
    undo_push('parts made')
    return 1.0


def step_pack():
    with override():
        bpy.ops.object.select_all(action='DESELECT')       # nothing selected: "Pack From Scratch"
        r = bpy.ops.bucketbuilder.pack('INVOKE_DEFAULT', selected_only=False, improve=False, fix='NONE')
    check(r == {'RUNNING_MODAL'}, 'Pack From Scratch starts', r)
    STATE['pack_t'] = time.perf_counter()
    return 1.0


def step_wait():
    if bb.packing.JOB['running'] and time.perf_counter() - STATE['pack_t'] < 900:
        return 'again'
    st = scene().bucket_builder
    log('pack:', st.pack_last, '| buckets', len(st.buckets))
    check(st.pack_last.startswith(f'Packed {N} of {N}'), f'all {N} copies packed', st.pack_last)
    return 1.0


def placed():
    st = scene().bucket_builder
    out = {}
    for o in parts():
        i = bb.buckets.bucket_of(scene(), o)
        out.setdefault(0 if i is None else i, []).append(o)
    return st, out


def step_after_pack():
    st, by = placed()
    n = max(1, len(st.buckets))
    check(set(by) <= set(range(n)), 'every part is in a bucket that exists', sorted(by))
    helper = [o for o in scene().objects if bb.arrange.is_helper(o)]
    lo, hi = bb.buckets.box_mm(st, st.bucket_live)
    for h in helper:
        corners = [h.matrix_world @ v.co for v in h.data.vertices]
        xs = [c.x for c in corners]
        check(abs(min(xs) - lo[0]) < 0.05 and abs(max(xs) - hi[0]) < 0.05,
              'the snap wireframe sits on the active bucket',
              (min(xs), max(xs), float(lo[0]), float(hi[0])))
    view((380, 142, 100), 1500, (0.0, -0.0001, 1.0))              # from above, both buckets
    shot('1_packed')
    return 0.3


def step_box_select():
    """Box-select the parts of the last bucket (the active object stays where it was)."""
    st, by = placed()
    last = max(by)
    STATE['target'] = last
    lo, hi = bb.buckets.box_mm(st, last)
    view(tuple((lo + hi) / 2), 1.6 * float(max(hi - lo)))      # the user looks at that bucket
    return 0.6


def step_box_drag():
    st, by = placed()
    last = STATE['target']
    pts = [at_screen(o.matrix_world.translation) for o in by[last]]
    x0, y0 = min(p[0] for p in pts) - 40, min(p[1] for p in pts) - 40
    x1, y1 = max(p[0] for p in pts) + 40, max(p[1] for p in pts) + 40
    with override():
        bpy.ops.object.select_all(action='DESELECT')
    act = by[min(by)][0]
    bpy.context.view_layer.objects.active = act               # active elsewhere, as after a click
    drag(x0, y0, x1, y1)
    return 1.0


def step_after_box():
    st, by = placed()
    sel = [o for o in parts() if o.select_get()]
    check(sel and all(bb.buckets.bucket_of(scene(), o) in (STATE['target'], None if STATE['target'] == 0 else -1)
                      for o in sel), 'the box selected that bucket\'s parts', [o.name for o in sel])
    if len(st.buckets) > 1:
        check(st.bucket_live == STATE['target'], 'the active bucket follows the box selection',
              (st.bucket_live, STATE['target']))
    lo, hi = bb.buckets.box_mm(st, st.bucket_live)
    for h in [o for o in scene().objects if bb.arrange.is_helper(o)]:
        xs = [(h.matrix_world @ v.co).x for v in h.data.vertices]
        check(abs(min(xs) - lo[0]) < 0.05, 'Snap to Build Volume snaps to that bucket now',
              (min(xs), float(lo[0])))
    shot('2_box_selected')
    return 0.3


def step_undo():
    STATE['n_buckets'] = len(scene().bucket_builder.buckets)
    for _ in range(3):
        key('Z', ctrl=True)
    return 1.5


def step_redo():
    for _ in range(3):
        key('Z', ctrl=True, shift=True)
    return 1.5


def step_end():
    st, by = placed()
    check(len(st.buckets) == STATE['n_buckets'], 'undo and redo bring the buckets back', len(st.buckets))
    shot('3_after_undo_redo')
    return 0.2


run([step_setup, step_pack, step_wait, step_after_pack, step_box_select, step_box_drag, step_after_box,
     step_undo, step_redo, step_end])
