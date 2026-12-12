# SPDX-License-Identifier: GPL-3.0-or-later
"""Sidebar panels (3D Viewport > Sidebar > Bucket), and the few places outside
the sidebar where an object can be left out of the checks.

    Bucket Builder        how the build stands, and the list of problems
    Collision Detection   its switch and settings; which parts are checked
    Build Volume          its switch, the printer, the wall gap
    Build Report          density, packed height, layer profile
    Options               what is drawn, performance, units
    Export                (to come)
"""

import bpy
from bpy.types import Operator, Panel, UIList
from bl_operators.presets import AddPresetBase
from bl_ui.utils import PresetPanel

from . import figure, icons, monitor, ops, overlay, packing, parttools, props, report
from .pack import multi, plot

LIST_ROWS = 10
IGNORED_ROWS = 12
TAB_WIDTH = 0.3       # of the color tab of a row in the list of problems, in interface units

# the icon of every tone of overlay.summary: (ours, Blender's if ours could not be made)
_TONE_ICON = {'fail': ('cross', 'CANCEL'), 'out': ('box', 'SHADING_BBOX'), 'warn': ('warn', 'ERROR'),
              'wall': ('gap', 'SHADING_BBOX'), 'ok': ('ok', 'CHECKMARK'), 'note': ('note', 'INFO'),
              'dim': ('dot', 'DOT'), '': (None, 'BLANK1'), 'printer': (None, 'BLANK1'),
              'view': (None, 'VIEWZOOM'), 'staged': ('box', 'SHADING_BBOX')}
# The list of problems has Blender's own icons, in the color of its text: a
# colored icon on every row was too loud.  The color of a kind is a slim
# tab at the left end of its row (see props._tab).
_KIND_ICON = {'PARTIAL': 'SHADING_BBOX', 'OUTSIDE': 'SHADING_BBOX', 'COLLIDE': 'CANCEL',
              'CLEAR': 'ERROR', 'WALL': 'OBJECT_HIDDEN', 'MESH': 'MESH_DATA', 'PQ': 'INFO'}
_KIND_TAB = {'PARTIAL': 'tab_outside', 'OUTSIDE': 'tab_outside', 'COLLIDE': 'tab_collision',
             'CLEAR': 'tab_clearance', 'WALL': 'tab_wall', 'MESH': 'tab_clearance', 'PQ': 'tab_quality'}
ISOLATE_ICON = 'VIEWZOOM'


def _icon(tone):
    """Keyword arguments that give a label or a button the icon of a tone."""
    name, fallback = _TONE_ICON[tone]
    value = icons.get(name) if name else 0
    return {'icon_value': value} if value else {'icon': fallback}


class _Base:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Bucket Monitor"


def _split(layout):
    col = layout.column(align=True)
    col.use_property_split = True
    col.use_property_decorate = False
    return col


def _limit(layout, data, switch, value):
    """A check that has a distance: the checkbox with its name at the left
    edge, as every other checkbox of the sidebar, and the distance beside it."""
    row = layout.row(align=True)
    row.prop(data, switch)
    sub = row.row(align=True)
    sub.ui_units_x = 3.2
    sub.active = getattr(data, switch)
    sub.prop(data, value, text="")


def _big(layout, data, prop, text):
    """One of the two main switches: a large button with an eye."""
    row = layout.row()
    row.scale_y = 1.6
    row.prop(data, prop, toggle=True, text=text,
             icon='HIDE_OFF' if getattr(data, prop) else 'HIDE_ON')


# ---------------------------------------------------------------------------
# Bucket Builder
# ---------------------------------------------------------------------------

class BUCKETBUILDER_PT_main(_Base, Panel):
    bl_label = "Bucket Builder"
    bl_idname = "BUCKETBUILDER_PT_main"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        mon = monitor.get(scene)
        from . import buckets
        buckets.draw_list(layout, context)      # (several buckets: which one is checked)

        # the master switch of the three checks below (the owner, 2026-12-01): lit while any is on, as
        # Select All's toggle (a click then switches all off); "2 of 3" says when only some are
        st_ = props.settings(scene)
        state = ops.monitor_state(st_)
        n_on = sum(bool(getattr(st_, k)) for k in ops.MONITOR_SWITCHES)
        row = layout.row()
        row.scale_y = 1.6
        row.operator("bucketbuilder.status", depress=state != 'OFF',
                     text="Bucket Monitoring" if state != 'MIXED' else "Bucket Monitoring (%d of 3)" % n_on)

        status = mon.status() if mon is not None else None
        local = overlay.local_count(context, mon) if mon is not None else None
        state, rows = overlay.summary(overlay._with_packer(status), local)
        box = layout.box()
        col = box.column(align=True)
        # (The color of a line is in its icon.  A panel's text can be made
        # red and nothing else, and one red line among white ones looked like
        # a mistake: so all of them are plain.)
        for text, tone in rows:
            col.label(text=text, **_icon(tone))
        off = status.get('scale_off') if status else None
        if off:
            # parts that look imported in the wrong unit: the fix, one click (the owner, 2026-11-23)
            op = box.operator("bucketbuilder.fix_scale", icon='FULLSCREEN_ENTER',
                              text="Scale \u00d71000" if off[0] > 1 else "Scale \u00f71000")
            op.factor, op.names = off[0], "\n".join(off[1])
        if status and status.get('touching'):
            row = box.row(align=True)
            row.operator("bucketbuilder.move_inside", text="Nudge All Inside", icon='ARROW_LEFTRIGHT').selected_only = False
            row.operator("bucketbuilder.move_inside", text="Nudge Selected", icon='RESTRICT_SELECT_OFF').selected_only = True
        if status and status.get('printer'):
            col.label(text=status['printer'], icon='INFO')
        last = props.settings(scene).last_message
        if last:
            # the last result line, where it isn't missed (the owner, 2026-11-24)
            _wrapped(box.column(align=True), last, 'TIME')
        if mon is not None and mon.error:
            col.label(text=mon.error[:60], icon='INFO')


def _mm(pr):
    """A distance for the list: "3.0 mm", with two decimals under a millimeter ("~": not measured exactly)."""
    d = pr['dist_mm']
    return f"{'~' if pr['approx'] else ''}{d:.1f} mm" if d >= 0.995 else \
        f"{'~' if pr['approx'] else ''}{d:.2f} mm"


def problem_text(pr):
    """One problem as a line of the list.  A distance comes first, so that
    down the list one sees at a glance how many there are and how bad."""
    if pr['kind'] == 'CLEAR':
        return f"{_mm(pr)}  {pr['a']} and {pr['b']}"
    if pr['kind'] == 'COLLIDE':
        if pr['inside'] == 1:
            return f"{pr['a']} inside {pr['b']}"
        if pr['inside'] == 2:
            return f"{pr['b']} inside {pr['a']}"
        return f"{pr['a']} hits {pr['b']}"
    if pr['kind'] == 'WALL':
        return f"{_mm(pr)}  {pr['a']} to a wall"
    if pr['kind'] == 'PQ':
        return f"{pr['a']} and {pr['b']}: {pr['pq']}" if pr['b'] else f"{pr['a']}: {pr['pq']}"
    if pr['kind'] == 'MESH':
        return f"{pr['a']}: {pr['mesh']}"
    if pr['kind'] == 'PARTIAL':
        if pr.get('touch'):
            return f"{pr['a']} touching {pr['touch']}"
        return f"{pr['a']} partly outside"
    return f"{pr['a']} outside"


_PACK_COUNT = {}        # mesh pointer -> (copies to pack, a name to show), filled by filter_items


