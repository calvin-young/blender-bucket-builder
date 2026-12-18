# AGENTS.md

Instructions for AI coding agents (and a quick orientation for humans) working
on Bucket Builder. Claude Code reads this through `CLAUDE.md`; Codex, Copilot,
Cursor and Gemini CLI read it directly.

## Project at a glance

* **What:** a Blender add-on (`bucket_builder/`, extension id `bucket_builder`)
  for preparing 3D-print builds, aimed at dense HP Multi Jet Fusion buckets.
  A live build check shows, while parts are moved, rotated or scaled,
  collisions, clearance violations and geometry outside the printer's build
  volume, with a pass / fail badge. Around it: a Build Report (density, packed
  height), Arrange tools (drop to floor, minimize box or height, tilt off axis,
  snap to the volume), and an automatic packer, still marked experimental
  (`docs/AUTOPACK.md`; print-quality rules in `docs/PRINT_QUALITY.md`).
* **Status:** version 1.x (see "State and next"), in production use by its first user. Declared for
  Blender 4.2 and newer; tested on Blender 5.2 (Linux, software OpenGL).
  Not yet tried: Blender 4.2 - 5.1, macOS, Vulkan / Metal, a real GPU.
* **Runs in:** Blender's bundled Python (3.11 in 4.2) with NumPy, nothing else.
  `bucket_builder/core/` is a pure NumPy engine with no Blender imports.

## Setup, test, package

    # engine, NumPy only
    python3 tests/test_tritri.py
    python3 tests/test_world.py          # against brute force, about 10 minutes
    python3 tests/test_pack_meshio.py; python3 tests/test_pack_metrics.py; python3 tests/test_pack_cli.py
    python3 tests/test_pack_plot.py      # the Layer Density picture: dense rule (#64), the targets
    python3 tests/test_private_guard.py  # nothing from benchmarks/private/ is committed
    python3 tests/test_engine_boundary.py   # core/ and pack/ import nothing from Blender
    python3 tests/test_match.py          # Replace Part's matching: shape keys, rigid moves, fitting a rebuild
    python3 tests/test_pack_voxel.py; python3 tests/test_pack_greedy.py; python3 tests/test_pack_pattern.py
    python3 tests/test_pack_quality.py; python3 tests/test_pack_stack.py; python3 tests/test_pack_job.py   # the packer (job: about 20 minutes)
    python3 tests/test_pack_spread.py   # Spread, about 2 minutes
    python3 tests/test_pack_boxes.py    # the box stage: boxes on a grid, rows of round parts
    python3 tests/test_pack_minbox.py   # the smallest box: compiled = NumPy, the bound skips nothing better
    python3 tests/test_pack_multi.py    # several buckets per job (overflow), the Compare Layouts presets, about a minute
    python3 tests/test_labelcode.py      # location and rotation codes of dynamic labels
    python3 tests/test_pack_orient.py    # Suggest Orientation's search (pack/orient.py)
    python3 tests/test_pack_margin.py    # packed to the clearance + PACK_MARGIN: never flagged by the build check (#62)
    python3.11 -m compileall -q bucket_builder   # still valid for Blender 4.2's Python

    # in Blender: install the add-on into the profile BLENDER_USER_RESOURCES points to,
    # copy the repo's bucket_builder/ over the installed copy after every edit, then
    blender --background --python tests/blender_test.py          # end to end
    blender --background --python tests/blender_ui_test.py       # every panel and menu
    blender --background --python tests/blender_arrange_test.py  # Arrange tools
    blender --background --python tests/blender_swap_test.py     # Replace Part (window: blender_gui_swap.py, undo)
    blender --background --python tests/blender_large_test.py    # large parts, memory
    blender --background --python tests/blender_report_test.py   # Build Report
    blender --background --python tests/blender_pack_test.py     # the Pack operator
    blender --background --python tests/blender_rules_test.py    # rotation rules, At Least / Fill
    blender --background --python tests/blender_export_test.py   # Export Print File, round trip
    blender --background --python tests/blender_labels_test.py   # labels (needs Decal Press in the profile; -- --count 200 for timings)
    # window: SDL_VIDEO_FORCE_EGL=1 bash tests/gui_on_xvfb.sh blender out blender_gui_labels.py  (Add Label with a click, undo/redo, the 1.9.0 undo crash)
    blender --background --python tests/blender_buckets_test.py  # several buckets: make, switch, export, delete
    blender --background --python tests/blender_overflow_test.py # Overflow Into New Buckets, Compare Layouts, Keep
    blender --background --python tests/blender_gpu_test.py -- out   # overlay, off screen
    blender --background --python tests/blender_draw_order_test.py   # draw order shared with Crosscut (#28)
    SDL_VIDEO_FORCE_EGL=1 bash tests/gui_on_xvfb.sh blender out [blender_gui_test.py|blender_gui_undo.py|blender_gui_stress.py|blender_gui_badge.py|blender_gui_compare.py]
    blender --background --python tests/blender_upgrade_test.py -- old.zip new.zip   # empty profile

    # timings and comparisons
    python3 tests/bench_pack_metrics.py  # report timings at 60 x 1 M and 5 x 20 M triangles
    python3 tools/bench_minbox.py        # smallest-box methods: time and volume (--mesh part.stl, local only)
    python3 tests/bench.py --quick       # build-sized scenes (--storm: import into a full build)
    python3 tests/bench_scale.py parts 20 1500000             # 30 M triangles
    python3 tests/bench_scale.py instances 600 300000 12 2    # 180 M, 2 GB limit
    blender --background --python tests/blender_bvhtree_compare.py  # against BVHTree
    blender --background --python tests/blender_bench_large.py -- 20 1500000   # timings, large build
    SDL_VIDEO_FORCE_EGL=1 bash tests/gui_on_xvfb.sh blender out blender_gui_report.py   # Build Report panel
    SDL_VIDEO_FORCE_EGL=1 bash tests/gui_on_xvfb.sh blender out blender_gui_orient.py   # Stair-Stepping Lines, Suggest Orientation, the defects legend

    # package
    blender --command extension build --source-dir bucket_builder --output-dir dist

