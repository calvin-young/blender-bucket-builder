# Bucket Builder

Live collision, clearance and build-volume monitoring for 3D-print build
preparation in Blender, aimed at dense HP Multi Jet Fusion nests.

Switch on what you want checked and arrange parts as usual: every mesh object
of the build is watched, and the viewport shows where parts intersect, where
they are closer than the clearance you set, and what sticks out of the
printer's build volume. The scene itself is never modified; everything you see
is drawn on top.

Requires Blender 4.2 or newer.

## Install

Edit > Preferences > Get Extensions (or Add-ons) > the down arrow in the top
right > Install from Disk, and pick the `bucket_builder` zip file. Installing
a newer version over an older one keeps your printers and settings.

## Use

Open the sidebar in the 3D viewport (N) and the **Bucket** tab. It has seven
panels; each can be folded away by a click on its title.

| Panel | What is in it |
| --- | --- |
| **Bucket Builder** | How the build stands, and the list of problems. |
| **Collision Detection** | The switch for collisions and clearance, their settings, and which parts are checked. |
| **Build Volume** | The switch for the build volume, the printer, the wall gap. |
| **Arrange** | Tools for placing parts by hand: drop to the floor, turn to the smallest box or height, tilt off axis, snap to the volume. |
| **Build Report** | The switch for the density report: parts, volume, packed height, 3D density, the density of every layer and a picture of it. |
| **Pack (Experimental)** | Arranging the parts in the build volume automatically. |
| **Options** | Part colors, what is drawn, performance figures, units. |
| **Export** | Writing the build to a 3MF file (not in this version yet). |

There are two switches, and they are independent:

1. **Detect Collisions** checks every part against its neighbors.
2. **Monitor Build Volume** shows the printer's build volume and checks that
   every part is inside it.

Both are off in a new scene. Switch on one or both, then move, rotate or scale
parts: results follow while you drag.

| What you see | Meaning |
| --- | --- |
| Red cross-hatching and a red curve | Parts intersect. The curve is where the two surfaces cross; the hatching covers both surfaces around it. |
| A part shaded red | It collides with at least one other part. In a crowded build this is how you tell the parts at fault from their neighbors. |
| Red box around a part | The part is completely inside another part. |
| Amber diagonal hatching, a line and a distance | Parts are closer than the clearance. The line joins the two closest points. |
| Magenta hatching | The part of a mesh that is outside the build volume. |
| Magenta box | A part that is entirely outside the build volume. |
| A wall of the build volume in magenta | Something goes through that wall. The other walls keep their color. |
| Amber hatching next to a wall, and a distance "to wall" | A part inside the volume but closer to a side wall than the wall gap you asked for. |
| Thin inner box | The limit set by the wall gap. The side a part is too close to turns amber. |
| A small gray ring | A problem you have chosen to ignore (see below). |
| "~" in front of a distance | The gap is at most that; the search for the smallest one was cut short. This happens between parts with large faces lying side by side. Whether the pair touches, and whether it keeps the clearance, is never left at that: those two questions are searched to the end (the verdict says "Checking" meanwhile). |

### The verdict

The **Bucket Monitoring** sign at the top of the sidebar is lit while
something is being checked, and gray while both switches are off. The box
under it says how the build stands, one line for each kind of problem, the
most serious first, each with an icon in its color. The badge in the bottom
right corner of the viewport shows the same lines: the first one large, with
a large icon.

