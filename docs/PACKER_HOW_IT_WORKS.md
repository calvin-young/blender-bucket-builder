# How the autopacker works

A plain-language tour for someone who packs by hand: the order things happen in, when a part gets
voxelized, what the triangle count costs, and where the time goes. Written 2026-12-04 to
answer the owner's questions of 2026-12-03. The full spec is [AUTOPACK.md](AUTOPACK.md).

## The short answer

A part is **not** voxelized again for each try. Every orientation of a part is voxelized once,
the first time it is needed, and that grid is kept and reused for every copy and every later run
in the same pack (it is cached per part and orientation). Placing a part then means sliding that
grid over the bucket's grid, and an FFT tests every position at once.

The order is part by part, as you guessed: while the first layout is built, part 11 goes in
with 10 parts already placed. For each part the packer tries each allowed orientation and keeps
the lowest spot it finds, then moves on to part 12. Your staged idea (unturned first, then turns
about Z, then free turns) mostly matches what the stages after the first layout do. Since
2026-12-04 the first layout itself is staged too (see "Your staged idea" below).

## The stages, in order

1. **Read the parts** (in Blender, on the main thread): each mesh is copied out of Blender and
   written to a job folder. The packer runs in its own process, so Blender stays usable.
2. **Box pass** (up to 200 copies): each part is turned into its smallest box (turns allowed by
   its rotation mode only), and the boxes are packed exactly. If every box fits, you get a
   complete layout within seconds and the badge says "All parts fit". The search then only
   tries to beat it.
3. **Stacks**: copies that nest (cups, trays) are tried as stacks.
4. **First layout (greedy)**: the parts go in one at a time, biggest first. For each one: every
   allowed orientation is voxelized (once, cached), an FFT finds every position where it fits,
   and the lowest position wins (deepest, then back, then left). Then the next part.
5. **Probes**: each kind of part alone in an empty bucket, one orientation at a time, to learn
   which orientations pack well together (81 keycaps standing in one layer instead of two flat).
   Then more turns near the best ones (free mode only: 15 degree steps about the vertical, and a
   standing chip turned in its own plane).
6. **Lattices**: parts with many copies are tried as regular patterns (a grid that leans, or pairs
   flipped 180 degrees that interlock).
7. **Best-of runs**: the greedy again, each part limited to its best 1, 2, 3 orientations from
   the probes, then once more with every orientation ("all turns").
8. **Improvement** (ruin and recreate) for the rest of the time: take out a group of parts (the
   top layer, a region, a few at random), put them back in another order, keep the result if it
   is better.
9. **Finish**: exact compaction (parts pushed down, back and left to the real gap, not the grid's),
   a final check of every gap on the real meshes, spreading parts within the packed height, and
   centering the build.

Steps 5 - 8 run side by side in up to eight processes on a machine with the cores for it.

## When a part is voxelized, and what is cached

| What | How often | Cached for |
| --- | --- | --- |
| Voxel grid (solid and the grid grown by the gap) | once per part and orientation | the whole pack, all copies |
| A large part's other quarter turns | made by turning the arrays of its first grid, not voxelized again | the whole pack |
| Surface cloud (meshes over 200 k triangles that turn) | once per part | every orientation of that part |
| Large flat faces (print-quality rules) | once per part; other orientations are turned from it | the whole pack |
| Volume and openness of a mesh | once per mesh (since 2026-12-04; it was three times per part) | the whole pack |

Nothing is cached between two packs yet: Pack again and every grid is made again. For the
builds measured here that is a few seconds at most (below), so it is not the first thing to fix.

## Does the triangle count matter?

For the FFT search, no: a part of 2 M triangles becomes as many cells as one of 20 k triangles
of the same size. Voxelizing is cheap too: dense parts are voxelized from a surface cloud made
once per part, about 0.04 s per orientation.

What did depend on the triangle count, until 2026-12-04, was everything around the search
that looked at every triangle or vertex again and again, before the first part was even placed:

* the print-quality check for large flat faces, run twice per part on every triangle (3 s per
  2 M triangles each time);
* the nesting-stack check, which sampled every triangle's corners again for each turn;
* the size of each orientation, measured on all vertices instead of the few thousand on the
  part's convex hull (which give exactly the same sizes);
* the volume of each mesh, worked out three times per part.

### Measured: 20 synthetic parts x 2 M triangles (40 M in all)

`python3 tools/bench_dense_pack.py --parts 20 --tris 2000000 --time 30` (bumpy blobs, rotation
about Z, Part Quality 50 % as in Blender, a time limit of 30 s; on the workstation, 8 processes):

| | before (main, 1.9.0) | after |
| --- | --- | --- |
| first layout shown | 256 s | 5.3 s |
| whole run (limit 30 s) | 327 s | 17 s |
| packed height | 46.3 mm | 46.3 mm (same layout) |

Where the 5 seconds go now: reading the meshes' volumes and sizes about 2 s, the flat-face
check about 1 s (in threads), the box pass 1.6 s. The final check of the gaps on the full meshes
takes 17 s for 40 M triangles and runs at the end.

With 10 such parts turning freely (24 orientations each) the whole run went from 70 s to 16 s,
same layout; most of the 54 s saved was measuring each orientation's size on all vertices.

The synthetic test buckets (`tools/bench_suite.py`, small meshes) pack to exactly the same
heights and densities as before.

### In Blender

`blender --background --python bl_place.py -- 20 2000000` (a scratch script, same 40 M triangle
build, build checks on):

* **Pack start**: reading the meshes took 8.3 s on Blender's main thread, now 0.5 s (the same
  fast reader the build check uses; identical arrays). Writing the 958 MB job file takes another
  1 - 1.4 s. That was the longest freeze we found.
