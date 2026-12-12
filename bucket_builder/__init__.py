# SPDX-License-Identifier: GPL-3.0-or-later
"""Bucket Builder: live collision, clearance and build-volume monitor for
3D-print build preparation (aimed at HP Multi Jet Fusion nesting)."""

bl_info = {
    "name": "Bucket Builder",
    "author": "Calvin Young and contributors",
    "version": (1, 4, 0),
    "blender": (4, 2, 0),
    "location": "3D Viewport > Sidebar > Bucket",
    "description": "Live collision, clearance and build-volume monitor for 3D-print build preparation",
    "category": "3D View",
}

if "bpy" in locals():
    # "Reload Scripts": refresh sub-modules, dependencies first
    import importlib
    for _name in ("core.tritri", "core.arena", "core.bvh", "core.narrow", "core.world", "core",
                  "pack.meshio", "pack.metrics", "pack.plot", "pack.voxel", "pack.problem",
                  "pack.bucket", "pack.greedy", "props", "buckets", "icons", "report", "monitor", "overlay", "ops",
                  "arrange", "pack.match", "swap", "packing", "parttools", "ui"):
        importlib.reload(importlib.import_module("." + _name, __package__))

import bpy

from . import arrange, buckets, compare, export, icons, labels, monitor, ops, overlay, packing, parttools, props, repair, swap, ui  # noqa: F401  (export, repair: in tests)


def _seed_later():
    try:
        props.seed_profiles(props.prefs())
    except Exception:
        pass
    # scenes that are open while an earlier version is replaced by this one
    monitor.migrate_scenes()
    return None


def register():
    props.register()
    buckets.register()
    icons.register()
    ops.register()
    packing.register()
    compare.register()
    arrange.register()
    parttools.register()
    swap.register()
    labels.register()
    ui.register()
    overlay.register()
    monitor.register()
    # the preferences of a freshly enabled add-on, and the scenes, are not
    # reachable inside register()
    # (persistent: Blender started with a file loads it before the timer is due)
    bpy.app.timers.register(_seed_later, first_interval=0.2, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_seed_later):
        bpy.app.timers.unregister(_seed_later)
    monitor.unregister()
    overlay.unregister()
    ui.unregister()
    labels.unregister()
    swap.unregister()
    parttools.unregister()
    arrange.unregister()
    compare.unregister()
    packing.unregister()
    ops.unregister()
    icons.unregister()
    buckets.unregister()
    props.unregister()