class BUCKETBUILDER_UL_pack_parts(UIList):
    """The parts the packer will pack, one row per mesh (copies of a mesh are
    one row): how many, how they may turn, whether they are essential.  The
    list is bpy.data.meshes, filtered to those of the parts to pack."""
    bl_idname = "BUCKETBUILDER_UL_pack_parts"

    def filter_items(self, context, data, propname):
        meshes = getattr(data, propname)
        sel = [o for o in context.selected_objects if o.type == 'MESH']
        move, _ = packing.candidates(context, bool(sel))
        _PACK_COUNT.clear()
        for o in move:
            k = o.data.as_pointer()
            n, name = _PACK_COUNT.get(k, (0, o.name))
            _PACK_COUNT[k] = (n + 1, min(name, o.name))
        flags = [self.bitflag_filter_item if m.as_pointer() in _PACK_COUNT else 0 for m in meshes]
        order = sorted(range(len(meshes)), key=lambda j: (-_PACK_COUNT.get(meshes[j].as_pointer(), (0, ''))[0],
                                                          meshes[j].name))
        new = [0] * len(meshes)
        for pos, j in enumerate(order):
            new[j] = pos
        return flags, new

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0,
                  flt_flag=0):
        n, name = _PACK_COUNT.get(item.as_pointer(), (0, item.name))
        # one line per part, readable in a narrow sidebar (the full settings are under the list):
        # name and copies, how it may turn, how many to pack, must fit first
        st = props.settings(context.scene)
        row = layout.row(align=True)
        row.label(text="%s  \u00d7 %d" % (name, n), icon='MESH_DATA')
        mode = item.bucket_builder_pack_mode
        r = row.row(align=True)
        r.ui_units_x = 3.2
        r.active = mode != 'DEFAULT'          # gray: the bucket's (or collection's) rule
        r.label(text=_ROT_SHORT.get(mode if mode != 'DEFAULT' else st.pack_mode, "Free"))
        count = item.bucket_builder_pack_count
        r = row.row(align=True)
        r.ui_units_x = 2.6
        r.active = count != 'COPIES'
        got = _last_counts(context).get(item.as_pointer())
        if got is not None and got[0] < got[1]:
            r.alert = True
            r.active = True
            r.label(text="%d/%d" % got)
            row.prop(item, "bucket_builder_pack_essential", text="", icon='SOLO_ON' if item.bucket_builder_pack_essential
                     else 'SOLO_OFF', emboss=False)
            return
        r.label(text={'COPIES': "%d" % n, 'AT_LEAST': "\u2265 %d" % item.bucket_builder_pack_min,
                      'FILL': "Fill"}[count])
        row.prop(item, "bucket_builder_pack_essential", text="", icon='SOLO_ON' if item.bucket_builder_pack_essential
                 else 'SOLO_OFF', emboss=False)


def _last_counts(context):
    """{mesh pointer: (packed, to pack)} of the last pack, while its result is the one shown."""
    res = packing.LAST_RESULT
    st = props.settings(context.scene)
    if res and res.get('scene') == context.scene.name and st.pack_last.startswith(res.get('msg', '\0')):
        return res.get('per_mesh', {})
    return {}


def _selected_names(context):
    return {o.name for o in context.selected_objects}


class BUCKETBUILDER_UL_problems(UIList):
    """The list of problems.  Blender's own list widget: text at the left,
    the row one is at lit, a scroll bar when there are many.  Its rows come
    from the monitor, not from the collection it is given (see props.ensure_rows)."""
    bl_idname = "BUCKETBUILDER_UL_problems"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0,
                  flt_flag=0):
        scene = context.scene
        mon = monitor.get(scene)
        problems = mon.problems() if mon is not None else ()
        if index >= len(problems):
            return
        pr = problems[index]
        st = props.settings(scene)
        p = props.prefs(context)
        ignored = pr['ignored']
        row = layout.row(align=True)
        if p is not None:
            # the color the problem has in the viewport (gray: ignored)
            tab = row.row(align=True)
            tab.ui_units_x = TAB_WIDTH
            tab.enabled = False
            tab.prop(p, 'tab_ignored' if ignored else _KIND_TAB[pr['kind']], text="")
        # the problem itself: a click on the row goes there.  Grayed when it is ignored.
        sub = row.row(align=True)
        sub.active = not ignored
        # a row about a part that is selected in the viewport carries the selection's arrow
        sel = _selected_names(context)
        picked = any(n in sel for n in pr['names'])
        sub.label(text=problem_text(pr), icon=_KIND_ICON[pr['kind']])
        if picked:
            row.label(text="", icon='RESTRICT_SELECT_OFF')
        # ... and its three buttons: on its own, ignore, ignore for good
        local = getattr(context.space_data, 'local_view', None) is not None
        alone = st.isolate and local and index == mon.active_index(st)
        names = pr['names']
        if pr['kind'] == 'MESH' and pr.get('fix'):
            # every mesh warning has its repair (the owner, 2026-11-30); the tooltip says what it does
            row.operator("bucketbuilder.repair_mesh", text="", icon='TOOL_SETTINGS').name = pr['a']
        if pr['kind'] in ('PQ', 'MESH'):
            return                                  # (about the part itself: nothing to ignore between parts)
        for idname, icon_name, down, lock in (
                ("bucketbuilder.isolate_problem", ISOLATE_ICON, alone, None),
                ("bucketbuilder.ignore_problem", 'HIDE_ON' if ignored else 'HIDE_OFF',
                 bool(ignored), False),
                ("bucketbuilder.ignore_problem", 'LOCKED' if ignored == 2 else 'UNLOCKED',
                 ignored == 2, True)):
            op = row.operator(idname, text="", icon=icon_name, depress=down)
            op.kind = pr['key'][0]
            op.a, op.b = names
            if lock is not None:
                op.lock = lock

    def filter_items(self, context, data, propname):
        # as many rows as there are problems, in their order
        rows = getattr(data, propname)
        mon = monitor.get(context.scene)
        n = len(mon.problems()) if mon is not None else 0
        show = self.bitflag_filter_item
        return [show if i < n else 0 for i in range(len(rows))], []

    def draw_filter(self, context, layout):
        pass                      # (nothing to search by: the rows have no names of their own)


class BUCKETBUILDER_PT_problems(_Base, Panel):
    bl_label = "Problems"
    bl_idname = "BUCKETBUILDER_PT_problems"
    bl_parent_id = "BUCKETBUILDER_PT_main"

    @classmethod
    def poll(cls, context):
        return monitor.get(context.scene) is not None

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        st = props.settings(scene)
        mon = monitor.get(scene)
        problems = mon.problems() if mon is not None else []
        n = len(problems)

        # previous | on its own | next.  (A button has its icon before its
        # text, so the two arrows are text: the same triangles, on the outside.)
        row = layout.row(align=True)
        sub = row.row(align=True)
        sub.enabled = n > 0
        op = sub.operator("bucketbuilder.step_problem", text="\u25c0  Previous")
        op.direction = -1
        # going to a problem then shows its parts on their own (local view)
        row.operator("bucketbuilder.isolate", text="", depress=st.isolate, icon=ISOLATE_ICON)
        row.operator("bucketbuilder.xray", text="", depress=context.window_manager.bucket_builder_xray,
                     icon='XRAY')
        sub = row.row(align=True)
        sub.enabled = n > 0
        op = sub.operator("bucketbuilder.step_problem", text="Next  \u25b6")
        op.direction = 1
        if n == 0:
            layout.label(text="Nothing to fix", **_icon('ok'))
        else:
            wm = context.window_manager
            layout.template_list("BUCKETBUILDER_UL_problems", "", wm, "bucket_builder_rows",
                                 wm, "bucket_builder_row", rows=max(2, min(n, LIST_ROWS)),
                                 maxrows=LIST_ROWS, sort_lock=True)
        entries = len(st.ignored_problems)
        if entries:
            # (also with nothing in the list: a lock on two parts that are
            # apart just now is still there, and must be seen to be)
            k = sum(1 for pr in problems if pr['ignored'])
            row = layout.row()
            row.label(text=f"{k} ignored" + (f", {entries - k} not in the list" if entries > k else ""),
                      **_icon('note'))
            row.operator("bucketbuilder.count_all_problems")


