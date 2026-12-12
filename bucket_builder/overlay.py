# SPDX-License-Identifier: GPL-3.0-or-later
"""Viewport drawing: hatched problem regions, intersection curves, clearance
gaps, the build volume and the pass / fail badge.

Nothing is added to the scene.  Geometry is drawn straight from arrays the
collision world hands over, through two draw handlers:

* POST_VIEW  (3-D)  build volume, hatched regions, curves, gap lines
* POST_PIXEL (2-D)  problem markers, distance labels, status badge

Problem geometry is split into a *static* set (parts nobody is touching; its
GPU buffers are rebuilt only when it changes) and a *hot* set (anything
involving a part that is being moved; rebuilt every update, but small).

What is drawn is what the monitor's ``view()`` holds: the results without
the problems the user ignores.  A viewport in local view shows the problems
of the parts it shows (``only``); a part outside the view that one of them
runs into is then shaded like any colliding part, a ghost that says a new
problem has come up.  (Or every problem of the build, if the user prefers:
``local_view_mode``.)  The badge always speaks for the whole build.  Parts
that are checked although they are hidden get no shading and no hatching (the
user hid them to see past them), but the curve, the closest-distance line and
the marker of a problem with them are drawn.

The badge sits in the bottom right corner of the viewport.  The sidebar
lies on top of the viewport there, but only as far down as its panels go:
a draw handler on the sidebar measures how much of it is empty at the bottom
(``_measure_sidebar``), and only if the panels reach the badge is the badge
moved to the left of them.
"""

import math
import time

import blf
import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix

from . import monitor, props
from .core import COLLIDE, PARTIAL, OUTSIDE

_handles = []
_state = {}          # lazily created GPU resources and per-scene caches

MAX_MARKERS = 200    # rings drawn in one viewport
MARKER_POOL = 4000   # problems they are chosen from
MAX_LABELS = 12      # with more distances than this, only those of the parts being edited

# styles understood by the hatch fragment shader
STYLE_CROSS, STYLE_DIAG, STYLE_BACK, STYLE_SOLID = 0.0, 1.0, 2.0, 3.0

# The constants of the hatch shader are packed into 128 bytes, the size every
# graphics backend passes directly:
#   u_a = (hatch spacing, code, fill, k1)      code = style + 4 * clip mode + 16 * sRGB target
#   u_b = (clip box low corner, k2)            clip mode 0: draw everything,
#   u_c = (clip box high corner, k3)                     1: only inside the box, 2: only outside
# k1..k3 pull the surface slightly toward the viewer so that it does not
# z-fight with the mesh it lies on: z' = (z + k1 * w) * k2 + k3.
_VERT = """
void main()
{
  v_pos = pos;
  vec4 p = u_viewProj * vec4(pos, 1.0);
  p.z = (p.z + u_a.w * p.w) * u_b.w + u_c.w;
  gl_Position = p;
}
"""

_FRAG = """
void main()
{
  float code = u_a.y;
  float srgb = floor(code / 16.0);
  code -= 16.0 * srgb;
  float mode = floor(code / 4.0);
  float style = code - 4.0 * mode;
  if (mode > 0.5) {
    bool inside = all(greaterThanEqual(v_pos, u_b.xyz)) && all(lessThanEqual(v_pos, u_c.xyz));
    if (inside == (mode > 1.5)) {
      discard;
    }
  }
  /* The spacing is a whole number of pixels and so is the line width: with
   * anything else the lines come out unevenly thick and the pattern shimmers.
   * (Pixel centers are at halves, so both sums below are whole numbers.) */
  float s = u_a.x;
  float w = max(1.0, floor(0.145 * s + 0.5));
  float d1 = mod(floor(gl_FragCoord.x) + floor(gl_FragCoord.y), s);
  float d2 = mod(floor(gl_FragCoord.x) - floor(gl_FragCoord.y) + 16384.0 * s, s);
  float l1 = (d1 < w - 0.5) ? 1.0 : 0.0;
  float l2 = (d2 < w - 0.5) ? 1.0 : 0.0;
  float cov = 1.0;
  if (style < 0.5) {
    cov = max(l1, l2);
  }
  else if (style < 1.5) {
    cov = l1;
  }
  else if (style < 2.5) {
    cov = l2;
  }
  float alpha = u_color.a * max(cov, u_a.z);
  if (alpha < 0.004) {
    discard;
  }
  vec3 c = u_color.rgb;
  if (srgb > 0.5) {
    /* The viewport overlay buffer is sRGB encoded by the hardware on write, so
     * hand over linear values (this is what Blender's built-in shaders do). */
    vec3 lin_lo = c / 12.92;
    vec3 lin_hi = pow((c + vec3(0.055)) / 1.055, vec3(2.4));
    c = mix(lin_lo, lin_hi, step(vec3(0.04045), c));
  }
  fragColor = vec4(c, alpha);
}
"""


# Whole-part shading: the mesh is uploaded once per unique part and redrawn
# with the object's current matrix, so nothing is rebuilt while a part moves.
_TINT_VERT = """
void main()
{
  vec4 p = u_mvp * vec4(pos, 1.0);
  p.z = (p.z + u_bias.x * p.w) * u_bias.y + u_bias.z;      /* k1, k2, k3 as above */
  gl_Position = p;
}
"""

_TINT_FRAG = """
void main()
{
  vec3 c = u_color.rgb;
  if (u_bias.w > 0.5) {                                    /* sRGB target */
    vec3 lin_lo = c / 12.92;
    vec3 lin_hi = pow((c + vec3(0.055)) / 1.055, vec3(2.4));
    c = mix(lin_lo, lin_hi, step(vec3(0.04045), c));
  }
  fragColor = vec4(c, u_color.a);
}
"""


# Icons and rings of the 2-D pass: every primitive is a quad whose fragments
# work out how far they are from a stroke (a segment with round ends, or, with
# a radius, the circle around a point) and fade over one pixel at its edge.
# Triangles alone would come out jagged: the viewport's overlay has no
# multisampling.
_SDF_VERT = """
void main()
{
  v_p = pos;
  v_a = a;
  v_b = b;
  v_color = color;
  gl_Position = u_mvp * vec4(pos, 0.0, 1.0);
}
"""

_SDF_FRAG = """
void main()
{
  vec2 pa = v_p - v_a.xy;
  vec2 ba = v_a.zw - v_a.xy;
  float n = dot(ba, ba);
  float t = (n > 0.0) ? clamp(dot(pa, ba) / n, 0.0, 1.0) : 0.0;
  float d = abs(length(pa - ba * t) - v_b.y) - v_b.x;      /* v_b = (half width, radius) */
  float cov = clamp(0.5 - d, 0.0, 1.0);
  if (cov <= 0.0) {
    discard;
  }
  vec3 c = v_color.rgb;
  if (u_srgb > 0.5) {
    vec3 lin_lo = c / 12.92;
    vec3 lin_hi = pow((c + vec3(0.055)) / 1.055, vec3(2.4));
    c = mix(lin_lo, lin_hi, step(vec3(0.04045), c));
  }
  fragColor = vec4(c, v_color.a * cov);
}
"""


def _make_sdf_shader():
    iface = gpu.types.GPUStageInterfaceInfo("bucket_builder_sdf_iface")
    iface.smooth('VEC2', "v_p")
    iface.flat('VEC4', "v_a")
    iface.flat('VEC4', "v_b")
    iface.flat('VEC4', "v_color")
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant('MAT4', "u_mvp")
    info.push_constant('FLOAT', "u_srgb")
    info.vertex_in(0, 'VEC2', "pos")
    info.vertex_in(1, 'VEC4', "a")
    info.vertex_in(2, 'VEC4', "b")
    info.vertex_in(3, 'VEC4', "color")
    info.vertex_out(iface)
    info.fragment_out(0, 'VEC4', "fragColor")
    info.vertex_source(_SDF_VERT)
    info.fragment_source(_SDF_FRAG)
    shader = gpu.shader.create_from_info(info)
    del iface, info
    return shader


def _make_tint_shader():
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant('MAT4', "u_mvp")
    info.push_constant('VEC4', "u_color")
    info.push_constant('VEC4', "u_bias")
    info.vertex_in(0, 'VEC3', "pos")
    info.fragment_out(0, 'VEC4', "fragColor")
    info.vertex_source(_TINT_VERT)
    info.fragment_source(_TINT_FRAG)
    shader = gpu.shader.create_from_info(info)
    del info
    return shader


def _make_hatch_shader():
    iface = gpu.types.GPUStageInterfaceInfo("bucket_builder_iface")
    iface.smooth('VEC3', "v_pos")
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant('MAT4', "u_viewProj")
    info.push_constant('VEC4', "u_color")
    info.push_constant('VEC4', "u_a")
    info.push_constant('VEC4', "u_b")
    info.push_constant('VEC4', "u_c")
    info.vertex_in(0, 'VEC3', "pos")
    info.vertex_out(iface)
    info.fragment_out(0, 'VEC4', "fragColor")
    info.vertex_source(_VERT)
    info.fragment_source(_FRAG)
    shader = gpu.shader.create_from_info(info)
    del iface, info
    return shader


def _shaders():
    sh = _state.get('shaders')
    if sh is None:
        sh = {}
        try:
            sh['hatch'] = _make_hatch_shader()
        except Exception as ex:      # unusual GPU / backend: fall back to flat tinting
            print("Bucket Builder: hatch shader unavailable, using flat tint:", ex)
            sh['hatch'] = None
        try:
            sh['tint'] = _make_tint_shader()
        except Exception as ex:      # colliding parts then get outline boxes
            print("Bucket Builder: part shading unavailable, using outlines:", ex)
            sh['tint'] = None
        try:
            sh['sdf'] = _make_sdf_shader()
        except Exception as ex:      # icons and rings are then made of triangles
            print("Bucket Builder: smooth icons unavailable, using plain ones:", ex)
            sh['sdf'] = None
        sh['flat'] = gpu.shader.from_builtin('UNIFORM_COLOR')
        sh['smooth'] = gpu.shader.from_builtin('SMOOTH_COLOR')
        sh['line'] = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        _state['shaders'] = sh
    return sh


# ---------------------------------------------------------------------------
# geometry assembly
# ---------------------------------------------------------------------------

class _Group:
    """GPU batches for one set of problems."""

    def __init__(self):
        self.key = None
        self.tri = {}        # kind -> batch
        self.clipped = {}    # kind -> [(batch, box lo, box hi), ...] patches to trim
        self.line = {}       # kind -> batch
        self.ntri = 0
        self.empty = True


def _tri_array(parts):
    """parts: list of (tris (n, 3, 3) f32, offset (3,)) -> positions (3n, 3) f32."""
    if not parts:
        return None
    n = sum(p[0].shape[0] for p in parts)
    if n == 0:
        return None
    pos = np.empty((n * 3, 3), dtype=np.float32)
    i = 0
    for tris, off in parts:
        m = tris.shape[0] * 3
        if m == 0:
            continue
        np.add(tris.reshape(m, 3), off, out=pos[i:i + m], casting='unsafe')
        i += m
    return pos


def _line_array(parts):
    """parts: list of (segments (n,2,3), offset) -> (2n, 3) float32."""
    if not parts:
        return None
    n = sum(p[0].shape[0] for p in parts)
    if n == 0:
        return None
    pos = np.empty((n * 2, 3), dtype=np.float32)
    i = 0
    for segs, off in parts:
        m = segs.shape[0] * 2
        np.add(segs.reshape(m, 3), off, out=pos[i:i + m], casting='unsafe')
        i += m
    return pos


def _box_edges(lo, hi):
    c = np.array([[lo[0], lo[1], lo[2]], [hi[0], lo[1], lo[2]], [hi[0], hi[1], lo[2]],
                  [lo[0], hi[1], lo[2]], [lo[0], lo[1], hi[2]], [hi[0], lo[1], hi[2]],
                  [hi[0], hi[1], hi[2]], [lo[0], hi[1], hi[2]]], dtype=np.float32)
    e = [0, 1, 1, 2, 2, 3, 3, 0, 4, 5, 5, 6, 6, 7, 7, 4, 0, 4, 1, 5, 2, 6, 3, 7]
    return c[e].reshape(12, 2, 3)


