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
import time

import bpy
import numpy as np
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatProperty, PointerProperty, StringProperty
from bpy.types import Operator, PropertyGroup

from . import props
from .labelcode import location_code, is_inside, rotation_code, rotation_part

DP_REPO = "calvin-young/blender-decal-press"
DIGITS = "888888"             # the widest location code, so every code fits the template's box
LETTERS = "WWW*"              # a wide rotation code
DEBOUNCE = 0.5                # seconds without a move before labels are redrawn
OWNER_KEY = "bb_label_owner"  # on a per-copy material: the object it belongs to
COPY_KEY = "bb_label_copy"    # on a per-copy material and image
IMAGE_KEY = "bb_label_image"  # on a per-copy material: its label image
LABEL_LETTER_MM = 3.0         # letter height of a label placed from the panel

_dirty = set()                # names of objects whose label may be out of date
_last_change = [0.0]
_undo_pending = [False]           # an undo happened: check every label at the next flush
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


DP_RELEASES = f"https://github.com/{DP_REPO}/releases"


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


def rotation_of(obj):
    """The part's rotation code relative to its mesh's own axes (rotation 0, 0, 0 = AAA)."""
    return rotation_code(rotation_part(obj.matrix_world))[0]


def lines_of(scene, lab, obj):
    """The label's text for obj, one string per line."""
    if lab.shows == 'ROTATION':
        return [lab.prefix + rotation_of(obj)]
    loc = lab.prefix + code_of(scene, obj)[0]
    return [loc, rotation_of(obj)] if lab.shows == 'BOTH' else [loc]


# ---------------------------------------------------------------------------
# the label on a mesh and its copies
# ---------------------------------------------------------------------------

def label_of(mesh):
    lab = getattr(mesh, "bucket_builder_label", None)
    return lab if lab is not None and lab.on and lab.template is not None else None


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


class _Text:
    """Decal settings with other text (and, for one line of two, half the box, moved up or
    down): Decal Press draws it in the template's layout."""

    def __init__(self, s, text, **over):
        self._s, self.text, self.letter_mm = s, text, 0.0
        self.__dict__.update(over)

    def __getattr__(self, name):
        return getattr(self._s, name)


