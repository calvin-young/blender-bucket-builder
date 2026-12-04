# SPDX-License-Identifier: GPL-3.0-or-later
"""Location labels (bucket_builder/labels.py) with Decal Press, in background Blender: a label
placed on one copy shows on every linked copy with its own code, a move redraws only that copy
after the pause, nothing is redrawn while the packer runs, a new copy gets its own image, undo
and save / reopen keep the pixels, Remove Label leaves the copies as they were.

Needs Decal Press installed and enabled in the same profile as Bucket Builder:

    blender --background --python tests/blender_labels_test.py [-- --count 200]
"""

import importlib
import os
import sys
import tempfile
import time

import addon_utils
import bpy
import numpy as np

for mod in ("bl_ext.user_default.bucket_builder", "bl_ext.user_default.decal_press"):
    if mod not in bpy.context.preferences.addons:
        addon_utils.enable(mod, default_set=True)
PKG = next(m for m in bpy.context.preferences.addons.keys() if m.endswith("bucket_builder"))
bb = importlib.import_module(PKG)
labels, lc, packing = bb.labels, bb.labelcode, bb.packing
dp = labels.decal_press()
FAILS = []
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
COUNT = int(argv[argv.index("--count") + 1]) if "--count" in argv else 0


def check(cond, label, detail=''):
    print(('  ok   ' if cond else '  FAIL ') + label + (f'   [{detail}]' if detail != '' else ''))
    if not cond:
        FAILS.append(label)


def part(name="part-001", size=(20.0, 20.0, 8.0)):
    bpy.ops.mesh.primitive_cube_add(size=1.0)
    o = bpy.context.active_object
    o.name = name
    o.data.vertices.foreach_set("co", (np.array([v.co for v in o.data.vertices]) * size).ravel())
    o.data.update()
    return o


def put_label(o, letter=3.0):
    top = [p.index for p in o.data.polygons if p.normal.z > 0.9]
    dp._prepare_slots(o)
    new = bpy.context.scene.decal_press_new
    new.kind, new.mode, new.text = 'TEXT', 'LAYER', "888888"
    return dp.new_decal(o, new, top, size_mode='HEIGHT', letter_height=letter)


def own_image(o):
    imgs = {s.material.get(labels.IMAGE_KEY) for s in o.material_slots
            if s.link == 'OBJECT' and s.material is not None and s.material.get(labels.COPY_KEY)}
    return imgs.pop() if len(imgs) == 1 else None


def alpha(img):
    px = np.empty(len(img.pixels), np.float32)
    img.pixels.foreach_get(px)
    return px.reshape(-1, 4)[:, 3]


def settle():
    """What the pause after a move does, without waiting for it."""
    bpy.context.view_layer.update()
    labels._last_change[0] -= 10.0
    return labels._flush()


