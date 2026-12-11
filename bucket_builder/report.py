# SPDX-License-Identifier: GPL-3.0-or-later
"""The build report of the sidebar: density, packed height, layer profile and
the warnings that go with them (docs/AUTOPACK.md section 6).

It is worked out from what the monitor already has: the meshes in the world
and the parts' matrices.  The arithmetic is `pack.metrics`, in a worker thread
(the main thread only collects the parts and copies meshes it has not seen
before).  Results are cached per mesh, rotation and height, so a part that is
moved sideways costs nothing and one that is lifted costs one pass over its
mesh; a part that is turned costs a pass too.

No `bpy` here: the monitor owns one `BuildReport` and the panel reads it.
"""

import hashlib
import os
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import figure
from .pack import metrics, plot, pq_rules, quality

BAND = 1.0                  # mm, layer band of the profile
SMOOTH = 5.0                # mm, window of the spread
BATCH_TRIANGLES = 8_000_000     # meshes copied for one job
CACHE_LIMIT = 20000         # results kept


class _Mesh:
    """Stands in for a mesh: a key and a size.  The arrays are copied from the
    world only for a job that has to read them."""
    __slots__ = ('key', 'nt', 'verts', 'tris')

    def __init__(self, key, nt):
        self.key, self.nt, self.verts, self.tris = key, nt, None, None


def kind_was_final(rep):
    """Throttling only holds back a new plan after a result; the batches of one
    analysis follow each other directly."""
    return rep.kind != 'warm' or rep.future is not None