# ---------------------------------------------------------------------------
# Collision Detection
# ---------------------------------------------------------------------------

class BUCKETBUILDER_PT_quality(_Base, Panel):
    bl_label = "Part Quality"
    bl_idname = "BUCKETBUILDER_PT_quality"

    def draw(self, context):
        # its own pane, beside the build volume and collisions: the switch, which defects are shown,
        # the stair lines, the thresholds (the owner, 2026-12-10)
        layout = self.layout
        st = props.settings(context.scene)
        _big(layout, st, "check_quality", "Evaluate Part Quality")
        body = layout.column()
        body.active = st.check_quality
        if st.check_quality and not props.active(st):
            body.label(text="Turn on a check above: it reads the parts", icon='INFO')
        row = body.row(align=True)
        row.label(text="Show")
        row.operator("bucketbuilder.pq_legend", text="", icon='QUESTION', emboss=False)
        col = body.column(align=True)
        col.prop(st, "pq_show", expand=True)
        col = body.column(align=True)
        sub = col.row(align=True)
        sub.active = 'shallow' in st.pq_show
        sub.prop(st, "show_stairs", text="Stair-Stepping Lines")
        sub = col.row(align=True)
        sub.active = st.show_stairs and 'shallow' in st.pq_show
        sub.prop(st, "stair_spacing_mm")
        col = body.column(align=True)
        col.label(text="Material and Mode")
        col.prop(st, "pq_pa12w")
        col.prop(st, "pq_5200_balanced")
        header, sub = body.panel("bucketbuilder_pq_thresholds", default_closed=True)
        header.label(text="Thresholds")
        if sub is not None:
            col = sub.column(align=True)
            col.use_property_split = True
            col.use_property_decorate = False
            col.prop(st, "pq_capillary_deg", text="Capillary Defect \u00b0")
            col.prop(st, "pq_stair_deg", text="Stair-Stepping \u00b0")
            col.prop(st, "pq_near_mm", text="Elephant Skin mm")
            col.prop(st, "pq_min_area_mm2", text="Large Faces mm\u00b2")
            sub2 = col.row()
            sub2.active = st.pq_5200_balanced
            sub2.prop(st, "pq_vertical_deg", text="Vertical Face \u00b0")


class BUCKETBUILDER_PT_collisions(_Base, Panel):
    bl_label = "Collision Detection"
    bl_idname = "BUCKETBUILDER_PT_collisions"

    def draw(self, context):
        layout = self.layout
        st = props.settings(context.scene)
        _big(layout, st, "detect_collisions", "Detect Collisions")

        body = layout.column()
        body.active = st.detect_collisions
        _limit(body, st, "use_clearance", "clearance_mm")
        # (which parts are checked goes for the build volume as well)
        layout.prop(st, "ignore_hidden")
        body = layout.column()
        body.active = st.detect_collisions
        body.prop(st, "detect_enclosed")
        layout.prop(st, "check_mesh")              # (works with either check: it reads the same parts)


class BUCKETBUILDER_PT_parts(_Base, Panel):
    bl_label = "Parts"
    bl_idname = "BUCKETBUILDER_PT_parts"
    bl_parent_id = "BUCKETBUILDER_PT_collisions"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        mon = monitor.get(scene)
        obj = context.active_object
        if obj is not None and obj.type in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'EMPTY'}:
            layout.prop(obj, "bucket_builder_ignore", text=f"Ignore '{obj.name}'")
        ignored = ops.ignored_objects(scene)
        col = layout.column(align=True)
        row = col.row(align=True)
        op = row.operator("bucketbuilder.ignore", text="Ignore Selected")
        op.ignore = True
        op = row.operator("bucketbuilder.ignore", text="Include Selected")
        op.ignore = False
        row = col.row(align=True)
        row.enabled = bool(ignored)
        row.operator("bucketbuilder.include_all")

        if ignored:
            # so that nothing stays left out of the checks by oversight
            box = layout.box()
            box.label(text=f"{len(ignored)} ignored:", icon='HIDE_ON')
            col = box.column(align=True)
            for o in ignored[:IGNORED_ROWS]:
                row = col.row(align=True)
                row.label(text=o.name)
                op = row.operator("bucketbuilder.include", text="", icon='X', emboss=False)
                op.name = o.name
            if len(ignored) > IGNORED_ROWS:
                col.label(text=f"... and {len(ignored) - IGNORED_ROWS} more")

        if mon is not None:
            stats = mon.world.stats()
            s = mon.status()
            col = layout.column(align=True)
            col.label(text=f"{stats['objects']} parts, {ops.triangles_text(stats['triangles'])}")
            if s['hidden']:
                col.label(text=f"{s['hidden']} of them hidden, and checked")
            if s['hidden_skipped']:
                col.label(text=f"{s['hidden_skipped']} hidden parts left out")
            skipped = [o for o in mon.objs.values() if o.skipped]
            un = mon.unchecked
            if skipped or un or mon.disabled:
                box = layout.box()
                box.label(text="In the scene but not checked:", icon='ERROR' if (skipped or un) else 'INFO')
                for o in skipped[:6]:
                    box.label(text=f"{o.name}: {o.skipped}")
                if un.get('instances'):
                    box.label(text=f"instances made by {un['instances']} part(s)")
                    box.label(text="(add Realize Instances to check them)")
                if un.get('collections'):
                    box.label(text=f"{un['collections']} collection instance(s)")
                if un.get('other'):
                    box.label(text=f"{un['other']} text, curve or metaball object(s)")
                if un:
                    box.label(text="Convert them to meshes, or ignore them.")
                if mon.disabled:
                    box.label(text=f"{mon.disabled} mesh object(s) disabled in viewports")


# ---------------------------------------------------------------------------
# Build Volume
# ---------------------------------------------------------------------------

class BUCKETBUILDER_PT_volume(_Base, Panel):
    bl_label = "Build Volume"
    bl_idname = "BUCKETBUILDER_PT_volume"

    def draw(self, context):
        layout = self.layout
        st = props.settings(context.scene)
        _big(layout, st, "monitor_volume", "Monitor Build Volume")

        row = layout.row(align=True)
        row.menu("BUCKETBUILDER_MT_printers", text=props.current_printer_name(st))
        row.operator("bucketbuilder.profile_add", text="", icon='ADD')
        row.operator("bucketbuilder.profile_update", text="", icon='GREASEPENCIL')
        row.operator("bucketbuilder.profile_remove", text="", icon='REMOVE')
        layout.operator("bucketbuilder.frame_volume", icon='VIEWZOOM')

        # the two checkboxes are under the switch above: off there is off
        body = layout.column()
        body.active = st.monitor_volume
        # (the owner's order, 2026-12-04: check, show, snap, wall gap)
        col = body.column(align=True)
        col.prop(st, "use_volume")
        col.prop(st, "show_volume")
        sub = col.column(align=True)
        sub.active = st.show_volume
        sub.prop(st, "snap_to_volume")          # (also in Manual Packing: the owner, 2026-11-23)
        # Wall Gap grays out only with the volume hidden: the packer keeps it whatever the build check
        # does (the owner, 2026-12-10)
        col = layout.column()
        col.active = st.show_volume
        _limit(col, st, "use_wall_clearance", "wall_clearance_mm")
        # (the size and placement of the volume are edited in the printer's own dialog: + and the pencil)


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Build Report
# ---------------------------------------------------------------------------

