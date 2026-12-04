# SPDX-License-Identifier: GPL-3.0-or-later
"""Location labels: every copy of a part shows where it sits in the bucket (#70).

The design is docs/proposals/dynamic-labels.md. In short:

* The label is placed once, on one copy, as a Decal Press text decal (Decal
  Press does the placing, the UVs and the drawing; it is a separate add-on,
  installed on request). Its image becomes the label's *template*; the mesh
  remembers it (`Mesh.bucket_builder_label`).
* Every object using that mesh (linked copies) gets the decal's material
  slots as object-linked slots, each with its own copy of the material whose
  label texture is the object's own image. The mesh, its UVs and the label's
  place are shared; only the pixels differ.
* The code (labelcode.location_code) is worked out from the center of the
  part's own bounding box in the bucket's volume, and an image is redrawn
  only when its code changed: after things stop moving (DEBOUNCE), never
  while the packer runs; when the packer finishes, everything that moved is
  brought up to date.
"""

import importlib
import tempfile
import time

import bpy
import numpy as np
from bpy.app.handlers import persistent
from bpy.props import EnumProperty, PointerProperty, StringProperty
from bpy.types import Operator, PropertyGroup

from . import props
from .labelcode import location_code, is_inside

DP_REPO = "calvin-young/blender-decal-press"
DIGITS = "888888"             # the widest code, so every code fits the template's box
DEBOUNCE = 0.5                # seconds without a move before labels are redrawn
OWNER_KEY = "bb_label_owner"  # on a per-copy material: the object it belongs to
COPY_KEY = "bb_label_copy"    # on a per-copy material and image
IMAGE_KEY = "bb_label_image"  # on a per-copy material: its label image
LABEL_LETTER_MM = 3.0         # letter height of a label placed from the panel

_dirty = set()                # names of objects whose label may be out of date
_last_change = [0.0]
_drawn = {}                   # image session_uid -> (text, pointer): what its pixels show


# ---------------------------------------------------------------------------
# Decal Press
# ---------------------------------------------------------------------------

def decal_press():
    """Decal Press's module, or None when it is not installed and enabled."""
    for key in bpy.context.preferences.addons.keys():
        if key == "decal_press" or key.endswith(".decal_press"):
            try:
                return importlib.import_module(key)
            except Exception:                          # noqa: BLE001
                return None
    return None


def install_decal_press():
    """Download the newest Decal Press release and install it as an extension. (ok, message)."""
    if not bpy.app.online_access:
        return False, ("Online access is off: turn on Allow Online Access in Preferences > System, "
                       f"or install Decal Press from github.com/{DP_REPO}/releases")
    try:
        from . import fetch
        tag, path = fetch.decal_press_zip(tempfile.mkdtemp(prefix="bb-decal-press-"))
        bpy.ops.extensions.package_install_files(filepath=path, repo="user_default",
                                                 enable_on_install=True)
    except Exception as e:                             # noqa: BLE001  (offline, no such release)
        return False, f"Could not install Decal Press: {e}"
    if decal_press() is None:
        return False, "Decal Press was downloaded but did not turn on: enable it in Preferences > Add-ons"
    return True, f"Installed Decal Press {tag}"


# ---------------------------------------------------------------------------
# where a part is
# ---------------------------------------------------------------------------

def part_center(obj):
    """The center of the part's own bounding box, in world coordinates (scene units).
    Turning a part about that center does not change it."""
    c = np.array(obj.bound_box, dtype=float).mean(axis=0)
    m = np.array(obj.matrix_world, dtype=float)
    return m[:3, :3] @ c + m[:3, 3]


def volume_of(scene, obj):
    """(lo, hi) of the build volume of the bucket obj is in, in scene units."""
    from . import buckets, packing
    st = props.settings(scene)
    i = buckets.bucket_of(scene, obj)
    lo, hi = buckets.box_mm(st, st.bucket_live if i is None else i)
    k = packing.mm_per_unit(scene, [obj])
    return lo / k, hi / k


def code_of(scene, obj):
    lo, hi = volume_of(scene, obj)
    c = part_center(obj)
    return location_code(c, lo, hi), is_inside(c, lo, hi)


# ---------------------------------------------------------------------------
# the label on a mesh and its copies
# ---------------------------------------------------------------------------

def label_of(mesh):
    lab = getattr(mesh, "bucket_builder_label", None)
    return lab if lab is not None and lab.kind != 'NONE' and lab.template is not None else None


def copies(scene, mesh):
    """The objects of the scene that show `mesh`, by name."""
    return sorted((o for o in scene.objects if o.type == 'MESH' and o.data == mesh), key=lambda o: o.name)


def _tex_nodes(mat, img):
    if mat is None or mat.node_tree is None:
        return []
    return [n for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image == img]