class BuildReport:
    def __init__(self):
        self.cache = {}
        self.faces = {}               # (mesh key, linear part) -> pack.quality.Faces or None
        self.result = None            # metrics.Report, in mm
        self.result_sig = None
        self.incomplete = False       # parts were still being read when it was made
        self.serial = 0               # grows whenever `result` is replaced
        self.error = ''
        self.future = None
        self.kind = None              # 'warm' or 'final'
        self.job_sig = None
        self.job_incomplete = False
        self.guard = None
        self.dirty = True
        self.last_ms = 0.0
        self.t_job = 0.0
        self.pixels = None            # the profile pictures, {icon name: pixels} (figure.render)
        self.picked = frozenset()     # names of the selected parts, marked in the picture
        self.settings = None          # the plot's settings at the last step (figure.snapshot: plain values,
                                      # never the scene's struct, which undo frees: a crash in 1.9.0)
        self.look = None              # the interface size and targets the pictures were drawn for
        self._ex = None
        self.workers = max(1, metrics.default_workers() - 1)

    # ------------------------------------------------------------ state
    @property
    def working(self):
        return self.future is not None or self.dirty or self.result_sig != self.guard_sig

    guard_sig = None
    not_before = 0.0

    @property
    def pending(self):
        """Something is going on or due: the timer must come back soon."""
        return self.future is not None or self.dirty

    def close(self):
        """The monitor is being thrown away."""
        self.cache.clear()
        if self._ex is not None:
            self._ex.shutdown(wait=False, cancel_futures=True)
            self._ex = None
        self.future = None
        self.result = None
        self.pixels = None

    def invalidate(self):
        self.dirty = True

    def pick(self, names):
        """The selection changed: draw the picture again with the selected parts' layers marked
        (about 30 ms at 300 layers, once per change of selection). True if the picture changed."""
        names = frozenset(names)
        if names == self.picked:
            return False
        had = self.picked
        self.picked = names
        res = self.result
        if res is None or self.pixels is None:
            return False
        known = {r.name for r in (res.parts or ())}
        if not (names & known) and not (had & known):
            return False                # (nothing in the picture changes)
        self._draw(res)
        return True

    def _draw(self, res):
        from . import figure
        self.look = (figure.key(), tuple(figure.targets(self.settings)), figure.layer_mm(self.settings))
        self.pixels = figure.render(res, self.picked, self.settings)

    def restyle(self, st):
        """The interface scale or font size, or the density limit, changed: draw the pictures again
        at the new size (True if they were redrawn)."""
        from . import figure
        if self.result is None or self.pixels is None:
            return False
        self.settings = figure.snapshot(st)
        st = self.settings
        if (figure.key(), tuple(figure.targets(st)), figure.layer_mm(st)) == self.look:
            return False
        self._draw(self.result)
        return True

    # ------------------------------------------------------------ collecting
    @staticmethod
    def _collect(mon, st):
        w = mon.world
        s = mon.mm_per_unit
        lo, hi = mon.volume_box(st)
        vlo, vhi = np.asarray(lo, float) * s, np.asarray(hi, float) * s
        stubs, first, parts = {}, {}, []
        for slot in w._slot_of.values():
            key, nt = w.part_key(slot)
            m = stubs.get(key)
            if m is None:
                m = stubs[key] = _Mesh(key, nt)
                first[key] = slot
            M = w.part_matrix(slot)
            M[:3, :] *= s                    # scene units -> mm (the mesh stays in units)
            parts.append((mon.name_of(slot), m, M))
        return parts, vlo, vhi, first

    @staticmethod
    def _signature(parts, vlo, vhi, incomplete):
        h = hashlib.blake2b(digest_size=16)
        h.update(np.asarray([vlo, vhi]).tobytes())
        h.update(b'1' if incomplete else b'0')
        h.update(repr(pq_rules.current()).encode())       # (thresholds and material rules changed: again)
        for name, m, M in parts:
            h.update(repr(m.key).encode())
            h.update(name.encode('utf-8', 'replace'))
            h.update(M.tobytes())
        return h.digest()

    # ------------------------------------------------------------ the step
    def step(self, mon, st):
        """Called from the monitor's tick.  Returns True when `result`
        changed (the panel needs a redraw)."""
        changed = False
        target = (float(getattr(st, 'pack_max_density', 0.0)) / 100.0) or None
        if self.result is not None and getattr(self.result, 'target', None) != target:
            # the density target the dense layers are judged by (#64): no new measurement needed
            self.result.target = target
            self.settings = figure.snapshot(st)
            self._draw(self.result)
            self.serial += 1
            changed = True
        if self.future is not None:
            if not self.future.done():
                return False
            fut, kind, sig = self.future, self.kind, self.job_sig
            self.future = None
            self.last_ms = (time.perf_counter() - self.t_job) * 1000.0
            try:
                res = fut.result()
            except Exception as ex:             # shown in the panel; try again when something moves
                self.error = f'{type(ex).__name__}: {ex}'
                self.result_sig = None
                self.dirty = False
                self.guard = self._guard(mon, st)
                return True
            self.error = ''
            if kind == 'final':
                res.target = target
                self.result = res
                self.result_sig = sig
                self.incomplete = self.job_incomplete
                self.serial += 1
                self.settings = figure.snapshot(st)
                self._draw(res)
                changed = True
            else:
                self.dirty = True                # more to read, or the final pass
        guard = self._guard(mon, st)
        if not self.dirty and guard == self.guard:
            return changed
        if mon.paused:
            return changed
        now = time.perf_counter()
        if now < self.not_before and kind_was_final(self):
            return changed                      # a drag: not more often than the last plan allows
        self.guard = guard
        self.dirty = False
        self._plan(mon, st)
        # collecting the parts is main-thread work: leave room for the user
        self.not_before = now + max(0.2, 4.0 * (time.perf_counter() - now))
        return changed

    @staticmethod
    def _guard(mon, st):
        w = mon.world
        return (w.version, mon.move_serial, w.object_count, mon.mm_per_unit, bool(mon.queue),
                tuple(st.volume_size), tuple(st.volume_offset), st.volume_align, pq_rules.SERIAL)

    def _plan(self, mon, st):
        parts, vlo, vhi, first = self._collect(mon, st)
        incomplete = bool(mon.queue)
        sig = self._signature(parts, vlo, vhi, incomplete)
        self.guard_sig = sig
        if not parts:
            self.result = metrics.measure([], vlo, vhi, BAND, SMOOTH)
            self.result_sig = sig
            self.incomplete = incomplete
            self.pixels = None
            self.serial += 1
            return
        if sig == self.result_sig:
            return
        if getattr(self, '_pq_serial', None) != pq_rules.SERIAL:
            self._pq_serial = pq_rules.SERIAL
            self.faces.clear()                  # (found with other thresholds; they are found with the
            self.cache.clear()                  # volumes, so those are worked out again too: rare)
        if len(self.cache) > CACHE_LIMIT:
            self.cache.clear()
            self.faces.clear()
        nb = metrics.n_bands(vlo, vhi, BAND)
        miss, seen = [], set()
        for i, (name, m, M) in enumerate(parts):
            if m.nt == 0:
                continue
            ck = (m.key, M[:3, :3].tobytes(), float(M[2, 3]))
            if ck in seen:
                continue
            seen.add(ck)
            if metrics.missing(self.cache, m, M[:3, :3], M[2, 3], vlo[2], BAND, nb):
                miss.append(i)
        if self._ex is None:
            self._ex = ThreadPoolExecutor(max_workers=1, thread_name_prefix='bucket_builder_report')
        w = mon.world
        self.t_job = time.perf_counter()
        self.job_sig = sig
        self.job_incomplete = incomplete
        if miss:
            by_key = {}
            for i in miss:
                by_key.setdefault(parts[i][1].key, []).append(i)
            batch, total = [], 0
            for key, idx in by_key.items():
                m = parts[idx[0]][1]
                if batch and total + m.nt > BATCH_TRIANGLES:
                    break
                _, v, t = w.part_mesh(first[key])
                m.verts, m.tris = np.array(v), np.array(t)      # copies: the world's storage may move
                total += m.nt
                batch += [parts[i] for i in idx]
            self.kind = 'warm'
            self.future = self._ex.submit(_warm, batch, vlo, vhi, self.workers, self.cache, self.faces)
        else:
            self.kind = 'final'
            self.future = self._ex.submit(_final, parts, vlo, vhi, self.workers, self.cache, self.faces)

    def wait(self, mon, st, timeout=300.0):
        """Block until the report matches the build (for tests and scripts)."""
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < timeout:
            self.step(mon, st)
            if self.future is None and not self.dirty and self.guard == self._guard(mon, st) \
                    and self.result_sig == self.guard_sig:
                return True
            time.sleep(0.01)
        return False


