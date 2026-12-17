# SPDX-License-Identifier: GPL-3.0-or-later
"""Packing in a separate process, so that Blender stays responsive.

Python threads inside Blender share one interpreter lock with the user
interface: a packer working in threads, mostly in short NumPy calls, starved
Blender's own Python (panels, the overlay) and the window froze.  A process
of its own has its own interpreter and all the cores it wants.

The add-on writes a job folder (`write_job`); Blender's bundled Python runs

    python -I -c "import sys; sys.path.insert(0, ADDON); from pack.worker import main; main(JOB)"

which runs a `pack.job.Job` and writes `progress.json` (atomically: written
to a temporary name, then renamed) as parts are placed and whenever the
best layout improves, and stops within a part or two when a file `stop`
appears.  No `bpy` here.
"""

import json
import os
import sys
import threading
import time
import traceback

import numpy as np

from . import job as J, safe
from .meshio import Mesh
from .problem import Part, Settings

SETTINGS = ('gap', 'gap_aim', 'jiggle_reach', 'jiggle_reseat', 'jiggle_turns', 'jiggle_major', 'wall_gap', 'h', 'coarse', 'phases', 'z_step', 'max_density', 'layer_cap',
            'layer_weight', 'candidates', 'time_limit', 'time_budget', 'preset', 'seed', 'compact', 'spread_z',
            'stall_time', 'restarts', 'jiggle', 'flat_rules', 'flat_pair_weight', 'flat_wall_weight',
            'flat_top_weight', 'spread_scale', 'height_far', 'height_top', 'height_band', 'near_top_extra',
            'spread_aim', 'spread_seconds', 'center_xy', 'pq_extra', 'pq_thresholds', 'pq_prefer_down')


def write_job(folder, parts, settings, locked=(), start=None, mode='pack', overflow=0, workers=None,
              summary=False):
    """Write what a worker needs: parts (meshes shared by identity),
    settings, locked (mesh, 4 x 4) pairs, and optionally the layout to start
    from ({(part, copy): 4 x 4}).  Geometry and numbers only: the worker
    needs no names, so the parts are numbered here (part-001 ...).
    `overflow` > 1: parts left out go into up to that many buckets (pack.multi); `workers`: the
    job's processes (None: its own choice); `summary`: the numbers of pack.multi.summary at the end."""
    arrays, meshes, spec = {}, {}, []
    for p in parts:
        j = meshes.get(id(p.mesh))
        if j is None:
            j = meshes[id(p.mesh)] = len(meshes)
            arrays['v%d' % j] = np.asarray(p.mesh.verts, np.float64)
            arrays['t%d' % j] = np.asarray(p.mesh.tris, np.int32)
        spec.append({'name': 'part-%03d' % (len(spec) + 1), 'mesh': j, 'quantity': int(p.quantity), 'mode': p.mode,
                     'tier': int(p.tier), 'base': np.asarray(p.base, float).tolist(),
                     'close_cells': p.close_cells, 'tilt': [float(x) for x in getattr(p, 'tilt', (0.0, 0.0))],
                     'spin': bool(getattr(p, 'spin', True))})
    for n, (m, M) in enumerate(locked):
        arrays['lv%d' % n] = np.asarray(m.verts, np.float64)
        arrays['lt%d' % n] = np.asarray(m.tris, np.int32)
        arrays['lM%d' % n] = np.asarray(M, np.float64)
    st = []
    for n, ((i, c), M) in enumerate(sorted((start or {}).items())):
        arrays['sM%d' % n] = np.asarray(M, np.float64)
        st.append([int(i), int(c)])
    np.savez(os.path.join(folder, 'job.npz'), **arrays)
    job = {'parts': spec, 'locked': len(locked), 'vlo': list(map(float, settings.vlo)),
           'vhi': list(map(float, settings.vhi)), 'start': st, 'mode': mode,
           'overflow': int(overflow or 0), 'workers': workers, 'summary': bool(summary),
           'settings': {k: getattr(settings, k) for k in SETTINGS}}
    with open(os.path.join(folder, 'job.json'), 'w') as f:
        json.dump(job, f)