def main():
    check(dp is not None, "Decal Press is installed and found")
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    st = bb.props.settings(scene)
    st.volume_align = 'CORNER'
    st.volume_offset = (0.0, 0.0, 0.0)
    lo, hi = np.zeros(3), np.array(st.volume_size)

    a = part()
    a.location = (10.0, 10.0, 4.0)
    img = put_label(a)
    check(img is not None and img.decal_press.is_decal, "Decal Press placed a text decal")
    places = [(190.0, 142.0, 190.0), (370.0, 274.0, 376.0), (100.0, 50.0, 20.0)]
    copies = [a]
    for i, p in enumerate(places):
        c = a.copy()
        c.name = f"part-{i + 2:03}"
        c.location = p
        scene.collection.objects.link(c)
        copies.append(c)
    bpy.context.view_layer.objects.active = a
    uv_before = np.array([d.uv[:] for d in a.data.uv_layers[img.decal_press.uv_map].data])

    bpy.context.view_layer.update()
    n = labels.attach(scene, a, img)
    check(n == 4, "attaching draws one image per copy", n)
    imgs = [own_image(o) for o in copies]
    check(all(imgs) and len({i.name for i in imgs}) == 4, "every copy has its own image")
    want = [lc.location_code(labels.part_center(o), lo, hi) for o in copies]
    check(want[1] == "505050", "the middle copy's code is 505050", want[1])
    check([i.get(labels.COPY_KEY) for i in imgs] == want, "each image shows its copy's code",
          [i.get(labels.COPY_KEY) for i in imgs])
    check(all(o.data == a.data for o in copies), "the copies still share one mesh")
    uv_after = np.array([d.uv[:] for d in a.data.uv_layers[img.decal_press.uv_map].data])
    check(uv_before.shape == uv_after.shape, "the label's UV map is still there")
    check(all(alpha(i).max() > 0.5 for i in imgs), "every image has ink")
    check(not np.array_equal(alpha(imgs[0]), alpha(imgs[1])), "different codes, different pixels")
    check(not any(s.link == 'OBJECT' for s in a.material_slots if not (s.material and s.material.get(labels.COPY_KEY))),
          "slots without the label stay the mesh's")

    # a move: only after the pause, only that copy
    c = copies[3]
    c.location = (300.0, 200.0, 100.0)
    labels._on_depsgraph(scene, bpy.context.evaluated_depsgraph_get())  # (background: call it)
    labels._dirty.add(c.name)
    labels._last_change[0] = time.monotonic()
    check(labels._flush() is not None, "nothing is redrawn before the pause")
    check(imgs[3].get(labels.COPY_KEY) == want[3], "the old code stays until then")
    packing.JOB['running'] = True
    check(settle() is not None, "nothing is redrawn while the packer runs")
    packing.JOB['running'] = False
    settle()
    new = lc.location_code(labels.part_center(c), lo, hi)
    check(imgs[3].get(labels.COPY_KEY) == new and new != want[3], "after the pause the moved copy shows its new code",
          new)
    check(imgs[0].get(labels.COPY_KEY) == want[0], "the others are unchanged")

    # turning a part about its center keeps its code
    c.rotation_euler = (0.0, 0.0, 0.7)
    labels._dirty.add(c.name)
    settle()
    check(imgs[3].get(labels.COPY_KEY) == new, "turning in place keeps the code")

    # a copy of a copy (what Alt+D does: the object-linked material comes along)
    d = c.copy()
    d.name = "part-009"
    d.location = (50.0, 250.0, 300.0)
    scene.collection.objects.link(d)
    check(own_image(d) == imgs[3], "a new copy starts out sharing its source's material")
    labels._dirty.add(d.name)
    settle()
    check(own_image(d) not in (None, imgs[3]) and own_image(c) == imgs[3],
          "after the pause it has its own image, the source keeps its own")
    check(own_image(d).get(labels.COPY_KEY) == lc.location_code(labels.part_center(d), lo, hi),
          "and its own code")
    copies.append(d)

    # prefix
    a.data.bucket_builder_label.prefix = "L-"
    check(own_image(a).get(labels.COPY_KEY) == "L-" + want[0], "a prefix redraws every copy",
          own_image(a).get(labels.COPY_KEY))

    # rotation labels (#71) and both on two lines
    from math import radians
    lab = a.data.bucket_builder_label
    lab.prefix = ""
    lab.shows = 'ROTATION'
    tpl = lab.template.decal_press
    check(tpl.text == "WWW*" and abs(tpl.letter_height - lab.line_mm) < 1e-6, "rotation: template refitted",
          (tpl.text, tpl.letter_height))
    check(own_image(a).get(labels.COPY_KEY) == "AAA", "a part as modeled shows AAA", own_image(a).get(labels.COPY_KEY))
    for o, rot, want_r in ((copies[1], (90, 0, 270), "GAS"), (copies[2], (90, 180, 0), "GMA"),
                           (copies[3], (30.1, 0, 0), "C*AA")):
        o.rotation_euler = tuple(radians(v) for v in rot)
        labels._dirty.add(o.name)
    settle()
    got = [own_image(o).get(labels.COPY_KEY) for o in copies[1:4]]
    check(got == ["GAS", "GMA", "C*AA"], "turned copies show their rotation codes (GAS, GMA, an asterisk)", got)
    copies[1].scale = (2.0, 0.5, 1.0)
    labels._dirty.add(copies[1].name)
    settle()
    check(own_image(copies[1]).get(labels.COPY_KEY) == "GAS", "scale doesn't change the rotation code")
    lab.shows = 'BOTH'
    check(abs(tpl.letter_height - 2 * lab.line_mm) < 1e-6, "both: the template's box is two lines high")
    im = own_image(copies[1])
    loc1 = lc.location_code(labels.part_center(copies[1]), lo, hi)
    check(im.get(labels.COPY_KEY) == loc1 + "\nGAS", "both: location above rotation", repr(im.get(labels.COPY_KEY)))
    w, h = im.size
    al = alpha(im).reshape(h, w)
    rows = np.nonzero(al.max(axis=1) > 0.5)[0]
    gaps = np.nonzero(np.diff(rows) > 1)[0]
    check(len(gaps) >= 1, "both: two separate lines of ink", len(gaps))
    lab.shows = 'LOCATION'
    check(abs(tpl.letter_height - lab.line_mm) < 1e-6 and tpl.text == "888888", "back to location: one line again")

    # save and reopen: the images are packed, the codes still match
    path = os.path.join(tempfile.mkdtemp(), "labels.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    scene = bpy.context.scene
    a2 = scene.objects["part-001"]
    i2 = own_image(a2)
    check(i2 is not None and i2.packed_file is not None, "a label image is packed in the file")
    check(i2 is not None and alpha(i2).max() > 0.5, "and has its pixels after reopening")
    check(labels.refresh(scene) == 0, "nothing needs redrawing after reopening")

    # remove
    labels.detach(scene, a2.data)
    check(all(s.link == 'DATA' for o in scene.objects for s in o.material_slots), "Remove Label: slots back to the mesh")
    check(not [m for m in bpy.data.materials if m.get(labels.COPY_KEY)], "no per-copy material left")
    check(not [i for i in bpy.data.images if i.get(labels.COPY_KEY) is not None and i.users], "no label image in use")

    if COUNT:
        bpy.ops.wm.read_homefile(use_empty=True)
        scene = bpy.context.scene
        a = part()
        img = put_label(a)
        rng = np.random.default_rng(0)
        for i in range(COUNT - 1):
            c = a.copy()
            c.location = rng.uniform((10, 10, 4), (370, 274, 376))
            scene.collection.objects.link(c)
        bpy.context.view_layer.update()
        t = time.perf_counter()
        n = labels.attach(scene, a, img)
        t1 = time.perf_counter() - t
        objs = [o for o in scene.objects if o.data == a.data][:20]
        for o in objs:
            o.location.x += 30.0
            labels._dirty.add(o.name)
        t = time.perf_counter()
        settle()
        t2 = time.perf_counter() - t
        print(f"  {COUNT} copies: attach {t1:.2f} s ({n} drawn), 20 moved {t2:.3f} s")
        check(n == COUNT, f"{COUNT} copies drawn")

    print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")


try:
    main()
except Exception:
    import traceback
    traceback.print_exc()
    FAILS.append("exception")
sys.exit(1 if FAILS else 0)