def _face_key(m, M):
    return (m.key, np.asarray(M, float)[:3, :3].tobytes())


def _warm(batch, vlo, vhi, workers, cache, faces):
    """A batch of meshes read for the first time: their volume per layer,
    and their large flat faces (worker thread)."""
    out = metrics.measure_parts(batch, vlo, vhi, BAND, None, True, workers, cache)
    for name, m, M in batch:
        k = _face_key(m, M)
        if k not in faces and m.verts is not None:
            # (down to the wall rule's smaller area: the other rules skip what is under theirs)
            f = quality.flat_faces(m.verts, m.tris, np.asarray(M, float)[:3, :3],
                                   quality.MIN_AREA)
            faces[k] = f if len(f) else None
    return out


def _final(parts, vlo, vhi, workers, cache, faces):
    """The report of the whole build (worker thread), with the flat-face
    rules' counts for the parts whose faces are known."""
    res = metrics.measure(parts, vlo, vhi, BAND, SMOOTH, workers, cache)
    placed = []
    for n, (name, m, M) in enumerate(parts):
        f = faces.get(_face_key(m, M))
        if f is not None:
            placed.append((n, f, np.asarray(M, float)[:3, 3]))
    pairs = []
    flat = quality.assess(placed, faces_out=pairs) if placed else (0, 0.0, 0, 0.0)
    walls = [(n, j, f) for n, f, t in placed for j, _w, _d in quality.wall_faces(f, t, vlo, vhi)]
    # (the report counts the faces by a wall that the Problems list names, not every face parallel to one)
    res.flat = (flat[0], flat[1], len(walls), float(sum(f.area[j] for _n, j, f in walls)))
    res.top = quality.top_faces(placed) if placed else (0, 0.0)
    res.pq = _issues(parts, placed, pairs, walls)
    return res


PQ_TRIS = 600000        # triangles of print-quality faces kept for drawing, the whole build


def _face_tris(m, M, f, j):
    """The world triangles (mm, float32) of face j of a part's faces f."""
    pts = getattr(f, 'pts', ())
    if j >= len(pts):
        return np.zeros((0, 3, 3), np.float32)
    return pts[j] + M[:3, 3].astype(np.float32)          # (posed when the faces were found; plus the place)


def _issues(parts, placed, pairs, walls=()):
    """The print-quality issues of the build for the Problems list and the viewport (#51): faces
    flat facing up (PQ-07), shallow faces (PQ-09), faces by a wall (PQ-06), facing pairs (PQ-05).
    Each a dict: rule, kind, a, b (part names), center (mm), radius (mm), tris (mm, float32)."""
    out, budget = [], PQ_TRIS
    by_id = {n: (f, parts[n]) for n, f, _t in placed}
    shown = {k: (pq_rules.DEFECTS[k][0], pq_rules.defect_name(k)) for k in ('up', 'shallow', 'wall', 'side_x', 'vertical')}
    for n, f, _t in placed:
        name, m, M = parts[n]
        M = np.asarray(M, float)
        kinds = quality.classify(f)
        for _n, j, _f in walls:
            if _n == n:
                kinds[j] = 'wall'                  # facing a wall it is close to (quality.wall_faces)
        for j, kind in enumerate(kinds):
            if not kind or (kind == 'wall' and not any(_n == n and _j == j for _n, _j, _f in walls)):
                continue
            T = _face_tris(m, M, f, j) if budget > 0 else np.zeros((0, 3, 3), np.float32)
            budget -= len(T)
            P = T.reshape(-1, 3)
            c = P.mean(axis=0) if len(P) else M[:3, 3]
            r = 0.5 * float(np.linalg.norm(P.max(0) - P.min(0))) if len(P) else 10.0
            out.append({'rule': shown[kind][0], 'kind': kind, 'text': shown[kind][1], 'a': name, 'b': '',
                        'center': c, 'radius': max(r, 1.0), 'tris': T, 'area': float(f.area[j])})
    for pa, ja, pb, jb in pairs:
        (fa, (na, ma, Ma)), (fb, (nb, mb, Mb)) = by_id[pa], by_id[pb]
        Ta = _face_tris(ma, np.asarray(Ma, float), fa, ja) if budget > 0 else np.zeros((0, 3, 3), np.float32)
        Tb = _face_tris(mb, np.asarray(Mb, float), fb, jb) if budget > 0 else np.zeros((0, 3, 3), np.float32)
        budget -= len(Ta) + len(Tb)
        T = np.concatenate([Ta, Tb]) if len(Ta) + len(Tb) else np.zeros((0, 3, 3), np.float32)
        P = T.reshape(-1, 3)
        c = P.mean(axis=0) if len(P) else 0.5 * (np.asarray(Ma)[:3, 3] + np.asarray(Mb)[:3, 3])
        r = 0.5 * float(np.linalg.norm(P.max(0) - P.min(0))) if len(P) else 10.0
        out.append({'rule': 'PQ-05', 'kind': 'close', 'text': pq_rules.defect_name('close'), 'a': na, 'b': nb,
                    'center': c, 'radius': max(r, 1.0), 'tris': T, 'area': 0.0})
    return out