def template_slots(mesh, template):
    """Indices of the mesh's material slots whose material shows the template."""
    return [i for i, m in enumerate(mesh.materials) if _tex_nodes(m, template)]


def text_for(lab, code):
    return f"{lab.prefix}{code}"


class _Text:
    """Decal settings with other text: Decal Press draws it in the template's layout."""

    def __init__(self, s, text):
        self._s, self.text, self.letter_mm = s, text, 0.0

    def __getattr__(self, name):
        return getattr(self._s, name)


def draw(img, template, text):
    """Draw `text` into img, laid out as the template decal (same box, same canvas)."""
    dp = decal_press()
    if dp is None:
        return False
    rgba = dp.decal_pixels(_Text(template.decal_press, text))
    h, w = rgba.shape[:2]
    if tuple(img.size) != (w, h):
        img.source = 'GENERATED'
        img.generated_width, img.generated_height = w, h
    img.pixels.foreach_set(rgba.ravel())
    img.update()
    img[COPY_KEY] = text
    _drawn[img.session_uid] = (text, img.as_pointer())
    return True


def _owned(obj, slot_index):
    """The object's own per-copy material in this slot, or None (missing, or shared by copies)."""
    slot = obj.material_slots[slot_index]
    mat = slot.material if slot.link == 'OBJECT' else None
    if mat is None or mat.get(OWNER_KEY) != obj.name:     # missing, or a copy's (Alt+D)
        return None
    img = mat.get(IMAGE_KEY)
    return mat if img is not None and _tex_nodes(mat, img) else None


def refresh(scene, objects=None, force=False):
    """Bring the labels of `objects` (default: every labeled part) up to date: give every copy
    of a labeled mesh its own material and image, and redraw images whose code changed.
    Returns the number of images drawn."""
    dp = decal_press()
    if dp is None:
        return 0
    groups = {}
    for o in (objects if objects is not None else scene.objects):
        if o.type == 'MESH' and o.data is not None and label_of(o.data) is not None:
            groups.setdefault(o.data, set()).add(o.name)
    drawn = 0
    for mesh, names in groups.items():
        lab = label_of(mesh)
        template = lab.template
        slots = template_slots(mesh, template)
        if not slots:
            continue
        group = copies(scene, mesh)
        peers = {}                       # per-copy material name -> objects showing it
        for o in group:
            for i in slots:
                slot = o.material_slots[i]
                if slot.link == 'OBJECT' and slot.material is not None:
                    peers[slot.material.name] = peers.get(slot.material.name, 0) + 1
        for o in group:
            mats = [_owned(o, i) for i in slots]
            imgs = {m.get(IMAGE_KEY) for m in mats if m is not None}
            fresh = None in mats or len(imgs) != 1
            if not fresh and not force and o.name not in names:
                continue
            if fresh:
                img = bpy.data.images.new(f"Label {o.name}", 4, 4, alpha=True)
                img.alpha_mode = 'STRAIGHT'
                img[COPY_KEY] = ""
                for i in slots:
                    slot = o.material_slots[i]
                    old = slot.material if slot.link == 'OBJECT' else None
                    if old is not None and old.name in peers:
                        peers[old.name] -= 1
                    mat = mesh.materials[i].copy()
                    mat[OWNER_KEY], mat[COPY_KEY], mat[IMAGE_KEY] = o.name, True, img
                    mat.name = f"{mesh.materials[i].name} {o.name}"
                    for n in _tex_nodes(mat, template):
                        n.image = img
                    slot.link = 'OBJECT'
                    slot.material = mat
                    peers[mat.name] = 1
            else:
                img = imgs.pop()
            code, _inside = code_of(scene, o)
            text = text_for(lab, code)
            if force or fresh or _drawn.get(img.session_uid) != (text, img.as_pointer()) \
                    or img.get(COPY_KEY) != text:
                if draw(img, template, text):
                    drawn += 1
    return drawn


def attach(scene, obj, template, prefix=""):
    """Make decal `template` on obj's mesh a location label for every copy of the mesh."""
    mesh = obj.data
    lab = mesh.bucket_builder_label
    lab.prefix = prefix
    lab.template = template
    lab.kind = 'LOCATION'
    s = template.decal_press
    if s.text != prefix + DIGITS:
        s.text = prefix + DIGITS        # Decal Press refits the box for the widest code
    return refresh(scene, copies(scene, mesh), force=True)


def detach(scene, mesh):
    """Remove the label from every copy of mesh: slots back to the mesh's materials,
    per-copy materials and images dropped. The template decal stays, as Decal Press made it."""
    lab = mesh.bucket_builder_label
    template = lab.template
    for o in copies(scene, mesh):
        for i, slot in enumerate(o.material_slots):
            m = slot.material if slot.link == 'OBJECT' else None
            if m is not None and m.get(COPY_KEY):
                img = m.get(IMAGE_KEY)
                slot.link = 'DATA'
                bpy.data.materials.remove(m)
                if img is not None and img.users == 0:
                    bpy.data.images.remove(img)
    lab.kind = 'NONE'
    lab.template = None
    if template is not None:
        template.decal_press.text = "Label"