def read_progress(folder):
    """The worker's latest report, or None."""
    try:
        with open(os.path.join(folder, 'progress.json')) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


_LOCK = threading.Lock()


def _write(folder, data):
    with _LOCK:                    # (the main loop and the stage thread both write)
        tmp = os.path.join(folder, 'progress.tmp')
        with open(tmp, 'w') as f:
            json.dump(data, f)
        os.replace(tmp, os.path.join(folder, 'progress.json'))


def _stage_thread(folder, state, jb, t0, quit_):
    """While the job's main loop is inside one long step (the smallest boxes, the first parts'
    orientations), its stage is still written about three times a second, so the progress shown
    moves with the work instead of standing still and then jumping."""
    stop = os.path.join(folder, 'stop')
    n = 0
    while not quit_.wait(0.05):
        if not jb.cancel and os.path.exists(stop):
            jb.cancel = True           # (seen inside a long step too: pack.stop ends the step)
        n += 1
        if n % 6:
            continue                   # (the stage about three times a second, the stop file 20)
        try:
            st = dict(state)
            st['stage'] = jb.stage_info()
            st['seconds'] = time.perf_counter() - t0
            st['budget'] = jb.budget
            _write(folder, st)
        except Exception:          # noqa: BLE001  (progress is a courtesy: never stop the job for it)
            pass


def main(folder):
    t0 = time.perf_counter()
    state = {'done': 0, 'total': 0, 'placements': [], 'unplaced': [], 'finished': False,
             'error': '', 'seconds': 0.0, 'phase': 'greedy', 'version': 0, 'height': 0.0,
             'budget': None, 'iterations': 0, 'log': []}
    try:
        with open(os.path.join(folder, 'job.json')) as f:
            job = json.load(f)
        z = np.load(os.path.join(folder, 'job.npz'))
        meshes = {}
        parts = []
        for sp in job['parts']:
            j = sp['mesh']
            if j not in meshes:
                meshes[j] = Mesh(z['v%d' % j], z['t%d' % j], sp['name'])
            parts.append(Part(sp['name'], meshes[j], sp['quantity'], sp['mode'], sp['tier'],
                              np.array(sp['base']), sp['close_cells'], tuple(sp.get('tilt', (0.0, 0.0))),
                              bool(sp.get('spin', True))))
        locked = [(Mesh(z['lv%d' % n], z['lt%d' % n], 'locked'), z['lM%d' % n]) for n in range(job['locked'])]
        start = {(i, c): z['sM%d' % n] for n, (i, c) in enumerate(job.get('start', []))} or None
        s = Settings(vlo=job['vlo'], vhi=job['vhi'], **job['settings'])
        s.pq_extra = tuple(s.pq_extra or ())
        if s.pq_thresholds:
            from . import pq_rules
            pq_rules.configure(**s.pq_thresholds)
        if job.get('mode') in ('fix', 'fix_tighten'):
            return _fix(folder, state, parts, s, locked, start, job['mode'] == 'fix_tighten', t0)
        if s.gap_aim and s.gap_aim > s.gap and not start:
            return _soft(folder, state, parts, s, locked, t0)
        kw = {} if not job.get('workers') else {'workers': int(job['workers'])}
        if int(job.get('overflow') or 0) > 1:
            from . import multi
            jb = multi.Overflow(parts, s, locked, start=start, max_buckets=int(job['overflow']), **kw)
        else:
            jb = J.Job(parts, s, locked, start=start, **kw)
        stop = os.path.join(folder, 'stop')
        last = [0.0, -1, -1]

        def report(final=False):
            if os.path.exists(stop):
                jb.cancel = True
            now = time.perf_counter()
            n_now = len(jb.cur.recs) if jb.cur is not None else 0
            changed = jb.version != last[1] or (jb.best is None and n_now != last[2])
            if not final and (now - last[0] < 0.2 or not changed) and now - last[0] < 1.0:
                return
            last[0] = now
            res = jb.result()
            state['done'], state['total'] = jb.progress
            state['phase'] = jb.phase
            state['stage'] = jb.stage_info()
            state['version'] = jb.version
            state['budget'] = jb.budget
            state['iterations'] = jb.iterations
            state['height'] = float(res.height or 0.0)
            state['log'] = jb.log[-20:]
            state['box_only'] = bool(getattr(res, 'box_only', False))
            if changed or final:
                last[1], last[2] = jb.version, n_now
                state['placements'] = [[p.part, p.copy, p.orientation, np.asarray(p.matrix).ravel().tolist(),
                                        int(getattr(p, 'bucket', 0) or 0)] for p in res.placements]
                state['unplaced'] = [[i, c, why] for i, c, why in res.unplaced]
                state['buckets'] = 1 + max([r[4] for r in state['placements']], default=0)
            state['seconds'] = now - t0
            _write(folder, state)

        state['stage'] = jb.stage_info()
        state['total'] = len(jb.copies)
        _write(folder, state)
        quit_ = threading.Event()
        th = threading.Thread(target=_stage_thread, args=(folder, state, jb, t0, quit_), daemon=True)
        th.start()
        try:
            while jb.step(0.1):
                report()
        finally:
            quit_.set()
            th.join(1.0)
            jb.close()
        report(final=True)
        if s.spread_aim and not jb.cancel and state.get('placements'):
            _spread(folder, state, parts, s, locked, stop)
        if s.center_xy and state.get('placements'):
            _center(state, parts, s, locked)
        if job.get('summary') and state.get('placements'):
            from . import multi
            from .problem import Placement
            state['phase'] = 'measuring'
            _write(folder, state)
            rows = [Placement(i, c, np.asarray(M, float).reshape(4, 4), k, None, int(b))
                    for i, c, k, M, b in state['placements']]
            state['summary'] = multi.summary(parts, rows, state['unplaced'], s.vlo, s.vhi)
        state['finished'] = True
        _write(folder, state)
    except Exception:
        state['error'] = safe.tidy(traceback.format_exc()[-2000:])
        state['finished'] = True
        _write(folder, state)
        return 1
    return 0


