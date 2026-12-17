# SPDX-License-Identifier: GPL-3.0-or-later
"""Journey: the Autopacking panel as a new user meets it. A synthetic job (6 linked copies of the
socket stand-in, 4 copies of a block), the sidebar on Bucket Packer, a screenshot before packing;
Pack (Quick), a screenshot after, and the panel's results summary must name what was packed.

    tests/journeys.sh blender packer_ui        (screenshots: $OUT/packer_ui_*.png)
"""

import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journey import STATE, area, bb, check, clear_scene, log, override, run, scene, shot, undo_push, view  # noqa: E402
import socket_part  # noqa: E402


def step_setup():
    clear_scene()
    socket_part.linked_copies(6, scale=(1.2, 1.2, 1.2), step=150.0)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(500.0, 400.0, 40.0))
    cube = bpy.context.active_object
    cube.name = 'block'
    cube.data.name = 'block'
    cube.scale = (60.0, 40.0, 25.0)
    with override():
        bpy.ops.object.transform_apply(scale=True)
    for i in range(3):
        c = cube.copy()
        c.location.x += 120.0 * (i + 1)
        scene().collection.objects.link(c)
    st = scene().bucket_builder
    st.monitor_volume = True
    st.pack_effort = 'QUICK'
    view((400, 200, 100), 1500)
    with override():
        bpy.ops.object.select_all(action='DESELECT')
    undo_push('parts made')
    return 2.0


def step_tab():
    for r in area().regions:
        if r.type == 'UI':
            r.active_panel_category = 'Bucket Packer'
    return 1.5


def step_before():
    shot('before')
    with override():
        est = bb.packing.estimate(bpy.context)
    log('estimate:', est)
    check(est is not None and est[0] > 0 and est[1] == 1, 'an estimate before packing', est)
    return 0.5


def step_presets():
    """Starter presets are in the menu; save one, change a setting, load it back; open the popover."""
    folder = bpy.utils.user_resource('SCRIPTS', path="presets/bucket_builder/packing")
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    check({'Fewest_Buckets.py', 'Print_Quality_First.py', 'Quick_Check.py'} <= set(names), 'starter presets', names)
    st = scene().bucket_builder
    st.clearance_mm = 3.5
    with override():
        r = bpy.ops.bucketbuilder.pack_preset_add(name="Journey Test")
    check(r == {'FINISHED'}, 'preset saved', r)
    path = os.path.join(folder, 'Journey_Test.py')
    check(os.path.exists(path), 'preset file written', path)
    st.clearance_mm = 7.0
    with override():
        bpy.ops.script.execute_preset(filepath=path, menu_idname="BUCKETBUILDER_PT_pack_presets")
    check(abs(st.clearance_mm - 3.5) < 1e-6, 'preset loaded back', st.clearance_mm)
    with override():
        bpy.ops.script.execute_preset(filepath=os.path.join(folder, 'Quick_Check.py'),
                                      menu_idname="BUCKETBUILDER_PT_pack_presets")
    check(st.pack_effort == 'STANDARD' and abs(st.pack_minutes - 1.5) < 1e-6, 'Quick Check preset applied (1.5 min)',
          (st.pack_effort, st.pack_minutes))
    # (#83) an unedited Quick Check of 1.16.1 or older is brought up to date; one the user edited is kept
    pk = getattr(bb, 'packing', None)
    qc = os.path.join(folder, 'Quick_Check.py')
    old = "import bpy\nst = bpy.context.scene.bucket_builder\nst.pack_effort = 'QUICK'\nst.pack_overflow = True\n"
    with open(qc, 'w', newline='\n') as f:
        f.write(old)
    if pk is not None:
        pk.install_presets()
        check("pack_minutes = 1.5" in open(qc).read(), 'an unedited old Quick Check is updated')
        with open(qc, 'w', newline='\n') as f:
            f.write(old + "st.pack_quality = 80\n")
        pk.install_presets()
        check("pack_quality = 80" in open(qc).read(), 'an edited Quick Check is kept')
        os.remove(qc)
        pk.install_presets()
        check("pack_minutes = 1.5" in open(qc).read(), 'a missing Quick Check is installed again')
    else:
        check(False, 'packing module found for the preset installer check')
    st.pack_effort = 'QUICK'                # (the pack below stays a quick one)
    st.clearance_mm = 5.0
    for r in area().regions:
        if r.type == 'UI':
            with bpy.context.temp_override(window=bpy.context.window_manager.windows[0], area=area(), region=r):
                bpy.ops.wm.call_panel(name="BUCKETBUILDER_PT_pack_presets", keep_open=True)
    return 1.0


def step_presets_shot():
    shot('presets')
    from journey import key
    key('ESC')
    return 0.5


def step_pack():
    with override():
        r = bpy.ops.bucketbuilder.pack('INVOKE_DEFAULT', selected_only=False, improve=False, fix='NONE')
    check(r == {'RUNNING_MODAL'}, 'Pack starts', r)
    STATE['pack_t'] = time.perf_counter()
    return 1.0


def step_running():
    shot('running')
    return 0.5


def step_wait():
    if bb.packing.JOB['running'] and time.perf_counter() - STATE['pack_t'] < 300:
        return 'again'
    st = scene().bucket_builder
    log('pack:', st.pack_last)
    check(st.pack_last.startswith('Packed 10 of 10'), 'all 10 parts packed', st.pack_last)
    return 2.0


def scroll_sidebar(page_steps):
    for r in area().regions:
        if r.type == 'UI':
            with bpy.context.temp_override(window=bpy.context.window_manager.windows[0], area=area(), region=r):
                for _ in range(page_steps):
                    bpy.ops.view2d.scroll_down(page=True)


def step_scroll():
    scroll_sidebar(3)
    return 1.0


def step_lock():
    with override():
        bpy.ops.bucketbuilder.pack_lock_packed()
    n = sum(o.bucket_builder_pack_lock for o in scene().objects if o.type == 'MESH')
    check(n == 10, 'Lock Packed Parts locks the 10 packed parts', n)
    with override():
        bpy.ops.bucketbuilder.pack_lock_packed(unlock=True)
    return 0.5


def step_after():
    shot('after')
    pm = bb.packing.LAST_RESULT.get('per_mesh', {})
    check(sorted(pm.values()) == [(4, 4), (6, 6)], 'packed n of m per part', pm)
    res = getattr(bb.packing, 'LAST_RESULT', None)
    if res is not None:
        check(res.get('placed') == 10 and res.get('total') == 10, 'results summary counts the parts', res)
    return 0.5


run([step_setup, step_tab, step_before, step_presets, step_presets_shot, step_pack, step_running, step_wait, step_lock, step_scroll, step_after])
