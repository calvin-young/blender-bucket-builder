# SPDX-License-Identifier: GPL-3.0-or-later
"""The Layer Density picture at the size the sidebar shows it, its words in Blender's own font.

The picture is an icon (`template_icon`), so its axis labels are pixels. They used to come from a
5 x 7 bitmap font in pack/plot.py, drawn into a 256-pixel picture that the panel then scaled to
whatever its icon size was (220 pixels at 1x, 330 at 1.5x): blocky letters, smeared by the scaling
(the owner, 2026-12-02: "such a weird font"). Here every word is drawn with blf into an image buffer,
in the interface font at the interface size, and the picture is made at exactly the size the panel
draws it, so the words match the panel's own text pixel for pixel.
"""

import numpy as np

from .pack import multi, plot

SIDEBAR = 11.0      # template_icon scale in the sidebar
POPUP = 28.0        # and in the larger view (bucketbuilder.density_view; 15 until 1.9.0)
_masks = {}         # (text, pixel size) -> mask


def ui_scale():
    """The interface's real scale: the Resolution Scale times the system's own display scaling
    (Windows at 125 % or 150 %), as Blender sizes the interface (U.dpi / 72). ``ui_scale`` alone
    left out the system's part, so on such a display the picture was made too small and enlarged
    when drawn: blurred letters (the owner, 2026-12-10)."""
    try:
        import bpy
        system = bpy.context.preferences.system
        dpi = float(getattr(system, 'dpi', 0.0) or 0.0)
        if dpi > 0:
            return dpi / 72.0
        return float(system.ui_scale) or 1.0   # (0 without a window)
    except Exception:
        return 1.0


def font_px():
    try:
        import bpy
        pts = float(bpy.context.preferences.ui_styles[0].widget.points)
    except Exception:
        pts = 11.0
    return pts * ui_scale()


PREVIEW_PAD = 4     # Blender draws a preview icon this many pixels inside its button, on every side


RESIZE_STEP = 16    # the sidebar's picture width snaps to this many pixels
RESTYLE_WAIT = 0.25  # seconds after the last resize step before the picture is made again
SIDEBAR_SPARE = 54  # interface pixels of the sidebar outside a box's inside (tabs, margins)
_room = {}          # icon name -> pixels the panel last had for it (a narrow sidebar has less)