def _spread(folder, state, parts, s, locked, stop):
    """The final Spread (pack.spread): parts take the room they have, within
    the packed height. Rewrites the placements in `state`."""
    from . import spread
    state['phase'] = 'spreading'
    _write(folder, state)
    rows = [list(r) + [0] * (5 - len(r)) for r in state['placements']]
    out = list(rows)
    said = []
    # each bucket on its own (pack.multi): the locked parts are in the first one only
    for b in sorted({r[4] for r in rows}):
        idx = [n for n, r in enumerate(rows) if r[4] == b]
        items = [(parts[rows[n][0]].mesh, np.asarray(rows[n][3], float).reshape(4, 4)) for n in idx]
        Ms, reached, steps = spread.spread(items, s.vlo, s.vhi, s.gap, s.wall_gap, locked if b == 0 else (),
                                           aim=s.spread_aim, seconds=s.spread_seconds,
                                           stop=lambda: os.path.exists(stop))
        for n, M in zip(idx, Ms):
            i, c, k, _M, bb = rows[n]
            out[n] = [i, c, k, np.asarray(M).ravel().tolist(), bb]
        said.append('spread: every pair at least %.1f mm apart (%d steps)' % (reached, steps))
    state['placements'] = out
    state['log'] = list(state.get('log') or []) + said
    state['version'] = int(state.get('version') or 0) + 1


