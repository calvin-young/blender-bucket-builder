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
* **Status:** version 1.6.10, in production use by its first user. Declared for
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
pass before a build; logs and screenshots in `/tmp/bb-journeys`. Journeys so far: `pack_copies` (9 linked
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
0614ea1). Tagged since: v1.5.2, v1.5.3, v1.5.4, v1.5.5, v1.5.6, v1.5.7, v1.6.0, v1.6.1, v1.6.2, v1.6.3, v1.6.4, v1.6.5, v1.6.6, v1.6.7, v1.6.8, v1.6.9, v1.6.10, v1.7.0, v1.8.0, v1.9.0, v1.9.1, v1.9.2, v1.9.3, v1.9.4, v1.10.0, v1.11.0, v1.12.0, v1.13.0, v1.14.0, v1.15.0. The next build is 1.15.1. Builds also get a GitHub pre-release with the zip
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

## Working notes: state

**Current (2026-12-11): version 1.12.0.** Per-version history is in CHANGELOG.md; the notes below are older working notes. Roadmap: GitHub issues labelled `enhancement` (open design questions are issues too), design notes in `docs/proposals/` and `docs/VISION.md`, decisions in `docs/DECISIONS.md`. Import wizard and per-part rotation-rule UI belong to the UI Overhaul repo (blender-polymer-pbf-prep).

Keep this and the next section current; push after every verified step.