def sizes():
    """Pixels of each picture, as the panel draws it: the button is scale x 20 interface pixels,
    less the preview's padding, or the width the panel has if that is less (so the picture is
    drawn 1:1, not resampled)."""
    ui = ui_scale()
    out = {}
    for name, scale in (('profile', SIDEBAR), ('profile_big', POPUP)):
        n = int(round(scale * 20 * ui)) - 2 * PREVIEW_PAD
        room = _room.get(name)
        # the sidebar's picture fills the panel's width (owner, 2026-12-04); the larger view keeps its size
        if room and name == 'profile':
            # whole steps of RESIZE_STEP pixels, so dragging the sidebar's edge doesn't make a new
            # picture for every pixel (the owner, 2026-12-11: resizing felt sluggish)
            out[name] = max(96, int(room) // RESIZE_STEP * RESIZE_STEP)
        else:
            out[name] = max(96, min(n, room)) if room else n
    return out


def note_room(name, region_width):
    """The panel tells what width it has for the picture (in draw); the next tick redraws it if
    that changes the size."""
    _room[name] = int(region_width - SIDEBAR_SPARE * ui_scale())


def icon_scale(pixels):
    """template_icon's scale that draws a picture of `pixels` wide 1:1."""
    return (pixels + 2 * PREVIEW_PAD) / (20.0 * ui_scale())


def key():
    """What the pictures depend on besides the report: redraw them when it changes."""
    return (tuple(sorted(sizes().items())), round(font_px(), 2))


def text_mask(text, px=None):
    """The text as a float mask (rows, cols), first row at the top, in the interface font."""
    px = font_px() if px is None else px
    k = (text, px)
    m = _masks.get(k)
    if m is not None:
        return m
    try:
        import blf
        import imbuf
        blf.size(0, px)
        width = int(np.ceil(blf.dimensions(0, text)[0])) + 2
        rows = int(np.ceil(px * 1.45))
        base = int(round(px * 0.38))
        ib = imbuf.new((max(1, width), rows))
        ib.convert_buffer_type('FLOAT')
        with blf.bind_imbuf(0, ib):
            blf.color(0, 1.0, 1.0, 1.0, 1.0)
            blf.position(0, 1, base, 0)
            blf.draw_buffer(0, text)
        with ib.with_buffer() as buf:
            m = np.array(buf, dtype=np.float32)[::-1, :, 3]
        m = np.clip(m, 0.0, 1.0)
    except Exception:                                    # (no blf: the bitmap font)
        m = plot.text_mask(text, 2)
    if len(_masks) > 400:
        _masks.clear()
    _masks[k] = m
    return m


def targets(st):
    """The density targets drawn on the plot: the packer's density limit and the Fewest Buckets
    target, as (fraction, label)."""
    out = []
    lim = float(getattr(st, 'pack_max_density', 0.0) or 0.0) / 100.0 if st is not None else 0.0
    if lim > 0:
        out.append((lim, '%g %%' % round(lim * 100.0, 1)))
    if abs(multi.FEWEST_MAX_DENSITY - lim) > 1e-6:
        out.append((multi.FEWEST_MAX_DENSITY, '%g %%' % round(multi.FEWEST_MAX_DENSITY * 100.0, 1)))
    return out


def snapshot(st):
    """The settings the plot reads, as plain values. The Build Report keeps them between ticks; the
    scene's own settings struct must not be kept: undo frees it, and reading it then crashed Blender
    (1.9.0, the owner's crash reports of 2026-12-04)."""
    from types import SimpleNamespace
    if st is None or isinstance(st, SimpleNamespace):
        return st
    return SimpleNamespace(pack_max_density=float(getattr(st, 'pack_max_density', 0.0) or 0.0),
                           layer_mm=float(getattr(st, 'layer_mm', 0.08) or 0.08))


def layer_mm(st):
    v = float(getattr(st, 'layer_mm', 0.08) or 0.0) if st is not None else 0.08
    return v if v > 0 else 0.08


def limit(st):
    lim = float(getattr(st, 'pack_max_density', 0.0) or 0.0) / 100.0 if st is not None else 0.0
    return lim if lim > 0 else None


def render(res, picked, st):
    """{icon name: pixels} for the report `res`, or None if it has no profile."""
    if res is None or getattr(res, 'layer_density', None) is None:
        return None
    tg = targets(st)
    dense, _ = plot.dense_rule(res, limit(st))
    out = {}
    for name, size in sizes().items():
        px = plot.profile_pixels(res, size=size, selected=picked, targets=tg, text=text_mask,
                                 dense_target=dense, layer_mm=layer_mm(st))
        if px is None:
            return None
        out[name] = px
    return out


def _restyle_now():
    """Draw the Layer Density pictures again at the size the panels have now (from a timer), once
    the sidebar has stopped changing size for RESTYLE_WAIT."""
    import time
    left = RESTYLE_WAIT - (time.monotonic() - _asked.get('t', 0.0))
    if left > 0.01:
        return left
    try:
        import bpy
        from . import icons, monitor, props
        for scene in bpy.data.scenes:
            mon = monitor.get(scene)
            if mon is not None and mon.report.restyle(props.settings(scene)):
                icons.set_profile(mon.report.pixels)
        monitor.tag_redraw_all()
    except Exception as ex:                             # noqa: BLE001  (never raise into Blender)
        print("Bucket Builder: plot:", ex)
    return None


_asked = {}


def resizing():
    """Whether the sidebar changed size less than RESTYLE_WAIT ago."""
    import time
    return time.monotonic() - _asked.get('t', -1e9) < RESTYLE_WAIT


def restyle_soon():
    """Ask for new pictures at the panel's new size: once per size, after the resizing stops."""
    import time
    import bpy
    want = tuple(sorted(sizes().items()))
    if _asked.get('last') != want:
        _asked['last'] = want
        _asked['t'] = time.monotonic()
    if not bpy.app.timers.is_registered(_restyle_now):
        bpy.app.timers.register(_restyle_now, first_interval=RESTYLE_WAIT)
