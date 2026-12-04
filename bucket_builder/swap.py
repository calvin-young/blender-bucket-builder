# SPDX-License-Identifier: GPL-3.0-or-later
"""Replace Part (3D Viewport > Sidebar > Bucket Packer > Manual Packing, and Object > Link/Transfer
Data): every copy of one part gets another mesh, in the same place.

The use it was made for: a build of customer parts whose meshes are swapped for synthetic rebuilds
before the file is shared, keeping the layout.  The copies keep being the same objects, so their
names, collections, bucket, packing settings, ignored problems, modifiers and children stay; only
their mesh and, where the replacement needs it, their transform change.  The replacement object
itself is left as it is, and nothing else in the file is touched.  One undo step.

Copies are found by their mesh (linked duplicates) or, by default, by their shape too: separate
meshes with the same vertex and triangle counts, volume, area and principal moments, wherever they
sit and however they are turned (``pack.match``).  The geometry compared is the mesh's own, before
modifiers, since the mesh is what gets replaced.

Where the replacement goes (``placement``), for the part chosen; every other copy then gets it the
same way, through the move that puts the chosen part on that copy:

    Automatic         Same Coordinates if the replacement lines up with the part there,
                      otherwise Fit to Part
    Same Coordinates  the replacement was modelled in the part's own coordinates: it takes over
                      each copy's transform as it is (what Link Object Data does)
    Fit to Part       centers of mass and principal axes lined up, then refined on the surfaces
    As Placed         the user has put the replacement where the part is: copied as it sits
"""

import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator
from mathutils import Matrix

from .pack import match

PLACEMENTS = (
    ('AUTO', "Automatic",
     "Keep the replacement's own coordinates if it lines up with the part there, otherwise fit it "
     "to the part"),
    ('COORDS', "Same Coordinates",
     "The replacement was modelled in the part's coordinates: each copy keeps its transform, as with "
     "Link Object Data"),
    ('FIT', "Fit to Part",
     "Line the replacement up with the part by their centers of mass and principal axes"),
    ('PLACED', "As Placed",
     "The replacement already sits where the part is: every copy gets it the same way"),
)
# Automatic keeps the replacement's coordinates when they fit no worse than this times the fit
# (plus a hair of the part's size: two identical surfaces score about zero either way).
AUTO_SLACK = 1.5
AUTO_FLOOR = 1e-3


# ---------------------------------------------------------------------------
# reading meshes
# ---------------------------------------------------------------------------

def mesh_arrays(me):
    """(vertices (n, 3) float64, triangles (m, 3) int64) of a mesh, in its own coordinates."""
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get('co', co)
    me.calc_loop_triangles()
    m = len(me.loop_triangles)
    tri = np.empty(m * 3, dtype=np.int64)
    me.loop_triangles.foreach_get('vertices', tri)
    return co.reshape(n, 3), tri.reshape(m, 3)


def _np(M):
    return np.array(M, dtype=np.float64)


def _world(co, M):
    M = _np(M)
    return co @ M[:3, :3].T + M[:3, 3]


def _is_part(o):
    return o.type == 'MESH' and o.data is not None and not o.get("bucket_builder_helper")


# ---------------------------------------------------------------------------
# finding copies
# ---------------------------------------------------------------------------