def _dashes(edges, size, n=110):
    """Line segments (as LINES positions) for dashed box edges: dashes about 1/n of the box's
    diagonal long, gaps as long, each edge starting and ending with a dash."""
    dash = max(float(np.linalg.norm(size)) / n, 1e-9)
    out = []
    for a, b in edges.astype(np.float64):
        length = float(np.linalg.norm(b - a))
        k = max(1, int(round((length / dash + 1.0) / 2.0)))        # dashes on this edge
        step = length / max(2 * k - 1, 1)
        d = (b - a) / length if length > 0 else np.zeros(3)
        for i in range(k):
            out += [a + d * (2 * i * step), a + d * min((2 * i + 1) * step, length)]
    return np.ascontiguousarray(out, dtype=np.float32)


def _box_faces(lo, hi):
    c = np.array([[lo[0], lo[1], lo[2]], [hi[0], lo[1], lo[2]], [hi[0], hi[1], lo[2]],
                  [lo[0], hi[1], lo[2]], [lo[0], lo[1], hi[2]], [hi[0], lo[1], hi[2]],
                  [hi[0], hi[1], hi[2]], [lo[0], hi[1], hi[2]]], dtype=np.float32)
    f = [0, 1, 2, 0, 2, 3, 4, 6, 5, 4, 7, 6, 0, 5, 1, 0, 4, 5,
         1, 6, 2, 1, 5, 6, 2, 7, 3, 2, 6, 7, 3, 4, 0, 3, 7, 4]
    return np.ascontiguousarray(c[f])


def _build_group(mon, pairs, oobs, walls, vol, shaders, hidden, staged=()):
    """Create the batches for the given problems.  ``hidden``: slots of parts
    that are checked although the user has hidden them; their surfaces are
    left alone."""
    w = mon.world
    g = _Group()
    tri_parts = {'collide': [], 'clear': [], 'wall': [], 'outside': [], 'touch': []}   # (the margin under the outside)
    clip_parts = {'collide': [], 'clear': []}
    # lines: 'collide' the curves along which parts cut through each other,
    # 'clear' the closest points of parts that are too close, 'inside' the
    # box around a part that lies inside another one
    line_parts = {'collide': [], 'clear': [], 'inside': [], 'outside': [], 'wall': [], 'staged': []}
    inner = w.inner_box()
    for (a, b), pr in pairs:
        off = w.O_T[a]
        kind = 'collide' if pr.state == COLLIDE else 'clear'
        # each patch travels with its own part; most are drawn as they are,
        # one made of long triangles is trimmed to a box around the contact
        for slot, tris, own, clip in ((a, pr.tri_a, off, pr.clip_a), (b, pr.tri_b, w.O_T[b], pr.clip_b)):
            if tris is None or len(tris) == 0 or slot in hidden:
                continue
            if clip is None:
                tri_parts[kind].append((tris, own))
            else:
                clip_parts[kind].append((tris, own, clip[0] + off, clip[1] + off))
        # painted problems (core/paint.py): the surface within the clearance but outside the other
        # part is a clearance issue, orange, also beside a collision
        for slot, tris, own in ((a, pr.near_a, off), (b, pr.near_b, w.O_T[b])):
            if tris is not None and len(tris) and slot not in hidden:
                tri_parts['clear'].append((tris, own))
        if pr.segs is not None and len(pr.segs):
            # the intersection curve; for a part that lies inside another one,
            # its outline box, which is not an outline to switch off
            line_parts['inside' if pr.enclosed else 'collide'].append((pr.segs, off))
        elif pr.pa is not None and pr.pb is not None and pr.dist > 0.0:
            seg = np.array([[pr.pa, pr.pb]], dtype=np.float64)    # the closest points
            line_parts['inside' if pr.state == COLLIDE else 'clear'].append((seg, off))
    zero = np.zeros(3)
    for slot, r in oobs:
        shown = slot not in hidden
        if r.tris is not None and len(r.tris) and vol is not None and shown:
            # a part touching a wall: its surface next to the wall (nothing is past it)
            tri_parts['touch' if getattr(r, 'touch', None) is not None else 'outside'].append((r.tris, zero))
        margin = getattr(r, 'margin', None)
        if margin is not None and inner is not None and shown:
            tri_parts['wall'].append((margin, zero))
        if not shown:
            # (a hidden part has no surface drawn: its box says where the problem is)
            line_parts['outside'].append((_box_edges(r.lo, r.hi), zero))
    for slot, r in walls:
        shown = slot not in hidden
        # drawn where it lies outside the inner box, i.e. inside the margin
        if r.tris is not None and len(r.tris) and inner is not None and shown:
            tri_parts['wall'].append((r.tris, zero))
        if not shown:
            line_parts['wall'].append((_box_edges(r.lo, r.hi), zero))

    hatch = shaders['hatch']
    for kind, parts in tri_parts.items():
        pos = _tri_array(parts)
        if pos is None:
            continue
        g.tri[kind] = batch_for_shader(hatch if hatch is not None else shaders['flat'], 'TRIS',
                                       {"pos": pos})
        g.ntri += pos.shape[0] // 3
        g.empty = False
    for kind, parts in clip_parts.items():
        for tris, own, lo, hi in parts:
            pos = _tri_array([(tris, own)])
            batch = batch_for_shader(hatch if hatch is not None else shaders['flat'], 'TRIS',
                                     {"pos": pos})
            g.clipped.setdefault(kind, []).append((batch, lo, hi))
            g.ntri += pos.shape[0] // 3
            g.empty = False
    for kind, parts in line_parts.items():
        pos = _line_array(parts)
        if pos is None:
            continue
        g.line[kind] = batch_for_shader(shaders['line'], 'LINES', {"pos": pos})
        g.empty = False
    return g


def pq_drawn(mon, only=None):
    """The print-quality issues whose faces are shaded: not stair-stepping ones while its lines are
    drawn (the lines say it, no fill: the owner, 2026-12-10), and in local view (``only``: the slots it
    shows) only those of the parts it shows."""
    issues = mon.pq_issues()
    if getattr(props.settings(bpy.data.scenes.get(mon.scene_name) or bpy.context.scene), 'show_stairs', False):
        issues = [q for q in issues if q.get('kind') != 'shallow']
    if only is not None:
        names = {mon.name_of(s) for s in only}
        issues = [q for q in issues if q['a'] in names or (q['b'] and q['b'] in names)]
    return issues


def _pq_batch(mon, shaders, only=None):
    """One batch of every print-quality face of the last density evaluation (scene units), cached
    by the report's serial; None when there are none or they are hidden. ``only``: the slots a
    viewport in local view shows: the faces of other parts are left out (the owner, 2026-12-10:
    ghosts of hidden parts' defects beside the one shown)."""
    issues = pq_drawn(mon, only)
    if not issues:
        return None
    key = (mon.scene_uid, mon.report.serial, mon.mm_per_unit, None if only is None else frozenset(only),
           len(issues))
    hit = _state.get('pq')
    if hit is not None and hit[0] == key:
        return hit[1]
    parts = [q['tris'] for q in issues if q['tris'] is not None and len(q['tris'])]
    batch = None
    if parts:
        pos = np.ascontiguousarray((np.concatenate(parts) / mon.mm_per_unit).reshape(-1, 3), dtype=np.float32)
        hatch = shaders['hatch']
        batch = batch_for_shader(hatch if hatch is not None else shaders['flat'], 'TRIS', {"pos": pos})
    _state['pq'] = (key, batch)
    return batch


def _shown(a, b, only):
    """Whether a viewport in local view shows the problem between two parts:
    it does if it shows either of them.  (The other one is then shaded as a
    ghost: that is how a part that is being moved in such a view is seen to
    run into something outside it.)"""
    return a in only or b in only


def _groups(mon, shaders, only=None, view=0):
    """Static and hot batch groups for a monitor, rebuilt only when needed.
    ``only``: the slots a viewport in local view shows (``view`` tells such
    viewports apart); problems with any other part are left out."""
    cache = _state.setdefault('groups', {})
    ckey = (mon.scene_uid, view)
    entry = cache.get(ckey)
    if entry is None or entry.get('mon') is not mon:
        if len(cache) > 16:
            cache.clear()                 # viewports that went away
        entry = {'mon': mon, 'static': _Group(), 'hot': _Group()}
        cache[ckey] = entry
    w = mon.world
    res = mon.view()
    hot_slots = mon.hot
    # Nothing changed since the last redraw (the user is turning the view):
    # the same batches, without a look at a single problem.
    quick = (res.stamp, mon.move_serial, mon.cold_serial, w.wall_margin,
             frozenset(hot_slots) if hot_slots else None, None if only is None else frozenset(only))
    if entry.get('quick') == quick:
        return entry['static'], entry['hot']
    entry['quick'] = quick
    hidden = mon.hidden_slots()
    vol = w.volume
    stat_pairs, hot_pairs, stat_oob, hot_oob, stat_wall, hot_wall = [], [], [], [], [], []
    skey = [len(hot_slots), mon.cold_serial, w.wall_margin, mon.ignore_serial,
            0 if only is None else hash(frozenset(only))]
    for key, pr in res.viol.items():
        if only is not None and not _shown(key[0], key[1], only):
            continue
        if key[0] in hot_slots or key[1] in hot_slots:
            hot_pairs.append((key, pr))
        else:
            stat_pairs.append((key, pr))
            skey.append(key)
            skey.append(pr.serial)
    for slot, r in res.oob.items():
        if only is not None and slot not in only:
            continue
        if slot in hot_slots:
            hot_oob.append((slot, r))
        else:
            stat_oob.append((slot, r))
            skey.append(slot)
            skey.append(r.serial)
    for slot, r in res.wall.items():
        if only is not None and slot not in only:
            continue
        if slot in hot_slots:
            hot_wall.append((slot, r))
        else:
            stat_wall.append((slot, r))
            skey.append(-1 - slot)
            skey.append(r.serial)
    stat_staged = [(slot, r) for slot, r in getattr(res, 'staged', {}).items() if only is None or slot in only]
    for slot, r in stat_staged:
        skey.append(-10 - slot)
        skey.append(r.serial)
    skey = hash(tuple(skey))
    if entry['static'].key != skey:
        entry['static'] = _build_group(mon, stat_pairs, stat_oob, stat_wall, vol, shaders, hidden, stat_staged)
        entry['static'].key = skey
    hkey = (res.stamp, mon.move_serial, len(hot_pairs), len(hot_oob), len(hot_wall), skey)
    if entry['hot'].key != hkey:
        entry['hot'] = _build_group(mon, hot_pairs, hot_oob, hot_wall, vol, shaders, hidden)
        entry['hot'].key = hkey
    return entry['static'], entry['hot']


# ---------------------------------------------------------------------------
# 3-D pass
# ---------------------------------------------------------------------------

def _rgba(color, alpha_scale=1.0):
    return (color[0], color[1], color[2], color[3] * alpha_scale)


def _draw_tris(shaders, batch, color, style, spacing, fill, vp, bias, xray, srgb,
               clip=None, outside=False):
    """Draw hatched triangles.  ``clip`` is an optional box (lo, hi): only the
    part inside it is drawn, or with ``outside`` only the part beyond it.
    ``bias`` is (k1, k2, k3), see the shader."""
    hatch = shaders['hatch']
    if hatch is None:
        sh = shaders['flat']
        sh.bind()
        if xray > 0.0:
            gpu.state.depth_test_set('NONE')
            sh.uniform_float("color", _rgba(color, 0.18 * xray))
            batch.draw(sh)
        gpu.state.depth_test_set('LESS_EQUAL')
        sh.uniform_float("color", _rgba(color, 0.4))
        batch.draw(sh)
        return
    hatch.bind()
    hatch.uniform_float("u_viewProj", vp)
    code = style + (0.0 if clip is None else (8.0 if outside else 4.0)) + 16.0 * srgb
    lo = clip[0] if clip is not None else (0.0, 0.0, 0.0)
    hi = clip[1] if clip is not None else (0.0, 0.0, 0.0)
    if xray > 0.0:
        # hidden parts of the region: dimmer, drawn through everything
        gpu.state.depth_test_set('NONE')
        hatch.uniform_float("u_color", _rgba(color, xray))
        hatch.uniform_float("u_a", (spacing, code, fill * 0.5, 0.0))
        hatch.uniform_float("u_b", (lo[0], lo[1], lo[2], 1.0))
        hatch.uniform_float("u_c", (hi[0], hi[1], hi[2], 0.0))
        batch.draw(hatch)
    gpu.state.depth_test_set('LESS_EQUAL')
    hatch.uniform_float("u_color", color)
    hatch.uniform_float("u_a", (spacing, code, fill, bias[0]))
    hatch.uniform_float("u_b", (lo[0], lo[1], lo[2], bias[1]))
    hatch.uniform_float("u_c", (hi[0], hi[1], hi[2], bias[2]))
    batch.draw(hatch)


