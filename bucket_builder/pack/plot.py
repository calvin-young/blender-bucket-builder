# SPDX-License-Identifier: GPL-3.0-or-later
"""The layer-density profile as a small picture (float RGBA, premultiplied).

Height runs up the picture, density to the right. Each layer band is a dot (a scatter, the owner,
2026-11-20: a line was hard to read with big swings); dots denser than the mean by more than
OUTLIER standard deviations are drawn in the warning color, sparser ones gray. A thin line marks
the mean. No `bpy`: the sidebar hands the pixels to an icon.
"""

import numpy as np

from . import metrics

BAR = (0.5, 0.7, 1.0)
LINE = (1.0, 0.82, 0.25)
GRID = (0.7, 0.7, 0.7)
BACK = (0.0, 0.0, 0.0)


def _blend(img, mask, color, alpha):
    a = (mask * alpha)[..., None]
    img[..., :3] = img[..., :3] * (1.0 - a) + np.asarray(color, np.float32) * a
    img[..., 3:] = img[..., 3:] * (1.0 - a) + a


OUTLIER = 1.5            # standard deviations from the mean that mark a layer as dense or sparse
DENSE = (1.0, 0.45, 0.2)
SPARSE = (0.55, 0.55, 0.55)


def layer_stats(rep, target=None):
    """Statistics of the layer densities over the packed height, or None: mean, std, min, max,
    the dense and sparse thresholds and how many layers are past each.

    Which layers are dense (#64; the owner, 2026-12-02): those over the density target (`target`, or
    the report's own `target`, a fraction), and that is a warning (`rule` 'target'). Only when no
    layer exceeds the target, or there is none, the softer statistical note: layers above the mean by
    more than OUTLIER standard deviations (`rule` 'spread', informational)."""
    if rep is None or rep.layer_density is None or rep.height <= 0:
        return None
    lo = max(0, int(np.floor(getattr(rep, 'bottom', 0.0) / rep.band + 1e-9)))
    hi = max(lo + 1, int(np.ceil(rep.height / rep.band - 1e-9)))
    d = np.maximum(rep.layer_density[lo:hi], 0.0)
    if d.size == 0:
        return None
    mean, std = float(d.mean()), float(d.std())
    dense, sparse = mean + OUTLIER * std, mean - OUTLIER * std
    n_dense = int((d > dense).sum()) if std > 0 else 0
    rule = 'spread'
    if target is None:
        target = getattr(rep, 'target', None)
    if target and target > 0 and bool((d > target).any()):
        dense, n_dense, rule = float(target), int((d > target).sum()), 'target'
    return {'mean': mean, 'std': std, 'min': float(d.min()), 'max': float(d.max()),
            'dense': dense, 'sparse': sparse, 'n_dense': n_dense, 'rule': rule, 'target': target or None,
            'n_sparse': int((d < sparse).sum()) if std > 0 else 0, 'layers': int(d.size), 'band': rep.band}


def dense_bands(rep, merge_mm=2.0):
    """[(z0, z1)] in mm above the floor: runs of dense layers (the orange dots, `layer_stats`), runs
    closer than merge_mm joined. What the Build Report's Show Dense Layers highlights and steps through
    (#53)."""
    st = layer_stats(rep)
    if st is None or not st['n_dense'] or (st['rule'] == 'spread' and st['std'] <= 0):
        return []
    used = max(1, int(np.ceil(rep.height / rep.band - 1e-9)))
    d = np.maximum(rep.layer_density[:used], 0.0)
    out = []
    for i in np.nonzero(d > st['dense'])[0]:
        z0, z1 = float(i * rep.band), float((i + 1) * rep.band)
        if out and z0 - out[-1][1] < merge_mm - 1e-9:
            out[-1] = (out[-1][0], z1)
        else:
            out.append((z0, z1))
    return out