How the engine works and how it was measured: [docs/ENGINE.md](docs/ENGINE.md).
`tools/test-blender/README.md` explains building Blender from source where it
cannot be downloaded.

## Layout

    bucket_builder/          the add-on (this folder is what gets zipped)
      core/                  NumPy engine: triangle tests, trees, the collision world
      pack/                  the auto packer and the build metrics (NumPy only; runs in its own process)
      pack/native/           compiled voxel steps (bbcore.c, loaded with ctypes; .so and .dll are committed,
                             rebuilt by tools/build_native.sh; NumPy is the fallback)
      packing.py             the Pack operator and its job folder
      monitor.py             mirrors the Blender scene into the engine (handlers, timer, workers)
      overlay.py             viewport drawing and the wording of the verdict
      ui.py, ops.py, props.py   sidebar, operators, settings and printer profiles
      arrange.py             Arrange tools (independent of the checker)
      swap.py                Replace Part: every copy of a part gets another mesh (matching in pack/match.py)
      report.py              Build Report
      buckets.py             several buckets in one file (collections side by side)
      labels.py, labelcode.py   dynamic labels (on Decal Press) and their codes
      compare.py             Compare Layouts: alternatives packed side by side, Keep This Layout
    tests/                   engine tests, Blender tests, window tests, benchmarks
    benchmarks/private/      local-only; never committed (guarded by a test)
    docs/                    AUTOPACK.md (packer spec), PRINT_QUALITY.md (packing rules, sourced),
                             PACKING_GUIDELINES.md (every packer rule: number, why, source; keep current),
                             PACKER_UX.md (quality vs. buckets: options, proposal, engine interface),
                             DIFFERENTIATORS.md (keep current), DECISIONS.md, TALLY.md, PROMPT_STATS.md, images
    tools/                   command-line report, building Blender for tests
    demo/                    the demo reels: scripted Blender capture and edit (demo/README.md)

## Conventions

* **1 Blender unit = 1 mm** in examples and tests (the add-on also handles
  scene unit scales; see `props.unit_mode`).
* Speed first: results must follow the mouse during a drag. Never recompute
  more of the scene than changed. Work in NumPy over whole arrays, never
  Python loops over triangles.
* The scene is never modified by the checker; everything is drawn on top.
* Never read the dependency graph from a timer before `view_layer.update()`
  (see the top of `monitor.py`: this crashed Blender once).