| Icon | Line | When |
| --- | --- | --- |
| Magenta square | 2 Parts Outside Build Volume | Parts reach out of the volume, or are outside it altogether. |
| Red cross | 3 Collisions Detected | Parts touch or cut through each other. |
| Amber triangle | 4 Pairs Too Close | Parts closer to each other than the clearance. |
| Amber square | 1 Part Too Close to a Wall | A part too close to a side wall. |
| Amber triangle | Not Everything Checked | The scene holds something that is left out (see "What is checked"). |
| Amber ring | 2 problems ignored / 1 part ignored | What you have left out on purpose, so that it is not forgotten when the build is finished. |
| Green tick | Build OK | Both checks are on and there is nothing to report. With only one of them on it says **No Collisions** or **Inside Build Volume**. |
| Magnifier | Local view: 2 of 6 parts shown | This viewport shows some of the parts only (see "Problems"). The lines above it are about the whole build all the same. |
| Gray | Preparing Parts / Checking | Still analyzing: parts are being read, pairs are being checked, or gaps that could still turn out to be under the clearance are being measured. A problem that is already known is shown at once. |
| Gray | Not checking collisions / Not checking the build volume | That switch is off. |

The last line, with the "i", names the printer the build is being checked
for (in the badge it is in the color of the build volume).

The badge sits at the right edge of the viewport. The sidebar lies on top of
the viewport there, but only as far down as its panels go: when they reach
the badge, the badge moves to the left of the sidebar, and back when you fold
panels away or switch to a shorter tab.

### Problems

**Problems** lists everything that needs attention, in order of severity:
outside the build volume, collisions, clearance, wall gap. Clearance warnings
are sorted by their gap, the closest pair first, and so are the wall-gap
warnings; the gap is what their line starts with: `[3.0 mm] Block | Pin`.
Each kind has its icon, and a slim tab at the left end of the line in the
color that kind has in the viewport: magenta, red, amber.

Click a line, or use **Previous** / **Next**, to frame the problem in the
viewport and select the parts involved; the status bar then names them in
full. The list scrolls when it is long, and its lower edge can be dragged to
make it taller.

Every entry has three buttons:

* **Magnifier: isolate.** Shows the parts of that problem on their own, in
  Blender's local view. Click it again to see the whole build. The view stays
  where it is, so switching it on and off shows the same spot with and
  without its surroundings. The magnifier between Previous and Next is the
  same switch for whatever entry you are at: leave it on and step through
  the list to see one problem after the other.
* **Eye: ignore.** The problem stays in the list, grayed, but it is no longer
  drawn and no longer counts: the verdict is about what is left, and says
  "1 problem ignored". It counts again by itself as soon as it changes, for
  instance when one of the parts is moved. Moving both parts together does
  not change it. Click the eye again to stop ignoring it.
* **Lock: ignore for good.** However the parts are moved, the problem does not
  count. Use it for parts that are meant to touch, or for a part that is
  meant to stand outside. One thing a lock does not cover: two parts locked
  as *too close* count again when they *collide*, because that is another
  problem and a worse one. (A plain "ignore" of a clearance warning does not
  cover a collision either.) Click the lock again to go back to ignoring the
  problem only as it is now.

**Ignore None**, under the list, forgets everything that is ignored. The
line beside it counts what is ignored, also what is "not in the list": a
lock on two parts that are apart just now is still there, and takes effect
when they meet again. Ignored problems are saved with the scene.