def _wrapped(layout, text, icon, width=34):
    """A sentence over as many lines as it needs (a label is cut off at the
    edge of the sidebar); the icon goes at the first line."""
    import textwrap
    for i, line in enumerate(textwrap.wrap(text, width) or ['']):
        layout.label(text=line, icon=icon if i == 0 else 'BLANK1')


class BUCKETBUILDER_PT_report(_Base, Panel):
    bl_label = "Build Report"
    bl_idname = "BUCKETBUILDER_PT_report"

    def draw(self, context):
        layout = self.layout
        st = props.settings(context.scene)
        _big(layout, st, "report_density", "Evaluate Density")
        if not st.report_density:
            return
        # the two switches of what the report marks, together at the top (the owner, 2026-11-30)
        col = layout.column(align=True)
        bands = ops.dense_bands(context.scene)
        sub = col.row(align=True)
        sub.active = bool(bands)
        sub.prop(st, "show_dense")
        if bands and st.show_dense:
            # step through the bands, the Crosscut section with them (#53; the owner, 2026-11-30)
            step = sub.row(align=True)
            step.alignment = 'RIGHT'
            step.operator("bucketbuilder.dense_band_step", text="", icon='TRIA_LEFT').direction = -1
            step.label(text="%d / %d" % (min(st.dense_band, len(bands) - 1) + 1, len(bands)))
            step.operator("bucketbuilder.dense_band_step", text="", icon='TRIA_RIGHT').direction = 1
        mon = monitor.get(context.scene)
        if not (st.detect_collisions or st.monitor_volume) or mon is None:
            col = layout.column(align=True)
            col.label(text="Switch on Detect Collisions or", icon='INFO')
            col.label(text="Monitor Build Volume to read the parts.")
            return
        rep = mon.report
        if rep.error:
            layout.label(text=rep.error[:60], icon='ERROR')
        res = rep.result
        working = rep.pending or rep.result_sig != rep.guard_sig or bool(mon.queue)
        if res is None:
            layout.label(text="Reading the build...", icon='TIME')
            return
        # the numbers in "Packing Statistics", closed by default; the ones that warn stay in view
        # (the owner, 2026-12-11)
        rows = report.rows(res)
        col = layout.column(align=True)
        draw_report_rows(col, [r for r in rows if r[2] == 'warn'], _panel_width(context))
        n_in = getattr(mon, 'hidden_inside', 0)
        if n_in:
            row = col.row()
            row.label(text="Hidden, Not Counted")
            row.label(text='%d' % n_in, icon='ERROR')
        header, body = layout.panel("bucketbuilder_packing_stats", default_closed=True)
        header.label(text="Packing Statistics")
        if body is not None:
            draw_report_rows(body.column(align=True), [r for r in rows if r[2] != 'warn'], _panel_width(context))
        if working:
            col.label(text="Updating...", icon='TIME')
        if res.warnings:
            box = layout.box()
            wcol = box.column(align=True)
            for text in res.warnings:
                _wrapped(wcol, text, 'ERROR')
        value = icons.get('profile')
        if rep.pixels is not None and value:
            box = layout.box()
            row = box.row(align=True)
            row.label(text="Layer Density", icon='GRAPH')
            row.operator("bucketbuilder.density_view", text="", icon='FULLSCREEN_ENTER', emboss=False)
            draw_density_figure(box, res, figure.SIDEBAR, st)


def _panel_width(context, fallback=280):
    """The sidebar's width in interface pixels (at scale 1)."""
    ui = figure.ui_scale()
    try:
        return context.region.width / ui
    except Exception:                                   # noqa: BLE001
        return fallback


def draw_report_rows(col, rows, width, factor=0.5):
    """The Build Report's rows as two columns, names and values each wrapped onto as many lines as
    they need (a label is cut off with "..." otherwise: the owner, 2026-12-04)."""
    import textwrap
    side = max(8, int((width - 40) * factor / 7.0))       # characters a column holds, about
    for key, value, tone in rows:
        split = col.split(factor=factor, align=True)
        left, right = split.column(align=True), split.column(align=True)
        keys = textwrap.wrap(key, side) or ['']
        vals = textwrap.wrap(value, max(6, side - (3 if tone == 'warn' else 0))) or ['']
        for i in range(max(len(keys), len(vals))):
            left.label(text=keys[i] if i < len(keys) else '')
            kw = {'icon': 'ERROR'} if tone == 'warn' and i == 0 else ({'icon': 'BLANK1'} if tone == 'warn' else {})
            right.label(text=vals[i] if i < len(vals) else '', **kw)


def _legend_item(layout, icon, text):
    iv = icons.get(icon)
    if iv:
        layout.label(text=text, icon_value=iv)
    else:
        layout.label(text=text)