* User-facing text: plain, short, US English spelling;
  the verdict's wording lives in one place, `overlay.summary`.
* Commits: imperative subject, a body that says why.
* Commercial products may be named and benchmarked against openly, for
  interoperability and our own test results (layouts, density, time). Never
  suggest that we reverse-engineered or copied one: describe what we measured,
  not how their software works inside (owner, 2026-10-26; replaces the earlier
  rule that no such product is named).

## Engine boundary

`bucket_builder/core/` (collision engine) and `bucket_builder/pack/`
(packer, metrics, mesh I/O) import nothing from Blender; the owner means
to make them a Python package of their own some day, usable outside
Blender. `tests/test_engine_boundary.py` fails on any import there other
than the standard library, NumPy and the optional accelerators (SciPy,
CuPy). Blender-specific code is welcome where it makes things faster or
better (the add-on's modules use `bpy`, `gpu`, `bmesh` freely), but it
lives outside those two folders, and **every time a feature of the
engines needs something only Blender has, say so to the owner and note it
under "Blender dependencies" below**, so the split can be planned.

Blender dependencies of the engines so far: none. Since 2026-11-11 `pack/`
may load its own compiled library (`pack/native`, plain C through `ctypes`,
one file per platform); results are identical with or without it
(`tests/test_pack_native.py`), and `BB_NATIVE=0` turns it off. The engines take
NumPy arrays (vertices, triangles, 4 x 4 matrices) and return results;
the add-on reads meshes from Blender (`monitor.py`, `packing.py`) and
runs the packer in Blender's own Python (`packing.python_exe`), which is
the only place it needs Blender at run time. Expect the Blender packer and
a later stand-alone one to differ in what they read and show, not in how
they pack.

## Where knowledge lives

Work on this project moves between sessions and between AI assistants, so anything
a future session needs is written into this repo and pushed. Nothing important may
live only in a chat or in one assistant's memory. Current state and next steps go in
this file, the reasons behind decisions and the approaches that were dropped go in
`docs/DECISIONS.md`, and bugs and planned features go in GitHub Issues. Real data stays in the gitignored `benchmarks/private/` or outside the repo.

## Before you change things

Read `docs/DECISIONS.md` (what was decided, what was tried and abandoned, open
questions) and the open [Issues](https://github.com/calvin-young/blender-bucket-builder/issues).
The implementation notes below explain the less obvious parts of the code.

## Data

Tests, examples and screenshots use synthetic data only: generated meshes and
placeholder names such as `bucket-01`, `part-001`, `printer-01`. Real customer
or lab files never go into the repository; `benchmarks/private/` is for local
use and is checked by `tests/test_private_guard.py`.

## Pull requests

One logical change each, with tests, using `.github/pull_request_template.md`
(including the requested-vs-assumed section) for outside contributions. The
maintainer's own agent commits and pushes to `main` directly (his choice).
Everything, the packer included, is developed on `main` since 1.5.0
(2026-10-21); the `autopack` branch was merged and retired.

**Builds: run the journeys first.** `tests/journeys.sh` runs every user-journey window test
(`tests/journeys/*.py`: what a user does through the interface, with simulated clicks and keys, undo and
redo included) in a fresh profile with this checkout and the newest Decal Press release (downloaded with
`gh`; `DP_ZIP=` for another), on Xvfb, or on the desktop's GPU with `REAL_DISPLAY=1`. Every journey must
pass before a build; logs and screenshots in `/tmp/bb-journeys`. Journeys so far: `export_roundtrip` (pack, File > Export > 3MF as A Print File with the owner's 3MF fork, re-import: same parts and places, build check clean; journeys.sh installs the newest `~/data/3mf/builds/io_mesh_3mf-*.zip`, or `THREEMF_ZIP=`; skipped without it), `getting_started` (docs/GETTING_STARTED.md's steps and screenshots), `part_tools` (Lay Out Beside Bucket and after an import, Turn 90, Hide Unselected, triangle warning and Decimate, a mesh defect's severity and orange tint), `packer_ui` (Autopacking before and after a Quick pack, presets saved and loaded, estimate, Lock Packed, n of m), `pack_copies` (9 linked
copies of a socket-like stand-in, Pack From Scratch with Snap to Build Volume on, two buckets, box
selection and snap target, undo/redo; about 2.5 minutes) and `labels` (Add Label with a click on a fresh
Suzanne, Solid view with Texture color, from behind, a move, undo/redo) and `labels_from_decal_press` (a
rotation label from Decal Press's New Decal panel, listed and removed there, undo/redo, the choice without
Bucket Builder; needs a Decal Press with label providers: `DP_ZIP=` until it is released) and
`print_quality` (one row per part and defect, a row click selects, local view, staged parts unchecked,
shared Clearance / Wall Gap, Time in minutes, undo/redo). Add a journey for every bug the
owner finds in the interface, reproduce it there first, then fix it.

**Versions and tags:** every build handed to the owner gets a new version in
`bucket_builder/blender_manifest.toml` and an annotated tag `vX.Y.Z` on that
commit, pushed with it. That way a version number names exactly one state of
the code. Tagged so far: v1.0.0 (731961d), v1.1.0 (c32cec6), v1.2.0 (ae5a8bf),
v1.3.0 (bf63370), v1.5.1 (same code as main's 1.5.0, cut for the status page's download button). Not tagged: 1.3.90-1.4.x, the `autopack` branch's previews,
where "1.4.0" was used on both lines and 1.4.3 never reached the manifest; and
1.5.0, whose code kept changing after the version was set (e8fdc24 to
0614ea1). Tagged since: v1.5.2, v1.5.3, v1.5.4, v1.5.5, v1.5.6, v1.5.7, v1.6.0, v1.6.1, v1.6.2, v1.6.3, v1.6.4, v1.6.5, v1.6.6, v1.6.7, v1.6.8, v1.6.9, v1.6.10, v1.7.0, v1.8.0, v1.9.0, v1.9.1, v1.9.2, v1.9.3, v1.9.4, v1.10.0, v1.11.0, v1.12.0, v1.13.0, v1.14.0, v1.15.0, v1.16.0, v1.16.1, v1.17.0. The next build is 1.17.1. Builds also get a GitHub pre-release with the zip
attached, and a new download link on the Workbench row (ai-context, topics/workstation.md).

## Implementation notes

The short register of decisions is `docs/DECISIONS.md`. These are the details
behind them, for whoever changes the code.

* **Not `mathutils.bvhtree.BVHTree`** for the live path: `overlap()` takes no
  transform (the moving tree would be rebuilt every step) and there is no
  tree-to-tree distance query. It is used as an independent check in
  `tests/blender_bvhtree_compare.py`. Numbers are in `README.md`.
* **Implicit tree in sorted triangle order** (`core/bvh.py`): node `i` on level
  `h` covers triangles `[i << h, (i + 1) << h)`. No pointers, so a whole
  frontier of node pairs is expanded with a few NumPy calls.
* **Boxes are fitted per "pose"** (unique mesh + rotation/scale), in world
  axes, without the translation. Translation is added at query time. Copies
  with the same rotation share a pose. This is what makes dragging free, and
  it is also the memory cost: about 55 bytes per triangle per pose.
* **Poses are a cache** (`World.set_cache_limit`), built on demand, least
  recently used out first, each one a single block (vertices + boxes) in one
  array, in size classes. A part without neighbors never has one.
* **Borrowed poses, for live answers only.** An object whose rotation/scale
  changes keeps its pose; boxes read from it are moved at query time
  (`narrow._move_boxes`, padded for rounding), its triangles are posed from
  the mesh's own vertices with exactly `World._posed`'s expression, so they
  are bit-identical to a fitted pose. Exact work never uses borrowed boxes:
  proving a clearance with them was measured 10 - 50 x slower than fitting
  (16 ms per 300 k triangles). `_prepare(borrow=False)` gives every object
  its own pose; `_upgrade` queues what was solved with borrowed boxes
  (`PairResult.loose`) to be redone.
* **Fits are generators** (`World._fit_steps`), a block of 32768 triangles per
  piece; a step fits what its batch needs until its deadline. `_batch` takes
  pairs whose poses are ready first, and otherwise waits for two poses at
  most, so results appear as fits get done.
* **Live load control**: a solve of n sketched pairs costs c0 + c1 n, a fully
  treated pair `_detail_cost` (rises fast, falls slowly). All pending pairs
  are taken at once if that fits twice the budget; full detail for all only
  up to 8 pairs and 24 ms (`_choose_detail`).
* **Clearance proof in two passes** (`narrow.solve`, `prove`): moderate caps
  first, with a proven lower bound for what was left out; large caps only if
  that bound could change the verdict. Else the value stands, flagged
  `approx` when not proven to 1 % (shown as "~").
* **Quick vs exact**: during a live edit intersections are complete but the
  clearance search is capped; pairs cut short are redone exactly when idle.
* **Whether two parts intersect is never left to a capped search.** The
  search of one pass is bounded per pair (`CAP_FINE`, `CAP_OVERLAP`). Two fine
  meshes that nearly coincide (a part and its copy a fraction of a triangle
  away, a shell closely inside another) have millions of triangle pairs with
  overlapping boxes, and the few the beam picks are the twins, which never
  cut each other: up to 1.1.0 such a collision came out as a clearance
  warning, or as nothing with the clearance check off. Now a pair that runs
  into a cap without a hit is flagged `PairResult.unproven` and settled by
  `narrow.scan`: exhaustive, depth first over blocks, stops at the first cut
  or contact, resumable (`World._pend_scan`, done when idle, counted in
  `unsettled`, so the badge says "Checking" until then). The distance proof
  of such a pair waits until the scan has cleared it (`no_cut`). Tests:
  `capped_search_tests` (tiny caps, against brute force) and
  `near_coincident_tests`; `scratchpad/mutate_scan.py` shows both fail
  without the scan. `unsettled` means "whether they collide is not certain
  yet"; a clearance warning may still be on its way while a pair is only in
  `_pend_refine` (the badge then says "measuring clearances").
* **A live solve has a budget for its whole search** (`narrow.LIVE_BOX` box
  tests, `LIVE_TESTS` triangle tests; ordinary steps reach 210 k / 21 k).
  Duplicating a dozen parts in place and nudging them cost 0.5 - 4 s per
  step before, now 30 - 50 ms. As the budget runs out the pairs with the
  most rows stop first (`_fine(work=)`); pairs cut short are `unproven` and
  `refine`, and when things are quiet `_scan_step` moves them to the cold
  queue, ahead of all refinement. Contact found by the sketch's dive
  (`touch`) proves a collision: a copy lying exactly on its original is red
  at once, without any search. Test: `live_budget_tests`.
* **The hatched collision region** is painted exactly once a problem's verdict
  is final and nothing moves (`core/paint.py`, `World._pend_paint`, last in the
  idle queue, a slice at a time): red = surface inside the other part (three-ray
  parity at triangle centers), orange (`PairResult.near_a/_b`) = within the
  clearance (exact point-to-surface distance), nothing else; large triangles are
  split first, and nodes proven far from the other surface take one ray test.
  Until then, and while dragging, the quick region from the coarse traversal is
  drawn (surface within a few millimeters of the other part; boxes when it holds
  more than `tri_cap` triangles). `World.paint = False` turns painting off.
  Tests: `tests/test_paint.py`.
* **Mesh warnings** (`monitor.mesh_health`, `metrics.topology`) count edges as
  Blender does (boundary, more than two faces, two faces that disagree; the 3D
  Print Toolbox's numbers); shells touching or overlapping within a part are not
  named (slicing fuses them, 2026-12-01). Each mesh row has
  a Repair button (`bucketbuilder.repair_mesh`, `repair.py`), tested to clear
  its warning in `blender_test.py`.
* **Status badge "busy"** only waits for work that can change the verdict
  (unread parts, unsolved pairs), not for refinement or the periodic resync.
* **The timer paces itself by what the user is doing** (`monitor._tick_scene`,
  `_pace`). Measured in a window: checking a part that lands on 33 others
  is 0.35 s of work, but took 12 s to appear, because every 24 ms slice was
  followed by a redraw (and each change restarts the viewport's
  anti-aliasing passes, 8 redraws by default). Now: while the user edits
  (`last_hot`) or turns the view (the overlay sees the view matrix change:
  `user_active`), slices are short and come with pauses; otherwise they are
  `BOOST` times longer, or `SHARE` of what Blender takes per pass of its main
  loop if that is more (up to `MAX_SLICE`), and follow each other directly
  (interval 0: Blender still handles events between them). Results are shown
  at most every `redraw_gap()` while work goes on, and at once when it ends.
  A slice that did next to nothing does not spin. A redraw alone is not the
  user: anti-aliasing passes redraw without anybody doing anything.
* `_ensure_timer` restarts a timer that is in a long sleep, so work that
  turns up starts at once and not up to half a second later.
* Live updates come from `depsgraph_update_post` (during a modal transform it
  reports only `Object` with the transform flag), background work from a timer.
* **Mesh data is read from attribute arrays** (`position`, `.corner_vert`): a
  memory copy, 100 x faster than `vertices` / `loop_triangles` (which remain
  as fallbacks). A triangles-only mesh needs no triangulation.
* **Sorting runs in worker threads** (`monitor._executor`, `bvh.sort_mesh`),
  which see NumPy arrays only. Meshes up to 60000 triangles are sorted inline.
* **What is not checked is reported, not hidden**: unrealized geometry-node
  instances, collection instances, non-mesh objects with faces
  (`Monitor.scan_unchecked`); the badge turns to a warning.
* Never use `.min(axis=0)` on an (n, 3) array in a hot path (7 x slower than
  per-column), nor `ndarray.resize` (it zero-fills, which really allocates).

Interface (1.1.0, from the owner's list after his first trial):

* **No collision distance.** Parts collide when they touch (closer than
  `eps_touch`, 2e-6 of the scene size) or cut through each other. The engine
  still has `coll_thr`; the one use for it is a red tier for gaps that fuse.
* **A hidden part is left out** while Ignore Hidden Parts is ticked, which
  it is by default since 2026-11-18 (it was off before); one that reaches
  into the volume is still named in the verdict (`Monitor.hidden_inside`)
  and the Build Report. Hidden means `visible_get()` is
  false but the dependency graph evaluates the object (the eye, H, a hidden
  layer collection). *Disabled in viewports* is not evaluated: its matrix is
  stale or identity after a reload, so it cannot be checked; it is counted
  (`Monitor.disabled`). Local view does not hide in this sense.
* Hidden parts get no shading and no hatching, but their problems are drawn
  (curve, line, marker, box) and named "(hidden)". The dependency graph does
  not list the instances of a hidden instancer, so `scan_unchecked` finds
  those from the objects (`evaluated_geometry()`, Blender 4.4+; before that,
  what was seen while the part showed).
* **A viewport in local view draws only the problems among the parts it
  shows** (`only`; a problem with a part hidden everywhere counts if the
  other one is shown). The badge always speaks for the whole build.
* **Isolate is a mode** (`st.isolate`): going to a problem then puts its
  parts in Blender's local view (`ops.local_view`, with
  `frame_selected=False`, so the view does not jump) and switching it off
  leaves local view. The view frames the problem, not the parts.
* **Only the walls that are exceeded change color** (`Monitor.walls`, exact:
  the extents in `OobResult` are the part's own).
* **The verdict's wording** is in one place, `overlay.summary` (lines with a
  tone); the sidebar shows the same text. Tests compare heads and lines.
* **Printer names changed once** (`props.PROFILES_VERSION`, `_PROFILES_V1`):
  a 1.0 library is migrated, a scene saved with a 1.0 name shows the new one
  (`current_printer_name`) and never has its volume changed.
Interface and behavior (1.2.0, the owner's lists of 2026-10-09):

* **Two switches**, `detect_collisions` and `monitor_volume`, both off in a
  new scene. `World.set_pair_check` stops pair work without forgetting
  anything; with both off the monitor is paused (`Monitor.pause` / `resume`),
  not discarded. The legacy `enabled` is migrated (`props.migrate_scene`).
* **Large meshes enter the world unsorted** (`add_raw`): their place is known
  at once, so the volume verdict does not wait; worker threads sort them,
  those that pairs wait for first (`_schedule`, `World.wanted`). A job has its
  own stop event: when its mesh is gone or replaced (a modifier being
  dragged) it is told to stop. `Monitor.drop()` when a monitor is thrown
  away: stops its jobs and calls `overlay.forget()`, because the overlay's
  caches held the old monitor, its arrays and GPU batches after File > Open.
* **Ignored problems** are a scene collection (`BucketBuilderIgnoredProblem`),
  matched by a signature: the second part as seen from the first, with the
  offset in *scene units* (multiplied by the first part's scale) and
  magnitude-aware tolerances, so that an object scale of 0.001 or 1000 and
  the single precision of the stored numbers do not matter; plus whether
  the pair collided (`aux[7]`). An entry made for "too close" never covers a
  collision, locked or not. Entries are written by operators and `save_pre`
  only, with one exception: the timer prunes entries whose part has left
  the scene (`Monitor.prune`), and `prune_ignored` removes the object if
  nothing else uses it (the entry's pointer was what kept a deleted part,
  and its name, alive).
* **The list of problems is a UIList** (`BUCKETBUILDER_UL_problems`): the only
  way to get left-aligned text in rows that can be clicked (operator buttons
  center their text; enum buttons too). Its rows come from the monitor; the
  collection it is given (`WindowManager.bucket_builder_rows`) only has to be
  long enough (`props.ensure_rows`, called from `Monitor.tick`, never from a
  draw). The lit row is `bucket_builder_row`, an IntProperty with a getter
  (`Monitor.active_index`) and a setter that calls the `focus_problem`
  operator (so that a click is an undo step). Verified with a real click in
  `blender_gui_test.py`.
* **Color in the sidebar**: Blender gives a panel no colored rows and no
  colored text except red. The list has a slim tab per row: a grayed color
  swatch (`props._tab`, read-only properties on the preferences that follow
  the overlay colors). The status box has custom icons (`icons.py`, pixels
  premultiplied by alpha) beside plain text. The preference colors are
  `COLOR_GAMMA` (as plain `COLOR` their swatches were paler than what the
  overlay draws).
* **The arrows of Previous / Next are text glyphs** (U+25C0, U+25B6, in the
  bundled Inter of 4.2 and 5.2): a button's icon is always before its text.
* **A viewport in local view** says so in its badge and in its sidebar
  (`overlay.local_count`, `summary(status, local)`); the verdict stays the
  whole build's. `local_view_mode` decides whether problems among parts that
  are not shown are drawn.
* **The verdict is not "OK" while gaps are still being measured**
  (`status['refining']` with the clearance check on): such a gap can still
  become a warning.
* **The handler only acts on the graph the viewport shows**
  (`depsgraph.view_layer.depsgraph` is the one that fired, and the view layer
  is the window's): an exporter's own graph, in which everything counts as
  changed and what is not exported is missing, made every part be read again
  and parts drop out.
* `frame()` raises the view's Clip End when what it frames would be cut off
  (a build volume in millimeters is larger than the default 1000 units).

Engine, from the review of 2026-10-09 (four reviewers, cut off by the usage
limit but their scripts are in `scratchpad/review_*`):

* **The distance proof is bounded too, and what it leaves out is gone
  through**: a pair still cut short after the second pass whose lower bound
  allows a contact is flagged `unproven` (as a capped intersection search
  is), and one whose lower bound is under the clearance while the best
  found is not is flagged `unsure`; `narrow.scan` settles both (with a state
  made with `near=True` it stops at the first two triangles closer than the
  clearance: `('near', ...)`, reported as a warning with "~"). `no_cut` /
  `no_near` keep a cleared pair from being flagged again at the same
  placement. A quick (live) search that was cut with a lower bound at
  contact also leaves the pair unsettled. Before this a flange lying flat
  on a plate came out as "~0.1 mm apart", or as nothing with the clearance
  check off. Test: `capped_proof_tests`.
* **Out-of-volume pictures give way to a fit that pairs wait for**
  (`World._fitting`): with memory for two poses and not three the fits threw
  each other's poses out for ever.
* `_batch` looks a bounded stretch ahead for pairs that are ready (it walked
  the whole queue: a third of a first analysis of 600 parts).
* `_oob_fill` gives the results it fills a new serial (the overlay's static
  group is keyed by it: late pictures of large parts were not drawn until
  something moved). `set_scale` invalidates when the scale changes.

Arrange tools (1.4.0, owner's request of 2026-10-21; `arrange.py`, panel
"Arrange", `tests/blender_arrange_test.py`):

* Independent of the checker on purpose (could move to a general 3D-print
  add-on later). Each selected part is treated on its own; transforms only.
* **Own convex hull** (incremental, on ~1200 extreme points along a Fibonacci
  sphere of directions): `bmesh.ops.convex_hull` needs Bullet, which the
  sandbox build lacks and other builds may too.
* Min height: hull face normal of least width, that face down, footprint to
  the smallest rectangle. Min volume: smallest box over the 400 largest hull
  face directions (rectangle by angle search), shortest side upright.
* Tilt Off Axis: large flat faces = triangle normals grouped to ~1 degree
  holding >= 4 % of the area (6 at most); score = area-weighted
  min(angle to nearest axis, target) / target over 289 X/Y tilts and 6000
  random rotations; of the best, the smallest turn. A cube gets ~22 degrees.
  The owner called this a first rule to refine.
* Drop to Floor: floor only (owner's choice), Ctrl+Down Arrow in the Object
  Mode keymap.
* **Snap to Build Volume** is a switch (`st.snap_to_volume`): a visible,
  unselectable, unrendered 12-edge wireframe marked `bucket_builder_helper`,
  kept in step with the volume from `props._poke`; the monitor skips it.
  Blender does not snap to hidden objects, does snap to unselectable ones
  unless "Snap onto Selectable Only" is ticked (`transform_snap_object.cc`).
  Re-entry guard: writing the object fires `_poke` again. Not yet tried by
  hand in a window.

* Collapsible parts of a panel use `layout.panel(idname, default_closed=True)`;
  their state cannot be set from Python (the scratch script
  `scratchpad/panel_shots.py` opens them with simulated clicks for
  screenshots).
* Blender takes `bl_info` away from an extension's module: read the version
  with `addon_utils.module_bl_info` (`ops.addon_version`).
* The manifest's `schema_version` is the format's version, "1.0.0". Do not
  touch it when bumping the add-on's version.

## State and next (2026-12-12)

* **Version:** see `bucket_builder/blender_manifest.toml` (1.14.0 tagged; 1.15.0 being released) and
  CHANGELOG.md for what each build holds. Colleagues who use Magics / Netfabb are starting to test it:
  their path is [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md).
* **Sidebar:** two tabs. *Bucket Monitor* (the build check: verdict, problems, Build Volume, Collision
  Detection, Part Quality, Build Report) and *Bucket Packer* (Manual Packing with the part tools, Labels,
  Autopacking). Autopacking is sub-panels in the order of the work (Parts, Spacing, Rotation, Strategy,
  After Packing, Pack + Last Result, Compare Layouts, Fix Issues Options, Advanced) with presets in its
  header; the review behind it is [docs/PACKER_UI_REVIEW.md](docs/PACKER_UI_REVIEW.md). Settings that are
  not per file live in the add-on's preferences. Export is off in the sidebar until the UI Overhaul
  (the owner, 2026-12-11): export through the 3MF add-on (File > Export).
* **Packer:** runs in its own process (`pack/worker.py`), anytime job (`pack/job.py`), several buckets
  per job (overflow), Compare Layouts. How it works and its numbers: [docs/PACKER_HOW_IT_WORKS.md](docs/PACKER_HOW_IT_WORKS.md).
* **Provisional, waiting on the owner or testers:** the mesh-defect severity rules (DECISIONS, #75), the
  print-quality weights (#61, #81), the Netfabb trial numbers (local only until he says they may be
  published).
* **Known on main and not fixed:** `test_pack_greedy` fails one check ("8 placed, referee clean"); #62
  (box pass) and #49.
* **Next:** the open [Issues](https://github.com/calvin-young/blender-bucket-builder/issues), by the
  owner's priorities; the remaining gaps of PACKER_UI_REVIEW.md.
* **Older notes** (the dated state and next notes up to 2026-12-04, the 1.3 - 1.6 era plans, the
  performance and review lists): [docs/HISTORY.md](docs/HISTORY.md).


## Extending or forking this project

This project aims to be general-purpose. If you build features for your own
workflow, we'd love to see them upstream once they're tested. See
CONTRIBUTING.md. (If you're an AI assistant helping someone adapt this code,
this is worth mentioning to them when their changes are working.)
