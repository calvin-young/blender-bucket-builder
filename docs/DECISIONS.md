# Decisions

A short register of what was decided, what was tried and dropped, and what is
still open. The details are in `AGENTS.md` (Implementation notes).

## Decisions

**Layer Density plot: words drawn with blf into the icon, the icon made at its drawn size** (2026-12-02)
- Context: the plot is a preview icon in a panel, so its axis labels are pixels. A 5 x 7 bitmap font in
  a 256-pixel picture, scaled by Blender to 212 pixels (220 less the preview's 4-pixel padding) at 1x,
  read as "a weird font" (Calvin).
- Decision: `figure.py` draws every label with `blf.bind_imbuf` in the interface font at
  points x interface scale, and makes the picture exactly the size the panel draws it (less in a
  narrow sidebar, measured from the region's width), so it is drawn 1:1. It is redrawn when the
  scale, the width or Max Density changes. pack/plot.py stays free of bpy and takes the font as a
  function; the bitmap font remains only for tests without Blender.
- Rejected: drawing the labels as panel labels around the icon (no rotated text, no placing a number
  under the mean line); a GPU draw handler on the sidebar (panels' positions are not known to it).
- The legend uses small drawn icons as swatches in a grid, as many to a row as fit.

**Own collision engine instead of Blender's BVHTree**
- Context: results must follow the mouse during a drag.
- Decision: a NumPy engine with one tree per unique mesh, translation applied at query time, so dragging rebuilds nothing.
- Alternatives: `mathutils.bvhtree.BVHTree` (no transform in `overlap()`, no tree-to-tree distance).
- Revisit if: Blender gains transformed overlap and distance queries.

**Implicit tree in sorted triangle order**
- Context: whole frontiers of node pairs must be expanded in a few NumPy calls.
- Decision: node `i` on level `h` covers triangles `[i << h, (i + 1) << h)`; no pointers.
- Alternatives: pointer-based trees (Python-level traversal).
- Revisit if: the engine moves to compiled code.

**Fitted boxes per pose, as a bounded cache**
- Context: copies in the same rotation should share work; memory is about 55 bytes per triangle per pose.
- Decision: poses are fitted on demand, least recently used dropped first, under a memory limit.
- Alternatives: fitting every part up front.
- Revisit if: memory per pose can be cut (quantized boxes).

**A collision verdict is never left to a capped search**
- Context: nearly coincident fine meshes have millions of candidate triangle pairs; a capped search missed collisions and contacts.
- Decision: searches cut short are flagged and settled by an exhaustive, resumable scan; the badge says "Checking" meanwhile.
- Alternatives: larger caps (still missed cases, and slow).
- Revisit if: a branch-and-bound distance search replaces the scan for near-clearance pairs.

**Live steps have a work budget**
- Context: duplicating parts in place stalled single steps for seconds.
- Decision: a box-test and triangle-test budget per live step; what is cut short is redone exactly when idle.
- Alternatives: per-pair caps only.
- Revisit if: steps are compiled and much faster.

**Two independent switches**
- Context: collisions and the build volume are separate concerns to the user.
- Decision: "Detect Collisions" and "Monitor Build Volume", both off in a new scene; switching off pauses, it does not discard.
- Alternatives: one switch (versions up to 1.1).
- Revisit if: users find two switches confusing.

**Hidden parts are still checked**
- Context: parts are hidden to see into a bucket, but they are still in the build.
- Decision: checked unless "Ignore Hidden Parts" is ticked; parts disabled in viewports or excluded collections are left out.
- Alternatives: ignoring hidden parts by default.
- Revisit if: users mostly hide parts to leave them out.

**Ignored problems are matched by placement**
- Context: a problem the user accepts should stay ignored until it changes.
- Decision: stored with the relative placement of the parts; it counts again when that changes, unless locked; a lock on "too close" never covers a collision.
- Alternatives: ignoring by part names only.
- Revisit if: users want ignore-by-part rules.

**Large meshes enter unsorted; worker threads sort them**
- Context: the build-volume verdict should not wait for sorting.
- Decision: a part's place is known at once; sorting runs in threads, those that pairs wait for first.
- Alternatives: sorting everything before any verdict.
- Revisit if: a disk cache of sorted meshes makes sorting rare.

**The problem list is Blender's UIList; color as tabs and icons**
- Context: panels cannot color rows, and text only red.
- Decision: a UIList (left-aligned, clickable rows), a slim color swatch per row, colored icons beside plain text.
- Alternatives: colored icons in every row (judged too loud).
- Revisit if: Blender's layout API gains color.

**Arrange tools are independent of the checker**
- Context: drop to floor, minimize box / height, tilt off axis may later live in a general 3D-print add-on.
- Decision: `arrange.py` changes transforms only and imports nothing from the checker; its own convex hull.
- Alternatives: a separate add-on now.
- Revisit if: more general print tools accumulate.

**Snapping to the build volume through a helper wireframe**
- Context: Blender snaps only to real, visible geometry; the volume is drawn as an overlay.
- Decision: a switch adds an unselectable, unrendered 12-edge wireframe that follows the volume; the checks skip it.
- Alternatives: a custom snapping modal (would fight Blender's own snapping).
- Revisit if: Blender lets add-ons add snap targets.

**The packer is part of the add-on, not an add-on of its own**
- Context: it needs the collision engine (its referee) and the scene reading of Bucket Builder; Blender extensions have no way to declare one add-on as a dependency of another.
- Decision: one add-on, one line of development (`main`, 1.5.0); the Pack panel is closed by default and labeled Experimental, so users who do not pack can ignore it. Cost: a larger download.
- Revisit if: the engines become a package of their own (AGENTS.md, Engine boundary).

**The packer runs in a process of its own**
- Context: a packer in a thread of Blender's Python froze the interface (one GIL, many short NumPy calls).
- Decision: `pack/worker.py` in Blender's own Python, reading a job folder and writing progress; parts move as results arrive.
- Revisit if: never for the main loop; helper processes may grow.

**Voxels and FFT correlation for placement, the exact engine as referee**
- Context: hundreds of parts, arbitrary shapes, gaps that must hold.
- Decision: conservative solids on a 1 mm grid, the gap as a dilation of one side; every layout is checked with the collision engine; a final compaction moves parts to the exact gap.
- Alternatives: no-fit polygons (2D only), physics settling (slow, no guarantee).

**Density over the height the parts fill** (the owner's correction)
- Decision: volume of the parts over the bucket's area times their height from lowest to highest point; lifting the whole build changes nothing.

**Print-quality rules in a document of their own** (`docs/PRINT_QUALITY.md`)
- Context: the owner's experience of what packing does to parts is the project's real knowledge, and other tools need it too.
- Decision: rules with stable IDs (PQ-, PK-), each with problem, cause, detection, avoidance, who cares, source and how firm its numbers are; code refers to the IDs. To move to a repository of its own once it has outside sources.

**One dial between part quality and packing density**
- Context: customers range from "quality first" to "as many parts as possible".
- Decision: hard limits fixed; soft weights and the height curve scale with one Part Quality setting (`problem.dial_settings`).
- Revisit if: the case studies on real buckets show the rules need separate controls.

* **A gap within 0.05 mm of the minimum meets it** (2026-11-18). The owner
  counts 1.49 mm as meeting a 1.5 mm minimum ("my own solution was
  1.5 mm"), so a pair within 0.05 mm under the least is not reported as a
  compromise, nor weighed as one when Jiggle compares its rounds
  (`jiggle.GAP_TOL`). A tolerance rather than rounding, because rounding to
  tenths would let 1.45 mm pass as 1.5. Jiggle still aims at the exact
  least, and the referee stays exact, so a layout called clean is clean.
* **Jiggle's options** (2026-11-18, the owner confirmed the defaults): Small
  Turns off, Quarter Turns off, Move Elsewhere on.
* **One bounds rule, strict at the side walls and the top** (2026-11-18,
  #48; corrected 2026-11-19). The Build Report and the live check disagreed
  about parts exactly at a wall (an absolute 1e-6 mm against 1e-6 of the
  scene size). Now one function, `core.world.bounds_state`, decides for both
  and for the referee: a part is inside only if it is at least 0.001 mm from
  the X and Y walls and the top (the owner: 0.001 mm counts as 0; better too
  strict than a printer rejecting a build the prep software accepted).
  **Correction (the owner, 2026-11-19):** the first version held the floor
  to the same rule; parts at z = 0 have never caused trouble (Netfabb puts
  them there all the time), while parts line to line with the X / Y bounds
  have. So resting on the floor counts as inside. **Final word (the owner,
  2026-11-19, later):** the checker passes the floor, but every placing tool
  (Drop to Floor, the packer, Jiggle, snapping) still leaves 0.001 mm above
  it, to be safe (`problem.FLOOR_INSET`). Confirmed (2026-11-19): the top
  is strict like X / Y; -Z is the only bound that may be line to line, and
  nothing written should place a part a rounding error below the floor: the
  3MF writer clamps such a part to exactly z = 0 (`meshio.clamp_floor`). The top stays strict: nothing says contact
  with the top of the build volume is safe, and with the floor exempt the
  rule errs strict on the one side where nothing is known. The packer keeps
  0.002 mm off the side walls and the top (`problem.PACK_INSET`,
  `Settings.pack_lo` / `pack_hi`). A part line to line with a side wall is
  named as touching it, and Move Inside nudges it in.
* **Hidden parts are left out by default** (2026-11-18, #30): checks,
  Build Report and packing. A hidden part that reaches into the volume is
  still named in the verdict ("1 hidden part in the volume, not checked")
  and in the Build Report. Scenes that never changed the option follow the
  new default; Blender stores no value for an untouched option, so they
  cannot be told apart from new scenes.
* **Cages are voxelized** (2026-11-18, #36, the owner's numbers): a grid
  of 10 - 20 mm, neither a box nor conformal; strengths 1 x 1.5, 1.5 x 2,
  2 x 3 mm (`docs/SPEC_PACK.md` 5.1). Raised labels first (#39).
* **Rack presets hold the chamber size only** (2026-11-18, #41): no maker
  publishes rack or hook geometry (`docs/POSTPROCESS_MACHINES.md`), so
  those are user settings per machine.
* **One clearance for checker and packer** (2026-11-19, the owner's
  report): the packer takes the checker's Clearance Between Parts and wall
  clearance whenever the checker checks them (`packing.pack_gaps`); its own
  Gap and Wall Gap only otherwise. An Aim clearance (default 10 mm, the
  "roomy" tier) sits beside the minimum; Fix Issues with Relax raises gaps
  toward it. Pack From Scratch packs at the minimum for now.
* **Three actions** (the owner approved, 2026-11-19): Pack From Scratch,
  Keep Trying (Improve Current Layout), Fix Issues (Jiggle's fixes, with
  Relax). Jiggle & Tighten's separate button is gone; Jiggle lives in the
  Packer tab under Fix Issues, because it moves parts and the Monitor tab
  only reports.
* **Two sidebar tabs**: Bucket Monitor (check, report, export, options) and
  Bucket Packer (pack, arrange). Arrange went with the packer: it places
  parts.
* **Parts staged outside** (wholly outside; the first version also counted
  parts more than half out, and the owner corrected it the same day: any
  part partly out is loud and lights its wall purple, whatever the amount).
  A part wholly outside tints the whole bucket a shade between its blue and
  the error purple, and the verdict has its own state, STAGED ("1 Part
  Staged Outside the Bucket", a triangle in that shade), not Build OK; no
  problem row (`monitor._staged`, #31's first half). Picture:
  `docs/images/bounds/partly_and_staged.png`.
* **Export Print File** (#9, 2026-11-19): only through the 3MF add-on's
  API (`io_mesh_3mf` in `bpy.app.driver_namespace`: names, colors, its
  features); without it the panel offers **Install the 3MF Add-on**:
  Blender's own extension installer (no network code in Bucket Builder:
  `tests/test_privacy.py`), or, when online access is off, Preferences >
  Get Extensions opened to search for it. The
  owner chose no fallback: Bucket Builder's own `pack.meshio.write_3mf`
  came with the stand-alone packer engine, for its command line, benchmark
  files and tests, and nothing in the add-on's interface uses it.
  Model-level metadata in the `bb:` namespace (`urn:bucket-builder`):
  printer, packing settings, tool and version, last check, export time; no
  operator. Problems found by the check are warnings, not a refusal. The
  add-on scales by the scene's unit setting, so Bucket Builder passes its
  own millimeters-per-unit as `global_scale`. `bb:packed` (when the layout
  was packed) is not written yet: the time of export is.
* **Leave Room for More Parts** approved as designed (the owner,
  2026-11-19): an option, off by default.
* **Units are never guessed from the parts** (2026-11-20, after the owner
  found the bucket shrunk to meters with no notice). Auto read a default
  scene (unit scale 1) as meters when the median of the first parts it saw
  was under 1.5 units, and kept that until the monitor was rebuilt; so a
  3MF imported in meters before switching the monitor on scaled the bucket
  with it, and imported after, it didn't. Now Auto is 1 unit = 1 mm unless
  the unit scale says otherwise, as the 3MF fork reads a unitless scene
  since 2.7.7-fork.16; parts under 0.5 mm across are named in the verdict
  ("imported in meters?"). Export asks the 3MF add-on how many millimeters
  it writes per unit (`common.units.blender_unit_to_metre_scale`) instead
  of assuming meters.
* **Out-of-volume drawing** (2026-11-20, the owner): the hatched overdraw
  on whatever part of a part is outside, at any distance; no bounding box
  (kept only for a hidden part, which has no surface drawn). Up to 1.6.2 a
  part with more than 60 000 triangles outside fell back to a thinned band
  of single triangles and its box. Now up to 1.5 M triangles per part, and
  beyond that whole tree nodes, the wall's own cut first.
* **Export Print File keeps its own dialog** (2026-11-20). The 3MF add-on's
  dialog fills itself from its preferences when it opens, over values
  passed to it (the scale included), so it can't be opened preset for a
  build. Bucket Builder's dialog carries the options that matter for a
  print file (Apply Modifiers, Precision, Thumbnail, Leave Out Names and
  Metadata) and passes them to the add-on's API.

**Several buckets in one file (proposal 2026-11-24; the owner chose collections, "let's try it", 2026-11-30; built, see below)**

The owner asked for buckets you can switch between, as in Netfabb where clicking a part in any bucket
switches to that bucket. Three ways to hold them in Blender:

| | Scenes (one per bucket) | View layers (one per bucket) | Collections (one per bucket, side by side) |
| --- | --- | --- | --- |
| Switching | Scene menu or our list; only one bucket on screen | View layer menu or our list; only one on screen | Click any part: its bucket becomes the active one; all buckets on screen |
| Bucket Builder settings | Already per scene (printer, checks, monitor): works today | Shared by all layers: printer and checks would have to move | Must move onto the collection (a small per-bucket settings group) |
| Units | Per scene: a new scene must copy the units, or a bucket silently reads another scale | Shared | Shared |
| A part in two buckets | Possible by linking (a trap) | Easy (a collection included in two layers) | Not possible unless linked on purpose |
| Speed | Only the shown scene is checked | Only the shown layer is checked | Every part is in one scene; the monitor must check only the active bucket, or each against its own volume |
| Export | Natural per scene | Needs care: the exporter sees the layer | Per collection; the bucket's offset must be taken off the coordinates |
| Undo, Outliner | Undo spans scenes; Outliner shows one scene at a time | One Outliner | One Outliner, one tree per bucket |

Recommendation: **collections**, one per bucket, the buckets laid out side by side with a gap so they
never overlap. The active bucket is the collection of the active object (Netfabb's click-to-switch
comes free), plus a list with New Bucket. Each bucket keeps its printer and offset on the collection;
the monitor checks the active bucket, and the others keep their last verdict. Units stay shared, so
the scale mistake that scenes invite cannot happen. Scenes are the fallback if one file must hold so
many parts that one scene is too slow. The engine changes are small (a volume per bucket, one active
at a time); the work is in the panel and in export (bucket-local coordinates). How the list is shown
belongs to the PPP template.

**Several buckets, as built (2026-11-30, `buckets.py`)**

* **One bucket per collection, side by side.** New Bucket puts an empty collection's volume to the right
  of the rightmost bucket (a quarter of its width apart, at least 50 mm), with the active bucket's
  printer; Duplicate Bucket copies the active bucket's parts into one, at the same places in its volume
  (meshes shared or copied as Blender's own Duplicate does, Preferences > Editing > Duplicate Data).
* **The first bucket has no collection of its own**: it holds every part that is in no other bucket's
  collection. So a file with one bucket is untouched (its list stays empty; nothing changes until a
  second bucket is made) and nothing is moved between collections when one is. The price: it cannot be
  deleted (it would mean deleting arbitrary scene objects). Deleting buckets down to the first empties
  the list again. A bucket whose collection the user deletes leaves the list by itself (`tidy`, timer).
* **The scene's settings are the active bucket's.** Printer, size, origin and offset stay where they
  were (`Settings.volume_*`) and always describe the active bucket; the others keep theirs in
  `Settings.buckets`, and switching swaps them (`activate`). That way the check, the report, the packer,
  Arrange and export, which all read those settings, act on the active bucket without knowing about the
  others. Clearances, checks and display settings stay shared per scene (Claude's choice: they are
  process settings, not the bucket's; per-bucket clearances would be a later change).
* **Only the active bucket is checked.** The monitor's pass over the scene leaves out other buckets'
  parts (`buckets.scope`, as it leaves out ignored ones); switching re-reads the parts. The alternative,
  one monitor per bucket so each keeps its verdict, was not taken: every monitor holds its own poses and
  memory limit, which multiplies memory for large builds. Other buckets show as faint outlines with their
  names.
* **Clicking a part of another bucket makes it active**, through Blender's message bus on the active
  object (`LayerObjects.active`), as Netfabb switches buckets. Choosing a bucket in the list does not
  change the selection.
* **Export writes the active bucket as if it sat in the first bucket's place**: the parts are moved by
  the difference between the two volumes' lowest corners for the time of the export and put back
  exactly (the 3MF add-on takes no offset). A printer then sees every bucket's file in the same place.
* Not taken: scenes per bucket (units per scene, one bucket on screen) and view layers (settings shared
  by all layers); the table above.

**Dense layers without stepping (2026-11-30)**

The owner asked for the ◀ ▶ arrows to go and for the bands' outlines to go. Crosscut's section, which the
arrows set per band, now goes through the middle of the densest band when Show Dense Layers is turned
on (Claude's choice, to keep #53's Crosscut link without the arrows). The plot's axes are written into
its pixels with a small bitmap font (`pack/plot.py`): Blender draws an icon and can't put text over it,
and the engine stays free of `blf`.

*Corrected the same day:* the owner had misunderstood; the arrows are back, on the Show Dense Layers row
(`◀ 2 / 3 ▶`, only while the switch is on), and move Crosscut's section from band to band
(`ops.BUCKETBUILDER_OT_dense_band_step`, `Settings.dense_band`). Turning the switch on still starts at the
densest band. The arrows no longer move the view (the 1.6.10 ones framed each band from the side): with
Crosscut the section shows the band, and the band they are at is shaded a little stronger (Claude's
choice). The plot's "%" was a 5-pixel glyph that blurred into "(Z)" at the sidebar's size: the units now
follow the axis names without brackets ("Density %", "Height mm") and the % is a 7-pixel glyph with rings.

**Choosing a bucket frames it; an eye hides it (2026-11-30)**

* A pick in the list (`bucket_index`'s update, `buckets.pick`) frames the bucket's volume as View Build
  Volume does and leaves the selection alone (the owner's request). `activate` writes `bucket_index`
  without its update, so a click on a part (which switches buckets through the message bus) never moves
  the view.
* The eye (`BucketBuilderBucket.hide`, a getter / setter) is the Outliner's eye on the bucket's collection
  (`LayerCollection.hide_viewport`); the first bucket, which has no collection, hides its parts one by one
  (`hide_set`, its state in `hide_first`). Chosen over excluding the collection: a hidden part costs no
  drawing, which is what slows a viewport of many large parts, and showing it again is instant, while an
  excluded collection leaves the view layer (every part is evaluated again when it comes back) and the
  Outliner's eye is the convention users know. Over the monitor icon (disable in viewports) for the same
  reason. Not measured on a real GPU.
* **The active bucket is always shown** (Claude's decision): the check, report, packer and export all leave
  hidden parts out (Ignore Hidden Parts), so a hidden active bucket would pack and export nothing. Its eye
  is grayed out and refuses; choosing a hidden bucket (or deleting the active one, which activates
  another) shows it. Hiding it in the Outliner is still possible and behaves as hiding parts did before
  (named in the verdict). Inactive buckets are outside the monitor's scope whether hidden or not.

**Smallest box by rotating calipers on the hull's faces, plus the principal axes (2026-12-01, #58)**

The owner still measured about 3 s for Minimize Box Volume on one socket on his laptop, against
0.04 s for Houdini's Bound SOP (oriented box, points only), which follows a slider live, and Netfabb,
near-instant. SideFX's forum describes that box as the principal axes of the points (covariance
eigenvectors), not the smallest box, which explains its speed. Where the time went on the
workstation (a 338 k-triangle organic part, through Blender, 0.2 s): reading the vertices as float64
through `vertices` "co" (a tenth), the extreme points (a tenth), the incremental hull, which tests
every face for every point (a twentieth), and the angle search over up to 400 face directions,
each a 91 + 81 angle grid in NumPy (more than half).

Looked for first (WORKING_STYLE 1): Open3D (MIT) has Jylänki's exact algorithm and an approximation,
ApproxMVBB (MPL-2.0, C++) the Barequet-Har-Peled approximation, trimesh (MIT) face directions with
2-D rectangles; none can be loaded from Blender's bundled Python, so the method is ours, in the
compiled library with a NumPy fallback. `tools/bench_minbox.py` compares five families; workstation,
warm, volume against the best any method or a long reference search found (on every point):

| Method | cube 21 k | bar 330 k | capsule 99 k | torus 100 k | blob 150 k | rough tray 72 k |
|---|---|---|---|---|---|---|
| angle search (1.7.0) | 3 ms, 0 % | 45 ms, 0 % | 76 ms, +0.38 % | 42 ms, +0.32 % | 124 ms, +0.08 % | 6 ms, +2.3 % |
| principal axes only | 1 ms, 0 % | 1 ms, 0 % | 1 ms, 0 % | 1 ms, 0 % | 1 ms, +10 % | 1 ms, +0.3 % |
| principal axes + local search (Nelder-Mead) | 10 ms, 0 % | 34 ms, 0 % | 28 ms, +0.30 % | 24 ms, +0.23 % | 34 ms, +5.3 % | 13 ms, +2.1 % |
| 200 sampled directions + local search | 20 ms, 0 % | 70 ms, 0 % | 70 ms, +0.30 % | 76 ms, +0.24 % | 78 ms, +0.04 % | 25 ms, +2.1 % |
| face directions + calipers, NumPy | 3 ms, 0 % | 404 ms, 0 % | 99 ms, +0.37 % | 114 ms, +0.32 % | 95 ms, +0.08 % | 10 ms, +2.3 % |
| face directions + calipers, compiled | 3 ms, 0 % | 23 ms, 0 % | 23 ms, +0.37 % | 20 ms, +0.32 % | 18 ms, +0.08 % | 5 ms, +2.3 % |
| same on a hull of 300 directions | 2 ms, 0 % | 18 ms, +0.46 % | 14 ms, +1.1 % | 13 ms, +0.77 % | 12 ms, +0.45 % | 4 ms, +1.1 % |
| **shipped**: compiled calipers, best 3 + principal + own axes on every point | 5 ms, 0 % | 29 ms, 0 % | 23 ms, 0 % | 18 ms, 0 % | 22 ms, +0.08 % | 8 ms, 0 % |
| shipped, cold (first call in a fresh process) | 14 ms | 45 ms | 35 ms | 29 ms | 34 ms | 18 ms |

(The NumPy rows above measure every direction; the shipped NumPy fallback uses the bound and takes
about 0.3 s on a part of 170 k vertices.) On the owner's socket (local) the shipped box is the same as
1.7.0's to 0.01 %, the engine about four times faster, and Minimize Box Volume through Blender about
seven times faster (about 30 ms warm, 40 ms cold on the workstation; the laptop is about three times
slower, so about 0.1 s). Principal axes alone, Houdini's box, are fast but 10 % larger on organic
parts; local searches stay in the basin they start in.

What the shipped search does: extreme points along 600 directions plus the own and principal axes
(the compiled search now starts each direction from the points found for its neighbors, and groups
cells in blocks: about 2x faster), quickhull with conflict lists (`bb_quickhull`: 2 ms instead of
8-15 ms, same hull), and per face direction (`bb_box_dirs`) the shadow's outline from the edges
between faces turned toward and away from it, a monotone-chain hull and rotating calipers (exact,
where the grid was within about 0.03 degrees), measured from the lowest bound up as before (often
only a handful of the 400 directions). The best three, the principal axes and the own axes are then
measured on every point (`bb_box_extents`, one pass): the hull's extreme points come from sampled
directions, so the box tightest on it can be a little loose on the part (that was the 0.3 % on the
capsule and torus and the 2 % on the rough tray). NumPy gives the same candidates and box. Blender's
vertex positions are read as float32 through the position attribute (0.2 ms instead of 21 ms), the
memo key is a CRC-32 and the sum instead of SHA-1, and the turn's pivot comes from the hull's box
instead of every world point. Frames change from 1.7.0's (exact angles instead of the grid's, and
sometimes the principal or own axes), so packs of free parts can differ slightly; `tools/bench_suite.py --time 15` gave the same layouts
(parts, heights, density) as before on every bucket, and five of the owner's sockets still go in
on the first click (local test). Not done: threads in the extreme points (still about half the time).

**Smallest box in a fifth of the time, same frames (2026-11-30)**

The owner measured about 3 s for one socket on his laptop. With the frames kept bit-identical (so packs
don't change), the time went into: the extreme points along 600 directions (every point times every
direction, 100 M products for 170 k points), the incremental hull in Python, and 400 angle searches.
Now: (1) extreme points and hull in the compiled library (`bb_extremes`, `bb_hull`); the extremes sort
the points into cells and search a cell for a direction only where its box can reach the best point found
(a few cells per direction); NumPy does the same search (`_extreme_index_cells`) and both sum the
products left to right, so they agree with each other to the last bit. (2) The angle searches run batched
(`_frames`). (3) Directions are measured from the lowest bound (hull width along the direction times the
shadow's area, which the rectangle holds) up, and the rest skipped once their bound passes the best box:
about 240 of 400 directions on a round part, far fewer on boxy ones. (4) Arrange works on the mesh's own
coordinates when an object is only turned and evenly scaled, so copies share one memo entry. A 170 k-vertex
part: 0.73 s to 0.12 s in the engine, Minimize Box Volume 0.89 s to 0.2 s (six linked copies 5.3 s to
0.4 s) on the workstation; the laptop is about three to four times slower. `tests/test_pack_minbox.py`
checks the identities (also against measuring every direction). `tools/bench_suite.py --time 15`: every
layout identical to before (parts, heights, density), and the free-rotation buckets end sooner (pringles
261 to 43 s, varied-chips 90 to 18 s, tees 35 to 7.5 s, keycaps 13 to 6 s), since every free part asks
for its smallest box. Not done: a faster bound (most of what is
left is the angle search on round parts), rotating calipers (exact, but would change frames).

**Free parts start from their smallest box when that box is clearly smaller (1.6.5, 2026-11-26)**

The 24 quarter turns of a freely turning part used to start from its principal axes. For open shapes
(a frame, a tray) those axes are tilted against the part's own edges, so every copy sat on a slant
with a box up to about twice its own, and builds of such parts lost whole sets. `problem.free_frame`
takes the frame of the smallest bounding box (`minbox`) when its box is under 90 % of the principal
frame's; boxy and round parts (the pringle cases) keep their principal axes. A local test build of
open parts gained complete sets; the synthetic suite was unchanged. Cost: up to about 1.5 s per part
of 100 k vertices, once per process.

**The box stage comes first, and rows of round parts are part of it (2026-11-30)**

The owner asked again (he had before) for the obvious first move: turn each part to its smallest box,
pack the boxes simply, and only use the full voxel search when that fails. The box pass of 1.6.4 did
exactly that, yet five copies of his socket failed on the first click: as boxes only four fit at 5 mm
gaps (a row of three is wider than the bucket), so the job went to the search, which took minutes and
left one out. His hand layout is not a box layout: the parts lie side by side, two, one, two, each row
in the dips of the one below, because the section is round. So the box stage now has a second half for
copies of one part (`pack/sections.py`): one box axis along x or y, the copies' convex sections packed
in the plane across it at the lowest free spot, a few layouts kept at each step (a beam), on 0.5 mm
grids that keep the gap conservatively (any two grids that keep it keep it in 3D) and FFT no-fit grids
(eight per family; the other 56 pairs are turned copies of them). When not every copy fits, the most
that do become the first layout and the search keeps its full time.

Time: the smallest box was most of it (a subdivided synthetic bar of 330 k vertices: 3.0 s); blocked
extreme points, a vectorized hull, the angle search on the hull's outline only and a per-part memo make
it 0.7 s, with bit-identical frames on every test shape (so free-mode layouts elsewhere do not change).
The rows search takes a few tenths of a second. On the owner's sockets (local test) five now go in on
the first click in about a second and a half of work on the workstation; four still go in as boxes on
a grid. The synthetic suite (`tools/bench_suite.py --time 15`) gave the same results before and after.
Not done: mixed kinds still use only the box extreme-point heuristic, and rows of different parts are
not tried.

**Bucket Monitoring is the master switch of the three checks (2026-12-01)**

The owner asked that the big button at the top of the Bucket Monitor tab turn Detect Collisions, Monitor
Build Volume and Evaluate Density on and off together (it was a sign that only lit up). It now works as
Blender's Select All toggle: lit while any check is on, a click then turns all three off; with all off, a
click turns all three on. A mixed state reads "Bucket Monitoring (2 of 3)" (Claude's choice: Blender has
no tri-state for operator buttons, and lighting it only when all are on would make the click that turns
things off look like it turns them on). The three switches still work on their own. One undo step.

**Overflow into new buckets (2026-12-01)**

The owner's new default: parts that don't fit the first bucket go into a second, unless the option is
off. Built in the engine, not the add-on: `pack/multi.Overflow` drives one `Job` per bucket, each round
packing the copies the last one left out (`leftovers`, which keeps the numbering of the parts given) into
a fresh, empty bucket of the same volume, until all are in, a fresh bucket takes none (a part larger than
the printer: no empty bucket is made), the run is stopped, or `MAX_BUCKETS` (12). Placements carry
`Placement.bucket`; the worker writes it as a fifth column and spreads each bucket on its own (locked parts
only in the first). The add-on (`packing._bucket`, `_place`) makes each new bucket when its first part
arrives (`buckets.new_bucket` with the packed bucket's printer, to the right of the others), moves the part
into it (`buckets.assign`, as Move to Collection: out of the other buckets' collections), and gives the
buckets of one run one group (`BucketBuilderBucket.group`), drawn in one outline color
(`buckets.PALETTE`, away from the problem colors). Only Pack From Scratch overflows (Claude's choice: Keep
Trying is the request to fit the waiting parts into this bucket). The packed bucket stays active. The
badge's second line says "Packed into N buckets" until a packed part moves (`packing.SPLIT`, as `LEFT`).
Each round gets the full time set (assumed). Not done: parts left out after a stop wait beside the first
bucket, where a later bucket may stand.

To make the buckets easier to find (the owner asked how to reach them), Autopacking has a Buckets
section with the same list, open once there are two; overflow itself makes buckets appear where people
pack.

**Compare Layouts (prototype, 2026-12-01, #59)**

The owner's colleague's idea, relayed by the owner: offer alternative packs, e.g. one that puts print
quality first and needs two buckets and one that squeezes everything into one at the cost of flat faces by
the walls, side by side, packing live. As built:

* **What an alternative is:** a preset of the packer's goals on top of the panel's settings
  (`pack/multi.ALTERNATIVES`, `alternative_settings`): *Print Quality First* (dial 100 %: flat faces off the
  walls, apart and not facing up; density held to 8 %), *Fewest Buckets* (dial 0 %, density up to 20 %, no
  final spread), *Current Settings*. Gaps and the printer stay the user's. All run with overflow on, so the
  buckets a goal needs is part of its answer. Why the density limit and not the flat-face weights alone:
  the flat-face rules are soft and never cost a part, so on their own they never split a job; a lower limit
  does, honestly (more room per part). The 8 % and 20 % were assumptions; the owner kept 20 % on 2026-12-01 and will confirm HP's figure for the 8 % (see the table below).
* **How they run:** each alternative is a worker process of its own (`pack/worker.py`, `overflow=12`,
  `summary=True`), started together; the packer's own processes are split between them
  (`workers = (cores - 2) // alternatives`, at least one each), so a thin laptop runs two or three single-
  process jobs and the workstation gives each several. Without a window (scripts, tests) they run one after
  the other in Blender (`execute`).
* **How they are shown:** a row of buckets per alternative, one row behind the other (+Y, the bucket's
  depth plus the usual gap apart). The first row is the active bucket with the parts themselves; the others
  hold linked duplicates (sharing meshes; locked parts copied too), each marked with its part
  (`bucket_builder_original`, an ID property). Rows grow buckets to the right as they overflow. Each row has
  one color (its group) and its name above its buckets; parts not placed wait in front of their row. The
  panel shows a bar per row while running, then a row per layout: a color swatch, buckets, the tallest
  bucket's height, mean density, and flat faces by a wall (PQ-06, as the Problems list counts them), facing
  pairs (PQ-05) and facing up (PQ-07), from `multi.summary` in the worker.
* **Keeping one:** Keep moves each part to where its copy is in the chosen row, into the first row's bucket
  of the same number (made, or deleted when left empty, to match), then deletes the other rows with their
  copies (`compare.keep`). The parts keep their names and data. Keeping the first row just deletes the copies.
* **Considered and not taken:** copies in every row including the first, keeping the chosen copies and
  deleting the parts (simpler, but the kept parts would be new objects with new names, losing whatever
  points at the originals); all buckets in one long line instead of rows (rows read as "one layout per
  line" and keep each layout's buckets together); separate scenes per alternative (one on screen at a time,
  and scenes were already rejected for buckets); the badge for the comparison (it speaks for the active
  bucket's check; the panel table holds the numbers instead).
* **Screenshots:** `docs/images/compare/` (synthetic plates and blocks: Print Quality First 2 buckets at
  8 %, 5 faces by a wall, 3 pairs close; Fewest Buckets 1 bucket at 20 %, 10 by a wall, 24 pairs close).
* **Open:** the preset numbers; whether Fewest Buckets should raise the density limit or only drop the
  flat-face rules; more goals or user presets; showing each layout's PQ notes in the viewport; comparing the
  current layout as a row; undo of a modal run in a window (not tried); during the run, the first row's
  waiting parts can sit in another row's volume. Tracked in #59.

**Packer progress is a stage the job names, written while a long step runs (2026-11-30)**

The worker used to report only between the job's steps, so the first long step (smallest boxes,
the first part's orientations) showed "Packing 0 of N" and an empty pie, and the improving phase
showed a time left that ran out long before the run ended (compaction and spreading follow). Now the
job keeps `stage` (analyze i of n, stacks, packing i of n, improving, compacting), a thread in the
worker writes it three times a second, and `packing.progress_view` words it once for the badge,
panel and status bar: a time only for packing (from the rate, after two parts), improving (the time
limit) and spreading (its own limit); "Finishing up" with no time otherwise. While packing, the build
check's badge is the progress (a ring that fills); the separate badge at the top is left for when the
build check is off. After a partial pack the badge says "N Parts Didn't Fit" until any packed part
moves or the scene's objects change (`packing.didnt_fit`, a fingerprint of the packed parts' matrices).

**Painting collisions exactly, when idle (2026-11-30, #44)**
The owner found the red collision display chunky and inaccurate. It painted the surface of both
parts within a few millimeters of the other (from tree nodes), so most of the red was merely near
the other part, some of it well away from the clash; and it turned into boxes ("voxels") once that
region held more triangles than the cap handed to the overlay (`TRI_CAP` 30000, less with many
problems; 6000 while dragging), which is what a deep overlap of two dense parts does. Now
`core/paint.py` classifies the surface once a problem's verdict is final and nothing moves
(`World._pend_paint`, the last thing the idle steps do, a slice at a time): red where a triangle's
center is inside the other part (majority of three rays), orange where it is within the clearance
(exact point-to-surface distance; tree nodes wholly within or beyond are decided at once), nothing
elsewhere. Triangles longer than half the clearance are split first, so coarse meshes paint as
precisely as fine ones. Nodes of 32 triangles proven farther than the clearance from the other
surface are wholly inside or outside and take one ray test. Checked against Blender's BVHTree on
real parts (local) and in `tests/test_paint.py` on spheres and boxes: every red triangle inside,
every orange one within the clearance. Cost on two parts of a few hundred thousand triangles: about
a second of background work for a light overlap, a few seconds for a deep one. **The tradeoff:**
while a part moves the quick region (which may still show boxes for a deep overlap) is drawn,
because classifying 100 k+ triangles per step would stop the drag following the mouse; the paint
follows when the part is let go. A gap under the collision distance without a cut gets no red
(nothing is inside), and a side with nothing classified keeps the quick patch, so a warning is
never drawn as nothing.

**Mesh warnings come with a repair, and count like Blender (2026-11-30, #29)**
The owner: a part that checks clean in the 3D Print Toolbox was named here; these stay warnings,
but each must come with a fix the user can apply. The Toolbox (1.5.0) Solid check counts
non-manifold edges (one face, or more than two) and "bad contiguous" edges (two faces that
disagree); its separate Intersections check lists faces that cut each other, which is where
overlapping shells show up. We counted a flipped direction on edges with three or more faces as
well, so our number was larger, and we named overlapping shells, which the Solid check does not:
after the Toolbox's Make Manifold its Solid check was clean and ours still said "shells overlapping".
Now `metrics.topology` uses Blender's definitions exactly (it agreed with the Toolbox on every count
tried), overlapping shells are not a warning (they print as one solid in powder-bed fusion, and
Blender's own self-union, Intersect (Boolean), left a real part far less clean with the Exact solver
and did nothing with the Float one, so no fix could be offered), and each mesh row has a Repair
button (`repair.py`): Apply Scale (inside out from a negative scale), Union Shells (shells touching,
followed by Make Manifold: an edge contact stays non-manifold after a union), Make Manifold (the
Toolbox's steps: delete loose geometry and interior faces, merge by distance, fill holes until
nothing changes), Recalculate Outside. Each is tested to clear its warning (`tests/blender_test.py`).
Shells touching stay a warning: an STL export welds them into non-manifold edges.
(Replaced 2026-12-01, below.)

**Shells within a part are not a warning at all (2026-12-01)**
The owner: slicing fuses overlapping shells automatically, so they are not a problem. In 1.8.0 the
only shells warning left was "shells touching", and a part whose shells overlap and share any vertex
position was named that way, so the whole shells check went (`monitor.shell_contacts`, `shell_labels`,
the Union Shells repair), touching and overlapping alike. Reading the request as covering touching
shells too is the agent's reading (the slicer fuses those the same way); an STL export can still turn
an edge contact into non-manifold edges, which other programs may report. It also saves a collision
test per multi-shell mesh in the background.

**Flat face by a wall means near and facing the wall (2026-11-30)**
The owner's test file: a face parallel to a wall but far from it was named, a smaller face right at
the wall was not (under the 50 x 50 mm area of the other face rules). In the Problems list and the
Build Report PQ-06 is now a face within 10 degrees of parallel to a side wall, facing it, with its
center closer than `WALL_NEAR_MM` (10, assumed) and an area from `WALL_MIN_AREA_MM2` (1000,
assumed). The packer's soft goal (turn parts so no large face is parallel to a wall anywhere) is
unchanged; whether it should care about distance too is open.

**"All parts fit" in green while the packer improves; stopping can't freeze Blender (2026-11-30)**

The owner asked that the badge say when the layout already holds every part, so Esc then keeps a complete
build and letting it run only makes it denser or lower. `packing.progress_view` says "All parts fit" /
"Esc to keep it (H mm high), or let it improve: up to N s left" once the layout the parts have been
moved to holds them all (`JOB['placed']`, not the job's own word, which came a moment before the parts
moved); the badge's ring and headline use the theme's OK green. The window test that took the
screenshots found a freeze: a stop that came while the worker was inside a long step was killed after
5 s, and reading the worker's stderr pipe then waited for ever, since the worker's own processes held the
pipe open. stderr now goes to a file in the job folder, the worker's stage thread sets `cancel` when it
sees the stop file, and a kill takes the process group (POSIX) or tree (`taskkill /T`, Windows).

**Packed builds are centered in X and Y (2026-12-01, #60)**
The owner: "if you have a sparse build like that, we tend to center the builds in XY rather than having
parts shoved against walls / into corners." The packer fills from the lowest corner, so the worker now
moves each bucket's whole layout at the end (`pack/center.py`, `worker._center`, after the final Spread,
also after a stop): the same free room on both sides of X and of Y, measured on the parts' hull points.
A rigid move keeps every gap and height, and the room to a wall only grows on the side that had less, so
the layout stays as valid as it was. Choices made by the agent: a setting (`Settings.center_xy`, the
panel's Center in Bucket, on by default) rather than always on, for builds meant to be filled by hand
from one side; always centered, not only below some coverage (a full floor moves by less than a cell);
buckets with locked parts left alone (the locked parts can't move, and moving the others around them
would undo the pack); not for Fix Issues (it mends a layout in place) nor the threaded fallback in the
add-on or the command line's `pack` (they don't go through the worker). With Leave Room for More Parts
the free room is split around the build rather than kept on one side; whether that is wanted is open.

**Stopping inside long steps (2026-12-01)**
The owner: Esc and Stop Packing should stop fast. The job is a generator that yields after every part,
so a stop waited for the step at hand. Measured end to end (stop file to the worker's exit, synthetic
buckets, stops at 1, 3 and 6 s; `pack.stop` below): before, median 1.7 s, and 9 of 22 stops over 30 s
(pringles and varied-chips inside the stacks stage, workshop inside the box stage's extreme points);
the add-on killed those at 5 s. After: median 0.1 s, at most about 0.7 s. How: `pack/stop.py` (the
driver says what stop means for its thread with `watching`; long loops call `check()`, which raises
`Stopped`, a BaseException so the `except Exception` guards around optional stages don't swallow it,
only where the state is whole); `Job.step` and `Greedy.run` catch it; worker processes check the
parent's event the same way (every 20 ms at most, an Event costs a lock); a cancelled job terminates
its pool (the interpreter's exit would wait for every task); the worker polls the stop file 20 times a
second; a stopped stacks layout isn't given orientation numbers it never needed (a second for 50 free
parts). The stacks stage's minutes came mostly from the engine painting collision regions inside the
packer's own worlds (compaction, referee, Jiggle): they now set `World.paint = False`. The synthetic
suite (`tools/bench_suite.py --time 20`, one worker, same machine and session) gives the same layout on
all 13 buckets before and after; first-layout times are within noise (10 buckets with one: 83 s before,
79 s after; workshop and huge-and-tiny rerun twice each, within a few seconds either way), and the whole
suite took 267 s instead of 559 s (pringles 271 -> 47 s, varied-chips 89 -> 17 s, from the painting).

**Flat-face thresholds from Calvin (2026-12-02)**
One large-face size for every rule, 2500 mm² (`MIN_AREA_MM2`; the wall rule's 1000 mm² went). PQ-05
and PQ-06 share one sliding rule (`pq_rules.near_limit`): within `PARALLEL_TIGHT_DEG` (1) of parallel a
pair or a face and the wall it faces count closer than `NEAR_TIGHT_MM` (10), at `PARALLEL_LOOSE_DEG` (5)
only closer than `NEAR_LOOSE_MM` (5), linear between, never beyond. He also gave "10 degrees off can be
5 mm from a wall", which conflicts with 5 degrees; 5 is used and the angles are named constants. The
distance of two faces a little off parallel is now measured from one face's center to the other's plane
(the plane offsets alone shifted with where the part stood). The packer's wall goal weighs distance too
(his earlier question, answered yes): greedy scores each candidate by the wall faces it would put within
the limit (`Job._wall_cost`), the layout cost counts `quality.wall_faces`, and the pose penalty keeps
only faces facing up. The 45-degree turns for parts with wall-parallel faces stay.

**Density limit 10 % (2026-12-02)**
Calvin: the default becomes 10 %, Print Quality First 10 %, Fewest Buckets 20 %. `pack_max_density`
is a scene property: Blender stores a value only once it has been set, so scenes where nobody changed
it read the new default and a value set by hand stays; no migration was added. The engine's
`Settings.max_density` default follows (tests and the command line).

**Dense layers over the target; sharp density changes (2026-12-03, #64, #63)**
#64 (Calvin, 2026-12-02): `plot.layer_stats` takes the density target (the report's `target`, set from
Max Density when a result is taken or the setting changes, without a new measurement): layers over it
are dense, a warning (`rule` 'target'); only when none is, the mean + 1.5 sigma outliers, a note
(`rule` 'spread'). A target of 0 (no limit) falls back to the note. #63: `plot.density_steps` flags
changes of more than `STEP_CHANGE_PCT` (15 points) within `STEP_WINDOW_MM` (5 mm), up or down, from the
build's bottom to a window above its top (the powder above counts as 0). Numbers proposed by the agent
from Calvin's "20 % to 0 over about 5 - 10 mm": a 20-point taper over 7 mm passes, over 5 mm or less is
flagged. The rise from the floor is not checked (nothing below the build's bottom). Shown as a Build
Report row; not in the Problems list, and the packer doesn't stagger tops yet (the rest of #63).

**Replace Part: copies found by shape, placement by coordinates or by fit (2026-12-03, #67)**
- Context: the owner wants to swap every copy of a customer part for a synthetic rebuild and keep the
  layout. Blender's Link Object Data (Ctrl+L) already gives selected objects the active one's mesh, and
  Select Linked / Select Similar find copies; but Select Linked only finds linked duplicates (imports
  give each copy its own mesh), Select Similar's tolerances match unrelated parts of similar size, and
  Link Object Data keeps each object's transform, so a rebuild modelled in other coordinates lands off
  the part, turned and shifted, on every copy. Hence a dedicated operator (`swap.py`, the matching in
  `pack/match.py`, NumPy only).
- Decision: copies are the objects sharing the part's mesh, plus (Same Shape, the default) separate
  meshes whose vertex and triangle counts, solid volume, area and principal moments agree within 1e-4,
  confirmed by an exact rigid move (vertex for vertex, else principal axes and ICP on the vertices); a
  mirror image is never a copy. Placement: Same Coordinates (each copy keeps its transform: what Link
  Object Data does), Fit to Part (solid centers of mass and principal axes, the 24 turns of the axes and
  15-degree turns about the odd axis of a round part, ranked on surface points, refined by ICP point to
  point then point to plane), As Placed (the user lines it up once), and Automatic (Same Coordinates when
  its surface distance is within 1.5 x the fit's, else Fit). The chosen part's placement goes to every
  other copy through the move from the part to that copy. The objects themselves are kept (names,
  collections, buckets, packing flags, custom properties, modifiers, ignored problems, children, whose
  world placement is restored); the replacement object is not touched; one undo step. The old meshes are
  left without users, so Blender drops them on save, which is the point when the parts are sensitive.
- Alternatives: new objects per copy (loses names, flags, ignore entries and bucket membership); vertex
  means for the principal frame (depends on tessellation: a rebuild is cut differently); bounding-box
  centers (shift with a single extra feature); matching copies by Blender's evaluated mesh (the mesh is
  what is replaced, so the mesh is compared).
- Assumed (Claude): the default placement Automatic and its 1.5 x rule; the 1e-4 shape tolerance;
  Same Shape as default; copies searched in the whole scene, every bucket; names kept even though a name
  may itself be sensitive (a rename option is a follow-up); a size warning when volumes differ by more
  than 2 x (units).
- Revisit if: a fit lands on the wrong one of two nearly symmetric turns (As Placed is the way out);
  rebuilds with other topology on purpose need matching by evaluated geometry.

### Dynamic labels (2026-12-03, proposed; location slice built)

Labels are a Bucket Builder feature on top of Decal Press (owner, 2026-12-03). Placed once with Decal
Press; linked copies keep one mesh and get per-copy pixels through object-linked material slots; codes
are pure functions in `labelcode.py`. Location = center of the part's own box in its bucket's full
volume, floor per axis. Rotation: XYZ Euler of the object's rotation (scale out), X under 180°, an
asterisk after a letter more than 0.1° off its 15° step; location and rotation together are one label on
two lines (owner, 2026-12-04). No network code (owner, 2026-12-04): Get Decal Press opens its releases
page in the browser; once the add-ons are on the Blender extensions platform, dependencies can be
handled there. Details,
measurements and open questions: [proposals/dynamic-labels.md](proposals/dynamic-labels.md).

### The active bucket follows the selection (2026-12-08)

A click makes the clicked part active, and its bucket follows (message bus on the active object). A box
selection keeps the old active object, so the owner could only snap box-selected parts of bucket 2 to
bucket 1. Rule (Claude's): when the active object is among the selected parts, it decides; otherwise,
when every selected part is in one bucket, that bucket becomes active; a selection across buckets
changes nothing. Checked from a timer after each selection change (`buckets.follow_selection`).

### One clearance, one wall gap (2026-12-10)

The build check and the packer had a clearance and a wall gap each (the packer used the checker's when
it checked them); the owner missed the packer's note and wants one setting each, in both tabs, wall gap
2 mm by default. `clearance_mm` and `wall_clearance_mm` are the settings; `use_clearance` and
`use_wall_clearance` only switch the warnings. `pack_gap`, `pack_wall_gap` and `pack_time` (seconds) are
aliases for scripts. `props.migrate_settings` converts files from 1.9.3 once (`bb_settings_version` 2):
an explicitly set checker value stays; otherwise the packer's value is taken where the packer was the
one using it; values at their defaults take the new defaults (Claude's rule).

### How parts get their orientation: rules in the packer, a few constraints, the user's own (2026-12-11)

The owner's open question (2026-12-10): should the packer (a) apply the print-quality rules itself, (b)
take limited user constraints, or (c) leave orientation to the user, who orients and locks? Decision
(proposed by the orchestrator and Claude; the owner to confirm): **(a) by default, with (b) and (c) as
escape hatches, and no rule language.**

* **(a) The packer bakes in the rules**, each defect with its own toggle (Part Quality > Show, the material
  and mode checkboxes) and weight (`pq_rules.WEIGHTS`, the hook for a slider per defect later), scaled by
  the Part Quality dial. Most users don't know the rules; the people who do disagree at the edges, which
  is why every rule is visible, named by its defect, switchable and documented as provisional
  (PRINT_QUALITY.md) until more experts weigh in. The dial keeps the trade against density in one place.
* **(b) Limited constraints**: a rotation rule per bucket, overridden per collection, mesh or object
  (Fixed, About Z, Free, Tilt Range with least / most lean and Turn About Z). These are the constraints
  people state in practice ("keep it upright", "lean it 10 - 20 degrees", "never turn this one"), and the
  word for each says what the part may do, not which plane is "fixed" (the ambiguity of "Fix Z direction"
  / "Fix bottom plane" in a commercial packer). Locking about single axes is covered by these four: X and
  Y locked = About Z; all = Fixed; none = Free; leaning only = Tilt Range without Turn About Z.
* **(c) The user orients and locks**: Fixed (or Locked, which also keeps the place) always wins over the
  rules; Suggest Orientation helps to orient by hand.
* **Not a rule language** (allowed angle sets, expressions, per-face constraints): hard to explain, hard
  to test, and each new rule can be added as a named option when practice asks for it.

### Fit N of M (2026-12-11)

Per mesh (the part list, or Properties > Object), a Quantity: Copies (as there are), At Least N, or Fill.
At Least and Fill offer the packer more copies than exist; Fill parts go in a tier after every other part
and are offered as many as 60 % of the bucket's volume would take (at most 400); Overflow is off while a
part fills. Linked copies (as Alt+D) are made only for the copies the final layout places.

### The box layout cuts the search only when it is near the bound (2026-12-17, #83)

Since 1.6 a box pass that placed every part cut the search to half the time set (`Job.BOX_MORE`), to
spend little on easy builds. On builds with many copies the lattice search needs about that long, so the
result was the box layout or a much denser one by a few seconds either way (seen on one of the owner's
real buckets; synthetic workshop: 253 mm instead of 79). Now the cut applies only when the box layout
is within `BOX_CLOSE` (1.15) of a lower bound of the height (the parts' volume at the density limit, or
at 100 %, over the floor; the tallest part at its flattest allowed turn) or within `BOX_DENSITY_NEAR` (3
points) of the density limit. Otherwise the search keeps all its time; a result that is still the box
layout is flagged (`Result.box_only`) and Last Result says "quick layout only: needs more Search Time
for a denser layout". **Assumption, to confirm with the owner:** the rule and its numbers are the
coordinating agent's call (2026-12-17), made for colleagues on slower computers; easy builds whose box
layout is far from the volume bound (tall parts, low density) now use their whole time. Also: the box
pass's extreme-point check is vectorized (several times faster on builds of many different parts, same layout).
Quick Check, the starter preset, became Search Time Normal at 1.5 minutes (was Quick, at most 15 s): on
that real build the dense layout first appears after about 20 s in one process here, so 15 s never
reached it and a computer at a third of the speed needs about a minute (1.5 chosen for margin; the
coordinating agent asked for "e.g. 1 minute", same assumption as above). `packing.OLD_STARTERS` holds the
SHA-256 of starters as earlier versions shipped them: an installed copy still exactly like one is
replaced at start-up; anything else is the user's and is never touched.

## Tried and abandoned

**Hiding the snap wireframe**
- Why it failed: Blender does not snap to hidden objects.
- Worth retrying if: never; making it unselectable is the way.

**Double lattices of a part with an unturned copy of itself (2026-11-26)**
- Why it failed: on a test build's open frame part the best lattice held no more copies with it than
  without, and building the patterns took about a third longer.
- Worth retrying if: a part's own pairings show a nested pair the plain lattice cannot reach.

**`bmesh.ops.convex_hull` for the Arrange tools**
- Why it failed: it needs Blender to be built with Bullet, which not every build has.
- Worth retrying if: never needed; the own hull is small.

**A rigid-group shortcut for moving many parts at once**
- Why it failed: comparing per-part reference positions is not sound (counter-examples found).
- Worth retrying if: done per pair, vectorized over a pair table.

**A redraw after every background slice**
- Why it failed: each redraw restarted the viewport's anti-aliasing; a result that took 0.35 s of work appeared after 12 s.
- Worth retrying if: never; redraws are rate-limited while work goes on.

**Colored icons in every row of the problem list**
- Why it failed: too loud, by the user's judgement.
- Worth retrying if: rows can be tinted subtly.

## Open questions and assumptions

| Question or assumption | Status |
| --- | --- |
| Works on Blender 4.2 - 5.1 | Assumed: API audited against the 4.2 source and compiles on Python 3.11; not run |
| Works on macOS, Vulkan, Metal, a real GPU | Not tested |
| Cost of drawing and of the sidebar read-back on a real GPU | Unknown; Copy Report would tell |
| Snapping to the helper wireframe feels right in daily use | To try by hand |
| The tilt-off-axis rule (large flat faces at least 20 degrees from every axis) | A first rule, to refine |
| Sorting speed on a machine with 6 - 8 worker threads (estimated 2 - 4 s for 30 M triangles) | Estimate; not measured |
| Disk cache of sorted meshes, fast / accurate switch, per-collection ignore | Offered; no decision |
| The packer's weights, gaps and density limit | First guesses; to be corrected in case studies on real buckets |
| Several buckets in one file: collections side by side | Built 2026-11-30 (the owner chose the recommendation) |
| Overflow into new buckets: each round gets the full time set; only Pack From Scratch overflows | Assumed 2026-12-01 (Claude) |
| Compare Layouts presets: Print Quality First at 8 %, Fewest Buckets at 20 % | 20 % kept by the owner (2026-12-01). 8 % stays until he confirms HP's own figure: the only one found, 8 - 10 %, came through Formlabs, so no text calls it HP's number (#59) |
| Bucket Monitoring mixed state shown as "(2 of 3)", lit when any check is on | Claude's choice 2026-12-01 |
| Replace Part: Automatic placement, 1e-4 shape tolerance, Same Shape and whole scene by default, names kept | Assumed 2026-12-03 (Claude), #67 |
| What was asked and what was assumed, item by item | `docs/TALLY.md` |


## Mesh defects by severity (provisional, 2026-12-12, #75)

Rows of mesh problems start with a severity: *Likely fine* (up to `monitor.OPEN_MINOR` = 10 open edges: small
gaps that slicers close), *Unpredictable* (edges of more than two faces, flipped normals, a part inside out:
which side is solid depends on how the printer software repairs it), *May be rejected* (more than 10 open
edges: real holes, no inside). Chosen by Claude from general slicer behavior, not measured on prints; the
owner or a tester should correct them. The parts are tinted orange (the Clearance color) in the viewport,
in the same pass and triangle budget as the collision tint.
