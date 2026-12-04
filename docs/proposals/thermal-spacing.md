# Proposal: thermal-mass-aware spacing

Status: **proposal, nothing built** (2026-12-03). Issue: #69.

Calvin: "it should be aware of the thickness (thermal mass) of the faces that are near each other.
so two spheres should be further apart if they are solid, compared to two hollow spheres."

## 1. What exists today

Nothing thickness- or mass-based is built. Every pair of parts gets one clearance (PQ-01, Clearance
Between Parts), in the live check (`core/world.py`, `World.set_thresholds`: one `clear_thr`), the
packer (`pack/voxel.py`, `dilate_gap`: the candidate grown by one ball of radius `gap`) and the
referee. The two-clearance packing (`pack/soft.py`, Aim and At Least) varies the gap by *room*, not by
the parts. Related pieces that exist:

* The design does: `docs/AUTOPACK.md` §7 "halos" (a per-part radius, gap = r_i + r_j, adaptive from
  volume, wall thickness by distance transform, and flat area) and Calvin's calibration table in §13 (item 4)
  (solid sphere 3 mm, 2 mm shell 1 mm; solid cube 5 mm, shell 3 mm). Never built; Calvin's cost gate
  applies (no large hit on `tests/bench.py --quick` and the scale benchmarks).
* PQ-12 (large compact cross-sections, walls over about 15 mm want more than 10 mm of room, published
  [S2]) and PQ-05 (flat faces close) are rules on paper or built as soft goals, not in the gap.
* The density limit (PQ-03) and layer rules (PQ-04, PQ-15) treat heat per layer, not per pair.
* `voxel.dilate_ball` already calls SciPy's `distance_transform_edt` when SciPy is there; Blender's
  Python has no SciPy, so anything EDT-based needs a NumPy or `pack/native` (C) version.

## 2. The idea in one line

Each point of a part's surface gets a **local thermal mass** m (how much fused material lies just
behind it); each point gets a **halo** r(m) between a minimum and a maximum; two parts are close
enough when, wherever their surfaces face each other, the distance is at least r_a + r_b of the two
facing points. Two thin shells meet at small halos, two solid blocks at large ones, a thin wall facing
a thick one in between.

Using a sum of two per-point halos (not a function of the pair) is what keeps it cheap: each part's
halos are worked out once per mesh, independently of its neighbors, and both engines already think in
"grow one side, test overlap".

## 3. Measuring local thickness / thermal mass

Worked out once per mesh in the part's own frame (rotation-invariant), cached with the mesh's geometry
key like the mesh checks (`monitor.mesh_health`) and the packer's per-part caches.

| Measure | What it is | Cost | Notes |
| --- | --- | --- | --- |
| A. Inward ray depth | from surface samples, rays inward (a cone of 5 - 9 rays around the inward normal, median length: the "shape diameter") until they leave the solid | one BVH ray query per ray; the engine's `core/paint.py` already casts parity rays | Local wall thickness in mm. Exact on the mesh, independent of a grid. Noisy at edges and thin ribs (the cone helps). |
| B. Voxel local thickness | EDT of the part's solid voxels, then each solid voxel the diameter of the largest inscribed ball containing it (Hildebrand-Rueegsegger) | EDT O(n) cells; the max-ball step is the costly part | Standard in CT analysis. Needs EDT in C (no SciPy in Blender). Limited by the cell (1 mm: a 2 mm shell is 2 cells). |
| C. **Mass within a radius** (recommended) | at a surface point, the fused volume within R (say 10 mm), as a share of the ball: 0 for nothing, about 0.5 for a flat face on a solid block, under 0.2 for a 2 mm shell | one FFT convolution of the solid grid with a ball, per mesh, at a 1 - 2 mm cell | Closest to the physics (the heat stored near the face that reaches the powder between the parts); handles ribs, corners and inner cavities without special cases; one number with a clear unit (mm^3 or a share). |

Recommendation: **C for the halo**, with A kept as the explanation shown to the user ("wall 2.1 mm
thick here") and as a check in tests. C's radius R is itself a parameter Calvin should set (roughly how
far heat spreads in powder within a layer time, see section 7).

Sampling: m is stored per surface sample (a few thousand points spread by area, as Replace Part's
`pack/match.surface_points` does) or per triangle; the packer reads it per surface voxel (the largest
m of the samples in it), the live check per triangle.

## 4. The gap rule

    r(m)          = r_min + (r_max - r_min) * clamp((m - m_thin) / (m_thick - m_thin), 0, 1)
    required gap  = max(gap_min, r_a(m_a) + r_b(m_b))   at every pair of facing points
    clamped to      [Gap At Least, Gap Max]

* With every halo equal to gap / 2 it is exactly today's rule (a test pins that).
* `gap_min` stays the hard floor (the At Least clearance); `r_max` keeps PQ-12's "more than 10 mm" for
  walls over 15 mm reachable.
* Facing matters: two spheres touching at a point have little surface close to each other, two blocks
  face over their whole side. First version: the halo rule only (points). Second: weight by facing
  area (the near region the engine already paints, `PairResult.near_a/_b`), which is where PQ-05 (flat
  faces close) and this rule meet: a large facing area of two thick walls is the worst case.