def draw_density_figure(layout, res, scale, st):
    """The scatter (its axes labeled on the picture, in the interface font: figure.py), a legend of
    swatches like Blender's own, and which rule marks a layer dense or sparse (#64; the owner,
    2026-12-02: legend at a glance, the threshold said plainly)."""
    name = 'profile_big' if scale > figure.SIDEBAR else 'profile'
    value = icons.get(name)
    ui = figure.ui_scale()
    try:
        region_width = bpy.context.region.width
    except Exception:
        region_width = 280 * ui
    if name == 'profile':
        figure.note_room(name, region_width)
    pixels = None
    try:
        rep = monitor.get(bpy.context.scene).report
        pixels = (rep.pixels or {}).get(name)
    except Exception:
        pass
    if pixels is not None and pixels.shape[0] != figure.sizes().get(name, pixels.shape[0]):
        # the panel's width changed: make the picture again at the new width, right away, outside
        # the draw (so it is drawn 1:1, never rescaled: the owner, 2026-12-10)
        figure.restyle_soon()
    row = layout.row()
    row.alignment = 'CENTER'
    row.template_icon(icon_value=value, scale=figure.icon_scale(pixels.shape[0]) if pixels is not None else scale)
    stats = plot.layer_stats(res)
    lim = figure.limit(st)
    # a legend of markers like the plot's own, as many to a row as fit, then the targets
    width = region_width / ui - figure.SIDEBAR_SPARE
    if name == 'profile_big':
        width = 560
    else:
        # the legend in a section of its own (the owner, 2026-12-11)
        header, body = layout.panel("bucketbuilder_density_legend", default_closed=False)
        header.label(text="Legend")
        if body is None:
            return
        layout = body
    # (the owner's wording, 2026-12-04)
    grid = layout.grid_flow(row_major=True, columns=max(1, min(2, int(width // 120))), even_columns=True,
                            even_rows=False, align=True)
    for icon, text in (('lg_sparse', "Sparse Layers"), ('lg_layer', "Nominal Layers"), ('lg_dense', "Dense Layers"),
                       ('lg_pick', "Selected Layers"), ('lg_mean', "3D Density")):
        _legend_item(grid, icon, text)
    grid = layout.grid_flow(row_major=True, columns=2 if width >= 380 else 1, even_columns=True,
                            even_rows=False, align=True)
    tg = figure.targets(st)
    if lim:
        _legend_item(grid, 'lg_limit', "Target Density (%s)" % tg[0][1])
    if any(abs(v - multi.FEWEST_MAX_DENSITY) < 1e-6 for v, _ in tg):
        _legend_item(grid, 'lg_fewest', "Max Allowable Density (%g %%)" % round(multi.FEWEST_MAX_DENSITY * 100.0, 1))
    if stats is None:
        return
    col = layout.column(align=True)
    col.scale_y = 0.85
    dense, rule = plot.dense_rule(res, lim)
    m, s, k = stats['mean'] * 100.0, stats['std'] * 100.0, plot.OUTLIER
    if rule == 'target':
        lines = []                          # (the legend's Target Density says it; the owner, 2026-12-04)
    elif rule == 'spread':
        lines = ["Dense: over mean + %gσ = %.1f + %g × %.1f = %.1f %%%s." % (
            k, m, k, s, dense * 100.0, (", as no layer is over the %g %% target" % round(lim * 100.0, 1)) if lim else "")]
    else:
        lines = []
    if stats['n_sparse']:
        lines.append("Sparse: under mean − %gσ = %.1f %%." % (k, max(stats['sparse'], 0.0) * 100.0))
    import textwrap
    for text in lines:
        for line in textwrap.wrap(text, max(24, int(width / 6.3))):
            col.label(text=line)


# ---------------------------------------------------------------------------
# Pack (experimental)
# ---------------------------------------------------------------------------

# The Autopacking panel, top to bottom in the order of the work (2026-12-11, docs/PACKER_UI_REVIEW.md):
# what to pack (Parts), how far apart (Spacing), how parts may turn (Rotation), what counts (Strategy),
# what happens after (Finishing), then Pack and its results. Presets of every setting in the header.

_ROT_SHORT = {'FIXED': "Fixed", 'Z': "Z only", 'FREE': "Free", 'TILT': "Tilt"}


class BUCKETBUILDER_PT_pack_presets(PresetPanel, Panel):
    bl_label = "Packing Presets"
    preset_subdir = "bucket_builder/packing"
    preset_operator = "script.execute_preset"
    preset_add_operator = "bucketbuilder.pack_preset_add"


class BUCKETBUILDER_OT_pack_preset_add(AddPresetBase, Operator):
    """Save the packing settings of this panel as a preset, or remove one (every file can use it)"""
    bl_idname = "bucketbuilder.pack_preset_add"
    bl_label = "Add Packing Preset"
    preset_menu = "BUCKETBUILDER_PT_pack_presets"
    preset_subdir = "bucket_builder/packing"
    preset_defines = ["st = bpy.context.scene.bucket_builder"]
    preset_values = ["st." + n for n in (
        "clearance_mm", "clearance_aim_mm", "wall_clearance_mm", "pack_mode", "pack_tilt_min", "pack_tilt_max",
        "pack_tilt_spin", "pack_z_step", "pack_preset", "pack_quality", "pack_max_density", "pack_effort",
        "pack_minutes", "pack_best_hours", "pack_stall_minutes", "pack_overnight_hours", "pack_overflow",
        "pack_center", "pack_leave_room", "pack_keep_low", "pack_cell", "pack_relax", "pack_jiggle_time",
        "pack_jiggle_minor", "pack_jiggle_major", "pack_jiggle_reseat")]


def _pack_selection(context):
    return [o for o in context.selected_objects if o.type == 'MESH']


class BUCKETBUILDER_PT_pack(_Base, Panel):
    bl_label = "Autopacking"
    bl_idname = "BUCKETBUILDER_PT_pack"
    bl_category = "Bucket Packer"

    def draw_header_preset(self, context):
        BUCKETBUILDER_PT_pack_presets.draw_panel_header(self.layout)

    def draw(self, context):
        layout = self.layout
        st = props.settings(context.scene)
        from . import buckets
        # the buckets of the file, here too (the owner, 2026-12-01: he had not found them in the other tab)
        header, body = layout.panel("bucketbuilder_pack_buckets", default_closed=not buckets.several(st))
        header.label(text="Buckets: %s" % (buckets.active_name(st) if buckets.several(st) else "1"))
        if body is not None:
            buckets.draw_list(body, context)


class _PackChild(_Base):
    bl_category = "Bucket Packer"
    bl_parent_id = "BUCKETBUILDER_PT_pack"


class BUCKETBUILDER_PT_pack_parts(_PackChild, Panel):
    bl_label = "Parts"
    bl_idname = "BUCKETBUILDER_PT_pack_parts"

    def draw(self, context):
        layout = self.layout
        sel = _pack_selection(context)
        layout.label(text=("The %d selected parts" % len(sel)) if sel else "All parts (none selected)",
                     icon='RESTRICT_SELECT_OFF' if sel else 'MESH_DATA')
        head = layout.row()
        head.active = False
        _list_columns(head, "Part", "Turn", "Qty")
        layout.template_list("BUCKETBUILDER_UL_pack_parts", "", bpy.data, "meshes", context.window_manager,
                             "bucket_builder_pack_part", rows=3, maxrows=8)
        # the row picked in the list (else the active part's mesh): its settings in full
        me = _picked_mesh(context)
        if me is not None:
            box = layout.box()
            box.label(text="%s  × %d" % _PACK_COUNT.get(me.as_pointer(), (0, me.name))[::-1], icon='MESH_DATA')
            col = _split(box)
            packing.draw_rotation_rule(col, me)
            col.prop(me, "bucket_builder_pack_count")
            if me.bucket_builder_pack_count == 'AT_LEAST':
                col.prop(me, "bucket_builder_pack_min")
            col.prop(me, "bucket_builder_pack_essential", text="Must Fit First")
        obj = context.active_object
        if obj is not None and obj.type == 'MESH':
            row = layout.row(align=True)
            row.prop(obj, "bucket_builder_pack_lock", text="Lock %s in Place" % obj.name,
                     icon='LOCKED' if obj.bucket_builder_pack_lock else 'UNLOCKED', toggle=True)
            row.prop(obj, "bucket_builder_pack_essential", text="", icon='SOLO_ON' if obj.bucket_builder_pack_essential
                     else 'SOLO_OFF')


def _list_columns(row, name, turn, qty):
    """The column titles over the part list, at the widths draw_item uses."""
    row.label(text=name)
    r = row.row(align=True)
    r.ui_units_x = 3.2
    r.label(text=turn)
    r = row.row(align=True)
    r.ui_units_x = 2.6
    r.label(text=qty)
    r = row.row(align=True)
    r.ui_units_x = 1.0
    r.label(text="", icon='SOLO_OFF')


def _picked_mesh(context):
    i = context.window_manager.bucket_builder_pack_part
    if 0 <= i < len(bpy.data.meshes):
        me = bpy.data.meshes[i]
        if me.as_pointer() in _PACK_COUNT:
            return me
    obj = context.active_object
    if obj is not None and obj.type == 'MESH' and obj.data.as_pointer() in _PACK_COUNT:
        return obj.data
    return None


class BUCKETBUILDER_PT_pack_spacing(_PackChild, Panel):
    bl_label = "Spacing (mm)"
    bl_idname = "BUCKETBUILDER_PT_pack_spacing"

    def draw(self, context):
        st = props.settings(context.scene)
        # the same settings as the build check's (the owner, 2026-12-10)
        col = _split(self.layout)
        col.prop(st, "clearance_mm", text="Between Parts")
        col.prop(st, "clearance_aim_mm", text="Preferred")
        col.prop(st, "wall_clearance_mm", text="To Walls")


class BUCKETBUILDER_PT_pack_rotation(_PackChild, Panel):
    bl_label = "Rotation"
    bl_idname = "BUCKETBUILDER_PT_pack_rotation"

    def draw(self, context):
        st = props.settings(context.scene)
        col = _split(self.layout)
        col.prop(st, "pack_mode", text="Every Part")
        if st.pack_mode == 'TILT':
            row = col.row(align=True)
            row.prop(st, "pack_tilt_min", text="Least")
            row.prop(st, "pack_tilt_max", text="Most")
            col.prop(st, "pack_tilt_spin")
        sub = col.column(align=True)
        sub.active = st.pack_mode in ('Z', 'TILT') or any(
            o.bucket_builder_pack_mode in ('Z', 'TILT') for o in _pack_selection(context))
        sub.prop(st, "pack_z_step")
        note = self.layout.column()
        note.active = False
        note.label(text="A part's own rule in Parts wins", icon='INFO')


class BUCKETBUILDER_PT_pack_strategy(_PackChild, Panel):
    bl_label = "Strategy"
    bl_idname = "BUCKETBUILDER_PT_pack_strategy"

    def draw(self, context):
        st = props.settings(context.scene)
        col = _split(self.layout)
        col.prop(st, "pack_preset")
        col.prop(st, "pack_quality", slider=True)
        col.prop(st, "pack_max_density", text="Max Density")
        col.separator()
        col.prop(st, "pack_effort")
        if st.pack_effort == 'STANDARD':
            col.prop(st, "pack_minutes")
        elif st.pack_effort == 'BEST':
            col.prop(st, "pack_best_hours")
            col.prop(st, "pack_stall_minutes")
        elif st.pack_effort == 'OVERNIGHT':
            col.prop(st, "pack_overnight_hours")


class BUCKETBUILDER_PT_pack_finish(_PackChild, Panel):
    bl_label = "After Packing"
    bl_idname = "BUCKETBUILDER_PT_pack_finish"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        st = props.settings(context.scene)
        col = self.layout.column()
        col.prop(st, "pack_overflow")
        col.prop(st, "pack_center")
        col.prop(st, "pack_leave_room")
        col.prop(st, "pack_keep_low")


class BUCKETBUILDER_PT_pack_run(_PackChild, Panel):
    bl_label = "Pack"
    bl_idname = "BUCKETBUILDER_PT_pack_run"
    bl_options = {'HIDE_HEADER'}

    def draw(self, context):
        layout = self.layout
        sel = _pack_selection(context)
        job = packing.JOB
        if job['running']:
            title, detail, frac = packing.progress_view()
            row = layout.row()
            row.scale_y = 1.4
            row.progress(factor=frac or 0.0, type='BAR', text=title)
            if detail:
                _wrapped(layout.column(align=True), detail[:1].upper() + detail[1:] + ".", 'INFO')
            row = layout.row()
            row.scale_y = 1.4
            row.operator("bucketbuilder.pack_stop", text="Stop and Keep Best", icon='CANCEL')
            return
        n = sum(n for n, _name in _PACK_COUNT.values())
        est = packing.estimate(context)
        if est is not None:
            sub = layout.column()
            sub.active = False
            h, nb = est
            # (a lower bound from the parts' volume at Max Density; the tooltip-less label says so briefly)
            sub.label(text=("At least %.0f mm tall" % h) if nb <= 1 else ("At least %d buckets" % nb),
                      icon='MOD_LENGTH')
        # three actions (the owner's choice, 2026-11-19): from scratch, keep trying, fix issues
        row = layout.row()
        row.scale_y = 1.6
        what = ("%d Selected" % len(sel)) if sel else ("%d Parts" % n if n else "")
        op = row.operator("bucketbuilder.pack", icon='MOD_ARRAY',
                          text=("Pack %s From Scratch" % what).replace("  ", " "))
        op.selected_only = bool(sel)
        op.improve = False
        op.fix = 'NONE'
        # "Keep Trying" when parts wait beside the bucket, "Improve Packing" when every part is in (the
        # owner, 2026-11-24: the same action, named for what the user wants from it)
        mon_ = monitor.get(context.scene)
        waiting = (mon_.status().get('staged', 0) if mon_ is not None else 0)
        row = layout.row(align=True)
        row.scale_y = 1.2
        op = row.operator("bucketbuilder.pack", icon='FILE_REFRESH',
                          text="Keep Trying (%d waiting)" % waiting if waiting else "Improve")
        op.selected_only = bool(sel)
        op.improve = True
        op.fix = 'NONE'
        op = row.operator("bucketbuilder.pack", icon='MOD_NOISE', text="Fix Issues")
        op.selected_only = bool(sel)
        op.improve = False
        op.fix = 'FIX'
        row = layout.row(align=True)
        row.operator("bucketbuilder.pack_lock_packed", text="Lock Packed", icon='LOCKED')
        row.operator("bucketbuilder.pack_lock_packed", text="Unlock All", icon='UNLOCKED').unlock = True
        _draw_results(layout, context)


def _draw_results(layout, context):
    """The last pack's numbers, as a table (or its line of text when there are no numbers)."""
    st = props.settings(context.scene)
    if not st.pack_last:
        return
    res = packing.LAST_RESULT
    box = layout.box()
    if res and res.get('scene') == context.scene.name and st.pack_last.startswith(res['msg']):
        left = res['left']
        box.label(text="Last Result", icon='ERROR' if left else 'CHECKMARK')
        col = _split(box)
        for name, value in (
                ("Parts Packed", "%d of %d" % (res['placed'], res['total'])),
                ("Buckets", "%d" % res['buckets'] if res['buckets'] < 2 else
                 "%d (%s parts)" % (res['buckets'], " + ".join("%d" % c for c in res.get('per_bucket', ())))),
                ("Build Height", "%.1f mm" % res['height'] + (" (first bucket)" if res['buckets'] > 1 else "")),
                ("Density", "%.1f %%" % res['density']),
                ("Time", "%.0f s" % res['seconds'] if res['seconds'] < 120 else "%.1f min" % (res['seconds'] / 60.0))):
            row = col.row()
            row.label(text=name)
            row.label(text=value)
        if res['first_height'] > res['height'] + 0.05 and res['buckets'] == 1:
            box.label(text="First layout was %.1f mm: improved by %.1f mm" % (
                res['first_height'], res['first_height'] - res['height']), icon='SORT_ASC')
        if left:
            _wrapped(box.column(align=True), "%d left beside the bucket (%s). Keep Trying, or turn on "
                     "Overflow Into New Buckets." % (left, ", ".join(res['why']) or "stopped"), 'INFO')
        rest = st.pack_last[len(res['msg']):].lstrip(". ")
        if rest:
            _wrapped(box.column(align=True), rest, 'INFO')
        sub = box.column()
        sub.active = False
        sub.label(text="Ctrl+Z puts the parts back", icon='LOOP_BACK')
    else:
        col = box.column(align=True)
        _wrapped(col, st.pack_last, 'INFO')


class BUCKETBUILDER_PT_pack_compare(_PackChild, Panel):
    bl_label = "Compare Layouts"
    bl_idname = "BUCKETBUILDER_PT_pack_compare"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        from . import compare
        if not packing.JOB['running']:
            compare.draw(self.layout, props.settings(context.scene))


class BUCKETBUILDER_PT_pack_fix(_PackChild, Panel):
    bl_label = "Fix Issues Options"
    bl_idname = "BUCKETBUILDER_PT_pack_fix"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        st = props.settings(context.scene)
        col = _split(self.layout)
        col.prop(st, "pack_jiggle_time", text="Time Limit")
        col = self.layout.column(align=True)
        col.prop(st, "pack_relax", toggle=True)
        row = col.row(align=True)
        row.prop(st, "pack_jiggle_minor", toggle=True)
        row.prop(st, "pack_jiggle_major", toggle=True)
        row.prop(st, "pack_jiggle_reseat", toggle=True)
        sub = self.layout.column()
        sub.active = False
        _wrapped(sub, "Fix Issues only makes small moves to clear collisions and gaps that are too small; "
                      "Improve starts from the layout as it is and keeps the best it finds.", 'INFO')


class BUCKETBUILDER_PT_pack_advanced(_PackChild, Panel):
    bl_label = "Advanced"
    bl_idname = "BUCKETBUILDER_PT_pack_advanced"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        st = props.settings(context.scene)
        _split(self.layout).prop(st, "pack_cell")
        idle = packing.TIMING.get('proc') is None
        row = self.layout.row()
        row.enabled = idle
        row.operator("bucketbuilder.pack_timing", icon='TIME',
                     text="Measure Packer Speed" if idle else "Measuring...")


PACK_PANELS = (BUCKETBUILDER_PT_pack, BUCKETBUILDER_PT_pack_parts, BUCKETBUILDER_PT_pack_spacing,
               BUCKETBUILDER_PT_pack_rotation, BUCKETBUILDER_PT_pack_strategy, BUCKETBUILDER_PT_pack_finish,
               BUCKETBUILDER_PT_pack_run, BUCKETBUILDER_PT_pack_compare, BUCKETBUILDER_PT_pack_fix,
               BUCKETBUILDER_PT_pack_advanced)


def _view3d(context):
    """This 3D view, or (drawn in the Properties editor) the largest one on the screen."""
    space = context.space_data
    if space is not None and space.type == 'VIEW_3D':
        return space
    areas = [a for a in (context.screen.areas if context.screen else ()) if a.type == 'VIEW_3D']
    return max(areas, key=lambda a: a.width * a.height).spaces.active if areas else None


def _part_colors(context, layout):
    space = _view3d(context)
    shading = getattr(space, "shading", None)
    if shading is None:
        return
    # Random colors tell the parts apart; one plain color lets the
    # problems stand out.  Both are worth a click away.
    col = layout.column(align=True)
    col.use_property_split = False
    col.label(text="Part Colors")
    row = col.row(align=True)
    row.active = shading.type == 'SOLID'
    row.prop_enum(shading, "color_type", 'SINGLE', text="Custom")
    row.prop_enum(shading, "color_type", 'RANDOM', text="Random")
    if shading.type != 'SOLID':
        # (the colors above are those of solid shading)
        col.prop_enum(shading, "type", 'SOLID', text="Use Solid Shading")
    elif shading.color_type == 'SINGLE':
        col.prop(shading, "single_color", text="")


def draw_display(layout, context, p):
    """Settings > Display, now in the add-on's preferences: what the viewport shows (preferences, for
    every file), its style and colors. Laid out like Blender's own Viewport Overlays (2026-11-30)."""
    layout.use_property_split = True
    layout.use_property_decorate = False
    if p is None:
        return
    col = layout.column(heading="Viewport", align=True)
    col.prop(p, "show_overlay", text="Problems")
    col.prop(p, "show_hud", text="Status Badge")
    body = layout.column()
    body.active = p.show_overlay
    col = body.column(heading="Collisions", align=True)
    col.prop(p, "show_tint", text="Tint Parts")
    col.prop(p, "show_curves", text="Outlines")
    col.prop(p, "show_markers_collision", text="Markers")
    col = body.column(heading="Clearance", align=True)
    col.prop(p, "show_gap_lines", text="Closest Points")
    col.prop(p, "show_markers_clearance", text="Markers")
    col.prop(p, "show_labels_clearance", text="Distances")
    body.prop(p, "local_view_mode", text="Local View")
    col = layout.column()
    col.prop(p, "tint_budget")
    header, sub = layout.panel("bucketbuilder_display_style", default_closed=False)
    header.label(text="Style")
    if sub is not None:
        col = sub.column()
        col.prop(p, "tint_strength", text="Tint")
        col.prop(p, "hatch_pixels", text="Hatch Spacing")
        row = col.row(align=True, heading="Hatch X-Ray")
        row.prop(p, "use_xray", text="")
        sub2 = row.row(align=True)
        sub2.active = p.use_xray
        sub2.prop(p, "xray", text="")
        col.prop(p, "volume_fill")
        col.prop(p, "wall_gap_line")
        col.prop(p, "volume_outline_gap")
        col.prop(p, "badge_scale")
    header, sub = layout.panel("bucketbuilder_display_colors", default_closed=True)
    header.label(text="Colors")
    if sub is not None:
        col = sub.column()
        col.prop(p, "color_collision", text="Collision")
        col.prop(p, "color_clearance", text="Clearance")
        col.prop(p, "color_outside", text="Outside")
        col.prop(p, "color_quality", text="Print Quality")
        col.prop(p, "color_volume", text="Build Volume")
        col.prop(p, "color_dense", text="Dense Layers")
        _part_colors(context, sub)


def draw_performance(layout, context, p):
    """Settings > Performance, now in the add-on's preferences: this scene's timings, the limits."""
    mon = monitor.get(context.scene)
    if mon is not None:
        stats = mon.world.stats()
        col = layout.column(align=True)
        col.label(text=f"{stats['pairs']} neighboring pairs tracked")
        limit = stats['cache_limit']
        used = f"{stats['bytes'] / 1e6:.0f} MB of cached data"
        col.label(text=used + (f" (limit {limit / 2 ** 30:.1f} GB)" if limit else ""))
        if stats['evictions']:
            # the limit is in the way: data is dropped and rebuilt
            col.label(text="Memory limit reached (see Preferences)", icon='INFO')
        col = layout.column(align=True)
        if mon.ready_s is not None:
            col.label(text=f"First complete check after {mon.ready_s:.1f} s")
        col.label(text="While editing, in milliseconds:")
        for name, values in (("Update", mon.live_ms), ("Overlay", mon.draw_ms),
                             ("Redraw to redraw", mon.frame_ms)):
            col.label(text=f"{name}: {ops._spread(list(values), unit='')}", icon='BLANK1')
        col.label(text=f"Overlay triangles: {mon.draw_tris[0] + mon.draw_tris[1]:,}")
    col = layout.column(align=True)
    col.operator("bucketbuilder.copy_report", icon='COPYDOWN')
    col.operator("bucketbuilder.recheck", icon='FILE_REFRESH')
    if p is not None:
        from .pack import native
        row = layout.row()
        row.label(text="Compiled packing code: " + native.status,
                  icon='CHECKMARK' if native.lib is not None else 'ERROR')
        col = layout.column()
        col.prop(p, "budget_ms")
        col.prop(p, "max_tris_millions")
        col.prop(p, "warn_part_tris_m")
        col.prop(p, "warn_scene_tris_m")
        col.prop(p, "memory_gb")
        total = props.installed_memory()
        if p.memory_gb <= 0.0:
            note = f"Automatic: {props.automatic_memory_limit() / props.GIB:.1f} GB"
            if total is not None:
                note += f" of the {total / props.GIB:.0f} GB installed"
            col.label(text=note)


def draw_units(layout, context, p):
    """Settings > Units, now in the add-on's preferences. The unit mode belongs to the file (its parts
    are in its units), so it stays in the scene: this shows the open file's."""
    layout.label(text="This file:")
    scene = context.scene
    st = props.settings(scene)
    mon = monitor.get(scene)
    col = _split(layout)
    col.prop(st, "unit_mode")
    sub = col.row()
    sub.active = st.unit_mode == 'AUTO'
    sub.prop(st, "dynamic_bucket_size")
    if mon is not None and mon.unit_note:
        row = col.row()
        row.alignment = 'RIGHT'
        row.label(text=mon.unit_note)


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

class BUCKETBUILDER_PT_arrange(_Base, Panel):
    bl_label = "Manual Packing"
    bl_idname = "BUCKETBUILDER_PT_arrange"
    bl_category = "Bucket Packer"

    def draw(self, context):
        layout = self.layout
        st = props.settings(context.scene)
        col = layout.column(align=True)
        col.operator("bucketbuilder.drop_to_floor", icon='TRIA_DOWN_BAR')
        col.operator("bucketbuilder.center_on_floor", icon='PIVOT_BOUNDBOX')
        col = layout.column(align=True)
        col.label(text="Orient")
        col.operator("bucketbuilder.minimize_box", icon='SHADING_BBOX')
        col.operator("bucketbuilder.minimize_height", icon='SORT_DESC')
        col.operator("bucketbuilder.minimize_shadow", icon='SNAP_FACE')
        col.operator("bucketbuilder.tilt_off_axis", icon='DRIVER_ROTATIONAL_DIFFERENCE')
        col.operator("bucketbuilder.align_to_plane", icon='EYEDROPPER')
        col.operator("bucketbuilder.suggest_orientation", icon='LIGHT_SUN')
        col = layout.column(align=True)
        col.operator_context = 'INVOKE_DEFAULT'
        col.operator("bucketbuilder.replace_part", text="Replace Part...", icon='FILE_REFRESH')
        layout.prop(st, "snap_to_volume", icon='SNAP_ON' if st.snap_to_volume else 'SNAP_OFF')
        parttools.draw(layout, context)


class BUCKETBUILDER_PT_labels(_Base, Panel):
    bl_label = "Labels"
    bl_idname = "BUCKETBUILDER_PT_labels"
    bl_category = "Bucket Packer"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        from . import labels
        labels.draw_panel(self.layout, context)


class BUCKETBUILDER_PT_export(_Base, Panel):
    bl_label = "Export"
    bl_idname = "BUCKETBUILDER_PT_export"

    def draw(self, context):
        layout = self.layout
        from . import buckets, export
        buckets.draw_active(layout, props.settings(context.scene))   # (the bucket that is written)
        warn = export.problems(context)
        if warn:
            # what would go wrong with this file, where it cannot be missed (#31: parts staged outside are
            # quiet while arranging, loud here)
            box = layout.box()
            box.alert = True
            col = box.column(align=True)
            for i, line in enumerate(warn):
                col.label(text=line, icon='ERROR' if i == 0 else 'BLANK1')
        row = layout.row()
        row.scale_y = 1.3
        ready = export.threemf_api() is not None
        row.enabled = ready
        row.operator("bucketbuilder.export_3mf", icon='EXPORT')
        if not ready:
            col = layout.column(align=True)
            _wrapped(col, "Export writes through the 3MF Import/Export add-on, which is not installed.", 'INFO')
            col.operator("bucketbuilder.get_3mf_addon", icon='IMPORT')


CLASSES = (
    BUCKETBUILDER_UL_problems,
    BUCKETBUILDER_UL_pack_parts,
    BUCKETBUILDER_PT_main,
    BUCKETBUILDER_PT_problems,
    BUCKETBUILDER_PT_volume,
    BUCKETBUILDER_PT_collisions,
    BUCKETBUILDER_PT_quality,
    BUCKETBUILDER_PT_parts,
    BUCKETBUILDER_PT_arrange,
    BUCKETBUILDER_PT_labels,
    BUCKETBUILDER_PT_report,
    BUCKETBUILDER_OT_pack_preset_add,
    BUCKETBUILDER_PT_pack_presets,
) + PACK_PANELS + (
    # BUCKETBUILDER_PT_export,     (off until the UI Overhaul brings it back: the owner, 2026-12-11)
)


# ---------------------------------------------------------------------------
# outside the sidebar
# ---------------------------------------------------------------------------
# (The Outliner's columns of toggles cannot be added to by an add-on; its
# context menu and the object's Visibility panel can.)

def draw_visibility(self, context):
    obj = context.object
    if obj is None:
        return
    layout = self.layout
    layout.use_property_split = True
    col = layout.column(heading="Bucket Builder")
    col.prop(obj, "bucket_builder_ignore", text="Ignore")


def draw_object_menu(self, context):
    layout = self.layout
    layout.separator()
    # (Blender's own H / Shift+H / Alt+H, where Netfabb users look for them: #76)
    layout.operator("object.hide_view_set", text="Hide Unselected", icon='HIDE_ON').unselected = True
    layout.operator("object.hide_view_clear", text="Show All", icon='HIDE_OFF').select = False
    op = layout.operator("bucketbuilder.ignore", text="Ignore in Bucket Builder", icon='HIDE_ON')
    op.ignore = True
    op = layout.operator("bucketbuilder.ignore", text="Include in Bucket Builder", icon='HIDE_OFF')
    op.ignore = False


_EXTRA = (('OBJECT_PT_visibility', draw_visibility),
          ('VIEW3D_MT_object_context_menu', draw_object_menu),
          ('OUTLINER_MT_object', draw_object_menu))


# ---------------------------------------------------------------------------
# where the panels live (#38)
# ---------------------------------------------------------------------------

def _panels():
    return [c for c in CLASSES if issubclass(c, Panel) and not issubclass(c, PresetPanel)]


# which tab each panel was written for (read once, before any is moved)
_TAB = {c: ('packer' if getattr(c, 'bl_category', '') == "Bucket Packer" else 'monitor') for c in CLASSES
        if issubclass(c, Panel) and not issubclass(c, PresetPanel)}


def _place():
    """Set every panel's space, region and tab from the preferences."""
    p = props.prefs()
    loc = getattr(p, 'panel_location', 'SIDEBAR') if p is not None else 'SIDEBAR'
    tabs = {'monitor': (getattr(p, 'sidebar_tab', '') or "Bucket Monitor") if p is not None else "Bucket Monitor",
            'packer': (getattr(p, 'packer_tab', '') or "Bucket Packer") if p is not None else "Bucket Packer"}
    for cls in _panels():
        if loc == 'SCENE':
            cls.bl_space_type, cls.bl_region_type, cls.bl_context = 'PROPERTIES', 'WINDOW', "scene"
        else:
            cls.bl_space_type, cls.bl_region_type, cls.bl_context = 'VIEW_3D', 'UI', ""
            cls.bl_category = tabs[_TAB[cls]]


def relocate():
    """Move the panels after a preference changed: unregister them, place them, register again."""
    panels = _panels()
    for cls in reversed(panels):
        if getattr(cls, 'is_registered', False):
            bpy.utils.unregister_class(cls)
    _place()
    for cls in panels:
        bpy.utils.register_class(cls)


def register():
    _place()
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    for name, fn in _EXTRA:
        host = getattr(bpy.types, name, None)
        if host is not None:
            host.append(fn)


def unregister():
    for name, fn in _EXTRA:
        host = getattr(bpy.types, name, None)
        if host is not None:
            try:
                host.remove(fn)
            except Exception:
                pass
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