def _template_text(lab):
    """What the template decal says: the widest text, so its box fits every code. Two lines are
    drawn in a box twice as high, so the template has about half the characters at twice the
    letter height (line_mm per line)."""
    if lab.shows == 'ROTATION':
        return lab.prefix + LETTERS
    one = lab.prefix + DIGITS
    return one[:(len(one) + 1) // 2] if lab.shows == 'BOTH' else one


def _shape_template(lab):
    """Set the template's text and letter height for what the label shows (Decal Press refits)."""
    s = lab.template.decal_press
    if lab.line_mm <= 0:
        lab.line_mm = s.letter_height if s.size_mode == 'HEIGHT' else 3.0
    height = lab.line_mm * (2.0 if lab.shows == 'BOTH' else 1.0)
    if s.size_mode != 'HEIGHT':
        s.size_mode = 'HEIGHT'
    if abs(s.letter_height - height) > 1e-6:
        s.letter_height = height
    text = _template_text(lab)
    if s.text != text:
        s.text = text


def label_pixels(dp, s, lines):
    """RGBA pixels of the label: one line as Decal Press draws it in the template's box, two
    lines each in half the box (top and bottom), same image size."""
    if len(lines) == 1:
        return dp.decal_pixels(_Text(s, lines[0]))
    h = s.height_mm
    pad = s.pad_mm / 2 if s.pad_mm >= 0 else s.pad_mm
    x0, y0, x1, y1 = s.canvas
    out = None
    for line, shift in zip(lines, (-h / 4, h / 4)):    # canvas down = text up
        px = dp.decal_pixels(_Text(s, line, height_mm=h / 2, pad_mm=pad,
                                   canvas=(x0, y0 + shift, x1, y1 + shift)))
        if out is None:
            out = px
        elif px.shape == out.shape:
            out[..., 3] = np.maximum(out[..., 3], px[..., 3])
        else:                                          # (never seen) fall back to one line
            return dp.decal_pixels(_Text(s, " ".join(lines)))
    return out


def draw(img, template, lines):
    """Draw the label's lines into img, laid out as the template decal (same box, same canvas)."""
    dp = decal_press()
    if dp is None:
        return False
    text = "\n".join(lines)
    rgba = label_pixels(dp, template.decal_press, lines)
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
            lines = lines_of(scene, lab, o)
            text = "\n".join(lines)
            if force or fresh or _drawn.get(img.session_uid) != (text, img.as_pointer()) \
                    or img.get(COPY_KEY) != text:
                if draw(img, template, lines):
                    drawn += 1
    return drawn


def attach(scene, obj, template, prefix=None, shows=None):
    """Make decal `template` on obj's mesh a dynamic label for every copy of the mesh."""
    mesh = obj.data
    lab = mesh.bucket_builder_label
    _busy[0] = True
    try:
        if prefix is not None:
            lab.prefix = prefix
        if shows is not None:
            lab.shows = shows
        lab.template = template
        s = template.decal_press
        lab.line_mm = s.letter_height if s.size_mode == 'HEIGHT' else 3.0
        lab.on = True
        _shape_template(lab)
    finally:
        _busy[0] = False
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
    _busy[0] = True
    lab.on = False
    lab.template = None
    _busy[0] = False
    if template is not None:
        s = template.decal_press
        if lab.line_mm > 0 and s.size_mode == 'HEIGHT':
            s.letter_height = lab.line_mm
        s.text = "Label"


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
    if _batches and (depsgraph.id_type_updated('MESH') or depsgraph.id_type_updated('MATERIAL')):
        _batches.clear()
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
    if not _dirty and not _undo_pending[0]:
        return None
    wait = DEBOUNCE - (time.monotonic() - _last_change[0])
    if wait > 0.02:
        return wait
    if _packing():
        return 0.5                              # never while packing; everything after
    try:
        context = bpy.context
        scene = context.scene
        context.view_layer.update()             # (never read data from a timer before this: monitor.py)
        if _undo_pending[0]:
            _undo_pending[0] = False
            _dirty.clear()
            if _labeled_meshes():
                refresh(scene)
            return None
        names = set(_dirty)
        _dirty.clear()
        objs = [scene.objects.get(n) for n in names]
        refresh(scene, [o for o in objs if o is not None])
    except Exception as e:                             # noqa: BLE001  (never break the timer)
        print("Bucket Builder labels:", e)
    return None


@persistent
def _on_undo(*_args):
    """Undo brings back the codes but not the pixels. Nothing is read or written here: data is only
    safe again once Blender has rebuilt its graph, so the timer brings every label up to date."""
    _meshes_cache[0] = 0.0
    _batches.clear()
    _undo_pending[0] = True
    _last_change[0] = time.monotonic()
    if not bpy.app.timers.is_registered(_flush):
        bpy.app.timers.register(_flush, first_interval=DEBOUNCE)


@persistent
def _on_load(*_args):
    _batches.clear()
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
# showing the labels in Solid view
# ---------------------------------------------------------------------------
# Blender's Solid view doesn't show layered textures; Decal Press draws its decals on top, but the
# copies' label images are not Decal Press decals, so they are drawn here the same way (the owner
# saw nothing on his copies in 1.9.0).

_shader = []
_batches = {}                 # mesh name -> batch of the label's faces (shared by the copies)
_draw_handle = []


def _label_shader():
    if not _shader:
        import gpu
        iface = gpu.types.GPUStageInterfaceInfo("bucket_builder_label_iface")
        iface.smooth("VEC2", "uvInterp")
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant("MAT4", "viewProjection")
        info.push_constant("MAT4", "objectMatrix")
        info.sampler(0, "FLOAT_2D", "image")
        info.vertex_in(0, "VEC3", "pos")
        info.vertex_in(1, "VEC2", "uv")
        info.vertex_out(iface)
        info.fragment_out(0, "VEC4", "fragColor")
        info.vertex_source(
            "void main() {"
            "  uvInterp = uv;"
            "  gl_Position = viewProjection * objectMatrix * vec4(pos, 1.0);"
            "  gl_Position.z -= 0.000002 * gl_Position.w;"
            "}")
        info.fragment_source(
            "void main() {"
            "  if (any(lessThan(uvInterp, vec2(0.0))) || any(greaterThan(uvInterp, vec2(1.0))))"
            "    discard;"
            "  vec4 c = texture(image, uvInterp);"
            "  if (c.a < 0.004) discard;"
            "  fragColor = c;"
            "}")
        _shader.append(gpu.shader.create_from_info(info))
    return _shader[0]


def _mesh_batch(obj, lab, depsgraph):
    """The label's faces of obj's mesh as a batch (positions, label UVs), made once per mesh."""
    mesh = obj.data
    if mesh.name in _batches:
        return _batches[mesh.name]
    from gpu_extras.batch import batch_for_shader
    batch = None
    slots = template_slots(mesh, lab.template)
    uv_name = lab.template.decal_press.uv_map
    ev = obj.evaluated_get(depsgraph)
    me = ev.to_mesh()
    try:
        layer = me.uv_layers.get(uv_name)
        if layer is not None and slots:
            me.calc_loop_triangles()
            n = len(me.loop_triangles)
            tri_loops = np.empty(n * 3, dtype=np.int32)
            me.loop_triangles.foreach_get("loops", tri_loops)
            tri_mat = np.empty(n, dtype=np.int32)
            me.loop_triangles.foreach_get("material_index", tri_mat)
            loops = tri_loops.reshape(-1, 3)[np.isin(tri_mat, slots)].ravel()
            if len(loops):
                loop_vert = np.empty(len(me.loops), dtype=np.int32)
                me.loops.foreach_get("vertex_index", loop_vert)
                co = np.empty(len(me.vertices) * 3, dtype=np.float32)
                me.vertices.foreach_get("co", co)
                uv = np.empty(len(me.loops) * 2, dtype=np.float32)
                layer.data.foreach_get("uv", uv)
                batch = batch_for_shader(_label_shader(), "TRIS",
                                         {"pos": co.reshape(-1, 3)[loop_vert[loops]],
                                          "uv": uv.reshape(-1, 2)[loops]})
    finally:
        ev.to_mesh_clear()
    _batches[mesh.name] = batch
    return batch


def own_image(obj):
    """The label image obj shows, or None."""
    for slot in obj.material_slots:
        m = slot.material if slot.link == 'OBJECT' else None
        if m is not None and m.get(COPY_KEY) and m.get(OWNER_KEY) == obj.name:
            return m.get(IMAGE_KEY)
    return None


def _draw_solid():
    context = bpy.context
    space = context.space_data
    if space is None or space.shading.type != 'SOLID' or not space.overlay.show_overlays \
            or not getattr(context.scene, "decal_press_show_solid", True) or not _labeled_meshes():
        return
    import gpu
    try:
        depsgraph = context.evaluated_depsgraph_get()
        shader = _label_shader()
        vp = context.region_data.perspective_matrix
    except Exception:                                  # noqa: BLE001
        return
    # Only the faces turned toward the viewer, barely pulled toward it: the label's faces on the far
    # side of a part were drawn through it (1.9.1: "looking into the shell"). The pull was 0.00005 of
    # w, which at a 0.01 clip start and 300 mm away is about 200 mm.
    gpu.state.depth_test_set("LESS_EQUAL")
    gpu.state.depth_mask_set(False)
    gpu.state.blend_set("ALPHA")
    gpu.state.face_culling_set("BACK")
    try:
        for obj in context.visible_objects:
            if obj.type != 'MESH' or obj.data is None:
                continue
            lab = label_of(obj.data)
            img = own_image(obj) if lab is not None else None
            if img is None:
                continue
            batch = _mesh_batch(obj, lab, depsgraph)
            if batch is None:
                continue
            gpu.state.face_culling_set("FRONT" if obj.matrix_world.is_negative else "BACK")   # (mirrored)
            shader.bind()
            shader.uniform_float("viewProjection", vp)
            shader.uniform_float("objectMatrix", obj.matrix_world)
            shader.uniform_sampler("image", gpu.texture.from_image(img))
            batch.draw(shader)
    except Exception:                                  # noqa: BLE001  (never break the viewport)
        pass
    finally:
        gpu.state.face_culling_set("NONE")
        gpu.state.blend_set("NONE")
        gpu.state.depth_test_set("NONE")


# ---------------------------------------------------------------------------
# settings and operators
# ---------------------------------------------------------------------------

_busy = [False]


def _on_layout(self, context):
    """Prefix or contents changed: refit the template and redraw every copy."""
    if _busy[0] or not self.on or self.template is None:
        return
    _shape_template(self)
    refresh(context.scene, copies(context.scene, self.id_data), force=True)


SHOWS = (('LOCATION', "Location", "Where the part sits in its bucket: XXYYZZ, 00 to 99 per axis"),
         ('ROTATION', "Rotation", "How the part is turned: three letters, A = 0 to X = 345 degrees "
                                  "in 15 degree steps about X, Y and Z (AAA = as modeled)"),
         ('BOTH', "Both", "Location above rotation, on two lines"))


class BucketBuilderLabel(PropertyGroup):
    """On a mesh: the dynamic label its copies show."""
    on: BoolProperty(default=False)
    shows: EnumProperty(name="Shows", items=SHOWS, default='LOCATION', update=_on_layout)
    template: PointerProperty(type=bpy.types.Image)
    line_mm: FloatProperty(default=0.0)       # letter height of one line, as placed
    prefix: StringProperty(name="Prefix", default="", update=_on_layout,
                           description="Text before the first code, e.g. L- gives L-505050")
    letter_height: FloatProperty(name="Letter Height", default=LABEL_LETTER_MM, min=0.5, soft_min=2.0,
                                 soft_max=10.0, precision=1, subtype='DISTANCE', unit='NONE',
                                 description="Height of the capital letters of a new label, in mm "
                                             "(2 mm is about the smallest that reads on a print)")


class BUCKETBUILDER_OT_get_decal_press(Operator):
    bl_idname = "bucketbuilder.get_decal_press"
    bl_label = "Get Decal Press"
    bl_description = ("Open Decal Press's releases page in the browser. Download the newest zip, then "
                      "drag it into Blender (or Preferences > Get Extensions > Install from Disk)")

    def execute(self, context):
        bpy.ops.wm.url_open(url=DP_RELEASES)
        return {'FINISHED'}


def placer_ready():
    """Decal Press is installed, turned on, and its Place Decal operator is registered (an add-on
    can be listed while it is being reinstalled: the owner saw "could not be found" in 1.9.0)."""
    if decal_press() is None:
        return False
    try:
        bpy.ops.decal_press.place.get_rna_type()
        return True
    except Exception:                                  # noqa: BLE001
        return False


_placing = {}                 # a running Add Label: scene name, decals before, when it started
PLACE_TIMEOUT = 900.0         # seconds: stop waiting for a placement after this


def placing():
    return bool(_placing)


def _decal_names():
    return {img.name for img in bpy.data.images if getattr(img, "decal_press", None) is not None
            and img.decal_press.is_decal}


def _watch_place():
    """After Add Label: once Decal Press's placer has finished, the decal it made becomes the label."""
    dp = decal_press()
    if not _placing or dp is None:
        _placing.clear()
        return None
    if getattr(dp, "_place_handles", None) and time.monotonic() - _placing["t"] < PLACE_TIMEOUT:
        return 0.2                                       # still placing
    info = dict(_placing)
    _placing.clear()
    try:
        context = bpy.context
        context.view_layer.update()
        scene = bpy.data.scenes.get(info["scene"]) or context.scene
        made = [bpy.data.images[n] for n in _decal_names() - info["before"] if n in bpy.data.images]
        made = [img for img in made if img.decal_press.kind == 'TEXT']
        if made:
            img = made[-1]
            objs = [o for o in dp.decal_objects(img) if o.name in scene.objects]
            if objs:
                obj = objs[0]
                attach(scene, obj, img)
                _meshes_cache[0] = 0.0
                try:
                    win = context.window_manager.windows[0]
                    with context.temp_override(window=win):
                        bpy.ops.ed.undo_push(message="Add Label")
                except Exception:                      # noqa: BLE001  (no window: tests)
                    pass
    except Exception as e:                             # noqa: BLE001
        print("Bucket Builder labels:", e)
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            area.tag_redraw()
    return None


class BUCKETBUILDER_OT_label_add(Operator):
    bl_idname = "bucketbuilder.label_add"
    bl_label = "Add Label"
    bl_description = ("Click on the part where the label goes. Every copy of the part then shows its "
                      "own label: where it sits in the bucket, how it is turned, or both")
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return context.mode == 'OBJECT' and o is not None and o.type == 'MESH' and placer_ready()

    def invoke(self, context, event):
        o = context.active_object
        if label_of(o.data) is not None:
            self.report({'INFO'}, "This part has a label: remove it first to place a new one")
            return {'CANCELLED'}
        lab = o.data.bucket_builder_label
        new = context.scene.decal_press_new
        new.kind = 'TEXT'
        new.text = (lab.prefix + LETTERS) if lab.shows == 'ROTATION' else (lab.prefix + DIGITS)
        new.letter_height = lab.letter_height
        _placing.clear()
        _placing.update(scene=context.scene.name, before=_decal_names(), t=time.monotonic())
        try:
            res = bpy.ops.decal_press.place('INVOKE_DEFAULT')
        except Exception as e:                         # noqa: BLE001
            _placing.clear()
            self.report({'ERROR'}, f"Decal Press could not start placing: {e}")
            return {'CANCELLED'}
        if 'RUNNING_MODAL' not in res and 'FINISHED' not in res:
            _placing.clear()
            return {'CANCELLED'}
        if not bpy.app.timers.is_registered(_watch_place):
            bpy.app.timers.register(_watch_place, first_interval=0.2)
        return {'FINISHED'}

    def execute(self, context):
        return {'CANCELLED'}


class BUCKETBUILDER_OT_label_location(Operator):
    bl_idname = "bucketbuilder.label_location"
    bl_label = "Use Its Decal"
    bl_description = ("Turn the part's last text decal (placed with Decal Press) into its label, "
                      "instead of placing a new one")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return decal_press() is not None and o is not None and o.type == 'MESH'

    def execute(self, context):
        o = context.active_object
        img = last_text_decal(o)
        if img is None:
            self.report({'ERROR'}, "The part has no text decal: use Add Label")
            return {'CANCELLED'}
        n = attach(context.scene, o, img)
        _meshes_cache[0] = 0.0
        k = len(copies(context.scene, o.data))
        self.report({'INFO'}, f"Label on {k} cop{'y' if k == 1 else 'ies'} ({n} drawn)")
        return {'FINISHED'}


class BUCKETBUILDER_OT_label_update(Operator):
    bl_idname = "bucketbuilder.label_update"
    bl_label = "Update Labels"
    bl_description = "Redraw every label now (they also update by themselves after a move)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = refresh(context.scene, force=True)
        self.report({'INFO'}, f"{n} labels drawn")
        return {'FINISHED'}


class BUCKETBUILDER_OT_label_remove(Operator):
    bl_idname = "bucketbuilder.label_remove"
    bl_label = "Remove Label"
    bl_description = "Take the label off every copy of the active part"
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
    """The Labels panel's contents (ui.BUCKETBUILDER_PT_labels): what the label shows, then one
    button that places it; the copies follow by themselves."""
    if decal_press() is None:
        col = layout.column()
        col.label(text="Labels are drawn by Decal Press,", icon='INFO')
        col.label(text="a free add-on of the same author.")
        col.operator("bucketbuilder.get_decal_press", icon='URL')
        col.label(text="Then drag its zip into Blender.")
        return
    o = context.active_object
    if o is None or o.type != 'MESH':
        layout.label(text="Select a part to label")
        return
    settings = o.data.bucket_builder_label
    lab = label_of(o.data)
    col = layout.column()
    col.use_property_split = True
    col.use_property_decorate = False
    col.row().prop(settings, "shows", expand=True)
    col.prop(settings, "prefix")
    if lab is None:
        col.prop(settings, "letter_height")
        row = layout.row()
        row.scale_y = 1.4
        if placing():
            row.label(text="Click on the part where the label goes", icon='RESTRICT_SELECT_OFF')
            return
        row.operator_context = 'INVOKE_DEFAULT'
        row.operator("bucketbuilder.label_add", icon='ADD')
        if last_text_decal(o) is not None:
            layout.operator("bucketbuilder.label_location", icon='EYEDROPPER')
        return
    group = copies(context.scene, o.data)
    inside = code_of(context.scene, o)[1]
    box = layout.box()
    box.label(text=f"Label on {len(group)} cop{'y' if len(group) == 1 else 'ies'}", icon='CHECKMARK')
    box.label(text="This one: " + " / ".join(lines_of(context.scene, lab, o))
              + ("" if inside or lab.shows == 'ROTATION' else "  (outside the volume)"))
    row = layout.row(align=True)
    row.operator("bucketbuilder.label_update", icon='FILE_REFRESH')
    row.operator("bucketbuilder.label_remove", icon='X')


CLASSES = (BucketBuilderLabel, BUCKETBUILDER_OT_get_decal_press, BUCKETBUILDER_OT_label_add,
           BUCKETBUILDER_OT_label_location, BUCKETBUILDER_OT_label_update, BUCKETBUILDER_OT_label_remove)
_HANDLERS = (('depsgraph_update_post', _on_depsgraph), ('undo_post', _on_undo), ('redo_post', _on_undo),
             ('load_post', _on_load), ('save_pre', _on_save))


class DecalPressProvider:
    """Bucket Builder's labels as Decal Press sees them (Decal Press DECISIONS D-022): Decal Press lists
    them with the part's decals and can place them from its own panel."""
    API_VERSION = 1
    title = "Bucket Builder"
    url = "https://github.com/calvin-young/blender-bucket-builder/releases"
    kinds = [(k, n, d) for k, n, d in SHOWS]

    @staticmethod
    def sample_text(kind, prefix=""):
        return (prefix + LETTERS) if kind == 'ROTATION' else (prefix + DIGITS)

    @staticmethod
    def attach(context, obj, image, kind, prefix=""):
        n = attach(context.scene, obj, image, prefix=prefix, shows=kind)
        _meshes_cache[0] = 0.0
        return n

    @staticmethod
    def describe(obj):
        if obj is None or obj.type != 'MESH' or obj.data is None:
            return None
        lab = label_of(obj.data)
        if lab is None:
            return None
        scene = bpy.context.scene
        name = dict((k, n) for k, n, _d in SHOWS).get(lab.shows, "Label")
        return {"kind": name + " label", "text": " / ".join(lines_of(scene, lab, obj)),
                "copies": len(copies(scene, obj.data))}

    @staticmethod
    def remove(context, obj):
        detach(context.scene, obj.data)
        _meshes_cache[0] = 0.0


PROVIDERS = "decal_press_label_providers"


def register():
    bpy.app.driver_namespace.setdefault(PROVIDERS, {})["bucket_builder"] = DecalPressProvider
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Mesh.bucket_builder_label = PointerProperty(type=BucketBuilderLabel)
    if not bpy.app.background:
        _draw_handle.append(bpy.types.SpaceView3D.draw_handler_add(_draw_solid, (), 'WINDOW', 'POST_VIEW'))
    for name, fn in _HANDLERS:
        getattr(bpy.app.handlers, name).append(fn)


def unregister():
    reg = bpy.app.driver_namespace.get(PROVIDERS)
    if reg is not None and reg.get("bucket_builder") is DecalPressProvider:
        del reg["bucket_builder"]
    for name, fn in _HANDLERS:
        lst = getattr(bpy.app.handlers, name)
        if fn in lst:
            lst.remove(fn)
    while _draw_handle:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle.pop(), 'WINDOW')
    _batches.clear()
    _shader.clear()
    for fn in (_flush, _watch_place):
        if bpy.app.timers.is_registered(fn):
            bpy.app.timers.unregister(fn)
    del bpy.types.Mesh.bucket_builder_label
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
