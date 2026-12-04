# Proposal: dynamic labels (serial, location, rotation)

Status: **use cases 2 and 3 built** (location 2026-12-03, rotation and both 2026-12-04, unreleased on
main); use case 1 (serials) is a proposal.
Issues: use case 1 [#39](https://github.com/calvin-young/blender-bucket-builder/issues/39) (with
[#54](https://github.com/calvin-young/blender-bucket-builder/issues/54) Make Copies), use case 2
[#70](https://github.com/calvin-young/blender-bucket-builder/issues/70), use case 3
[#71](https://github.com/calvin-young/blender-bucket-builder/issues/71). Related Decal Press
proposals: [qr-and-instanced-labels.md](https://github.com/calvin-young/blender-decal-press/blob/main/docs/proposals/qr-and-instanced-labels.md)
(per-copy images through object-linked material slots) and
[shared-decals.md](https://github.com/calvin-young/blender-decal-press/blob/main/docs/proposals/shared-decals.md)
(design vs. placement).

**Request (owner, 2026-12-03):** serial-number parts blur the line between Bucket Builder and
Decal Press: make labels a Bucket Builder feature that depends on Decal Press, with a button that
installs Decal Press when it's missing. Three use cases:

1. *Serials:* "I want to pack 50 of these (or however many fit) and each one labeled sequentially
   with this prefix (e.g. SN-0001)".
2. *Location* (first): "each part has a label that indicates its location in the bucket ...
   XXYYZZ where 000000 is closest to the origin, 999999 furthest, 505050 smack in the middle ...
   the label would dynamically change as the part moves around the bucket."
3. *Rotation:* a three-letter code counting 15° steps about X, Y and Z (A = 0°, B = 15° ...
   X = 345°): AAA = no rotation, GAS = 90° about X, 0° about Y, 270° about Z. For diagnostic
   buckets: one part with a location and a rotation label, copied across the bucket.

Also: Bucket Builder should expose the common controls (export a 3MF, repair a part) so users
don't jump between tools.

## Existing solutions looked at

| What | How close | Missing |
|---|---|---|
| Netfabb's part labels (owner's reference in #39) | serials on copies, engraved or embossed | geometry only; no location or rotation codes; not in Blender |
| Label & QR Plate Maker, Physical QR Code Generator (Superhive, paid) | text and QR plates | separate meshes, nothing per copy, nothing dynamic (see the Decal Press proposal's table) |
| Decal Press (ours) | places a text decal on a part, draws it, exports layered 3MF | one decal = one image: linked copies all show the same text |
| Blender drivers / Geometry Nodes string-to-curves | a text that follows a property | geometry, not a print texture; GN instances can't carry per-copy textures to 3MF |

Nothing found that writes a per-copy, position-dependent texture label. Built here, on Decal Press.

## Architecture (all three use cases)

**One placement, many images.** The label is placed once, on one copy, with Decal Press (Place
Decal: click where it goes, letter height 3 mm by default). Decal Press makes the UV map, the
canvas (the image covers the label's faces, D-014 there) and the box. That decal becomes the
label's **template**; the mesh remembers it (`Mesh.bucket_builder_label`: kind, template,
prefix). Linked copies share the mesh, so they share the UVs and the label's place.

**Per-copy pixels through object-linked slots.** Each copy's material slots that show the template
are switched to *object-linked* (a Blender feature: a slot can belong to the object, not the
mesh) and given the copy's own copy of the material, whose label texture is the copy's own
image. Only pixels differ. A copy made later (Alt+D carries the object-linked material along)
is noticed by the material's owner tag and given its own material and image.

**Drawing.** Bucket Builder asks Decal Press to draw a different text in the template's layout
(`decal_pixels` on the template's settings with the text swapped). The template's text is set to
the widest code (`888888`, with the prefix) so its box fits every code; narrower codes are
centered at the same letter height. The per-copy images are plain images (not Decal Press
decals), packed on save, redrawn on undo when their pixels no longer match.

**Codes are pure functions** (`bucket_builder/labelcode.py`, no Blender, tested in
`tests/test_labelcode.py`): `location_code(center, lo, hi)`, `rotation_code(R)`, and their
inverses for reading a part back.

| Use case | Text | Changes when |
|---|---|---|
| 1 Serial | `prefix + n` with a format (`SN-{n:04}`); `n` stored on the object (`bb:n`), set by Make Copies / Number Copies (order: by name, by position, or packing order: owner's pick) | never by itself; renumbering is an action |
| 2 Location | `prefix + XXYYZZ` | the part moves (debounced) |
| 3 Rotation | `XYZ` letters, e.g. `GAS`, `C*AA` | the part turns (debounced) |
| 2 + 3 Both | location above rotation, two lines: `505050` / `GAS` (**decided**, owner 2026-12-04: one label, two lines) | either |

Use case 1 is the same machinery with a static text; it pairs with #54's Make Copies dialog
("How many in all: 50 / as many as fit", "Label: SN-{n:04}"), then packs.

### Location: how it is measured

* **The point:** the center of the part's *own* bounding box (its local box, moved and turned
  with it), not the world-axis box. Turning a part in place keeps its code; the world box's
  center would wander as the part turns. (Assumed; the alternative is the mesh's centroid,
  slower and no more useful.)
* **The volume:** the bucket the part belongs to (several buckets: each its own), the full build
  volume, not shrunk by the wall clearance (**decided**, owner 2026-12-04).
* **Per axis:** `floor(100 · (c − lo) / (hi − lo))`, clamped to 0 - 99. The middle lands on 50,
  the far wall on 99; a part outside the volume shows 00 or 99 on that axis and the panel says
  "outside the volume".
* **What two digits mean** on the default HP MJF 5600 volume (380 x 284 x 380 mm): one step is
  **3.8 mm in X, 2.84 mm in Y, 3.8 mm in Z**; a code names a cell, and reading it back
  (`location_center`) is within half a step (1.9 / 1.42 / 1.9 mm) of the part's center. Three
  digits per axis would be 0.4 mm, finer than anyone reads off a part; two is right.

### Rotation: how it is measured (use case 3, built)

* **Relative to the part's reference orientation:** the orientation the label was placed in, or
  the mesh's own axes (object rotation with the scale removed). Proposed: the mesh's own axes
  (rotation (0,0,0) = AAA), because packers and Bucket Builder's Arrange tools keep the mesh and
  change the object's rotation. A part whose mesh was applied in a turned pose would need a
  "Set As Reference" button (stores a matrix on the mesh).
* **Euler order:** Blender's default **XYZ** (rotate about world X, then Y, then Z; R = Rz·Ry·Rx),
  which is what Blender's N panel shows for a part with no other mode. The owner's GAS example
  reads correctly in it.
* **Rounding (decided, owner 2026-12-04):** each angle to the nearest 15°; a letter whose angle is
  more than **0.1°** off its step gets an asterisk right after it: 30.09° is `C`, 30.1° is `C*`
  (`C*AA`). Scale is taken out first (a scaled part keeps its code); a mirrored part shows the
  rotation of its mirror image.
* **One code per rotation:** Euler angles are not unique, (x, y, z) and (x + 180, 180 − y, z + 180)
  are the same rotation. We use the one with **X under 180°** (X letters A-L), Y and Z as they
  come; at Y = ±90° (gimbal lock) X and Z mix and it all goes in Z (X = A). This rule reproduces
  the codes of the owner's coded example plates (eight files, two plates, codes with Y at 0°, 180°
  and 270°, checked from their geometry: the rotation is baked into the vertices), where "Y in
  −90..90" did not (90/180/0 is written `GMA`, not `SAM`).

### When labels update

* A depsgraph handler notes labeled objects whose transform changed (cheap: a set of names). A
  timer redraws them after **0.5 s without a change** (debounced), so a drag redraws once at the
  end; a pause longer than that mid-drag also redraws (no API in Blender 5.2 tells a script that
  a modal transform is still running).
* **Never while the packer runs** (`packing.JOB['running']`); the timer waits and, when the packer
  finishes, redraws everything that moved during the run in one go.
* An image is only redrawn when its text changed (cached per image), so the packer moving 300
  parts within their cells costs nothing.
* **Update Labels** in the panel redraws everything; undo and reopening a file redraw only what
  no longer matches.

### Performance (measured, workstation, background Blender)

* Each copy holds one image: the label's faces at 48 px/mm (Decal Press's text resolution). For a
  label on a 20 x 20 mm top face that's about 0.9 MP: **about 40 ms to draw**, ~3.5 MB in memory.
* 200 copies: **attach 8.2 s**, 20 copies moved and redrawn **0.8 s**. Fine for tens, slow for
  hundreds.
* Cheaper, in order of value: (1) the image covers only the label's own faces, so a small label
  face (Decal Press's Place Decal already picks only the faces under the box; on a cube's top that
  is the whole face) is the main lever: a 12 x 5 mm label pad is ~0.14 MP, ~6x cheaper; (2) a
  lower resolution for labels (24 px/mm, two print dots per pixel at 600 dpi: 4x cheaper; needs a
  print test); (3) draw only the ink box and copy it into a cached blank canvas.

### 3MF export

Each copy has its own material and texture. The 3MF fork already writes objects with
object-linked slots as full meshes instead of component references
(`export_3mf/components.py`), so every copy carries its own texture, with *Keep Layers* and with
*Flatten*. Cost: N meshes in the file instead of one plus transforms. Not yet exported in a test
(next step: `blender_labels_test.py` through Export Print File, reading each copy's texture back).
Decal Press's own metadata (`dp:decals`) doesn't list the per-copy images; after a round trip
the labels come back as plain textures, not live labels (follow-up).

### Dual Tone and size

* Black ink on the part's color (Decal Press's default text color), so on a 5600 with Dual Tone
  it is black dots on white: the only contrast the binary material gives. No colored labels for
  Dual Tone; the panel could warn when the text color isn't black (follow-up).
* **Minimum text 2 mm** cap height (Decal Press's LEGIBLE_MM, the owner's figure); Place Label
  defaults to 3 mm. A 6-character code at 3 mm is about 13 x 4 mm; with rotation (`505050 GAS`)
  about 22 mm on one line or two lines of 13 mm. Small parts may need two labels on two faces.

### Common controls in Bucket Builder

The Labels panel (Bucket Packer tab) points to Decal Press when it is missing, starts its Place Decal, and runs the
labels. Export Print File already calls the 3MF add-on, and mesh warnings already have Repair.
Proposed next: a decal/label line in the export warnings (Decal Press's `decals_on`: letters
under 2 mm), and Make Copies (#54) with a Label field.

## The first slice (built, unreleased)

* `bucket_builder/labels.py`: Labels panel (Bucket Packer tab, closed by default): *Get Decal
  Press* (when missing: opens its releases page in the browser; drag the zip into Blender);
  *Shows* Location / Rotation / Both, *Prefix*, *Letter Height*, then **Add Label**: Decal Press's
  placer starts with the right sample text, and when it finishes the new decal becomes the label of
  every copy (one step, the owner's request of 2026-12-04; 1.9.0 had Place Label then Make Label).
  *Use Its Decal* takes a text decal already on the part. *Update Labels*, *Remove Label*, and
  "This one: 505050 / GAS" for the active part.
* Solid view: Blender doesn't show layered textures there, and Decal Press only draws its own
  decals, so the copies' label images are drawn by Bucket Builder the same way (one batch per mesh,
  each copy with its own image).
* **No network code** (decided, owner 2026-12-04): the add-on downloads nothing; the one web page
  it opens is Decal Press's releases page, in the browser, on that button (`tests/test_privacy.py`).
  Once the add-ons are on the Blender extensions platform, the dependency can be handled there.
* **Both, drawn:** the template's box is two lines high (letter height doubled, about half the
  characters), and each line is drawn by Decal Press in half of it, so both lines keep the placed
  letter height and the image keeps the template's size.
* Tests: `tests/test_labelcode.py` (codes, no Blender), `tests/blender_labels_test.py` (needs
  Decal Press in the profile: placement on one copy, every copy its own image and code, a move
  redrawn only after the pause, not while packing, turning in place keeps the code, Alt+D copies,
  prefix, rotation codes with an asterisk and with scale, both on two lines, save and reopen,
  Remove; `-- --count 200` for timings).
* Not done: undo in a window, export, serials, editing the label's place after
  attaching (Remove, move it in Decal Press, Make again).

## Tally

**Requested:** labels as a Bucket Builder feature on top of Decal Press; an install button that
gets the latest GitHub release zip and installs it through Blender's extension API; the three use
cases, location first; an architecture doc covering placement once on the master with per-copy
images, location measurement and precision, rotation measurement, Euler convention and snapping,
update timing, performance, 3MF export, Dual Tone, minimum text; a first working slice of the
location label with tests and a screenshot; issues per use case.

**Assumed:**
- Part center = center of the part's own bounding box; volume = the full build volume of its bucket.
- Floor per axis (middle = 50, far wall = 99), clamped outside.
- 0.5 s debounce; redraw mid-drag after a pause is acceptable.
- Labels placed with Decal Press's own placer, then converted, rather than a placer of our own.
- Template text `888888` (+ prefix) for the box; narrower codes centered.
- XYZ Euler, reference = the mesh's axes (the owner kept the convention; X under 180° from his examples).
- Labels panel in the Bucket Packer tab, closed by default.

**Questions not asked:**
- Usable volume (inside the wall clearance) or the full volume for 00-99?
- Off-grid rotation display; the engineer's convention for Y beyond 90° and gimbal lock.
- One label with location and rotation, or two labels?
- Serial order (name, position, packing order) and whether serials survive repacking.

**Follow-ups:**
- Export test with the 3MF fork; per-copy labels in `dp:decals`.
- Faster drawing for hundreds of copies (smaller canvas, lower resolution).
- Edit a placed label without removing it; a Decal Press API (`pixels_with_text(img, text)`)
  instead of borrowing `decal_pixels` with swapped settings.
- Serials with Make Copies (#39, #54).