def _draw_lines(shaders, batch, color, width, viewport, xray=True, bias=None):
    """``bias``: (k1, k2, k3) as for the hatching, to pull the lines toward the viewer (the
    volume's outline over the snap wireframe that lies a hair inside it)."""
    sh = shaders['line']
    sh.bind()
    sh.uniform_float("viewportSize", viewport)
    sh.uniform_float("lineWidth", width)
    sh.uniform_float("color", color)
    gpu.state.depth_test_set('NONE' if xray else 'LESS_EQUAL')
    if bias is None or xray:
        batch.draw(sh)
        return
    import mathutils
    k1, k2, k3 = bias
    P = gpu.matrix.get_projection_matrix()
    Q = mathutils.Matrix(P)
    Q[2] = P[2] * k2 + P[3] * (k1 * k2 + k3)        # z' = (z + k1 w) k2 + k3 w
    with gpu.matrix.push_pop_projection():
        gpu.matrix.load_projection_matrix(Q)
        batch.draw(sh)


def _colliding(mon, only=None, view=0):
    """The visible parts that collide with something, lightest first (cached
    per result version).  In local view: with something that is shown."""
    cache = _state.setdefault('colliding', {})
    w = mon.world
    res = mon.view()
    ckey = (mon.scene_uid, view)
    stamp = (res.stamp, mon.move_serial if only is not None else 0,
             0 if only is None else hash(frozenset(only)), mon.cold_serial)
    entry = cache.get(ckey)
    if entry is None or entry[0] is not mon or entry[1] != stamp:
        hidden = mon.hidden_slots()
        slots = set()
        for key, pr in res.viol.items():
            if pr.state != COLLIDE or (only is not None and not _shown(key[0], key[1], only)):
                continue
            slots.update(key)
        slots = sorted((s for s in slots if s not in hidden), key=w.part_triangles)
        if len(cache) > 16:
            cache.clear()
        entry = (mon, stamp, slots)
        cache[ckey] = entry
    return entry[2]


def _mesh_slots(mon, only=None, view=0):
    """The visible parts whose mesh has a defect (#75), lightest first."""
    hidden = mon.hidden_slots()
    slots = [m[0] for m in mon.mesh_issues() if m[0] not in hidden and (only is None or m[0] in only)]
    return sorted(slots, key=mon.world.part_triangles)


