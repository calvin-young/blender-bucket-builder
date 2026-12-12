# SPDX-License-Identifier: GPL-3.0-or-later
"""Manual check (not run by journeys.sh): the Layer Density picture on the real desktop at a UI scale.

    PLOT_SCALE=1.25 REAL_DISPLAY=1 DISPLAY=:0 WAYLAND_DISPLAY=wayland-0 tests/journeys.sh blender _plot_sharp
"""
import os, sys, time, bpy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from journey import STATE, bb, check, clear_scene, log, override, run, scene, shot, view, area, win
SCALE = float(os.environ.get('PLOT_SCALE', '1.0'))

def s1():
    bpy.context.preferences.view.ui_scale = SCALE
    clear_scene()
    with override():
        for i, loc in enumerate([(60, 60, 30), (150, 60, 30), (240, 60, 30), (60, 150, 80), (150, 150, 80)]):
            bpy.ops.mesh.primitive_cube_add(size=50, location=loc)
    st = scene().bucket_builder
    st.monitor_volume = True
    st.report_density = True
    sp = area().spaces.active
    sp.show_region_ui = True
    bb.props.prefs().sidebar_tab = 'Item'     # (the tab the sidebar shows: the report there)
    # only the report panel, so the plot shows without scrolling
    for cls in list(bb.ui.CLASSES):
        if issubclass(cls, bpy.types.Panel) and cls.__name__ != 'BUCKETBUILDER_PT_report':
            try:
                bpy.utils.unregister_class(cls)
            except Exception:
                pass
    view((190, 142, 60), 900)
    return 5.0

def s2():
    reg = next(r for r in area().regions if r.type == 'UI')
    mon = bb.monitor.get(scene())
    px = (mon.report.pixels or {}).get('profile')
    log('UI region', reg.width, 'picture', None if px is None else px.shape, 'sizes', bb.figure.sizes(), 'scale', bb.figure.ui_scale())
    shot(f'scale{SCALE}')
    STATE['px'] = px
    return 0.5

run([s1, s2])