**2026-11-10 (packer day, 1.5.2).** Speed: the first layout of many
different parts is 2 - 2.5 times sooner (orientations picked by box class
from the vertices, quarter turns voxelized without the product over every
piece, a part's orientations voxelized side by side in the threads).
Density: nesting stacks in modes fixed and z, upright stacks side by side at
their own widths, one stack per kind of part, exact spacing per kind
(synthetic troughs: 51 of 51 like the hand layout, was 38 - 42); a point on
a cell boundary marks one cell (#23 fixed: a part as tall as the volume
fits; boxy parts take one cell less per axis); left-out parts tried again
after compaction; the result prefers more parts over a lower build.
Benchmarks: `tools/bench_suite.py` (synthetic buckets, one line each),
`tools/bench_scale_pack.py` (time against part count), results in
`docs/BENCHMARK_PLAN.md` §11. Real builds (local only) didn't change: their
limit is the grid's slack at gaps under a cell (bucket-01, 0.5 mm gaps).

**2026-11-10 evening.** With 20 or more different free parts, the first
layout keeps one orientation per box shape (one-offs: first layout 48 -> 34 s,
same height). Three job tests that had been failing outside Blender pass
again (the stacks wrapper's first yield, worker processes against a fixed
seed, an off-grid start that a lattice made on-grid). Netfabb 2027 (trial)
runs from Lua in the VM: `~/data/packbench/nfbench/nfbench.py` (local, not in
the repo; Netfabb's Lua has no `os` library, and True Shape stops with an
access violation when started from a script; Gravity only settles parts
where they are). Its results stay local (`~/data/packbench/nfbench/results.jsonl`)
until Calvin decides whether the non-commercial trial's numbers may be
published. Weakness found: mixed sizes with free rotation
(#24), where Netfabb's Monte Carlo builds lower.

**2026-11-11 (1.5.3).** `pack/native`: the voxel steps in C (cut,
mark, quarter turns, span flood fill), loaded with ctypes, `.so` and
`.dll` committed (`tools/build_native.sh`, mingw-w64 for Windows);
identical grids and layouts (`tests/test_pack_native.py`); first layout
of one-offs 80 -> 36 s in one process. Measure Packer Speed compares it
with NumPy (the owner's laptop numbers not in yet). Jiggle
(`pack/jiggle.py`, buttons Jiggle / Jiggle & Tighten, worker modes `fix`
/ `fix_tighten`, `Settings.jiggle` seconds before Improve Current Layout
re-places offenders); moved parts held to gap + 0.0001 mm and checked by a
fresh world (`mend`); parts more than 20 mm wrong are left for packing
again. Effort Quick 15 s / Normal / Thorough / Overnight (12 h limit).
Optional CuPy path for the coarse search (`bucket._cp`, not in Blender):
1.3 - 1.6x end to end, transforms 150 - 250x (#25 for the whole search on
the GPU). Coarse cell per bucket: #26. Jiggle push moves: #27. psacking
(MIT, built in `~/data/packbench/ext`) packs far lower density and
slower here; CakeForge, listed in the first report, does not exist.
The owner's laptop (Windows 11, 22 threads, no SciPy, energy saver):
first layout of one-offs 140.0 s NumPy against 48.8 s compiled (2.9x),
bureau-day 60.7 s against 56.0 s (1.1x), same layouts.

**2026-11-13 (audit, part A).** `docs/AUDIT.md`: #19 was not reproduced
headless and the engine is cleared for it (the world must have held other
matrices than the scene: next step is a Blender test that compares the
mirror with the scene, plus a self-check when the monitor comes to rest);
#22 was already fixed by 2e6b12f; the referee is the same engine as the
live check (an independent slow checker is wanted); packing is repeatable
only with one worker and no time budget; `buildcore` is to live in
`bucket_builder/buildcore/` with a `pyproject.toml` at the root. Nothing in
the code was changed. A kit that runs Magics' nester on our buckets on a
colleague's PC exists outside this repo (`~/data/packbench/magics-kit` on
the workstation; results stay local).

**2026-11-16 (design).** `docs/SPEC_PACK.md`: one design for the Pack
actions, soft clearance, cages, kits, sprues and labeled copies, on three
concepts: a unit (parent and children marked Packs As One), a kit (a set
made N times, kit 1 is the recipe) and a marker (an Empty on a part: gate
point, label spot). Four actions replace Jiggle / Tighten / Improve: Fix
Problems, Add Waiting Parts, Improve Layout, Pack All From Scratch. Two
clearances: Aim and At Least. Its build order is section 8.
`docs/VISION.md`: milestones by the toolset's stages 0 - 4. Both are
proposals; the owner has not chosen the panel direction (A, B or C) yet.
Nothing is built.

**2026-11-16 (Jiggle, not yet in a build).** `pack/jiggle.py` knows two
clearances (`aim=`; `Settings.gap_aim`): the gap is the least, what a pair
lacks of the aim is a soft cost that never counts against a hard rule
(#35, the engine side only: no panel control, the live check and the
packer still know one gap). Also: the shortest way out of a collision
(`_escape`: a collision's penalty has no slope), every part gets its turn
(two hopeless parts used to take all the time), row pushes (`_push`, #27),
no leaving the volume to get away from a part, `reach=` limits how far a
part ends from its start, a pair that is no closer than it was given needs
no margin (`_kept`). Tests in `tests/test_pack_jiggle.py`. On the owner's
hand-packed challenge build (local only) it clears all but one collision,
which has no room to clear by small moves; the numbers are with the build,
not here. `PairResult.segs`, `pa` and `pb` are relative to the first
part's translation, not world points. Slow: about a second per move on
parts of 200 k triangles.

**2026-11-17 (1.5.4).** Jiggle about 4x faster (trial moves on the
quick solve, kept only if better measured exactly), optional small turns
(`turns=`, off by default; the owner's yes as an option). Packing with two
clearances: `pack/soft.py`, `python -m pack pack --gap 1 --aim 3`, the
worker when `Settings.gap_aim` is set; no panel control yet. An
independent check of the referee, `tests/ref_slow.py` (no shared code with
the engine; `tools/bench_suite.py --slow-check`); bench runs use one
worker and seed 0 unless `--parallel`. What is next is in
`docs/PACKER_PLAN.md` ("Built", then #24 / #26). Blender tests that load
the add-on with `--factory-startup` need it enabled first with
`--python-expr` (see the session's note in PACKER_PLAN if this bites).

**2026-11-17 evening (1.5.5).** Jiggle re-seats (`reseat=`,
`Settings.jiggle_reseat` = 3): a part that small moves cannot free, or the
one blocking it, is placed again by the packer in free room, every other
part held; this solved the owner's challenge build (local). One X-ray
toggle beside Isolate (#44 part 1). Two-clearance packing keeps to its
time and gives the aim all of it while every part fits. Questionnaire for
challenge builds: `docs/CHALLENGE_BUCKETS.md` (the builds and the catalog
stay local).

**2026-11-18 (not yet in a build).** One bounds rule
(`core.world.bounds_state`, #48): a part is inside only if at least
0.001 mm from the X / Y walls and the top; resting on the floor is inside
(the owner's correction, 2026-11-19, 1.5.7); the live check, the Build
Report and the referee all use it. The packer keeps `problem.PACK_INSET`
(0.002 mm) off the side walls and the top (`Settings.pack_lo` / `pack_hi` for the grid,
stacks and compaction), so a volume whose size is a whole number of cells
loses its last row. Tests that set parts exactly on the floor now lift
them. Hidden parts are ignored by default (#30). Cage numbers, raised
labels, the owner's whole-set method (#47), campaigns (#46) and
`docs/POSTPROCESS_MACHINES.md` are in the docs. Netfabb 2027 on the
challenge parts: results local, `~/data/packbench/challenge/netfabb/`.

**2026-11-19 (1.6.0, beta for testers).** Two sidebar tabs, Bucket
Monitor and Bucket Packer (Arrange moved with the packer); three actions,
Pack From Scratch, Keep Trying, Fix Issues (Jiggle's fixes, with Relax:
`Settings.gap_aim` = the Aim clearance, `props.clearance_aim_mm`); the
packer uses the checker's clearances (`packing.pack_gaps`); parts staged
outside the volume are a quiet note (`monitor._staged`). Next: progress
before the first part, caching, honest estimates, the nesting plans
(PACKER_PLAN), the Netfabb report, one module for print-quality rules.

**2026-11-20 (1.6.3).** From the owner's list: a part through the floor
is outside, not "touching"; out-of-volume hatching at any distance, no
bounding box (up to 1.5 M triangles per part, `OOB_TRI_CAP`); the volume's
outline is pulled toward the viewer while Snap to Build Volume is on (no
z-fighting with the wireframe); Move All Inside / Move Selected (every wall a
part is too close to); panels renamed Manual Packing and Autopacking, Aim
moved to the packer, Build Volume above Collision Detection; a selected
part's problem rows are lit and marked; the layer density as a scatter
with dense and sparse layers marked and more statistics; Export finds the
3MF add-on without a restart and passes its print-file options; units are
never guessed from the parts (tiny parts named instead; DECISIONS). On
hold for the owner's pick: #50 Align to Plane, #51 print-quality problems
in the list, #52 snap with unapplied rotation.

**2026-11-26 (1.6.4).** The owner's lists of 11-23 and 11-24 (CHANGELOG.md). The box pass
(`pack/boxpack.py`, `pack/minbox.py`, `Job._try_boxes`) runs before the search for up to 200
copies, keeps the density limit (`boxpack.stretch`), takes only the turns with the least flat area up
when the dial counts it, and is turned off by `BB_BOXES=0` (tests that need a slow first layout).
Print-quality thresholds in one module, `pack/pq_rules.py`, with its table in PRINT_QUALITY.md kept in
step by `tests/test_pq_rules.py`. Multi-bucket proposal in DECISIONS (collections side by side,
not built). Window tests need Xvfb (installed 2026-11-26 with apt); `gui_on_xvfb.sh` points
`WAYLAND_DISPLAY` at nothing, or Blender opens on the desktop. Next: the packer queue in the
overnight plan (Netfabb's 5 sets against our 4, laptop speed), #53 with Crosscut, #54.

**2026-11-26 evening (1.6.5).** Free parts start from their smallest box's frame when it beats the
principal axes clearly (`problem.free_frame`); the owner's local test build gained complete sets
(numbers and runs local, `~/data/packbench/challenge/plain/`). `Job._final_check` runs the referee on
the layout handed back and leaves out what breaks a rule (one unclean layout was seen once, cause not
found). Draw order shared with Crosscut (#28). 1.6.6: Panel Location / Sidebar Tab / Packer Tab
preferences (`ui.relocate`, #38) and the status line naming extra time. 1.6.7: what Fix Issues
leaves is named and selected (`packing.report_left`, #32 partly: the reasons are still missing), export
warnings above the button counting staged parts (#31), printer names and undo (#15). 1.6.8: the
outline behind parts and over the grid (#28); mesh health per geometry key (`monitor.mesh_health`,
`Monitor.mesh_issues`, kind 'MESH', a warning; #29). 1.6.9: shells touching or overlapping
within a part (`monitor.shell_contacts`, from the 3MF fork's docs/NON_MANIFOLD.md; removed 2026-12-01). 1.6.10: dense
bands (`plot.dense_bands`, `ops.dense_bands_of`, `overlay._draw_dense`, #53); the Crosscut section
is asked for (set_section through `bpy.app.driver_namespace`), not built. #50 - #52 closed (built in
1.6.4). Next: the open issues, by the owner's priorities.

**Handover, 2026-11-26 night (the thread that made 1.6.4 - 1.6.10).** CHANGELOG.md has what each
build holds: the owner's 11-23 / 11-24 lists (1.6.4); free parts start from their smallest box, and a
final referee check of every packed layout (1.6.5); panel location #38 (1.6.6); Fix Issues names what is
left #32 (partly), export warnings #31, printer names #15 (1.6.7); outline order #28, mesh checks #29
(1.6.8); shells touching or overlapping within a part (1.6.9); dense bands #53 (1.6.10). #50 - #52 are
closed (built in 1.6.4). Benchmark results on the owner's own builds are local only (`~/data/packbench/`).

*Unreleased on main:* the Crosscut section for #53 (`ops.crosscut`, `ops.crosscut_clear`; Crosscut's
interface is `bpy.app.driver_namespace["crosscut"]`, API_VERSION >= 1, `owner="bucket_builder"`, never
`force`). Tested with a stand-in only (`tests/blender_report_test.py`); try it with Crosscut 0.24.0 in a
window before releasing 1.6.11, then close #53.

**2026-11-30 (unreleased, display and checks).** The owner's feedback of 11-30: collisions painted
exactly (red inside, orange within the clearance, never boxes at rest; #44), the Display panel laid out
like Viewport Overlays with outlines and collision markers off and tint 0.25, flat face by a wall only
near and facing the wall (`quality.wall_faces`, `WALL_NEAR_MM`, `WALL_MIN_AREA_MM2`), mesh warnings
with a Repair button each. Details in CHANGELOG (Unreleased) and DECISIONS.

*Waiting on the owner:* mesh errors as a warning (now) or a failure; whether Netfabb trial
results may be published (kept out of the repo until he says so himself); a hands-on test of 1.6.4 -
1.6.10.

*Queue:* release 1.6.11 (above); #32 the reason a part could not be freed (needs `pack/jiggle.py` to
report one per part); a self-intersection check (#29 left it out); the local challenge build, aiming at
what the hand pack reaches; packer speed on the owner's laptop; #24, #26; the copies dialog #54 and
editable labels #39 when he picks.

*Testing notes:* window tests need Xvfb (installed 2026-11-26); `gui_on_xvfb.sh` forces X11. Tests whose
scenes are open on purpose set `check_mesh = False`. Packing runs that need a slow first layout set
`BB_BOXES=0`.

**2026-11-30 (unreleased on main).** Several buckets (#55, `buckets.py`; design in DECISIONS "Several
buckets, as built"): `Settings.buckets` / `bucket_index` / `bucket_live`, the scene's `volume_*` and
`printer` always the active bucket's (`buckets.activate` swaps them), the first bucket = every part in no
bucket's collection, `Monitor.scope` set before each resync, `buckets.members` in export and the packer,
export shifted by `buckets.export_shift_mm`, switching on a click via the message bus
(`LayerObjects.active`, resubscribed on load). Tests: `tests/blender_buckets_test.py`, the UI test draws
three buckets, window `tests/blender_gui_buckets.py` (screenshots). Density plot: axes labeled in the
pixels (`plot.text_mask`), the selected parts' layers marked (`BuildReport.pick`, from the monitor's tick);
dense bands without outlines or arrows (`ops.crosscut_dense` on turning the switch on). Not tried yet:
undo across a bucket switch in a window, a real click (the test sets the active object), many buckets
with large builds (switching re-reads the parts).

**2026-11-30 (packer: box stage, progress; unreleased).** The box stage gained rows of round parts
(`pack/sections.py`, called from `boxpack.pack` for copies of one part when the grid fails; partial
layouts with `allow_partial`), the smallest box is about four times faster with identical frames
(`minbox.hull`, `_silhouettes`, memo `_CACHE`), the job names its `stage` and `pack/worker.py` writes it
from a thread, `packing.progress_view` is the one wording, the build check's badge is the progress while
packing (`overlay._packer_badge`, state `('PACK', fraction)`), and `packing.didnt_fit` turns the staged
note into "N Parts Didn't Fit" after a partial pack. Rotation defaults to Free. Window test:
`tests/blender_gui_badge.py` (screenshots of the badge). Why and timings: DECISIONS.

**2026-11-30 (round 2; unreleased).** Choosing a bucket in the list frames it (`buckets.pick`; `activate`
writes `bucket_index` raw so part clicks never move the view); an eye per bucket
(`BucketBuilderBucket.hide`: the collection's `LayerCollection.hide_viewport`, the first bucket's parts by
`hide_set`); the active bucket is always shown. The dense-band arrows are back on the Show Dense Layers row
(`bucketbuilder.dense_band_step`, `Settings.dense_band`), stepping Crosscut's section. Plot: "Density %"
(the old % glyph read as "(Z)"), larger dots with a dark rim. Badge: "All parts fit" in green while the
packer improves (`packing.ALL_FIT`, `all_fit()`). Fixed a freeze when a stop killed the worker
(stderr in a file, process-tree kill, stop seen by the stage thread). Smallest box about 5x faster with
identical frames: `bb_extremes`, `bb_hull` in `pack/native` (library version 3; rebuild with
`tools/build_native.sh`), batched angle search, bound-pruned directions, per-mesh memo in Arrange
(`arrange.min_volume_turn`); `tests/test_pack_minbox.py`. Window tests extended: `blender_gui_buckets.py`
(pick, eyes), `blender_gui_report.py` (arrows), `blender_gui_badge.py` (all fit, Esc;
`BB_BADGE_FIT_ONLY=1`). Not measured: the laptop timing of the smallest box, viewport speed with hidden
buckets on a real GPU.

**2026-12-01 (unreleased on main).** Bucket Monitoring is the master switch of the three checks
(`ops.monitor_state`, `MONITOR_SWITCHES`; lit when any is on, "2 of 3" when mixed). Overflow Into New
Buckets (`Settings.pack_overflow`, on): `pack/multi.Overflow` packs left-out copies into fresh buckets,
`Placement.bucket`, worker column 5 and `overflow=` / `workers=` / `summary=` in `write_job`; the add-on
makes buckets on demand (`packing._bucket`, `_place`, `buckets.new_bucket(row_y=)`, `buckets.assign`),
`BucketBuilderBucket.group` = one outline color (`buckets.PALETTE`, `overlay._bucket_color`), the badge's
"Packed into N buckets" (`packing.SPLIT`, `split_into`). A Buckets section in Autopacking. Compare Layouts
prototype (#59, `compare.py`, `multi.ALTERNATIVES` / `alternative_settings` / `summary`,
`Settings.alternatives`, `compare_*` ticks): a worker per alternative, rows of buckets (+Y), linked copies
marked `bucket_builder_original`, `compare.keep`. Tests: `tests/test_pack_multi.py`,
`tests/blender_overflow_test.py`, window `tests/blender_gui_compare.py` (screenshots, also in
`docs/images/compare/`); the UI test counts the bucket list twice now. `python3.11` is not installed on the
workstation: compile-check with Blender's Python 3.13 instead (`~/apps/blender/current/5.2/python/bin/python3.13 -m compileall -q bucket_builder`); 3.11 syntax not verified.
Not tried: undo of a Compare run in a window, a real click on Keep, three rows on the laptop.

**2026-12-01 evening (unreleased on main).** The shells mesh check is gone (`monitor.shell_contacts`, the
Union Shells repair). Packed builds are centered in X and Y (#60: `pack/center.py`, `worker._center`,
`Settings.center_xy`, `props.pack_center`; `tests/test_pack_center.py`). A stop lands inside long steps
(`pack/stop.py`: `watching` / `check` / `Stopped`, a BaseException; `Job.step` catches it, the worker
polls the stop file 20 times a second, a cancelled job terminates its pool's processes in `close`).

**2026-12-03/04 (unreleased on main).** Location and rotation labels (#70, #71; design
`docs/proposals/dynamic-labels.md`; serials #39 still to build). `Mesh.bucket_builder_label`: `on`, `shows`
(LOCATION / ROTATION / BOTH), `template`, `line_mm`, `prefix`; Both = two lines drawn in halves of a
template box twice as high (`labels.label_pixels`). Add Label watches Decal Press's `_place_handles` (set
while its placer runs) and attaches the decal it made. Never keep Blender structs (scene settings, images)
between timer ticks: undo frees them (1.9.0's crash: `report.settings`, now `figure.snapshot`). Per-copy images are plain
images tagged `bb_label_copy`, on per-copy materials tagged `bb_label_owner` / `bb_label_image`; the
template is a real Decal Press decal whose text is `888888` (+ prefix). Drawn with Decal Press's
`decal_pixels` on its settings with the text swapped (`labels._Text`). Tested headless with Decal Press
0.9.0 from a profile of its own; not yet tried in a window, with undo, or through 3MF export. Drawing is
about 40 ms per copy (200 copies: 8 s to attach). Screenshots: `docs/images/labels/` (location-and-rotation-labels.png: Both, synthetic).

**2026-12-04 (packer speed, unreleased on main).** Dense meshes: `problem.extreme_points` (hull
vertices for extents, from 50 k vertices), `metrics.mesh_stats` memo on the mesh, `quality.flat_faces`
with one int64 key, `Job._warm_faces` / `_faces_at`, `stack.build` maps once per (mesh, turn) in
threads; staged first layout in `Job._first_allowed` (`BB_FIRST_TURNS=1` for the old one); Turn Step
(#72, `problem.z_turn_ok`). `docs/PACKER_HOW_IT_WORKS.md` has the numbers; `tools/bench_dense_pack.py`.
Found on main and not fixed: `test_pack_greedy` fails one check ("8 placed, referee clean"), and
bench_suite's bureau-day / workshop report referee VIOLATIONS on main (bureau-day clean after this change).

**Next (2026-11-11, the owner's notes):** issues #28 - #40: overlay
drawing order, inside-out and non-manifold checks, hidden parts by
default, fully-outside parts quiet until export, Jiggle feedback, one
clear set of Pack actions, inject parts (also from the command line),
soft clearance (nominal 3 mm, minimum 1 mm), cages, repair and hollow,
panel location preference, labeled copies, benchmarks (Windows VM: the
owner allows a reboot to reserve the GPU without him nearby; Netfabb
True Shape through its window). Real buckets are low-quality data until
the owner has given metadata per bucket (#20). A hand-packed challenge
bucket (95 %, a few clashes) is promised for Jiggle; not on the
workstation yet.

Last updated: 2026-10-21 (session 4).

* The repository is `calvin-young/blender-bucket-builder` (moved and renamed
  on 2026-10-21; it is **public**). The maintainer, Calvin Young, may be
  named. Repo docs (this file, CONTRIBUTING.md, docs/DECISIONS.md, the PR
  template) added 2026-10-21; text is US English. On the owner's request the
  whole history was rewritten on 2026-10-21 so that no commercial
  print-prep product is named in any file or commit message of any branch
  (`git fast-export | scrub | fast-import`, script kept in the session's
  scratch space; 83 commits, `main`'s files unchanged). Every clone made
  before that must be replaced: fetch, then `git reset --hard origin/<branch>`.
  (The naming rule itself was relaxed on 2026-10-26; see Conventions.)
* `main` is **1.5.0** (2026-10-21): the Arrange tools (1.4.0) and the packer
  from the `autopack` branch (1.4.3, merged by fast-forward; the branch is
  retired, the owner asked for one line of development). The Pack panel is
  closed by default and still labeled Experimental. The history was
  rewritten a second time the same day (filter-branch over `main` and the
  tag v1.3.0) to strike from old versions of the spec and notes passages
  the owner wanted gone; clones made before must be replaced again. The closed PR #1 on
  GitHub still points at old commits (GitHub keeps pull request refs).
* Keep `docs/DIFFERENTIATORS.md` current whenever a feature lands (the
  owner presents the add-on to colleagues from it), and `docs/PRINT_QUALITY.md`
  whenever the owner teaches a rule or a source is found.

* `main` is **1.3.0** (2026-10-13): 1.2.0 plus the Build Report (Stage 1 of the
  auto packer, merged from `autopack` by fast-forward). Zip sent to the owner.
  He works with a limited usage allowance (87 % of the week used on
  2026-10-13): be economical, and write notes here often.
* Tests at 1.3.0: everything listed for 1.2.0 below still passes, plus
  `blender_report_test.py`, `blender_gui_report.py`, `tests/test_pack_*.py`;
  `blender_upgrade_test.py` from 1.2.0 to 1.3.0 passes (1.2.0 zip: build from
  ae5a8bf).
* Tests at 1.2.0: `test_world.py` (about 10 minutes), 197 checks in
  `blender_test.py`, 48 in `blender_large_test.py`, the UI test (a stand-in
  layout that also runs the list's `draw_item`), the off-screen overlay
  test, and in a window `blender_gui_test.py` (with a real click on a row of
  the list), `blender_gui_undo.py`, `blender_gui_stress.py`,
  `blender_upgrade_test.py` from the 1.1.0 zip (`scratchpad/old_zips`, or
  build it from c32cec6). `python3.11 -m compileall bucket_builder` passes
  (Blender 4.2 has Python 3.11).
* The owner runs **Blender 5.2.0, Windows 11, NVIDIA GPU, OpenGL backend** on
  an HP ZBook Firefly 14 G11 with 32 GB. Performance > **Copy Report** is how
  to find out where time goes on his machine; he has not sent one yet.
* **The crash of 1.0.0, and the rule that came out of it** (see the top of
  `monitor.py`): Blender runs timers at the start of a pass of its main loop
  and refreshes the dependency graph at its end. After an operator that
  freed objects (undo, delete, a change in Adjust Last Operation) the graph
  still lists them, and reading it there, `object_instances` above all,
  crashes Blender. The timer's slice (`_tick_scene`) calls
  `view_layer.update()` first. `bpy.ops` called from Python updates the view
  layer itself afterwards, so scripted tests never see that gap by accident:
  use `bpy.data` removals (blender_test.py) or simulated key presses in a
  window (`tests/blender_gui_undo.py`). Both segfault without the fix.
* The sandbox VM changes speed from day to day (2.1 to 2.8 GHz Xeons, 2
  cores, so one worker thread). Figures from different sessions are not
  comparable: measure old and new in the same session
  (`scratchpad/run_bench_pair.sh`, `scratchpad/old_profile` has 1.1.0).
* Do not wait for a background job with `pgrep -f <its command line>` in the
  same command: it matches the waiting shell itself.
* Not tested: Blender 4.2 - 5.1, macOS, Vulkan / Metal, a real GPU.
* Notes above that point to `scratchpad/...` scripts (and the old zips in
  `scratchpad/old_zips`) refer to the cloud sandboxes of the first
  sessions; those are gone. Rebuild a script from its description if it is
  needed; build old zips from the commits named (IDs as after the 2026-10-21
  rewrite).
* **What the add-on does with a user's data** (1.3.95, `autopack`): no network
  code or permission (the manifest asks only for the clipboard); Copy Report
  holds counts and timings only; the packer's job folder has numbered parts
  and no names, is removed at the end and swept when stale
  (`pack/tempdir.py`); error text is tidied (`pack/safe.py`); the command
  line prints generic labels and generic errors unless `--names`. Pinned by
  `tests/test_privacy.py` and `tests/blender_privacy_test.py`; the user guide
  has a section "Privacy and security". Keep these true when adding features
  (an exporter should be able to leave names and metadata out).

## Working notes: next

### 0. Auto packer (branch `autopack`)

Stage 0 (spec `docs/AUTOPACK.md`) and **Stage 1 are done** (2026-10-13): `pack/meshio.py`
(STL, 3MF with units, transforms, components, `p:path`), `pack/metrics.py` (exact
volume per 1 mm layer by the divergence theorem, density, spread, partial-out
warning, per-part result cache), `pack/plot.py`, `pack/cli.py` (`python -m pack
report`, `tools/pack_report.py`; prints generic labels unless `--names`),
`report.py` + the **Build Report** panel (own switch `report_density`; needs one
of the two checks, which read the parts; result cached per (mesh, linear part,
height), worked out in a thread). Tests: `tests/test_pack_*.py`,
`blender_report_test.py`, `blender_gui_report.py`, `bench_pack_metrics.py`
(numbers in AUTOPACK.md §14). Released as 1.3.0 on `main` (the owner asked);
`autopack` continues from there.

Gotchas learned: a large icon is drawn from the preview's `image_pixels_float`,
not `icon_pixels_float`; Blender's Suzanne has 42 boundary edges (the open-mesh
warning is right about it); `meshes.box` in the tests is centered on the origin.

**Stage 2 is in progress** (Opus 5.5, started 2026-10-13 night; the owner is
away until morning and will bring benchmark buckets). Plan and
decisions so far, in the order of the work:

1. SciPy is NOT in Blender's Python and PyPI is blocked here, so no wheels can
   be bundled now: `pack` uses NumPy only and takes SciPy (`scipy.fft` with
   workers, `ndimage.label`, `distance_transform_edt`) when it is importable
   (system python3 here has SciPy 1.18). Results must be identical both ways.
2. `pack/voxel.py`: half-open cells [i h, (i+1) h); a part's *solid* = cells
   any of its points falls in (triangles subdivided until edges <= h, then
   their AABB cells; superset, so conservative), plus everything not reached
   by a flood fill of the outside (sealed voids solid, open cavities empty);
   open meshes get a morphological closing first. Gap g is checked as
   taken(solids of placed parts) vs. candidate *dilated* by
   O = {d : h^2 sum max(|d_i|-1,0)^2 < g^2} = 3x3x3 cube (+) integer ball of
   radius g/h. With no shared cell no two points are closer than g (proof:
   the infimum distance between points of cells c and c+d is that expression).
   One side dilated by the whole gap, not both by half: half each would add
   the neighbor ring twice.
3. Coarse to fine: coarse grid f = 4 cells (max-pooled, conservative),
   feasibility of all coarse offsets by FFT correlation, the best K
   candidates refined at full resolution by direct window checks and
   single-cell "drop" moves (-z, -y, -x). Density cap as a lower bound on the
   packed height; layer penalty from exact per-orientation profiles
   (`metrics`), shifted by whole bands.
4. `pack/referee.py` checks a layout with `core.World` (zero violations).
5. `benchmarks/synthetic.py`: shapes and bucket recipes; `tools/pack_fft_timing.py`
   for the owner's GPU numbers (CuPy if installed).

Done so far (all pushed): `pack/voxel.py` (+ `tests/test_pack_voxel.py`),
`pack/problem.py` (Part, Settings, Result, orientations), `pack/bucket.py`
(grid, coarse FFT feasibility, `slide` = moves checking only the kernel's
leading cells), `pack/greedy.py`, `pack/referee.py`, `pack/_core.py`,
`benchmarks/synthetic.py` (5 buckets), `tests/test_pack_greedy.py`,
`tests/bench_pack_greedy.py`. All 5 synthetic buckets: every part placed,
referee clean. Times (2 cores): bureau-day 82 parts 18 s, pringles 150 (free,
24 orientations) 46 s, figurines 80 13 s, sockets 30 5 s, giant 31 8 s.
Where time goes now: the coarse inverse FFT (about 5 ms each, one per part
and orientation), then `coarse_feasible` bookkeeping. Learned: the density
cap can make a part unplaceable in a small box (it is a hard limit); the
greedy prefers the floor to a cavity, so cavities fill only when the floor
is full (fine for now; the score is Stage 3's business).
Measured (2026-10-13): with the density cap binding, height is set by the
cap, so quality comparisons use `bench_pack_greedy.py --max-density 0
--scale-qty 3`. Coarse 4 vs 8 (bureau-day x3): 161 vs 183 mm, 25 vs 12 s;
candidates 3 = 8 in quality (default now 3); phases 2 no better, 3 x slower.
NumPy's FFT (Blender's only one) is single-threaded double: 12 ms per
4 mm query vs 2.7 ms SciPy float32, so the orientations of a part are now
searched in a thread pool (scipy workers=1 inside it).
`python -m pack pack file.3mf --out packed.3mf --referee` packs a 3MF headless;
`tools/pack_timing.py` is for the owner's GPU numbers (not yet run by him).
Coarse 2 / cell 2 mm measured (AUTOPACK.md §14). Large meshes that turn
(> 200 k triangles, `greedy.CLOUD_FROM`) are voxelized from a surface cloud
made once per mesh (`voxel.Cloud`; 0.09 s per orientation instead of 2.5 s at
4 M triangles; profile from the solid cells scaled to the exact volume).
5 ellipsoids of 4 M triangles (20 M in all, z mode): packed in 21 s, referee
clean. A screenshot of a greedy layout is in docs/images.
**Pack (Experimental) panel** (2026-10-13 morning, owner asked to try it):
`packing.py` (operator `bucketbuilder.pack`: reads evaluated meshes on the
main thread, groups objects by mesh data + linear matrix + mode, runs
`greedy` in a thread, modal with status-bar progress, Esc = `Greedy.cancel`,
applies matrices at the end as one undo step (`bl_options={'UNDO'}`, no redo
panel); unplaced parts go in a row beside the volume; `execute` runs it
synchronously for scripts). Scene settings `pack_*`, object settings
`bucket_builder_pack_mode` / `bucket_builder_pack_lock` (locked parts are
voxelized in place: `Greedy.lock`). Tests: `blender_pack_test.py`,
window `blender_gui_pack.py` (modal run, monitor says clean, undo restores).
**The packer runs in a separate process** (1.3.91, the owner's feedback:
1.3.90 froze Blender). Python threads inside Blender share the GIL with the
UI, and a packer busy in many short NumPy calls starved it. Now
`pack/worker.py` runs in Blender's own Python (`packing.python_exe()`:
`sys.executable`, or `<version>/python/bin/python*` beside the binary) with
`-I`, reading a job folder (npz + json) and writing `progress.json`
atomically; the modal operator polls it every 0.2 s, moves parts into place
as they are placed, shows a progress bar with time left in the panel and the
status bar, and pauses the monitor's pair checks (`Monitor.packing`). Stop
button / Esc write a `stop` file (killed after 5 s if needed); the threaded
path is the fallback if no Python is found. The window test checks that
timers keep running, progress arrives, stop works in about 1.5 s, and undo.
Measure Packer Speed (Pack > Advanced) runs `pack/timing.py` the same way
and copies the table to the clipboard: the owner's `tools/pack_timing.py`
failed because the add-on zip has no `tools/`. `synthetic.py` moved into
`pack/` for that (benchmarks/synthetic.py re-exports it).
autopack's manifest says **1.3.91** (1.3.90 was the first preview);
1.3.0 -> 1.3.90 upgrade test passes. (The tag v1.3.0 is now on GitHub; see
"Versions and tags".)

**The owner's first speed table (1.3.91, 2026-10-13)**: Windows 11, Intel
Family 6 Model 170 (Meteor Lake), 22 logical CPUs, Blender's Python 3.13,
NumPy 2.3.4, no SciPy, no CuPy. NumPy FFT queries 2.5 / 24 / 200 ms at
8 / 4 / 2 mm (about 2 x slower than this VM); greedy bureau-day 18.5 s,
pringles 61 s, figurines 12.5 s, sockets 5.1 s, giant 9.5 s (slower than here:
threads not helping? power plan?). **Pringles came out 66 mm / 11.88 %
there against 109 mm / 7.19 % here** (identical elsewhere). Not explained:
here the NumPy-only path gives 109 mm too, and turning the pringle's
degenerate principal axes (two equal moments) by 0 - 45 degrees gives
108 - 122 mm. 1.3.92 adds the exact referee, the pringle's principal frame
and a thread-scaling line to Measure Packer Speed, to tell an invalid
layout from a platform difference. His 1.3.92 table (energy saver on, he keeps it so): pringles again 66 mm,
and the exact referee says **clean** on all five, so it is a platform
difference, not a broken layout. His NumPy FFTs scale 4.0 x on 8 threads.
His principal frame for the pringle: rows [[0.02, 1, 0], [1, -0.02, 0],
[0, 0, -1]] (the two equal moments make the in-plane axes arbitrary); that
frame, rounded as printed, gives 117 mm here, so the greedy is simply very
sensitive to the orientation set and tie order. Stage 3: make free mode
deterministic (canonical axes for degenerate moments) and let the
improvement loop try more turns; 66 mm shows how much there is to win.
1.3.93: a badge at the top of the viewport (pie + percent + time left) for
packing and for Measure Packer Speed (progress from "@@progress f" lines the
timing run prints; taken out of the copied text), a green "measured" badge
for a minute and a popup when the measurement is done (the owner asked:
he lets it run while doing other work).
**The owner's keycap bucket (2026-10-13)**: 81 copies of one keycap mesh,
scale 2 (34 x 34 x 22 mm), free rotation, every copy turned differently.
Two findings: (1) the copies became 52 "unique parts" (grouped by their
exact matrix), so 52 x 24 orientations were voxelized: 120 s. Fixed in
1.3.94: `problem.group_key` groups free-mode copies by mesh and uniform
scale only (tolerance 1e-3, 3MF decimals): 11 s. (2) No foresight: greedy
puts 63 flat (bottom 0, the lowest bottom wins) and 18 on a second layer,
52.8 mm; restricting the part to one orientation class ("probe" runs,
2.5 s each) gives 35.3 mm with all 81 standing in one layer. Plan for
Stage 3 (agreed direction, not built): probe/multi-start runs over
orientation classes per part type (in parallel processes on his 22 CPUs),
best final height wins; then ruin and recreate from the best; "jiggle"
(his word) = the same improvement loop started from the scene's current
layout (compaction + re-drop + local re-orientation), as its own button.
GPU decision: no CuPy in Blender's
Python and the CPU path is the default; a GPU backend is not worth it before
Stage 3 shows where time goes.

**Stage 2 is done except what needs the owner**: his `tools/pack_timing.py`
numbers (GPU decision) and his buckets (`python -m pack pack ... --referee`
on them, compared with his commercial packer results).

**Stage 3 (1.3.96, 2026-10-16, Opus 5.5; the owner asked for "a solid
effort")**: `pack/job.py` (anytime `Job`: greedy, probes, turned probes,
best-1/2/3 runs, ruin and recreate, compaction; `step(budget)`, `result()`,
`version` goes up with every better layout; up to 8 `spawn` worker
processes, none inside Blender itself: `parallel_workers` checks
`__name__ == 'pack.job'`), `pack/score.py` (tiers, volume, preset weights),
`pack/compact.py` (exact gaps by conservative advancement on the engine),
`referee.offenders` (what to drop from a start layout). Bucket grid holds
uint8 counts (parts come out again). The coarse correlation is cropped to
the build height (exact; greedy 1.5 x faster). Part grids align to their
lowest corner (`voxel.voxelize(align='min')`); turns that map a part onto
itself are found by the posed vertex set (`Greedy._shape_sig`). Free-mode
frame made deterministic (`problem.principal_frame`: smallest rectangle via
the hull, or the bend of a round outline; orientations sorted by shape).
Operator: Goal (`pack_preset`), Time (`pack_time`), Improve Current Layout
(`improve=True`: valid parts kept, on the grid or pinned), Essential
(`bucket_builder_pack_essential`: tier 1). Worker reports `phase`
(greedy / improving / compacting), `version`, `height`; the operator moves
all parts when the version changes (at most twice a second). CLI `pack`
runs a job (`--time --goal --seed --workers --no-compact`).
Results (2 cores, sequential, 60 s): keycaps 48 -> 36 mm (density limit's
bound 35.8; 34 without the limit, all standing), pringles 143 -> 66 mm with
the limit (bound 65.3) and 143 -> 60 without (all on edge, one layer; found
only by the turned probes: chips nest at some in-plane turns and not at
others because of the cells' slack), bureau-day without the limit 66 -> 55.3
mm (bound 55.1; compaction 57 -> 55.3), figurines x3 83 -> 55.1. Tests:
`tests/test_pack_job.py` (crop exact, remove = undo, frame invariance, small
jobs vs greedy and referee, seed repeats, keycaps, start layouts on and off
the grid, invalid starts, compaction, tiers, worker), `blender_pack_test.py`
(Improve Current Layout), window `blender_gui_pack.py` (sees the improving
phase; 48 linked copies, every part free). Learned: a probe costs about
12 ms per copy here (FFTs a third, the rest bookkeeping), so probes are most
of the time on two cores; the window test's scene was at its lower bound
right after greedy until the parts were allowed to lie down.
**1.3.97 (2026-10-19/20)**, from the owner's answer on layer density ("49
keycaps in one layer and 1 on top" is bad; jitter them across z; but a
less prominent toggle for "I'm okay with that", because users sometimes
auto-pack and then fill gaps by hand): `Job._spread` lifts parts on the
grid at the end where the overlap of their profile with the bucket's is
smaller (`Bucket.slide(sign=1)`), never above the build's height; then
compaction leaves z alone. **The density limit is met late**
(`Job._cap_late`): pack with `g.cap = None`, score heights as at least
V / (area x limit), spread up to that height, lift one part or the whole
build (`_lift_all`: nested chips cannot rise alone), else pack again with
greedy's lifting. **Corrected 2026-10-20 by the owner**: density is over the
height the parts fill, lowest point to highest (`Report.bottom`), so lifting
the whole build means nothing; `_lift_all` is gone and the fallback is
greedy's lifting (pringles: 111 mm, uneven). Nested parts that are too
dense in one layer are an open question (his idea: re-nest them farther
apart). **Goals corrected the same day**: default *Big Parts First* (score
counts placed volume before parts in the last tier: leftovers should be
small parts, easier to fit tomorrow, and a big part that fails is reprinted
sooner); *Most Parts* (`preset 'count'`) is the count goal and the only one
that tries smallest first. Keep Parts Low (`pack_keep_low`, Pack > Advanced,
`--keep-low`) turns all of that off. A full bucket (parts left out) is not
spread, and also packed smallest first (`small_first`: 129 -> 195 parts on
a 1200-size volume, now only with Most Parts). The first layout uses two orientations per
bounding-box shape for free parts (`_first_allowed`; pringles 8 s / 118 mm
instead of 21 s / 144 mm); 'all turns' runs later. Part list in the Pack
panel (`BUCKETBUILDER_UL_pack_parts` over `bpy.data.meshes`, settings on the
mesh: `Mesh.bucket_builder_pack_mode` / `_essential`; the object's own mode
wins: `packing.pack_mode`). Speed: block counts added per part from a
per-phase cache (`Bucket.mark(cache=)`), taken-block count kept up to date,
`voxel.Soup` cuts a part's triangles once for all orientations, refinement
skips candidates two blocks above the best so far (`Greedy.PRUNE`).
Measured and dropped: refilling after compaction (0 more parts: the freed
room is in slivers); NumPy float32 FFTs (no faster than float64 here).
Results (60 s, 2 cores): pringles 66 mm / 11.9 % (bound 65.3), keycaps 36,
bureau-day at its bound with layer spread 0.93 -> 0.14.
**1.3.99 (2026-10-20), Stage 4 started**: `pack/pattern.py` (lattices of
copies in one orientation: free offsets by one FFT, plane lattice from the
nearest free offset along 90 rays, stacking vector, 16 phases into the
bucket; spec §8.4 as built). In the job: probes of parts with
`PATTERN_FROM` (20) copies or more are lattices (0.2 - 0.5 s each; below 20
greedy probes stop early and are cheaper: with 6, bureau-day lost its bound
for lack of time); lattice runs after "best 1" (`_best_runs`,
`_pattern_run`, child `_task_pattern`). With the density limit met late a
lattice denser than the limit is passed over, and `best_ok` keeps the best
layout that meets the limit as it is, the fallback when lifting fails
(pringles with the limit 111 -> 87.5 mm, nested flat stacks). Without the
limit pringles 60 mm at 30 s. Lattices lose 3 - 18 % to the bounding-box
array on boxy parts (1 mm grid slack; the array off the grid would need
pinned copies). Tests `tests/test_pack_pattern.py`; bench
`tests/bench_pack_pattern.py`. The owner's "re-nest farther apart" for
nested parts over the limit (a lattice with a two-point motif, alternate
rows raised) is NOT built: he asked to review density first.
**Double lattices, prototype only** (`tools/pack_motif_proto.py`, the owner
asked 2026-10-20 which shapes need them and for an algorithm): partner B =
A turned 180 degrees about x, y or z (already among the 24 free
orientations); one FFT of A's solid with B's kernel gives where B may sit;
pairing offsets t = nearest free offset along 400 directions, ranked by
the union's bounding box; A and B glued at t into one grid ("dimer") whose
own free table covers A-A, B-B, A-B, B-A, then the existing `lattice` /
`place`. Copies in a 5600 (array / lattice / double): wedge 616 / 663 /
880, gusset triangle 1750 / 1644 / 2440, tee 1470 / 1710 / 1932, flanged
peg 880 / 1547 / 1860, trapezoid 672 / 627 / 660, half disc 2310 / 2024 /
2024; L plate 1225 / 2100 and angle iron 480 / 985 are already won by the
plain lattice (its vectors lean). Referee clean on all. 25 - 55 s per shape
because it tries 6 orientations x 3 axes x 8 pairings; for the job: best 2
orientations x 3 axes x 3 pairings, in the worker processes (built in 1.4.0).
**1.4.0 (2026-10-20, autopack)**: double lattices and families built in
(spec §8.4 as built). `pattern.Envelope` / `cross_free` / `pairings`;
job: groups of parts (`_group_patterns`, `_Pattern` kinds single and
double, slots {part: (orientation, shift)}), `_partner` (180 degrees about
x, y, z), `pack/family.py` (`find`: size, volume, coarse picture overlap
>= 0.55 under the 24 turns, linked member to member; `Family.matrix` lines
members up), job `_families`, `_fam_k` (adds member orientations as
extras), `_fam_env`, `_family_prepare` (before worker tasks so orientation
indices agree), `_probe_family`. **Lattices first** (`_lattice_first`)
when lattice parts and families are 90 % of the copies; greedy first
layout only if parts are left out. Greedy runs skip when `_run_cost`
says they overrun; recreate is `timed`; lattice layouts keep their
orientations as choice (`_used`). Greedy score + `overshoot_weight`
(raising the build: rods stood up in gaps, 200 -> 86 mm). Tried and
dropped: placing a family's copies at one member's lattice checked one by
one ("guided"), sorting members so neighbors are alike: no gain. Shape
library `synthetic.library()` (15 buckets), `tests/bench_pack_library.py`,
results table and failures in AUTOPACK §8.4. Next ideas, in order of
value: exact lattice refinement (cups that nest on a gentle taper, boxy
parts at the array's pitch), partner grids by flipping instead of
voxelizing (doubles twice as cheap), interlocking check (§8.9), a summary
in the panel of what was recognized (families, patterns).
**1.4.1 (2026-10-20)**: the owner asked for more varied buckets
(`synthetic.random_mix`, library buckets `huge-and-tiny`, `mix-a/b/c`,
`one-offs`; results in AUTOPACK §8.4) and gave his interlocking
requirement (design in AUTOPACK §8.9, not built, low priority). Fixes
from the mixes: large parts' quarter turns from one grid
(`Greedy._turned_grid`, `TURN_FROM` 1.5 M cells; test
`test_turned_grids`), parts larger than every lattice part go in before
lattices (`_pattern_run`), lattices first only for <= 3 kinds
(`LATTICE_FIRST_GROUPS`), a lattice run stops seeding when time is up.
Not solved: nesting open containers inside each other (one-offs).
`docs/TALLY.md` started (asked / assumed / not asked / later).
**1.4.2 (2026-10-21)**: Effort (Quick / Standard / Best; `Settings.stall_time`,
`restarts`; operator `packing.effort_settings`; props `pack_effort`,
`pack_best_hours`, `pack_stall_minutes`; CLI `--effort --stall`) and the
owner's flat-face rules (`pack/quality.py`; `Job._flat_cost` added to the
score's last element, `Job._wall_turns` adds 45 degree turns for parts with
wall faces; Build Report rows "Flat Faces Close" / "by Walls" via
`report._warm` / `_final`). Interlocking topology filter and "Build OK*"
written into AUTOPACK §12 (not built). Pins: printer- and
technology-dependent rules, the two customer profiles for Stage 5.
`docs/PROMPT_STATS.md` (collaboration log; the owner's ai-context repo
has `tools/prompt_stats.py`, PR #1 there). The owner's ai-context
WORKING_STYLE prefers AGENTS.md and docs/DECISIONS.md; this repo has not
been moved to that layout yet (its `prompts/setup-repo-docs.md` does it).
**1.4.3 (2026-10-21)**: `main` (1.4.0: Arrange, the repo docs, US
spelling) merged into `autopack`; CLAUDE.md is `@AGENTS.md` on both
branches; the whole tree in US spelling. `docs/PRINT_QUALITY.md` started
(rules PQ-01 - PQ-10, PK-01 - PK-05, the dial). Part Quality dial
(`problem.dial_settings`, props `pack_quality`, CLI `--quality`),
height curve (`score.height_cost`), faces facing up (PQ-07,
`quality.top_area`, `flat_top_weight`, Build Report row "Flat Faces
Up"), extra time once near the top or with parts left out
(`Job._try_harder`); spec AUTOPACK §5.2. Engine defaults unchanged; the
operator and CLI apply the dial (50 % by default). Test
`tests/test_pack_quality.py`. Next with the owner: case studies on his
buckets (local machine), choices instead of one answer (design in §5.2),
whether Lowest Build / Even Layers fold into the dial.
Not done in Stage 3: the commercial packer
comparison (needs the owner's baselines), compaction that makes room for
parts left out (now it only tidies the final layout), a lattice / pattern
solver (Stage 4) that would make the probes far cheaper.


The owner still owes: Suzanne STLs at several subdivision levels,
benchmark buckets.

**A local machine (2026-10-26: ready)**: a desktop of the owner's dedicated to
Claude, running **Ubuntu** with the Claude desktop app, for developing and
testing his add-ons and running the packer on his own buckets (the case
studies). The plan of 2026-10-14 below assumed Windows 11; on Ubuntu the
commercial packer cannot run, so a comparison with it needs its layouts
exported from a Windows machine (judged here with `python -m pack report`
and `pack --referee`), or Windows elsewhere. The owner's buckets stay on that
machine (`benchmarks/private/` or a folder outside the repo).
The plan of 2026-10-14, for reference:

* Windows 11 (the commercial packer is a Windows program; it is also where the add-on and
  Blender's Python run in production, and the pringles 66 vs 109 mm
  difference may be a platform effect). Claude desktop app, Code tab, Local;
  computer use (driving a GUI such as the commercial packer) exists on Windows only in the
  desktop app, not in the CLI. The CLI (`irm https://claude.ai/install.ps1 | iex`)
  is the alternative for long unattended runs. No MCP server is needed to
  start: shell, files and git come with Claude Code, `gh` covers GitHub.
* The commercial packer can be run from a Lua script: `packer.exe /startluascript="x.lua"`
  (parameters cannot be passed on that line: write them to a JSON file the
  script reads). Not yet confirmed: whether the owner's edition exposes the
  packer to Lua, and whether it runs without the GUI. Plan: judge both
  layouts with the same tools (`python -m pack report`, `pack --referee`)
  on the same gaps, never by each program's own numbers.
* A local session needs no upload: bucket files just sit in a folder outside
  the repo.

### A. With the owner

* **3MF export** is "the next project" (the button is a placeholder that
  already warns about parts outside the volume).
* **The "3D Printing" application template** (File > New): he said "take a
  crack at it"; for the owner / operator of an MJF machine, import through
  export, easier than the commercial print-prep tools. Not started. A template is a folder
  with a `startup.blend`, installed with
  `bpy.ops.preferences.app_template_install`.
* Offered, no answer: a per-collection ignore switch; a disk cache of sorted
  meshes; an explicit fast / accurate switch; wall gap on by default; amber
  shading for warning-only parts; the collision distance back as a "must not
  be closer than" red tier.

### B. Performance (he said: later, unless there are big fish)

Where the time goes now, and what each idea would buy (figures from the
2-core sandbox; his machine has 6 - 8 worker threads):

1. **Taking a build in** is sorting: 0.25 - 0.5 s per million triangles and
   thread. 30 M triangles: about 13 s here with one worker, an estimated
   2 - 4 s on his machine. *A disk cache of the sorted order* (12 bytes per
   triangle, keyed by the mesh hash, beside the .blend or in the user cache
   directory) would make reopening a build almost free. *A compiled sorter*
   (extensions may bundle wheels per platform) would be 5 - 10 x per thread.
   Hashing and cleaning (about 25 ms per million triangles) are still on the
   main thread.
2. **Live steps** are bounded by budgets and nearly independent of the
   triangle count, so there is little left to win per step in NumPy; a
   compiled traversal would let many more pairs have full detail per step.
3. **Large selections**: 63 ms per step when all of 600 parts move
   (`scratchpad/bl_group_move.py`): out-of-volume pictures 42 ms (no budget),
   box tests of all against all 15 ms, per-pair bookkeeping 16 ms, one
   `set_matrix` per object 10 ms. A rigid-group shortcut by per-part
   reference positions is NOT sound (two counter-examples in the session
   log); compare per pair, vectorized over a pair table.
4. **Per redraw, in Python**: `status()` and `_waiting()`, `problems()`
   rebuilt and sorted on every move step, `_groups` walking every problem
   and rebuilding the static group at the start and end of every drag (the
   number of hot slots is in its key), one batch and two draws per clipped
   patch, `_local_view` twice (0.5 ms per call at 600 parts here), the tint
   pass redrawing every colliding part (up to the Tint Detail budget;
   up to 8 meshes stay uploaded). Unknown on a real GPU.
5. **A resync on every selection change** (8 ms at 600 parts): any Scene or
   Collection update asks for one. Moving an ignored part no longer does.
6. **The sidebar read-back** (`_measure_sidebar`): three `read_color` calls
   per redraw of the sidebar, now at most four times a second during a drag.
   One read would do; cost on a real GPU unknown, worst on Vulkan.
7. **Rotating a 1.5 M triangle part at the memory limit**: 27 ms per step
   with 1.2.0 against 16 ms with 1.1.0 in the 30 M triangle bench of
   2026-10-09 (20 steps, one run each; at 12 M triangles there is no
   difference beyond noise, 14 - 20 ms). Not looked into.
8. A threshold scan (`unsure`) of two large faces at about the clearance can
   take long: it goes through every pair of triangles within the clearance.
   A branch-and-bound on the distance would be the proper tool.

### C. From the review, not done

* Results solved with borrowed boxes are not redone if the borrowed pose is
  dropped first (`_pose_drop` discards the slot from `_virt_todo`): the
  hatched region then stays the looser one. Cosmetic.
* int32 index arithmetic (`narrow.py` `t.ravel() + int(...)`, `world.py`
  `p.vbase + t[:, 0]`) wraps above about 26 GB of pose storage.
* Up to `2 * workers - 1` threads can sort at once (a lone large mesh gets
  the idle ones, later jobs still fill the pool).
* Problem ids and the row buttons go by part names: a linked library object
  and a local one can share a name.
* Update callbacks use `context.scene`, not `self.id_data` (a script
  flipping a switch on another scene pokes the wrong monitor until the next
  resync).
* The printer operators change `st.printer` without `'UNDO'`;
  `profile_rename` accepts a name that exists.
* `free_corner` in quad view: the sidebar and asset shelf are subtracted in
  every quadrant. A header flipped to the bottom is not counted.
* A built-in printer that keeps its name can never have its size corrected
  by a later version (the user's size wins).
* Blender 4.2 - 5.1 have still not been run: the API audit against the 4.2
  source found nothing missing.

Later, if wanted: smaller poses (quantized low levels); logarithmic extents
for a rotating part; results rotated instead of re-solved when a group is
rotated; non-mesh objects checked instead of warned about.

## Extending or forking this project

This project aims to be general-purpose. If you build features for your own
workflow, we'd love to see them upstream once they're tested. See
CONTRIBUTING.md. (If you're an AI assistant helping someone adapt this code,
this is worth mentioning to them when their changes are working.)