def _tint_list(mon, p, shaders, only=None, view=0, source=None):
    """What the shading pass draws: ([(batch, matrix), ...] for the parts that
    are shaded, a batch of outline boxes for those beyond the triangle budget
    or None, the number of triangles).  Worked out when results or positions
    change, not on every redraw."""
    lists = _state.setdefault('tint_list', {})
    w = mon.world
    budget = int((p.tint_budget if p else 4.0) * 1e6)
    sh = shaders.get('tint')
    stamp = (mon.view().stamp, mon.move_serial, mon.cold_serial,
             None if only is None else frozenset(only), budget, sh is None,
             len(mon.mesh_issues()) if source is not None else 0)
    ckey = (mon.scene_uid, view, source is not None)
    entry = lists.get(ckey)
    if entry is not None and entry[0] is mon and entry[1] == stamp:
        return entry[2], entry[3], entry[4]
    cache = _state.setdefault('tint', {})
    frame = _state['frame'] = _state.get('frame', 0) + 1
    items = []
    boxed = []
    used = 0
    # lightest first, so that as many parts as possible fit the budget
    for slot in (_colliding(mon, only, view) if source is None else source(mon, only, view)):
        n = w.part_triangles(slot)
        if sh is None or used + n > budget:
            boxed.append(slot)
            continue
        used += n
        key, verts, tris = w.part_mesh(slot)
        mesh = cache.get(key)
        if mesh is None:
            batch = batch_for_shader(sh, 'TRIS', {"pos": verts}, indices=np.ascontiguousarray(tris))
            mesh = cache[key] = [batch, n, frame]
        mesh[2] = frame
        items.append((mesh[0], Matrix(w.part_matrix(slot).tolist())))
    box_batch = None
    if boxed:
        segs = np.concatenate([_box_edges(*w.part_bounds(s)) for s in boxed]).reshape(-1, 3)
        box_batch = batch_for_shader(shaders['line'], 'LINES', {"pos": np.ascontiguousarray(segs)})
    # forget meshes that have not been needed for a while once the cache is large
    if len(cache) > 8 and sum(e[1] for e in cache.values()) > 3 * budget:
        for key in sorted(cache, key=lambda k: cache[k][2])[:len(cache) // 2]:
            if cache[key][2] != frame:
                del cache[key]
    if len(lists) > 16:
        lists.clear()
    lists[ckey] = (mon, stamp, items, box_batch, used)
    return items, box_batch, used


def _draw_tint(mon, p, shaders, persp_matrix, bias, srgb, viewport, ui, color, only=None, view=0, source=None):
    """Shade every colliding part so the parts at fault stand out.

    Parts are shaded lightest first until the triangle budget is used up; the
    rest get an outline box, so this pass cannot be what slows a viewport down.
    Returns the number of triangles drawn.
    """
    strength = p.tint_strength if p else 0.5
    if strength <= 0.0:
        return 0
    items, box_batch, used = _tint_list(mon, p, shaders, only, view, source)
    if items:
        sh = shaders['tint']
        sh.bind()
        sh.uniform_float("u_color", (color[0], color[1], color[2], 0.5 * strength))
        sh.uniform_float("u_bias", (bias[0], bias[1], bias[2], srgb))
        gpu.state.depth_test_set('LESS_EQUAL')
        for batch, matrix in items:
            sh.uniform_float("u_mvp", persp_matrix @ matrix)
            batch.draw(sh)
    if box_batch is not None:
        _draw_lines(shaders, box_batch, _rgba(color, 0.9), 1.5 * ui, viewport, xray=False)
    return used


# corners of each wall of a box, in the order x low, y low, z low, x high, y high, z high
_WALLS = ((0, 3, 7, 4), (0, 1, 5, 4), (0, 1, 2, 3), (1, 2, 6, 5), (3, 2, 6, 7), (4, 5, 6, 7))


def _box_corners(lo, hi):
    return np.array([[lo[0], lo[1], lo[2]], [hi[0], lo[1], lo[2]], [hi[0], hi[1], lo[2]],
                     [lo[0], hi[1], lo[2]], [lo[0], lo[1], hi[2]], [hi[0], lo[1], hi[2]],
                     [hi[0], hi[1], hi[2]], [lo[0], hi[1], hi[2]]], dtype=np.float32)


def _wall_batches(lo, hi, shaders):
    """For every wall of a box: (its outline as lines, its face as triangles)."""
    c = _box_corners(lo, hi)
    out = []
    for q in _WALLS:
        edge = c[[q[0], q[1], q[1], q[2], q[2], q[3], q[3], q[0]]]
        face = c[[q[0], q[1], q[2], q[0], q[2], q[3]]]
        out.append((batch_for_shader(shaders['line'], 'LINES', {"pos": np.ascontiguousarray(edge)}),
                    batch_for_shader(shaders['flat'], 'TRIS', {"pos": np.ascontiguousarray(face)})))
    return out


def _volume_batches(mon, st, shaders):
    """Batches of the build volume: its edges, its faces, its floor, the edges
    of the wall-gap box (or None), and both boxes wall by wall."""
    lo, hi = mon.volume_box(st)
    margin = mon.margin_box(st)
    key = (tuple(lo), tuple(hi), None if margin is None else (tuple(margin[0]), tuple(margin[1])))
    cache = _state.setdefault('volume', {})
    entry = cache.get(mon.scene_uid)
    if entry is None or entry['key'] != key:
        entry = {'key': key}
        entry['edges'] = batch_for_shader(
            shaders['line'], 'LINES', {"pos": np.ascontiguousarray(_box_edges(lo, hi).reshape(24, 3))})
        entry['faces'] = batch_for_shader(shaders['flat'], 'TRIS', {"pos": _box_faces(lo, hi)})
        floor = np.array([[lo[0], lo[1], lo[2]], [hi[0], lo[1], lo[2]], [hi[0], hi[1], lo[2]],
                          [lo[0], lo[1], lo[2]], [hi[0], hi[1], lo[2]], [lo[0], hi[1], lo[2]]],
                         dtype=np.float32)
        entry['floor'] = batch_for_shader(shaders['flat'], 'TRIS', {"pos": floor})
        entry['walls'] = _wall_batches(lo, hi, shaders)
        entry['inner'] = None
        entry['inner_walls'] = None
        if margin is not None:
            entry['inner'] = batch_for_shader(
                shaders['line'], 'LINES',
                {"pos": np.ascontiguousarray(_box_edges(margin[0], margin[1]).reshape(24, 3))})
            entry['inner_walls'] = _wall_batches(margin[0], margin[1], shaders)
            entry['inner_dashed'] = batch_for_shader(
                shaders['line'], 'LINES', {"pos": _dashes(_box_edges(margin[0], margin[1]), hi - lo)})
        cache[mon.scene_uid] = entry
    return entry


def _draw_volume(mon, st, p, shaders, viewport, ui, col_v, col_o, col_w, only=None, bias=None):
    """The build volume.  It keeps its own color; only the walls something
    goes through turn to the out-of-volume color, and only the sides of the
    wall-gap box that something is too close to turn to the warning color."""
    v = _volume_batches(mon, st, shaders)
    out, near = mon.walls(only) if props.volume_checked(st) else ((False,) * 6, (False,) * 4)
    flat = shaders['flat']
    gpu.state.depth_test_set('LESS_EQUAL')
    # The viewport blends in linear light, where a little alpha goes a long
    # way on a dark background: keep the tint faint so the parts and the
    # problem colors stay readable.
    fill = p.volume_fill if p else 0.25
    if fill > 0.0:
        flat.bind()
        flat.uniform_float("color", (col_v[0], col_v[1], col_v[2], 0.02 * fill))
        v['faces'].draw(flat)
        flat.uniform_float("color", (col_v[0], col_v[1], col_v[2], 0.05 * fill))
        v['floor'].draw(flat)
    # (no see-through pass: the bounds sit behind the parts, never seen through them; #28)
    # with Wall Gap on, the inner volume is the line to watch and the outline turns faint (the owner,
    # 2026-12-04); the style is a preference so he can compare
    style = getattr(p, 'wall_gap_line', 'DASHED') if p else 'DASHED'
    gap_on = v['inner'] is not None and style != 'THIN'
    outer = (getattr(p, 'volume_outline_gap', 0.2) if p else 0.2) if gap_on else 0.9
    _draw_lines(shaders, v['edges'], (col_v[0], col_v[1], col_v[2], outer), 1.6 * ui, viewport, xray=False,
               bias=bias)
    if any(out):
        if fill > 0.0:
            gpu.state.depth_test_set('LESS_EQUAL')
            flat.bind()
            flat.uniform_float("color", (col_o[0], col_o[1], col_o[2], 0.16 * fill))
            for i, (edge, face) in enumerate(v['walls']):
                if out[i]:
                    face.draw(flat)
        for i, (edge, face) in enumerate(v['walls']):
            if out[i]:
                _draw_lines(shaders, edge, (col_o[0], col_o[1], col_o[2], 0.45), 1.6 * ui, viewport, xray=True)
                _draw_lines(shaders, edge, (col_o[0], col_o[1], col_o[2], 1.0), 2.6 * ui, viewport, xray=False,
                           bias=bias)
    if v['inner'] is not None:
        # the limit parts should stay inside of
        if style == 'THIN':
            _draw_lines(shaders, v['inner'], (col_v[0], col_v[1], col_v[2], 0.5), 1.0 * ui, viewport,
                        xray=False, bias=bias)
        else:
            _draw_lines(shaders, v['inner_dashed'] if style == 'DASHED' else v['inner'],
                        (col_v[0], col_v[1], col_v[2], 0.9), 1.6 * ui, viewport, xray=False, bias=bias)
        for i, k in enumerate((0, 1, 3, 4)):          # the four side walls
            if near[i]:
                edge = v['inner_walls'][k][0]
                _draw_lines(shaders, edge, (col_w[0], col_w[1], col_w[2], 0.35), 1.4 * ui, viewport, xray=True)
                _draw_lines(shaders, edge, (col_w[0], col_w[1], col_w[2], 1.0), 2.2 * ui, viewport, xray=False,
                            bias=bias)


def _clip_planes():
    """The viewport's clipping planes (Alt+B, or Crosscut's section) as (k, 4), or None. A point p is
    kept when n . p + d >= 0 for every plane (Blender's and Crosscut's convention)."""
    try:
        rv3d = bpy.context.region_data
        if rv3d is None or not rv3d.use_clip_planes:
            return None
        return np.array([tuple(pl) for pl in rv3d.clip_planes], dtype=np.float64)
    except Exception:                                   # noqa: BLE001
        return None


def _clip_segments(pos, planes):
    """LINES positions (2k, 3) with the segments that are clipped away dropped (both ends must be kept:
    stair lines are short)."""
    seg = pos.reshape(-1, 2, 3).astype(np.float64)
    keep = np.ones(len(seg), bool)
    for pl in planes:
        n, d = pl[:3], pl[3]
        if not np.any(n):
            continue
        keep &= (seg[:, 0] @ n + d >= 0) & (seg[:, 1] @ n + d >= 0)
    return np.ascontiguousarray(seg[keep].reshape(-1, 3), dtype=np.float32)


def _stair_batches(mon, st, shaders, only=None):
    """One line batch per part of the Stair-Stepping Lines (scene units): the triangles where the
    layer lines lie far enough apart to show are found once per mesh and turn, and the lines where
    the printer's layer planes cut them once per place (pack/stairs.py)."""
    from .pack import stairs
    w = mon.world
    k = mon.mm_per_unit
    layer = max(float(getattr(st, 'layer_mm', 0.08)), 1e-4) / k
    spacing = float(getattr(st, 'stair_spacing_mm', 0.5)) / k
    floor = float(mon.volume_box(st)[0][2])
    tri_cache = _state.setdefault('stair_tris', {})
    seg_cache = _state.setdefault('stair_segs', {})
    used_t, used_s, out = set(), set(), []
    staged = mon.view().staged                      # (parts staged outside are not checked)
    for slot in list(w._slot_of.values()):
        if (only is not None and slot not in only) or slot in staged:
            continue                                 # (local view shows only its parts' lines)
        try:
            M = w.part_matrix(slot)
            gkey, nt = w.part_key(slot)
        except Exception:                                   # noqa: BLE001  (a slot going away)
            continue
        L = M[:3, :3]
        tkey = (gkey, nt, np.round(L, 9).tobytes(), layer, spacing)
        T = tri_cache.get(tkey)
        if T is None:
            _key, V, tris = w.part_mesh(slot)
            T = stairs.steep_enough(V, tris, L, layer, spacing)
            tri_cache[tkey] = T
        used_t.add(tkey)
        skey = (tkey, np.round(M[:3, 3], 9).tobytes(), floor)
        b = seg_cache.get(skey)
        if b is None:
            seg = stairs.segments(T, float(M[2, 3]), floor, layer)
            b = None
            if len(seg):
                pos = np.ascontiguousarray((seg + M[:3, 3]).reshape(-1, 3).astype(np.float32))
                b = (batch_for_shader(shaders['line'], 'LINES', {"pos": pos}), pos)
            seg_cache[skey] = b
        used_s.add(skey)
        if b is not None:
            out.append(b)
    for key in [k_ for k_ in tri_cache if k_ not in used_t]:
        del tri_cache[key]
    for key in [k_ for k_ in seg_cache if k_ not in used_s]:
        del seg_cache[key]
    return out


def _draw_stairs(mon, st, p, shaders, viewport, bias, only=None):
    """The Stair-Stepping Lines (Display > Print Quality): thin lines where the layers will show as steps."""
    c = tuple(getattr(p, 'color_stairs', (0.95, 0.35, 0.1, 0.9))) if p is not None else (0.95, 0.35, 0.1, 0.9)
    planes = _clip_planes()
    clip_cache = _state.setdefault('stair_clip', {})
    pkey = None if planes is None else planes.round(9).tobytes()
    if pkey is None:
        clip_cache.clear()
    for b, pos in _stair_batches(mon, st, shaders, only):
        if planes is not None:
            # hidden where Crosscut (or Alt+B) clips the faces away (the owner, 2026-12-10)
            key = (id(pos), len(pos), pkey)
            got = clip_cache.get(key)
            if got is None:
                kept = _clip_segments(pos, planes)
                got = batch_for_shader(shaders['line'], 'LINES', {"pos": kept}) if len(kept) else False
                if len(clip_cache) > 4000:
                    clip_cache.clear()
                clip_cache[key] = got
            if got is False:
                continue
            b = got
        _draw_lines(shaders, b, c, 1.0, viewport, xray=False, bias=bias)


def _draw_dense(mon, st, shaders, viewport, ui):
    """The bands of dense layers as faint orange slabs across the volume with a very thin outline (#53;
    the owner: no outline on 2026-11-30, a faint thin one on 2026-12-11)."""
    from gpu_extras.batch import batch_for_shader
    bands = _dense_cache(mon, st)
    if not bands:
        return
    lo, hi = mon.volume_box(st)
    flat = shaders['flat']
    gpu.state.depth_test_set('LESS_EQUAL')
    faces = [(0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
             (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    x0, y0, x1, y1 = lo[0], lo[1], hi[0], hi[1]
    v, idx = [], []
    for i, (z0, z1) in enumerate(bands):
        v += [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
        idx += [(a + 8 * i, b + 8 * i, c + 8 * i) for a, b, c in faces]
    p = props.prefs()
    c = tuple(p.color_dense) if p is not None else (1.0, 0.55, 0.1, 0.05)
    flat.bind()
    flat.uniform_float("color", c)
    batch_for_shader(flat, 'TRIS', {"pos": v}, indices=idx).draw(flat)
    # the band the arrows are at, a little stronger (the others stay as they were)
    if len(bands) > 1:
        cur = min(getattr(st, 'dense_band', 0), len(bands) - 1)
        flat.uniform_float("color", (c[0], c[1], c[2], min(1.0, c[3] * 1.4)))
        batch_for_shader(flat, 'TRIS', {"pos": v[8 * cur:8 * cur + 8]},
                         indices=[(a, b, c) for a, b, c in faces]).draw(flat)
    # a very thin, faint outline around each band (the owner, 2026-12-11)
    edges = []
    for i in range(len(bands)):
        q = v[8 * i:8 * i + 8]
        for a, b in ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)):
            edges += [q[a], q[b]]
    line = batch_for_shader(shaders['line'], 'LINES', {"pos": np.ascontiguousarray(edges, dtype=np.float32)})
    _draw_lines(shaders, line, (c[0], c[1], c[2], min(1.0, 0.35 + 2.0 * c[3])), 0.8 * ui, viewport, xray=False)


def _draw_buckets(mon, st, shaders, viewport, ui, col_v, bias):
    """The other buckets of the file: their volumes' outlines, faint (buckets.py)."""
    from . import buckets
    if not buckets.several(st):
        return
    from gpu_extras.batch import batch_for_shader
    k = 1.0 / mon.mm_per_unit
    # buckets packed together share a color (one job's overflow, one layout of Compare Layouts),
    # drawn a little stronger than plain ones
    by = {}
    for i, b in enumerate(st.buckets):
        if i == st.bucket_live:
            continue
        lo, hi = buckets.box_mm(st, i)
        by.setdefault(buckets.color_of(b), []).append(_box_edges(lo * k, hi * k))
    for color, segs in by.items():
        batch = batch_for_shader(shaders['line'], 'LINES', {"pos": np.concatenate(segs).reshape(-1, 3)})
        c, a, w = (col_v, 0.22, 1.0) if color is None else (color, 0.6, 1.4)
        _draw_lines(shaders, batch, (c[0], c[1], c[2], a), w * ui, viewport, xray=False, bias=bias)


def _bucket_color(st, col_v):
    """The active bucket's outline color: its group's, if it was packed with other buckets."""
    from . import buckets
    if not buckets.several(st):
        return col_v
    c = buckets.color_of(st.buckets[min(st.bucket_live, len(st.buckets) - 1)])
    return col_v if c is None else c[:3] + (col_v[3] if len(col_v) > 3 else 1.0,)


def _draw_bucket_names(mon, st, persp_matrix, width, height, ui):
    """Each bucket's name over its volume's front left top corner, the active one brighter."""
    from . import buckets
    if not buckets.several(st):
        return
    k = 1.0 / mon.mm_per_unit
    M = np.array(persp_matrix)
    for i, b in enumerate(st.buckets):
        lo, hi = buckets.box_mm(st, i)
        c = M @ np.array([lo[0] * k, lo[1] * k, hi[2] * k, 1.0])
        if c[3] <= 1e-9:
            continue
        x = (c[0] / c[3] + 1.0) * 0.5 * width
        y = (c[1] / c[3] + 1.0) * 0.5 * height
        if not (-200 < x < width and -50 < y < height + 50):
            continue
        live = i == st.bucket_live
        name = b.name if live or not buckets.is_hidden(b) else b.name + " (hidden)"
        color = buckets.color_of(b)
        # the printer under the name (the owner, 2026-12-11: "Bucket 1" / "HP MJF 5600")
        printer = props.current_printer_name(st) if live else (b.printer or "")
        if color is None:
            col = (1.0, 1.0, 1.0, 0.95) if live else (0.75, 0.75, 0.75, 0.6)
            _text(x + 4 * ui, y + 22 * ui, name, 13 * ui, col)
            if printer:
                _text(x + 4 * ui, y + 6 * ui, printer, 11 * ui, col[:3] + (col[3] * 0.75,))
        else:
            # the bucket's group color; a layout of Compare Layouts is named above its buckets
            _text(x + 4 * ui, y + 22 * ui, name, 13 * ui, color[:3] + (1.0 if live else 0.85,))
            if printer:
                _text(x + 4 * ui, y + 6 * ui, printer, 11 * ui, color[:3] + (0.75 if live else 0.6,))
            if b.alt:
                from .pack import multi
                try:
                    alt = multi.describe(b.alt)[0]
                except KeyError:
                    alt = b.alt
                _text(x + 4 * ui, y + 40 * ui, alt, 16 * ui, color[:3] + (1.0,))


def _dense_cache(mon, st):
    """ops.dense_bands for this monitor, worked out once per density result and volume."""
    from . import ops
    res = mon.report.result
    key = (id(res), getattr(res, 'target', None), tuple(st.volume_size), tuple(st.volume_offset), st.volume_align,
           mon.mm_per_unit)
    cache = _state.get('dense')
    if cache is None or cache[0] != key:
        cache = (key, ops.dense_bands_of(mon, st))
        _state['dense'] = cache
    return cache[1]


def draw_scene(mon, st, p, persp_matrix, window_matrix, view_distance, viewport, ui,
               srgb_target=True, only=None, view=0):
    """Draw the 3-D overlay for one monitor with explicit view matrices.

    Kept free of ``bpy.context`` so it can also render into an off-screen
    buffer (used by the automated tests).  ``srgb_target`` says whether the
    bound framebuffer is sRGB encoded, as the viewport's overlay buffer is.
    ``only``: the slots this viewport shows when it is in local view.
    Returns the number of triangles drawn (shading, hatching).
    """
    srgb = 1.0 if srgb_target else 0.0
    shaders = _shaders()
    col_c = tuple(p.color_collision) if p else (1.0, 0.08, 0.05, 1.0)
    col_w = tuple(p.color_clearance) if p else (1.0, 0.72, 0.0, 1.0)
    col_o = tuple(p.color_outside) if p else (0.95, 0.1, 0.85, 1.0)
    col_v = tuple(p.color_volume) if p else (0.35, 0.75, 1.0, 1.0)
    # whole pixels, whatever the interface scale (see the shader)
    spacing = float(max(2, round((p.hatch_pixels if p else 4) * ui)))
    xray = (p.xray if p.use_xray else 0.0) if p else 0.45
    drawn = [0, 0]
    try:
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_mask_set(False)
        gpu.state.face_culling_set('NONE')

        # How far the overlay is pulled toward the viewer to sit on top of
        # the surface it marks, as (k1, k2, k3) for z' = (z + k1 w) k2 + k3.
        # With a very small clip start the depth buffer is coarse at
        # working distance, so the pull grows with it.
        a = window_matrix[2][2]
        if window_matrix[3][3] == 0.0:              # perspective: a relative pull
            rel = 0.0015
            near = abs(window_matrix[2][3] / (a - 1.0)) if a != 1.0 else 0.0
            if near > 0.0:
                rel = min(0.02, max(rel, 6.0 * view_distance / (near * 16777216.0)))
            bias = (a * rel, 1.0 / (1.0 - rel), 0.0)
            tint_bias = (a * 0.4 * rel, 1.0 / (1.0 - 0.4 * rel), 0.0)
        else:                                       # orthographic: an absolute one
            pull = 0.004 * max(view_distance, 1e-9)
            bias = (0.0, 1.0, a * pull)
            tint_bias = (0.0, 1.0, a * 0.4 * pull)
        w = mon.world
        if props.volume_shown(st):
            # a part staged wholly outside tints the whole bucket, between its blue and the error purple:
            # subtle, but clearly not a good build (the owner, 2026-11-19)
            col_v = _bucket_color(st, col_v)          # (a bucket packed with others: their shared color)
            if mon.view().staged:
                col_v = tuple(0.5 * (a + b) for a, b in zip(col_v, col_o))
            # (always pulled a hair toward the viewer: over the snap wireframe, and over the floor grid and
            # axes it would z-fight with; #28)
            _draw_volume(mon, st, p, shaders, viewport, ui, col_v, col_o, col_w, only, bias)
            _draw_buckets(mon, st, shaders, viewport, ui, col_v, bias)
            if getattr(st, 'show_dense', False):
                _draw_dense(mon, st, shaders, viewport, ui)

        # (stair lines are part of the problems' display and of Part Quality: the owner, 2026-12-10)
        if st.show_overlay and getattr(st, 'check_quality', False) and getattr(st, 'show_stairs', False) \
                and 'shallow' in getattr(st, 'pq_show', ()):
            _draw_stairs(mon, st, p, shaders, viewport, bias, only)
        if st.show_overlay:
            if st.show_tint:
                drawn[0] = _draw_tint(mon, p, shaders, persp_matrix, tint_bias, srgb, viewport, ui,
                                      col_c, only, view)
                if mon.mesh_issues():
                    # parts whose mesh is not a clean solid, in orange (#75)
                    col_m = tuple(getattr(p, 'color_clearance', (1.0, 0.55, 0.1, 1.0))) if p else (1.0, 0.55, 0.1, 1.0)
                    drawn[0] += _draw_tint(mon, p, shaders, persp_matrix, tint_bias, srgb, viewport, ui,
                                           col_m, only, view, source=_mesh_slots)
            pq = _pq_batch(mon, shaders, only)
            if pq is not None:
                # print-quality faces (#51): under the problems, a quieter hatch of their own color
                col_q = tuple(getattr(p, 'color_quality', (0.2, 0.8, 0.75, 1.0))) if p else (0.2, 0.8, 0.75, 1.0)
                _draw_tris(shaders, pq, col_q, STYLE_DIAG, spacing, 0.08, persp_matrix, bias, xray, srgb)
            groups = _groups(mon, shaders, only, view)
            for g in groups:
                if g.empty:
                    continue
                drawn[1] += g.ntri
                b = g.tri.get('clear')
                if b is not None:
                    _draw_tris(shaders, b, col_w, STYLE_DIAG, spacing, 0.10,
                               persp_matrix, bias, xray, srgb)
                for b, lo, hi in g.clipped.get('clear', ()):
                    _draw_tris(shaders, b, col_w, STYLE_DIAG, spacing, 0.10,
                               persp_matrix, bias, xray, srgb, (lo, hi))
                b = g.tri.get('wall')
                if b is not None:
                    # only what lies beyond the inner box, i.e. inside the margin
                    _draw_tris(shaders, b, col_w, STYLE_BACK, spacing, 0.10,
                               persp_matrix, bias, xray, srgb, w.inner_box(), True)
                b = g.tri.get('outside')
                if b is not None:
                    # only what lies beyond the walls
                    _draw_tris(shaders, b, col_o, STYLE_BACK, spacing, 0.16,
                               persp_matrix, bias, xray, srgb, w.volume, True)
                b = g.tri.get('touch')
                if b is not None and w.volume is not None:
                    _draw_tris(shaders, b, col_o, STYLE_BACK, spacing, 0.16,
                               persp_matrix, bias, xray, srgb, w.touch_box(), True)
                b = g.tri.get('collide')
                if b is not None:
                    _draw_tris(shaders, b, col_c, STYLE_BACK, spacing, 0.16,
                               persp_matrix, bias, xray, srgb)
                for b, lo, hi in g.clipped.get('collide', ()):
                    _draw_tris(shaders, b, col_c, STYLE_BACK, spacing, 0.16,
                               persp_matrix, bias, xray, srgb, (lo, hi))
            for g in groups:
                if g.empty:
                    continue
                b = g.line.get('outside')
                if b is not None:
                    _draw_lines(shaders, b, _rgba(col_o, 0.8), 1.5 * ui, viewport)
                b = g.line.get('wall')
                if b is not None:
                    _draw_lines(shaders, b, _rgba(col_w, 0.8), 1.5 * ui, viewport)
                b = g.line.get('clear')
                if b is not None and st.show_gap_lines:
                    _draw_lines(shaders, b, col_w, 2.2 * ui, viewport)
                b = g.line.get('inside')
                if b is not None:
                    _draw_lines(shaders, b, col_c, 2.2 * ui, viewport)
                b = g.line.get('collide')
                if b is not None and st.show_curves:
                    _draw_lines(shaders, b, col_c, 2.8 * ui, viewport)
    finally:
        gpu.state.depth_test_set('NONE')
        gpu.state.depth_mask_set(True)
        gpu.state.blend_set('NONE')
    return drawn


def _local_view(context, mon):
    """(slots of the parts it shows, an id for the viewport) if the viewport
    that is being drawn is in local view, else (None, 0)."""
    space = context.space_data
    if space is None or getattr(space, 'local_view', None) is None:
        return None, 0
    w = mon.world
    shown = set()
    for obj in context.view_layer.objects:
        if obj is None or obj.type != 'MESH':
            continue
        try:
            if not obj.local_view_get(space):
                continue
        except Exception:
            continue
        slot = w.slot(monitor._uid(obj))
        if slot is not None:
            shown.add(slot)
    return shown, space.as_pointer()


def local_count(context, mon):
    """(parts shown, parts checked) if the viewport of ``context`` is in local
    view, else None: what ``summary`` says about the view."""
    try:
        shown, _ = _local_view(context, mon)
    except Exception:
        return None
    if shown is None:
        return None
    return len(shown), mon.world.object_count


def forget():
    """Drop everything that was worked out for drawing (the compiled shaders
    stay).  The caches hold monitors, their results and the meshes uploaded
    for shading: called when a monitor is thrown away, so that the build of
    the file that was open does not stay in memory under the one that is."""
    shaders = _state.get('shaders')
    _state.clear()
    if shaders is not None:
        _state['shaders'] = shaders


def _draw_failed(mon, ex):
    """A draw callback must never raise into Blender.  What went wrong is
    noted where the sidebar shows it, and printed once, not on every redraw."""
    msg = f'drawing: {ex}'
    if mon.error != msg:
        mon.error = msg
        import traceback
        traceback.print_exc()


def draw_view():
    """POST_VIEW callback."""
    context = bpy.context
    scene = context.scene
    st = props.settings(scene)
    if st is None or not props.active(st):
        return
    mon = monitor.get(scene)
    rv3d = context.region_data
    if mon is None or rv3d is None:
        return
    t0 = time.perf_counter()
    rid = context.region.as_pointer()
    # A view that has been turned, moved or zoomed since it was last drawn:
    # the user is navigating.  The background work then makes room (the
    # dependency graph says nothing about this; the view matrix does).
    try:
        vm = rv3d.view_matrix
        view = tuple(vm[0]) + tuple(vm[1]) + tuple(vm[2])
    except Exception:
        view = None
    views = _state.setdefault('views', {})
    if views.get(rid) != view:
        if len(views) > 64:
            views.clear()
        views[rid] = view
        monitor.user_active()
    if mon.hot:
        # how often the viewport gets redrawn while something is being moved:
        # the frame rate the user sees, whoever it is that takes the time
        last = _state.setdefault('last_draw', {})
        prev = last.get(rid)
        if prev is not None and t0 - prev < 1.0:
            mon.frame_ms.append((t0 - prev) * 1000.0)
        last[rid] = t0
    elif 'last_draw' in _state:
        del _state['last_draw']
    try:
        # (a view that is to show the whole build is drawn like any other)
        only, view = (None, 0) if st.local_view_mode == 'ALL' else _local_view(context, mon)
        mon.draw_tris = draw_scene(mon, st, props.prefs(context), rv3d.perspective_matrix,
                                   rv3d.window_matrix, rv3d.view_distance,
                                   gpu.state.viewport_get()[2:], context.preferences.system.ui_scale,
                                   only=only, view=view)
    except Exception as ex:
        _draw_failed(mon, ex)
    mon.draw_ms.append((time.perf_counter() - t0) * 1000.0)


# ---------------------------------------------------------------------------
# 2-D pass
# ---------------------------------------------------------------------------

def _circle(cx, cy, r, n=28):
    a = np.linspace(0.0, 2.0 * math.pi, n + 1)
    return np.stack([cx + r * np.cos(a), cy + r * np.sin(a)], axis=1)


def _fan(cx, cy, r, n=40):
    ring = _circle(cx, cy, r, n)
    tri = np.empty((n, 3, 2), dtype=np.float32)
    tri[:, 0] = (cx, cy)
    tri[:, 1] = ring[:-1]
    tri[:, 2] = ring[1:]
    return tri.reshape(n * 3, 2)


def _ring_template(n=24, inner=0.74):
    """Triangles of a unit ring (outer radius 1), shape (6 n, 2)."""
    a = np.linspace(0.0, 2.0 * math.pi, n + 1)
    c = np.stack([np.cos(a), np.sin(a)], axis=1)
    o0, o1 = c[:-1], c[1:]
    i0, i1 = o0 * inner, o1 * inner
    tri = np.stack([o0, i0, i1, o0, i1, o1], axis=1)
    return tri.reshape(n * 6, 2).astype(np.float32)


def _rings(px, py, radius, inner=0.74):
    """Many rings at once: centers (k,), radius scalar or (k,) -> (k * T, 2)."""
    tpl = _state.get(('ring', inner))
    if tpl is None:
        tpl = _ring_template(24, inner)
        _state[('ring', inner)] = tpl
    cen = np.stack([px, py], axis=1).astype(np.float32)
    rad = np.broadcast_to(np.asarray(radius, dtype=np.float32), (cen.shape[0],))
    out = cen[:, None, :] + rad[:, None, None] * tpl[None, :, :]
    return np.ascontiguousarray(out.reshape(-1, 2))


def _stroke(points, width):
    """Thick polyline as triangles (with round joints)."""
    pts = np.asarray(points, dtype=np.float32)
    out = []
    for i in range(len(pts) - 1):
        a = pts[i]
        b = pts[i + 1]
        d = b - a
        ln = float(np.hypot(d[0], d[1])) or 1.0
        nrm = np.array([-d[1], d[0]], dtype=np.float32) / ln * (0.5 * width)
        out.append(np.array([a + nrm, a - nrm, b - nrm, a + nrm, b - nrm, b + nrm], dtype=np.float32))
    for q in pts:
        out.append(_fan(float(q[0]), float(q[1]), 0.5 * width, 12))
    return np.concatenate(out)


def _text(x, y, text, size, color, center=False):
    font = 0
    try:
        blf.size(font, size)
    except TypeError:               # pre-4.0 signature
        blf.size(font, int(size), 72)
    if center:
        tw, _ = blf.dimensions(font, text)
        x -= 0.5 * tw
    blf.color(font, color[0], color[1], color[2], color[3] if len(color) > 3 else 1.0)
    blf.position(font, x, y, 0)
    blf.draw(font, text)


def _text_shadow(on):
    try:
        if on:
            blf.enable(0, blf.SHADOW)
            blf.shadow(0, 3, 0.0, 0.0, 0.0, 0.9)
            blf.shadow_offset(0, 1, -1)
        else:
            blf.disable(0, blf.SHADOW)
    except Exception:
        pass


def unchecked_lines(status):
    """Short lines about what is in the scene but is not being checked."""
    lines = []
    n = status.get('skipped', 0)
    if n:
        # (too large for the limits in the preferences, or it could not be read: Parts says which)
        lines.append(f"{n} part" + ("s" if n != 1 else "") + " not checked (see Parts)")
    un = status.get('unchecked') or {}
    n = un.get('instances', 0)
    if n:
        lines.append(f"{n} part" + ("s have" if n != 1 else " has") + " unchecked instances")
    n = un.get('collections', 0)
    if n:
        lines.append(f"{n} collection instance" + ("s" if n != 1 else "") + " not checked")
    n = un.get('other', 0)
    if n:
        lines.append(f"{n} object" + ("s" if n != 1 else "") + " not checked (not a mesh)")
    return lines


def _count(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


def summary(status, local=None):
    """(state, [(line, tone), ...]): how the build stands, for the badge and
    for the sidebar, which show the same lines.  ``status`` is the monitor's,
    or None when nothing is switched on.  ``local`` is (parts shown, parts
    checked) for a viewport in local view: the verdict is that of the whole
    build all the same, so a line says how little of it is to be seen.

    state is 'FAIL', 'WARN' (no collision, but something to look at), 'OK',
    'BUSY' or 'OFF'.  The first line is the headline.  Every kind of problem
    has a line and a tone of its own, the most serious first: 'out' (outside
    the build volume), 'fail' (collisions), 'warn' (clearance), 'wall' (too
    close to a wall).  'ok' is the all-clear, 'note' what is left out on
    purpose, 'dim' work in progress and what is switched off, 'view' what
    the viewport shows, '' plain detail.  A problem that is known is shown at
    once, even while other parts are still being read: it will not go away
    by waiting.
    """
    if status is None:
        return 'OFF', [("Not checking collisions", 'dim'), ("Not checking the build volume", 'dim')]
    nc = status['collisions']
    nout = status['partly_out'] + status['outside']
    ncl = status['clearance']
    nw = status['near_wall']
    pairs = status['pairs']
    volume = status['volume']
    checked = pairs or volume
    rows = []
    ntouch = status.get('touching', 0)
    if nout > ntouch:
        rows.append((_count(nout - ntouch, "Part") + " Outside Build Volume", 'out'))
    if ntouch:
        # (at a wall, not past it: printers may reject it all the same)
        rows.append((_count(ntouch, "Part") + " Touching a Wall (needs 0.001 mm)", 'out'))
    if nc:
        rows.append((_count(nc, "Collision") + " Detected", 'fail'))
    warnings = []
    if ncl:
        warnings.append((_count(ncl, "Clearance Warning"), 'warn'))
    if nw:
        warnings.append((_count(nw, "Part") + " Within Wall Gap", 'wall'))
    nm = status.get('mesh', 0)
    if nm:
        # (open, non-manifold or inside-out meshes, #29: a warning for now, since many models in daily use
        # are slightly open)
        warnings.append((_count(nm, "Part") + " With Mesh Errors", 'warn'))
    prep = status['preparing']
    if prep and prep[1] <= 0:
        prep = None                       # (between two counts: nothing to count yet)
    # Gaps that are still being measured can still become warnings: until
    # they are, a build without problems is not called fine.
    measuring = bool(status['refining']) and status['clearance_on']
    working = checked and (bool(prep) or bool(status['busy']) or bool(status['preparing']))
    if rows:
        # something is wrong, whatever is still to come
        rows += warnings
        if prep:
            rows.append(("still preparing parts ({} of {})".format(*prep), 'dim'))
        elif working:
            rows.append(("still checking...", 'dim'))
    elif prep and working:
        rows += [("Preparing Parts", 'dim'), ("{} of {} ready".format(*prep), 'dim')]
        rows += warnings
    elif working:
        rows.append(("Checking", 'dim'))
        if status['pending']:
            rows.append((_count(status['pending'], "pair") + " to go", 'dim'))
        rows += warnings
    elif measuring and not warnings:
        rows.append(("Checking", 'dim'))
    else:
        rows += warnings
    found = bool(nout or nc or warnings)          # (warnings include mesh errors)
    gaps = unchecked_lines(status)
    n = status['objects']
    hidden = status.get('hidden', 0)
    ignored = status.get('ignored_problems', 0)
    settled = not found and not working and not measuring
    if settled:
        if not checked:
            rows.append(("Nothing Checked", 'dim'))
        elif n == 0 and gaps:
            rows.append(("Not Everything Checked", 'warn'))
        elif n == 0:
            rows += [("No Parts", 'dim'), ("no mesh objects to check", '')]
        else:
            # short lines: the same text has to fit the sidebar
            n_staged = status.get('staged', 0)
            if gaps:
                rows.append(("Not Everything Checked", 'warn'))
            elif n_staged:
                pass                          # (the headline is the parts staged outside, added below)
            elif pairs and volume:
                rows.append(("Build OK", 'ok'))
            elif ignored:
                # (not "No Collisions": one of them may be what is ignored)
                rows.append(("No Other Problems", 'ok'))
            else:
                rows.append(("No Collisions" if pairs else "Inside Build Volume", 'ok'))
            parts = _count(n, "part") + (f" ({hidden} hidden)" if hidden else "")
            if ignored:
                rows.append((parts + ", no other problems", ''))
            else:
                if pairs:
                    rows.append((parts + ", no collisions", ''))
                if volume:
                    if n_staged:
                        others = n - n_staged
                        # (#65: no "others" when every part waits beside the bucket)
                        rows.append((("the other %s inside the bucket" % _count(others, "part")) if others > 0
                                     else "none inside the bucket yet", ''))
                    else:
                        rows.append(("all inside the build volume" if pairs else parts + ", all inside", ''))
    if status.get('split') and rows:
        # right after a pack that went on into new buckets, until anything changes (the owner, 2026-12-01)
        rows.insert(1, (f"Packed into {status['split']} buckets", ''))
    if local is not None:
        rows.append((f"Local view: {local[0]} of {_count(local[1], 'part')} shown", 'view'))
    with_hidden = status.get('hidden_problems', 0)
    if with_hidden:
        rows.append((_count(with_hidden, "problem") + " with hidden parts", ''))
    rows += [(line, 'warn') for line in gaps]
    # what is left out on purpose: said every time, so that nobody finishes a
    # build without having been reminded of it
    for key, what in (('ignored_problems', "problem"), ('ignored_parts', "part")):
        k = status.get(key, 0)
        if k:
            rows.append((_count(k, what) + " ignored", 'note'))
    k = status.get('hidden_skipped', 0)
    if k:
        n_in = status.get('hidden_inside', 0)
        if n_in:
            rows.append((_count(n_in, "hidden part") + " in the volume, not checked", 'warn'))
        if k > n_in:
            rows.append((_count(k - n_in, "hidden part") + " not checked", 'note'))
    off = status.get('scale_off')
    if off:
        # (the PPP template's wording)
        rows.append((_count(len(off[1]), "part") + (" under 0.5 mm: imported in meters?" if off[0] > 1
                                                    else " over 1 m: imported in micrometers?"), 'warn'))
    if not working and measuring:
        # collisions are settled; some gaps are still being measured exactly
        rows.append(("measuring clearances...", 'dim'))
    if not pairs:
        rows.append(("Not checking collisions", 'dim'))
    if not volume:
        rows.append(("Not checking the build volume", 'dim'))
    staged = status.get('staged', 0)
    if staged:
        # (parts wholly outside: not a failure of the parts inside, but not a build the printer can make as
        # is either; the headline, unless something worse is the headline). Right after a pack that left
        # parts out, and until anything changes, it says so instead (the owner, 2026-11-30)
        nf = min(staged, status.get('didnt_fit', 0))
        if nf:
            line = (_count(nf, "Part") + " Didn't Fit", 'staged')
            if staged > nf:
                rows.insert(0 if not (nc or nout) else len(rows),
                            (_count(staged - nf, "other part") + " staged outside", ''))
        else:
            line = (_count(staged, "Part") + " Waiting Beside the Bucket", 'staged')
        rows.insert(0 if not (nc or nout) else len(rows), line)
    if nc or nout:
        state = 'FAIL'
    elif staged and not working:
        state = 'STAGED'
    elif working or (measuring and not warnings):
        state = 'BUSY'
    elif not checked or (n == 0 and not gaps):
        state = 'OFF'
    elif ncl or nw or nm or gaps:
        state = 'WARN'
    else:
        state = 'OK'
    return state, rows


def badge_text(status, local=None):
    """``summary`` as plain text: (state, headline, the other lines)."""
    state, rows = summary(status, local)
    lines = [line for line, _ in rows]
    return state, (lines[0] if lines else ''), lines[1:]


def _quads(prims):
    """Vertex data for the smooth-icon shader: ``prims`` is a list of
    (ax, ay, bx, by, half width, radius, color): a stroke from a to b, or
    with a radius the circle of that radius around a (= b).  Each becomes a
    quad a pixel larger than the stroke all round."""
    n = len(prims)
    a = np.array([q[:4] for q in prims], dtype=np.float32).reshape(n, 4)
    b = np.zeros((n, 4), dtype=np.float32)
    b[:, 0] = [q[4] for q in prims]
    b[:, 1] = [q[5] for q in prims]
    col = np.array([q[6] for q in prims], dtype=np.float32).reshape(n, 4)
    grow = b[:, 0] + b[:, 1] + 1.5
    lo = np.minimum(a[:, :2], a[:, 2:]) - grow[:, None]
    hi = np.maximum(a[:, :2], a[:, 2:]) + grow[:, None]
    pos = np.empty((n, 6, 2), dtype=np.float32)
    for k, (cx, cy) in enumerate(((0, 0), (1, 0), (1, 1), (0, 0), (1, 1), (0, 1))):
        pos[:, k, 0] = hi[:, 0] if cx else lo[:, 0]
        pos[:, k, 1] = hi[:, 1] if cy else lo[:, 1]
    return {"pos": pos.reshape(n * 6, 2), "a": np.repeat(a, 6, axis=0),
            "b": np.repeat(b, 6, axis=0), "color": np.repeat(col, 6, axis=0)}


def _draw_prims(shaders, prims, srgb):
    """Draw strokes and circles (see ``_quads``) with smooth edges."""
    if not prims:
        return
    gpu.state.blend_set('ALPHA')
    polys = [q for q in prims if q[0] == 'POLY']
    if polys:                                   # filled shapes (the warning badge's backdrop)
        flat = shaders['flat']
        flat.bind()
        for _tag, (ox, oy), pts, color in polys:
            fan = []
            for a, b in zip(pts, pts[1:] + pts[:1]):
                fan += [(ox, oy), a, b]
            flat.uniform_float("color", color)
            batch_for_shader(flat, 'TRIS', {"pos": np.ascontiguousarray(fan, dtype=np.float32)}).draw(flat)
        prims = [q for q in prims if q[0] != 'POLY']
        if not prims:
            return
    sh = shaders['sdf']
    if sh is not None:
        sh.bind()
        sh.uniform_float("u_mvp", gpu.matrix.get_projection_matrix() @ gpu.matrix.get_model_view_matrix())
        sh.uniform_float("u_srgb", srgb)
        batch_for_shader(sh, 'TRIS', _quads(prims)).draw(sh)
        return
    # without the shader: the same shapes as triangles (jagged, but there)
    flat = shaders['flat']
    flat.bind()
    for ax, ay, bx, by, hw, radius, color in prims:
        if radius > 0.0:
            inner = max(0.0, (radius - hw) / (radius + hw))
            verts = _rings(np.array([ax]), np.array([ay]), radius + hw, round(inner, 2))
        elif ax == bx and ay == by:
            verts = _fan(ax, ay, hw, 24)
        else:
            verts = _stroke([(ax, ay), (bx, by)], 2.0 * hw)
        flat.uniform_float("color", color)
        batch_for_shader(flat, 'TRIS', {"pos": np.ascontiguousarray(verts, dtype=np.float32)}).draw(flat)


def _badge_prims(state, cx, cy, r, color):
    """The badge icon as strokes: a ring with a tick (pass), a cross (fail),
    three dots (busy) or a bar (nothing is checked); a triangle with an
    exclamation mark for warnings."""
    prims = [(cx, cy, cx, cy, 1.16 * r, 0.0, (0.0, 0.0, 0.0, 0.55))]

    def line(points, width):
        for (x1, y1), (x2, y2) in zip(points[:-1], points[1:]):
            prims.append((x1, y1, x2, y2, 0.5 * width, 0.0, color))

    pen = 0.2 * r
    if isinstance(state, tuple) and state[0] == 'PACK':
        # the packer's progress: a ring, filled clockwise from twelve o'clock
        frac = state[1]
        rr, hw = 0.72 * r, 0.2 * r
        prims.append((cx, cy, cx, cy, hw, rr, (0.45, 0.45, 0.45, 0.9)))
        if frac is None:
            for i in (-1, 0, 1):
                prims.append((cx + i * 0.36 * r, cy, cx + i * 0.36 * r, cy, 0.11 * r, 0.0, color))
        elif frac > 0.0:
            n = max(1, int(round(64 * min(frac, 1.0))))
            a = math.pi / 2 - np.linspace(0.0, 2.0 * math.pi * min(frac, 1.0), n + 1)
            pts = [(cx + rr * math.cos(t), cy + rr * math.sin(t)) for t in a]
            line(pts, 2.0 * hw)
        return prims
    if state in ('WARN', 'STAGED'):
        # the backdrop is a triangle too (the owner, 2026-12-04): one filled rounded triangle
        # (strokes would overlap and darken where they cross)
        bd, rho = 0.95 * r, 0.32 * r
        c0x, c0y = cx, cy - 0.06 * r
        pts = []
        for k in range(3):
            t0 = math.pi / 2 + k * 2.0 * math.pi / 3.0
            vx, vy = c0x + bd * math.cos(t0), c0y + bd * math.sin(t0)
            for t in np.linspace(t0 - math.pi / 3.0, t0 + math.pi / 3.0, 7):
                pts.append((vx + rho * math.cos(t), vy + rho * math.sin(t)))
        prims[0] = ('POLY', (c0x, c0y), pts, (0.0, 0.0, 0.0, 0.55))
        # corners on a circle a little smaller than the ring of the other
        # states, and lowered so that the triangle looks centered
        q = 0.98 * r
        top = (cx, cy + q - 0.06 * r)
        left = (cx - 0.866 * q, cy - 0.5 * q - 0.06 * r)
        right = (cx + 0.866 * q, cy - 0.5 * q - 0.06 * r)
        line([top, left, right, top], 0.9 * pen)
        line([(cx, cy + 0.36 * r), (cx, cy - 0.06 * r)], 0.95 * pen)
        prims.append((cx, cy - 0.34 * r, cx, cy - 0.34 * r, 0.115 * r, 0.0, color))
        return prims
    prims.append((cx, cy, cx, cy, 0.05 * r, 0.95 * r, color))
    if state == 'OK':
        line([(cx - 0.45 * r, cy + 0.02 * r), (cx - 0.12 * r, cy - 0.32 * r),
              (cx + 0.48 * r, cy + 0.36 * r)], pen)
    elif state == 'FAIL':
        k = 0.36 * r
        line([(cx - k, cy - k), (cx + k, cy + k)], pen)
        line([(cx - k, cy + k), (cx + k, cy - k)], pen)
    elif state == 'BUSY':
        for i in (-1, 0, 1):
            prims.append((cx + i * 0.36 * r, cy, cx + i * 0.36 * r, cy, 0.11 * r, 0.0, color))
    else:
        line([(cx - 0.4 * r, cy), (cx + 0.4 * r, cy)], pen)
    return prims


def _text_width(text, size):
    try:
        blf.size(0, size)
    except TypeError:               # pre-4.0 signature
        blf.size(0, int(size), 72)
    return blf.dimensions(0, text)[0]


def _palette(p):
    """The color of every tone of ``summary``."""
    red = tuple(p.color_collision) if p else (1.0, 0.08, 0.05, 1.0)
    amber = tuple(p.color_clearance) if p else (1.0, 0.72, 0.0, 1.0)
    mag = tuple(p.color_outside) if p else (0.95, 0.1, 0.85, 1.0)
    blue = tuple(p.color_volume) if p else (0.35, 0.75, 1.0, 1.0)
    staged = tuple(0.5 * (a + b) for a, b in zip(blue, mag))     # (between the bucket's blue and the error purple)
    teal = tuple(getattr(p, 'color_quality', (0.2, 0.8, 0.75, 1.0))) if p else (0.2, 0.8, 0.75, 1.0)
    return {'fail': red, 'out': mag, 'warn': amber, 'wall': amber, 'note': amber, 'staged': staged,
            'quality': teal,
            'ok': (0.25, 0.85, 0.35, 1.0), 'dim': (0.75, 0.75, 0.75, 1.0),
            '': (0.92, 0.92, 0.92, 1.0), 'view': (0.92, 0.92, 0.92, 1.0),
            'printer': (blue[0], blue[1], blue[2], 1.0)}


def packing_all_fit_title():
    from . import packing
    return packing.ALL_FIT


def _packer_badge():
    """(headline, detail, fraction) of a packing run going on, or None."""
    try:
        from . import packing
        if not packing.JOB.get('running'):
            return None
        return packing.progress_view()
    except Exception:                    # noqa: BLE001  (the badge must draw whatever happens)
        return None


def _with_packer(status):
    """The status with what the last pack could not fit (packing.didnt_fit), for ``summary``."""
    if not status:
        return status
    try:
        from . import packing
        split = packing.split_into(bpy.context.scene)
        n = packing.didnt_fit(bpy.context.scene) if status.get('staged') else 0
    except Exception:                    # noqa: BLE001
        n = split = 0
    if n:
        status = dict(status, didnt_fit=n)
    if split:
        status = dict(status, split=split)
    return status


def badge_layout(status, p, ui, local=None):
    """What the badge shows and how much room it takes: (state, rows with
    their colors, width, height) in pixels, margins included.  ``local``:
    see ``summary``."""
    status = _with_packer(status)
    state, rows = summary(status, local)
    tones = _palette(p)
    rows = [(line, tones[tone]) for line, tone in rows[:10]]
    pk = _packer_badge()
    if pk is not None:
        # while the packer works the badge is its progress: a pie and the step it is on
        title, detail, frac = pk
        state = ('PACK', frac)
        head = tones['ok'] if title == packing_all_fit_title() else tones['printer']   # (green: Esc now is a complete build)
        rows = [(title, head)] + ([(detail, tones[''])] if detail else [])
    printer = status.get('printer') if status else None
    if printer:
        rows.append((printer, tones['printer']))      # which printer this is for
    k = ui * (p.badge_scale if p else 1.0)
    r = 34.0 * k
    head_size = 24.0 * k
    body_size = 13.0 * k
    line_h = 17.0 * k
    block_h = head_size + ((len(rows) - 1) * line_h + 3.0 * k if len(rows) > 1 else 0.0)
    text_w = max([_text_width(rows[0][0], head_size)]
                 + [_text_width(line, body_size) for line, _ in rows[1:]]) if rows else 0.0
    margin = 20.0 * ui
    width = margin + 2.32 * r + 14.0 * k + text_w + margin
    height = 2.0 * margin + max(2.32 * r, block_h)
    return state, rows, width, height


def _draw_badge(layout, p, shaders, ui, right, bottom, srgb=1.0):
    """The pass / fail badge in the bottom right corner of the viewport: a
    large icon, and to its left the verdict and what is behind it, set flush
    right.  ``layout`` is what ``badge_layout`` returned; ``right`` and
    ``bottom`` are the edges of the free part of the region."""
    state, rows, _, _ = layout
    if not rows:
        return
    color = rows[0][1]
    k = ui * (p.badge_scale if p else 1.0)
    r = 34.0 * k
    head_size = 24.0 * k
    body_size = 13.0 * k
    line_h = 17.0 * k
    gap = 14.0 * k
    margin = 20.0 * ui
    block_h = head_size + ((len(rows) - 1) * line_h + 3.0 * k if len(rows) > 1 else 0.0)
    icx = right - margin - 1.16 * r
    cy = bottom + margin + max(1.16 * r, 0.5 * block_h)       # nothing may fall below the region
    _draw_prims(shaders, _badge_prims(state, icx, cy, r, color), srgb)

    _text_shadow(True)
    try:
        edge = icx - 1.16 * r - gap                           # the text ends here
        y = cy + 0.5 * block_h - 0.8 * head_size
        head = rows[0][0]
        _text(edge - _text_width(head, head_size), y, head, head_size, color)
        y -= 3.0 * k
        for line, lc in rows[1:]:
            y -= line_h
            _text(edge - _text_width(line, body_size), y, line, body_size, lc)
    finally:
        _text_shadow(False)               # (the font is Blender's own: it must not keep our shadow)


_MARK_COLLISION = ('COLLIDE', 'PARTIAL', 'OUTSIDE')
_MARK_CLEARANCE = ('CLEAR', 'WALL')
# kinds of problems in the order their markers are drawn (the worst on top)
_MARK_ORDER = ('PQ', 'MESH', 'WALL', 'CLEAR', 'COLLIDE', 'OUTSIDE', 'PARTIAL')
_MARK_INDEX = {kind: i for i, kind in enumerate(_MARK_ORDER)}


def _marker_data(mon, problems, n):
    """What the markers of the first ``n`` problems need on every redraw,
    worked out once per list of problems: their places (n, 4), their kinds as
    indices into ``_MARK_ORDER``, whether they are ignored, and the slots of
    the parts they are about."""
    cache = _state.setdefault('markers', {})
    hit = cache.get(mon.scene_uid)
    if hit is not None and hit[0] is problems and hit[1].shape[0] == n:
        return hit[1:]
    pts = np.ones((n, 4))
    kinds = np.empty(n, dtype=np.int64)
    muted = np.zeros(n, dtype=bool)
    slots = []
    for i in range(n):
        pr = problems[i]
        pts[i, :3] = pr['center']
        kinds[i] = _MARK_INDEX[pr['kind']]
        muted[i] = bool(pr['ignored'])
        slots.append(pr['slots'])
    if len(cache) > 8:
        cache.clear()
    cache[mon.scene_uid] = (problems, pts, kinds, muted, slots)
    return pts, kinds, muted, slots


def _draw_markers(mon, st, p, shaders, ui, persp_matrix, width, height, only=None, srgb=1.0):
    """A ring on every problem and, for clearance and wall-gap warnings, the
    distance next to it.  Rings and distances have switches of their own.  A
    problem the user ignores keeps a small gray ring, so that it can still be
    found."""
    problems = mon.problems()
    if not problems:
        return
    rings_on = ((_MARK_COLLISION if st.show_markers_collision else ())
                + (_MARK_CLEARANCE if st.show_markers_clearance else ()))
    labels_on = st.show_labels_clearance
    if not rings_on and not labels_on:
        return
    n = min(len(problems), MARKER_POOL)
    pts, kinds, muted, slots = _marker_data(mon, problems, n)
    clip = pts @ np.array(persp_matrix).T
    wv = clip[:, 3]
    ok = wv > 1e-9
    if only is not None:
        # a viewport in local view: only what is about the parts it shows
        for i in range(n):
            if ok[i]:
                ok[i] = any(sl in only for sl in slots[i])
    shown = np.nonzero(ok)[0]
    if shown.shape[0] == 0:
        return
    active = mon.active_index(st)
    if shown.shape[0] > MAX_MARKERS:
        # the most serious ones, and always the one the user is at
        at = active if 0 <= active < n and ok[active] and active >= shown[MAX_MARKERS - 1] else -1
        shown = shown[:MAX_MARKERS]
        if at > shown[-1]:
            shown = np.append(shown[:-1], at)
    ndc = clip[shown, :2] / wv[shown, None]
    px = (ndc[:, 0] * 0.5 + 0.5) * width
    py = (ndc[:, 1] * 0.5 + 0.5) * height
    tones = _palette(p)
    colors = {'COLLIDE': tones['fail'], 'CLEAR': tones['warn'], 'WALL': tones['wall'],
              'PARTIAL': tones['out'], 'OUTSIDE': tones['out'], 'PQ': tones['quality'], 'MESH': tones['warn']}
    gray = (0.62, 0.62, 0.62, 0.9)
    ring = np.isin(kinds[shown], [_MARK_INDEX[k] for k in rings_on])
    # all rings in one batch, the worst kind last so that it lies on top
    prims = []
    for j in np.argsort(kinds[shown], kind='stable'):
        if not ring[j]:
            continue
        i = shown[j]
        radius = (11.0 if i == active else (5.0 if muted[i] else 7.0)) * ui
        prims.append((px[j], py[j], px[j], py[j], 0.13 * radius, 0.87 * radius,
                      gray if muted[i] else colors[_MARK_ORDER[kinds[i]]]))
    _draw_prims(shaders, prims, srgb)
    # Distances are worth reading for the parts in hand; in a crowded build a
    # label on every near pair is only clutter (the rings and the list remain).
    clear_wall = (_MARK_INDEX['WALL'], _MARK_INDEX['CLEAR'])
    measured = []
    if labels_on:
        measured = [j for j in range(shown.shape[0])
                    if kinds[shown[j]] in clear_wall and not muted[shown[j]]]
        if len(measured) > MAX_LABELS:
            hot = mon.hot
            measured = [j for j in measured
                        if shown[j] == active or any(sl in hot for sl in slots[shown[j]])]
    labels = [(j, None) for j in measured]
    if 0 <= active < n and ok[active] and kinds[active] not in clear_wall and ring[shown == active].any():
        labels.append((int(np.nonzero(shown == active)[0][0]), "collision"
                       if problems[active]['kind'] == 'COLLIDE' else "outside volume"))
    if not labels:
        return
    _text_shadow(True)
    try:
        for j, text in labels:
            pr = problems[shown[j]]
            if text is None:
                text = f"{pr['dist_mm']:.2f} mm" + (" to wall" if pr['kind'] == 'WALL' else "")
            # (next to the ring; where there is none, on the spot itself)
            dx = 12.0 * ui if ring[j] else -0.5 * _text_width(text, 12.0 * ui)
            _text(px[j] + dx, py[j] - 4.0 * ui, text, 12.0 * ui, colors[pr['kind']])
    finally:
        _text_shadow(False)


def draw_hud(mon, st, p, persp_matrix, width, height, right, bottom, ui, only=None,
             srgb_target=True, layout=None):
    """Draw markers, labels and the status badge (2-D, pixel coordinates).
    ``right`` and ``bottom``: the edges of the part of the region that
    nothing else covers, where the badge sits.  ``layout``: what
    ``badge_layout`` returned, if the caller has asked already."""
    shaders = _shaders()
    srgb = 1.0 if srgb_target else 0.0
    try:
        if st.show_overlay:
            _draw_markers(mon, st, p, shaders, ui, persp_matrix, width, height, only, srgb)
        if props.volume_shown(st):
            _draw_bucket_names(mon, st, persp_matrix, width, height, ui)
        if st.show_hud:
            _draw_badge(layout or badge_layout(mon.status(), p, ui), p, shaders, ui, right, bottom,
                        srgb)
    finally:
        gpu.state.blend_set('NONE')


# ---------------------------------------------------------------------------
# where the badge goes
# ---------------------------------------------------------------------------

COVERED = 96          # a sidebar pixel at least this opaque (of 255) hides what is under it
TAB_STRIP = 21.0      # width of the sidebar's column of tabs, in interface units


def _measure_sidebar():
    """POST_PIXEL callback of the sidebar: how much of it is empty at the
    bottom?

    With overlapping regions the sidebar is drawn into a buffer of its own,
    transparent where it has nothing, and laid over the viewport.  So the
    alpha of a column of its pixels says how far down its panels go.  The
    answer is kept per area for ``free_corner``; when it changes, the
    viewport is drawn again."""
    context = bpy.context
    region = context.region
    area = context.area
    if region is None or area is None or region.width <= 1:
        return
    try:
        if not context.preferences.system.use_region_overlap or region.alignment != 'RIGHT':
            return
        st = props.settings(context.scene)
        if st is None or not props.active(st) or not st.show_hud:
            return
        # Reading pixels back makes the graphics card finish what it is
        # doing.  The sidebar is redrawn on every step of a drag (its numbers
        # change), but its panels do not move then: a few looks a second are
        # enough.
        now = time.perf_counter()
        seen = _state.setdefault('sidebar', {})
        last = _state.setdefault('sidebar_read', {})
        key = area.as_pointer()
        mon = monitor.get(context.scene)
        if key in seen and mon is not None and mon.hot and now - last.get(key, 0.0) < 0.25:
            return
        last[key] = now
        ui = context.preferences.system.ui_scale
        h = int(min(region.height, 1200))
        if h < 2:
            return
        # Three columns across the part of the sidebar that holds the panels
        # (its column of tabs is at the right, and is always there).  Every
        # panel spans them; a gap between two widgets does not.
        span = max(region.width - TAB_STRIP * ui, 3.0)
        fb = gpu.state.active_framebuffer_get()
        free = h
        for f in (0.25, 0.5, 0.75):
            buf = fb.read_color(int(span * f), 0, 1, h, 4, 0, 'UBYTE')
            alpha = np.array(buf, dtype=np.uint8).reshape(h, 4)[:, 3]
            covered = np.flatnonzero(alpha >= COVERED)
            if covered.shape[0]:
                free = min(free, int(covered[0]))
        if free >= h and region.height > h:
            free = region.height
    except Exception:
        return
    key = area.as_pointer()
    seen = _state.setdefault('sidebar', {})
    if len(seen) > 32:
        seen.clear()
    if seen.get(key) != free:
        seen[key] = free
        for reg in area.regions:
            if reg.type == 'WINDOW':
                reg.tag_redraw()


def free_corner(context, need=0.0):
    """(right, bottom) of the part of the viewport region in which the badge
    can be seen.  The asset shelf covers the bottom.  The sidebar covers the
    right side only as far down as its panels go: if the ``need`` pixels the
    badge is high are free below them, the badge goes to the right edge
    (beside the sidebar's column of tabs), otherwise to the left of the
    sidebar.  Without overlapping regions the viewport ends where they
    begin."""
    region = context.region
    right = float(region.width)
    bottom = 0.0
    try:
        if context.preferences.system.use_region_overlap and context.area is not None:
            ui = context.preferences.system.ui_scale
            regions = [reg for reg in context.area.regions if reg.width > 1 and reg.height > 1]
            for reg in regions:
                if reg.type in {'ASSET_SHELF', 'ASSET_SHELF_HEADER'} and reg.alignment == 'BOTTOM':
                    bottom += reg.height
            for reg in regions:
                if reg.type == 'UI' and reg.alignment == 'RIGHT':
                    free = _state.get('sidebar', {}).get(context.area.as_pointer())
                    key = ('under', context.area.as_pointer())
                    # the top of the badge, counted from the bottom of the sidebar
                    # (with a little slack before it moves back, so that it does not flicker)
                    top = region.y + bottom + need - reg.y + (0.0 if _state.get(key) else 8.0 * ui)
                    fits = free is not None and free >= top
                    _state[key] = fits
                    right -= TAB_STRIP * ui if fits else reg.width
                elif reg.type == 'TOOLS' and reg.alignment == 'RIGHT':
                    right -= reg.width
    except Exception:
        pass
    return right, bottom


def draw_pixel():
    """POST_PIXEL callback."""
    context = bpy.context
    scene = context.scene
    st = props.settings(scene)
    if st is None or not props.active(st):
        return
    mon = monitor.get(scene)
    rv3d = context.region_data
    if mon is None or rv3d is None:
        return
    region = context.region
    try:
        ui = context.preferences.system.ui_scale
        p = props.prefs(context)
        shown, _ = _local_view(context, mon)
        local = None if shown is None else (len(shown), mon.world.object_count)
        layout = badge_layout(mon.status(), p, ui, local) if st.show_hud else None
        right, bottom = free_corner(context, layout[3] if layout else 0.0)
        only = None if st.local_view_mode == 'ALL' else shown
        draw_hud(mon, st, p, rv3d.perspective_matrix, region.width, region.height, right, bottom,
                 ui, only, layout=layout)
    except Exception as ex:
        _draw_failed(mon, ex)


# The draw order shared with other print add-ons (Crosscut's cut faces are layer 0; markers and
# measurements like these are 100): a registry in sys.modules, add-on name -> (layer, a function that
# removes and re-adds that add-on's POST_VIEW handler so it runs last). Whichever loads first, layers
# above draw after layers below (#28; Crosscut's half is crosscut#17, its DECISIONS D-053).
DRAW_ORDER = "_print_addons_draw_order"
DRAW_LAYER = 100


def _draw_order():
    import sys
    import types
    reg = sys.modules.get(DRAW_ORDER)
    if reg is None:
        reg = types.ModuleType(DRAW_ORDER)
        reg.layers = {}
        sys.modules[DRAW_ORDER] = reg
    return reg.layers


def _readd_view_handler():
    """Remove and re-add the POST_VIEW handler, so it runs after every handler added before."""
    if not _handles:
        return
    sv = bpy.types.SpaceView3D
    sv.draw_handler_remove(*_handles[0])
    _handles[0] = (sv.draw_handler_add(draw_view, (), 'WINDOW', 'POST_VIEW'), 'WINDOW')


def register():
    if _handles:
        return
    sv = bpy.types.SpaceView3D
    _handles.append((sv.draw_handler_add(draw_view, (), 'WINDOW', 'POST_VIEW'), 'WINDOW'))
    _handles.append((sv.draw_handler_add(draw_pixel, (), 'WINDOW', 'POST_PIXEL'), 'WINDOW'))
    _handles.append((sv.draw_handler_add(_measure_sidebar, (), 'UI', 'POST_PIXEL'), 'UI'))
    layers = _draw_order()
    layers["bucket_builder"] = (DRAW_LAYER, _readd_view_handler)
    for name, (layer, readd) in sorted(layers.items(), key=lambda kv: kv[1][0]):
        if layer > DRAW_LAYER:
            try:
                readd()
            except Exception:                               # noqa: BLE001  (an add-on gone without saying)
                layers.pop(name, None)


def unregister():
    _draw_order().pop("bucket_builder", None)
    sv = bpy.types.SpaceView3D
    for handle, region in _handles:
        try:
            sv.draw_handler_remove(handle, region)
        except Exception:
            pass
    _handles.clear()
    _state.clear()