def find_copies(scene, part, by_shape=True, only=None, exclude=()):
    """[(object, move)]: every copy of ``part`` in the scene, with the 4 x 4 matrix (NumPy) that
    puts ``part`` as it sits onto that copy as it sits.  Linked duplicates (sharing ``part``'s mesh)
    always count; with ``by_shape``, separate meshes of the same shape too, but never a mirror image.
    ``only`` limits the search to those objects; ``exclude`` leaves objects out."""
    P = _np(part.matrix_world)
    Pinv = np.linalg.inv(P)
    out = [(part, np.eye(4))]
    nv, npoly = len(part.data.vertices), len(part.data.polygons)
    key = arrays = None
    cache = {}
    for o in scene.objects:
        if o == part or o in exclude or not _is_part(o) or (only is not None and o not in only):
            continue
        if o.data == part.data:
            out.append((o, _np(o.matrix_world) @ Pinv))
            continue
        if not by_shape or len(o.data.vertices) != nv or len(o.data.polygons) != npoly:
            continue
        if key is None:
            co, tri = mesh_arrays(part.data)
            arrays = (_world(co, P), tri)
            key = match.shape_key(*arrays)
        if o.data.name not in cache:
            cache[o.data.name] = mesh_arrays(o.data)
        co, tri = cache[o.data.name]
        w = _world(co, o.matrix_world)
        if not match.same_shape(key, match.shape_key(w, tri)):
            continue
        M = match.rigid_between(arrays[0], arrays[1], w, tri)
        if M is not None:
            out.append((o, M))
    return out


# ---------------------------------------------------------------------------
# placing the replacement
# ---------------------------------------------------------------------------

def placement_for(part, repl, mode='AUTO'):
    """(world matrix the replacement object should have to stand in for ``part``, the mode used,
    how far apart the two surfaces are then, in scene units)."""
    pco, ptri = mesh_arrays(part.data)
    rco, rtri = mesh_arrays(repl.data)
    pw = _world(pco, part.matrix_world)
    P = _np(part.matrix_world)
    if mode == 'PLACED':
        R = _np(repl.matrix_world)
        return R, mode, match.score(R, rco, rtri, pw, ptri)
    s_coords = match.score(P, rco, rtri, pw, ptri)
    if mode == 'COORDS':
        return P, mode, s_coords
    rw = _world(rco, repl.matrix_world)
    F, s_fit = match.fit(rw, rtri, pw, ptri)
    fitted = F @ _np(repl.matrix_world)
    if mode == 'FIT':
        return fitted, mode, s_fit
    if s_coords <= AUTO_SLACK * s_fit + AUTO_FLOOR * match.diagonal(pw):
        return P, 'COORDS', s_coords
    return fitted, 'FIT', s_fit


def _natural(name):
    """Sort key: part-2 before part-10."""
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', name)]


def replace(scene, part, repl, placement='AUTO', by_shape=True, only=None, rename=False):
    """Give every copy of ``part`` the mesh of ``repl``, in the same place.  Returns a dict: copies
    (the objects changed), mode (the placement used), gap (how far the replacement's surface is
    from the part's, scene units), freed (old meshes no object uses any more), size_ratio
    (replacement volume / part volume). With ``rename``, the copies take the replacement's name,
    numbered by Blender in the order of their old names (part-A.001, part-A.002, ...; the
    replacement object keeps part-A)."""
    copies = find_copies(scene, part, by_shape=by_shape, only=only, exclude={repl})
    base, mode, gap = placement_for(part, repl, placement)
    pco, ptri = mesh_arrays(part.data)
    rco, rtri = mesh_arrays(repl.data)
    vp = match.moments(_world(pco, part.matrix_world), ptri)[0]
    vr = match.moments(_world(rco, repl.matrix_world), rtri)[0]
    old = {o.data for o, _ in copies}
    for o, M in copies:
        kids = [(c, c.matrix_world.copy()) for c in o.children]
        o.data = repl.data
        o.matrix_world = Matrix((M @ base).tolist())
        for c, mw in kids:                       # children stay where they are
            c.matrix_world = mw
    if rename:
        for o in sorted((o for o, _ in copies), key=lambda o: _natural(o.name)):
            o.name = repl.name
    freed = [me.name for me in old if me.users == 0]
    return {'copies': [o for o, _ in copies], 'mode': mode, 'gap': gap, 'freed': freed,
            'size_ratio': vr / vp if vp > 0 else 0.0}


# ---------------------------------------------------------------------------
# the operator
# ---------------------------------------------------------------------------