Calvin's table as halos (to be fitted, not final): solid sphere 1.5 mm, 2 mm-shell sphere 0.5 mm; solid
cube 2.5 mm, shell cube 1.5 mm. The cube-sphere difference is the facing area (flat), not the mass, so
it belongs to the second step; the solid-shell difference (1 mm halo) is what the mass rule carries.

## 5. Where it shows

**Packer** (`pack/voxel.py`, `pack/bucket.py`, `pack/greedy.py`):

* Today: placed solids in the bucket grid, the candidate's kernel = its solid grown by the whole gap.
* Then: bin each part's surface voxels into K halo classes (K = 3 - 4); the kernel = union over classes
  of (class voxels grown by r_k), and the bucket holds the placed parts grown by *their* halos too.
  Growing both sides by halves adds up to one cell of slack per pair (the "ring twice" noted in
  AGENTS.md); acceptable, or keep the bucket solid and grow the candidate by r_cand + r_max_placed
  locally (exact but needs the neighbor's halos per cell: a second uint8 grid of halo classes).
* Lattices (`pack/pattern.py`), stacks and compaction use the same kernels, so they follow. Compaction
  and Jiggle (`pack/compact.py`, `pack/jiggle.py`) use the engine, below.

**Live check and referee** (`core/world.py`, `core/narrow.py`, `core/paint.py`):

* A per-triangle halo array per geometry key (like the sorted triangles). Pruning uses the pair's
  largest halos (r_max_a + r_max_b); triangle pairs within that are compared against r(t_a) + r(t_b).
  The proof passes (`narrow.solve`, `prove`, `scan`) take the per-pair bound the same way.
* Problems read "Too close for their walls: 2.1 mm, needs 3.4 mm (solid, 18 mm wall)"; the orange
  painting uses the per-triangle limit, so a thick region shows orange further out than a thin one.
* The Build Report could list "thick walls facing" pairs even when they pass.

**Panel:** one switch, "Spacing by Wall Thickness" (off by default at first), with Thin / Thick halos
and the radius under it; a part's own override (`bucket_builder_halo`) for odd cases.

## 6. Performance on the voxel grid

* Per mesh, once: mass within R by FFT on a 1 mm grid of the part's box. A 100 mm part is 10^6 cells:
  about 0.1 s in NumPy's FFT (single-threaded), more with a 0.5 mm cell. Rotation-invariant, so not per
  orientation. Cached by geometry key; the live check can do it in a worker thread like mesh health.
* Per orientation: K dilations instead of one. Shifted-copy dilation costs about (2r/h)^3 copies
  each, so classes of 0.5, 1.5, 3 mm cost less together than today's single 5 mm dilation; with EDT in
  C it is one EDT per class. Expected: +20 - 60 % on voxelizing, nothing on the FFT search (same grid
  sizes). To be measured against `tests/bench_pack_greedy.py` and `tools/bench_suite.py`.
* Live check: pruning at r_max_a + r_max_b finds more candidate triangle pairs than at a uniform gap
  when the halos spread widely; the search budgets (`LIVE_BOX`, `LIVE_TESTS`) bound a drag, the exact
  pass takes longer. Memory: one float16 per triangle per mesh.
* Calvin's cost gate (AUTOPACK §13): measure `tests/bench.py --quick` and the scale benchmarks before
  and after in one session.

## 7. What Calvin should supply

1. **Pairs from practice**, like the AUTOPACK §13 table but for more cases: a solid block facing a thin shell;
   two thick flat faces (the worst case); a thin rib beside a solid boss. The gap he would use for each.
2. **Thin and thick:** below what wall thickness is a face "thin" (no extra gap), above what "thick"
   (full extra gap)? Published hints: walls over about 15 mm want more than 10 mm [S2].
3. **The spread radius R** for "mass within R": how far behind a face does material still matter
   (5 mm? 10 mm?). If unknown, R = 10 mm and fit to item 1.
4. **Whether the rule is hard or soft:** a hard gap (never closer than the thickness-based value) or
   the Aim of the two-clearance packing (soft above At Least). Proposal: soft first, as the Aim.
5. **Real cases to check against** (local only): a bucket where solid parts fused or had powder
   sintered on while thin ones nearby were fine.

## 8. Staged plan

| Stage | What | Proves |
| --- | --- | --- |
| 0 | Measure only: per-mesh mass within R and ray thickness (`pack/thermal.py`, NumPy, tests on synthetic solid and shell spheres and cubes); a Build Report row "thickest facing walls" per pair | the numbers separate Calvin's cases; no change to any layout |
| 1 | Live check: per-triangle halos, "too close for their walls" problems, off by default | the rule on real buckets, by eye, before the packer depends on it |
| 2 | Packer: halo classes in kernels and the bucket grid, as the Aim of two-clearance packing | density gained with thin parts, lost with solid ones; benchmarks under the cost gate |
| 3 | Facing area weighting (with PQ-05), per-part overrides, an EDT in `pack/native` if voxelizing is the cost | the cube-sphere difference in Calvin's table |

Each stage keeps "every halo = gap / 2" giving today's results exactly.

## 9. Open questions

* Is the sum of two halos right, or does the gap grow faster when both walls are thick (heat from both
  sides)? A product term is possible but breaks the cheap one-sided growth.
* Inner cavities closed off (sealed voids are solid in the packer's voxels): a hollow part with
  trapped powder holds that powder's heat too. Probably treat as solid, as now.
* Thermal mass of whole neighborhoods (many thin parts close together) is the density rules' job, not
  this one.