* **Each part as it lands**: moving the object and Blender's scene update about 1 ms, the build
  check's work at most 18 ms. We found no per-part work on Blender's main thread that would freeze
  it. What we could not measure headless: the viewport redrawing 40 M triangles after each move,
  and the packer's processes taking the CPU cores (they run at lower priority). Before this
  change the packer also spent minutes in the checks above before the first part appeared, which
  may have felt like a hang.

## "Rotate about Z" and the Turn Step

Z means world Z, measured from the part as it sits now: the object's rotation counts, and
nothing needs to be applied. A step of 90 means 0, 90, 180 and 270 degrees from the current
orientation.

Until 2026-12-04 some stages ignored the step (issue #72): the box pass squared each part to its
smallest footprint in 1 degree steps, the turned probes added 15 degree steps, parts with large
flat faces got a 45 degree turn, and stacks used quarter turns whatever the step. All of them now
keep to multiples of the step.

## Your staged idea

What existed: the box pass already gives a complete layout within seconds when parts fit by
their boxes ("All parts fit", then the search improves it); the first greedy layout used every
turn about Z (12 at the default 30 degree step), and two orientations per box shape for free
parts; the turns came in the later stages.

What is new (2026-12-04): the first greedy layout is staged.

* A part turned about Z goes in **unturned** first. Its turns come in the later runs.
* Free parts of a few kinds go in each in its **flattest** orientation first (copies lying
  alike nest). A free part has no "unturned" orientation in the packer's set, so flattest is the
  closest thing. Many different one-off parts keep one orientation per box shape, which gave a
  better first layout for about the same time.

Measured on the synthetic buckets with the box pass on (one process, 30 s): first layout of
huge-and-tiny 18.7 -> 5.7 s, mix-a 20.7 -> 5.5 s, bureau-day 67 mm at 4.1 s -> 55.1 mm at 2.9 s;
every bucket ends at the same height and density as before. One change in quality: mix-a ends
with a denser peak layer (61 % against 55 %), at the same height.

What is not built: a separate "fixed only" pass that reports "all fit" before any turning, and
then a "Z only" pass before free turns. With the box pass first and the staged first layout,
most of that gain is already there; the rest would be in reporting it.

Ideas measured but not done:

* Caching voxel grids between packs (per mesh and orientation, on disk): saves at most a few
  seconds on these builds.
* Writing the job file in the background (1 - 1.4 s on Blender's main thread for 40 M
  triangles), or as single precision (half the size, exact for meshes read from Blender).
* The flat-face check on a simplified mesh: it is now under a second per 2 M triangles and
  threaded, so not worth the risk to the print-quality rules.