def density_steps(rep, change=None, window_mm=None):
    """Sharp density changes between nearby layers (#63, PQ-15; the owner, 2026-12-02: a dense layer
    right under a near-empty one is a thermal shock, at the top of a build too). Layers from the
    build's bottom up to `window_mm` above its top, the powder above it counting as empty; a step
    is where the density changes by more than `change` (a fraction) within `window_mm`. Returns
    [(z_from, z_to, density_from, density_to)] in mm above the floor, the largest change of each run
    of flagged positions, lowest first."""
    from . import pq_rules
    change = pq_rules.STEP_CHANGE if change is None else change
    window_mm = pq_rules.STEP_WINDOW_MM if window_mm is None else window_mm
    if rep is None or rep.layer_density is None or rep.height <= 0:
        return []
    band = rep.band
    w = max(1, int(round(window_mm / band)))
    lo = max(0, int(np.floor(getattr(rep, 'bottom', 0.0) / band + 1e-9)))
    hi = max(lo + 1, int(np.ceil(rep.height / band - 1e-9)))
    d = np.maximum(np.asarray(rep.layer_density[lo:hi], float), 0.0)
    d = np.concatenate([d, np.zeros(w)])                     # (the empty powder above the build)
    # the largest change from each layer to any layer within the window above it
    n = len(d) - w
    if n <= 0:
        return []
    best_j = np.zeros(n, int)
    best = np.zeros(n)
    for k in range(1, w + 1):
        diff = d[k:k + n] - d[:n]
        better = np.abs(diff) > np.abs(best)
        best = np.where(better, diff, best)
        best_j = np.where(better, k, best_j)
    flag = np.abs(best) > change + 1e-12
    out = []
    i = 0
    while i < n:
        if not flag[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and flag[j + 1]:
            j += 1
        m = i + int(np.argmax(np.abs(best[i:j + 1])))
        a, b = m, m + int(best_j[m])
        out.append(((lo + a + 0.5) * band, (lo + b + 0.5) * band, float(d[a]), float(d[b])))
        i = j + 1
    return out


# A small bitmap font for the axis labels (5 x 7 cells, g and y reach 2 rows below the line): the
# picture is an icon, so its words are drawn into its pixels (the owner, 2026-11-30: labels with units
# on the plot itself).
_GLYPHS = {
    '0': ".###. #...# #...# #...# #...# #...# .###.", '1': "..#.. .##.. ..#.. ..#.. ..#.. ..#.. .###.",
    '2': ".###. #...# ....# ...#. ..#.. .#... #####", '3': "####. ....# ....# .###. ....# ....# ####.",
    '4': "...#. ..##. .#.#. #..#. ##### ...#. ...#.", '5': "##### #.... ####. ....# ....# #...# .###.",
    '6': "..##. .#... #.... ####. #...# #...# .###.", '7': "##### ....# ...#. ..#.. .#... .#... .#...",
    '8': ".###. #...# #...# .###. #...# #...# .###.", '9': ".###. #...# #...# .#### ....# ...#. .##..",
    '.': ". . . . . . #", ' ': "... ... ... ... ... ... ...",
    '%': "##..# ##.#. ...#. ..#.. .#... .#.## #..##",
    '(': "..# .#. #.. #.. #.. .#. ..#", ')': "#.. .#. ..# ..# ..# .#. #..",
    'H': "#...# #...# #...# ##### #...# #...# #...#", 'D': "####. #...# #...# #...# #...# #...# ####.",
    'e': "..... ..... .###. #...# ##### #.... .###.", 'i': "# . # # # # #",
    'g': "..... ..... .#### #...# #...# .#### ....# ....# .###.",
    'h': "#.... #.... #.##. ##..# #...# #...# #...#", 't': ".#.. .#.. #### .#.. .#.. .#.. ..##",
    'm': "..... ..... ##.#. #.#.# #.#.# #.#.# #.#.#", 'n': "..... ..... #.##. ##..# #...# #...# #...#",
    's': "..... ..... .#### #.... .###. ....# ####.",
    'y': "..... ..... #...# #...# #...# .#### ....# ....# .###.",
}
_ROWS = 9                # 7 above the line, 2 below


def _glyph(ch):
    rows = _GLYPHS.get(ch, _GLYPHS[' ']).split()
    g = np.array([[c == '#' for c in r] for r in rows], np.float32)
    out = np.zeros((_ROWS, g.shape[1]), np.float32)
    out[:g.shape[0]] = g
    return out


def text_mask(text, scale=2):
    """The text as a (rows, cols) float mask, its first row at the top."""
    cells = []
    for i, ch in enumerate(text):
        if i:
            cells.append(np.zeros((_ROWS, 1), np.float32))
        cells.append(_glyph(ch))
    m = np.concatenate(cells, axis=1) if cells else np.zeros((_ROWS, 1), np.float32)
    return np.kron(m, np.ones((scale, scale), np.float32))


def _axis_line(length, left, middle, right, scale):
    """One axis's words on a line of `length` pixels: the low end, the name with its unit centered,
    the high end (a mask, first row at the top)."""
    rows = _ROWS * scale
    line = np.zeros((rows, length), np.float32)
    for text, where in ((left, 'l'), (middle, 'c'), (right, 'r')):
        m = text_mask(text, scale)[:, :length]
        w = m.shape[1]
        x = 0 if where == 'l' else length - w if where == 'r' else max(0, (length - w) // 2)
        line[:, x:x + w] = np.maximum(line[:, x:x + w], m)
    return line


def _end(v):
    return '%.0f' % v if v >= 9.95 else '%.1f' % v


TEXT = (0.85, 0.85, 0.85)
PICK = (1.0, 1.0, 1.0)   # the selected parts: their share of each layer, and a ring round its dot


def selected_share(rep, names):
    """Per layer band, the share of the layer the parts called `names` fill (None if none of them is
    in the report)."""
    if not names or rep is None or rep.layer_density is None or not rep.area:
        return None
    out = None
    for r in getattr(rep, 'parts', None) or ():
        if r.name in names and r.status != metrics.OUTSIDE and r.bounds is not None:
            d = np.diff(r.bounds)
            out = d if out is None else out + d
    return None if out is None else out / (rep.area * rep.band)


def profile_pixels(rep, size=256, selected=None, scale=2):
    """(size, size, 4) float32, the first row at the bottom, or None if the report has no profile.
    The x scale is the peak layer (at least 5 %). The axes are labeled along the left and bottom
    edges, each with its range and unit. `selected`: names of parts whose layers are marked (a
    ring round the dot) and whose own share of each layer is drawn as a faint bar."""
    if rep is None or rep.layer_density is None or rep.height <= 0:
        return None
    packed_bands = max(1, int(np.ceil(rep.height / rep.band - 1e-9)))
    # Packed height can exceed the build volume, but no density bands exist above it.
    d = np.maximum(rep.layer_density[:packed_bands], 0.0)
    used = d.size
    if not used:
        return None
    st = layer_stats(rep)
    xmax = max(float(d.max()), 0.05) * 1.08
    img = np.zeros((size, size, 4), np.float32)
    pad = 3
    margin = _ROWS * scale + 3          # one line of text under the plot and one left of it
    h = size - pad - margin
    w = size - pad - margin
    canvas = np.zeros((h, w, 4), np.float32)
    _blend(canvas, np.ones((h, w), np.float32), BACK, 0.28)
    cols = np.arange(w)[None, :]
    for q in (0.25, 0.5, 0.75):
        _blend(canvas, (np.abs(cols - q * w) < 0.6) * np.ones((h, 1)), GRID, 0.25)
    if st is not None:
        _blend(canvas, (np.abs(cols - st['mean'] / xmax * w) < 0.6) * np.ones((h, 1)), LINE, 0.6)
    yy, xx = np.mgrid[0:h, 0:w]
    share = selected_share(rep, selected)
    picked = np.zeros(used, bool)
    if share is not None:
        share = np.maximum(share[:used], 0.0)
        picked = share > 1e-9
        band_of_row = np.minimum((np.arange(h) + 0.5) / h * used, used - 1).astype(int)
        bar = (xx < (share / xmax * w)[band_of_row][:, None]).astype(np.float32)
        _blend(canvas, bar, PICK, 0.22)
    # one dot per band, at its height and density
    r = 2.8 if used < h / 4 else 2.2 if used < h / 2 else 1.7   # (legible in the sidebar; the owner, 2026-11-30)
    ys = (np.arange(used) + 0.5) / used * h - 0.5
    xs = d / xmax * w
    color = np.zeros((used, 3), np.float32) + np.asarray(BAR, np.float32)
    if st is not None and (st['std'] > 0 or st['rule'] == 'target'):
        color[d > st['dense']] = DENSE
        color[(d < st['sparse']) & (np.arange(used) * rep.band >= getattr(rep, 'bottom', 0.0))] = SPARSE

    def stamp(sel, f):
        mask = np.zeros((h, w), np.float32)
        for y, x in zip(ys[sel], xs[sel]):
            y0, y1 = int(max(0, y - 5)), int(min(h, y + 6))
            x0, x1 = int(max(0, x - 5)), int(min(w, x + 6))
            dd = np.sqrt((yy[y0:y1, x0:x1] - y) ** 2 + (xx[y0:y1, x0:x1] - x) ** 2)
            mask[y0:y1, x0:x1] = np.maximum(mask[y0:y1, x0:x1], f(dd))
        return mask

    # a dark rim under every dot first, so dots read over the grid, the mean line and each other
    everything = np.ones(used, bool)
    _blend(canvas, stamp(everything, lambda dd: np.clip(r + 1.5 - dd, 0.0, 1.0)), BACK, 0.55)
    for c in {tuple(v) for v in color.tolist()}:
        sel = np.all(color == np.asarray(c, np.float32), axis=1)
        _blend(canvas, stamp(sel, lambda dd: np.clip(r + 0.5 - dd, 0.0, 1.0)), c, 1.0)
    if picked.any():
        ring = r + 1.8
        _blend(canvas, stamp(picked, lambda dd: np.clip(1.0 - np.abs(dd - ring), 0.0, 1.0)), PICK, 0.95)
    # floor line
    canvas[0, :, :3] = canvas[0, :, :3] * 0.4 + 0.6
    canvas[0, :, 3] = 1.0
    x0, y0 = margin, margin
    img[y0:y0 + h, x0:x0 + w] = canvas
    # the axes' words: under the plot left to right, left of it bottom to top
    top = used * rep.band
    under = _axis_line(w, '0', 'Density  %', _end(xmax * 100.0), scale)[::-1]
    _blend(img[1:1 + under.shape[0], x0:x0 + w], under, TEXT, 1.0)
    side = np.rot90(_axis_line(h, '0', 'Height  mm', _end(top), scale))[::-1]
    _blend(img[y0:y0 + h, 1:1 + side.shape[1]], side, TEXT, 1.0)
    # premultiply by alpha, as Blender wants the pixels of an icon
    img[..., :3] *= img[..., 3:]
    return img
