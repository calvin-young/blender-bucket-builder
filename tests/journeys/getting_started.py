# SPDX-License-Identifier: GPL-3.0-or-later
"""Journey: docs/GETTING_STARTED.md's five steps on synthetic parts, with its screenshots: parts laid out
beside the bucket, rules and quantities in the part list, Pack, the result and the build check."""

import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journey import STATE, area, bb, check, clear_scene, log, override, run, scene, shot, undo_push, view  # noqa: E402
import socket_part  # noqa: E402


def tab(name):
    for r in area().regions:
        if r.type == 'UI':
            r.active_panel_category = name


def scroll(n):
    for r in area().regions:
        if r.type == 'UI':
            with bpy.context.temp_override(window=bpy.context.window_manager.windows[0], area=area(), region=r):
                for _ in range(n):
                    bpy.ops.view2d.scroll_down(page=True)


def step_setup():
    clear_scene()
    socket_part.linked_copies(6, scale=(1.2, 1.2, 1.2), step=0.0, start=(150.0, 140.0, 60.0))
    with override():
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(150.0, 140.0, 60.0))
    cube = bpy.context.active_object
    cube.name = cube.data.name = 'block'
    cube.scale = (60.0, 40.0, 25.0)
    with override():
        bpy.ops.object.transform_apply(scale=True)
    st = scene().bucket_builder
    st.monitor_volume = st.detect_collisions = True
    st.pack_effort = 'QUICK'
    view((420, 200, 80), 1300)
    undo_push('imported')
    return 1.5


def step_layout():
    tab('Bucket Packer')
    with override():
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.bucketbuilder.grid_beside()
        bpy.ops.object.select_all(action='DESELECT')
    return 1.5


def step_layout_shot():
    shot('1_layout')
    blk = bpy.data.meshes['block']
    blk.bucket_builder_pack_count = 'AT_LEAST'
    blk.bucket_builder_pack_min = 4
    blk.bucket_builder_pack_mode = 'Z'
    scroll(2)
    return 1.5


def step_rules_shot():
    shot('2_rules')
    with override():
        r = bpy.ops.bucketbuilder.pack('INVOKE_DEFAULT', selected_only=False, improve=False, fix='NONE')
    check(r == {'RUNNING_MODAL'}, 'Pack starts', r)
    STATE['t'] = time.perf_counter()
    return 1.0


def step_wait():
    if bb.packing.JOB['running'] and time.perf_counter() - STATE['t'] < 300:
        return 'again'
    st = scene().bucket_builder
    log('pack:', st.pack_last)
    check(st.pack_last.startswith('Packed 10 of 10'), '6 sockets and 4 blocks packed', st.pack_last)
    scroll(3)
    return 2.0


def step_packed_shot():
    shot('3_packed')
    tab('Bucket Monitor')
    return 2.0


def step_check_shot():
    shot('4_check')
    return 0.5


run([step_setup, step_layout, step_layout_shot, step_rules_shot, step_wait, step_packed_shot, step_check_shot])