class BUCKETBUILDER_OT_replace_part(Operator):
    """Replace every copy of a part with another mesh, keeping each copy's place, name, collection
    and settings (for example customer parts with stand-ins before sharing a file)"""
    bl_idname = "bucketbuilder.replace_part"
    bl_label = "Replace Part"
    bl_options = {'REGISTER', 'UNDO'}

    part: StringProperty(name="Part", description="The part whose copies are replaced")
    replacement: StringProperty(name="Replace With", description="The object whose mesh the copies get")
    match_by: EnumProperty(
        name="Copies", default='SHAPE',
        items=(('SHAPE', "Same Shape", "Linked duplicates, and separate copies with the same geometry "
                "wherever they sit and however they are turned"),
               ('MESH', "Same Mesh Data", "Only linked duplicates that share the part's mesh")))
    placement: EnumProperty(name="Placement", items=PLACEMENTS, default='AUTO')
    selected_only: BoolProperty(name="Selected Only", default=False,
                                description="Replace only the copies that are selected")
    rename: BoolProperty(name="Rename Copies", default=False,
                         description="Name the replaced copies after the replacement (part-A.001, "
                                     "part-A.002, ...) instead of keeping their names")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(_is_part(o) for o in context.selected_objects)

    def invoke(self, context, event):
        # As with Link Object Data, the active object is the one whose mesh goes to the others
        # when two are selected; with one selected, it is the part, and the dialog asks for the
        # replacement.
        act = context.active_object
        sel = [o for o in context.selected_objects if _is_part(o)]
        if act is not None and _is_part(act) and act.select_get():
            others = [o for o in sel if o != act]
            if len(others) == 1:
                self.part, self.replacement = others[0].name, act.name
            else:
                self.part = act.name
        elif sel:
            self.part = sel[0].name
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop_search(self, "part", context.scene, "objects", icon='OBJECT_DATA')
        layout.prop_search(self, "replacement", context.scene, "objects", icon='MESH_DATA')
        layout.prop(self, "match_by")
        layout.prop(self, "placement")
        layout.prop(self, "selected_only")
        layout.prop(self, "rename")

    def execute(self, context):
        scene = context.scene
        part = scene.objects.get(self.part)
        repl = scene.objects.get(self.replacement)
        if part is None or not _is_part(part):
            self.report({'ERROR'}, "Choose the part to replace (a mesh object)")
            return {'CANCELLED'}
        if repl is None or not _is_part(repl):
            self.report({'ERROR'}, "Choose the object to replace it with (a mesh object)")
            return {'CANCELLED'}
        if repl == part or repl.data == part.data:
            self.report({'ERROR'}, "The replacement is a copy of the part itself")
            return {'CANCELLED'}
        if not len(repl.data.polygons):
            self.report({'ERROR'}, f"{repl.name} has no faces")
            return {'CANCELLED'}
        only = set(context.selected_objects) | {part} if self.selected_only else None
        try:
            r = replace(scene, part, repl, self.placement, by_shape=self.match_by == 'SHAPE', only=only,
                        rename=self.rename)
        except Exception as ex:                                # noqa: BLE001
            self.report({'ERROR'}, f"Could not replace the part: {ex}")
            return {'CANCELLED'}
        name = dict((k, n) for k, n, _ in PLACEMENTS)[r['mode']]
        n = len(r['copies'])
        msg = f"Replaced {n} cop{'y' if n == 1 else 'ies'} with {repl.name} ({name})"
        if r['freed']:
            msg += f"; {len(r['freed'])} old mesh(es) no longer used, dropped when the file is saved"
        self.report({'INFO'}, msg)
        ratio = r['size_ratio']
        if ratio and not (0.5 <= ratio <= 2.0):
            self.report({'WARNING'}, f"The replacement's volume is {ratio:.3g} times the part's: "
                        "check the units and scale")
        return {'FINISHED'}


def _menu(self, context):
    self.layout.separator()
    self.layout.operator_context = 'INVOKE_DEFAULT'
    self.layout.operator(BUCKETBUILDER_OT_replace_part.bl_idname, text="Replace Part...")


CLASSES = (BUCKETBUILDER_OT_replace_part,)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_make_links.append(_menu)


def unregister():
    bpy.types.VIEW3D_MT_make_links.remove(_menu)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