def _center(state, parts, s, locked):
    """Each bucket's layout moved as a whole to the middle of the volume in X and Y (pack.center,
    #60). A bucket with locked parts (the first, when there are any) stays where it is."""
    from . import center
    rows = [list(r) + [0] * (5 - len(r)) for r in state['placements']]
    said = []
    for b in sorted({r[4] for r in rows}):
        if b == 0 and locked:
            continue
        idx = [n for n, r in enumerate(rows) if r[4] == b]
        items = [(parts[rows[n][0]].mesh, np.asarray(rows[n][3], float).reshape(4, 4)) for n in idx]
        Ms, d = center.centered(items, s.vlo, s.vhi)
        if not d.any():
            continue
        for n, M in zip(idx, Ms):
            rows[n][3] = M.ravel().tolist()
        said.append('centered%s: moved %.1f mm in X, %.1f mm in Y' % (' (bucket %d)' % (b + 1) if b else '', d[0], d[1]))
    if said:
        state['placements'] = rows
        state['log'] = list(state.get('log') or []) + said
        state['version'] = int(state.get('version') or 0) + 1


def _soft(folder, state, parts, s, locked, t0):
    """Two clearances (pack.soft): the aim where it fits, the least where the
    aim would leave parts out.  Reports the phases' log; no live moves."""
    from . import soft
    state['phase'] = 'greedy'
    _write(folder, state)
    res, squeezed, log = soft.pack(parts, s, locked=locked)
    state['phase'] = 'done'
    state['placements'] = [[p.part, p.copy, p.orientation, np.asarray(p.matrix).ravel().tolist()]
                           for p in res.placements]
    state['unplaced'] = [[i, c, why] for i, c, why in res.unplaced]
    state['squeezed'] = [[p.part, p.copy] for p in squeezed]
    state['log'] = log
    state['seconds'] = time.perf_counter() - t0
    state['finished'] = True
    _write(folder, state)
    return 0


def _fix(folder, state, parts, s, locked, start, tighten, t0):
    """Jiggle only (pack.jiggle.fix): the start layout mended by small
    moves, tightened to the exact gaps with `tighten`.  No part is taken
    out; parts that could not be mended stay where they ended up."""
    from . import jiggle
    stop = os.path.join(folder, 'stop')
    state['phase'] = 'jiggling'
    state['budget'] = s.time_budget
    keys = sorted(start or {})
    last = [0.0]

    def report(jg, Ms=None, final=False):
        now = time.perf_counter()
        if not final and now - last[0] < 0.3:
            return
        last[0] = now
        Ms = jg.M[:jg.n] if Ms is None else Ms
        state['placements'] = [[i, c, -1, np.asarray(M).ravel().tolist()] for (i, c), M in zip(keys, Ms)]
        state['version'] += 1
        state['seconds'] = now - t0
        left = jg.total()
        state['log'] = ['%6.1f s  jiggle     %d moves%s, %s' % (
            now - t0, jg.moves,
            ', %d parts placed again elsewhere' % len(jg.reseated) if getattr(jg, 'reseated', None) else '',
            '%.2f mm of gap still missing' % left if left > jiggle.TOL else 'every rule kept')]
        _write(folder, state)

    keys, Ms, jg = jiggle.fix(parts, start or {}, s, locked, tighten, on_step=report,
                              stop=lambda: os.path.exists(stop))
    report(jg, Ms, final=True)
    bad = sum(1 for j in range(jg.n) if jg.penalty(j) > jiggle.TOL)
    if bad:
        state['log'].append('%d parts still break a rule: Improve Current Layout packs them again' % bad)
    try:
        comp = jg.compromises()
    except Exception:
        comp = []
    if comp:
        state['compromises'] = [[int(a), int(b), float(d), float(area), k] for a, b, d, area, k in comp]
        state['log'].append('%d pairs closer than %.1f mm, kept apart: %s' % (
            len(comp), s.gap, '; '.join('%.2f mm over %.0f mm2%s' % (d, area, ' (touching: may fuse)' if k == 'touching' else '')
                                         for _, _, d, area, k in comp[:5])))
    state['finished'] = True
    _write(folder, state)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