def rows(rep):
    """What the panel shows as (label, value, tone): tone '' or 'warn'."""
    if rep is None or rep.n_parts == 0:
        return [('Parts', 'none', '')]
    out = [('Parts', '%d' % rep.n_parts, '')]
    if rep.n_partial:
        out.append(('Partly Outside', '%d' % rep.n_partial, 'warn'))
    if rep.n_outside:
        out.append(('Outside', '%d' % rep.n_outside, ''))
    out.append(('Volume', '%.1f cm\u00b3' % (rep.volume / 1e3), ''))
    if rep.bottom > 0.05:
        out.append(('Packed Height', '%.1f mm (from %.1f)' % (rep.height, rep.bottom), ''))
    else:
        out.append(('Packed Height', '%.1f mm' % rep.height, ''))
    if rep.density is None:
        out.append(('3D Density', 'n/a', ''))
    else:
        out.append(('3D Density', '%.1f %%' % (rep.density * 100.0), 'warn' if rep.n_partial else ''))
    if rep.layer_density is not None and rep.height > 0:
        out.append(('Peak Layer', '%.1f %%' % (rep.peak_layer * 100.0), ''))
        if rep.spread_cv is not None:
            out.append(('Layer Spread', '%.2f' % rep.spread_cv, ''))
        st = plot.layer_stats(rep)
        if st is not None:
            out.append(('Layer Mean', '%.1f %% \u00b1 %.1f' % (st['mean'] * 100.0, st['std'] * 100.0), ''))
            out.append(('Layer Range', '%.1f - %.1f %%' % (st['min'] * 100.0, st['max'] * 100.0), ''))
            if st['n_dense'] and st['rule'] == 'target':
                # over the density target: a warning (#64)
                out.append(('Dense Layers', '%d over the %.1f %% target' % (st['n_dense'], st['dense'] * 100.0), 'warn'))
            elif st['n_dense']:
                # none over the target: the softer note, layers far above the mean
                out.append(('Dense Layers', '%d over %.1f %% (mean + %.1f\u03c3)' % (st['n_dense'], st['dense'] * 100.0,
                                                                              plot.OUTLIER), ''))
            steps = plot.density_steps(rep)
            if steps:
                z0, z1, d0, d1 = max(steps, key=lambda t: abs(t[3] - t[2]))
                out.append(('Sharp Density Change%s' % ('s' if len(steps) > 1 else ''),
                            '%d, largest %.0f \u2192 %.0f %%, %.0f - %.0f mm' % (len(steps), d0 * 100.0, d1 * 100.0, z0, z1),
                            'warn'))
            if st['n_sparse']:
                out.append(('Sparse Layers', '%d under %.1f %%' % (st['n_sparse'], max(st['sparse'], 0.0) * 100.0), ''))
    flat = getattr(rep, 'flat', None)
    if flat is not None and (flat[0] or flat[2]):
        if flat[0]:
            out.append(('Elephant Skin', '%d pair%s' % (flat[0], '' if flat[0] == 1 else 's'), 'warn'))
        if flat[2]:
            out.append(('Wall Elephant Skin', '%d' % flat[2], ''))
    top = getattr(rep, 'top', None)
    if top is not None and top[0]:
        out.append(('Capillary Defects', '%d' % top[0], ''))
    return out
