# Changelog

Versions are tagged `vX.Y.Z` on GitHub, each with a pre-release and its zip. Notes on versions
before 1.6.4 are in `AGENTS.md` ("Working notes: state") and the GitHub releases.

## 1.17.0 (2026-12-17)

* **The default packer no longer hands back the quick box layout when a much denser one is within
  reach** (#83): once every part was in by its box the search got only half the time set, and on builds
  with many copies of a few parts it often ran out just before its first layout. The search now keeps
  all its time unless the box layout is already close to the least height the parts could take; when
  the time still runs out, Last Result says "quick layout only: needs more Search Time for a denser
  layout". The synthetic workshop bucket packs to 79 mm instead of 253; the other 12 as before.
* **Quick Check searches for 1.5 minutes** (Search Time Normal, it was Quick, at most 15 s): 15 s could
  end before the first dense layout of a build with many copies; 1.5 minutes reach it on a computer at a
  third of the workstation's speed. An unedited Quick Check from an earlier version is updated when the
  add-on starts; one you edited is kept.
* **The quick box layout is found faster** on builds of many different parts: same layout.
* **Fixed: at Part Quality 0 (the Fewest Buckets preset) some builds kept the quick first layout** and
  spent the whole Time finding nothing better: when a stack was tried with parts that never overlap
  along it (small parts that would fall through a larger one's hole), its spacing came out as minus
  infinity and the stack planning ran on NaN until the time was up. Such parts now make no stack. The 13
  synthetic buckets pack exactly as before.

## 1.16.1 (2026-12-12)

* **Plainer problem rows and messages:** "3.0 mm  part-001 and part-002", "part-001 hits part-002",
  "1.2 mm  part-001 to a wall" (no brackets or bars); no "nudged 0.002 mm"; the export error says where to
  install the 3MF add-on.

## 1.16.0 (2026-12-12)

* **Plainer verdict:** "2 Pairs Too Close" (was "2 Clearance Warnings"), "1 Part Too Close to a Wall" (was
  "Within Wall Gap"), "Touching a Wall" without "(needs 0.001 mm)". The getting-started guide's export step
  is checked by a journey: File > Export > 3MF with **Export As: A Print File** keeps every part in place
  (the 3MF add-on's default centers the parts).

* **Getting started** guide for Magics / Netfabb users new to Blender (docs/GETTING_STARTED.md, linked
  from the README). The status line says "N Parts Waiting Beside the Bucket" (was "Staged Outside"), and no
  longer speaks of "the others" when every part waits beside it (#65).

## 1.15.0 (2026-12-12)

* **Part tools in Manual Packing** (from a colleague's smoke test): **Lay Out Beside Bucket** puts parts on a
  grid beside the bucket, biggest first, and **Lay Out Imported Parts** does it after every import (#73);
  **Turn 90°** buttons, +/- X, Y, Z, each part about its own middle (#78); **Hide Unselected / Show All**,
  Blender's own H / Alt+H, also in the right-click menu (#76); **triangle-count warnings** per part and
  for the build (1 M and 10 M by default, in Preferences > Performance) with a **Decimate** menu (to 500 k,
  to 200 k, Planar) that adds a modifier to every copy, so it can be changed or removed (#74).
* **Mesh defects** are tinted orange in the viewport and triaged in their rows: *Likely fine* (a few open
  edges), *Unpredictable* (non-manifold edges, flipped normals, inside out), *May be rejected* (more than 10
  open edges). Provisional rules, not yet checked against prints (#75).

## 1.14.0 (2026-12-12)

* **Autopacking, round 2:** starter presets (Print Quality First, Fewest Buckets, Quick Check) in the
  preset menu; an estimate above Pack ("At least N mm tall" or "At least N buckets", from the parts'
  volume at Max Density); Lock Packed / Unlock All; the result counts parts per bucket, and the part
  list shows packed n/m in red for parts not all packed; plainer Priority tooltips.

## 1.13.0 (2026-12-12)

* **Autopacking, reorganized for people used to other packers** (docs/PACKER_UI_REVIEW.md): sub-panels in
  the order of the work, Parts, Spacing (mm), Rotation, Strategy, After Packing, then Pack and a **Last
  Result** table (parts packed, buckets, build height, density, time); Compare Layouts, Fix Issues Options
  and Advanced closed below. The part list shows Turn and Qty columns that fit a normal sidebar, and the
  picked row's settings in full under it, with Lock in Place. **Packing presets** in the panel header
  save and load every packing setting. Plainer names: Priority (was Goal), Search Time (Effort),
  Preferred clearance (Aim). Saved files and scripts are unaffected (same property names).

## 1.12.0 (2026-12-11)

* **Resizing the sidebar is smooth again:** the Layer Density picture is made again only once the
  resizing stops, at widths in steps of 16 pixels (each picture took 20 - 60 ms plus copying it in).
* **Settings moved to the add-on's preferences** (Edit > Preferences > Add-ons > Bucket Builder): Display
  (now one setting for every file; a file's own choices are taken over the first time one is opened),
  Units (still the open file's own) and Performance. The sidebar has no Settings panel any more.
* **Build Report:** the numbers are in *Packing Statistics*, closed by default (those that warn stay in
  view); the Layer Density legend is a section of its own; "Mean Density" is "3D Density".
* **Export Print File is hidden** until the interface overhaul brings it back.
* **Dense layers** get a very thin, faint outline again.
* **Bucket names** in the viewport show the printer on a second line.
* **Rotation rules**: Tilt Range (upright, leaning between Least and Most degrees off vertical, turned about Z
  with Turn About Z) beside Fixed, About Z and Free; a bucket default (Autopacking), overridden per collection
  (Properties > Collection > Bucket Packer), per mesh (the part list) or per object (Properties > Object).
* **Fit N of M**: a Quantity per part (the part list, Properties > Object): the Copies there are, At Least N,
  or Fill (as many as fit after the other parts). Linked copies are added for the ones placed.
* **Part Quality, provisional rules** (the owner, 2026-12-11): stair-stepping weighs a quarter of the other
  defects of a part's turn, so it shows only above about 50 %; Tiger Striping (PA12W) counts faces within 5
  degrees of facing +-X (was 30); Prefer Faces Down is out of the interface (an open question: a plaque's
  large flat face is its back).

## 1.11.0 (2026-12-11)

* **Part Quality at 100 % now turns parts to avoid defects** (the owner saw nothing tilt): a 50 x 50 mm face
  with a defect of its turn (pointing up, stair-stepping, the material rules below) now costs 50 mm of
  height at 100 % (2 mm before; nothing at 50 %), stair-stepping counts in the packer's score, freely
  turning parts also get Suggest Orientation's turn (which may tilt off axis), the lowest possible height
  no longer ends the search while a defect remains, and the box layout is compared with its defects counted.
* **Material and mode rules** (Part Quality): Avoid Side-Facing Flat Surfaces (PA12W, Tiger Striping: large
  vertical faces facing +-X) and Avoid Large Flat Vertical Surfaces (5200 Balanced, Vertical Face: large
  faces within 10 degrees of vertical). Off by default; the packer, the Problems list and Suggest Orientation
  all count them when on. Prefer Faces Down: among turns with the same defects, large flat faces down.
* **The Part Quality thresholds are editable** (Capillary Defect, Stair-Stepping, Elephant Skin distance,
  large-face area, Vertical Face), and the packer uses them too.
* **Suggest Orientation looks at the part's shape**: plates and prismatic parts (large flat faces over a
  third of the outer surface) are turned to their smallest box and tilted about one axis; only if that
  leaves a defect, or for organic parts, does it turn about any axis. The report names the shape and the way.
  It has checkboxes for the two material rules and Prefer Faces Down.

## 1.10.0 (2026-12-11)

* **Part Quality**, a pane of its own beside Build Volume and Collision Detection: *Evaluate Part Quality*
  (its own switch; scenes that had print-quality notes on keep them), *Show* the defects to list and draw
  (Capillary Defect, Stair-Stepping, Elephant Skin, Wall Elephant Skin), Stair-Stepping Lines with Visible
  From, and the thresholds. Stair lines follow the Problems display switch and are hidden where Crosscut's
  section (or Alt+B) clips the faces.
* **Manual Packing:** *Center on Bucket Floor* (the selected parts together to the middle of the active
  bucket's floor) and *Minimize Shadow* (the turn with the smallest footprint seen from above). *Tilt Off
  Axis* can tilt about one axis or two (Adjust Last Operation).
* **Wall Gap** grays out only while the build volume is hidden; the packer keeps it either way.
* **Layer Density** is redrawn at once when the panel's width changes, so it is never shown rescaled.
## 1.9.4 (2026-12-10)

* **One Clearance Between Parts and one Wall Gap** for the build check and the packer, shown in both tabs;
  in Autopacking they sit together at the top (Clearance Between Parts, Aim For, Wall Gap). Wall Gap is
  2 mm by default. Files from 1.9.3 keep the build check's values where they were set, otherwise the
  packer's where it was the one using them; values left at their defaults take the new ones.
* **The packer's Time is in minutes** (10 means ten minutes); files from 1.9.3 are converted.
* **Local view** no longer shows the print-quality shading or stair lines of parts it hides.
* **Parts staged wholly outside the bucket get no checks** (collisions, clearances, wall gap, mesh
  warnings, print quality).
* **Mesh warnings name flipped normals apart** from non-manifold edges, as the 3D Print Toolbox does (its
  Bad Contiguous Edges); "non-manifold" now means edges of more than two faces only.
* **Problems list:** one row per part and defect; a click on a print-quality row selects its part.
* **Stair-Stepping Lines on by default**, and stair-stepping faces aren't filled while they show.
* **Layer Density is sharp with Windows display scaling** (the picture was made for the Resolution Scale
  alone and enlarged when drawn).
* **Fixed: the build check complained about a pack that had succeeded** ("5.00 mm apart" with Aim and
  Clearance both 5 mm; #62): the packer let pairs through a hair under the clearance. The add-on now packs
  to the checker's clearances + 0.002 mm, so every pair it calls clean is clean to the build check.
* **Fixed: the quick box layout could put parts closer than the gap** (#62): the gap was kept on one side of
  each box only; boxes placed on the other side came out as little as 0.08 mm apart.

## 1.9.3 (2026-12-10)

* **Labels in Decal Press too:** with Decal Press 0.11 or later, location and rotation labels are listed
  with a part's decals in Decal Press's panel (Material tab, with a Remove button) and can be made there
  (New Decal > Text > Label). Bucket Builder registers itself with Decal Press for this; neither needs the
  other to load.
* **Print-quality defects are named by the defect** (the owner's colleagues): Capillary Defect (PQ-07,
  a large flat face pointing up), Stair-Stepping (PQ-09, a large face a few degrees off the layers),
  Wall Elephant Skin (PQ-06, a large flat face close to a side wall) and Elephant Skin (PQ-05, two large
  flat faces close together) in the Problems list, the Build Report and Compare Layouts; the cause is in
  each row's tooltip. A **?** button beside Print-Quality Notes explains each defect and what to do.
  "Wall Elephant Skin" and "Stair-Stepping" are proposed names, waiting for the owner.
* **Suggest Orientation** (Arrange > Orient): turns each selected part so its large flat faces show none
  of those defects, as low as that allows. Adjust Last Operation has a checkbox per defect to allow it
  (for example Stair-Stepping) and run again. About 1.6 s for a 2 M triangle part, instant when adjusted.
* **Stair-Stepping Lines** (Settings > Display > Print Quality): the printer's layer lines (Layer
  Thickness, 0.08 mm by default) drawn on the parts only where neighboring lines lie farther apart on the
  surface than Visible From (0.5 mm by default: faces under about 9 degrees off flat). On steep faces they
  lie close and the steps don't show, so nothing is drawn there. Color in the preferences.

## 1.9.2 (2026-12-09)

* **The quick first layout fits one more of a tapered part** (the owner's 6th socket): copies turned
  alternately up and down, side by side, were measured on 0.5 mm cells, which cost up to a cell per
  contact; when not every copy fits, the box pass now tries 0.25 and 0.125 mm. Six synthetic ribbed
  bowls in a 162 x 124 mm floor: 4 placed before (the search found no more), all 6 now, at once.
  The synthetic buckets pack exactly as before.
* **Fixed: labels showed through the part in Solid view** (their faces on the far side were drawn over
  the near side, so the part looked hollow around the label). Only faces turned toward you are drawn now,
  with a much smaller pull toward the viewer.
* **Fixed: Pack From Scratch packed nothing ("0 of 10 parts") with Snap to Build Volume on**, and left a
  ghost bucket outline: the snap wireframe was taken for a part, couldn't fit, and was moved beside the
  bucket. It is never packed now (nor checked or exported).
* **The active bucket follows a box selection:** when the active object isn't among the selected parts
  and they are all in one bucket, that bucket becomes the active one (its snap target and settings).
## 1.9.1 (2026-12-04)

* **Display, the owner's notes of 12-04:** the warning badge's backdrop is a triangle; a part touching a
  wall is painted (its surface within 3 mm of the wall, and the wall); with Wall Gap on, the inner volume
  is a dashed line as strong as the outline and the outline turns faint (Settings > Display > Style:
  Wall Gap Line, Outline With Wall Gap); Build Volume checkboxes in the order Check, Show, Snap (grayed
  while the volume is hidden), Wall Gap; dense layers shaded more lightly, their color and opacity under
  Display > Colors; the Layer Density legend in at most two columns without the target sentence; the
  larger view (expand icon) is much larger, plot left and numbers right; report rows wrap instead of
  being cut off.
* **Fixed: Blender could crash on Undo** (1.9.0, Windows) while the Build Report was on: it kept the
  scene's settings between steps, and undo frees them. It now keeps plain values. Labels no longer
  touch anything in the undo handler either; they catch up a moment later.
* **Labels: one step.** Choose what the label shows (Location, Rotation or Both), a prefix and the
  letter height, press **Add Label**, click on the part: every copy gets its label at once. (Place
  Label then Make Label is gone; a part that already has a text decal offers *Use Its Decal*.)
* **Fixed: labels didn't show on the copies in Solid view** (Blender's Solid view doesn't show layered
  textures; Bucket Builder now draws them as Decal Press draws its decals), and Add Label failed with
  Decal Press 0.10.0, which has no Replace mode, or when Decal Press was being reinstalled.
* **Dense builds pack much sooner.** 20 parts of 2 M triangles each (40 M in all): first layout 256 s
  -> 5 s, whole run 327 s -> 17 s with a 30 s limit, same layout. The print-quality face check, the
  nesting-stack check and each orientation's size no longer go over every triangle or vertex again and
  again (sizes come from the convex hull, faces are found once per part and turned, stack maps are made
  once per mesh and turn, in threads). The box layout is shown before the stacks are tried.
* **Pack starts without a long freeze**: Blender reads the meshes the way the build check does
  (40 M triangles: 8.3 s -> 0.5 s on Blender's main thread, identical data).
* **The first layout is staged** (the owner's idea): parts that turn about Z go in unturned first,
  free parts of a few kinds in their flattest orientation; the turns come in the later runs. First
  layouts of the synthetic mixes 3 - 4 times sooner, same final heights. `BB_FIRST_TURNS=1` restores
  the old first layout.
* **Turn Step respected** (#72): with rotation about Z, every turn is now a multiple of the Turn Step,
  from the part as it sits (object rotation counts; nothing needs to be applied). The box pass, its
  rows, the turned probes, the 45 degree wall turns and the stacks used other angles.
* `docs/PACKER_HOW_IT_WORKS.md`: the order of the packer's stages, what is voxelized when, and where
  the triangle count costs time. `tools/bench_dense_pack.py` measures dense builds.

## 1.9.0 (2026-12-04)

* **Labels that follow the part** (#70, #71; panel Labels in the Bucket Packer tab): place a label once on
  a part with Decal Press, choose what it shows and press Make Label; every linked copy then shows its
  own code. *Location*: XXYYZZ, where it sits in its bucket (00 at the volume's low corner, 99 at the far
  one, 505050 in the middle; one step is 3.8 x 2.84 x 3.8 mm in a 5600). *Rotation*: three letters, A = 0
  to X = 345 degrees in 15 degree steps about X, Y and Z (AAA = as modeled, GAS = 90 / 0 / 270), with an
  asterisk after a letter more than 0.1 degree off its step. *Both*: location above rotation. A copy
  redraws 0.5 s after it stops moving or turning, never while the packer runs. Optional prefix. Needs
  Decal Press: *Get Decal Press* opens its releases page (the add-on still downloads nothing). Design,
  including serials: docs/proposals/dynamic-labels.md.
* **Layer Density plot, the owner's notes** (#66): the right axis is the printer's layer number at the top
  ("Layer #": height / layer thickness, 163 mm / 0.08 mm = 2038; Layer Thickness is a new field of the
  printer, 0.08 mm by default), the picture fills the sidebar's width, and the legend reads Sparse Layers,
  Nominal Layers, Dense Layers, Selected Layers, Mean Density, Target Density (10 %), Max Allowable
  Density (20 %), with the percentages from the settings.
* **Replace Part: Rename Copies** (off by default): the replaced copies take the replacement's name
  (part-A.001, part-A.002, ... in the order of their old names; the replacement keeps part-A).
* **Replace Part...** (#67; Manual Packing, and Object > Link/Transfer Data): gives every copy of a part
  another mesh, each copy staying where it was, for example customer parts swapped for stand-ins before a
  file is shared. Copies are linked duplicates and, by default, separate meshes of the same shape however
  they are placed (never a mirror image). The replacement keeps its own coordinates when it was modelled in
  the part's, and is otherwise fitted to the part (centers of mass and principal axes); As Placed copies a
  placement you set by hand. Names, collections, buckets and settings stay; one undo step.
* **Shells within a part are no longer a mesh warning** (touching or overlapping): slicing fuses them
  into one solid. The Union Shells repair went with it.
* **Packed builds are centered in X and Y** (#60, Center in Bucket under Autopacking, on by default): at the
  end of a pack, each bucket's parts move together to the middle of the floor, so a sparse build no longer
  sits in a corner. Gaps, heights and the arrangement don't change; a bucket with locked parts stays put,
  and Fix Issues doesn't center.
* **Esc / Stop Packing stops at once** (within about 0.1 s on the test buckets, at most 0.7 s; it could
  take tens of seconds, after which the worker was killed at 5 s). Compare Layouts stops the same way.
* **Packing is faster on buckets with stacks or compaction**: the packer no longer paints collision
  regions (a 1.7.0 viewport feature) in its own collision checks.
* **Flat-face rules, new numbers** (Calvin, 2026-12-02): one size of large flat face everywhere,
  2500 mm² (the wall rule's 1000 mm² is gone). Flat Faces Close and Flat Face by a Wall share one rule:
  within 1° of parallel they count closer than 10 mm, at 5° only closer than 5 mm (linear between),
  beyond 5° not at all. The packer's wall goal now weighs distance the same way instead of counting
  faces parallel to a wall anywhere.
* **Dense Layers warns about layers over the density target** (#64): the Build Report's warning and
  the orange dots now mean "over Max Density". Only when no layer is over it, layers far above the mean
  (+ 1.5 standard deviations) show as a softer note, saying which rule it is.
* **The Layer Density plot reads like part of Blender** (Calvin, 2026-12-02): its numbers and axis names are
  in the interface font at the interface scale, drawn 1:1 (they were a blocky bitmap font, scaled); a
  second axis on the right gives the layer number; the mean's value sits under its line; dashed lines
  mark Max Density and the 20 % Fewest Buckets target, always in range; the legend is a row of colored
  markers, and a line under it says which rule marks layers dense, with the numbers (mean + 1.5σ spelled
  out). "Bottom edge: the build plate" is gone.
* **Fixed: parts reaching above the volume broke the density plot** (#66) with an IndexError on every check.
* **Sharp Density Change** in the Build Report (#63, PQ-15): a warning when the layer density changes by
  more than 15 points within 5 mm, up or down, the empty powder above the build included (an array of
  cubes all ending at one height). A check only for now; the packer doesn't stagger tops yet.
* **Default density limit 10 %** (was 12 %); Compare Layouts' Print Quality First at 10 %, Fewest Buckets
  at 20 %. A scene whose Max Density was never changed reads the new default; a value set by hand stays.

## 1.8.0 (2026-12-01)

* **Preferences show whether the compiled packing code loaded** (and the console says why when it didn't). Without it, the smallest box and packing fall back to much slower NumPy code without telling anyone.

* **Bucket Monitoring switches all three checks** (the button at the top of the Bucket Monitor tab):
  a click turns Detect Collisions, Monitor Build Volume and Evaluate Density on together, or, while any
  of them is on, off together. It is lit while any check is on and says "2 of 3" when only some are;
  each check still has its own switch below.
* **Overflow Into New Buckets** (Autopacking, on by default): when Pack From Scratch can't fit every part,
  it makes a new bucket with the same printer beside the first and packs the rest there, and so on until
  every part is in (or a part fits no bucket, e.g. larger than the printer). Buckets packed together share
  an outline color; the badge says "Packed into 2 buckets" and the result line names the count. With the
  option off, the parts wait beside the bucket as before ("N Parts Didn't Fit").
* **Buckets in the Bucket Packer tab too:** a Buckets section at the top of Autopacking holds the same list
  and New Bucket / Duplicate buttons as the Bucket Monitor tab.
* **Compare Layouts (prototype, #59):** packs the active bucket's parts for two or three goals at once
  (Print Quality First, Fewest Buckets, Current Settings), each as a row of buckets in its own color, live,
  side by side; a table gives each layout's buckets, height, density and flat-face notes, and Keep moves
  the parts to the chosen layout and deletes the others' copies.
* **Minimize Box Volume about seven times faster** (#58): about 30 ms instead of 0.2 s on the
  workstation for a part of 170 k vertices, through Blender. The hull is built by quickhull, each
  hull face direction gets the exact smallest rectangle (rotating calipers) instead of a search over
  angles, the principal and own axes are tried too, and Blender's vertex positions are read through
  the position attribute (0.2 ms instead of 21 ms). Boxes are as small or smaller on every test
  shape; the packer's first stage uses the same search.

## 1.7.0 (2026-11-30)

* **Collisions are painted where they really are** (#44): once the parts stop moving, red hatching
  (now the same style as the out-of-volume hatching) covers only the surface of each part that is
  inside the other, orange the surface within the clearance, and nothing else. It never turns into
  boxes however deep the overlap; large triangles of coarse meshes are split so the paint follows
  the overlap. While a part is being dragged the quick preview of before is shown.
* **Display settings** laid out like Blender's Viewport Overlays: Viewport, Collisions and Clearance
  check boxes, then Style and Colors (now with the Print Quality color). Intersection outlines and
  collision markers are off, and the tint 0.25, in new scenes and new installs.
* **Flat face by a wall** (PQ-06 in the Problems list and Build Report): only a face that faces a side
  wall within 10 mm counts, from 1000 mm2 (about 32 x 32 mm). A face parallel to a wall far from it
  is no longer named; a smaller face right at the wall now is.
* **Mesh check:** edges are counted as Blender and the 3D Print Toolbox count them; overlapping shells
  are no longer a warning (they print as one solid). Every mesh warning has a Repair button in its
  row (Apply Scale, Union Shells, Make Manifold, Recalculate Outside, as needed; one undo step).
* **Several buckets in one file (#55):** New Bucket and Duplicate Bucket at the top of the Bucket Builder
  panel make a second bucket beside the first, as a collection with its own printer and build volume
  (Duplicate copies the parts too). Once there are two, a list shows them; the highlighted bucket is the
  one that is checked, reported, packed and exported, and clicking a part of another bucket makes that
  one active. The other buckets show as faint outlines with their names. Export writes the active bucket
  as if it sat where the first one does. Delete Bucket removes a bucket with its collection and parts (the
  first bucket holds every part in no bucket's collection and stays). A file with one bucket is unchanged.
* **Layer density plot:** the axes are labeled on the plot itself, each with its range and unit (Height in
  mm up the left, Density in % along the bottom). Selecting parts marks their layers: a white ring round
  each of their dots and a faint bar for their own share of the layer.
* **Dense layers:** the bands are shaded without an outline; Show Dense Layers moved to the top of the
  Build Report, under Print-Quality Notes, with ◀ 1 / 3 ▶ on its row to step through the bands (the
  band they are at is shaded a little stronger). With Crosscut 0.24.0 or newer, turning it on puts a
  horizontal section through the middle of the densest band, and the arrows move the section from band
  to band (never over a section of your own; turning it off gives Crosscut its settings back) (#53).
* **Buckets:** choosing a bucket in the list frames it in the viewport (as View Build Volume does)
  without changing the selection. Each bucket has an eye that hides its parts in the viewport, as the
  Outliner's eye hides a collection, so many buckets of large parts stop slowing the viewport. The
  active bucket is always shown: its eye is grayed out, and choosing a hidden bucket shows it.
* **Layer density plot:** the % of the Density axis read as "(Z)" in the sidebar; the units now follow
  the axis names without brackets, and the dots are larger, brighter and have a dark rim.
* **Packer, first layout in seconds for copies of one part:** each part is turned to its smallest box
  first, and copies that do not fit as boxes on a grid are tried lying side by side, packed by their
  round sections (two, one, two, each row in the dips of the one below). Five socket-sized parts that
  needed Keep Trying and minutes now go in on the first click. When not every copy fits, the most that
  do are the first layout, and the search goes on from there.
* **Smallest box (Minimize Box Volume, and the packer's first step):** about four times faster on large
  parts (a part of 170 k vertices: 0.9 s to 0.2 s on the workstation), with the same results; copies
  and instances of one mesh are worked out once (six copies: 5.3 s to 0.4 s). Packing free parts ends
  sooner for the same reason (synthetic test buckets: same layouts, up to six times sooner).
* **Packer progress:** the badge in the viewport becomes the packer's status while it runs: a ring that
  fills and the step it is on ("Analyzing mesh 1 of 1", "Trying simple layouts", "Packing part 2 of
  4", "Improving layout", "Finishing up", "Spreading the parts out"), with a time left only where it is
  known. The panel and the status bar say the same. After a pack that left parts out the badge says
  "2 Parts Didn't Fit" until anything changes. When every part is in and the packer is still looking
  for a denser or lower layout, the ring and the headline turn green: "All parts fit", "Esc to keep it
  (230 mm high), or let it improve".
* **Fixed:** stopping the packer (Esc or Stop Packing) while it was busy inside a long step could
  freeze Blender for good.
* **Packer:** Rotation is Free by default.

## 1.6.10 (2026-11-26)

* **Build Report:** Show Dense Layers marks the bands of dense layers (the orange dots) as faint orange
  slabs in the viewport, and "◀ Dense Band 1 of N ▶" steps through them, framing each from the side.
  A horizontal section through the band waits for Crosscut's section interface (#53).

## 1.6.9 (2026-11-26)

* **Mesh check:** shells within one part that touch (along an edge or at a corner) or overlap are named
  too. Blender's non-manifold count calls them clean, but an STL export welds the touching vertices and
  other programs then report open or non-manifold edges; a shell wholly inside another (a hollow part's
  inner wall) is not counted.

## 1.6.8 (2026-11-26)

* **Overlay:** the bucket's outline sits behind the parts (no faint line through them) and always wins
  over the floor grid and axes it used to flicker with (#28).

* **Mesh check:** parts with open edges, non-manifold edges or inside out (a negative scale included)
  are named in the Problems list and the verdict, and warned about at export; Collision Detection >
  Check Part Meshes turns it off (#29).

## 1.6.7 (2026-11-26)

* **Printers:** a name another printer already has is refused with a message; adding, editing, renaming
  and deleting a printer are undo steps for the scene (the library itself lives in the preferences) (#15).
* **Export:** a red box above Export Print File lists what is wrong with the build (parts outside the
  volume, staged ones too, collisions, gaps under the clearance) before you press it (#31).
* **Fix Issues:** when the live check has caught up, the last-result line says what is still wrong
  ("Still to fix, selected: A x B (collision)") and selects those parts, or says nothing is left (#32).

## 1.6.6 (2026-11-26)

* **Panels:** Preferences > Panel Location puts the panels in the 3D Viewport's sidebar (default) or the
  Scene tab of the Properties editor; Sidebar Tab and Packer Tab rename the two tabs (the same name puts
  everything in one tab). The names match Crosscut's (#38).
* **Packing:** the status line says when the packer takes extra time (parts still left out, or the build
  near the top), and the Time setting's tooltip explains it.

## 1.6.5 (2026-11-26)

* **Packing:** a part that may turn freely now starts from its smallest bounding box when its principal
  axes would leave it on a slant (open frames and trays), so such parts pack square and closer.
* **Packing:** the finished layout is checked once more by the exact engine; a part that breaks a rule
  is left beside the bucket with the reason "failed the final check", never handed back wrong.
* **Overlay:** stays drawn over Crosscut's cut faces whichever add-on loads first (#28).

## 1.6.4 (2026-11-26)

* **Packing:** a quick first pass turns each part to its smallest box and packs the boxes, so easy
  builds (a few identical parts) are solved in seconds; it keeps the density limit and puts flat
  faces down when Part Quality counts them. Pack From Scratch first moves every part beside the
  bucket. "Improve Packing" when every part is in, "Keep Trying (N waiting)" when some are not; the
  status says Esc keeps the layout on screen.
* **Units:** parts under 0.5 mm or over 1 m across are named with a Scale x1000 / Scale /1000 button
  (`bucketbuilder.fix_scale`, shared with the 3D Printing template). Guessing the unit from the parts
  is back as Settings > Units > Dynamic Bucket Sizing, off by default.
* **Build volume:** New and Edit Printer open a dialog with the dimensions (the Advanced section is
  gone); Snap to Build Volume also under Check Build Volume, snaps to the wall gap when it is on,
  settles turned parts on the wall (#52), and goes away with the monitor; Nudge All Inside / Nudge
  Selected; the wall-gap shading stays beside the out-of-volume hatching.
* **Density:** Evaluate Density (was Density Report); the figure has a header, an expanded view,
  "Build Plate" under it and a legend one line each; print-quality notes in the Problems list and
  the viewport (#51).
* **Manual Packing:** Align to Plane: click a face to lay it on the build plate (#50).
* **Panels:** Options renamed Settings, Part Colors in Display, Units above Performance; the last
  pack or fix result stays under the verdict.