While a viewport is in local view (through the magnifier, or with numpad `/`)
it shows the problems of the parts it shows. If you move one of them into a
part that is not in the view, that part appears shaded red, as a ghost:
nothing new goes unnoticed while you work on two parts. If you would rather
see every problem of the build in such a view, set **Options > Display > In
Local View** to *Whole Build*. The verdict always speaks for the whole build;
in the badge of such a viewport, and in the box at the top of its sidebar, a
line says how many of the parts are to be seen ("Local view: 2 of 6 parts
shown"). Numpad `.` frames the selected parts as a whole.

### Collision Detection

* **Detect Collisions**: the switch. While it is off nothing about pairs of
  parts is worked out; what was known is kept, and switching it on again
  only looks at what has moved since.
* **Clearance Between Parts**: the minimum gap you want between parts, in
  millimeters. Closer pairs get a warning; untick it to check collisions
  only. Parts collide when they touch or cut through each other.
* **Ignore Hidden Parts**: off by default, because a part you hid to see past
  it is still in the build. Hidden parts are then checked like the others.
  They are not shaded or hatched, but a problem with one is drawn (curve,
  line, marker), listed with "(hidden)" after the name, and counted in the
  verdict. Tick it and anything hidden is left out, of the build volume check
  as well; the verdict then says how many hidden parts are not checked. Only
  the eye in the Outliner (or `H`) hides a part in this sense. A part that is
  *disabled in viewports* (the screen icon) is not worked out by Blender at
  all and cannot be checked; **Parts** says how many there are.
* **Parts Inside Parts**: also report a part that lies completely inside
  another one although their surfaces do not touch. This needs closed
  meshes; switch it off if open shells cause false alarms.
* **Parts** (fold it open): leaving objects out of the checks, see below.

### Build Volume

* **Monitor Build Volume**: the switch. While it is off the volume is neither
  drawn nor checked, whatever the two checkboxes say.
* The **printer** menu sets the volume. The plus button saves the current
  size as a new printer, the disk button stores it in the selected printer,
  the minus button deletes the printer. Printers are kept in the add-on
  preferences, so they are there in every file.
* **View Build Volume** frames the whole volume. (A new Blender viewport
  does not see further than 1000 units; if the volume would be cut off, the
  view's Clip End is raised.)
* **Show Build Volume** draws it; **Check Build Volume** warns about parts
  that reach out of it. Under the switch above, each works on its own.
* **Wall Gap** (in millimeters) is optional. When ticked, a part that sits closer than
  this to a side wall (X and Y; the floor and the top are not counted) gets a
  warning. A part that actually crosses a wall is an error.
* **Advanced**: type a **Size** of your own, place the volume with a corner on
  the scene origin or centered on it (**Origin**), shift it (**Offset**).

### Options

* **Part Colors**: two buttons that switch the viewport between *Custom* (one
  color for every part, which lets the problems stand out; the swatch
  underneath picks it) and *Random* (a color per part, which tells the parts
  apart). These are Blender's own settings of solid shading; if the viewport
  is in another shading mode, a button to go back to solid shading appears.
* **Display**: a switch for each thing that is drawn. First the badge and the
  whole overlay; under *Collision* the shading of colliding parts, the
  outline of an intersection and the collision markers; under *Clearance*
  the line between the closest points, the ring that marks a warning and the
  distance written next to it (the last two are separate: you can have the
  distance without the ring). Then what a viewport in local view shows, how
  strong the shading is, the distance between hatch lines in pixels, whether
  hatching that is hidden behind geometry shows through (**Hatch X-Ray**)
  and how strongly, how much the walls of the volume are tinted, the size of
  the badge, and the colors.
* **Performance**: see "When it feels slow".
* **Units**: *Auto* follows the scene's unit scale, and treats a default
  scene holding millimeter-sized numbers (the usual STL import) as
  1 unit = 1 mm. The line underneath shows what was decided; override it if
  it is wrong.

### Build Report

**Density Report** works out, from the parts as they are now, what a printer
operator asks first of a build:

* **Volume**, the total of the parts' exact volumes (a closed mesh; the
  evaluated mesh, so modifiers count), and the **packed height**, the
  highest point above the floor of the volume.
* **3D Density**, volume divided by build area times the height the parts
  fill, from their lowest point to their highest (a part in the middle of
  the bucket is as dense as one on the floor; the packed height shows
  where the parts start when that is above the floor). A part
  that is only partly inside the volume is counted in full, and the density
  line carries a warning saying so; a part wholly outside is listed and left
  out.
* **Peak Layer** and **Layer Spread**: the volume is cut into 1 mm layers;
  the picture shows the density of every layer with the floor at the bottom,
  and the spread is how much that varies (over a 5 mm window; 0 is perfectly
  even).
* **The Layer Density picture**: one dot per layer, height in mm up the left
  edge and the layer number up the right, density in percent along the
  bottom, with the mean's value under its line. Dashed lines mark the
  density targets, **Max Density** and the 20 % of Compare Layouts' Fewest
  Buckets. Orange dots are dense layers: those over Max Density, or, when
  none is, those more than 1.5 standard deviations above the mean (the line
  under the legend says which, with the numbers). Gray dots are sparse
  layers, white rings the selected parts' layers. The arrow button opens it
  larger.
* **Flat Faces Close** and **Flat Faces by Walls**: large flat faces (from
  50 x 50 mm) of two parts facing each other less than 10 mm apart,
  and large flat faces parallel to a side wall. Both invite surface defects
  in MJF builds, so the packer avoids them where it can; the rows appear
  only when there are any.
* **Flat Faces Up**: large flat faces that face straight up, toward
  the top of the volume. They can come out cupped (sharp, raised edges and a
  slightly sunken middle: the "capillary" or "meniscus" defect). Faces
  facing down do not matter.
* Warnings for meshes that are not closed (their volume cannot be trusted)
  and for parts that are inside out.

It needs one of the two checks above to be on, because those are what read
the parts. It runs in a worker thread and keeps what it has learned: moving a
part sideways costs nothing, lifting or turning it costs one pass over its
mesh (about 0.2 s per million triangles on one core).

Without Blender, `python3 tools/pack_report.py bucket.3mf --printer 5600`
prints the same figures for a 3MF or STL file. Its output has no file or
part names unless `--names` is given.

### Arrange

Tools for placing parts by hand. Each acts on every selected part on its
own, changes only where the part is and how it is turned (never its mesh),
and can be undone.

* **Drop to Floor** (also **Ctrl+Down Arrow** in Object Mode): moves each
  part straight down until it rests on the floor of the build volume.
* **Minimize Box Volume**: turns the part so that its bounding box is as
  small as it can be, with the shortest side upright.
* **Minimize Height**: turns the part so that it is as low as it can be,
  lying on a face of its outer shape, and turns its footprint to the
  smallest rectangle.
* **Tilt Off Axis**: turns the part so that its large flat faces are at
  least 20 degrees away from every axis (so from the layers and from the
  walls), which avoids stair-stepping on them; the larger a face, the more
  it counts. The angle can be changed in the Adjust Last Operation panel. A
  part without large flat faces is left as it is.
* **Snap to Build Volume** (a switch): while it is on, parts snap to the
  edges and corners of the build volume with Blender's own snapping (hold
  Ctrl while moving). It adds a wireframe of the volume called "Build Volume
  (snap)" that cannot be selected, is not rendered and is not checked; it
  follows the volume when you change printer, and goes when you switch the
  snapping off. If you have ticked "Snap onto Selectable Only" in Blender's
  snapping options, untick it: the wireframe is not selectable. Leave it out
  when you export the scene as a whole.