def last_text_decal(obj):
    """The text decal on obj that Decal Press made last (highest slot), or None."""
    dp = decal_press()
    if dp is None or obj is None or obj.type != 'MESH':
        return None
    found = [img for img in dp.object_decals(obj) if img.decal_press.kind == 'TEXT']
    return found[-1] if found else None


# ---------------------------------------------------------------------------
# keeping them up to date
# ---------------------------------------------------------------------------

def _packing():
    try:
        from . import packing
        return bool(packing.JOB.get('running'))
    except Exception:                                  # noqa: BLE001
        return False


@persistent
def _on_depsgraph(scene, depsgraph):
    if not _labeled_meshes():
        return
    hit = False
    for u in depsgraph.updates:
        idb = u.id
        if isinstance(idb, bpy.types.Object) and u.is_updated_transform:
            o = idb.original
            if o.type == 'MESH' and o.data is not None and label_of(o.data) is not None:
                _dirty.add(o.name)
                hit = True
    if hit:
        _last_change[0] = time.monotonic()
        if not bpy.app.timers.is_registered(_flush):
            bpy.app.timers.register(_flush, first_interval=DEBOUNCE)


_meshes_cache = [0.0, False]


def _labeled_meshes():
    """Whether the file has any labeled mesh (checked at most twice a second)."""
    now = time.monotonic()
    if now - _meshes_cache[0] > 0.5:
        _meshes_cache[0] = now
        _meshes_cache[1] = any(label_of(m) is not None for m in bpy.data.meshes)
    return _meshes_cache[1]


def _flush():
    if not _dirty:
        return None
    wait = DEBOUNCE - (time.monotonic() - _last_change[0])
    if wait > 0.02:
        return wait
    if _packing():
        return 0.5                              # never while packing; everything after
    scene = bpy.context.scene
    names = set(_dirty)
    _dirty.clear()
    objs = [scene.objects.get(n) for n in names]
    try:
        refresh(scene, [o for o in objs if o is not None])
    except Exception as e:                             # noqa: BLE001  (never break the timer)
        print("Bucket Builder labels:", e)
    return None


@persistent
def _on_undo(*_args):
    """Undo brings back the codes but not the pixels: redraw what no longer matches."""
    _meshes_cache[0] = 0.0
    scene = bpy.context.scene
    for img in bpy.data.images:
        text = img.get(COPY_KEY)
        if text and _drawn.get(img.session_uid) != (text, img.as_pointer()):
            _drawn.pop(img.session_uid, None)
    if _labeled_meshes():
        refresh(scene)


@persistent
def _on_load(*_args):
    _drawn.clear()
    for img in bpy.data.images:                 # packed with the file: they show their code
        text = img.get(COPY_KEY)
        if text and img.packed_file is not None:
            _drawn[img.session_uid] = (text, img.as_pointer())
    _dirty.clear()
    _meshes_cache[0] = 0.0


@persistent
def _on_save(*_args):
    """Pack the label images drawn since the last save, so the .blend carries them."""
    for img in bpy.data.images:
        if img.get(COPY_KEY) and (img.is_dirty or not img.packed_file):
            img.pack()


# ---------------------------------------------------------------------------
# settings and operators
# ---------------------------------------------------------------------------

def _on_prefix(self, context):
    if self.kind != 'NONE' and self.template is not None:
        s = self.template.decal_press
        if s.text != self.prefix + DIGITS:
            s.text = self.prefix + DIGITS
        mesh = self.id_data
        refresh(context.scene, copies(context.scene, mesh), force=True)


class BucketBuilderLabel(PropertyGroup):
    """On a mesh: the dynamic label its copies show."""
    kind: EnumProperty(items=(('NONE', "None", ""),
                              ('LOCATION', "Location", "Where the part sits in the bucket: XXYYZZ")),
                       default='NONE')
    template: PointerProperty(type=bpy.types.Image)
    prefix: StringProperty(name="Prefix", default="", update=_on_prefix,
                           description="Text before the code, e.g. L- gives L-505050")


class BUCKETBUILDER_OT_install_decal_press(Operator):
    bl_idname = "bucketbuilder.install_decal_press"
    bl_label = "Install Decal Press"
    bl_description = (f"Download the newest Decal Press release from github.com/{DP_REPO} and install "
                      "it. Labels are drawn by it")

    def execute(self, context):
        ok, msg = install_decal_press()
        self.report({'INFO'} if ok else {'ERROR'}, msg)
        return {'FINISHED'} if ok else {'CANCELLED'}