* **Replace Part...** (also in Object > Link/Transfer Data): gives every
  copy of a part another mesh, each copy staying where it was, for example
  to swap parts you may not share for stand-ins you modelled. Choose the
  part (the active object) and, in the dialog, the object to replace it
  with; with two objects selected, the active one is the replacement, as
  with Link Object Data. **Copies** are linked duplicates and, with Same
  Shape, separate meshes of the same geometry however they are placed (a
  mirror image is another part). **Placement**: Same Coordinates when the
  replacement was modelled in the part's own coordinates, Fit to Part when
  it was not (centers of mass and principal axes lined up), As Placed when
  you have put it on the part yourself; Automatic picks the first or the
  second. Each copy keeps its name, collection, bucket and settings; the
  replacement object itself is left alone. The old meshes are no longer
  used, so Blender drops them when the file is saved. The build check then
  shows any new collision or clearance problem.


**Part tools** (Manual Packing, below the Orient buttons): **Turn 90°** (+/- X, Y, Z,
each selected part about its own middle); **Lay Out Beside Bucket** (the selected
parts, or every part outside the bucket, on a grid beside it, biggest first), and
**Lay Out Imported Parts** to do that after every import; **Hide Unselected** and
**Show All** (Blender's H and Alt+H, also in the right-click menu). Parts with more
triangles than Preferences > Performance allows (1 M per part, 10 M for the build)
are listed with a **Decimate** menu: to 500 k or 200 k triangles, or Planar (flat
areas only). It adds a Decimate modifier to every copy of the mesh, so you can
change, apply or remove it.

### Autopacking

![The Autopacking panel: Parts, Spacing, Rotation, Strategy, then Pack and the last result](../docs/images/packer-ui/after-results.png)

The panel (Bucket Packer tab) reads top to bottom in the order of the work:
**Parts** (what to pack: one row per mesh with its copies, how it may turn and how
many to pack; click a row to edit it below the list), **Spacing (mm)** (between
parts, preferred, to the walls: the same settings the build check uses),
**Rotation** (the rule for every part; a part's own rule wins), **Strategy**
(Priority, Part Quality, Max Density, Search Time), **After Packing**
(overflow into new buckets, centering), then the **Pack** buttons and a table
of the **Last Result**: parts packed, buckets, build height, density, time.
**Compare Layouts**, **Fix Issues Options** and **Advanced** are closed below.
The preset button in the panel's header saves and loads every packing
setting as a named preset (Blender's own presets, kept with your user
settings, so every file can use them).
Three starter presets come with the add-on: Print Quality First, Fewest
Buckets and Quick Check. Above the Pack button an estimate says how tall
the build will be at least (or how many buckets), from the parts' volume at
Max Density. **Lock Packed** locks every part inside the bucket, so the next
Pack places only the parts waiting beside it; **Unlock All** frees them. After a
pack, the part list's Qty shows packed / wanted in red for a part not all packed.

**Pack** arranges the selected parts (or all visible parts when nothing is
selected) in the build volume. Parts marked **Locked** stay where they are and
the others are packed around them. When only some parts are selected, every
other visible part already in the build volume stays where it is too, and the
selection is packed into the room that is left (parts parked beside the
volume do not count). It works in the background: you can go on
working, and the badge at the top of the viewport says how far it is.

1. **The first layout** fills the volume part by part, largest first, each
   one as low as it goes. You watch the parts fly in.
2. **Improving**: for as long as the **Search Time** allows, the packer looks for
   better layouts, and the parts move whenever it finds one. It packs the
   copies of each part on their own, one orientation at a time, to find the
   ways they pack best together (81 keycaps standing on edge fit in one layer
   where lying flat they need two), packs again with those, then takes parts
   out and puts them back differently. A part with many copies (20 or more)
   is also tried as a regular pattern, every copy turned alike and the same
   step from its neighbors, which is how curved parts nest: 150 chips in one
   standing layer, or in nested stacks when that one layer would be denser
   than **Max Density** allows. Patterns of pairs, every other copy turned
   over, are tried too: wedges, triangles, tees and knobs pack much closer
   that way. Parts that are different meshes but basically the same shape
   (50 chips that each differ a little, a set of knobs) are recognized as a
   family when they turn freely: they are turned alike and patterned
   together, spaced as the largest of them needs. When such parts are
   most of the build, the patterns come first and the build is ready
   sooner. Depending on **Part Quality**, large flat faces are kept apart from each other and off the side
   walls where that costs little height (they invite surface defects). It stops sooner when the build cannot
   get any lower.
3. **Even layers**: parts are lifted, straight up and never above the top of
   the build, where that evens out the density from layer to layer: a layer
   of 49 parts with one more on top becomes a staggered build. The heat of
   a build is then spread over its height instead of crowded into a few
   layers. **Keep Parts Low** (under Advanced) leaves every part as low as it
   goes instead, for a build you mean to fill up by hand afterwards.
4. **The exact gaps**: at the end every part moves back and left (and down,
   with Keep Parts Low) until it is exactly the **Gap** from its neighbors,
   measured on the meshes (the packer itself works on a grid of small cells,
   which leaves up to about two cells of extra room between parts).

**Stop** (or Esc) keeps the best layout found so far; during the first layout
it keeps what has been placed and puts the rest in a row beside the volume.
Ctrl+Z puts every part back where it was. Parts that cannot be placed go in a
row beside the volume, and the panel says why.

| Setting | What it does |
| --- | --- |
| **Priority** | *Big Parts First*: as much as fits, big parts first, so that when not everything fits what is left over is small parts (easier to fit into the next build; and a big part that fails is reprinted sooner); then as low as possible. *Most Parts*: as many parts as fit (small parts first when not all fit, so big ones may be left over). *Lowest Build*: as many parts, then the lowest build, whatever the layers look like. *Even Layers*: as many parts, then the most even density from layer to layer. |
| **Part Quality** | How much part quality counts against packing density. *0 %*: fit as much as possible as low as possible, whatever the faces look like and however uneven the layers (they are still evened out as far as Max Density needs). *50 %* (the default): large flat faces kept apart and off the side walls, even layers. *100 %*: all of that counts more, faces facing up are avoided too, and the height of the build counts little unless it is close to the top of the volume. At every setting the gaps and **Max Density** are kept, and when parts are left out or the build is within a few millimeters of the top the packer takes up to twice the time set, once: that is when a few millimeters decide whether the job fits. The rules are described in `docs/PRINT_QUALITY.md` in the repository. |
| **Search Time** | *Quick*: the first layout and a few seconds more, for a day's work that just has to go in. *Normal*: looks for better layouts for the **Minutes** given (0: the first layout only). *Thorough*: keeps looking, starting afresh now and then, until nothing better has turned up for **Give Up After** minutes, at most the **Time Limit** in hours: for a build you will print again and again. Every effort keeps the best layout found so far, so you can stop at any time. |
| **Rotation** (Every Part) | *Fixed*: parts keep their rotation. *About Z*: they turn about the vertical, in steps of **Turn Step**. *Free*: any of the 24 ways a part's main axes can line up with the volume's. *Tilt Range*: upright, leaning between two angles. A part's own rule (in Parts, or Object Properties > Bucket Packer) overrides this. |
| **Spacing**: Between Parts, Preferred, To Walls | The least distance kept between parts and from the side walls; Preferred is what Fix Issues with Relax raises gaps toward where there is room. |
| **Max Density** | The packer builds higher rather than exceed this 3D density: it packs as low as the parts go, then lifts them, evenly, until the build is high enough (with Keep Parts Low it lifts only the parts that go in last). If the parts nest so that none can rise on its own, the whole build is raised a little off the floor. |

The Parts list has one row per mesh among the parts to pack: name and
copies, **Turn** (gray: the bucket's rule), **Qty** (the copies, *at least*
a number, or *Fill*) and the star (**Must Fit First**). These apply to every
copy of that mesh (linked duplicates share one); the row picked in the list
is edited in the box below it. **Lock ... in Place** keeps the active part
where it is. Must Fit First (essential): when some parts are marked essential,
all of them are placed first and the others only where there is room left
(no number of other parts outweighs one essential part).

**Improve** (*Keep Trying* while parts wait beside the bucket) starts from where the parts are now instead of
from an empty volume: every part the exact check finds in a valid place stays
there (of two parts too close together, the higher one is placed again, as is
a part outside the volume), the others are placed, and then it looks for a
better layout for the time set. Use it to tighten a layout you arranged by
hand, or to give a packed build more time.

With several cores the packer uses several helper processes at once (up to
eight, leaving two cores free), so a minute on a laptop with many cores goes
much further than on two.

### Export

**Export 3MF** is a placeholder: writing the build to a 3MF file comes in a
later version. It already says what an export must not let through without
a word: parts outside the build volume, a build volume that is not being
checked, a check that is still running.

### Leaving objects out

Fixtures, a build-plate model or reference geometry are left out with the
**Ignore** switch of an object. It is in three places:

* **Collision Detection > Parts > Ignore Selected / Include Selected** in the
  sidebar, with **Include All** and a list of everything that is ignored,
  each with a button to take it back in,
* the right-click menu of the 3D viewport and of the Outliner,
* Object Properties > Visibility.

An ignored part is out of both checks. The verdict says "3 parts ignored" for
as long as there are any, in the sidebar and next to the badge.

With **Ignore Hidden Parts** ticked, the eye in the Outliner does the same job
for whatever you hide, a whole collection included.

To leave out one problem instead of a whole part, use the eye in its row of
the list of problems.

### What is checked

Each mesh object is checked as the viewport shows it, after its modifiers.
A Subdivision modifier is therefore checked at its viewport level, not its
render level: keep that at what you will export.

* A part with simple modifiers (Subdivision, Array, Mirror ...) is as cheap
  to move as a plain mesh.
* A modifier whose result depends on where the part is (Shrinkwrap, a Boolean
  with another object) changes the mesh on every step of a drag. The check
  follows, but a large part will lag. Apply such modifiers before nesting.
* Only real mesh data is read. The verdict and **Parts** tell you when the
  scene holds something that is left out: instances that geometry nodes do
  not realize (add a Realize Instances node), collection instances, and
  text, curve or metaball objects with faces (convert them to meshes). If
  such an object is not part of the build, ignore it and the warning goes.
* While a part is in Edit Mode it is checked with the shape it had when you
  entered; it updates when you leave Edit Mode.

### Large parts

Nothing needs switching on for these, but it helps to know what happens.

* A part of more than about 60 000 triangles is prepared in the background
  when it first appears (a quarter to half a second per million triangles and
  processor thread; several parts at a time). Where the part is, is known at
  once: whether it is inside the build volume, and that it is nowhere near
  most of the others, is said without waiting. Only the parts that are close
  to each other wait, and their meshes are prepared first. The verdict shows
  "Preparing Parts" with a count meanwhile, and Blender stays usable.
* Rotating or scaling a large part gives answers at once, from looser data,
  and the exact picture a moment after you let go.
* Switching both checks off does not throw the prepared parts away, and
  neither does hiding a part while Ignore Hidden Parts is ticked: switching
  on again, or showing the part again, does not prepare anything a second
  time. **Options > Performance > Recheck Everything** does throw it all away.
* **Preferences > Add-ons > Bucket Builder > Memory (GB)** limits what the
  checker keeps in memory. Left at 0 it uses a fifth of the installed memory.
  As a guide: 20 bytes per triangle for each different mesh, plus 55 bytes
  per triangle for each part that has neighbors. When the limit is reached
  the checker keeps working with what it has, more slowly, and says so under
  Performance. A single part too large for the limit is listed under Parts
  as not checked, and the verdict shows a warning instead of a plain tick.

### When it feels slow

**Options > Performance** shows how long a live update takes, how long the
overlay takes to draw, and the time from one redraw of the viewport to the
next while you move something, which is the frame rate you see. **Copy
Report** puts these and a description of the build (number of parts and
triangles, the graphics card, the settings) on the clipboard as a few lines of
text. Paste that into a message when you report something slow: it says where
the time goes. **Recheck Everything** throws all cached data away and starts
again.

## Privacy and security

Bucket Builder works on your computer and on your scene, and nothing else.

* **Nothing leaves the computer.** The add-on has no network code and its
  manifest asks for no network permission; the only permission it asks for is
  the clipboard, to copy the performance report when you press the button.
  (`tests/test_privacy.py` checks both.)
* **Copy Report** (Performance) puts counts and timings on the clipboard:
  versions, graphics card, number of parts and triangles, how long things
  took. It names no object, mesh, scene, file or folder
  (`tests/blender_privacy_test.py`).
* **What it keeps:** its settings and the list of ignored problems live in the
  scene, in your .blend file; the printer list is in Blender's preferences.
  It writes nothing else to disk apart from the two temporary items below.
* **The packer** (Pack, experimental) hands the meshes to a helper process,
  Blender's own Python, through a folder in your account's temporary folder
  (closed to other accounts where the system allows it). The folder holds
  geometry and numbers for numbered parts and no names. It is removed when packing ends or is
  stopped. If Blender is killed in the middle, it is removed the next time
  Blender starts or you pack again, once nothing has touched it for six hours.
  On a computer with several cores the helper starts a few more of its own,
  which get the same geometry through pipes, not files, and end with it.
  Measure Packer Speed writes a small text file there too; it uses built-in
  test shapes, never your parts.
* **Error messages** from the packer give the kind of failure, with the
  add-on's folder, the temporary folder and your home folder shortened to
  `<addon>`, `<temp>` and `~`, so that a message can be pasted into a bug
  report.
* **The command line** (`python -m pack report`, `python -m pack pack`) prints
  `bucket-01` and `part-001` instead of file and part names, and its errors
  say what kind of failure it was, not where. Add `--names` to see the names
  (and the full details of an unexpected failure).

## How it stays fast

* Each unique mesh is sorted once into a bounding-volume tree. Copies of a part
  share it, whether they are linked duplicates or separate identical meshes.
* Moving a part changes nothing in its tree: the translation is applied while
  querying. While a part is rotated or scaled, the boxes it had are turned as
  they are looked at; a moment after you stop they are fitted again, in
  pieces of a millisecond or two. Only an actual geometry change re-sorts a
  mesh, and that happens in the background.
* Results are kept per pair of neighboring parts. When a part changes, only
  its own pairs are looked at again; parts that are moved together keep the
  results among themselves.
* All pairs that need work are traversed together in vectorized NumPy passes;
  nothing loops over triangles in Python.
* While you drag, every step has a time budget. Whether parts collide is
  decided on every step, and the colliding parts are shaded at once. The
  curve, the hatching and the exact clearance are worked out for as many
  neighbors as fit in the budget and for all of them a moment after you
  stop. So a part dropped into the middle of a full build can still be
  dragged out smoothly.
* One case takes longer than a step: two finely meshed surfaces that lie
  almost exactly on each other, or flat on each other over a large area (a
  part and a copy of it moved by a fraction of a millimeter, a flange
  resting on a plate, two large faces at about the clearance). While you
  move them the pair may show as "too close" and the verdict says
  "Checking"; the answer follows a moment after you stop, or, for the
  largest of such areas, some seconds after. A copy that lies exactly on its
  original is reported as a collision at once.
* The first analysis of a large scene, and anything else that is not a live
  edit, runs in slices in the background. The verdict shows progress. While
  you edit or turn the view the slices are short, so Blender stays smooth;
  while you wait they are longer and follow each other directly, so the
  result comes sooner.
* With only the build volume monitored there is next to nothing to do: a
  part's place is known from its corner points, without its tree.

## Limits to know about

* "Inside another part" needs the outer part to be a closed surface; it is
  simply not reported for open shells.
* The amber near-contact region is drawn at a resolution of about a third of
  the clearance; the reported distance and the red/amber/green state are exact
  (see "~" above for the one exception).
* Parts above the size limit in the preferences (50 million triangles unless
  you change it) are skipped and listed under Parts.
* Two surfaces closer than about a micron (two millionths of the size of the
  build) count as touching.
* The colored icons of the box at the top of the sidebar keep their colors
  when you change the overlay's colors in Options > Display > Colors; the
  viewport and the tabs in the list of problems follow.
* A row of a Blender panel cannot be given a background color by an add-on,
  and its text can only be made red. That is why the list of problems carries
  its colors as tabs, and the box at the top as icons beside plain text.