class BUCKETBUILDER_OT_label_place(Operator):
    bl_idname = "bucketbuilder.label_place"
    bl_label = "Place Label"
    bl_description = ("Click on the part where its label goes (Decal Press's Place Decal). "
                      "Then press Make Location Label")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return decal_press() is not None and context.active_object is not None \
            and context.active_object.type == 'MESH'

    def invoke(self, context, event):
        new = context.scene.decal_press_new
        new.kind, new.mode, new.text = 'TEXT', 'LAYER', DIGITS
        new.letter_height = LABEL_LETTER_MM
        return bpy.ops.decal_press.place('INVOKE_DEFAULT')

    def execute(self, context):
        return {'CANCELLED'}


class BUCKETBUILDER_OT_label_location(Operator):
    bl_idname = "bucketbuilder.label_location"
    bl_label = "Make Location Label"
    bl_description = ("Turn the active part's last text decal into a location label: every copy of "
                      "the part shows where it sits in the bucket (XXYYZZ, 00 to 99 per axis)")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return decal_press() is not None and o is not None and o.type == 'MESH'

    def execute(self, context):
        o = context.active_object
        img = last_text_decal(o)
        if img is None:
            self.report({'ERROR'}, "Place a label on the part first (Place Label)")
            return {'CANCELLED'}
        n = attach(context.scene, o, img, prefix=o.data.bucket_builder_label.prefix)
        _meshes_cache[0] = 0.0
        k = len(copies(context.scene, o.data))
        self.report({'INFO'}, f"Location label on {k} cop{'y' if k == 1 else 'ies'} ({n} drawn)")
        return {'FINISHED'}


class BUCKETBUILDER_OT_label_update(Operator):
    bl_idname = "bucketbuilder.label_update"
    bl_label = "Update Labels"
    bl_description = "Redraw every location label now (they also update by themselves after a move)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = refresh(context.scene, force=True)
        self.report({'INFO'}, f"{n} labels drawn")
        return {'FINISHED'}


class BUCKETBUILDER_OT_label_remove(Operator):
    bl_idname = "bucketbuilder.label_remove"
    bl_label = "Remove Label"
    bl_description = "Take the location label off every copy of the active part"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and label_of(o.data) is not None

    def execute(self, context):
        detach(context.scene, context.active_object.data)
        _meshes_cache[0] = 0.0
        return {'FINISHED'}


def draw_panel(layout, context):
    """The Labels panel's contents (ui.BUCKETBUILDER_PT_labels)."""
    dp = decal_press()
    if dp is None:
        col = layout.column()
        col.label(text="Labels are drawn by Decal Press,", icon='INFO')
        col.label(text="a free add-on of the same author.")
        col.operator("bucketbuilder.install_decal_press", icon='IMPORT')
        return
    o = context.active_object
    if o is None or o.type != 'MESH':
        layout.label(text="Select a part")
        return
    lab = label_of(o.data)
    group = copies(context.scene, o.data)
    if lab is None:
        col = layout.column(align=True)
        col.operator_context = 'INVOKE_DEFAULT'
        col.operator("bucketbuilder.label_place", icon='RESTRICT_SELECT_OFF')
        col.operator("bucketbuilder.label_location", icon='EMPTY_AXIS')
        layout.prop(o.data.bucket_builder_label, "prefix")
        return
    code, inside = code_of(context.scene, o)
    box = layout.box()
    box.label(text=f"Location label on {len(group)} cop{'y' if len(group) == 1 else 'ies'}",
              icon='EMPTY_AXIS')
    box.label(text=f"This one: {text_for(lab, code)}" + ("" if inside else "  (outside the volume)"))
    layout.prop(lab, "prefix")
    row = layout.row(align=True)
    row.operator("bucketbuilder.label_update", icon='FILE_REFRESH')
    row.operator("bucketbuilder.label_remove", icon='X')


CLASSES = (BucketBuilderLabel, BUCKETBUILDER_OT_install_decal_press, BUCKETBUILDER_OT_label_place,
           BUCKETBUILDER_OT_label_location, BUCKETBUILDER_OT_label_update, BUCKETBUILDER_OT_label_remove)
_HANDLERS = (('depsgraph_update_post', _on_depsgraph), ('undo_post', _on_undo), ('redo_post', _on_undo),
             ('load_post', _on_load), ('save_pre', _on_save))


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Mesh.bucket_builder_label = PointerProperty(type=BucketBuilderLabel)
    for name, fn in _HANDLERS:
        getattr(bpy.app.handlers, name).append(fn)


def unregister():
    for name, fn in _HANDLERS:
        lst = getattr(bpy.app.handlers, name)
        if fn in lst:
            lst.remove(fn)
    if bpy.app.timers.is_registered(_flush):
        bpy.app.timers.unregister(_flush)
    del bpy.types.Mesh.bucket_builder_label
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
